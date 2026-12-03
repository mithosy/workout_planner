"""Session logging and recent history (issue #5).

Journey: start a session from a generated plan → log sets per exercise → complete. Completed
sessions are immutable and feed the planner's recovery heuristic (see `recent_exercise_ids`).
Every endpoint here is personal data: it needs a signed-in user and only sees sessions whose
location belongs to that user (#72); another user's session id answers 404.
"""

from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.auth import require_user
from app.catalog.loader import load_catalog
from app.catalog.schema import Level
from app.db import get_session
from app.models import Location, SessionExercise, SetLog, User, WorkoutSession
from app.planner import rules
from app.planner.models import ActualMode, Mode
from app.planner.progression import (
    Gear,
    LastPerformance,
    LoadHint,
    LoadSuggestion,
    PastSet,
    gear_for,
    hint_from,
)
from app.routes.locations import owned_location
from app.stats import StatsOut, compute_stats

router = APIRouter(prefix="/api/sessions", tags=["sessions"])

# --- server-side bounds (brief §3: reject negative, zero-where-not-allowed, absurd values) ---
MAX_EXERCISES_PER_SESSION = 8
PLANNED_SETS = (1, 6)
PLANNED_REPS = (1, 50)
PLANNED_HOLD_SECONDS = (5, 300)
SET_NUMBER = (1, 10)
LOGGED_REPS = (1, 100)
LOGGED_HOLD_SECONDS = (1, 600)
PLANNED_DURATION_SECONDS = (60, 3600)  # #54: a cardio block, 1–60 min
LOGGED_DURATION_SECONDS = (60, 7200)
WEIGHT_KG = (0.0, 500.0)  # exclusive lower bound: omit the field for bodyweight sets
EFFORT = (1, 10)
SET_SECONDS = (0, 3600)  # measured active or rest time of one set
NOTE_MAX = 280
HISTORY_DEFAULT, HISTORY_MAX = 10, 20
# With a completed-at window (one month in the UI) the list may be longer.
HISTORY_WINDOW_MAX = 200


class ExerciseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    exercise_id: str = Field(min_length=1, max_length=80)
    sets: int = Field(ge=PLANNED_SETS[0], le=PLANNED_SETS[1])
    reps: int | None = Field(default=None, ge=PLANNED_REPS[0], le=PLANNED_REPS[1])
    hold_seconds: int | None = Field(
        default=None, ge=PLANNED_HOLD_SECONDS[0], le=PLANNED_HOLD_SECONDS[1]
    )
    # #54: a cardio block is one timed set of `duration_seconds`
    duration_seconds: int | None = Field(
        default=None, ge=PLANNED_DURATION_SECONDS[0], le=PLANNED_DURATION_SECONDS[1]
    )
    reason: str = Field(default="", max_length=500)
    load: LoadSuggestion | None = None  # what the plan showed; kept with the session (#39)
    # the warm-up is one timed block (#42); a cardio block is a timed block logged in minutes (#54)
    role: Literal["main", "warm_up", "cardio"] = "main"

    @model_validator(mode="after")
    def _one_unit(self) -> "ExerciseIn":
        units = [self.reps, self.hold_seconds, self.duration_seconds]
        if sum(u is not None for u in units) != 1:
            raise ValueError("give exactly one of reps, hold_seconds or duration_seconds")
        if (self.role == "cardio") != (self.duration_seconds is not None):
            raise ValueError("a cardio block has a duration, and only a cardio block does")
        if self.duration_seconds is not None and self.sets != 1:
            raise ValueError("a cardio block is one set")
        return self


class SessionStart(BaseModel):
    model_config = ConfigDict(extra="forbid")

    location_id: int
    level: Literal["beginner", "intermediate"]
    minutes: int = Field(ge=rules.MIN_MINUTES, le=rules.MAX_MINUTES)
    requested_mode: Mode = "rules"
    actual_mode: ActualMode = "rules"
    exercises: list[ExerciseIn] = Field(min_length=1, max_length=MAX_EXERCISES_PER_SESSION)

    @field_validator("exercises")
    @classmethod
    def _unique(cls, v: list[ExerciseIn]) -> list[ExerciseIn]:
        ids = [e.exercise_id for e in v]
        if len(set(ids)) != len(ids):
            raise ValueError("duplicate exercise_id")
        return v


class SetIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    set_number: int = Field(ge=SET_NUMBER[0], le=SET_NUMBER[1])
    reps: int | None = Field(default=None, ge=LOGGED_REPS[0], le=LOGGED_REPS[1])
    hold_seconds: int | None = Field(
        default=None, ge=LOGGED_HOLD_SECONDS[0], le=LOGGED_HOLD_SECONDS[1]
    )
    duration_seconds: int | None = Field(  # #54: the minutes actually done, in seconds
        default=None, ge=LOGGED_DURATION_SECONDS[0], le=LOGGED_DURATION_SECONDS[1]
    )
    weight_kg: float | None = Field(
        default=None, gt=WEIGHT_KG[0], le=WEIGHT_KG[1], allow_inf_nan=False
    )
    effort: int | None = Field(default=None, ge=EFFORT[0], le=EFFORT[1])
    active_seconds: int | None = Field(default=None, ge=SET_SECONDS[0], le=SET_SECONDS[1])
    rest_seconds: int | None = Field(default=None, ge=SET_SECONDS[0], le=SET_SECONDS[1])

    @model_validator(mode="after")
    def _one_unit(self) -> "SetIn":
        units = [self.reps, self.hold_seconds, self.duration_seconds]
        if sum(u is not None for u in units) != 1:
            raise ValueError("give exactly one of reps, hold_seconds or duration_seconds")
        return self


class NoteIn(BaseModel):
    """Optional "how it felt" note for one exercise; blank clears it."""

    model_config = ConfigDict(extra="forbid")

    note: str = Field(max_length=NOTE_MAX)

    @field_validator("note")
    @classmethod
    def _tidy(cls, v: str) -> str:
        return " ".join(v.split())


class NoteOut(BaseModel):
    session_exercise_id: int
    note: str | None


class SetOut(BaseModel):
    id: int
    set_number: int
    reps: int | None
    hold_seconds: int | None
    duration_seconds: int | None = None  # #54
    weight_kg: float | None
    effort: int | None
    active_seconds: int | None
    rest_seconds: int | None
    logged_at: datetime


class FinishOut(BaseModel):
    session_exercise_id: int
    completed_at: datetime


class SessionExerciseOut(BaseModel):
    id: int
    exercise_id: str
    name: str
    position: int
    role: Literal["main", "warm_up", "cardio"]
    sets: int
    reps: int | None
    hold_seconds: int | None
    duration_seconds: int | None = None  # #54
    reason: str
    note: str | None
    rest_seconds: int  # planned rest between sets, from the level's rule
    completed_at: datetime | None
    load: LoadSuggestion | None  # suggested working weight shown when the plan was made (#39)
    set_logs: list[SetOut]


class SessionOut(BaseModel):
    id: int
    location_id: int
    location_name: str
    level: str
    minutes: int
    requested_mode: str
    actual_mode: str
    status: Literal["started", "completed"]
    started_at: datetime
    completed_at: datetime | None
    exercises: list[SessionExerciseOut]


class HistoryExercise(BaseModel):
    exercise_id: str
    name: str
    sets_logged: int


class HistoryItem(BaseModel):
    """Only what the recent-history list needs (brief §3: history exposes the minimum)."""

    id: int
    location_name: str
    level: str
    minutes: int
    started_at: datetime
    completed_at: datetime
    exercise_count: int
    sets_logged: int
    cardio_minutes: int = 0  # #54: minutes logged on cardio blocks
    exercises: list[HistoryExercise]


def _utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)  # SQLite drops the offset


def _gear(exercise_id: str) -> Gear:
    """The gear of a catalog exercise; "free" for an id the catalog no longer lists."""
    known = load_catalog().by_id().get(exercise_id)
    return (gear_for(known.equipment) if known else None) or "free"


def _stored_load(se: SessionExercise) -> LoadSuggestion | None:
    if se.suggestion_change is None or se.suggestion_source is None:
        return None
    return LoadSuggestion(
        weight_kg=se.suggested_weight_kg,
        change=se.suggestion_change,  # type: ignore[arg-type]
        basis=se.suggestion_basis or "",
        source=se.suggestion_source,  # type: ignore[arg-type]
        gear=_gear(se.exercise_id),  # #90: not stored; the catalog's equipment decides it
    )


