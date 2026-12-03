"""A synthetic test account for trying the app end to end (issue #88): one member user with
four locations of clearly different equipment and two weeks of completed workouts spread across
them, recorded the way the app records a real workout (warm-up block, cardio block, suggested
weights from the progression rule, logged sets with effort, timing and notes).

    cd backend
    uv run python -m app.seed_test_user            # create the account and its history
    uv run python -m app.seed_test_user --reset    # wipe its locations and workouts, reseed
    uv run python -m app.seed_test_user --seed 3   # a different, still deterministic, history

Sign in as `tester` with the password `tester-password-1` (development only: the account is
synthetic by construction and the module refuses to run when AWP_ENVIRONMENT=production).
Everything it writes belongs to that account and the locations are labelled "(test)"; nothing is
written for any other user.
"""

from __future__ import annotations

import argparse
import hashlib
import random
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app import accounts
from app.catalog.loader import load_catalog, sync_catalog_to_db
from app.catalog.schema import Equipment, Level
from app.config import get_settings
from app.db import get_engine, init_db
from app.models import Location, Profile, SessionExercise, SetLog, User, WorkoutSession
from app.planner import rules
from app.planner.engine import generate
from app.planner.models import Goal, PlannerInput
from app.planner.progression import gear_for, suggest
from app.routes.sessions import load_hints_from_history, recent_exercise_ids

TEST_USERNAME = "tester"
TEST_PASSWORD = "tester-password-1"  # dev only; see the module docstring
TEST_DISPLAY_NAME = "Test User"
DAYS = 14  # the history spans the last two weeks

E = Equipment
LOCATIONS: tuple[tuple[str, tuple[Equipment, ...]], ...] = (
    ("Home (test)", (E.dumbbells, E.bench, E.mat, E.bands, E.pull_up_bar, E.jump_rope)),
    (
        "Campus gym (test)",
        (
            E.dumbbells,
            E.barbell,
            E.bench,
            E.cable_station,
            E.lat_pulldown_machine,
            E.leg_press_machine,
            E.chest_press_machine,
            E.treadmill,
            E.rowing_machine,
            E.mat,
        ),
    ),
    ("Hotel room (test)", (E.mat, E.towel)),
    ("Park (test)", (E.pull_up_bar, E.dip_station, E.outdoors)),
)

# One row per workout, most distant first: (days ago, location index, minutes, level, goal).
# The first four are beginner workouts, then the account "moves up" to intermediate; one is a
# cardio session at the gym; the last one ends a few hours before now so "today" is never empty.
SCHEDULE: tuple[tuple[int, int, int, Level, Goal], ...] = (
    (14, 0, 30, Level.beginner, "general_strength"),
    (13, 1, 45, Level.beginner, "general_strength"),
    (11, 0, 20, Level.beginner, "general_strength"),
    (10, 3, 30, Level.beginner, "general_strength"),
    (9, 1, 20, Level.intermediate, "cardio"),
    (7, 2, 15, Level.intermediate, "general_strength"),
    (6, 2, 20, Level.intermediate, "general_strength"),
    (5, 1, 45, Level.intermediate, "general_strength"),
    (3, 0, 30, Level.intermediate, "general_strength"),
    (2, 3, 30, Level.intermediate, "general_strength"),
    (1, 1, 60, Level.intermediate, "general_strength"),
    (0, 0, 30, Level.intermediate, "general_strength"),
)
UNLOGGED_SESSION = 7  # the last main exercise of this workout is left unlogged (ran out of time)
MORNING_HOURS = (2, 3)  # UTC: early morning and evening in the Gulf, where the app is used
EVENING_HOURS = (13, 14, 15)
NOTES = (
    "Felt strong today",
    "Last set was tough",
    "Form felt better than last time",
    "A bit tired, kept the weight",
    "Shoulder was fine",
)
# Starting weights by the kit an exercise needs, when there is no logged history to progress from
START_KG = {
    E.dumbbells: (6.0, 2.0, 6),  # base, step, variants → 6–16 kg
    E.barbell: (20.0, 5.0, 4),  # 20–35 kg
    E.cable_station: (10.0, 2.5, 5),  # 10–20 kg
    E.lat_pulldown_machine: (25.0, 5.0, 4),
    E.leg_press_machine: (40.0, 10.0, 4),
    E.chest_press_machine: (20.0, 5.0, 4),
}


