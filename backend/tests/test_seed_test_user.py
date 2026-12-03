"""Issue #88: the synthetic test account — four locations and two weeks of completed workouts."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app import seed_test_user as mod
from app.catalog.loader import sync_catalog_to_db
from app.models import Location, SessionExercise, User, WorkoutSession
from app.seed_test_user import (
    DAYS,
    LOCATIONS,
    SCHEDULE,
    TEST_PASSWORD,
    TEST_USERNAME,
    seed_test_user,
)
from tests.conftest import sign_in

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)


def _db() -> Session:
    from app.db import get_engine

    return Session(get_engine())


def _utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _seed(**kwargs) -> mod.TestUserSeed:
    with _db() as db:
        sync_catalog_to_db(db)
        return seed_test_user(db, now=NOW, **kwargs)


def _rows() -> tuple[User, list[Location], list[WorkoutSession]]:
    with _db() as db:
        user = db.scalar(select(User).where(User.username == TEST_USERNAME))
        assert user is not None
        locations = list(db.scalars(select(Location).where(Location.user_id == user.id)))
        sessions = list(
            db.scalars(
                select(WorkoutSession)
                .join(WorkoutSession.location)
                .where(Location.user_id == user.id)
                .order_by(WorkoutSession.started_at)
                .options(
                    selectinload(WorkoutSession.location),
                    selectinload(WorkoutSession.exercises).selectinload(SessionExercise.set_logs),
                )
            )
        )
        return user, locations, sessions


def test_seed_writes_the_account_its_locations_and_two_weeks_of_history(
    client: TestClient,
) -> None:
    out = _seed()
    assert out.created and out.username == TEST_USERNAME
    assert out.sessions == len(SCHEDULE) == 12
    assert out.locations == [name for name, _ in LOCATIONS] and len(out.locations) == 4

    user, locations, sessions = _rows()
    assert user.role == "member" and user.is_active and not user.must_change_password
    assert sorted(loc.name for loc in locations) == sorted(out.locations)
    assert all(loc.name.endswith("(test)") for loc in locations)
    assert len(sessions) == 12 and all(s.status == "completed" for s in sessions)
    assert len({s.location_id for s in sessions}) == 4  # every location was used

    window_start = NOW - timedelta(days=DAYS)
    completed = [_utc(s.completed_at) for s in sessions]
    assert all(window_start <= c <= NOW for c in completed)
    assert completed == sorted(completed)  # schedule order, no two overlapping
    assert all(_utc(s.started_at) < _utc(s.completed_at) for s in sessions)
    assert NOW - completed[-1] < timedelta(hours=6)  # "today" is not empty
    assert completed[0] < NOW - timedelta(days=12)  # and the history really spans two weeks

    exercises = [se for s in sessions for se in s.exercises]
    roles = {se.role for se in exercises}
    assert roles == {"warm_up", "main", "cardio"}
    cardio_sessions = [
        s for s in sessions if all(se.role != "main" for se in s.exercises) and s.exercises
    ]
    assert len(cardio_sessions) == 1 and cardio_sessions[0].minutes == 20
    for se in exercises:
        if se.role == "warm_up":
            assert se.planned_sets == 1 and se.planned_hold_seconds and len(se.set_logs) == 1
        elif se.role == "cardio":
            assert se.planned_sets == 1 and se.planned_duration_seconds
            assert [log.duration_seconds for log in se.set_logs] == [
                se.set_logs[0].duration_seconds
            ]
    unlogged = [se for se in exercises if se.role == "main" and not se.set_logs]
    assert len(unlogged) == 1 and unlogged[0].completed_at is None
    logged = [se for se in exercises if se.set_logs]
    assert all(se.completed_at is not None for se in logged)
    assert all(
        log.effort and log.active_seconds is not None and log.rest_seconds is not None
        for se in logged
        for log in se.set_logs
    )
    # the progression rule saw the earlier sessions: later workouts carry a suggestion
    changes = {se.suggestion_change for se in exercises if se.suggested_weight_kg}
    assert changes >= {"up", "same"}, changes
    assert any(se.suggestion_change == "start" for se in exercises)
    assert any(se.note for se in exercises)


def test_seed_is_idempotent_and_reset_rebuilds(client: TestClient) -> None:
    assert _seed().created
    again = _seed()
    assert not again.created and again.sessions == 12 and len(again.locations) == 4
    first_starts = {s.started_at for s in _rows()[2]}

    # the owner changed the password in the meantime; --reset restores the documented one
    with _db() as db:
        from app import accounts

        user = db.scalar(select(User).where(User.username == TEST_USERNAME))
        accounts.set_password(db, user, "something-else-entirely")
        db.commit()
    res = client.post(
        "/api/auth/login", json={"username": TEST_USERNAME, "password": TEST_PASSWORD}
    )
    assert res.status_code == 401

    out = _seed(reset=True, seed=3)
    assert out.created and out.sessions == 12
    _, locations, sessions = _rows()
    assert len(locations) == 4 and len(sessions) == 12  # replaced, not duplicated
    assert {s.started_at for s in sessions} != first_starts  # a different seed, different times
    sign_in(client, TEST_USERNAME, TEST_PASSWORD)


def test_member_sees_the_history_and_the_admin_does_not(client: TestClient) -> None:
    _seed()
    assert client.get("/api/sessions").json() == []  # the signed-in admin: nothing changed
    sign_in(client, TEST_USERNAME, TEST_PASSWORD)
    history = client.get("/api/sessions", params={"limit": 20}).json()
    assert len(history) == 12
    assert {h["location_name"] for h in history} == {name for name, _ in LOCATIONS}
    assert len(client.get("/api/locations").json()) == 4
    stats = client.get("/api/sessions/stats").json()
    assert stats["completed_sessions"] == 12 and stats["sets_logged"] > 12
    assert stats["total_volume_kg"] > 0


def test_refuses_production(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.config import get_settings

    monkeypatch.setenv("AWP_ENVIRONMENT", "production")
    get_settings.cache_clear()
    try:
        assert mod.main([]) == 2
    finally:
        get_settings.cache_clear()
    with _db() as db:
        assert db.scalar(select(User).where(User.username == TEST_USERNAME)) is None
