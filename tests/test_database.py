"""SQLite WAL ayarları, şema, boş başlangıç etkinlikleri ve sağlık ucu testleri."""

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.config import DEFAULT_LOCK_TTL_SECONDS
from backend.database import init_db, read_connection, write_transaction


def test_sqlite_pragmas_and_wal_mode(db_path: Path) -> None:
    """Bağlantıda WAL, foreign_keys, synchronous ve busy_timeout etkin olmalıdır."""
    init_db(db_path)

    with read_connection(db_path) as conn:
        journal_mode = str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower()
        foreign_keys = int(conn.execute("PRAGMA foreign_keys").fetchone()[0])
        busy_timeout = int(conn.execute("PRAGMA busy_timeout").fetchone()[0])
        synchronous = int(conn.execute("PRAGMA synchronous").fetchone()[0])

    assert journal_mode == "wal"
    assert foreign_keys == 1
    assert busy_timeout == 5000
    assert synchronous == 1


def test_schema_tables_and_indexes_exist(db_path: Path) -> None:
    """Yedi tablo ve beklenen tüm indeksler eksiksiz oluşturulmalıdır."""
    init_db(db_path)

    with read_connection(db_path) as conn:
        tables = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        indexes = {
            row["name"]: row["sql"]
            for row in conn.execute(
                "SELECT name, sql FROM sqlite_master WHERE type = 'index' AND sql IS NOT NULL"
            ).fetchall()
        }

    expected_tables = {
        "app_settings",
        "events",
        "seats",
        "orders",
        "tickets",
        "gate_audit_logs",
        "state_transitions",
    }
    assert tables == expected_tables

    expected_indexes = {
        "idx_seats_event_status",
        "idx_seats_lock_token",
        "idx_tickets_event_id",
        "idx_tickets_status",
        "idx_tickets_active_seat",
    }
    assert expected_indexes.issubset(indexes.keys())
    assert "WHERE status != 'CANCELLED'" in str(indexes["idx_tickets_active_seat"])


def test_seed_events_tiers_prices_and_zero_sales(db_path: Path) -> None:
    """Üç boş etkinlik doğru koltuk sayısı, kademe ve TL fiyatları ile oluşmalıdır."""
    init_db(db_path)

    with read_connection(db_path) as conn:
        events = conn.execute("SELECT * FROM events ORDER BY id ASC").fetchall()
        assert len(events) == 3

        expected_specs = [
            {
                "title": "Voltaj Akustik Gecesi",
                "category": "Konser",
                "venue": "Zorlu PSM Ana Sahne",
                "rows_count": 7,
                "cols_count": 10,
                "total_seats": 70,
                "tiers": {"VIP": (20, 2400), "STANDARD": (30, 1450), "BALCONY": (20, 850)},
            },
            {
                "title": "İstanbul Sistem Mühendisliği Zirvesi",
                "category": "Teknoloji Zirvesi",
                "venue": "Haliç Kongre Merkezi",
                "rows_count": 6,
                "cols_count": 10,
                "total_seats": 60,
                "tiers": {"VIP": (20, 3200), "STANDARD": (20, 1800), "BALCONY": (20, 950)},
            },
            {
                "title": "Gece Yarısı Sahnesi",
                "category": "Tiyatro",
                "venue": "DasDas Büyük Salon",
                "rows_count": 8,
                "cols_count": 10,
                "total_seats": 80,
                "tiers": {"VIP": (20, 1600), "STANDARD": (40, 950), "BALCONY": (20, 550)},
            },
        ]

        total_seats = 0
        for event, spec in zip(events, expected_specs, strict=True):
            assert event["title"] == spec["title"]
            assert event["category"] == spec["category"]
            assert event["venue"] == spec["venue"]
            assert event["rows_count"] == spec["rows_count"]
            assert event["cols_count"] == spec["cols_count"]

            seats = conn.execute(
                "SELECT category, price, status, lock_token, lock_expires_at "
                "FROM seats WHERE event_id = ?",
                (event["id"],),
            ).fetchall()
            assert len(seats) == spec["total_seats"]
            total_seats += len(seats)

            assert all(seat["status"] == "AVAILABLE" for seat in seats)
            assert all(seat["lock_token"] is None for seat in seats)
            assert all(seat["lock_expires_at"] is None for seat in seats)

            for category, (expected_count, expected_price) in spec["tiers"].items():
                category_seats = [seat for seat in seats if seat["category"] == category]
                assert len(category_seats) == expected_count
                assert all(seat["price"] == expected_price for seat in category_seats)

        assert total_seats == 210

        # [VERI] İlk açılışta hiçbir sahte satış, bilet veya günlük kaydı olmamalıdır
        assert int(conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]) == 0
        assert int(conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]) == 0
        assert int(conn.execute("SELECT COUNT(*) FROM gate_audit_logs").fetchone()[0]) == 0
        assert int(conn.execute("SELECT COUNT(*) FROM state_transitions").fetchone()[0]) == 0


