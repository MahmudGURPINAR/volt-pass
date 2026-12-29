"""SQLite WAL bağlantıları, atomik işlemler, şema tanımı ve başlangıç verileri."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from backend.config import (
    ALLOWED_LOCK_TTLS,
    DEFAULT_LOCK_TTL_SECONDS,
    SQLITE_BUSY_TIMEOUT_MS,
    get_db_path,
)

# [VERI] Lexikografik karşılaştırma için sabit mikrosaniyeli UTC biçimi
UTC_TIMESTAMP_FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"

# [VERI] Yedi tabloluk çekirdek şema ve performans indeksleri
SCHEMA_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS app_settings (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        category TEXT NOT NULL,
        venue TEXT NOT NULL,
        event_date TEXT NOT NULL,
        rows_count INTEGER NOT NULL CHECK (rows_count BETWEEN 1 AND 26),
        cols_count INTEGER NOT NULL CHECK (cols_count BETWEEN 1 AND 20),
        vip_price INTEGER NOT NULL CHECK (vip_price > 0),
        standard_price INTEGER NOT NULL CHECK (standard_price > 0),
        balcony_price INTEGER NOT NULL CHECK (balcony_price > 0),
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS seats (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
        row_label TEXT NOT NULL,
        seat_number INTEGER NOT NULL,
        seat_code TEXT NOT NULL,
        category TEXT NOT NULL CHECK (category IN ('VIP', 'STANDARD', 'BALCONY')),
        price INTEGER NOT NULL CHECK (price > 0),
        status TEXT NOT NULL DEFAULT 'AVAILABLE' CHECK (status IN ('AVAILABLE', 'LOCKED', 'SOLD')),
        lock_token TEXT,
        lock_expires_at TEXT,
        updated_at TEXT NOT NULL,
        UNIQUE (event_id, seat_code)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_seats_event_status ON seats(event_id, status)",
    "CREATE INDEX IF NOT EXISTS idx_seats_lock_token ON seats(lock_token)",
    """
    CREATE TABLE IF NOT EXISTS orders (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        idempotency_key TEXT NOT NULL UNIQUE,
        request_hash TEXT,
        event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
        lock_token TEXT NOT NULL,
        buyer_name TEXT NOT NULL,
        buyer_email TEXT NOT NULL,
        scenario TEXT NOT NULL CHECK (
            scenario IN ('SUCCESS', 'INSUFFICIENT_FUNDS', 'TIMEOUT', 'USER_CANCELLED')
        ),
        status TEXT NOT NULL CHECK (status IN ('PAID', 'FAILED', 'CANCELLED')),
        total_amount INTEGER NOT NULL CHECK (total_amount >= 0),
        seat_codes_json TEXT NOT NULL,
        response_json TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS tickets (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ticket_code TEXT NOT NULL UNIQUE,
        order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
        event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
        seat_id INTEGER NOT NULL REFERENCES seats(id) ON DELETE CASCADE,
        seat_code TEXT NOT NULL,
        row_label TEXT NOT NULL,
        seat_number INTEGER NOT NULL,
        category TEXT NOT NULL,
        price INTEGER NOT NULL,
        buyer_name TEXT NOT NULL,
        buyer_email TEXT NOT NULL,
        qr_payload TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'VALID' CHECK (status IN ('VALID', 'CHECKED_IN', 'CANCELLED')),
        checked_in_at TEXT,
        cancelled_at TEXT,
        created_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_tickets_event_id ON tickets(event_id)",
    "CREATE INDEX IF NOT EXISTS idx_tickets_status ON tickets(status)",
    """
    CREATE UNIQUE INDEX IF NOT EXISTS idx_tickets_active_seat
    ON tickets(seat_id) WHERE status != 'CANCELLED'
    """,
    """
    CREATE TABLE IF NOT EXISTS gate_audit_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ticket_code TEXT,
        event_id INTEGER REFERENCES events(id) ON DELETE SET NULL,
        seat_code TEXT,
        result TEXT NOT NULL CHECK (
            result IN ('VALID', 'ALREADY_USED', 'INVALID_SIGNATURE', 'CANCELLED')
        ),
        detail TEXT NOT NULL,
        scanned_payload TEXT NOT NULL,
        scanned_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS state_transitions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        event_id INTEGER REFERENCES events(id) ON DELETE SET NULL,
        event_title TEXT NOT NULL,
        seat_code TEXT,
        ticket_code TEXT,
        from_state TEXT NOT NULL,
        to_state TEXT NOT NULL,
        actor TEXT NOT NULL,
        detail TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
)

# [VERI] İlk açılışta oluşturulan üç boş örnek etkinlik
SEED_EVENTS: tuple[dict[str, str | int], ...] = (
    {
        "title": "Voltaj Akustik Gecesi",
        "category": "Konser",
        "venue": "Zorlu PSM Ana Sahne",
        "event_date": "2027-02-14T20:30:00",
        "rows_count": 7,
        "cols_count": 10,
        "vip_price": 2400,
        "standard_price": 1450,
        "balcony_price": 850,
    },
    {
        "title": "İstanbul Sistem Mühendisliği Zirvesi",
        "category": "Teknoloji Zirvesi",
        "venue": "Haliç Kongre Merkezi",
        "event_date": "2027-03-10T09:30:00",
        "rows_count": 6,
        "cols_count": 10,
        "vip_price": 3200,
        "standard_price": 1800,
        "balcony_price": 950,
    },
    {
        "title": "Gece Yarısı Sahnesi",
        "category": "Tiyatro",
        "venue": "DasDas Büyük Salon",
        "event_date": "2027-02-26T20:00:00",
        "rows_count": 8,
        "cols_count": 10,
        "vip_price": 1600,
        "standard_price": 950,
        "balcony_price": 550,
    },
)


def utc_now() -> datetime:
    """Geçerli UTC tarih-saat nesnesini döndürür."""
    return datetime.now(UTC)


def format_utc_iso(value: datetime) -> str:
    """Tarih-saat nesnesini sabit mikrosaniyeli UTC ISO metnine çevirir."""
    return value.astimezone(UTC).strftime(UTC_TIMESTAMP_FORMAT)


def utc_now_iso() -> str:
    """Geçerli UTC zaman damgasını sabit mikrosaniyeli ISO metni olarak döndürür."""
    return format_utc_iso(utc_now())


def _resolve_db_path(db_path: Path | None) -> Path:
    return Path(db_path) if db_path is not None else get_db_path()


def _open_connection(db_path: Path) -> sqlite3.Connection:
    # [VERI] Önce busy_timeout, sonra NORMAL senkronizasyon ve yabancı anahtar açılır
    conn = sqlite3.connect(
        db_path,
        isolation_level=None,
        timeout=SQLITE_BUSY_TIMEOUT_MS / 1000,
    )
    conn.row_factory = sqlite3.Row
    try:
        conn.execute(f"PRAGMA busy_timeout = {SQLITE_BUSY_TIMEOUT_MS}")
        conn.execute("PRAGMA synchronous = NORMAL")
        conn.execute("PRAGMA foreign_keys = ON")
    except Exception:
        conn.close()
        raise
    return conn


@contextmanager
def read_connection(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    """Kısa ömürlü salt-okuma SQLite bağlantısı sağlar ve güvenle kapatır."""
    conn = _open_connection(_resolve_db_path(db_path))
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def write_transaction(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    """BEGIN IMMEDIATE ile atomik yazma işlemi yürütür ve bağlantıyı kapatır."""
    conn = _open_connection(_resolve_db_path(db_path))
    try:
        # [VERI] Eşzamanlı yazma yarışlarını önlemek için anında kilit alınır
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def _row_category_for_index(row_index: int, rows_count: int) -> str:
    # [IS-MANTIGI] Sıra sayısına göre VIP, Standart ve Balkon dağıtımı
    if rows_count == 1:
        return "VIP"
    if rows_count == 2:
        return "VIP" if row_index == 0 else "STANDARD"
    edge_rows = (rows_count + 2) // 4
    if row_index < edge_rows:
        return "VIP"
    if row_index >= rows_count - edge_rows:
        return "BALCONY"
    return "STANDARD"


def generate_seats_for_event(
    conn: sqlite3.Connection,
    event_id: int,
    rows_count: int,
    cols_count: int,
    vip_price: int,
    standard_price: int,
    balcony_price: int,
    now_iso: str | None = None,
) -> int:
    """Bir etkinlik için tüm sıraların koltuk kayıtlarını oluşturur."""
    timestamp = now_iso or utc_now_iso()
    price_by_category = {
        "VIP": vip_price,
        "STANDARD": standard_price,
        "BALCONY": balcony_price,
    }
    seat_rows: list[tuple[int, str, int, str, str, int, str]] = []
    for row_index in range(rows_count):
        row_label = chr(ord("A") + row_index)
        category = _row_category_for_index(row_index, rows_count)
        price = price_by_category[category]
        for seat_number in range(1, cols_count + 1):
            seat_code = f"{row_label}{seat_number}"
            seat_rows.append(
                (event_id, row_label, seat_number, seat_code, category, price, timestamp)
            )

    conn.executemany(
        """
        INSERT INTO seats (
            event_id, row_label, seat_number, seat_code, category, price, status, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, 'AVAILABLE', ?)
        """,
        seat_rows,
    )
    return len(seat_rows)


def seed_default_events(conn: sqlite3.Connection) -> int:
    """Boş etkinlik tablosuna sıfır satışlı üç örnek etkinliği ekler."""
    timestamp = utc_now_iso()
    inserted_events = 0
    for item in SEED_EVENTS:
        cursor = conn.execute(
            """
            INSERT INTO events (
                title, category, venue, event_date, rows_count, cols_count,
                vip_price, standard_price, balcony_price, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                item["title"],
                item["category"],
                item["venue"],
                item["event_date"],
                item["rows_count"],
                item["cols_count"],
                item["vip_price"],
                item["standard_price"],
                item["balcony_price"],
                timestamp,
            ),
        )
        event_id = int(cursor.lastrowid)
        generate_seats_for_event(
            conn=conn,
            event_id=event_id,
            rows_count=int(item["rows_count"]),
            cols_count=int(item["cols_count"]),
            vip_price=int(item["vip_price"]),
            standard_price=int(item["standard_price"]),
            balcony_price=int(item["balcony_price"]),
            now_iso=timestamp,
        )
        inserted_events += 1
    return inserted_events


def get_lock_ttl(conn: sqlite3.Connection) -> int:
    """Etkin koltuk kilit süresini ayarlar tablosundan okur."""
    row = conn.execute("SELECT value FROM app_settings WHERE key = 'lock_ttl_seconds'").fetchone()
    return int(row["value"]) if row is not None else DEFAULT_LOCK_TTL_SECONDS


def set_lock_ttl(conn: sqlite3.Connection, ttl_seconds: int) -> int:
    """Koltuk kilit süresini izin verilen değerlerden biriyle günceller."""
    if ttl_seconds not in ALLOWED_LOCK_TTLS:
        raise ValueError(f"Desteklenmeyen kilit süresi: {ttl_seconds}")
    conn.execute(
        """
        INSERT INTO app_settings (key, value, updated_at)
        VALUES ('lock_ttl_seconds', ?, ?)
        ON CONFLICT(key) DO UPDATE SET
            value = excluded.value,
            updated_at = excluded.updated_at
        """,
        (str(ttl_seconds), utc_now_iso()),
    )
    return ttl_seconds


def reset_demo_data(db_path: Path | None = None) -> dict[str, int]:
    """Tüm tabloları temizler, ayarları varsayılana alır ve üç boş etkinliği yeniden kurar."""
    target_path = _resolve_db_path(db_path)
    with write_transaction(target_path) as conn:
        # [VERI] Yabancı anahtar sırasına uygun tam demo sıfırlaması yapılır
        conn.execute("DELETE FROM gate_audit_logs")
        conn.execute("DELETE FROM state_transitions")
        conn.execute("DELETE FROM tickets")
        conn.execute("DELETE FROM orders")
        conn.execute("DELETE FROM seats")
        conn.execute("DELETE FROM events")

        has_sequence = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'sqlite_sequence'"
        ).fetchone()
        if has_sequence is not None:
            conn.execute("DELETE FROM sqlite_sequence")

        set_lock_ttl(conn, DEFAULT_LOCK_TTL_SECONDS)
        events_count = seed_default_events(conn)
        seats_count = int(conn.execute("SELECT COUNT(*) FROM seats").fetchone()[0])

    return {
        "events_count": events_count,
        "seats_count": seats_count,
        "lock_ttl_seconds": DEFAULT_LOCK_TTL_SECONDS,
    }


