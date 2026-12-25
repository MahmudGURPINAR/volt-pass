"""API yanıtları için Pydantic veri doğrulama modelleri."""

from pydantic import BaseModel


class HealthResponse(BaseModel):
    """Sistem ve veritabanı sağlık durumu yanıtı."""

    status: str
    service: str
    db_mode: str
    events_count: int
    lock_ttl_seconds: int