def test_init_db_is_idempotent(db_path: Path) -> None:
    """Veritabanı başlatma çağrısı yinelendiğinde kayıtlar çoğalmamalıdır."""
    init_db(db_path)
    init_db(db_path)

    with read_connection(db_path) as conn:
        events_count = int(conn.execute("SELECT COUNT(*) FROM events").fetchone()[0])
        seats_count = int(conn.execute("SELECT COUNT(*) FROM seats").fetchone()[0])
        ttl_value = conn.execute(
            "SELECT value FROM app_settings WHERE key = 'lock_ttl_seconds'"
        ).fetchone()["value"]

    assert events_count == 3
    assert seats_count == 210
    assert ttl_value == str(DEFAULT_LOCK_TTL_SECONDS)


def test_write_transaction_commit_and_rollback(db_path: Path) -> None:
    """BEGIN IMMEDIATE işlemi başarıda kaydetmeli, hatada tüm yazmayı geri almalıdır."""
    init_db(db_path)

    with write_transaction(db_path) as conn:
        conn.execute(
            """
            INSERT INTO app_settings (key, value, updated_at)
            VALUES ('sample_commit', 'ok', '2027-01-01T00:00:00+00:00')
            """
        )

    with read_connection(db_path) as conn:
        committed = conn.execute(
            "SELECT value FROM app_settings WHERE key = 'sample_commit'"
        ).fetchone()
    assert committed is not None
    assert committed["value"] == "ok"

    with pytest.raises(RuntimeError, match="forced failure"), write_transaction(db_path) as conn:
        conn.execute(
            """
            INSERT INTO app_settings (key, value, updated_at)
            VALUES ('sample_rollback', 'pending', '2027-01-01T00:00:00+00:00')
            """
        )
        raise RuntimeError("forced failure")

    with read_connection(db_path) as conn:
        rolled_back = conn.execute(
            "SELECT value FROM app_settings WHERE key = 'sample_rollback'"
        ).fetchone()
    assert rolled_back is None


def test_health_endpoint_returns_expected_summary(client: TestClient) -> None:
    """Sağlık ucu WAL modu, üç etkinlik ve varsayılan kilit süresini döndürmelidir."""
    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "volt-pass",
        "db_mode": "wal",
        "events_count": 3,
        "lock_ttl_seconds": DEFAULT_LOCK_TTL_SECONDS,
    }


def test_init_db_adds_request_hash_to_existing_orders_table(tmp_path: Path) -> None:
    """Eski şemalı orders tablosu açıldığında request_hash sütunu güvenle eklenmelidir."""
    legacy_db = tmp_path / "legacy.db"
    conn = sqlite3.connect(legacy_db)
    try:
        conn.execute(
            """
            CREATE TABLE orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                idempotency_key TEXT NOT NULL UNIQUE,
                event_id INTEGER NOT NULL,
                lock_token TEXT NOT NULL,
                buyer_name TEXT NOT NULL,
                buyer_email TEXT NOT NULL,
                scenario TEXT NOT NULL,
                status TEXT NOT NULL,
                total_amount INTEGER NOT NULL,
                seat_codes_json TEXT NOT NULL,
                response_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.commit()
    finally:
        conn.close()

    init_db(legacy_db)

    with read_connection(legacy_db) as check_conn:
        columns = {
            str(row["name"])
            for row in check_conn.execute("PRAGMA table_info(orders)").fetchall()
        }
    assert "request_hash" in columns
