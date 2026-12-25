"""Testler için geçici SQLite veritabanı ve FastAPI istemci hazırlıkları."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.main import create_app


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
