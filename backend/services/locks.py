"""Atomik çoklu koltuk kilitleme, çözme ve süresi dolan kilit temizleme servisi."""

import json
import sqlite3
import uuid
from datetime import timedelta
from pathlib import Path
from typing import Any

from backend.config import MAX_SEATS_PER_LOCK
from backend.database import (
    format_utc_iso,
    get_lock_ttl,
    read_connection,
    utc_now,
    utc_now_iso,
    write_transaction,
)


class LockServiceError(Exception):
    """Koltuk kilitleme iş kuralları için temel servis hatası."""

    def __init__(self, detail: str, status_code: int) -> None:
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


class LockNotFoundError(LockServiceError):
    """Etkinlik veya koltuk kaydı bulunamadığında fırlatılır."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail=detail, status_code=404)


class SeatLimitError(LockServiceError):
    """Sepetteki en çok dört koltuk sınırı aşıldığında fırlatılır."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail=detail, status_code=400)


class SeatConflictError(LockServiceError):
    """Seçilen koltuklardan en az biri başka kullanıcıca tutulduğunda fırlatılır."""

    def __init__(self, detail: str, conflicting_seat_codes: list[str]) -> None:
        super().__init__(detail=detail, status_code=409)
        self.conflicting_seat_codes = conflicting_seat_codes


def release_expired_locks(conn: sqlite3.Connection, now_iso: str | None = None) -> int:
    """Aktif yazma işleminde süresi dolan kilitleri çözer ve geçiş günlüğü yazar."""
    current_iso = now_iso or utc_now_iso()
    expired_rows = conn.execute(
        """
        SELECT s.id, s.event_id, s.seat_code, e.title AS event_title
        FROM seats s
        JOIN events e ON e.id = s.event_id
        WHERE s.status = 'LOCKED'
          AND s.lock_expires_at IS NOT NULL
          AND s.lock_expires_at <= ?
        ORDER BY s.id ASC
        """,
        (current_iso,),
    ).fetchall()

    if not expired_rows:
        return 0

    # [IS-MANTIGI] Süresi dolan tüm koltuklar atomik olarak yeniden satışa açılır
    conn.executemany(
        """
        UPDATE seats
        SET status = 'AVAILABLE',
            lock_token = NULL,
            lock_expires_at = NULL,
            updated_at = ?
        WHERE id = ?
        """,
        [(current_iso, int(row["id"])) for row in expired_rows],
    )
    conn.executemany(
        """
        INSERT INTO state_transitions (
            event_id, event_title, seat_code, ticket_code,
            from_state, to_state, actor, detail, created_at
        )
        VALUES (?, ?, ?, NULL, 'LOCKED', 'EXPIRED', 'SYSTEM', ?, ?)
        """,
        [
            (
                int(row["event_id"]),
                str(row["event_title"]),
                str(row["seat_code"]),
                "Koltuk kilidi süresi dolduğu için otomatik çözüldü",
                current_iso,
            )
            for row in expired_rows
        ],
    )
    return len(expired_rows)


def cleanup_expired_locks(db_path: Path) -> int:
    """Süresi dolmuş kilit varsa yazma işlemi açıp temizler, yoksa hızlı döner."""
    check_iso = utc_now_iso()
    with read_connection(db_path) as conn:
        has_expired = conn.execute(
            """
            SELECT 1
            FROM seats
            WHERE status = 'LOCKED'
              AND lock_expires_at IS NOT NULL
              AND lock_expires_at <= ?
            LIMIT 1
            """,
            (check_iso,),
        ).fetchone()

    if has_expired is None:
        return 0

    with write_transaction(db_path) as conn:
        return release_expired_locks(conn, utc_now_iso())


