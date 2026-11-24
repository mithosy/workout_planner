"""Issue #17: feeling note, total minutes, 15/60 minute presets and the additive schema sync."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text

from app.db import add_missing_columns, init_db
from app.planner import rules
from app.routes.sessions import NOTE_MAX
from app.stats import MAX_SESSION_MINUTES, compute_stats
from tests.conftest import TEST_ADMIN, make_client, sign_in
from tests.test_sessions import _location, _plan, _start_body


def _started(client: TestClient) -> dict:
    loc = _location(client)
    res = client.post("/api/sessions", json=_start_body(loc, _plan(client, loc)))
    assert res.status_code == 201, res.text
    return res.json()


# ---- "how it felt" note ---------------------------------------------------------------------


def test_note_save_change_clear(client: TestClient) -> None:
    s = _started(client)
    ex = s["exercises"][0]
    assert ex["note"] is None
    url = f"/api/sessions/{s['id']}/exercises/{ex['id']}/note"

    res = client.put(url, json={"note": "  Felt   strong,\n knees fine  "})
    assert res.status_code == 200, res.text
    assert res.json() == {"session_exercise_id": ex["id"], "note": "Felt strong, knees fine"}
    again = client.get(f"/api/sessions/{s['id']}").json()
    assert again["exercises"][0]["note"] == "Felt strong, knees fine"
    assert again["exercises"][1]["note"] is None  # only that exercise

    assert client.put(url, json={"note": "Too easy"}).json()["note"] == "Too easy"
    assert client.put(url, json={"note": "   "}).json()["note"] is None  # blank clears


def test_note_validation_and_state(client: TestClient) -> None:
    s = _started(client)
    ex = s["exercises"][0]
    url = f"/api/sessions/{s['id']}/exercises/{ex['id']}/note"
    assert client.put(url, json={"note": "x" * NOTE_MAX}).status_code == 200
    assert client.put(url, json={"note": "x" * (NOTE_MAX + 1)}).status_code == 422
    assert client.put(url, json={"note": 5}).status_code == 422
    assert client.put(url, json={}).status_code == 422
    assert client.put(url, json={"note": "ok", "extra": 1}).status_code == 422
    assert client.put("/api/sessions/999/exercises/1/note", json={"note": "x"}).status_code == 404
    bad = f"/api/sessions/{s['id']}/exercises/999/note"
    assert client.put(bad, json={"note": "x"}).status_code == 404

    unit = {"reps": ex["reps"]} if ex["reps"] is not None else {"hold_seconds": ex["hold_seconds"]}
    client.post(
        f"/api/sessions/{s['id']}/exercises/{ex['id']}/sets", json={"set_number": 1, **unit}
    )
    done = client.post(f"/api/sessions/{s['id']}/complete").json()
    assert done["exercises"][0]["note"] == "x" * NOTE_MAX  # kept on the completed session
    assert client.put(url, json={"note": "late"}).status_code == 409  # immutable once completed


def test_note_requires_login_when_gated(gated_client: TestClient) -> None:
    assert (
        gated_client.put("/api/sessions/1/exercises/1/note", json={"note": "x"}).status_code == 401
    )
    sign_in(gated_client, **TEST_ADMIN)
    assert (
        gated_client.put("/api/sessions/1/exercises/1/note", json={"note": "x"}).status_code == 404
    )


# ---- total minutes ---------------------------------------------------------------------------


def test_total_minutes_from_elapsed_time_with_cap(client: TestClient) -> None:
    from sqlalchemy import select
    from sqlalchemy.orm import Session, selectinload

    from app.db import get_engine
    from app.models import SessionExercise, WorkoutSession
    from app.seed import seed_demo

    now = datetime(2026, 11, 11, 12, 0, tzinfo=UTC)
    with Session(get_engine()) as db:
        seed_demo(db, sessions=3, days=10, seed=5, now=now)
        rows = list(db.scalars(select(WorkoutSession).order_by(WorkoutSession.started_at)))
        base = now - timedelta(days=2)
        for row, minutes in zip(rows, (25, 40, 600), strict=True):  # the last one left open
            row.started_at, row.completed_at = base, base + timedelta(minutes=minutes)
        db.commit()
        loaded = list(
            db.scalars(
                select(WorkoutSession).options(
                    selectinload(WorkoutSession.exercises).selectinload(SessionExercise.exercise),
                    selectinload(WorkoutSession.exercises).selectinload(SessionExercise.set_logs),
                )
            )
        )
        assert compute_stats(loaded, now=now).total_minutes == 25 + 40 + MAX_SESSION_MINUTES
    assert client.get("/api/sessions/stats").json()["total_minutes"] == 25 + 40 + 180
    assert client.get("/api/sessions?limit=20").status_code == 200


def test_empty_stats_has_zero_minutes(client: TestClient) -> None:
    assert client.get("/api/sessions/stats").json()["total_minutes"] == 0


def test_seed_includes_some_notes(client: TestClient) -> None:
    from sqlalchemy.orm import Session

    from app.db import get_engine
    from app.seed import seed_demo

    with Session(get_engine()) as db:
        seed_demo(db, sessions=6, days=20, seed=7)
    history = client.get("/api/sessions?limit=20").json()
    notes = [
        e["note"]
        for h in history
        for e in client.get(f"/api/sessions/{h['id']}").json()["exercises"]
    ]
    assert any(notes) and not all(notes)


# ---- presets ---------------------------------------------------------------------------------


def test_presets_include_15_and_60_and_generate(client: TestClient) -> None:
    assert rules.TIME_PRESETS == (15, 20, 30, 45, 60)
    assert all(rules.MIN_MINUTES <= m <= rules.MAX_MINUTES for m in rules.TIME_PRESETS)
    loc = _location(client)
    for minutes in rules.TIME_PRESETS:
        res = client.post(
            "/api/workouts/generate",
            json={
                "location_id": loc,
                "minutes": minutes,
                "level": "beginner",
                "use_history": False,
            },
        ).json()
        assert res["status"] == "plan" and res["validator"]["passed"], (minutes, res["no_plan"])
        assert res["plan"]["time"]["total_seconds"] <= minutes * 60


# ---- additive schema sync --------------------------------------------------------------------


def test_existing_database_gains_new_nullable_column(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "old.db"
    # 1. a database created by the current code, with a real started session in it
    with make_client(db_path, monkeypatch, authed=True) as c:
        s = _started(c)
        sid, seid = s["id"], s["exercises"][0]["id"]
    from app import db as app_db

    app_db.reset_engine_for_tests()
    # 2. turn it into a pre-#17 file: drop the note column
    engine = create_engine(f"sqlite:///{db_path}")
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE session_exercises DROP COLUMN note"))
    assert "note" not in {c["name"] for c in inspect(engine).get_columns("session_exercises")}
    # 3. the sync adds it back, once, without touching the rows
    assert add_missing_columns(engine) == ["session_exercises.note"]
    assert add_missing_columns(engine) == []
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE session_exercises DROP COLUMN note"))
    assert "session_exercises" in init_db(engine)  # init_db runs the sync too
    assert "note" in {c["name"] for c in inspect(engine).get_columns("session_exercises")}
    engine.dispose()
    # 4. the app starts on the old file and the old data is intact and usable
    with make_client(db_path, monkeypatch, authed=True) as c:
        again = c.get(f"/api/sessions/{sid}")
        assert again.status_code == 200 and again.json()["exercises"][0]["note"] is None
        url = f"/api/sessions/{sid}/exercises/{seid}/note"
        assert c.put(url, json={"note": "after upgrade"}).json()["note"] == "after upgrade"
    app_db.reset_engine_for_tests()


def test_sync_refuses_not_null_columns(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'strict.db'}")
    init_db(engine)
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE set_logs DROP COLUMN logged_at"))  # NOT NULL in the model
    with pytest.raises(RuntimeError, match="write a migration"):
        add_missing_columns(engine)
    engine.dispose()
