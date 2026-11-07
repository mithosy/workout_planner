from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """App wired to a throwaway SQLite file; never touches the developer database."""
    monkeypatch.setenv("AWP_DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    monkeypatch.setenv("AWP_ENVIRONMENT", "test")
    monkeypatch.setenv("AWP_CORS_ORIGINS", '["http://localhost:3000"]')
    from app import db

    db.reset_engine_for_tests()
    from app.main import create_app

    with TestClient(create_app()) as c:
        yield c
    db.reset_engine_for_tests()
