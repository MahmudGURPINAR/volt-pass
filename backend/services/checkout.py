"""İdempotent ödeme simülasyonu, bilet listeleme, SVG QR ve bilet iptal servisi."""

import hashlib
import hmac
import json
import sqlite3
from pathlib import Path
from typing import Any

from backend.database import read_connection, utc_now_iso, write_transaction
from backend.services.locks import release_expired_locks
from backend.services.qr import generate_ticket_code, render_qr_svg, sign_qr_payload

FAILURE_SCENARIO_DETAILS: dict[str, tuple[str, str]] = {
    "INSUFFICIENT_FUNDS": (
        "FAILED",
        "Yetersiz bakiye nedeniyle ödeme reddedildi; koltuk kilidi çözüldü.",
    ),
    "TIMEOUT": (
        "FAILED",
        "Ödeme sağlayıcı zaman aşımına uğradı; koltuk kilidi çözüldü.",
    ),
    "USER_CANCELLED": (
        "CANCELLED",
        "Ödeme kullanıcı tarafından iptal edildi; koltuk kilidi çözüldü.",
    ),
}

TICKET_SELECT_SQL = """
SELECT
    t.id,
    t.ticket_code,
    t.order_id,
    t.event_id,
    e.title AS event_title,
    e.category AS event_category,
    e.venue,
    e.event_date,
    t.seat_id,
    t.seat_code,
    t.row_label,
    t.seat_number,
    t.category,
    t.price,
    t.buyer_name,
    t.buyer_email,
    t.qr_payload,
    t.status,
    t.checked_in_at,
    t.cancelled_at,
    t.created_at
FROM tickets t
JOIN events e ON e.id = t.event_id
"""


class CheckoutServiceError(Exception):
    """Ödeme ve bilet yaşam döngüsü kuralları için temel servis hatası."""

    def __init__(self, detail: str, status_code: int) -> None:
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


class CheckoutNotFoundError(CheckoutServiceError):
    """Etkinlik veya bilet kaydı bulunamadığında fırlatılır."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail=detail, status_code=404)


class CheckoutConflictError(CheckoutServiceError):
    """Geçersiz kilit veya çakışan bilet durumunda fırlatılır."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail=detail, status_code=409)


def _format_ticket_dict(
    row: sqlite3.Row | dict[str, Any],
    include_qr_svg: bool = True,
) -> dict[str, Any]:
    data = dict(row)
    ticket_code = str(data["ticket_code"])
    qr_payload = str(data["qr_payload"])
    data["qr_svg"] = render_qr_svg(qr_payload) if include_qr_svg else None
    data["qr_svg_url"] = f"/api/tickets/{ticket_code}/qr.svg"
    return data


