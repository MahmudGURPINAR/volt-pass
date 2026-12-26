"""Dört senaryolu atomik kapı doğrulama, denetim günlüğü ve canlı operasyon metrikleri."""

from pathlib import Path
from typing import Any

from backend.database import read_connection, utc_now_iso, write_transaction
from backend.services.locks import cleanup_expired_locks
from backend.services.qr import extract_ticket_code_hint, verify_qr_payload

EVENT_METRICS_SQL = """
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
        SUM(CASE WHEN status = 'CHECKED_IN' THEN 1 ELSE 0 END) AS checked_in_count,
        SUM(CASE WHEN status = 'CANCELLED' THEN 1 ELSE 0 END) AS cancelled_tickets_count
    FROM tickets
    GROUP BY event_id
)
SELECT
    e.id AS event_id,
    e.title,
    e.category,
    e.venue,
    e.event_date,
    COALESCE(s.total_seats, 0) AS total_seats,
    COALESCE(s.available_seats, 0) AS available_seats,
    COALESCE(s.locked_seats, 0) AS locked_seats,
    COALESCE(s.sold_seats, 0) AS sold_seats,
    COALESCE(t.checked_in_count, 0) AS checked_in_count,
    COALESCE(t.cancelled_tickets_count, 0) AS cancelled_tickets_count,
    COALESCE(s.revenue_tl, 0) AS revenue_tl
FROM events e
LEFT JOIN seat_stats s ON s.event_id = e.id
LEFT JOIN ticket_stats t ON t.event_id = e.id
WHERE (? IS NULL OR e.id = ?)
ORDER BY e.id ASC
"""


def _build_verify_response(
    *,
    result: str,
    valid: bool,
    detail: str,
    scanned_at: str,
    ticket_code: str | None = None,
    event_id: int | None = None,
    event_title: str | None = None,
    venue: str | None = None,
    seat_code: str | None = None,
    category: str | None = None,
    buyer_name: str | None = None,
    buyer_email: str | None = None,
    checked_in_at: str | None = None,
    previous_checked_in_at: str | None = None,
    cancelled_at: str | None = None,
) -> dict[str, Any]:
    return {
        "result": result,
        "valid": valid,
        "detail": detail,
        "scanned_at": scanned_at,
        "ticket_code": ticket_code,
        "event_id": event_id,
        "event_title": event_title,
        "venue": venue,
        "seat_code": seat_code,
        "category": category,
        "buyer_name": buyer_name,
        "buyer_email": buyer_email,
        "checked_in_at": checked_in_at,
        "previous_checked_in_at": previous_checked_in_at,
        "cancelled_at": cancelled_at,
    }