def _session_out(row: WorkoutSession) -> SessionOut:
    return SessionOut(
        id=row.id,
        location_id=row.location_id,
        location_name=row.location.name,
        level=row.level,
        minutes=row.minutes,
        requested_mode=row.requested_mode,
        actual_mode=row.actual_mode,
        status=row.status,  # type: ignore[arg-type]
        started_at=_utc(row.started_at),
        completed_at=_utc(row.completed_at) if row.completed_at else None,
        exercises=[
            SessionExerciseOut(
                id=se.id,
                exercise_id=se.exercise_id,
                name=se.exercise.name,
                position=se.position,
                role=se.role if se.role in ("warm_up", "cardio") else "main",
                sets=se.planned_sets,
                reps=se.planned_reps,
                hold_seconds=se.planned_hold_seconds,
                duration_seconds=se.planned_duration_seconds,
                reason=se.reason,
                note=se.note,
                rest_seconds=rules.REST_SECONDS[Level(row.level)],
                completed_at=_utc(se.completed_at) if se.completed_at else None,
                load=_stored_load(se),
                set_logs=[
                    SetOut(
                        id=s.id,
                        set_number=s.set_number,
                        reps=s.reps,
                        hold_seconds=s.hold_seconds,
                        duration_seconds=s.duration_seconds,
                        weight_kg=s.weight_kg,
                        effort=s.effort,
                        active_seconds=s.active_seconds,
                        rest_seconds=s.rest_seconds,
                        logged_at=_utc(s.logged_at),
                    )
                    for s in se.set_logs
                ],
            )
            for se in row.exercises
        ],
    )


