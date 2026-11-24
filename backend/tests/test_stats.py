"""Issue #15: progress summary and synthetic seed data ("dummy records verify the dashboard")."""

from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app import seed as seed_mod
from app.seed import DEMO_LOCATION, seed_demo
from app.stats import TOP_EXERCISES, WEEKS, compute_stats
from tests.conftest import TEST_ADMIN, make_client, sign_in
from tests.test_history import _complete_one
from tests.test_sessions import _location, _plan, _start_body

NOW = datetime(2026, 11, 11, 12, 0, tzinfo=UTC)  # a Wednesday


def _db() -> Session:
    from app.db import get_engine

    return Session(get_engine())


def _monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def test_empty_stats(client: TestClient) -> None:
    body = client.get("/api/sessions/stats")
    assert body.status_code == 200, body.text  # literal path must not hit /{session_id}
    s = body.json()
    assert s["completed_sessions"] == 0 and s["sets_logged"] == 0 and s["total_volume_kg"] == 0
    assert s["sessions_last_7_days"] == 0 and s["sessions_last_30_days"] == 0
    assert s["average_effort"] is None and s["last_completed_at"] is None
    assert s["first_completed_at"] is None
    assert s["patterns"] == [] and s["top_exercises"] == []
    assert len(s["weeks"]) == WEEKS
    assert all(w["sessions"] == 0 and w["sets"] == 0 for w in s["weeks"])
    starts = [date.fromisoformat(w["week_start"]) for w in s["weeks"]]
    assert starts == sorted(starts) and all(d.weekday() == 0 for d in starts)
    assert starts[-1] == _monday(datetime.now(UTC).date())


def test_stats_after_completed_sessions(client: TestClient) -> None:
    loc = _location(client)
    _, first = _complete_one(client, loc)
    _, second = _complete_one(client, loc)
    client.post("/api/sessions", json=_start_body(loc, _plan(client, loc)))  # started only
    total_sets = sum(e["sets"] for s in (first, second) for e in s["exercises"])

    s = client.get("/api/sessions/stats").json()
    assert s["completed_sessions"] == 2 and s["sets_logged"] == total_sets
    assert s["sessions_last_7_days"] == 2 and s["sessions_last_30_days"] == 2
    assert s["last_completed_at"] is not None
    # issue #30: the earliest completion anchors the month filter
    assert s["first_completed_at"] == first["completed_at"]
    assert s["last_completed_at"] == second["completed_at"]
    assert s["weeks"][-1] == {
        "week_start": _monday(datetime.now(UTC).date()).isoformat(),
        "sessions": 2,
        "sets": total_sets,
    }
    assert sum(w["sessions"] for w in s["weeks"]) == 2
    assert sum(p["sets"] for p in s["patterns"]) == total_sets
    counts = [p["sets"] for p in s["patterns"]]
    assert counts == sorted(counts, reverse=True)
    assert 1 <= len(s["top_exercises"]) <= TOP_EXERCISES
    top_sets = [e["sets"] for e in s["top_exercises"]]
    assert top_sets == sorted(top_sets, reverse=True)
    assert s["average_effort"] is None and s["total_volume_kg"] == 0  # none recorded


def test_volume_effort_and_best_weight(client: TestClient) -> None:
    loc = _location(client)
    plan = _plan(client, loc)
    sess = client.post("/api/sessions", json=_start_body(loc, plan)).json()
    ex = next(e for e in sess["exercises"] if e["reps"] is not None)
    url = f"/api/sessions/{sess['id']}/exercises/{ex['id']}/sets"
    client.post(url, json={"set_number": 1, "reps": 10, "weight_kg": 10, "effort": 6})
    client.post(url, json={"set_number": 2, "reps": 8, "weight_kg": 12.5, "effort": 9})
    client.post(f"/api/sessions/{sess['id']}/complete")

    s = client.get("/api/sessions/stats").json()
    assert s["sets_logged"] == 2 and s["total_volume_kg"] == 10 * 10 + 8 * 12.5
    assert s["average_effort"] == 7.5
    assert len(s["top_exercises"]) == 1  # exercises without a logged set are not listed
    top = s["top_exercises"][0]
    assert top["exercise_id"] == ex["exercise_id"] and top["best_weight_kg"] == 12.5
    assert top["sessions"] == 1 and top["sets"] == 2


def test_stats_require_login_when_gated(gated_client: TestClient) -> None:
    assert gated_client.get("/api/sessions/stats").status_code == 401
    sign_in(gated_client, **TEST_ADMIN)
    assert gated_client.get("/api/sessions/stats").status_code == 200