def verify_gate_qr(db_path: Path, qr_payload: str) -> dict[str, Any]:
    """QR metnini BEGIN IMMEDIATE içinde dört senaryoya göre atomik doğrular."""
    cleaned_payload = qr_payload.strip()
    parsed = verify_qr_payload(cleaned_payload)

    with write_transaction(db_path) as conn:
        now_iso = utc_now_iso()

        # [IS-MANTIGI] 1. Senaryo: Bozuk veya imzası uyuşmayan QR reddedilir
        if parsed is None:
            hint_code = extract_ticket_code_hint(cleaned_payload)
            detail = "Geçersiz veya değiştirilmiş QR imzası; giriş reddedildi."
            conn.execute(
                """
                INSERT INTO gate_audit_logs (
                    ticket_code, event_id, seat_code, result, detail, scanned_payload, scanned_at
                )
                VALUES (?, NULL, NULL, 'INVALID_SIGNATURE', ?, ?, ?)
                """,
                (hint_code, detail, cleaned_payload, now_iso),
            )
            return _build_verify_response(
                result="INVALID_SIGNATURE",
                valid=False,
                detail=detail,
                scanned_at=now_iso,
                ticket_code=hint_code,
            )

        ticket_row = conn.execute(
            """
            SELECT
                t.id, t.ticket_code, t.event_id, t.seat_code, t.category,
                t.buyer_name, t.buyer_email, t.status, t.checked_in_at, t.cancelled_at,
                e.title AS event_title, e.venue
            FROM tickets t
            JOIN events e ON e.id = t.event_id
            WHERE t.ticket_code = ?
            """,
            (parsed.ticket_code,),
        ).fetchone()

        if (
            ticket_row is None
            or int(ticket_row["event_id"]) != parsed.event_id
            or str(ticket_row["seat_code"]) != parsed.seat_code
        ):
            detail = "QR kaydı sistemdeki bilet veya koltuk bilgisiyle eşleşmedi."
            conn.execute(
                """
                INSERT INTO gate_audit_logs (
                    ticket_code, event_id, seat_code, result, detail, scanned_payload, scanned_at
                )
                VALUES (?, NULL, ?, 'INVALID_SIGNATURE', ?, ?, ?)
                """,
                (parsed.ticket_code, parsed.seat_code, detail, cleaned_payload, now_iso),
            )
            return _build_verify_response(
                result="INVALID_SIGNATURE",
                valid=False,
                detail=detail,
                scanned_at=now_iso,
                ticket_code=parsed.ticket_code,
                seat_code=parsed.seat_code,
            )

        ticket_id = int(ticket_row["id"])
        ticket_code = str(ticket_row["ticket_code"])
        event_id = int(ticket_row["event_id"])
        event_title = str(ticket_row["event_title"])
        venue = str(ticket_row["venue"])
        seat_code = str(ticket_row["seat_code"])
        category = str(ticket_row["category"])
        buyer_name = str(ticket_row["buyer_name"])
        buyer_email = str(ticket_row["buyer_email"])
        current_status = str(ticket_row["status"])

        # [IS-MANTIGI] 2. Senaryo: İptal edilmiş bilet kapıdan geçirilmez
        if current_status == "CANCELLED":
            detail = "Bu bilet iptal edilmiş; kapı girişine izin verilmedi."
            conn.execute(
                """
                INSERT INTO gate_audit_logs (
                    ticket_code, event_id, seat_code, result, detail, scanned_payload, scanned_at
                )
                VALUES (?, ?, ?, 'CANCELLED', ?, ?, ?)
                """,
                (ticket_code, event_id, seat_code, detail, cleaned_payload, now_iso),
            )
            return _build_verify_response(
                result="CANCELLED",
                valid=False,
                detail=detail,
                scanned_at=now_iso,
                ticket_code=ticket_code,
                event_id=event_id,
                event_title=event_title,
                venue=venue,
                seat_code=seat_code,
                category=category,
                buyer_name=buyer_name,
                buyer_email=buyer_email,
                cancelled_at=ticket_row["cancelled_at"],
            )

        # [IS-MANTIGI] 3. Senaryo: Daha önce okutulmuş bilet tekrar kabul edilmez
        if current_status == "CHECKED_IN":
            previous_time = str(ticket_row["checked_in_at"])
            detail = f"Bu bilet daha önce kullanılmış (önceki giriş: {previous_time})."
            conn.execute(
                """
                INSERT INTO gate_audit_logs (
                    ticket_code, event_id, seat_code, result, detail, scanned_payload, scanned_at
                )
                VALUES (?, ?, ?, 'ALREADY_USED', ?, ?, ?)
                """,
                (ticket_code, event_id, seat_code, detail, cleaned_payload, now_iso),
            )
            return _build_verify_response(
                result="ALREADY_USED",
                valid=False,
                detail=detail,
                scanned_at=now_iso,
                ticket_code=ticket_code,
                event_id=event_id,
                event_title=event_title,
                venue=venue,
                seat_code=seat_code,
                category=category,
                buyer_name=buyer_name,
                buyer_email=buyer_email,
                previous_checked_in_at=previous_time,
            )

        # [IS-MANTIGI] 4. Senaryo: Geçerli bilet atomik güncellemeyle içeri alınır
        update_cursor = conn.execute(
            """
            UPDATE tickets
            SET status = 'CHECKED_IN',
                checked_in_at = ?
            WHERE id = ? AND status = 'VALID'
            """,
            (now_iso, ticket_id),
        )
        if update_cursor.rowcount != 1:
            refreshed = conn.execute(
                "SELECT checked_in_at FROM tickets WHERE id = ?",
                (ticket_id,),
            ).fetchone()
            previous_time = str(refreshed["checked_in_at"]) if refreshed else now_iso
            detail = f"Bu bilet daha önce kullanılmış (önceki giriş: {previous_time})."
            conn.execute(
                """
                INSERT INTO gate_audit_logs (
                    ticket_code, event_id, seat_code, result, detail, scanned_payload, scanned_at
                )
                VALUES (?, ?, ?, 'ALREADY_USED', ?, ?, ?)
                """,
                (ticket_code, event_id, seat_code, detail, cleaned_payload, now_iso),
            )
            return _build_verify_response(
                result="ALREADY_USED",
                valid=False,
                detail=detail,
                scanned_at=now_iso,
                ticket_code=ticket_code,
                event_id=event_id,
                event_title=event_title,
                venue=venue,
                seat_code=seat_code,
                category=category,
                buyer_name=buyer_name,
                buyer_email=buyer_email,
                previous_checked_in_at=previous_time,
            )

        detail = "Bilet doğrulandı ve kapı girişi onaylandı."
        conn.execute(
            """
            INSERT INTO gate_audit_logs (
                ticket_code, event_id, seat_code, result, detail, scanned_payload, scanned_at
            )
            VALUES (?, ?, ?, 'VALID', ?, ?, ?)
            """,
            (ticket_code, event_id, seat_code, detail, cleaned_payload, now_iso),
        )
        conn.execute(
            """
            INSERT INTO state_transitions (
                event_id, event_title, seat_code, ticket_code,
                from_state, to_state, actor, detail, created_at
            )
            VALUES (?, ?, ?, ?, 'SOLD', 'CHECKED_IN', 'GATE', ?, ?)
            """,
            (event_id, event_title, seat_code, ticket_code, detail, now_iso),
        )

    return _build_verify_response(
        result="VALID",
        valid=True,
        detail=detail,
        scanned_at=now_iso,
        ticket_code=ticket_code,
        event_id=event_id,
        event_title=event_title,
        venue=venue,
        seat_code=seat_code,
        category=category,
        buyer_name=buyer_name,
        buyer_email=buyer_email,
        checked_in_at=now_iso,
    )


