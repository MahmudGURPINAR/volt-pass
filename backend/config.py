"""Uygulama yapılandırma sabitleri, göreceli yollar ve imza anahtarı yardımcıları."""

import logging
import os
import secrets
import threading
from contextlib import suppress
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
DEFAULT_SIGNING_KEY_PATH = Path("data") / ".signing_key"
SQLITE_BUSY_TIMEOUT_MS = 5000

# [AYAR] Koltuk kilit süresi ve sepet üst sınırı
DEFAULT_LOCK_TTL_SECONDS = 120
ALLOWED_LOCK_TTLS = (15, 120)
MAX_SEATS_PER_LOCK = 4

_SIGNING_KEY_LOCK = threading.Lock()


def get_db_path() -> Path:
    """Ortam değişkeni varsa onu, yoksa göreceli varsayılan DB yolunu döndürür."""
    configured = os.environ.get("VOLT_PASS_DB_PATH", "").strip()
    if configured:
        return Path(configured)
    return DEFAULT_DB_PATH


def get_signing_key_path() -> Path:
    """Ortam değişkeni varsa onu, yoksa göreceli varsayılan imza anahtarı yolunu döndürür."""
    configured = os.environ.get("VOLT_PASS_SIGNING_KEY_PATH", "").strip()
    if configured:
        return Path(configured)
    return DEFAULT_SIGNING_KEY_PATH


def _set_owner_only_permissions(path: Path) -> None:
    if os.name != "nt":
        with suppress(OSError):
            os.chmod(path, 0o600)


def get_signing_key(key_path: Path | None = None) -> bytes:
    """QR doğrulama için ortam anahtarını veya yerel geliştirme anahtarını döndürür."""
    configured = os.environ.get("VOLT_PASS_SIGNING_KEY", "").strip()
    if configured:
        return configured.encode("utf-8")

    app_env = os.environ.get("VOLT_PASS_ENV", "development").strip().lower()
    if app_env == "production":
        raise RuntimeError(
            "VOLT_PASS_SIGNING_KEY ortam değişkeni production modunda zorunludur."
        )

    target_path = Path(key_path) if key_path is not None else get_signing_key_path()
    with _SIGNING_KEY_LOCK:
        if target_path.exists():
            existing = target_path.read_text(encoding="utf-8").strip()
            if existing:
                return existing.encode("utf-8")

        target_path.parent.mkdir(parents=True, exist_ok=True)
        generated = secrets.token_hex(32)
        try:
            fd = os.open(target_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            existing = target_path.read_text(encoding="utf-8").strip()
            if existing:
                return existing.encode("utf-8")
            target_path.write_text(generated, encoding="utf-8")
        else:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(generated)
        _set_owner_only_permissions(target_path)

    logging.warning(
        "VOLT_PASS_SIGNING_KEY tanımlı değil; yerel geliştirme imza anahtarı oluşturuldu: %s",
        target_path,
    )
    return generated.encode("utf-8")