def lock_seats(
    db_path: Path,
    event_id: int,
    seat_ids: list[int],
    lock_token: str | None = None,
) -> dict[str, Any]:
    """En çok dört koltuğu BEGIN IMMEDIATE içinde atomik olarak kilitler."""
    unique_seat_ids = list(dict.fromkeys(seat_ids))
    if not unique_seat_ids or len(unique_seat_ids) > MAX_SEATS_PER_LOCK:
        raise SeatLimitError(f"Tek seferde 1 ile {MAX_SEATS_PER_LOCK} arası koltuk seçilebilir.")

    with write_transaction(db_path) as conn:
        now_dt = utc_now()
        now_iso = format_utc_iso(now_dt)

        # [IS-MANTIGI] Kilit alma öncesi süresi dolan koltuklar temizlenir
        release_expired_locks(conn, now_iso)

        event_row = conn.execute(
            "SELECT id, title FROM events WHERE id = ?",
            (event_id,),
        ).fetchone()
        if event_row is None:
            raise LockNotFoundError(f"Etkinlik bulunamadı: {event_id}")

        requested_seats = conn.execute(
            """
            SELECT id, event_id, row_label, seat_number, seat_code,
                   category, price, status, lock_token, lock_expires_at
            FROM seats
            WHERE event_id = ?
              AND id IN (SELECT value FROM json_each(?))
            ORDER BY row_label ASC, seat_number ASC
            """,
            (event_id, json.dumps(unique_seat_ids)),
        ).fetchall()
        if len(requested_seats) != len(unique_seat_ids):
            raise LockNotFoundError("Seçilen koltuklardan biri bu etkinlikte bulunamadı.")

        token = (lock_token or "").strip() or str(uuid.uuid4())

        existing_rows = conn.execute(
            """
            SELECT id, lock_expires_at
            FROM seats
            WHERE event_id = ? AND status = 'LOCKED' AND lock_token = ?
            """,
            (event_id, token),
        ).fetchall()
        existing_ids = {int(row["id"]) for row in existing_rows}
        combined_ids = sorted(existing_ids | set(unique_seat_ids))

        # [IS-MANTIGI] Aynı kilit anahtarıyla sepette en çok dört koltuk tutulabilir
        if len(combined_ids) > MAX_SEATS_PER_LOCK:
            raise SeatLimitError(
                f"Bir sepette en çok {MAX_SEATS_PER_LOCK} koltuk kilitlenebilir."
            )

        conflicting_codes = [
            str(seat["seat_code"])
            for seat in requested_seats
            if seat["status"] == "SOLD"
            or (seat["status"] == "LOCKED" and seat["lock_token"] != token)
        ]
        if conflicting_codes:
            raise SeatConflictError(
                detail="Seçilen koltuklardan bazıları artık müsait değil.",
                conflicting_seat_codes=conflicting_codes,
            )

        ttl_seconds = get_lock_ttl(conn)
        fresh_expires_at = format_utc_iso(now_dt + timedelta(seconds=ttl_seconds))
        existing_expiries = [
            str(row["lock_expires_at"])
            for row in existing_rows
            if row["lock_expires_at"] is not None
        ]
        expires_at = min(existing_expiries) if existing_expiries else fresh_expires_at

        newly_locked_seats = [seat for seat in requested_seats if seat["status"] == "AVAILABLE"]

        if newly_locked_seats:
            conn.executemany(
                """
                UPDATE seats
                SET status = 'LOCKED',
                    lock_token = ?,
                    lock_expires_at = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                [
                    (token, expires_at, now_iso, int(seat["id"]))
                    for seat in newly_locked_seats
                ],
            )

        if newly_locked_seats:
            event_title = str(event_row["title"])
            conn.executemany(
                """
                INSERT INTO state_transitions (
                    event_id, event_title, seat_code, ticket_code,
                    from_state, to_state, actor, detail, created_at
                )
                VALUES (?, ?, ?, NULL, 'AVAILABLE', 'LOCKED', 'USER', ?, ?)
                """,
                [
                    (
                        event_id,
                        event_title,
                        str(seat["seat_code"]),
                        f"Koltuk {ttl_seconds} sn süreyle kilitlendi",
                        now_iso,
                    )
                    for seat in newly_locked_seats
                ],
            )

        locked_rows = conn.execute(
            """
            SELECT id, event_id, row_label, seat_number, seat_code,
                   category, price, status, lock_token, lock_expires_at
            FROM seats
            WHERE event_id = ? AND status = 'LOCKED' AND lock_token = ?
            ORDER BY row_label ASC, seat_number ASC
            """,
            (event_id, token),
        ).fetchall()

    return {
        "lock_token": token,
        "event_id": event_id,
        "expires_at": expires_at,
        "ttl_seconds": ttl_seconds,
        "server_time": now_iso,
        "seats": [dict(row) for row in locked_rows],
    }


def release_lock(
    db_path: Path,
    lock_token: str,
    seat_id: int | None = None,
) -> dict[str, Any]:
    """Verilen anahtara ait tek koltuğu veya tüm kilitli koltukları çözer."""
    with write_transaction(db_path) as conn:
        now_iso = utc_now_iso()
        release_expired_locks(conn, now_iso)

        if seat_id is not None:
            matching_rows = conn.execute(
                """
                SELECT s.id, s.event_id, s.seat_code, e.title AS event_title
                FROM seats s
                JOIN events e ON e.id = s.event_id
                WHERE s.status = 'LOCKED' AND s.lock_token = ? AND s.id = ?
                ORDER BY s.row_label ASC, s.seat_number ASC
                """,
                (lock_token, seat_id),
            ).fetchall()
        else:
            matching_rows = conn.execute(
                """
                SELECT s.id, s.event_id, s.seat_code, e.title AS event_title
                FROM seats s
                JOIN events e ON e.id = s.event_id
                WHERE s.status = 'LOCKED' AND s.lock_token = ?
                ORDER BY s.row_label ASC, s.seat_number ASC
                """,
                (lock_token,),
            ).fetchall()

        if matching_rows:
            conn.executemany(
                """
                UPDATE seats
                SET status = 'AVAILABLE',
                    lock_token = NULL,
                    lock_expires_at = NULL,
                    updated_at = ?
                WHERE id = ?
                """,
                [(now_iso, int(row["id"])) for row in matching_rows],
            )
            conn.executemany(
                """
                INSERT INTO state_transitions (
                    event_id, event_title, seat_code, ticket_code,
                    from_state, to_state, actor, detail, created_at
                )
                VALUES (?, ?, ?, NULL, 'LOCKED', 'AVAILABLE', 'USER', ?, ?)
                """,
                [
                    (
                        int(row["event_id"]),
                        str(row["event_title"]),
                        str(row["seat_code"]),
                        "Kullanıcı koltuk kilidini çözdü",
                        now_iso,
                    )
                    for row in matching_rows
                ],
            )

    return {
        "lock_token": lock_token,
        "released_count": len(matching_rows),
        "released_seat_codes": [str(row["seat_code"]) for row in matching_rows],
    }
