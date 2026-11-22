"""Progress summary over completed sessions (issue #15).

A small, pure aggregation: the route loads the completed sessions and this module turns them
into totals, eight weekly buckets and two rankings. Weeks start on Monday and use UTC dates, the
same clock the sessions are stored in.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from pydantic import BaseModel

from app.models import WorkoutSession

WEEKS = 8
TOP_EXERCISES = 5
MAX_SESSION_MINUTES = 180  # a session left open by mistake counts as at most this long


class WeekBucket(BaseModel):
    week_start: date  # Monday (UTC)
    sessions: int
    sets: int


class PatternCount(BaseModel):
    pattern: str
    sets: int


class TopExercise(BaseModel):
    exercise_id: str
    name: str
    sessions: int
    sets: int
    best_weight_kg: float | None


class StatsOut(BaseModel):
    completed_sessions: int
    sets_logged: int
    total_volume_kg: float  # sum of reps x weight over sets that recorded a weight
    total_minutes: int  # elapsed start→finish time, each session capped at MAX_SESSION_MINUTES
    cardio_minutes: int = 0  # #54: minutes logged on cardio blocks (planned-duration exercises)
    cardio_sessions: int = 0  # #54: completed sessions with at least one logged cardio block
    sessions_last_7_days: int
    sessions_last_30_days: int
    average_effort: float | None  # mean of the 1-10 effort ratings that were recorded
    last_completed_at: datetime | None
    first_completed_at: datetime | None  # earliest completion: the first month the UI can show
    weeks: list[WeekBucket]  # the last 8 weeks, oldest first, current week last
    patterns: list[PatternCount]  # sets per movement pattern, most first
    top_exercises: list[TopExercise]  # by sets, then sessions, then name


def _utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)  # SQLite drops the offset


def _monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def compute_stats(sessions: list[WorkoutSession], now: datetime | None = None) -> StatsOut:
    """`sessions` must be completed sessions with exercises, exercise rows and set logs loaded."""
    now = _utc(now) if now else datetime.now(UTC)
    this_monday = _monday(now.date())
    starts = [this_monday - timedelta(weeks=i) for i in range(WEEKS - 1, -1, -1)]
    weeks = {s: WeekBucket(week_start=s, sessions=0, sets=0) for s in starts}

    sets_logged = 0
    volume = 0.0
    seconds = 0.0
    cardio_seconds = 0
    cardio_sessions = 0
    efforts: list[int] = []
    last: datetime | None = None
    first: datetime | None = None
    last_7 = last_30 = 0
    patterns: dict[str, int] = {}
    per_exercise: dict[str, TopExercise] = {}

    for s in sessions:
        if s.completed_at is None:
            continue
        done = _utc(s.completed_at)
        last = done if last is None or done > last else last
        first = done if first is None or done < first else first
        elapsed = (done - _utc(s.started_at)).total_seconds()
        seconds += min(max(elapsed, 0.0), MAX_SESSION_MINUTES * 60)
        age = now - done
        if timedelta(0) <= age <= timedelta(days=7):
            last_7 += 1
        if timedelta(0) <= age <= timedelta(days=30):
            last_30 += 1
        session_sets = 0
        session_cardio = 0
        for se in s.exercises:
            n = len(se.set_logs)
            if n == 0:
                continue
            session_sets += n
            session_cardio += sum(log.duration_seconds or 0 for log in se.set_logs)
            patterns[se.exercise.pattern] = patterns.get(se.exercise.pattern, 0) + n
            row = per_exercise.setdefault(
                se.exercise_id,
                TopExercise(
                    exercise_id=se.exercise_id,
                    name=se.exercise.name,
                    sessions=0,
                    sets=0,
                    best_weight_kg=None,
                ),
            )
            row.sessions += 1
            row.sets += n
            for log in se.set_logs:
                if log.effort is not None:
                    efforts.append(log.effort)
                if log.weight_kg is not None:
                    if row.best_weight_kg is None or log.weight_kg > row.best_weight_kg:
                        row.best_weight_kg = log.weight_kg
                    if log.reps is not None:
                        volume += log.reps * log.weight_kg
        sets_logged += session_sets
        cardio_seconds += session_cardio
        cardio_sessions += session_cardio > 0
        bucket = weeks.get(_monday(done.date()))
        if bucket is not None:
            bucket.sessions += 1
            bucket.sets += session_sets

    top = sorted(per_exercise.values(), key=lambda e: (-e.sets, -e.sessions, e.name))
    return StatsOut(
        completed_sessions=sum(1 for s in sessions if s.completed_at is not None),
        sets_logged=sets_logged,
        total_volume_kg=round(volume, 1),
        total_minutes=round(seconds / 60),
        cardio_minutes=round(cardio_seconds / 60),
        cardio_sessions=cardio_sessions,
        sessions_last_7_days=last_7,
        sessions_last_30_days=last_30,
        average_effort=round(sum(efforts) / len(efforts), 1) if efforts else None,
        last_completed_at=last,
        first_completed_at=first,
        weeks=[weeks[s] for s in starts],
        patterns=[
            PatternCount(pattern=p, sets=n)
            for p, n in sorted(patterns.items(), key=lambda kv: (-kv[1], kv[0]))
        ],
        top_exercises=top[:TOP_EXERCISES],
    )
