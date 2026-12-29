"""FastAPI uygulama fabrikası, yaşam döngüsü, CORS, SSE ve arka plan temizleyici."""

import asyncio
import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from backend.config import CORS_ORIGINS, SERVICE_NAME, get_db_path
from backend.database import get_lock_ttl, init_db, read_connection
from backend.routes import checkout, events, gate, locks, stream
from backend.schemas import HealthResponse
from backend.services.locks import cleanup_expired_locks
from backend.services.sse import EventBroadcaster

logger = logging.getLogger(__name__)
PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _resolve_static_dir(static_dir: Path | None = None) -> Path | None:
    """Diskte derlenmiş frontend statik klasörü varsa çözümlenmiş yolunu döndürür."""
    candidates: list[Path] = []
    if static_dir is not None:
        candidates.append(Path(static_dir))
    else:
        configured = os.environ.get("VOLT_PASS_STATIC_DIR", "").strip()
        if configured:
            candidates.append(Path(configured))
        else:
            candidates.extend(
                [
                    PROJECT_ROOT / "static",
                    PROJECT_ROOT / "frontend" / "dist",
                ]
            )

    for candidate in candidates:
        resolved = candidate.resolve()
        if resolved.is_dir() and (resolved / "index.html").is_file():
            return resolved
    return None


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


def create_app(
    db_path: Path | None = None,
    expiry_interval: float = 1.0,
    static_dir: Path | None = None,
) -> FastAPI:
    """Verilen veritabanı yolu ile izole edilebilen FastAPI uygulaması oluşturur."""
    sse_hub = EventBroadcaster()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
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

    resolved_static_dir = _resolve_static_dir(static_dir)
    if resolved_static_dir is not None:
        index_file = resolved_static_dir / "index.html"

        @application.get("/{full_path:path}", include_in_schema=False)
        def serve_spa(full_path: str) -> FileResponse:
            if full_path == "api" or full_path.startswith("api/"):
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Not Found",
                )
            if full_path:
                candidate = (resolved_static_dir / full_path).resolve()
                if candidate.is_relative_to(resolved_static_dir) and candidate.is_file():
                    return FileResponse(candidate)
            return FileResponse(index_file)

    return application


app = create_app()