def _compute_checkout_request_hash(
    event_id: int,
    lock_token: str,
    buyer_name: str,
    buyer_email: str,
    scenario: str,
) -> str:
    canonical = json.dumps(
        {
            "event_id": event_id,
            "lock_token": lock_token,
            "buyer_name": buyer_name,
            "buyer_email": buyer_email,
            "scenario": scenario,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def execute_checkout(
    db_path: Path,
    idempotency_key: str,
    event_id: int,
    lock_token: str,
    buyer_name: str,
    buyer_email: str,
    scenario: str,
) -> tuple[int, dict[str, Any], bool]:
    """İdempotent ödeme akışını yürütür ve yanıtın tekrar olup olmadığını döndürür."""
    request_hash = _compute_checkout_request_hash(
        event_id=event_id,
        lock_token=lock_token,
        buyer_name=buyer_name,
        buyer_email=buyer_email,
        scenario=scenario,
    )
    with write_transaction(db_path) as conn:
        # Aynı Idempotency-Key tekrarı yeni kayıt açmadan ilk yanıtı döner
        existing_order = conn.execute(
            """
            SELECT status, response_json, request_hash,
                   event_id, lock_token, buyer_name, buyer_email, scenario
            FROM orders
            WHERE idempotency_key = ?
            """,
            (idempotency_key,),
        ).fetchone()
        if existing_order is not None:
            stored_hash = existing_order["request_hash"]
            expected_hash = (
                str(stored_hash)
                if stored_hash is not None
                else _compute_checkout_request_hash(
                    event_id=int(existing_order["event_id"]),
                    lock_token=str(existing_order["lock_token"]),
                    buyer_name=str(existing_order["buyer_name"]),
                    buyer_email=str(existing_order["buyer_email"]),
                    scenario=str(existing_order["scenario"]),
                )
            )
            if not hmac.compare_digest(expected_hash, request_hash):
                raise CheckoutConflictError(
                    "Aynı Idempotency-Key farklı bir ödeme isteği gövdesiyle yeniden kullanılamaz."
                )
            replay_status = 201 if existing_order["status"] == "PAID" else 200
            return replay_status, json.loads(str(existing_order["response_json"])), True

        now_iso = utc_now_iso()
        release_expired_locks(conn, now_iso)

        event_row = conn.execute(
            "SELECT id, title, category, venue, event_date FROM events WHERE id = ?",
            (event_id,),
        ).fetchone()
        if event_row is None:
            raise CheckoutNotFoundError(f"Etkinlik bulunamadı: {event_id}")

        locked_seats = conn.execute(
            """
            SELECT id, row_label, seat_number, seat_code, category, price
            FROM seats
            WHERE event_id = ? AND status = 'LOCKED' AND lock_token = ?
            ORDER BY row_label ASC, seat_number ASC
            """,
            (event_id, lock_token),
        ).fetchall()
        if not locked_seats:
            raise CheckoutConflictError("Kilit süresi dolmuş veya geçersiz kilit anahtarı.")

        total_amount = sum(int(seat["price"]) for seat in locked_seats)
        seat_codes = [str(seat["seat_code"]) for seat in locked_seats]
        event_title = str(event_row["title"])

        if scenario == "SUCCESS":
            order_cursor = conn.execute(
                """
                INSERT INTO orders (
                    idempotency_key, request_hash, event_id, lock_token, buyer_name, buyer_email,
                    scenario, status, total_amount, seat_codes_json, response_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, 'PAID', ?, ?, '{}', ?)
                """,
                (
                    idempotency_key,
                    request_hash,
                    event_id,
                    lock_token,
                    buyer_name,
                    buyer_email,
                    scenario,
                    total_amount,
                    json.dumps(seat_codes),
                    now_iso,
                ),
            )
            order_id = int(order_cursor.lastrowid)

            created_tickets: list[dict[str, Any]] = []
            for seat in locked_seats:
                seat_id = int(seat["id"])
                seat_code = str(seat["seat_code"])
                seat_cursor = conn.execute(
                    """
                    UPDATE seats
                    SET status = 'SOLD',
                        lock_token = NULL,
                        lock_expires_at = NULL,
                        updated_at = ?
                    WHERE id = ? AND status = 'LOCKED' AND lock_token = ?
                    """,
                    (now_iso, seat_id, lock_token),
                )
                if seat_cursor.rowcount != 1:
                    raise CheckoutConflictError("Koltuk durumu ödeme sırasında değişti.")

                ticket_code = generate_ticket_code(conn)
                qr_payload = sign_qr_payload(ticket_code, event_id, seat_code)
                ticket_cursor = conn.execute(
                    """
                    INSERT INTO tickets (
                        ticket_code, order_id, event_id, seat_id, seat_code,
                        row_label, seat_number, category, price,
                        buyer_name, buyer_email, qr_payload, status, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'VALID', ?)
                    """,
                    (
                        ticket_code,
                        order_id,
                        event_id,
                        seat_id,
                        seat_code,
                        str(seat["row_label"]),
                        int(seat["seat_number"]),
                        str(seat["category"]),
                        int(seat["price"]),
                        buyer_name,
                        buyer_email,
                        qr_payload,
                        now_iso,
                    ),
                )
                ticket_id = int(ticket_cursor.lastrowid)

                conn.execute(
                    """
                    INSERT INTO state_transitions (
                        event_id, event_title, seat_code, ticket_code,
                        from_state, to_state, actor, detail, created_at
                    )
                    VALUES (?, ?, ?, ?, 'LOCKED', 'SOLD', 'PAYMENT', ?, ?)
                    """,
                    (
                        event_id,
                        event_title,
                        seat_code,
                        ticket_code,
                        f"Ödeme onaylandı, bilet üretildi ({ticket_code})",
                        now_iso,
                    ),
                )

                created_tickets.append(
                    _format_ticket_dict(
                        {
                            "id": ticket_id,
                            "ticket_code": ticket_code,
                            "order_id": order_id,
                            "event_id": event_id,
                            "event_title": event_title,
                            "event_category": str(event_row["category"]),
                            "venue": str(event_row["venue"]),
                            "event_date": str(event_row["event_date"]),
                            "seat_id": seat_id,
                            "seat_code": seat_code,
                            "row_label": str(seat["row_label"]),
                            "seat_number": int(seat["seat_number"]),
                            "category": str(seat["category"]),
                            "price": int(seat["price"]),
                            "buyer_name": buyer_name,
                            "buyer_email": buyer_email,
                            "qr_payload": qr_payload,
                            "status": "VALID",
                            "checked_in_at": None,
                            "cancelled_at": None,
                            "created_at": now_iso,
                        }
                    )
                )

            response_dict: dict[str, Any] = {
                "order_id": order_id,
                "idempotency_key": idempotency_key,
                "event_id": event_id,
                "scenario": scenario,
                "status": "PAID",
                "message": "Ödeme onaylandı ve imzalı biletleriniz oluşturuldu.",
                "total_amount": total_amount,
                "seat_codes": seat_codes,
                "released_seat_codes": [],
                "tickets": created_tickets,
                "created_at": now_iso,
            }
            conn.execute(
                "UPDATE orders SET response_json = ? WHERE id = ?",
                (json.dumps(response_dict, ensure_ascii=False), order_id),
            )
            return 201, response_dict, False

        # Başarısız veya iptal ödemede kilitli koltuklar anında serbest kalır
        order_status, failure_message = FAILURE_SCENARIO_DETAILS[scenario]
        conn.execute(
            """
            UPDATE seats
            SET status = 'AVAILABLE',
                lock_token = NULL,
                lock_expires_at = NULL,
                updated_at = ?
            WHERE event_id = ? AND status = 'LOCKED' AND lock_token = ?
            """,
            (now_iso, event_id, lock_token),
        )
        conn.executemany(
            """
            INSERT INTO state_transitions (
                event_id, event_title, seat_code, ticket_code,
                from_state, to_state, actor, detail, created_at
            )
            VALUES (?, ?, ?, NULL, 'LOCKED', 'AVAILABLE', 'PAYMENT', ?, ?)
            """,
            [
                (event_id, event_title, code, failure_message, now_iso)
                for code in seat_codes
            ],
        )

        order_cursor = conn.execute(
            """
            INSERT INTO orders (
                idempotency_key, request_hash, event_id, lock_token, buyer_name, buyer_email,
                scenario, status, total_amount, seat_codes_json, response_json, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '{}', ?)
            """,
            (
                idempotency_key,
                request_hash,
                event_id,
                lock_token,
                buyer_name,
                buyer_email,
                scenario,
                order_status,
                total_amount,
                json.dumps(seat_codes),
                now_iso,
            ),
        )
        order_id = int(order_cursor.lastrowid)

        response_dict = {
            "order_id": order_id,
            "idempotency_key": idempotency_key,
            "event_id": event_id,
            "scenario": scenario,
            "status": order_status,
            "message": failure_message,
            "total_amount": total_amount,
            "seat_codes": seat_codes,
            "released_seat_codes": seat_codes,
            "tickets": [],
            "created_at": now_iso,
        }
        conn.execute(
            "UPDATE orders SET response_json = ? WHERE id = ?",
            (json.dumps(response_dict, ensure_ascii=False), order_id),
        )
        return 200, response_dict, False


def process_checkout(
    db_path: Path,
    idempotency_key: str,
    event_id: int,
    lock_token: str,
    buyer_name: str,
    buyer_email: str,
    scenario: str,
) -> tuple[int, dict[str, Any]]:
    """İdempotent ödeme akışını BEGIN IMMEDIATE içinde atomik yürütür."""
    http_status, response_dict, _ = execute_checkout(
        db_path=db_path,
        idempotency_key=idempotency_key,
        event_id=event_id,
        lock_token=lock_token,
        buyer_name=buyer_name,
        buyer_email=buyer_email,
        scenario=scenario,
    )
    return http_status, response_dict


def list_tickets(
    db_path: Path,
    event_id: int | None = None,
    status_filter: str | None = None,
    limit: int = 50,
    offset: int = 0,
    include_qr_svg: bool = False,
) -> list[dict[str, Any]]:
    """Biletleri etkinlik bilgileriyle en yeniden eskiye sayfalı listeler."""
    query = (
        TICKET_SELECT_SQL
        + """
        WHERE (? IS NULL OR t.event_id = ?)
          AND (? IS NULL OR t.status = ?)
        ORDER BY t.id DESC
        LIMIT ? OFFSET ?
        """
    )
    with read_connection(db_path) as conn:
        rows = conn.execute(
            query,
            (event_id, event_id, status_filter, status_filter, limit, offset),
        ).fetchall()
    return [_format_ticket_dict(row, include_qr_svg=include_qr_svg) for row in rows]


def get_ticket_qr_svg(db_path: Path, ticket_code: str) -> tuple[str, str]:
    """Bilet kodu için indirilebilir SVG QR içeriğini üretir."""
    with read_connection(db_path) as conn:
        row = conn.execute(
            "SELECT ticket_code, qr_payload FROM tickets WHERE ticket_code = ?",
            (ticket_code,),
        ).fetchone()
    if row is None:
        raise CheckoutNotFoundError(f"Bilet bulunamadı: {ticket_code}")
    return str(row["ticket_code"]), render_qr_svg(str(row["qr_payload"]))


def cancel_ticket(db_path: Path, ticket_code: str) -> dict[str, Any]:
    """Geçerli bileti atomik olarak iptal eder ve koltuğu yeniden satışa açar."""
    select_by_code = TICKET_SELECT_SQL + "WHERE t.ticket_code = ?"
    with write_transaction(db_path) as conn:
        ticket_row = conn.execute(select_by_code, (ticket_code,)).fetchone()
        if ticket_row is None:
            raise CheckoutNotFoundError(f"Bilet bulunamadı: {ticket_code}")

        current_status = str(ticket_row["status"])
        if current_status == "CANCELLED":
            raise CheckoutConflictError("Bu bilet zaten iptal edilmiş.")
        if current_status == "CHECKED_IN":
            raise CheckoutConflictError("Giriş yapılmış bilet iptal edilemez.")

        now_iso = utc_now_iso()
        conn.execute(
            """
            UPDATE tickets
            SET status = 'CANCELLED',
                cancelled_at = ?
            WHERE id = ?
            """,
            (now_iso, int(ticket_row["id"])),
        )
        conn.execute(
            """
            UPDATE seats
            SET status = 'AVAILABLE',
                lock_token = NULL,
                lock_expires_at = NULL,
                updated_at = ?
            WHERE id = ?
            """,
            (now_iso, int(ticket_row["seat_id"])),
        )
        conn.execute(
            """
            INSERT INTO state_transitions (
                event_id, event_title, seat_code, ticket_code,
                from_state, to_state, actor, detail, created_at
            )
            VALUES (?, ?, ?, ?, 'SOLD', 'CANCELLED', 'USER', ?, ?)
            """,
            (
                int(ticket_row["event_id"]),
                str(ticket_row["event_title"]),
                str(ticket_row["seat_code"]),
                ticket_code,
                "Bilet iptal edildi ve koltuk yeniden satışa açıldı",
                now_iso,
            ),
        )

        updated_row = conn.execute(select_by_code, (ticket_code,)).fetchone()

    if updated_row is None:
        raise CheckoutNotFoundError(f"Bilet bulunamadı: {ticket_code}")
    return _format_ticket_dict(updated_row)
