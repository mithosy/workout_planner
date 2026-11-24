"""Issue #5: recent history, access gating and the planner's recovery heuristic."""

from urllib.parse import quote

from fastapi.testclient import TestClient

from tests.conftest import TEST_ADMIN, sign_in
from tests.test_sessions import _location, _plan, _start_body


def _complete_one(client: TestClient, loc: int, level: str = "intermediate") -> tuple[dict, dict]:
    plan = _plan(client, loc, level=level)
    s = client.post("/api/sessions", json=_start_body(loc, plan, level=level)).json()
    for ex in s["exercises"]:
        unit = (
            {"reps": ex["reps"]} if ex["reps"] is not None else {"hold_seconds": ex["hold_seconds"]}
        )
        for n in range(1, ex["sets"] + 1):
            res = client.post(
                f"/api/sessions/{s['id']}/exercises/{ex['id']}/sets",
                json={"set_number": n, **unit},
            )
            assert res.status_code == 200, res.text
    done = client.post(f"/api/sessions/{s['id']}/complete").json()
    return plan, done


def test_history_lists_completed_sessions_newest_first(client: TestClient) -> None:
    loc = _location(client)
    assert client.get("/api/sessions").json() == []
    _, first = _complete_one(client, loc)
    _, second = _complete_one(client, loc)
    # a started-but-unfinished session is not history
    client.post("/api/sessions", json=_start_body(loc, _plan(client, loc)))

    items = client.get("/api/sessions").json()
    assert [i["id"] for i in items] == [second["id"], first["id"]]
    top = items[0]
    assert top["location_name"] == "Home gym" and top["completed_at"]
    assert top["exercise_count"] == len(second["exercises"])
    assert top["sets_logged"] == sum(e["sets"] for e in second["exercises"])
    assert set(top) == {
        "id",
        "location_name",
        "level",
        "minutes",
        "started_at",
        "completed_at",
        "exercise_count",
        "sets_logged",
        "cardio_minutes",  # #54
        "exercises",
    }
    assert client.get("/api/sessions?limit=1").json()[0]["id"] == second["id"]
    assert client.get("/api/sessions?limit=0").status_code == 422
    assert client.get("/api/sessions?limit=21").status_code == 422


def test_history_window_filters_by_completed_at(client: TestClient) -> None:
    """Issue #30: a half-open [from, to) window on completed_at, with a larger limit."""
    loc = _location(client)
    _, first = _complete_one(client, loc)
    _, second = _complete_one(client, loc)
    a, b = first["completed_at"], second["completed_at"]

    assert [i["id"] for i in client.get(f"/api/sessions?from={a}&to={b}").json()] == [first["id"]]
    far = "2099-01-01T00:00:00Z"
    assert [i["id"] for i in client.get(f"/api/sessions?from={a}&to={far}").json()] == [
        second["id"],
        first["id"],
    ]
    empty = "/api/sessions?from=2099-01-01T00:00:00Z&to=2099-02-01T00:00:00Z"
    assert client.get(empty).json() == []
    # an offset in the client's zone selects the same instants
    plus4 = quote("2099-01-01T04:00:00+04:00")  # "+" must be encoded in a query string
    assert [i["id"] for i in client.get(f"/api/sessions?from={a}&to={plus4}").json()] == [
        second["id"],
        first["id"],
    ]
    # window rules: both bounds, from before to; the window allows a longer list
    assert client.get(f"/api/sessions?from={a}").status_code == 422
    assert client.get(f"/api/sessions?to={b}").status_code == 422
    assert client.get(f"/api/sessions?from={b}&to={a}").status_code == 422
    assert client.get(f"/api/sessions?from={a}&to={far}&limit=200").status_code == 200
    assert client.get(f"/api/sessions?from={a}&to={far}&limit=201").status_code == 422
    assert client.get(f"/api/sessions?from={a}&to={far}&limit=1").json()[0]["id"] == second["id"]
    assert client.get("/api/sessions?from=not-a-date&to=2099-01-01T00:00:00Z").status_code == 422