def _load(db: Session, user: User, session_id: int) -> WorkoutSession:
    """The user's session with this id, or 404 (ownership follows the location, #72)."""
    row = db.scalar(
        select(WorkoutSession)
        .join(WorkoutSession.location)
        .where(WorkoutSession.id == session_id, Location.user_id == user.id)
        .options(
            selectinload(WorkoutSession.location),
            selectinload(WorkoutSession.exercises).selectinload(SessionExercise.exercise),
            selectinload(WorkoutSession.exercises).selectinload(SessionExercise.set_logs),
        )
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Session not found")
    return row


def _naive_utc(dt: datetime) -> datetime:
    """SQLite stores the UTC wall time without an offset, so compare against the same shape."""
    return (dt.astimezone(UTC) if dt.tzinfo else dt).replace(tzinfo=None)


def _completed_sessions(
    db: Session,
    user: User,
    limit: int | None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> list[WorkoutSession]:
    query = (
        select(WorkoutSession)
        .join(WorkoutSession.location)
        .where(WorkoutSession.status == "completed", Location.user_id == user.id)
    )
    if since is not None:
        query = query.where(WorkoutSession.completed_at >= _naive_utc(since))
    if until is not None:
        query = query.where(WorkoutSession.completed_at < _naive_utc(until))
    return list(
        db.scalars(
            query.order_by(WorkoutSession.completed_at.desc(), WorkoutSession.id.desc())
            .limit(limit)
            .options(
                selectinload(WorkoutSession.location),
                selectinload(WorkoutSession.exercises).selectinload(SessionExercise.exercise),
                selectinload(WorkoutSession.exercises).selectinload(SessionExercise.set_logs),
            )
        )
    )


LOAD_HISTORY_SESSIONS = 20  # how far back the progression rule looks for an exercise


def last_performances(
    db: Session, user: User, limit: int = LOAD_HISTORY_SESSIONS
) -> dict[str, LastPerformance]:
    """Per exercise id, the sets of the most recent completed session that logged a weight."""
    out: dict[str, LastPerformance] = {}
    for s in _completed_sessions(db, user, limit):
        for se in s.exercises:
            if se.exercise_id in out or not any(log.weight_kg for log in se.set_logs):
                continue
            out[se.exercise_id] = LastPerformance(
                planned_reps=se.planned_reps,
                sets=[
                    PastSet(
                        reps=log.reps,
                        hold_seconds=log.hold_seconds,
                        weight_kg=log.weight_kg,
                        effort=log.effort,
                    )
                    for log in se.set_logs
                ],
            )
    return out


def load_hints_from_history(db: Session, user: User) -> dict[str, LoadHint]:
    """The progression rule's answer for every exercise with a weighted history (#39)."""
    hints: dict[str, LoadHint] = {}
    for eid, last in last_performances(db, user).items():
        hint = hint_from(last, _gear(eid))  # #90: a bar or a pin stack steps differently
        if hint is not None:
            hints[eid] = hint
    return hints


def recent_exercise_ids(
    db: Session, user: User, limit: int = rules.HISTORY_WINDOW
) -> list[list[str]]:
    """Exercise ids actually performed (≥ 1 logged set) in the last completed sessions, most
    recent first. This is the planner's `recent_sessions` input (docs/planner-rules.md §2)."""
    return [
        [se.exercise_id for se in s.exercises if se.set_logs and se.role != "warm_up"]
        for s in _completed_sessions(db, user, limit)
    ]


@router.post("", response_model=SessionOut, status_code=201)
def start_session(
    body: SessionStart, db: Session = Depends(get_session), user: User = Depends(require_user)
) -> SessionOut:
    owned_location(db, user, body.location_id)
    known = load_catalog().by_id()
    unknown = [e.exercise_id for e in body.exercises if e.exercise_id not in known]
    if unknown:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"Unknown exercise id(s): {unknown[:5]}"
        )
    row = WorkoutSession(
        location_id=body.location_id,
        level=body.level,
        minutes=body.minutes,
        requested_mode=body.requested_mode,
        actual_mode=body.actual_mode,
        status="started",
    )
    for pos, e in enumerate(body.exercises, start=1):
        row.exercises.append(
            SessionExercise(
                exercise_id=e.exercise_id,
                position=pos,
                planned_sets=e.sets,
                planned_reps=e.reps,
                planned_hold_seconds=e.hold_seconds,
                planned_duration_seconds=e.duration_seconds,
                reason=e.reason,
                role=e.role,
                suggested_weight_kg=e.load.weight_kg if e.load else None,
                suggestion_change=e.load.change if e.load else None,
                suggestion_source=e.load.source if e.load else None,
                suggestion_basis=e.load.basis if e.load else None,
            )
        )
    db.add(row)
    db.commit()
    return _session_out(_load(db, user, row.id))


@router.get("", response_model=list[HistoryItem])
def list_history(
    limit: int | None = Query(default=None, ge=1),
    since: datetime | None = Query(default=None, alias="from"),
    until: datetime | None = Query(default=None, alias="to"),
    db: Session = Depends(get_session),
    user: User = Depends(require_user),
) -> list[HistoryItem]:
    """Most recent completed sessions first. Started-but-unfinished sessions are not listed.

    Without a window: the last `limit` sessions (default 10, at most 20). With `from`/`to`
    (both required, half-open [from, to), instants): the sessions completed in that window,
    at most `limit` (default and maximum 200). The client picks the window in its own time zone.
    """
    windowed = since is not None or until is not None
    if windowed and (since is None or until is None or since >= until):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "give both from and to, with from before to"
        )
    cap = HISTORY_WINDOW_MAX if windowed else HISTORY_MAX
    if limit is None:
        limit = HISTORY_WINDOW_MAX if windowed else HISTORY_DEFAULT
    if limit > cap:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"limit must be at most {cap}")
    items: list[HistoryItem] = []
    for s in _completed_sessions(db, user, limit, since, until):
        assert s.completed_at is not None
        exercises = [
            HistoryExercise(
                exercise_id=se.exercise_id, name=se.exercise.name, sets_logged=len(se.set_logs)
            )
            for se in s.exercises
        ]
        cardio_seconds = sum(log.duration_seconds or 0 for se in s.exercises for log in se.set_logs)
        items.append(
            HistoryItem(
                id=s.id,
                location_name=s.location.name,
                level=s.level,
                minutes=s.minutes,
                started_at=_utc(s.started_at),
                completed_at=_utc(s.completed_at),
                exercise_count=len(exercises),
                sets_logged=sum(e.sets_logged for e in exercises),
                cardio_minutes=round(cardio_seconds / 60),
                exercises=exercises,
            )
        )
    return items


@router.get("/stats", response_model=StatsOut)
def progress_stats(
    db: Session = Depends(get_session), user: User = Depends(require_user)
) -> StatsOut:
    """Progress summary over the user's completed sessions (issue #15, per user since #72).
    Declared before `/{session_id}` so the literal path wins."""
    return compute_stats(_completed_sessions(db, user, None))


@router.get("/{session_id}", response_model=SessionOut)
def get_workout_session(
    session_id: int, db: Session = Depends(get_session), user: User = Depends(require_user)
) -> SessionOut:
    return _session_out(_load(db, user, session_id))


