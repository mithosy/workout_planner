"""Sign-in with username and password (#72): cookie, status, rate limit, token integrity, the
first admin from the environment, deactivation and password changes ending sessions."""

import logging
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app import accounts
from app.auth import make_token, parse_token
from app.models import User
from tests.conftest import TEST_ADMIN, TEST_MEMBER, create_member, make_client, sign_in

LOC = {"name": "Home", "equipment": ["mat"]}


def _db() -> Session:
    from app.db import get_engine

    return Session(get_engine())


def test_status_and_login_return_the_user(gated_client: TestClient) -> None:
    assert gated_client.get("/api/auth/status").json() == {
        "authenticated": False,
        "configured": True,
        "user": None,
    }
    body = sign_in(gated_client, TEST_ADMIN["username"], TEST_ADMIN["password"])
    assert body["authenticated"] is True and body["configured"] is True
    assert body["user"]["username"] == TEST_ADMIN["username"]
    assert body["user"]["role"] == "admin" and body["user"]["must_change_password"] is False
    assert set(body["user"]) == {"id", "username", "display_name", "role", "must_change_password"}
    assert gated_client.get("/api/auth/status").json()["user"]["role"] == "admin"
    with _db() as db:
        user = accounts.get_user_by_username(db, TEST_ADMIN["username"])
        assert user is not None and user.last_login_at is not None


def test_everything_personal_requires_login(gated_client: TestClient) -> None:
    c = gated_client
    assert c.get("/api/locations").status_code == 401  # #72: locations are owned, no public list
    assert c.post("/api/locations", json=LOC).status_code == 401
    assert c.put("/api/locations/1", json=LOC).status_code == 401
    assert c.delete("/api/locations/1").status_code == 401
    assert c.get("/api/sessions").status_code == 401
    assert c.get("/api/sessions/stats").status_code == 401
    assert c.post("/api/sessions/1/exercises/1/finish").status_code == 401
    gen = {"location_id": 1, "minutes": 30, "level": "beginner"}
    assert c.post("/api/workouts/generate", json=gen).status_code == 401
    assert c.get("/api/exercises").status_code == 200  # the catalog is public
    assert c.get("/api/health").status_code == 200


def test_login_sets_httponly_cookie_and_unlocks_writes(gated_client: TestClient) -> None:
    bad = gated_client.post(
        "/api/auth/login", json={"username": TEST_ADMIN["username"], "password": "wrong-password"}
    )
    assert bad.status_code == 401 and "set-cookie" not in bad.headers
    assert bad.json()["detail"] == "Invalid username or password"
    unknown = gated_client.post(
        "/api/auth/login", json={"username": "nobody", "password": "wrong-password"}
    )
    assert unknown.status_code == 401 and unknown.json() == bad.json()  # same answer either way

    ok = gated_client.post(
        "/api/auth/login",
        json={"username": TEST_ADMIN["username"].upper(), "password": TEST_ADMIN["password"]},
    )
    assert ok.status_code == 200 and ok.json()["authenticated"] is True  # username case-insensitive
    cookie = ok.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "awp_access=" in cookie

    assert gated_client.post("/api/locations", json=LOC).status_code == 201
    assert gated_client.get("/api/auth/status").json()["authenticated"] is True

    out = gated_client.post("/api/auth/logout")
    assert out.status_code == 200 and out.json()["authenticated"] is False
    assert gated_client.post("/api/locations", json={"name": "Gym"}).status_code == 401


def test_tampered_or_expired_token_is_rejected(gated_client: TestClient) -> None:
    with _db() as db:
        key = accounts.signing_key(db)
        assert key == accounts.signing_key(db)  # created once, then stable
    good = make_token(key, 1, 1, ttl_seconds=60)
    assert parse_token(key, good) == (1, 1)
    assert parse_token(key, good[:-1] + ("0" if good[-1] != "0" else "1")) is None
    assert parse_token("other-key", good) is None
    assert parse_token(key, "garbage") is None
    assert parse_token(key, "v1.123.abcd.sig") is None  # the pre-#72 shared-secret token
    expired = make_token(key, 1, 1, ttl_seconds=1, now=time.time() - 10)
    assert parse_token(key, expired) is None
    gated_client.cookies.set("awp_access", expired)
    assert gated_client.post("/api/locations", json=LOC).status_code == 401
    # a well-signed token for a user that does not exist
    gated_client.cookies.set("awp_access", make_token(key, 999, 1, ttl_seconds=60))
    assert gated_client.get("/api/auth/status").json()["authenticated"] is False


