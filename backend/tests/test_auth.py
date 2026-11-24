import time
from pathlib import Path

from fastapi.testclient import TestClient

from app.auth import make_token, verify_token
from tests.conftest import TEST_SECRET, make_client

LOC = {"name": "Home", "equipment": ["mat"]}


def test_gate_disabled_in_development_without_secret(client: TestClient) -> None:
    assert client.get("/api/auth/status").json() == {"gate_enabled": False, "authenticated": True}
    assert client.post("/api/locations", json=LOC).status_code == 201


def test_writes_require_login_when_gated(gated_client: TestClient) -> None:
    assert gated_client.get("/api/auth/status").json() == {
        "gate_enabled": True,
        "authenticated": False,
    }
    assert gated_client.post("/api/locations", json=LOC).status_code == 401
    assert gated_client.put("/api/locations/1", json=LOC).status_code == 401
    assert gated_client.delete("/api/locations/1").status_code == 401
    assert gated_client.get("/api/locations").status_code == 200  # reads stay public (no PII)


def test_login_sets_httponly_cookie_and_unlocks_writes(gated_client: TestClient) -> None:
    bad = gated_client.post("/api/auth/login", json={"secret": "wrong"})
    assert bad.status_code == 401 and "set-cookie" not in bad.headers

    ok = gated_client.post("/api/auth/login", json={"secret": TEST_SECRET})
    assert ok.status_code == 200 and ok.json()["authenticated"] is True
    cookie = ok.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "awp_access=" in cookie

    assert gated_client.post("/api/locations", json=LOC).status_code == 201
    assert gated_client.get("/api/auth/status").json()["authenticated"] is True

    gated_client.post("/api/auth/logout")
    assert gated_client.post("/api/locations", json={"name": "Gym"}).status_code == 401


def test_tampered_or_expired_token_is_rejected(gated_client: TestClient) -> None:
    good = make_token(TEST_SECRET, ttl_seconds=60)
    assert verify_token(TEST_SECRET, good)
    assert not verify_token(TEST_SECRET, good[:-1] + ("0" if good[-1] != "0" else "1"))
    assert not verify_token("other-secret", good)
    assert not verify_token(TEST_SECRET, "garbage")
    expired = make_token(TEST_SECRET, ttl_seconds=1, now=time.time() - 10)
    assert not verify_token(TEST_SECRET, expired)
    gated_client.cookies.set("awp_access", expired)
    assert gated_client.post("/api/locations", json=LOC).status_code == 401


def test_login_rate_limited_after_repeated_failures(gated_client: TestClient) -> None:
    for _ in range(5):
        assert gated_client.post("/api/auth/login", json={"secret": "nope"}).status_code == 401
    assert gated_client.post("/api/auth/login", json={"secret": "nope"}).status_code == 429
    # even the right secret is throttled inside the window
    assert gated_client.post("/api/auth/login", json={"secret": TEST_SECRET}).status_code == 429


def test_production_without_secret_fails_closed(tmp_path: Path, monkeypatch) -> None:
    with make_client(tmp_path / "prod.db", monkeypatch, env="production") as c:
        assert c.post("/api/locations", json=LOC).status_code == 503
        assert c.post("/api/auth/login", json={"secret": "x"}).status_code == 503
        assert c.get("/api/auth/status").json() == {"gate_enabled": True, "authenticated": False}


def test_production_cookie_is_secure(tmp_path: Path, monkeypatch) -> None:
    with make_client(tmp_path / "prod2.db", monkeypatch, secret=TEST_SECRET, env="production") as c:
        res = c.post("/api/auth/login", json={"secret": TEST_SECRET})
        assert res.status_code == 200
        cookie = res.headers["set-cookie"].lower()
        assert "secure" in cookie and "samesite=none" in cookie  # cross-site frontend (#7)


def test_production_cookie_lax_when_one_origin(tmp_path: Path, monkeypatch) -> None:
    """#64: frontend and API on one origin (the VPS) → SameSite=Lax, still Secure."""
    monkeypatch.setenv("AWP_COOKIE_SAMESITE", "lax")
    with make_client(tmp_path / "prod3.db", monkeypatch, secret=TEST_SECRET, env="production") as c:
        res = c.post("/api/auth/login", json={"secret": TEST_SECRET})
        assert res.status_code == 200
        cookie = res.headers["set-cookie"].lower()
        assert "secure" in cookie and "samesite=lax" in cookie and "samesite=none" not in cookie


def test_samesite_none_forces_secure_outside_production(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("AWP_COOKIE_SAMESITE", "none")
    with make_client(tmp_path / "dev-none.db", monkeypatch, secret=TEST_SECRET) as c:
        cookie = c.post("/api/auth/login", json={"secret": TEST_SECRET}).headers["set-cookie"]
        assert "secure" in cookie.lower() and "samesite=none" in cookie.lower()
