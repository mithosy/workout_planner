"""Issue #5: start a session from a plan, log sets, complete; validation and persistence."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.conftest import make_client


def _location(client: TestClient, equipment: list[str] | None = None) -> int:
    res = client.post(
        "/api/locations", json={"name": "Home gym", "equipment": equipment or ["dumbbells", "mat"]}
    )
    assert res.status_code == 201, res.text
    return res.json()["id"]


def _plan(client: TestClient, loc: int, level: str = "beginner", minutes: int = 30) -> dict:
    res = client.post(
        "/api/workouts/generate",
        json={"location_id": loc, "minutes": minutes, "level": level, "use_history": False},
    )
    assert res.status_code == 200 and res.json()["status"] == "plan", res.text
    return res.json()["plan"]


def _start_body(loc: int, plan: dict, level: str = "beginner") -> dict:
    return {
        "location_id": loc,
        "level": level,
        "minutes": plan["minutes_budget"],
        "exercises": [
            {
                "exercise_id": e["exercise_id"],
                "sets": e["sets"],
                "reps": e["reps"],
                "hold_seconds": e["hold_seconds"],
                "reason": e["reason"],
            }
            for e in plan["exercises"]
        ],
    }


def _start(client: TestClient, loc: int | None = None) -> dict:
    loc = loc or _location(client)
    plan = _plan(client, loc)
    res = client.post("/api/sessions", json=_start_body(loc, plan))
    assert res.status_code == 201, res.text
    return res.json()


def test_start_session_from_plan(client: TestClient) -> None:
    loc = _location(client)
    plan = _plan(client, loc)
    body = _start_body(loc, plan)
    res = client.post("/api/sessions", json=body)
    assert res.status_code == 201, res.text
    s = res.json()
    assert s["status"] == "started" and s["completed_at"] is None
    assert s["location_name"] == "Home gym" and s["level"] == "beginner"
    assert [e["exercise_id"] for e in s["exercises"]] == [
        e["exercise_id"] for e in plan["exercises"]
    ]
    assert [e["position"] for e in s["exercises"]] == list(range(1, len(plan["exercises"]) + 1))
    assert all(e["set_logs"] == [] for e in s["exercises"])
    assert client.get(f"/api/sessions/{s['id']}").json() == s


@pytest.mark.parametrize(
    "mutate",
    [
        lambda b: b.update(location_id=999),  # 404
        lambda b: b["exercises"][0].update(exercise_id="Nope"),
        lambda b: b["exercises"].append(dict(b["exercises"][0])),  # duplicate
        lambda b: b.update(exercises=[]),
        lambda b: b["exercises"][0].update(sets=0),
        lambda b: b["exercises"][0].update(sets=99),
        lambda b: b["exercises"][0].update(reps=-5, hold_seconds=None),
        lambda b: b["exercises"][0].update(reps=None, hold_seconds=None),
        lambda b: b["exercises"][0].update(reps=10, hold_seconds=30),
        lambda b: b.update(level="expert"),
        lambda b: b.update(minutes=5),
        lambda b: b.update(extra="x"),
    ],
)
def test_start_session_rejects_invalid_payloads(client: TestClient, mutate) -> None:
    loc = _location(client)
    body = _start_body(loc, _plan(client, loc))
    mutate(body)
    res = client.post("/api/sessions", json=body)
    assert res.status_code in (404, 422), res.text


def test_log_sets_upsert_and_complete(client: TestClient) -> None:
    s = _start(client)
    sid, ex = s["id"], s["exercises"][0]
    url = f"/api/sessions/{sid}/exercises/{ex['id']}/sets"
    unit = {"reps": ex["reps"]} if ex["reps"] is not None else {"hold_seconds": ex["hold_seconds"]}

    res = client.post(url, json={"set_number": 1, **unit, "weight_kg": 12.5, "effort": 7})
    assert res.status_code == 200, res.text
    first = res.json()
    assert first["set_number"] == 1 and first["weight_kg"] == 12.5 and first["effort"] == 7

    # same set number overwrites instead of duplicating
    res = client.post(url, json={"set_number": 1, **unit, "effort": 8})
    assert res.status_code == 200 and res.json()["id"] == first["id"]
    assert res.json()["effort"] == 8 and res.json()["weight_kg"] is None
    client.post(url, json={"set_number": 2, **unit})
    logs = client.get(f"/api/sessions/{sid}").json()["exercises"][0]["set_logs"]
    assert [log["set_number"] for log in logs] == [1, 2]

    res = client.post(f"/api/sessions/{sid}/complete")
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "completed" and res.json()["completed_at"]

    # completed sessions are immutable
    assert client.post(url, json={"set_number": 3, **unit}).status_code == 409
    assert client.post(f"/api/sessions/{sid}/complete").status_code == 409
    assert client.delete(f"/api/sessions/{sid}").status_code == 409


def test_set_timing_and_exercise_finish(client: TestClient) -> None:
    """Issue #37: measured active/rest seconds per set and a per-exercise finish."""
    loc = _location(client)
    plan = _plan(client, loc)
    s = client.post("/api/sessions", json=_start_body(loc, plan)).json()
    first, second = s["exercises"][0], s["exercises"][1]
    assert first["rest_seconds"] == 60 and first["completed_at"] is None  # beginner rule
    unit = {"reps": first["reps"]} if first["reps"] is not None else {"hold_seconds": 30}

    # finishing before any set is logged is refused
    url = f"/api/sessions/{s['id']}/exercises/{first['id']}"
    assert client.post(f"{url}/finish").status_code == 422

    logged = client.post(
        f"{url}/sets", json={"set_number": 1, **unit, "active_seconds": 42, "rest_seconds": 60}
    )
    assert logged.status_code == 200, logged.text
    assert logged.json()["active_seconds"] == 42 and logged.json()["rest_seconds"] == 60
    untimed = client.post(f"{url}/sets", json={"set_number": 2, **unit})
    assert untimed.json()["active_seconds"] is None and untimed.json()["rest_seconds"] is None
    for bad in ({"active_seconds": -1}, {"rest_seconds": 3601}):
        res = client.post(f"{url}/sets", json={"set_number": 3, **unit, **bad})
        assert res.status_code == 422, res.text

    done = client.post(f"{url}/finish")
    assert done.status_code == 200, done.text
    stamp = done.json()["completed_at"]
    assert client.post(f"{url}/finish").json()["completed_at"] == stamp  # idempotent

    body = client.get(f"/api/sessions/{s['id']}").json()
    ex = {e["id"]: e for e in body["exercises"]}
    assert ex[first["id"]]["completed_at"] == stamp
    assert ex[first["id"]]["set_logs"][0]["active_seconds"] == 42
    assert ex[second["id"]]["completed_at"] is None
    assert client.post(f"/api/sessions/{s['id']}/exercises/999/finish").status_code == 404

    client.post(f"/api/sessions/{s['id']}/complete")
    assert client.post(f"{url}/finish").status_code == 409