def test_login_rate_limited_after_repeated_failures(gated_client: TestClient) -> None:
    bad = {"username": TEST_ADMIN["username"], "password": "nope-nope-nope"}
    for _ in range(5):
        assert gated_client.post("/api/auth/login", json=bad).status_code == 401
    assert gated_client.post("/api/auth/login", json=bad).status_code == 429
    # even the right password is throttled inside the window
    assert gated_client.post("/api/auth/login", json=TEST_ADMIN).status_code == 429


def test_no_accounts_configured_fails_closed(tmp_path: Path, monkeypatch, caplog) -> None:
    with caplog.at_level(logging.WARNING, logger="awp.accounts"):
        with make_client(tmp_path / "empty.db", monkeypatch, admin=None) as c:
            assert c.get("/api/auth/status").json() == {
                "authenticated": False,
                "configured": False,
                "user": None,
            }
            assert c.post("/api/auth/login", json=TEST_ADMIN).status_code == 503
            assert c.post("/api/locations", json=LOC).status_code == 401
    assert "AWP_ADMIN_USERNAME" in caplog.text
    # the same in production: no default account anywhere
    with make_client(tmp_path / "prod.db", monkeypatch, admin=None, env="production") as c:
        assert c.post("/api/auth/login", json=TEST_ADMIN).status_code == 503


def test_first_admin_created_once_and_password_never_logged(
    tmp_path: Path, monkeypatch, caplog
) -> None:
    db_path = tmp_path / "admin.db"
    with caplog.at_level(logging.INFO, logger="awp.accounts"):
        with make_client(db_path, monkeypatch) as c:
            assert c.get("/api/auth/status").json()["configured"] is True
    assert TEST_ADMIN["username"] in caplog.text and TEST_ADMIN["password"] not in caplog.text
    # a second start with different variables changes nothing: the table is no longer empty
    other = {"username": "someone-else", "password": "another-password-1"}
    with make_client(db_path, monkeypatch, admin=other) as c:
        assert c.post("/api/auth/login", json=other).status_code == 401
        assert sign_in(c, **TEST_ADMIN)["user"]["role"] == "admin"
        with _db() as db:
            assert accounts.count_users(db) == 1


def test_weak_admin_password_is_refused(tmp_path: Path, monkeypatch, caplog) -> None:
    weak = {"username": "admin", "password": "short"}
    with caplog.at_level(logging.ERROR, logger="awp.accounts"):
        with make_client(tmp_path / "weak.db", monkeypatch, admin=weak) as c:
            assert c.get("/api/auth/status").json()["configured"] is False
    assert "at least 10 characters" in caplog.text


def test_inactive_user_cannot_log_in_and_is_signed_out(gated_client: TestClient) -> None:
    uid = create_member()
    sign_in(gated_client, **TEST_MEMBER)
    assert gated_client.post("/api/locations", json=LOC).status_code == 201
    with _db() as db:
        user = db.get(User, uid)
        assert user is not None
        user.is_active = False
        db.commit()
    # the existing cookie dies on the next request …
    assert gated_client.get("/api/auth/status").json()["authenticated"] is False
    assert gated_client.get("/api/locations").status_code == 401
    # … and a new login is refused with a clear reason (only after the right password)
    res = gated_client.post("/api/auth/login", json=TEST_MEMBER)
    assert res.status_code == 403 and "deactivated" in res.json()["detail"]
    wrong = gated_client.post(
        "/api/auth/login", json={"username": TEST_MEMBER["username"], "password": "x" * 10}
    )
    assert wrong.status_code == 401