def test_seeded_dummy_records_drive_the_summary(client: TestClient) -> None:
    with _db() as db:
        assert seed_demo(db, sessions=12, days=42, seed=7) == (12, True)
    s = client.get("/api/sessions/stats").json()
    assert s["completed_sessions"] == 12
    assert sum(w["sessions"] for w in s["weeks"]) == 12  # 42 days fit in the 8-week window
    assert sum(1 for w in s["weeks"] if w["sessions"]) >= 4  # spread over several weeks
    assert sum(w["sets"] for w in s["weeks"]) == s["sets_logged"] > 0
    assert 1 <= s["sessions_last_7_days"] <= s["sessions_last_30_days"] <= 12
    assert s["average_effort"] is not None and 5 <= s["average_effort"] <= 10
    assert s["total_volume_kg"] > 0 and len(s["top_exercises"]) == TOP_EXERCISES
    # the same records feed History and the planner's recovery heuristic
    history = client.get("/api/sessions?limit=20").json()
    assert len(history) == 12 and {h["location_name"] for h in history} == {DEMO_LOCATION}
    loc = next(x["id"] for x in client.get("/api/locations").json() if x["name"] == DEMO_LOCATION)
    plan = client.post(
        "/api/workouts/generate", json={"location_id": loc, "minutes": 30, "level": "beginner"}
    ).json()
    assert plan["history_sessions_used"] == 3


def _snapshot(db: Session) -> list:
    from sqlalchemy import select

    from app.models import WorkoutSession

    rows = db.scalars(select(WorkoutSession).order_by(WorkoutSession.started_at)).all()
    return [
        (
            r.level,
            r.minutes,
            [
                (
                    e.exercise_id,
                    [(x.reps, x.hold_seconds, x.weight_kg, x.effort) for x in e.set_logs],
                )
                for e in r.exercises
            ],
        )
        for r in rows
    ]


def test_seed_is_deterministic_idempotent_and_resettable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    snaps = []
    for name in ("a.db", "b.db"):
        with make_client(tmp_path / name, monkeypatch):
            with _db() as db:
                assert seed_demo(db, sessions=6, days=21, seed=3, now=NOW) == (6, True)
                snaps.append(_snapshot(db))
                assert seed_demo(db, sessions=6, days=21, seed=3, now=NOW) == (6, False)
                assert len(_snapshot(db)) == 6  # nothing duplicated
                assert seed_demo(db, sessions=4, days=21, seed=3, now=NOW, reset=True) == (4, True)
                assert len(_snapshot(db)) == 4
    assert snaps[0] == snaps[1] and len(snaps[0]) == 6
    from app import db as app_db

    app_db.reset_engine_for_tests()


def test_week_window_and_fixed_clock(client: TestClient) -> None:
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload

    from app.models import SessionExercise, WorkoutSession

    with _db() as db:
        seed_demo(db, sessions=10, days=90, seed=1, now=NOW)
        rows = list(
            db.scalars(
                select(WorkoutSession).options(
                    selectinload(WorkoutSession.exercises).selectinload(SessionExercise.exercise),
                    selectinload(WorkoutSession.exercises).selectinload(SessionExercise.set_logs),
                )
            )
        )
        stats = compute_stats(rows, now=NOW)
    assert stats.completed_sessions == 10  # totals cover everything
    in_window = sum(w.sessions for w in stats.weeks)
    assert 0 < in_window < 10  # only the last 8 weeks are charted
    assert stats.weeks[-1].week_start == date(2026, 11, 9)
    assert stats.weeks[0].week_start == date(2026, 9, 21)
    assert stats.last_completed_at is not None and stats.last_completed_at <= NOW


def test_seed_cli_refuses_production(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    from app import db as app_db

    monkeypatch.setenv("AWP_DATABASE_URL", f"sqlite:///{tmp_path / 'prod.db'}")
    monkeypatch.setenv("AWP_ENVIRONMENT", "production")
    monkeypatch.setenv("AWP_ADMIN_USERNAME", TEST_ADMIN["username"])
    monkeypatch.setenv("AWP_ADMIN_PASSWORD", TEST_ADMIN["password"])
    app_db.reset_engine_for_tests()
    assert seed_mod.main([]) == 2
    assert "refusing" in capsys.readouterr().err
    assert not (tmp_path / "prod.db").exists()

    monkeypatch.setenv("AWP_ENVIRONMENT", "test")
    app_db.reset_engine_for_tests()
    assert seed_mod.main(["--sessions", "3", "--days", "10"]) == 0
    assert "seeded 3 synthetic workouts" in capsys.readouterr().out
    assert seed_mod.main(["--sessions", "3", "--days", "10"]) == 0
    assert "already seeded" in capsys.readouterr().out
    app_db.reset_engine_for_tests()


def test_seed_rejects_bad_arguments(client: TestClient) -> None:
    with _db() as db, pytest.raises(ValueError):
        seed_demo(db, sessions=0)