@dataclass
class TestUserSeed:
    user_id: int
    username: str
    created: bool  # False: the account already had workouts and nothing was written
    locations: list[str] = field(default_factory=list)
    sessions: int = 0
    first_completed_at: datetime | None = None
    last_completed_at: datetime | None = None


def _start_weight(ex_equipment: list[Equipment], exercise_id: str) -> float | None:
    """A stable starting weight for an exercise that uses loadable kit, else None."""
    for item, (base, step, variants) in START_KG.items():
        if item in ex_equipment:
            digest = int(hashlib.sha256(exercise_id.encode()).hexdigest(), 16)
            return base + step * (digest % variants)
    return None


def _ensure_user(db: Session) -> tuple[User, bool]:
    user = accounts.get_user_by_username(db, TEST_USERNAME)
    if user is not None:
        return user, False
    user = accounts.create_user(
        db, TEST_USERNAME, TEST_PASSWORD, display_name=TEST_DISPLAY_NAME, role="member"
    )
    return user, True


def _ensure_profile(db: Session, user: User) -> None:
    if db.get(Profile, user.id) is None:
        db.add(Profile(user_id=user.id, goal="strength", level="intermediate", ai=True))
        db.flush()


def _user_sessions(db: Session, user: User) -> list[WorkoutSession]:
    return list(
        db.scalars(
            select(WorkoutSession)
            .join(WorkoutSession.location)
            .where(Location.user_id == user.id)
            .options(selectinload(WorkoutSession.exercises).selectinload(SessionExercise.set_logs))
        )
    )


def _user_locations(db: Session, user: User) -> list[Location]:
    return list(db.scalars(select(Location).where(Location.user_id == user.id)))


def _wipe(db: Session, user: User) -> None:
    """Delete the account's workouts and locations (photos go with the locations)."""
    for row in _user_sessions(db, user):
        db.delete(row)
    db.flush()
    for loc in _user_locations(db, user):
        db.delete(loc)
    db.flush()


def _starts(now: datetime, rng: random.Random) -> list[datetime]:
    """One start time per schedule row, in schedule order, at least eight hours apart and all
    at least two hours before `now`."""
    starts: list[datetime] = []
    for days_ago, *_ in SCHEDULE:
        if days_ago == 0:
            starts.append(now - timedelta(hours=rng.uniform(2.5, 5.0)))
            continue
        hours = MORNING_HOURS if rng.random() < 0.4 else EVENING_HOURS
        day = now - timedelta(days=days_ago)
        starts.append(
            day.replace(
                hour=rng.choice(hours), minute=rng.randrange(0, 60, 5), second=0, microsecond=0
            )
        )
    limit = now - timedelta(hours=2)
    for i in range(len(starts) - 1, -1, -1):  # walk back so the order survives near midnight
        starts[i] = min(starts[i], limit)
        limit = starts[i] - timedelta(hours=8)
    return starts


