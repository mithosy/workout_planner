"""#72 PR 2: the admin API (create with a temporary password, deactivate/reactivate, reset,
promote/demote, self-protection, 404 for non-admins) and the forced password change."""

from __future__ import annotations

from fastapi.testclient import TestClient

from tests.conftest import TEST_ADMIN, TEST_MEMBER, create_member, sign_in

LOC = {"name": "Home", "equipment": ["mat"]}


def _create(admin: TestClient, username: str = "new.member", **extra) -> dict:
    res = admin.post("/api/admin/users", json={"username": username, **extra})
    assert res.status_code == 201, res.text
    return res.json()


def test_non_admins_get_404_everywhere(two_users: tuple[TestClient, TestClient]) -> None:
    admin, member = two_users
    assert admin.get("/api/admin/users").status_code == 200
    assert member.get("/api/admin/users").status_code == 404
    assert member.post("/api/admin/users", json={"username": "x.y"}).status_code == 404
    assert member.patch("/api/admin/users/1", json={"is_active": False}).status_code == 404
    assert member.post("/api/admin/users/1/reset-password").status_code == 404
    member.cookies.clear()
    assert member.get("/api/admin/users").status_code == 401  # signed out: the usual answer


def test_list_create_and_temporary_password_flow(gated_client: TestClient) -> None:
    admin = gated_client
    sign_in(admin, **TEST_ADMIN)
    users = admin.get("/api/admin/users").json()
    assert [u["username"] for u in users] == [TEST_ADMIN["username"]]
    assert users[0]["role"] == "admin" and users[0]["last_login_at"]
    assert set(users[0]) == {
        "id",
        "username",
        "display_name",
        "role",
        "is_active",
        "must_change_password",
        "created_at",
        "last_login_at",
    }

    created = _create(admin, "New.Member", display_name="New Member")
    temp = created["temporary_password"]
    assert len(temp) >= 12 and created["user"]["must_change_password"] is True
    assert created["user"]["username"] == "new.member" and created["user"]["role"] == "member"
    assert created["user"]["last_login_at"] is None
    assert "temporary_password" not in admin.get("/api/admin/users").text  # shown once only

    # duplicates and bad names
    assert admin.post("/api/admin/users", json={"username": "new.member"}).status_code == 409
    assert admin.post("/api/admin/users", json={"username": "x"}).status_code == 422
    bad_role = admin.post("/api/admin/users", json={"username": "ok", "role": "owner"})
    assert bad_role.status_code == 422

    # the member signs in with the temporary password: status says so, everything else is 403
    member = TestClient(admin.app)
    body = sign_in(member, "new.member", temp)
    assert body["user"]["must_change_password"] is True
    assert member.get("/api/locations").status_code == 403
    assert member.post("/api/locations", json=LOC).status_code == 403
    assert member.get("/api/profile").status_code == 403
    assert member.get("/api/auth/status").json()["authenticated"] is True
    # a wrong current password, a too-short new one, and the same one again are refused
    change = "/api/auth/change-password"

    def attempt(cur: str, new: str) -> int:
        return member.post(change, json={"current_password": cur, "new_password": new}).status_code

    assert attempt("x" * 10, "a" * 12) == 401
    assert attempt(temp, "short") == 422
    assert attempt(temp, temp) == 422
    done = member.post(change, json={"current_password": temp, "new_password": "my-own-password-1"})
    assert done.status_code == 200 and done.json()["user"]["must_change_password"] is False
    # this browser stays signed in (fresh cookie) and the temporary password is dead
    assert member.get("/api/locations").status_code == 200
    stale = member.post("/api/auth/login", json={"username": "new.member", "password": temp})
    assert stale.status_code == 401
    other = TestClient(admin.app)
    fresh = sign_in(other, "new.member", "my-own-password-1")
    assert fresh["user"]["must_change_password"] is False


def test_deactivate_reactivate_and_reset(two_users: tuple[TestClient, TestClient]) -> None:
    admin, member = two_users
    me = admin.get("/api/auth/status").json()["user"]["id"]
    them = member.get("/api/auth/status").json()["user"]["id"]
    assert member.post("/api/locations", json=LOC).status_code == 201

    off = admin.patch(f"/api/admin/users/{them}", json={"is_active": False})
    assert off.status_code == 200 and off.json()["is_active"] is False
    assert member.get("/api/locations").status_code == 401  # signed out on the next request
    assert member.post("/api/auth/login", json=TEST_MEMBER).status_code == 403

    on = admin.patch(f"/api/admin/users/{them}", json={"is_active": True})
    assert on.status_code == 200 and on.json()["is_active"] is True
    sign_in(member, **TEST_MEMBER)
    assert [x["name"] for x in member.get("/api/locations").json()] == ["Home"]  # data kept

    reset = admin.post(f"/api/admin/users/{them}/reset-password")
    assert reset.status_code == 200 and reset.json()["user"]["must_change_password"] is True
    temp = reset.json()["temporary_password"]
    assert member.get("/api/locations").status_code == 401  # older cookie gone
    assert member.post("/api/auth/login", json=TEST_MEMBER).status_code == 401  # old password gone
    assert sign_in(member, TEST_MEMBER["username"], temp)["user"]["must_change_password"] is True
    assert member.get("/api/locations").status_code == 403

    assert admin.patch("/api/admin/users/9999", json={"is_active": True}).status_code == 404
    assert admin.post("/api/admin/users/9999/reset-password").status_code == 404
    assert admin.patch(f"/api/admin/users/{me}", json={"display_name": "x"}).status_code == 422


def test_promote_demote_and_self_protection(two_users: tuple[TestClient, TestClient]) -> None:
    admin, member = two_users
    me = admin.get("/api/auth/status").json()["user"]["id"]
    them = member.get("/api/auth/status").json()["user"]["id"]

    assert admin.patch(f"/api/admin/users/{me}", json={"is_active": False}).status_code == 409
    assert admin.patch(f"/api/admin/users/{me}", json={"role": "member"}).status_code == 409
    assert admin.patch(f"/api/admin/users/{me}", json={"role": "admin"}).status_code == 200  # no-op

    up = admin.patch(f"/api/admin/users/{them}", json={"role": "admin"})
    assert up.status_code == 200 and up.json()["role"] == "admin"
    assert member.get("/api/auth/status").json()["user"]["role"] == "admin"
    assert member.get("/api/admin/users").status_code == 200  # a second admin now
    # the second admin may demote the first (there is still an admin left), but not itself
    assert member.patch(f"/api/admin/users/{them}", json={"role": "member"}).status_code == 409
    assert member.patch(f"/api/admin/users/{me}", json={"role": "member"}).status_code == 200
    assert admin.get("/api/admin/users").status_code == 404
    # created admins also start with a temporary password
    created = member.post("/api/admin/users", json={"username": "third", "role": "admin"}).json()
    assert created["user"]["role"] == "admin" and created["user"]["must_change_password"]


def test_admin_data_is_as_private_as_anyone_elses(two_users: tuple[TestClient, TestClient]) -> None:
    """Managing users gives no access to their workouts: the admin API has no data endpoints."""
    admin, member = two_users
    loc = member.post("/api/locations", json=LOC).json()["id"]
    assert admin.get("/api/locations").json() == []
    assert admin.get(f"/api/locations/{loc}/photos").status_code == 404
    assert admin.get("/api/admin/users").status_code == 200
    create_member("someone.else", "someone-else-password-1")
    assert len(admin.get("/api/admin/users").json()) == 3