def test_exercise_finish_requires_login_when_gated(gated_client: TestClient) -> None:
    assert gated_client.post("/api/sessions/1/exercises/1/finish").status_code == 401


def test_warm_up_is_a_timed_block_outside_the_history(client: TestClient) -> None:
    """Issue #42: the warm-up joins the session as one block and never skews variety."""
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from app.db import get_engine
    from app.routes.sessions import recent_exercise_ids

    loc = _location(client)
    plan = _plan(client, loc)
    assert plan["warm_up"]["exercise_id"], "the test location has a catalog warm-up"
    body = _start_body(loc, plan)
    body["exercises"].insert(
        0,
        {
            "exercise_id": plan["warm_up"]["exercise_id"],
            "sets": 1,
            "reps": None,
            "hold_seconds": plan["warm_up"]["minutes"] * 60,
            "reason": plan["warm_up"]["suggestion"],
            "role": "warm_up",
        },
    )
    res = client.post("/api/sessions", json=body)
    assert res.status_code == 201, res.text
    s = res.json()
    warm, first_main = s["exercises"][0], s["exercises"][1]
    assert warm["role"] == "warm_up" and warm["hold_seconds"] == 180 and warm["sets"] == 1
    assert first_main["role"] == "main" and warm["position"] == 1
    for ex, unit in ((warm, {"hold_seconds": 170, "active_seconds": 170}), (first_main, None)):
        unit = unit or (
            {"reps": ex["reps"]} if ex["reps"] is not None else {"hold_seconds": ex["hold_seconds"]}
        )
        ok = client.post(
            f"/api/sessions/{s['id']}/exercises/{ex['id']}/sets", json={"set_number": 1, **unit}
        )
        assert ok.status_code == 200, ok.text
    assert client.post(f"/api/sessions/{s['id']}/complete").status_code == 200
    again = client.get(f"/api/sessions/{s['id']}").json()
    assert again["exercises"][0]["role"] == "warm_up"
    from app.models import User

    with Session(get_engine()) as db:
        admin = db.scalar(select(User).where(User.role == "admin"))
        assert admin is not None
        recent = recent_exercise_ids(db, admin)
    assert recent and first_main["exercise_id"] in recent[0]
    assert warm["exercise_id"] not in recent[0]


