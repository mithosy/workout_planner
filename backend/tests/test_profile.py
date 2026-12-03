"""#72 PR 2: the server-side profile — defaults, save, avatar re-encoding, per-user isolation."""

from __future__ import annotations

import base64
import io

from fastapi.testclient import TestClient
from PIL import Image

from app.routes.profile import AVATAR_SIDE


def _data_url(size=(300, 200), fmt="PNG") -> str:
    out = io.BytesIO()
    Image.new("RGB", size, (200, 40, 40)).save(out, format=fmt)
    mime = "image/png" if fmt == "PNG" else "image/jpeg"
    return f"data:{mime};base64," + base64.b64encode(out.getvalue()).decode()


def test_defaults_then_save_and_read_back(client: TestClient) -> None:
    before = client.get("/api/profile").json()
    assert before == {
        "display_name": "test-admin",
        "goal": "fitness",
        "level": "beginner",
        "ai": True,
        "photo": None,
        "saved": False,
        "always_excluded_tags": [],
        "always_excluded_body_areas": [],
        "always_excluded_exercise_ids": [],
    }
    body = {
        "display_name": "  Nayef   A ",
        "goal": "strength",
        "level": "intermediate",
        "ai": False,
        "photo": _data_url(),
    }
    saved = client.put("/api/profile", json=body).json()
    assert saved["display_name"] == "Nayef A" and saved["saved"] is True
    assert (saved["goal"], saved["level"], saved["ai"]) == ("strength", "intermediate", False)
    assert saved["photo"].startswith("data:image/jpeg;base64,")
    jpeg = base64.b64decode(saved["photo"].split(",", 1)[1])
    img = Image.open(io.BytesIO(jpeg))
    assert img.format == "JPEG" and img.size == (AVATAR_SIDE, AVATAR_SIDE)  # re-encoded square
    assert client.get("/api/profile").json() == saved
    # the display name is the account's, so the sign-in status shows it too
    assert client.get("/api/auth/status").json()["user"]["display_name"] == "Nayef A"

    # removing the photo and blanking the name fall back to the username
    cleared = client.put("/api/profile", json={**body, "photo": None, "display_name": ""}).json()
    assert cleared["photo"] is None and cleared["display_name"] == "test-admin"


def test_invalid_profiles_are_rejected(client: TestClient) -> None:
    put = lambda **kw: client.put("/api/profile", json={"display_name": "x", **kw})  # noqa: E731
    assert put(goal="hypertrophy").status_code == 422
    assert put(level="expert").status_code == 422  # #69 is not in yet
    assert put(photo="https://example.com/a.jpg").status_code == 422
    assert put(photo="data:image/jpeg;base64,not-base64!").status_code == 422
    not_image = "data:image/jpeg;base64," + base64.b64encode(b"nope").decode()
    assert put(photo=not_image).status_code == 422
    assert put(photo="data:image/png;base64," + "A" * (300 * 1024)).status_code == 422
    assert put(extra=1).status_code == 422
    assert client.get("/api/profile").json()["saved"] is False  # nothing was written


def test_profile_is_per_user_and_needs_sign_in(two_users: tuple[TestClient, TestClient]) -> None:
    admin, member = two_users
    admin.put("/api/profile", json={"display_name": "Admin", "goal": "cardio"})
    assert member.get("/api/profile").json()["saved"] is False
    member.put("/api/profile", json={"display_name": "Member", "level": "intermediate"})
    assert admin.get("/api/profile").json()["goal"] == "cardio"
    assert member.get("/api/profile").json()["level"] == "intermediate"
    member.cookies.clear()
    assert member.get("/api/profile").status_code == 401
    assert member.put("/api/profile", json={"display_name": "x"}).status_code == 401