def list_gate_logs(
    db_path: Path,
    limit: int = 100,
    event_id: int | None = None,
    result: str | None = None,
) -> list[dict[str, Any]]:
    """Kapı denetim kayıtlarını en yeniden eskiye etkinlik adıyla listeler."""
    with read_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT
                g.id,
                g.ticket_code,
                g.event_id,
                e.title AS event_title,
                g.seat_code,
                g.result,
                g.detail,
                g.scanned_payload,
                g.scanned_at
            FROM gate_audit_logs g
            LEFT JOIN events e ON e.id = g.event_id
            WHERE (? IS NULL OR g.event_id = ?)
              AND (? IS NULL OR g.result = ?)
            ORDER BY g.id DESC
            LIMIT ?
            """,
            (event_id, event_id, result, result, limit),
        ).fetchall()
    return [dict(row) for row in rows]


def list_state_transitions(
    db_path: Path,
    limit: int = 100,
    event_id: int | None = None,
) -> list[dict[str, Any]]:
    """Koltuk ve bilet durum geçişlerini en yeniden eskiye listeler."""
    with read_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT
                id,
                event_id,
                event_title,
                seat_code,
                ticket_code,
                from_state,
                to_state,
                actor,
                detail,
                created_at
            FROM state_transitions
            WHERE (? IS NULL OR event_id = ?)
            ORDER BY id DESC
            LIMIT ?
            """,
            (event_id, event_id, limit),
        ).fetchall()
    return [dict(row) for row in rows]


