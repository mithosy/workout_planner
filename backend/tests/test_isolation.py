"""#72 acceptance gate: two users on one database never see each other's data.

Every personal endpoint is exercised from both sides: the admin's rows are invisible to the
member and the member's to the admin; a foreign id answers 404 (never 403), the same as an id
that does not exist, so nothing leaks through the status code or the message.
"""

from __future__ import annotations

import io

from fastapi.testclient import TestClient
from PIL import Image

from tests.test_history import _complete_one
from tests.test_sessions import _location, _plan, _start_body

LOC = {"name": "Home", "equipment": ["dumbbells", "mat"]}


def _jpeg() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (320, 240), (90, 120, 90)).save(out, format="JPEG")
    return out.getvalue()


def _upload(client: TestClient, location_id: int):
    return client.post(
        f"/api/locations/{location_id}/photos",
        files={"photo": ("room.jpg", _jpeg(), "image/jpeg")},
    )


def _not_found(res) -> None:
    assert res.status_code == 404, (res.status_code, res.text)
    assert "detail" in res.json()


def test_status_tells_each_user_who_they_are(two_users: tuple[TestClient, TestClient]) -> None:
    admin, member = two_users
    a = admin.get("/api/auth/status").json()["user"]
    m = member.get("/api/auth/status").json()["user"]
    assert a["role"] == "admin" and m["role"] == "member" and a["id"] != m["id"]


def test_locations_are_private_and_names_are_per_user(
    two_users: tuple[TestClient, TestClient],
) -> None:
    admin, member = two_users
    mine = admin.post("/api/locations", json=LOC).json()
    assert member.get("/api/locations").json() == []
    # the member may use the same name: uniqueness is per owner
    theirs = member.post("/api/locations", json=LOC)
    assert theirs.status_code == 201, theirs.text
    assert [x["id"] for x in admin.get("/api/locations").json()] == [mine["id"]]
    assert [x["id"] for x in member.get("/api/locations").json()] == [theirs.json()["id"]]
    # and the same name twice for one owner is still a conflict
    assert member.post("/api/locations", json=LOC).status_code == 409

    foreign = mine["id"]
    _not_found(member.put(f"/api/locations/{foreign}", json={"name": "Taken over"}))
    _not_found(member.delete(f"/api/locations/{foreign}"))
    missing = member.put("/api/locations/9999", json={"name": "Nope"})
    assert (
        missing.status_code == 404
        and missing.json() == member.put(f"/api/locations/{foreign}", json={"name": "Nope"}).json()
    )
    assert admin.get("/api/locations").json()[0]["name"] == "Home"  # untouched


def test_photos_follow_the_location(two_users: tuple[TestClient, TestClient]) -> None:
    admin, member = two_users
    loc = _location(admin)
    pid = _upload(admin, loc).json()["id"]
    assert admin.get(f"/api/locations/{loc}/photos/{pid}/image").status_code == 200
    _not_found(member.get(f"/api/locations/{loc}/photos"))
    _not_found(member.get(f"/api/locations/{loc}/photos/{pid}/image"))
    _not_found(member.get(f"/api/locations/{loc}/photos/{pid}/image?size=thumb"))
    _not_found(_upload(member, loc))
    _not_found(member.delete(f"/api/locations/{loc}/photos/{pid}"))
    _not_found(member.put(f"/api/locations/{loc}/cover", json={"photo_id": pid}))
    _not_found(member.put(f"/api/locations/{loc}/cover", json={"photo_id": None}))
    # the photo is still there and still the cover
    assert admin.get(f"/api/locations/{loc}/photos").json()[0]["is_cover"] is True
    assert admin.get("/api/locations").json()[0]["photo_count"] == 1


def test_generate_only_from_own_location(two_users: tuple[TestClient, TestClient]) -> None:
    admin, member = two_users
    loc = _location(admin)
    body = {"location_id": loc, "minutes": 30, "level": "beginner"}
    assert admin.post("/api/workouts/generate", json=body).status_code == 200
    _not_found(member.post("/api/workouts/generate", json=body))


def test_sessions_history_and_stats_are_per_user(
    two_users: tuple[TestClient, TestClient],
) -> None:
    admin, member = two_users
    a_loc, m_loc = _location(admin), _location(member)
    _, a_done = _complete_one(admin, a_loc)
    plan = _plan(member, m_loc)
    m_started = member.post("/api/sessions", json=_start_body(m_loc, plan)).json()

    # starting a session at someone else's location
    _not_found(member.post("/api/sessions", json=_start_body(a_loc, plan)))

    # history and stats
    assert [s["id"] for s in admin.get("/api/sessions").json()] == [a_done["id"]]
    assert member.get("/api/sessions").json() == []
    assert admin.get("/api/sessions/stats").json()["completed_sessions"] == 1
    assert member.get("/api/sessions/stats").json()["completed_sessions"] == 0

    # every session endpoint with the other user's id
    sid, ex = a_done["id"], a_done["exercises"][0]["id"]
    _not_found(member.get(f"/api/sessions/{sid}"))
    _not_found(
        member.post(f"/api/sessions/{sid}/exercises/{ex}/sets", json={"set_number": 1, "reps": 5})
    )
    _not_found(member.post(f"/api/sessions/{sid}/exercises/{ex}/finish"))
    _not_found(member.put(f"/api/sessions/{sid}/exercises/{ex}/note", json={"note": "hi"}))
    _not_found(member.post(f"/api/sessions/{sid}/complete"))
    _not_found(member.delete(f"/api/sessions/{sid}"))
    # the member's own started session is invisible to the admin, and still there for the member
    _not_found(admin.get(f"/api/sessions/{m_started['id']}"))
    _not_found(admin.delete(f"/api/sessions/{m_started['id']}"))
    assert member.get(f"/api/sessions/{m_started['id']}").json()["status"] == "started"


def test_generate_history_and_progression_hints_are_per_user(
    two_users: tuple[TestClient, TestClient],
) -> None:
    """The planner's recency input and the load suggestions come from the caller's own
    completed sessions only."""
    admin, member = two_users
    a_loc, m_loc = _location(admin), _location(member)
    _complete_one(admin, a_loc)
    gen = lambda c, loc: c.post(  # noqa: E731
        "/api/workouts/generate", json={"location_id": loc, "minutes": 30, "level": "beginner"}
    ).json()
    assert gen(admin, a_loc)["history_sessions_used"] == 1
    assert gen(member, m_loc)["history_sessions_used"] == 0

    # a weighted set logged by the admin never becomes the member's suggestion
    plan = _plan(admin, a_loc)
    s = admin.post("/api/sessions", json=_start_body(a_loc, plan)).json()
    weighted = next(e for e in s["exercises"] if e["reps"] is not None)
    for n in range(1, weighted["sets"] + 1):
        admin.post(
            f"/api/sessions/{s['id']}/exercises/{weighted['id']}/sets",
            json={"set_number": n, "reps": weighted["reps"], "weight_kg": 12.0, "effort": 6},
        )
    admin.post(f"/api/sessions/{s['id']}/complete")
    member_plan = gen(member, m_loc)["plan"]
    for ex in member_plan["exercises"]:
        if ex["exercise_id"] == weighted["exercise_id"] and ex["load"]:
            assert ex["load"]["change"] == "start" and ex["load"]["source"] == "rules"
