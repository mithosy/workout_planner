"""Minimal ORM entities (brief §3).

Behaviour is added by later issues; this file is the schema baseline.
"""

from datetime import UTC, datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class Location(Base):
    __tablename__ = "locations"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    # Comma-separated validated equipment codes, e.g. "bodyweight,dumbbells". Validated in #2.
    equipment: Mapped[str] = mapped_column(String(255), default="bodyweight")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Exercise(Base):
    __tablename__ = "exercises"

    id: Mapped[str] = mapped_column(String(80), primary_key=True)  # pinned catalog id
    name: Mapped[str] = mapped_column(String(120))
    level: Mapped[str] = mapped_column(String(20))
    equipment: Mapped[str] = mapped_column(String(255), default="")  # csv of required items
    pattern: Mapped[str] = mapped_column(String(40), default="")
    tags: Mapped[str] = mapped_column(String(255), default="")  # csv of restriction tags
    primary_muscles: Mapped[str] = mapped_column(String(255), default="")
    category: Mapped[str] = mapped_column(String(40), default="")
    instructions: Mapped[str] = mapped_column(Text, default="[]")  # JSON list of steps
    source_id: Mapped[str] = mapped_column(String(80), default="")


class WorkoutSession(Base):
    __tablename__ = "sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    location_id: Mapped[int] = mapped_column(ForeignKey("locations.id"))
    requested_mode: Mapped[str] = mapped_column(String(20), default="rules")
    actual_mode: Mapped[str] = mapped_column(String(20), default="rules")
    status: Mapped[str] = mapped_column(String(20), default="planned")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    exercises: Mapped[list["SessionExercise"]] = relationship(
        back_populates="session", cascade="all, delete-orphan", order_by="SessionExercise.position"
    )


class SessionExercise(Base):
    __tablename__ = "session_exercises"

    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("sessions.id"))
    exercise_id: Mapped[str] = mapped_column(ForeignKey("exercises.id"))
    position: Mapped[int] = mapped_column(Integer)
    planned_sets: Mapped[int] = mapped_column(Integer)
    planned_reps: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(Text, default="")

    session: Mapped[WorkoutSession] = relationship(back_populates="exercises")
    set_logs: Mapped[list["SetLog"]] = relationship(
        back_populates="session_exercise", cascade="all, delete-orphan"
    )


class SetLog(Base):
    __tablename__ = "set_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    session_exercise_id: Mapped[int] = mapped_column(ForeignKey("session_exercises.id"))
    set_number: Mapped[int] = mapped_column(Integer)
    reps: Mapped[int] = mapped_column(Integer)
    weight_kg: Mapped[float | None] = mapped_column(nullable=True)
    effort: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 1-10, validated in #5
    logged_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    session_exercise: Mapped[SessionExercise] = relationship(back_populates="set_logs")