def get_operations_metrics(
    db_path: Path,
    event_id: int | None = None,
) -> dict[str, Any]:
    """Canlı doluluk, gelir, kapı girişi ve etkinlik kırılım metriklerini hesaplar."""
    cleanup_expired_locks(db_path)

    with read_connection(db_path) as conn:
        event_rows = conn.execute(EVENT_METRICS_SQL, (event_id, event_id)).fetchall()
        gate_row = conn.execute(
            """
            SELECT
                COUNT(*) AS gate_scans_total,
                COALESCE(SUM(CASE WHEN result = 'VALID' THEN 1 ELSE 0 END), 0) AS gate_valid_count,
                COALESCE(
                    SUM(CASE WHEN result != 'VALID' THEN 1 ELSE 0 END),
                    0
                ) AS gate_rejected_count
            FROM gate_audit_logs
            WHERE (? IS NULL OR event_id = ?)
            """,
            (event_id, event_id),
        ).fetchone()

    events_breakdown: list[dict[str, Any]] = []
    for row in event_rows:
        total_seats = int(row["total_seats"])
        sold_seats = int(row["sold_seats"])
        checked_in_count = int(row["checked_in_count"])
        occupancy_rate = round((sold_seats / total_seats) * 100, 1) if total_seats > 0 else 0.0
        checkin_rate = round((checked_in_count / sold_seats) * 100, 1) if sold_seats > 0 else 0.0
        events_breakdown.append(
            {
                "event_id": int(row["event_id"]),
                "title": str(row["title"]),
                "category": str(row["category"]),
                "venue": str(row["venue"]),
                "event_date": str(row["event_date"]),
                "total_seats": total_seats,
                "available_seats": int(row["available_seats"]),
                "locked_seats": int(row["locked_seats"]),
                "sold_seats": sold_seats,
                "checked_in_count": checked_in_count,
                "cancelled_tickets_count": int(row["cancelled_tickets_count"]),
                "revenue_tl": int(row["revenue_tl"]),
                "occupancy_rate": occupancy_rate,
                "checkin_rate": checkin_rate,
            }
        )

    total_seats_sum = sum(item["total_seats"] for item in events_breakdown)
    available_seats_sum = sum(item["available_seats"] for item in events_breakdown)
    locked_seats_sum = sum(item["locked_seats"] for item in events_breakdown)
    sold_seats_sum = sum(item["sold_seats"] for item in events_breakdown)
    checked_in_sum = sum(item["checked_in_count"] for item in events_breakdown)
    cancelled_sum = sum(item["cancelled_tickets_count"] for item in events_breakdown)
    revenue_sum = sum(item["revenue_tl"] for item in events_breakdown)

    return {
        "total_events": len(events_breakdown),
        "total_seats": total_seats_sum,
        "available_seats": available_seats_sum,
        "locked_seats": locked_seats_sum,
        "sold_seats": sold_seats_sum,
        "checked_in_count": checked_in_sum,
        "cancelled_tickets_count": cancelled_sum,
        "total_revenue_tl": revenue_sum,
        "occupancy_rate": (
            round((sold_seats_sum / total_seats_sum) * 100, 1) if total_seats_sum > 0 else 0.0
        ),
        "checkin_rate": (
            round((checked_in_sum / sold_seats_sum) * 100, 1) if sold_seats_sum > 0 else 0.0
        ),
        "gate_scans_total": int(gate_row["gate_scans_total"]) if gate_row else 0,
        "gate_valid_count": int(gate_row["gate_valid_count"]) if gate_row else 0,
        "gate_rejected_count": int(gate_row["gate_rejected_count"]) if gate_row else 0,
        "events": events_breakdown,
    }
