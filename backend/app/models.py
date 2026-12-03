"""Minimal ORM entities (brief §3).

Schema baseline from #1; logging/history behaviour and the hold-seconds columns were added in #5;
user accounts and ownership in #72.
"""

from datetime import UTC, datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class User(Base):
    """An account (#72). The first admin comes from the environment; every other user is created
    by an admin. `session_version` is embedded in the sign-in cookie, so bumping it (password
    change, reset) signs that user out of every browser."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(40), unique=True)  # lower-cased
    display_name: Mapped[str] = mapped_column(String(80))
    password_hash: Mapped[str] = mapped_column(String(255))  # argon2id (app/accounts.py)
    role: Mapped[str] = mapped_column(String(10), default="member")  # admin | member
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # set when an admin created the account or reset its password: the temporary password
    # must be replaced at the next sign-in
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False)
    session_version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Profile(Base):
    """The user's own settings (#72, PR 2), replacing the browser's local storage: goal, default
    level, the AI toggle and a small square JPEG avatar. The display name lives on `users`."""

    __tablename__ = "profiles"

    user_id: Mapped[int] = mapped_column(Integer, primary_key=True)  # one row per user
    goal: Mapped[str] = mapped_column(String(20), default="fitness")
    level: Mapped[str] = mapped_column(String(20), default="beginner")
    ai: Mapped[bool] = mapped_column(Boolean, default=True)
    avatar: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)  # 128 px JPEG
    # #87: limits for every workout, merged server-side into each generate call. Comma-separated
    # codes / ids; nullable so init_db can add the columns to an existing database file.
    always_excluded_tags: Mapped[str | None] = mapped_column(Text, nullable=True)
    always_excluded_body_areas: Mapped[str | None] = mapped_column(Text, nullable=True)
    always_excluded_exercise_ids: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class AppMeta(Base):
    """Small server-side key/value store: today only the cookie signing key, generated on first
    start so no extra secret has to be configured (#72)."""

    __tablename__ = "app_meta"

    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    value: Mapped[str] = mapped_column(Text)


class Location(Base):
    __tablename__ = "locations"
    # #72: a name is unique per owner, not globally (the pre-#72 global UNIQUE(name) is dropped
    # by `python -m app.accounts backfill`)
    __table_args__ = (UniqueConstraint("user_id", "name", name="uq_location_user_name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    # #72: the owner. Nullable so init_db can add the column to an existing file; the backfill
    # command assigns the pre-#72 rows to the admin. Plain integer, not a foreign key, for the
    # same reason as cover_photo_id. Photos and sessions belong to the location's owner.
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Comma-separated validated equipment codes, e.g. "bodyweight,dumbbells". Validated in #2.
    equipment: Mapped[str] = mapped_column(Text, default="bodyweight")  # widened in #50, #53
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    # #62: the photo shown for this location on cards; nullable so init_db can add it. Plain
    # integer, not a foreign key, so SQLite can add the column to an existing table.
    cover_photo_id: Mapped[int | None] = mapped_column(Integer, nullable=True)

    photos: Mapped[list["LocationPhoto"]] = relationship(
        back_populates="location", cascade="all, delete-orphan", order_by="LocationPhoto.id"
    )


class LocationPhoto(Base):
    """A photo of a location (#62): added by hand or kept from "Identify equipment from photo".

    Stored as the recognition pipeline's downsized, metadata-free JPEG plus a square thumbnail;
    never the original upload. The blobs are deferred so listing photos does not load them.
    """

    __tablename__ = "location_photos"

    id: Mapped[int] = mapped_column(primary_key=True)
    location_id: Mapped[int] = mapped_column(ForeignKey("locations.id"))
    source: Mapped[str] = mapped_column(String(12), default="upload")  # upload | recognition
    # csv of equipment codes the photo was captioned with (what recognition found and the user
    # kept); empty for a plain upload
    caption_items: Mapped[str] = mapped_column(Text, default="")
    # JSON list of the saved detection boxes, in the stored image's frame, for the viewer
    detections: Mapped[str] = mapped_column(Text, default="[]")
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    content_type: Mapped[str] = mapped_column(String(40), default="image/jpeg")
    sha256: Mapped[str] = mapped_column(String(64))
    data: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    thumb: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    location: Mapped[Location] = relationship(back_populates="photos")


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


class ExerciseImage(Base):
    """One photo of an exercise (position 0 = start, 1 = end), imported with the catalog (#35)."""

    __tablename__ = "exercise_images"
    __table_args__ = (UniqueConstraint("exercise_id", "position", name="uq_exercise_image"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    exercise_id: Mapped[str] = mapped_column(ForeignKey("exercises.id"))
    position: Mapped[int] = mapped_column(Integer)
    content_type: Mapped[str] = mapped_column(String(40), default="image/jpeg")
    sha256: Mapped[str] = mapped_column(String(64))
    data: Mapped[bytes] = mapped_column(LargeBinary)


class WorkoutSession(Base):
    """One workout started from a generated plan. States: started → completed (immutable)."""

    __tablename__ = "sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    location_id: Mapped[int] = mapped_column(ForeignKey("locations.id"))
    level: Mapped[str] = mapped_column(String(20), default="beginner")
    minutes: Mapped[int] = mapped_column(Integer, default=30)  # time budget the plan was made for
    requested_mode: Mapped[str] = mapped_column(String(20), default="rules")
    actual_mode: Mapped[str] = mapped_column(String(20), default="rules")
    status: Mapped[str] = mapped_column(String(20), default="started")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    location: Mapped[Location] = relationship()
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
    # exactly one of the two is set: dynamic exercises prescribe reps, static ones a hold
    planned_reps: Mapped[int | None] = mapped_column(Integer, nullable=True)
    planned_hold_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # #54: a cardio block prescribes a duration instead (one "set"); nullable addition
    planned_duration_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reason: Mapped[str] = mapped_column(Text, default="")
    # "warm_up" for the session's warm-up block (#42); None/"main" otherwise; nullable addition
    role: Mapped[str | None] = mapped_column(String(10), nullable=True)
    # optional "how it felt" note for this exercise (#17); nullable so init_db can add it
    note: Mapped[str | None] = mapped_column(String(280), nullable=True)
    # set by the exercise player's Finish (#37); nullable so init_db can add it
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # the suggested working weight shown when the plan was made (#39/#40); nullable additions
    suggested_weight_kg: Mapped[float | None] = mapped_column(nullable=True)
    suggestion_change: Mapped[str | None] = mapped_column(String(8), nullable=True)
    suggestion_source: Mapped[str | None] = mapped_column(String(8), nullable=True)
    suggestion_basis: Mapped[str | None] = mapped_column(String(200), nullable=True)

    session: Mapped[WorkoutSession] = relationship(back_populates="exercises")
    exercise: Mapped[Exercise] = relationship()
    set_logs: Mapped[list["SetLog"]] = relationship(
        back_populates="session_exercise",
        cascade="all, delete-orphan",
        order_by="SetLog.set_number",
    )


class SetLog(Base):
    __tablename__ = "set_logs"
    __table_args__ = (UniqueConstraint("session_exercise_id", "set_number", name="uq_set"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    session_exercise_id: Mapped[int] = mapped_column(ForeignKey("session_exercises.id"))
    set_number: Mapped[int] = mapped_column(Integer)
    reps: Mapped[int | None] = mapped_column(Integer, nullable=True)
    hold_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duration_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)  # #54 cardio
    weight_kg: Mapped[float | None] = mapped_column(nullable=True)
    effort: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 1–10 (RPE-style)
    # measured by the exercise player (#37): time the set was actively worked, and the rest after it
    active_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rest_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    logged_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    session_exercise: Mapped[SessionExercise] = relationship(back_populates="set_logs")