def test_history_and_writes_require_login_when_gated(gated_client: TestClient) -> None:
    c = gated_client
    assert c.get("/api/sessions").status_code == 401
    assert c.get("/api/sessions/1").status_code == 401
    assert c.post("/api/sessions", json={}).status_code == 401
    assert c.post("/api/sessions/1/exercises/1/sets", json={}).status_code == 401
    assert c.post("/api/sessions/1/complete").status_code == 401
    assert c.delete("/api/sessions/1").status_code == 401

    sign_in(c, **TEST_ADMIN)
    loc = _location(c)
    _complete_one(c, loc)
    assert len(c.get("/api/sessions").json()) == 1

    c.post("/api/auth/logout")
    assert c.get("/api/sessions").status_code == 401


def test_completed_sessions_influence_next_plan(client: TestClient) -> None:
    loc = _location(client, ["dumbbells", "bench", "mat"])
    base = {"location_id": loc, "minutes": 45, "level": "intermediate"}
    before = client.post("/api/workouts/generate", json=base).json()
    assert before["history_sessions_used"] == 0

    plan, _ = _complete_one(client, loc)
    done_ids = {e["exercise_id"] for e in plan["exercises"]}

    after = client.post("/api/workouts/generate", json=base).json()
    assert after["status"] == "plan" and after["history_sessions_used"] == 1
    assert any("Recovery heuristic" in line for line in after["explanation"])
    new_ids = {e["exercise_id"] for e in after["plan"]["exercises"]}
    assert new_ids != done_ids, "history should change the selection"
    # whatever was repeated is explained as such
    for e in after["plan"]["exercises"]:
        if e["exercise_id"] in done_ids:
            assert "last session" in e["reason"]

    # explicit history in the request wins; use_history=False ignores the database
    explicit = client.post(
        "/api/workouts/generate",
        json={**base, "recent_sessions": [{"exercise_ids": sorted(done_ids)}]},
    ).json()
    assert explicit["history_sessions_used"] == 0
    # `load` is a history-derived decoration (#39), not part of the selection being compared
    strip = lambda exs: [{k: v for k, v in e.items() if k != "load"} for e in exs]  # noqa: E731
    assert strip(explicit["plan"]["exercises"]) == strip(after["plan"]["exercises"])
    stateless = client.post("/api/workouts/generate", json={**base, "use_history": False}).json()
    assert stateless["history_sessions_used"] == 0
    assert strip(stateless["plan"]["exercises"]) == strip(before["plan"]["exercises"])
    assert all(e["load"] is None for e in stateless["plan"]["exercises"])  # stateless: no history


def test_history_window_is_three_sessions(client: TestClient) -> None:
    loc = _location(client, ["dumbbells", "bench", "mat"])
    for _ in range(4):
        _complete_one(client, loc)
    res = client.post(
        "/api/workouts/generate",
        json={"location_id": loc, "minutes": 45, "level": "intermediate"},
    ).json()
    assert res["history_sessions_used"] == 3


def test_generate_needs_sign_in_and_history_can_be_switched_off(gated_client: TestClient) -> None:
    """#72: generation reads the caller's own location, so it needs a signed-in user; the
    `use_history` switch still turns the recovery heuristic off."""
    c = gated_client
    sign_in(c, **TEST_ADMIN)
    loc = _location(c, ["dumbbells", "bench", "mat"])
    _complete_one(c, loc)
    body = {"location_id": loc, "minutes": 45, "level": "intermediate"}
    assert c.post("/api/workouts/generate", json=body).json()["history_sessions_used"] == 1
    plain = c.post("/api/workouts/generate", json={**body, "use_history": False}).json()
    assert plain["history_sessions_used"] == 0
    assert not any("Recovery heuristic" in line for line in plain["explanation"])
    c.post("/api/auth/logout")
    assert c.post("/api/workouts/generate", json=body).status_code == 401
