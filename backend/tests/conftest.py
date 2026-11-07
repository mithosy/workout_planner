from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

TEST_SECRET = "test-secret-123"  # test-only value, never a real credential


def make_client(
    db_path: Path, monkeypatch: pytest.MonkeyPatch, *, secret: str | None = None, env: str = "test"
) -> TestClient:
    """App wired to the given SQLite file; never touches the developer database."""
    monkeypatch.setenv("AWP_DATABASE_URL", f"sqlite:///{db_path}")
    monkeypatch.setenv("AWP_ENVIRONMENT", env)
    monkeypatch.setenv("AWP_CORS_ORIGINS", '["http://localhost:3000"]')
    if secret is None:
        monkeypatch.delenv("AWP_ACCESS_SECRET", raising=False)
    else:
        monkeypatch.setenv("AWP_ACCESS_SECRET", secret)
    from app import auth, db

    db.reset_engine_for_tests()
    auth.reset_rate_limit()
    from app.main import create_app

    return TestClient(create_app())


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """Gate disabled (no secret, non-production) — local-development behaviour."""
    with make_client(tmp_path / "test.db", monkeypatch) as c:
        yield c
    from app import db

    db.reset_engine_for_tests()


@pytest.fixture
def gated_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """Gate enabled with a known test secret; not signed in yet."""
    with make_client(tmp_path / "gated.db", monkeypatch, secret=TEST_SECRET) as c:
        yield c
    from app import db

    db.reset_engine_for_tests()


@pytest.fixture
def authed_client(gated_client: TestClient) -> TestClient:
    res = gated_client.post("/api/auth/login", json={"secret": TEST_SECRET})
    assert res.status_code == 200, res.text
    return gated_client