@router.post("/{session_id}/exercises/{session_exercise_id}/sets", response_model=SetOut)
def log_set(
    session_id: int,
    session_exercise_id: int,
    body: SetIn,
    db: Session = Depends(get_session),
    user: User = Depends(require_user),
) -> SetOut:
    """Create or overwrite one set (same set_number) while the session is still started."""
    row = _load(db, user, session_id)
    if row.status != "started":
        raise HTTPException(status.HTTP_409_CONFLICT, "Session is completed and cannot change")
    se = next((x for x in row.exercises if x.id == session_exercise_id), None)
    if se is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Exercise is not part of this session")
    unit = (
        "duration_seconds"
        if se.planned_duration_seconds is not None
        else "hold_seconds"
        if se.planned_hold_seconds is not None
        else "reps"
    )
    if getattr(body, unit) is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"This exercise is logged in {unit}"
        )
    log = next((x for x in se.set_logs if x.set_number == body.set_number), None)
    if log is None:
        log = SetLog(session_exercise_id=se.id, set_number=body.set_number)
        db.add(log)
    log.reps, log.hold_seconds = body.reps, body.hold_seconds
    log.duration_seconds = body.duration_seconds
    log.weight_kg, log.effort = body.weight_kg, body.effort
    log.active_seconds, log.rest_seconds = body.active_seconds, body.rest_seconds
    log.logged_at = datetime.now(UTC)
    db.commit()
    db.refresh(log)
    return SetOut(
        id=log.id,
        set_number=log.set_number,
        reps=log.reps,
        hold_seconds=log.hold_seconds,
        duration_seconds=log.duration_seconds,
        weight_kg=log.weight_kg,
        effort=log.effort,
        active_seconds=log.active_seconds,
        rest_seconds=log.rest_seconds,
        logged_at=_utc(log.logged_at),
    )


@router.post("/{session_id}/exercises/{session_exercise_id}/finish", response_model=FinishOut)
def finish_exercise(
    session_id: int,
    session_exercise_id: int,
    db: Session = Depends(get_session),
    user: User = Depends(require_user),
) -> FinishOut:
    """Mark an exercise finished (#37). Idempotent; needs at least one logged set."""
    row = _load(db, user, session_id)
    if row.status != "started":
        raise HTTPException(status.HTTP_409_CONFLICT, "Session is completed and cannot change")
    se = next((x for x in row.exercises if x.id == session_exercise_id), None)
    if se is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Exercise is not part of this session")
    if not se.set_logs:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Log at least one set before finishing"
        )
    if se.completed_at is None:
        se.completed_at = datetime.now(UTC)
        db.commit()
    return FinishOut(session_exercise_id=se.id, completed_at=_utc(se.completed_at))


@router.put("/{session_id}/exercises/{session_exercise_id}/note", response_model=NoteOut)
def set_exercise_note(
    session_id: int,
    session_exercise_id: int,
    body: NoteIn,
    db: Session = Depends(get_session),
    user: User = Depends(require_user),
) -> NoteOut:
    """Save, change or clear the "how it felt" note while the session is still started."""
    row = _load(db, user, session_id)
    if row.status != "started":
        raise HTTPException(status.HTTP_409_CONFLICT, "Session is completed and cannot change")
    se = next((x for x in row.exercises if x.id == session_exercise_id), None)
    if se is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Exercise is not part of this session")
    se.note = body.note or None
    db.commit()
    return NoteOut(session_exercise_id=se.id, note=se.note)


@router.post("/{session_id}/complete", response_model=SessionOut)
def complete_session(
    session_id: int, db: Session = Depends(get_session), user: User = Depends(require_user)
) -> SessionOut:
    row = _load(db, user, session_id)
    if row.status == "completed":
        raise HTTPException(status.HTTP_409_CONFLICT, "Session is already completed")
    if not any(se.set_logs for se in row.exercises):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Log at least one set before completing"
        )
    row.status, row.completed_at = "completed", datetime.now(UTC)
    db.commit()
    return _session_out(_load(db, user, session_id))


@router.delete("/{session_id}", status_code=204)
def discard_session(
    session_id: int, db: Session = Depends(get_session), user: User = Depends(require_user)
) -> None:
    """Discard an unfinished session. Completed sessions are immutable (409)."""
    row = _load(db, user, session_id)
    if row.status == "completed":
        raise HTTPException(status.HTTP_409_CONFLICT, "Completed sessions cannot be deleted")
    db.delete(row)
    db.commit()
