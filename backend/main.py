"""FastAPI uygulama fabrikası, yaşam döngüsü, CORS, SSE ve arka plan temizleyici."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from backend.config import CORS_ORIGINS, SERVICE_NAME, get_db_path
from backend.database import get_lock_ttl, init_db, read_connection
from backend.routes import checkout, events, gate, locks, stream
from backend.schemas import HealthResponse
from backend.services.locks import cleanup_expired_locks
from backend.services.sse import EventBroadcaster

logger = logging.getLogger(__name__)


async def _expiry_cleanup_worker(
    db_path: Path,
    interval_seconds: float,
    sse_hub: EventBroadcaster,
) -> None:
    """Süresi dolmuş koltuk kilitlerini belirli aralıkla temizler ve SSE yayını yapar."""
    while True:
        try:
            await asyncio.sleep(interval_seconds)
            expired_count = await asyncio.to_thread(cleanup_expired_locks, db_path)
            if expired_count > 0:
                sse_hub.publish(
                    "seats_updated",
                    {"action": "expired", "expired_count": expired_count},
                )
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Arka plan kilit temizleyici turunda hata oluştu.")


def create_app(db_path: Path | None = None, expiry_interval: float = 1.0) -> FastAPI:
    """Verilen veritabanı yolu ile izole edilebilen FastAPI uygulaması oluşturur."""
    sse_hub = EventBroadcaster()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        # [AYAR] Veritabanı, SSE merkezi ve arka plan kilit temizleyici başlatılır
        resolved_path = Path(db_path) if db_path is not None else get_db_path()
        application.state.db_path = resolved_path
        application.state.sse_hub = sse_hub
        init_db(resolved_path)

        worker_task = asyncio.create_task(
            _expiry_cleanup_worker(resolved_path, expiry_interval, sse_hub)
        )
        try:
            yield
        finally:
            worker_task.cancel()
            with suppress(asyncio.CancelledError):
                await worker_task
            sse_hub.close_all()

    application = FastAPI(
        title="VOLT PASS API",
        version="0.1.0",
        lifespan=lifespan,
    )
    application.state.sse_hub = sse_hub

    # [AYAR] Yalnızca yerel ön yüz kaynaklarına CORS izni verilir
    application.add_middleware(
        CORSMiddleware,
        allow_origins=CORS_ORIGINS,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Idempotency-Key", "X-Admin-Key"],
    )

    application.include_router(events.router)
    application.include_router(locks.router)
    application.include_router(checkout.router)
    application.include_router(gate.router)
    application.include_router(stream.router)

    @application.get("/api/health", response_model=HealthResponse)
    def health_check(request: Request) -> HealthResponse:
        # [ROTA] Sistem sağlık, WAL modu ve başlangıç özetini döndürür
        target_path: Path = request.app.state.db_path
        with read_connection(target_path) as conn:
            db_mode = str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower()
            events_count = int(conn.execute("SELECT COUNT(*) FROM events").fetchone()[0])
            lock_ttl_seconds = get_lock_ttl(conn)

        return HealthResponse(
            status="ok",
            service=SERVICE_NAME,
            db_mode=db_mode,
            events_count=events_count,
            lock_ttl_seconds=lock_ttl_seconds,
        )

    return application


app = create_app()
