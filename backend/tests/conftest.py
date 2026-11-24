from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

# Test-only credentials for the seeded first admin (#72); never real values.
TEST_ADMIN = {"username": "test-admin", "password": "test-admin-password-1"}
# A second account for the isolation tests; created through app.accounts, not the environment.
TEST_MEMBER = {"username": "test-member", "password": "test-member-password-1"}


def make_client(
    db_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    admin: dict[str, str] | None = TEST_ADMIN,
    env: str = "test",
    authed: bool = False,
) -> TestClient:
    """App wired to the given SQLite file; never touches the developer database.

    With `admin` (the default) the first admin is seeded from the environment on startup, as on
    the server; `admin=None` leaves the users table empty. `authed` signs that admin in."""
    monkeypatch.setenv("AWP_DATABASE_URL", f"sqlite:///{db_path}")
    monkeypatch.setenv("AWP_ENVIRONMENT", env)
    monkeypatch.setenv("AWP_CORS_ORIGINS", '["http://localhost:3000"]')
    monkeypatch.delenv("AWP_ACCESS_SECRET", raising=False)  # retired in #72
    if admin is None:
        monkeypatch.delenv("AWP_ADMIN_USERNAME", raising=False)
        monkeypatch.delenv("AWP_ADMIN_PASSWORD", raising=False)
    else:
        monkeypatch.setenv("AWP_ADMIN_USERNAME", admin["username"])
        monkeypatch.setenv("AWP_ADMIN_PASSWORD", admin["password"])
    from app import auth, db

    db.reset_engine_for_tests()
    auth.reset_rate_limit()
    from app.main import create_app

    client = TestClient(create_app())
    if authed:
        assert admin is not None
        from app import accounts
        from app.db import get_engine, init_db

        init_db()  # the lifespan runs later (idempotent); the admin has to exist now
        with Session(get_engine()) as session:
            accounts.bootstrap(session)
        sign_in(client, admin["username"], admin["password"])
    return client


def sign_in(client: TestClient, username: str, password: str) -> dict:
    res = client.post("/api/auth/login", json={"username": username, "password": password})
    assert res.status_code == 200, res.text
    return res.json()


def create_member(
    username: str = TEST_MEMBER["username"],
    password: str = TEST_MEMBER["password"],
    *,
    role: str = "member",
) -> int:
    """Insert a user straight into the app's database (the admin API arrives with PR 2)."""
    from app import accounts
    from app.db import get_engine

    with Session(get_engine()) as db:
        user = accounts.create_user(db, username, password, role=role)
        db.commit()
        return user.id


@pytest.fixture(autouse=True)
def _purge_test_databases(tmp_path: Path) -> Iterator[None]:
    """Delete the SQLite files a test leaves in its tmp_path once it is over.

    Every app database carries the catalog photos (~90 MB after `sync_images_to_db`), and
    pytest keeps the session's temp directories until the next run: a full run left ~15 GB
    behind, enough to fill a CI runner's disk and kill the job without a log (#72). Autouse
    fixtures tear down last, so the engine is already disposed by the time this runs."""
    yield
    from app import db

    db.reset_engine_for_tests()
    for path in tmp_path.rglob("*.db*"):
        try:
            path.unlink()
        except OSError:  # pragma: no cover - a locked handle; the next run's cleanup gets it
            pass


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """The seeded admin, signed in: the ordinary fixture for every personal endpoint."""
    with make_client(tmp_path / "test.db", monkeypatch) as c:
        sign_in(c, TEST_ADMIN["username"], TEST_ADMIN["password"])
        yield c
    from app import db

    db.reset_engine_for_tests()


@pytest.fixture
def gated_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """Admin seeded, nobody signed in yet."""
    with make_client(tmp_path / "gated.db", monkeypatch) as c:
        yield c
    from app import db

    db.reset_engine_for_tests()


@pytest.fixture
def authed_client(gated_client: TestClient) -> TestClient:
    """The same TestClient as `gated_client`, signed in as the admin."""
    sign_in(gated_client, TEST_ADMIN["username"], TEST_ADMIN["password"])
    return gated_client


@pytest.fixture
def two_users(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[TestClient, TestClient]]:
    """Two clients on one database: the admin and a member, each signed in (#72 isolation)."""
    with make_client(tmp_path / "two.db", monkeypatch) as admin:
        sign_in(admin, TEST_ADMIN["username"], TEST_ADMIN["password"])
        create_member()
        member = TestClient(admin.app)
        sign_in(member, TEST_MEMBER["username"], TEST_MEMBER["password"])
        yield admin, member
    from app import db

    db.reset_engine_for_tests()
