"""API istek ve yanıtları için Pydantic doğrulama modelleri."""

from typing import Literal

from pydantic import BaseModel, Field, field_validator

from backend.config import MAX_SEATS_PER_LOCK


class HealthResponse(BaseModel):
    """Sistem ve veritabanı sağlık durumu yanıtı."""

    status: str
    service: str
    db_mode: str
    events_count: int
    lock_ttl_seconds: int


class SettingsResponse(BaseModel):
    """Aktif kilit süresi ve sepet üst sınırı ayarları."""

    lock_ttl_seconds: int
    max_seats_per_lock: int


class UpdateLockTTLRequest(BaseModel):
    """Koltuk kilit süresi güncelleme isteği."""

    lock_ttl_seconds: Literal[15, 120]


class DemoResetResponse(BaseModel):
    """Demo sıfırlama işlem özeti."""

    status: str
    events_count: int
    seats_count: int
    lock_ttl_seconds: int


class SeatResponse(BaseModel):
    """Tek koltuğun fiyat, kademe ve kilit durumu."""

    id: int
    event_id: int
    row_label: str
    seat_number: int
    seat_code: str
    category: str
    price: int
    status: str
    lock_token: str | None = None
    lock_expires_at: str | None = None


class EventCreateRequest(BaseModel):
    """Yeni etkinlik ve koltuk haritası oluşturma isteği."""

    title: str = Field(min_length=2, max_length=120)
    category: str = Field(min_length=2, max_length=60)
    venue: str = Field(min_length=2, max_length=120)
    event_date: str = Field(min_length=4, max_length=40)
    rows_count: int = Field(ge=1, le=26)
    cols_count: int = Field(ge=1, le=20)
    vip_price: int = Field(gt=0)
    standard_price: int = Field(gt=0)
    balcony_price: int = Field(gt=0)

    @field_validator("title", "category", "venue", "event_date")
    @classmethod
    def strip_required_text(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Metin alanı boş bırakılamaz.")
        return cleaned


class EventSummaryResponse(BaseModel):
    """Etkinlik üst bilgisi ve canlı koltuk/gelir özetleri."""

    id: int
    title: str
    category: str
    venue: str
    event_date: str
    rows_count: int
    cols_count: int
    vip_price: int
    standard_price: int
    balcony_price: int
    created_at: str
    total_seats: int
    available_seats: int
    locked_seats: int
    sold_seats: int
    checked_in_count: int
    revenue_tl: int


class EventDetailResponse(EventSummaryResponse):
    """Etkinlik özeti ve sıralı koltuk ızgarası."""

    seats: list[SeatResponse]


class EventDeleteResponse(BaseModel):
    """Etkinlik silme yanıtı."""

    deleted: bool
    event_id: int


class LockRequest(BaseModel):
    """Çoklu koltuk kilitleme isteği."""

    event_id: int = Field(gt=0)
    seat_ids: list[int] = Field(min_length=1, max_length=MAX_SEATS_PER_LOCK)
    lock_token: str | None = Field(default=None, max_length=64)

    @field_validator("seat_ids")
    @classmethod
    def validate_unique_positive_seats(cls, value: list[int]) -> list[int]:
        if any(seat_id <= 0 for seat_id in value):
            raise ValueError("Koltuk kimlikleri pozitif tam sayı olmalıdır.")
        if len(set(value)) != len(value):
            raise ValueError("Aynı koltuk kimliği birden çok kez gönderilemez.")
        return value


class LockResponse(BaseModel):
    """Başarılı çoklu koltuk kilidi yanıtı."""

    lock_token: str
    event_id: int
    expires_at: str
    ttl_seconds: int
    server_time: str
    seats: list[SeatResponse]


class LockReleaseResponse(BaseModel):
    """Koltuk kilidi çözme yanıtı."""

    lock_token: str
    released_count: int
    released_seat_codes: list[str]