def test_complete_requires_a_logged_set(client: TestClient) -> None:
    s = _start(client)
    assert client.post(f"/api/sessions/{s['id']}/complete").status_code == 422


@pytest.mark.parametrize(
    "payload",
    [
        {"set_number": 0, "reps": 10},
        {"set_number": 11, "reps": 10},
        {"set_number": 1, "reps": 0},
        {"set_number": 1, "reps": -1},
        {"set_number": 1, "reps": 101},
        {"set_number": 1, "reps": "ten"},
        {"set_number": 1, "reps": 10, "weight_kg": 0},
        {"set_number": 1, "reps": 10, "weight_kg": -20},
        {"set_number": 1, "reps": 10, "weight_kg": 501},
        {"set_number": 1, "reps": 10, "weight_kg": "heavy"},
        {"set_number": 1, "reps": 10, "effort": 0},
        {"set_number": 1, "reps": 10, "effort": 11},
        {"set_number": 1, "reps": 10, "effort": 7.5},
        {"set_number": 1},
        {"set_number": 1, "reps": 10, "hold_seconds": 30},
        {"set_number": 1, "reps": 10, "extra": 1},
    ],
)
def test_log_set_rejects_invalid_values(client: TestClient, payload: dict) -> None:
    s = _start(client)
    ex = next(e for e in s["exercises"] if e["reps"] is not None)  # a dynamic exercise
    res = client.post(f"/api/sessions/{s['id']}/exercises/{ex['id']}/sets", json=payload)
    assert res.status_code == 422, res.text


def test_log_set_unit_must_match_exercise(client: TestClient) -> None:
    loc = _location(client, ["mat"])
    plan = _plan(client, loc)
    s = client.post("/api/sessions", json=_start_body(loc, plan)).json()
    static = next((e for e in s["exercises"] if e["hold_seconds"] is not None), None)
    assert static is not None, "mat + beginner should include a plank-style hold"
    url = f"/api/sessions/{s['id']}/exercises/{static['id']}/sets"
    assert client.post(url, json={"set_number": 1, "reps": 10}).status_code == 422
    assert client.post(url, json={"set_number": 1, "hold_seconds": 30}).status_code == 200


def test_unknown_session_or_exercise(client: TestClient) -> None:
    s = _start(client)
    assert client.get("/api/sessions/999").status_code == 404
    assert client.post("/api/sessions/999/complete").status_code == 404
    bad = f"/api/sessions/{s['id']}/exercises/999/sets"
    assert client.post(bad, json={"set_number": 1, "reps": 10}).status_code == 404
    other = _start(client, loc=s["location_id"])  # an exercise row from another session
    cross = f"/api/sessions/{s['id']}/exercises/{other['exercises'][0]['id']}/sets"
    assert client.post(cross, json={"set_number": 1, "reps": 10}).status_code == 404


def test_discard_started_session(client: TestClient) -> None:
    s = _start(client)
    assert client.delete(f"/api/sessions/{s['id']}").status_code == 204
    assert client.get(f"/api/sessions/{s['id']}").status_code == 404
    assert client.delete(f"/api/sessions/{s['id']}").status_code == 404


def test_sets_survive_backend_restart(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_path = tmp_path / "restart.db"
    with make_client(db_path, monkeypatch, authed=True) as c:
        s = _start(c)
        ex = s["exercises"][0]
        unit = (
            {"reps": ex["reps"]} if ex["reps"] is not None else {"hold_seconds": ex["hold_seconds"]}
        )
        c.post(
            f"/api/sessions/{s['id']}/exercises/{ex['id']}/sets",
            json={"set_number": 1, **unit, "weight_kg": 8},
        )
    with make_client(db_path, monkeypatch, authed=True) as c:  # new engine + app, same file
        again = c.get(f"/api/sessions/{s['id']}")
        assert again.status_code == 200
        logs = again.json()["exercises"][0]["set_logs"]
        assert len(logs) == 1 and logs[0]["weight_kg"] == 8
    from app import db

    db.reset_engine_for_tests()