def _log_sets(
    se: SessionExercise,
    *,
    level: Level,
    weight: float | None,
    at: datetime,
    rng: random.Random,
) -> datetime:
    """Append realistic set logs to a main exercise; returns the time the exercise ended.

    Each exercise has a day: easy (every rep at a comfortable effort, so the progression rule
    moves up next time), ordinary (the last set may lose a rep), or hard (very high effort and a
    short last set, so the rule backs off)."""
    day = rng.random()
    if day < 0.35:
        efforts, fatigue = (4, 6), 0
    elif day < 0.85:
        efforts, fatigue = (6, 8), rng.choice((0, 1))
    else:
        efforts, fatigue = (8, 10), 3
    rest = rules.REST_SECONDS[level]
    for n in range(1, se.planned_sets + 1):
        last = n == se.planned_sets
        drop = fatigue if last else 0
        if se.planned_reps is not None:
            reps = max(1, se.planned_reps - drop)
            active = reps * rng.randint(3, 4)
            hold = None
        else:
            reps = None
            hold = max(5, (se.planned_hold_seconds or 30) - 5 * drop)
            active = hold
        rest_taken = 0 if last else rest + rng.randint(-10, 15)
        at = at + timedelta(seconds=active + rest_taken)
        se.set_logs.append(
            SetLog(
                set_number=n,
                reps=reps,
                hold_seconds=hold,
                weight_kg=weight,
                effort=min(10, rng.randint(*efforts) + (1 if drop else 0)),
                active_seconds=active,
                rest_seconds=rest_taken,
                logged_at=at,
            )
        )
    return at


