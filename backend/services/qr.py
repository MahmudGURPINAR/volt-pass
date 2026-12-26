"""HMAC-SHA256 bilet QR imzalama, sabit zamanlı doğrulama ve SVG QR üretimi."""

import hashlib
import hmac
import io
import secrets
import sqlite3
from dataclasses import dataclass

import segno

from backend.config import get_signing_key

QR_PROTOCOL_PREFIX = "VP1"
HEX_DIGITS = frozenset("0123456789abcdef")


@dataclass(frozen=True)
class ParsedQrPayload:
    """Doğrulanmış bilet QR metninin ayrıştırılmış alanları."""

    ticket_code: str
    event_id: int
    seat_code: str
    signature: str


def _resolve_key(signing_key: bytes | str | None = None) -> bytes:
    if signing_key is None:
        return get_signing_key()
    if isinstance(signing_key, bytes):
        return signing_key
    return signing_key.encode("utf-8")


def compute_qr_signature(
    ticket_code: str,
    event_id: int,
    seat_code: str,
    signing_key: bytes | str | None = None,
) -> str:
    """Bilet alanlarından 32 karakterlik HMAC-SHA256 özet imzası üretir."""
    # [IS-MANTIGI] Kurallı QR metni HMAC-SHA256 ile imzalanır
    canonical = f"{QR_PROTOCOL_PREFIX}|{ticket_code}|{event_id}|{seat_code}".encode()
    digest = hmac.new(_resolve_key(signing_key), canonical, hashlib.sha256).hexdigest()
    return digest[:32]


def sign_qr_payload(
    ticket_code: str,
    event_id: int,
    seat_code: str,
    signing_key: bytes | str | None = None,
) -> str:
    """İmzalı tam QR metnini VP1 biçiminde oluşturur."""
    signature = compute_qr_signature(ticket_code, event_id, seat_code, signing_key)
    return f"{QR_PROTOCOL_PREFIX}|{ticket_code}|{event_id}|{seat_code}|{signature}"


def verify_qr_payload(
    qr_payload: str,
    signing_key: bytes | str | None = None,
) -> ParsedQrPayload | None:
    """QR metnini sabit zamanlı HMAC karşılaştırmasıyla doğrular."""
    if not qr_payload or not isinstance(qr_payload, str):
        return None

    parts = qr_payload.split("|")
    if len(parts) != 5:
        return None

    prefix, ticket_code, event_id_raw, seat_code, signature = parts
    if prefix != QR_PROTOCOL_PREFIX or not ticket_code or not seat_code:
        return None
    if not (event_id_raw.isascii() and event_id_raw.isdigit()):
        return None
    event_id = int(event_id_raw)
    if event_id <= 0:
        return None
    if len(signature) != 32 or not all(ch in HEX_DIGITS for ch in signature):
        return None

    # [IS-MANTIGI] Zamanlama saldırılarına karşı sabit zamanlı imza doğrulaması
    expected = compute_qr_signature(ticket_code, event_id, seat_code, signing_key)
    if not hmac.compare_digest(signature, expected):
        return None

    return ParsedQrPayload(
        ticket_code=ticket_code,
        event_id=event_id,
        seat_code=seat_code,
        signature=signature,
    )


def extract_ticket_code_hint(qr_payload: str) -> str | None:
    """İmza geçersiz olsa bile denetim günlüğü için olası bilet kodunu ayıklar."""
    if not qr_payload or not isinstance(qr_payload, str):
        return None
    parts = qr_payload.strip().split("|")
    if len(parts) >= 2 and parts[0] == QR_PROTOCOL_PREFIX:
        candidate = parts[1].strip()
        if candidate and len(candidate) <= 64:
            return candidate
    return None


def generate_ticket_code(conn: sqlite3.Connection) -> str:
    """Biletler tablosunda benzersiz QR-XXXX-TR bilet kodu üretir."""
    # [IS-MANTIGI] Kriptografik rastgelelikle çakışmasız bilet kodu seçilir
    for _ in range(40):
        candidate = f"QR-{secrets.randbelow(9000) + 1000:04d}-TR"
        exists = conn.execute(
            "SELECT 1 FROM tickets WHERE ticket_code = ?",
            (candidate,),
        ).fetchone()
        if exists is None:
            return candidate

    for _ in range(40):
        candidate = f"QR-{secrets.randbelow(900000) + 100000:06d}-TR"
        exists = conn.execute(
            "SELECT 1 FROM tickets WHERE ticket_code = ?",
            (candidate,),
        ).fetchone()
        if exists is None:
            return candidate

    raise RuntimeError("Benzersiz bilet kodu üretilemedi.")


def render_qr_svg(qr_payload: str) -> str:
    """İmzalı QR metninden taranabilir vektörel SVG QR kodu üretir."""
    # [IS-MANTIGI] Orta hata düzeltmeli gerçek SVG QR çıktısı üretilir
    qr = segno.make(qr_payload, error="m")
    buffer = io.BytesIO()
    qr.save(
        buffer,
        kind="svg",
        xmldecl=False,
        scale=5,
        border=2,
        dark="#0A0A0A",
        light="#FFFFFF",
    )
    return buffer.getvalue().decode("utf-8")
