"""Etkinlik CRUD, kilit süresi ayarları ve demo sıfırlama HTTP rotaları."""

import os
import secrets
import sqlite3
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status

from backend.config import MAX_SEATS_PER_LOCK
from backend.database import (
    generate_seats_for_event,
    get_lock_ttl,
    read_connection,
    reset_demo_data,
    set_lock_ttl,
    utc_now_iso,
    write_transaction,
)
from backend.schemas import (
    DemoResetResponse,
    EventCreateRequest,
    EventDeleteResponse,
    EventDetailResponse,
    EventSummaryResponse,
    SeatResponse,
    SettingsResponse,
    UpdateLockTTLRequest,
)
from backend.services.locks import cleanup_expired_locks

router = APIRouter(prefix="/api", tags=["events"])

EVENT_SUMMARY_BASE_SQL = """
WITH seat_stats AS (
    SELECT
        event_id,
        COUNT(*) AS total_seats,
        SUM(CASE WHEN status = 'AVAILABLE' THEN 1 ELSE 0 END) AS available_seats,
        SUM(CASE WHEN status = 'LOCKED' THEN 1 ELSE 0 END) AS locked_seats,
        SUM(CASE WHEN status = 'SOLD' THEN 1 ELSE 0 END) AS sold_seats,
        SUM(CASE WHEN status = 'SOLD' THEN price ELSE 0 END) AS revenue_tl
    FROM seats
    GROUP BY event_id
),
ticket_stats AS (
    SELECT
        event_id,
        SUM(CASE WHEN status = 'CHECKED_IN' THEN 1 ELSE 0 END) AS checked_in_count
    FROM tickets
    GROUP BY event_id
)
SELECT
    e.id,
    e.title,
    e.category,
    e.venue,
    e.event_date,
    e.rows_count,
    e.cols_count,
    e.vip_price,
    e.standard_price,
    e.balcony_price,
    e.created_at,
    COALESCE(s.total_seats, 0) AS total_seats,
    COALESCE(s.available_seats, 0) AS available_seats,
    COALESCE(s.locked_seats, 0) AS locked_seats,
    COALESCE(s.sold_seats, 0) AS sold_seats,
    COALESCE(t.checked_in_count, 0) AS checked_in_count,
    COALESCE(s.revenue_tl, 0) AS revenue_tl
FROM events e
LEFT JOIN seat_stats s ON s.event_id = e.id
LEFT JOIN ticket_stats t ON t.event_id = e.id
"""


EVENT_SUMMARY_LIST_SQL = EVENT_SUMMARY_BASE_SQL + "\nORDER BY e.id ASC\n"
EVENT_SUMMARY_BY_ID_SQL = EVENT_SUMMARY_BASE_SQL + "\nWHERE e.id = ?\n"


def require_admin_key(
    x_admin_key: str | None = Header(default=None, alias="X-Admin-Key"),
) -> None:
    """VOLT_PASS_ADMIN_KEY tanımlıysa X-Admin-Key başlığını sabit zamanlı doğrular."""
    expected_key = os.environ.get("VOLT_PASS_ADMIN_KEY", "").strip()
    if not expected_key:
        return
    provided_key = (x_admin_key or "").strip()
    if not provided_key or not secrets.compare_digest(
        provided_key.encode("utf-8"),
        expected_key.encode("utf-8"),
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Yönetici anahtarı eksik veya geçersiz.",
        )


def _fetch_event_detail(conn: sqlite3.Connection, event_id: int) -> dict[str, Any] | None:
    row = conn.execute(EVENT_SUMMARY_BY_ID_SQL, (event_id,)).fetchone()
    if row is None:
        return None

    seat_rows = conn.execute(
        """
        SELECT id, event_id, row_label, seat_number, seat_code,
               category, price, status, lock_token, lock_expires_at
        FROM seats
        WHERE event_id = ?
        ORDER BY row_label ASC, seat_number ASC
        """,
        (event_id,),
    ).fetchall()
    detail = dict(row)
    detail["seats"] = [dict(seat) for seat in seat_rows]
    return detail


@router.get("/settings", response_model=SettingsResponse)
def get_settings(request: Request) -> SettingsResponse:
    """Aktif koltuk kilit süresini ve sepet limitini döndürür."""
    # [ROTA] Sistem kilit süresi ve sepet limiti okunur
    db_path: Path = request.app.state.db_path
    with read_connection(db_path) as conn:
        ttl = get_lock_ttl(conn)
    return SettingsResponse(lock_ttl_seconds=ttl, max_seats_per_lock=MAX_SEATS_PER_LOCK)


@router.patch("/settings/lock-ttl", response_model=SettingsResponse)
def update_lock_ttl(payload: UpdateLockTTLRequest, request: Request) -> SettingsResponse:
    """Koltuk kilit süresini 15 sn veya 120 sn olarak günceller."""
    # [ROTA] Canlı kilit süresi ayarı atomik olarak değiştirilir
    db_path: Path = request.app.state.db_path
    with write_transaction(db_path) as conn:
        ttl = set_lock_ttl(conn, payload.lock_ttl_seconds)
    request.app.state.sse_hub.publish("settings_updated", {"lock_ttl_seconds": ttl})
    return SettingsResponse(lock_ttl_seconds=ttl, max_seats_per_lock=MAX_SEATS_PER_LOCK)


