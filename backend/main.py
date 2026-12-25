"""FastAPI uygulama fabrikası, yaşam döngüsü, CORS ve sağlık kontrol ucu."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from backend.config import CORS_ORIGINS, DEFAULT_LOCK_TTL_SECONDS, SERVICE_NAME, get_db_path
from backend.database import init_db, read_connection
from backend.schemas import HealthResponse


def create_app(db_path: Path | None = None) -> FastAPI:
    """Verilen veritabanı yolu ile izole edilebilen FastAPI uygulaması oluşturur."""

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        # [AYAR] Veritabanı yalnızca uygulama yaşam döngüsünde başlatılır
        resolved_path = Path(db_path) if db_path is not None else get_db_path()
        application.state.db_path = resolved_path
        init_db(resolved_path)
        yield

    application = FastAPI(
        title="VOLT PASS API",
        version="0.1.0",
        lifespan=lifespan,
    )

    # [AYAR] Yalnızca yerel ön yüz kaynaklarına CORS izni verilir
    application.add_middleware(
        CORSMiddleware,
        allow_origins=CORS_ORIGINS,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.get("/api/health", response_model=HealthResponse)
    def health_check(request: Request) -> HealthResponse:
        # [ROTA] Sistem sağlık, WAL modu ve başlangıç özetini döndürür
        target_path: Path = request.app.state.db_path
        with read_connection(target_path) as conn:
            db_mode = str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower()
            events_count = int(conn.execute("SELECT COUNT(*) FROM events").fetchone()[0])
            setting_row = conn.execute(
                "SELECT value FROM app_settings WHERE key = 'lock_ttl_seconds'"
            ).fetchone()
            lock_ttl_seconds = (
                int(setting_row["value"]) if setting_row is not None else DEFAULT_LOCK_TTL_SECONDS
            )

        return HealthResponse(
            status="ok",
            service=SERVICE_NAME,
            db_mode=db_mode,
            events_count=events_count,
            lock_ttl_seconds=lock_ttl_seconds,
        )

    return application


app = create_app()
