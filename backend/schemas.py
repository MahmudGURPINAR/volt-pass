"""API istek ve yanıtları için Pydantic doğrulama modelleri."""

import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from backend.config import MAX_SEATS_PER_LOCK

EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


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

    @field_validator("title", "category", "venue")
    @classmethod
    def strip_required_text(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Metin alanı boş bırakılamaz.")
        return cleaned

    @field_validator("event_date")
    @classmethod
    def validate_event_date(cls, value: str) -> str:
        cleaned = value.strip()
        try:
            datetime.fromisoformat(cleaned)
        except ValueError as exc:
            raise ValueError(
                "Etkinlik tarihi geçerli bir ISO tarih-saat biçiminde olmalıdır."
            ) from exc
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


class CheckoutRequest(BaseModel):
    """Dört senaryolu ödeme simülasyonu isteği."""

    event_id: int = Field(gt=0)
    lock_token: str = Field(min_length=1, max_length=64)
    buyer_name: str = Field(min_length=2, max_length=120)
    buyer_email: str = Field(min_length=5, max_length=160)
    scenario: Literal["SUCCESS", "INSUFFICIENT_FUNDS", "TIMEOUT", "USER_CANCELLED"]

    @field_validator("lock_token")
    @classmethod
    def validate_lock_token(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Kilit anahtarı boş bırakılamaz.")
        return cleaned

    @field_validator("buyer_name")
    @classmethod
    def validate_buyer_name(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Alıcı ad soyad en az 2 karakter olmalıdır.")
        return cleaned

    @field_validator("buyer_email")
    @classmethod
    def validate_buyer_email(cls, value: str) -> str:
        cleaned = value.strip()
        if not EMAIL_PATTERN.match(cleaned):
            raise ValueError("Geçerli bir e-posta adresi girilmelidir.")
        return cleaned


class TicketResponse(BaseModel):
    """İmzalı QR kodlu bilet kaydı yanıtı."""

    id: int
    ticket_code: str
    order_id: int
    event_id: int
    event_title: str
    event_category: str
    venue: str
    event_date: str
    seat_id: int
    seat_code: str
    row_label: str
    seat_number: int
    category: str
    price: int
    buyer_name: str
    buyer_email: str
    qr_payload: str
    qr_svg: str | None = None
    qr_svg_url: str
    status: str
    checked_in_at: str | None = None
    cancelled_at: str | None = None
    created_at: str


class CheckoutResponse(BaseModel):
    """Ödeme sonucu, oluşturulan biletler veya çözülen koltuk özeti."""

    order_id: int
    idempotency_key: str
    event_id: int
    scenario: str
    status: str
    message: str
    total_amount: int
    seat_codes: list[str]
    released_seat_codes: list[str]
    tickets: list[TicketResponse]
    created_at: str


class GateVerifyRequest(BaseModel):
    """Kapı QR doğrulama isteği."""

    qr_payload: str = Field(min_length=1, max_length=512)

    @field_validator("qr_payload")
    @classmethod
    def validate_non_empty_payload(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("QR verisi boş bırakılamaz.")
        return cleaned


class GateVerifyResponse(BaseModel):
    """Dört senaryolu kapı doğrulama yanıtı."""

    result: Literal["VALID", "ALREADY_USED", "INVALID_SIGNATURE", "CANCELLED"]
    valid: bool
    detail: str
    scanned_at: str
    ticket_code: str | None = None
    event_id: int | None = None
    event_title: str | None = None
    venue: str | None = None
    seat_code: str | None = None
    category: str | None = None
    buyer_name: str | None = None
    buyer_email: str | None = None
    checked_in_at: str | None = None
    previous_checked_in_at: str | None = None
    cancelled_at: str | None = None


class GateAuditLogResponse(BaseModel):
    """Kapı tarama denetim kaydı."""

    id: int
    ticket_code: str | None = None
    event_id: int | None = None
    event_title: str | None = None
    seat_code: str | None = None
    result: str
    detail: str
    scanned_payload: str
    scanned_at: str


class StateTransitionResponse(BaseModel):
    """Koltuk veya bilet durum geçiş kaydı."""

    id: int
    event_id: int | None = None
    event_title: str
    seat_code: str | None = None
    ticket_code: str | None = None
    from_state: str
    to_state: str
    actor: str
    detail: str
    created_at: str


class EventMetricsResponse(BaseModel):
    """Tek etkinlik için canlı doluluk, gelir ve giriş metrikleri."""

    event_id: int
    title: str
    category: str
    venue: str
    event_date: str
    total_seats: int
    available_seats: int
    locked_seats: int
    sold_seats: int
    checked_in_count: int
    cancelled_tickets_count: int
    revenue_tl: int
    occupancy_rate: float
    checkin_rate: float


class OperationsMetricsResponse(BaseModel):
    """Sistem geneli canlı operasyon metrikleri ve etkinlik kırılımı."""

    total_events: int
    total_seats: int
    available_seats: int
    locked_seats: int
    sold_seats: int
    checked_in_count: int
    cancelled_tickets_count: int
    total_revenue_tl: int
    occupancy_rate: float
    checkin_rate: float
    gate_scans_total: int
    gate_valid_count: int
    gate_rejected_count: int
    events: list[EventMetricsResponse]