def _ensure_orders_request_hash_column(conn: sqlite3.Connection) -> None:
    """Mevcut orders tablosunda eksikse request_hash sütununu güvenle ekler."""
    columns = {
        str(row["name"])
        for row in conn.execute("PRAGMA table_info(orders)").fetchall()
    }
    if "request_hash" not in columns:
        conn.execute("ALTER TABLE orders ADD COLUMN request_hash TEXT")


def init_db(db_path: Path | None = None) -> Path:
    """Veritabanı klasörünü, WAL modunu, şemayı ve başlangıç etkinliklerini hazırlar."""
    target_path = _resolve_db_path(db_path)
    target_path.parent.mkdir(parents=True, exist_ok=True)

    # [VERI] WAL modu dosya düzeyinde kalıcı olduğu için yalnızca başlangıçta açılır
    conn = _open_connection(target_path)
    try:
        conn.execute("PRAGMA journal_mode = WAL")
    finally:
        conn.close()

    now_iso = utc_now_iso()
    with write_transaction(target_path) as tx_conn:
        for statement in SCHEMA_STATEMENTS:
            tx_conn.execute(statement)
        _ensure_orders_request_hash_column(tx_conn)

        # [VERI] Varsayılan kilit süresi ayarı yoksa eklenir
        tx_conn.execute(
            """
            INSERT OR IGNORE INTO app_settings (key, value, updated_at)
            VALUES ('lock_ttl_seconds', ?, ?)
            """,
            (str(DEFAULT_LOCK_TTL_SECONDS), now_iso),
        )

        event_count = int(tx_conn.execute("SELECT COUNT(*) FROM events").fetchone()[0])
        if event_count == 0:
            seed_default_events(tx_conn)

    return target_path