@router.post(
    "/demo/reset",
    response_model=DemoResetResponse,
    dependencies=[Depends(require_admin_key)],
)
def reset_demo(request: Request) -> DemoResetResponse:
    """Tüm veriyi sıfırlayıp üç boş örnek etkinliği geri yükler."""
    # [ROTA] Demo veritabanı ilk başlangıç durumuna döndürülür
    db_path: Path = request.app.state.db_path
    summary = reset_demo_data(db_path)
    request.app.state.sse_hub.publish("demo_reset", {"events_count": summary["events_count"]})
    return DemoResetResponse(status="ok", **summary)


@router.get("/events", response_model=list[EventSummaryResponse])
def list_events(request: Request) -> list[EventSummaryResponse]:
    """Süresi dolan kilitleri temizleyip tüm etkinlik özetlerini listeler."""
    # [ROTA] Okuma öncesi süre dolumu temizlenir ve özetler döner
    db_path: Path = request.app.state.db_path
    expired_count = cleanup_expired_locks(db_path)
    if expired_count > 0:
        request.app.state.sse_hub.publish(
            "seats_updated",
            {"action": "expired", "expired_count": expired_count},
        )
    with read_connection(db_path) as conn:
        rows = conn.execute(EVENT_SUMMARY_LIST_SQL).fetchall()
    return [EventSummaryResponse(**dict(row)) for row in rows]


@router.get("/events/{event_id}", response_model=EventDetailResponse)
def get_event_detail(event_id: int, request: Request) -> EventDetailResponse:
    """Etkinlik özetini ve sıralı koltuk haritasını döndürür."""
    # [ROTA] Tek etkinlik detayı ve canlı koltuk ızgarası okunur
    db_path: Path = request.app.state.db_path
    expired_count = cleanup_expired_locks(db_path)
    if expired_count > 0:
        request.app.state.sse_hub.publish(
            "seats_updated",
            {"action": "expired", "expired_count": expired_count},
        )
    with read_connection(db_path) as conn:
        detail = _fetch_event_detail(conn, event_id)
    if detail is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Etkinlik bulunamadı.")
    return EventDetailResponse(
        **{k: v for k, v in detail.items() if k != "seats"},
        seats=[SeatResponse(**seat) for seat in detail["seats"]],
    )


@router.post("/events", response_model=EventDetailResponse, status_code=status.HTTP_201_CREATED)
def create_event(payload: EventCreateRequest, request: Request) -> EventDetailResponse:
    """Yeni etkinlik oluşturur ve koltuk ızgarasını üretir."""
    # [ROTA] Özel etkinlik ve koltuk haritası atomik olarak kaydedilir
    db_path: Path = request.app.state.db_path
    now_iso = utc_now_iso()
    with write_transaction(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO events (
                title, category, venue, event_date, rows_count, cols_count,
                vip_price, standard_price, balcony_price, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payload.title,
                payload.category,
                payload.venue,
                payload.event_date,
                payload.rows_count,
                payload.cols_count,
                payload.vip_price,
                payload.standard_price,
                payload.balcony_price,
                now_iso,
            ),
        )
        event_id = int(cursor.lastrowid)
        generate_seats_for_event(
            conn=conn,
            event_id=event_id,
            rows_count=payload.rows_count,
            cols_count=payload.cols_count,
            vip_price=payload.vip_price,
            standard_price=payload.standard_price,
            balcony_price=payload.balcony_price,
            now_iso=now_iso,
        )
        detail = _fetch_event_detail(conn, event_id)

    if detail is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Etkinlik oluşturulamadı.",
        )
    request.app.state.sse_hub.publish(
        "event_created",
        {"event_id": int(detail["id"]), "title": str(detail["title"])},
    )
    return EventDetailResponse(
        **{k: v for k, v in detail.items() if k != "seats"},
        seats=[SeatResponse(**seat) for seat in detail["seats"]],
    )


@router.delete(
    "/events/{event_id}",
    response_model=EventDeleteResponse,
    dependencies=[Depends(require_admin_key)],
)
def delete_event(event_id: int, request: Request) -> EventDeleteResponse:
    """Belirtilen etkinliği ve ilişkili koltuklarını siler."""
    # [ROTA] Etkinlik silinir, bağlı koltuklar otomatik kaldırılır
    db_path: Path = request.app.state.db_path
    with write_transaction(db_path) as conn:
        cursor = conn.execute("DELETE FROM events WHERE id = ?", (event_id,))
        deleted_rows = cursor.rowcount
    if deleted_rows == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Etkinlik bulunamadı.")
    request.app.state.sse_hub.publish("event_deleted", {"event_id": event_id})
    return EventDeleteResponse(deleted=True, event_id=event_id)
