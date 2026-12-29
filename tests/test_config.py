"""İmza anahtarı ortam değişkeni, production fail-closed ve yerel dosya testleri."""

import hashlib
import logging
import os
from pathlib import Path

import pytest

from backend.config import API_HOST, API_PORT, SERVICE_NAME, get_signing_key


def test_signing_key_uses_env_variable(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """VOLT_PASS_SIGNING_KEY tanımlıysa dosya oluşturmadan doğrudan kullanılmalıdır."""
    key_file = tmp_path / "data" / ".signing_key"
    monkeypatch.setenv("VOLT_PASS_SIGNING_KEY", "super-secret-signing-key")
    monkeypatch.setenv("VOLT_PASS_ENV", "production")
    monkeypatch.setenv("VOLT_PASS_SIGNING_KEY_PATH", str(key_file))

    assert get_signing_key() == b"super-secret-signing-key"
    assert not key_file.exists()


def test_signing_key_fails_closed_in_production(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Production modunda VOLT_PASS_SIGNING_KEY yoksa RuntimeError fırlatılmalıdır."""
    key_file = tmp_path / "data" / ".signing_key"
    monkeypatch.delenv("VOLT_PASS_SIGNING_KEY", raising=False)
    monkeypatch.setenv("VOLT_PASS_ENV", "Production")
    monkeypatch.setenv("VOLT_PASS_SIGNING_KEY_PATH", str(key_file))

    with pytest.raises(RuntimeError, match="VOLT_PASS_SIGNING_KEY"):
        get_signing_key()

    monkeypatch.setenv("VOLT_PASS_SIGNING_KEY", "   ")
    with pytest.raises(RuntimeError, match="VOLT_PASS_SIGNING_KEY"):
        get_signing_key()

    assert not key_file.exists()


def test_signing_key_dev_mode_generates_persists_and_reloads(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Geliştirme modunda rastgele anahtar üretilip kaydedilmeli ve yeniden okunmalıdır."""
    key_file = tmp_path / "data" / ".signing_key"
    monkeypatch.delenv("VOLT_PASS_SIGNING_KEY", raising=False)
    monkeypatch.setenv("VOLT_PASS_ENV", "development")
    monkeypatch.setenv("VOLT_PASS_SIGNING_KEY_PATH", str(key_file))

    with caplog.at_level(logging.WARNING):
        first_key = get_signing_key()

    assert key_file.exists()
    assert len(first_key) == 64
    assert key_file.read_text(encoding="utf-8").strip() == first_key.decode("utf-8")
    assert any("VOLT_PASS_SIGNING_KEY" in record.message for record in caplog.records)

    legacy_static = hashlib.sha256(f"{SERVICE_NAME}:{API_HOST}:{API_PORT}".encode()).digest()
    assert first_key != legacy_static

    if os.name != "nt":
        assert (key_file.stat().st_mode & 0o777) == 0o600

    # İkinci çağrı aynı dosyadaki mevcut anahtarı geri okumalıdır
    second_key = get_signing_key()
    assert second_key == first_key
