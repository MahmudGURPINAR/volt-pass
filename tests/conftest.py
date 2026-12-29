"""Testler için geçici SQLite veritabanı ve FastAPI istemci hazırlıkları."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.main import create_app


@pytest.fixture(autouse=True)
def isolate_signing_key(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Test ortamını dış anahtar değişkenlerinden ve kök dosyalarından izole eder."""
    monkeypatch.delenv("VOLT_PASS_SIGNING_KEY", raising=False)
    monkeypatch.delenv("VOLT_PASS_ENV", raising=False)
    monkeypatch.delenv("VOLT_PASS_ADMIN_KEY", raising=False)
    monkeypatch.setenv("VOLT_PASS_SIGNING_KEY_PATH", str(tmp_path / ".signing_key"))


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    """Her test için izole geçici veritabanı yolu üretir."""
    return tmp_path / "volt_pass_test.db"


@pytest.fixture
def client(db_path: Path) -> Iterator[TestClient]:
    """Yaşam döngüsü çalışan izole TestClient örneği sağlar."""
    # [AYAR] TestClient bağlam yöneticisi ile açılıp temiz kapatılır
    application = create_app(db_path=db_path)
    with TestClient(application) as test_client:
        yield test_client
