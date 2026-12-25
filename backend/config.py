"""Uygulama yapılandırma sabitleri, göreceli yollar ve imza anahtarı yardımcıları."""

import hashlib
import os
from pathlib import Path

# [AYAR] Temel servis adı, ağ adresi ve CORS kaynakları
SERVICE_NAME = "volt-pass"
API_HOST = "127.0.0.1"
API_PORT = 8020
CORS_ORIGINS = [
    "http://localhost:5175",
    "http://127.0.0.1:5175",
]

# [AYAR] Veritabanı göreceli yolu ve bağlantı zaman aşımı
DEFAULT_DB_PATH = Path("data") / "volt_pass.db"
SQLITE_BUSY_TIMEOUT_MS = 5000

# [AYAR] Koltuk kilit süresi ve sepet üst sınırı
DEFAULT_LOCK_TTL_SECONDS = 120
ALLOWED_LOCK_TTLS = (15, 120)
MAX_SEATS_PER_LOCK = 4


def get_db_path() -> Path:
    """Ortam değişkeni varsa onu, yoksa göreceli varsayılan DB yolunu döndürür."""
    configured = os.environ.get("VOLT_PASS_DB_PATH", "").strip()
    if configured:
        return Path(configured)
    return DEFAULT_DB_PATH


def get_signing_key() -> bytes:
    """QR doğrulama için ortam anahtarını veya yerel deterministik anahtarı üretir."""
    # [AYAR] Ortam değişkeninden imza anahtarı okunur, yoksa türetilir
    configured = os.environ.get("VOLT_PASS_SIGNING_KEY", "").strip()
    if configured:
        return configured.encode("utf-8")
    material = f"{SERVICE_NAME}:{API_HOST}:{API_PORT}".encode()
    return hashlib.sha256(material).digest()