def test_password_change_invalidates_older_cookies(gated_client: TestClient) -> None:
    uid = create_member()
    sign_in(gated_client, **TEST_MEMBER)
    old_cookie = gated_client.cookies.get("awp_access")
    assert old_cookie
    with _db() as db:
        user = db.get(User, uid)
        assert user is not None
        accounts.set_password(db, user, "a-new-password-2")
        db.commit()
    assert gated_client.get("/api/auth/status").json()["authenticated"] is False
    assert gated_client.post("/api/auth/login", json=TEST_MEMBER).status_code == 401
    body = sign_in(gated_client, TEST_MEMBER["username"], "a-new-password-2")
    assert body["authenticated"] is True
    assert gated_client.cookies.get("awp_access") != old_cookie
    gated_client.cookies.clear()
    gated_client.cookies.set("awp_access", old_cookie)  # the pre-change cookie, on its own
    assert gated_client.get("/api/auth/status").json()["authenticated"] is False


def test_production_cookie_is_secure(tmp_path: Path, monkeypatch) -> None:
    with make_client(tmp_path / "prod2.db", monkeypatch, env="production") as c:
        res = c.post("/api/auth/login", json=TEST_ADMIN)
        assert res.status_code == 200
        cookie = res.headers["set-cookie"].lower()
        assert "secure" in cookie and "samesite=none" in cookie  # cross-site frontend (#7)


def test_production_cookie_lax_when_one_origin(tmp_path: Path, monkeypatch) -> None:
    """#64: frontend and API on one origin (the VPS) → SameSite=Lax, still Secure."""
    monkeypatch.setenv("AWP_COOKIE_SAMESITE", "lax")
    with make_client(tmp_path / "prod3.db", monkeypatch, env="production") as c:
        res = c.post("/api/auth/login", json=TEST_ADMIN)
        assert res.status_code == 200
        cookie = res.headers["set-cookie"].lower()
        assert "secure" in cookie and "samesite=lax" in cookie and "samesite=none" not in cookie


def test_samesite_none_forces_secure_outside_production(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("AWP_COOKIE_SAMESITE", "none")
    with make_client(tmp_path / "dev-none.db", monkeypatch) as c:
        cookie = c.post("/api/auth/login", json=TEST_ADMIN).headers["set-cookie"]
        assert "secure" in cookie.lower() and "samesite=none" in cookie.lower()


# ---- app.accounts unit checks -----------------------------------------------------------------


def test_password_hashing_is_argon2id_and_verifies() -> None:
    h = accounts.hash_password("correct horse battery")
    assert h.startswith("$argon2id$") and "correct horse" not in h
    assert accounts.verify_password(h, "correct horse battery")
    assert not accounts.verify_password(h, "correct horse battery!")
    assert not accounts.verify_password("not-a-hash", "whatever")


@pytest.mark.parametrize(
    "username, password, message",
    [
        ("x", "long-enough-password", "Username"),
        ("Has Space", "long-enough-password", "Username"),
        ("ok.name", "short", "at least 10"),
        ("ok.name", "p" * 129, "at most 128"),
    ],
)
def test_create_user_validation(
    gated_client: TestClient, username: str, password: str, message: str
) -> None:
    with _db() as db, pytest.raises(accounts.AccountError, match=message):
        accounts.create_user(db, username, password)


def test_create_user_normalises_and_rejects_duplicates(gated_client: TestClient) -> None:
    with _db() as db:
        user = accounts.create_user(
            db, "  New.User ", "long-enough-password", display_name="  New   User "
        )
        assert user.username == "new.user" and user.display_name == "New User"
        assert user.role == "member" and user.is_active and user.session_version == 1
        with pytest.raises(accounts.AccountError, match="already exists"):
            accounts.create_user(db, "NEW.USER", "long-enough-password")
        with pytest.raises(accounts.AccountError, match="Role"):
            accounts.create_user(db, "other", "long-enough-password", role="owner")