def seed_test_user(
    db: Session,
    *,
    seed: int = 11,
    reset: bool = False,
    now: datetime | None = None,
) -> TestUserSeed:
    """Create the test account with its locations and two weeks of completed workouts.

    Idempotent: when the account already has workouts and `reset` is false nothing is written.
    With `reset`, its locations and workouts are deleted and seeded again, and the password is
    set back to the documented one.
    """
    now = now or datetime.now(UTC)
    catalog = load_catalog()
    user, new_user = _ensure_user(db)
    _ensure_profile(db, user)
    existing = _user_sessions(db, user)
    if existing and not reset:
        db.commit()
        locations = [loc.name for loc in _user_locations(db, user)]
        done = sorted(s.completed_at for s in existing if s.completed_at is not None)
        return TestUserSeed(
            user.id,
            user.username,
            False,
            locations,
            len(existing),
            done[0] if done else None,
            done[-1] if done else None,
        )
    if not new_user and reset:
        accounts.set_password(db, user, TEST_PASSWORD)
        user.is_active = True
    _wipe(db, user)

    locations = [
        Location(name=name, equipment=",".join(e.value for e in kit), user_id=user.id)
        for name, kit in LOCATIONS
    ]
    db.add_all(locations)
    db.flush()

    rng = random.Random(seed)
    starts = _starts(now, rng)
    first = last = None
    for i, ((_, loc_index, minutes, level, goal), started) in enumerate(
        zip(SCHEDULE, starts, strict=True)
    ):
        location = locations[loc_index]
        kit = {Equipment(e) for e in location.equipment.split(",") if e} | {Equipment.bodyweight}
        # the same inputs the generate route derives from the caller's own history
        recent = recent_exercise_ids(db, user, rules.HISTORY_WINDOW)
        hints = load_hints_from_history(db, user)
        result = generate(
            catalog,
            PlannerInput(
                available_equipment=kit,
                minutes=minutes,
                level=level,
                recent_sessions=recent,
                seed=seed * 100 + i,
                load_hints=hints,
                goal=goal,
            ),
        )
        plan = result.plan
        if plan is None:
            reason = result.no_plan.message if result.no_plan else "unknown"
            raise RuntimeError(
                f"no plan for synthetic workout {i} at {location.name!r} ({minutes} min, "
                f"{level.value}, {goal}): {reason}"
            )
        row = WorkoutSession(
            location_id=location.id,
            level=level.value,
            minutes=plan.minutes_budget,
            requested_mode="rules",
            actual_mode="rules",
            status="completed",
            started_at=started,
        )
        at = started + timedelta(seconds=rng.randint(30, 120))
        position = 0
        if plan.warm_up.exercise_id:  # the session's first timed block (#42)
            position += 1
            seconds = plan.warm_up.minutes * 60
            at = at + timedelta(seconds=seconds)
            warm = SessionExercise(
                exercise_id=plan.warm_up.exercise_id,
                position=position,
                planned_sets=1,
                planned_hold_seconds=seconds,
                reason=plan.warm_up.suggestion,
                role="warm_up",
                completed_at=at,
            )
            warm.set_logs.append(
                SetLog(
                    set_number=1,
                    hold_seconds=seconds,
                    effort=rng.randint(3, 5),
                    active_seconds=seconds,
                    rest_seconds=0,
                    logged_at=at,
                )
            )
            row.exercises.append(warm)
        mains = [ex for ex in plan.exercises if ex.duration_seconds is None]
        for ex in plan.exercises:
            position += 1
            hint = hints.get(ex.exercise_id)
            load = suggest(hint, gear_for(ex.equipment), ex.reps)  # #90: every weighted gear
            cardio = ex.duration_seconds is not None
            se = SessionExercise(
                exercise_id=ex.exercise_id,
                position=position,
                planned_sets=ex.sets,
                planned_reps=ex.reps,
                planned_hold_seconds=ex.hold_seconds,
                planned_duration_seconds=ex.duration_seconds,
                reason=ex.reason,
                role="cardio" if cardio else "main",
                suggested_weight_kg=load.weight_kg if load else None,
                suggestion_change=load.change if load else None,
                suggestion_source=load.source if load else None,
                suggestion_basis=load.basis if load else None,
            )
            row.exercises.append(se)
            if i == UNLOGGED_SESSION and mains and ex is mains[-1]:
                continue  # ran out of time: planned, never started
            at = at + timedelta(seconds=rules.TRANSITION_SECONDS)
            if cardio:
                assert ex.duration_seconds is not None
                done = max(60, ex.duration_seconds - 60 * rng.randint(0, 1))
                at = at + timedelta(seconds=done)
                se.set_logs.append(
                    SetLog(
                        set_number=1,
                        duration_seconds=done,
                        effort=rng.randint(5, 7),
                        active_seconds=done,
                        rest_seconds=0,
                        logged_at=at,
                    )
                )
            else:
                weight = (
                    load.weight_kg
                    if load and load.weight_kg
                    else _start_weight(ex.equipment, ex.exercise_id)
                )
                at = _log_sets(se, level=level, weight=weight, at=at, rng=rng)
            se.completed_at = at
            if (i + position) % 3 == 0:
                se.note = NOTES[(i + position) % len(NOTES)]
        completed = min(at + timedelta(seconds=rng.randint(20, 90)), now)
        row.completed_at = completed
        db.add(row)
        db.flush()  # the next workout's history and load hints must see this one
        first = first or completed
        last = completed
    db.commit()
    return TestUserSeed(
        user.id,
        user.username,
        True,
        [loc.name for loc in locations],
        len(SCHEDULE),
        first,
        last,
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--seed", type=int, default=11)
    ap.add_argument(
        "--reset", action="store_true", help="delete the account's locations and workouts, reseed"
    )
    args = ap.parse_args(argv)
    settings = get_settings()
    if settings.is_production:
        print("refusing to seed a synthetic account in production", file=sys.stderr)
        return 2
    init_db()
    with Session(get_engine()) as db:
        sync_catalog_to_db(db)
        try:
            out = seed_test_user(db, seed=args.seed, reset=args.reset)
        except (RuntimeError, accounts.AccountError) as exc:
            print(str(exc), file=sys.stderr)
            return 2
    span = ""
    if out.first_completed_at and out.last_completed_at:
        span = f" from {out.first_completed_at:%d %b} to {out.last_completed_at:%d %b %H:%M} UTC"
    if out.created:
        print(
            f"seeded user {out.username!r} (id {out.user_id}) with {len(out.locations)} locations "
            f"and {out.sessions} completed workouts{span}"
        )
    else:
        print(
            f"already seeded: {out.username!r} has {out.sessions} workouts in "
            f"{len(out.locations)} locations{span} (use --reset to regenerate)"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
