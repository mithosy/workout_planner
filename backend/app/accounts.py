"""User accounts (#72): password hashing, the first admin, the cookie signing key and the
one-off backfill that gives the pre-#72 rows an owner.

    cd backend
    uv run python -m app.accounts backfill            # assign ownerless rows to the admin
    uv run python -m app.accounts backfill --to nayef # … to a named user instead

Passwords are hashed with argon2id (`argon2-cffi`, locked in uv.lock) and never stored, logged
or returned. Every helper takes the database session explicitly; nothing here reads a global.
"""

from __future__ import annotations

import argparse
import logging
import re
import secrets
import sys
from dataclasses import dataclass
from datetime import UTC, datetime

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from sqlalchemy import Engine, MetaData, func, inspect, select, text
from sqlalchemy.orm import Session

from app.catalog.body_areas import BodyArea
from app.catalog.schema import Tag
from app.config import Settings, get_settings
from app.models import AppMeta, Location, Profile, User

log = logging.getLogger("awp.accounts")

PASSWORD_MIN, PASSWORD_MAX = 10, 128
USERNAME_MIN, USERNAME_MAX = 2, 40
DISPLAY_NAME_MAX = 80
# lower-case letters, digits, dot, dash, underscore; starts with a letter or digit
_USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
ROLES = ("admin", "member")
SIGNING_KEY = "cookie_signing_key"

_hasher = PasswordHasher()  # argon2id with the library's current recommended parameters
_dummy_hash: str | None = None


class AccountError(ValueError):
    """A user-facing validation problem (bad username, weak password, duplicate)."""


# ---- passwords -----------------------------------------------------------------------------


def check_password_strength(password: str) -> None:
    if len(password) < PASSWORD_MIN:
        raise AccountError(f"Password must be at least {PASSWORD_MIN} characters")
    if len(password) > PASSWORD_MAX:
        raise AccountError(f"Password must be at most {PASSWORD_MAX} characters")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def _dummy() -> str:
    """A hash to verify against when the username is unknown, so a failed login costs the same
    time whether or not the account exists."""
    global _dummy_hash
    if _dummy_hash is None:
        _dummy_hash = hash_password(secrets.token_urlsafe(24))
    return _dummy_hash


def temporary_password() -> str:
    """A one-time password an admin hands over out of band (shown once, must be changed)."""
    return secrets.token_urlsafe(12)  # 16 url-safe characters, 96 bits


# ---- users ---------------------------------------------------------------------------------


def normalise_username(raw: str) -> str:
    username = raw.strip().lower()
    if not USERNAME_MIN <= len(username) <= USERNAME_MAX or not _USERNAME_RE.match(username):
        raise AccountError(
            "Username must be 2-40 characters: lower-case letters, digits, '.', '-' or '_'"
        )
    return username


def get_user_by_username(db: Session, username: str) -> User | None:
    return db.scalar(select(User).where(User.username == username.strip().lower()))


def count_users(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(User)) or 0


def create_user(
    db: Session,
    username: str,
    password: str,
    *,
    display_name: str | None = None,
    role: str = "member",
    must_change_password: bool = False,
) -> User:
    """Validate and insert a user (flushed, not committed)."""
    username = normalise_username(username)
    check_password_strength(password)
    if role not in ROLES:
        raise AccountError("Role must be admin or member")
    display = " ".join((display_name or username).split())[:DISPLAY_NAME_MAX] or username
    if get_user_by_username(db, username) is not None:
        raise AccountError("A user with this username already exists")
    user = User(
        username=username,
        display_name=display,
        password_hash=hash_password(password),
        role=role,
        is_active=True,
        must_change_password=must_change_password,
        session_version=1,
    )
    db.add(user)
    db.flush()
    return user


def authenticate(db: Session, username: str, password: str) -> User | None:
    """The user when the password matches, else None. Inactive users still authenticate here:
    the caller decides what to tell them. Unknown usernames verify a dummy hash so the response
    time does not reveal whether the account exists."""
    user = get_user_by_username(db, username) if username.strip() else None
    ok = verify_password(user.password_hash if user else _dummy(), password)
    if not ok or user is None:
        return None
    if _hasher.check_needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    return user


def set_password(db: Session, user: User, new_password: str, *, temporary: bool = False) -> None:
    """Replace the password and sign the user out everywhere (older cookies carry the previous
    session version). `temporary` marks an admin reset: it must be changed at the next sign-in."""
    check_password_strength(new_password)
    user.password_hash = hash_password(new_password)
    user.session_version += 1
    user.must_change_password = temporary
    db.flush()


def record_login(db: Session, user: User) -> None:
    user.last_login_at = datetime.now(UTC)
    db.flush()


# ---- limits for every workout (#87) ----------------------------------------------------------


@dataclass(frozen=True)
class ProfileLimits:
    """What the user's profile excludes from every workout: restriction tags, body areas to rest
    and exercise ids. The generate route unions these with the day's request, so a client cannot
    drop them; the response reports them back so the form can draw them as fixed chips."""

    tags: frozenset[Tag] = frozenset()
    body_areas: frozenset[BodyArea] = frozenset()
    exercise_ids: frozenset[str] = frozenset()

    def __bool__(self) -> bool:
        return bool(self.tags or self.body_areas or self.exercise_ids)


def _split(csv: str | None) -> list[str]:
    return [x for x in (csv or "").split(",") if x]


def _join(values) -> str | None:
    """Sorted, de-duplicated csv; None when empty so an untouched profile stays all-NULL."""
    joined = ",".join(sorted({str(v) for v in values}))
    return joined or None


def profile_limits(db: Session, user: User) -> ProfileLimits:
    """The user's always-excluded limits; empty when no profile row or nothing set. Codes a later
    version no longer knows are dropped rather than failing the plan."""
    return profile_limits_of(db.get(Profile, user.id))


def profile_limits_of(row: Profile | None) -> ProfileLimits:
    if row is None:
        return ProfileLimits()
    return ProfileLimits(
        tags=frozenset(Tag(t) for t in _split(row.always_excluded_tags) if t in Tag.__members__),
        body_areas=frozenset(
            BodyArea(a) for a in _split(row.always_excluded_body_areas) if a in BodyArea.__members__
        ),
        exercise_ids=frozenset(_split(row.always_excluded_exercise_ids)),
    )


def store_profile_limits(row: Profile, limits: ProfileLimits) -> None:
    row.always_excluded_tags = _join(t.value for t in limits.tags)
    row.always_excluded_body_areas = _join(a.value for a in limits.body_areas)
    row.always_excluded_exercise_ids = _join(limits.exercise_ids)


# ---- startup -------------------------------------------------------------------------------


def signing_key(db: Session) -> str:
    """The HMAC key for the sign-in cookie, created on first use and kept in `app_meta`."""
    row = db.get(AppMeta, SIGNING_KEY)
    if row is None:
        row = AppMeta(key=SIGNING_KEY, value=secrets.token_hex(32))
        db.add(row)
        db.commit()
    return row.value


def ensure_admin(db: Session, settings: Settings | None = None) -> User | None:
    """Create the first admin from AWP_ADMIN_USERNAME / AWP_ADMIN_PASSWORD while the users table
    is empty. Returns the created user, or None when nothing was done. Never logs the password."""
    settings = settings or get_settings()
    if count_users(db):
        return None
    if not settings.admin_configured:
        log.warning(
            "no users yet and AWP_ADMIN_USERNAME / AWP_ADMIN_PASSWORD are not set: "
            "nobody can sign in until they are"
        )
        return None
    assert settings.admin_username and settings.admin_password
    try:
        user = create_user(
            db,
            settings.admin_username,
            settings.admin_password.get_secret_value(),
            role="admin",
        )
    except AccountError as exc:
        log.error("first admin not created: %s", exc)
        return None
    db.commit()
    log.info("created the first admin account %r", user.username)
    return user


def bootstrap(db: Session, settings: Settings | None = None) -> None:
    """Startup hook: the signing key, then the first admin."""
    signing_key(db)
    ensure_admin(db, settings)


# ---- migration: give the pre-#72 rows an owner ----------------------------------------------


def _has_global_name_constraint(engine: Engine) -> bool:
    """True while `locations` still carries the pre-#72 UNIQUE(name) constraint, whether SQLite
    recorded it as a table constraint or an inline column constraint (both are unique indexes
    of origin 'u' in PRAGMA index_list)."""
    if "locations" not in inspect(engine).get_table_names():
        return False
    with engine.connect() as conn:
        for _seq, name, unique, origin, _partial in conn.execute(
            text("PRAGMA index_list('locations')")
        ):
            if not unique or origin != "u":
                continue
            cols = [row[2] for row in conn.execute(text(f"PRAGMA index_info('{name}')"))]
            if cols == ["name"]:
                return True
    return False


def _rebuild_locations(engine: Engine) -> None:
    """SQLite cannot drop a constraint, so recreate `locations` from the model and copy the rows
    (same ids). Order matters: build `locations__new`, copy, drop the old table, then rename.
    Renaming the *old* table first would make SQLite rewrite the `REFERENCES locations` in
    location_photos and sessions to the renamed name (https://sqlite.org/lang_altertable.html),
    leaving them pointing at a dropped table; renaming the new table touches nothing else."""
    cols = [c.name for c in Location.__table__.columns]
    with engine.begin() as conn:
        existing = {c["name"] for c in inspect(conn).get_columns("locations")}
        copied = ", ".join(f'"{c}"' for c in cols if c in existing)
        new_table = Location.__table__.to_metadata(MetaData(), name="locations__new")
        new_table.create(conn)
        conn.execute(
            text(f'INSERT INTO "locations__new" ({copied}) SELECT {copied} FROM "locations"')
        )
        conn.execute(text('DROP TABLE "locations"'))
        conn.execute(text('ALTER TABLE "locations__new" RENAME TO "locations"'))


def backfill(db: Session, *, to_username: str | None = None) -> dict[str, int | str]:
    """Assign every ownerless location (and so its photos and sessions) to `to_username`, or to
    the first admin, and drop the global unique-name constraint. Idempotent."""
    if to_username:
        owner = get_user_by_username(db, to_username)
        if owner is None:
            raise AccountError(f"No user named {to_username!r}")
    else:
        owner = db.scalar(select(User).where(User.role == "admin").order_by(User.id).limit(1))
        if owner is None:
            raise AccountError(
                "No admin yet: set AWP_ADMIN_USERNAME / AWP_ADMIN_PASSWORD and start the app once"
            )
    engine = db.get_bind()
    assert isinstance(engine, Engine)
    rebuilt = False
    if _has_global_name_constraint(engine):
        db.commit()
        _rebuild_locations(engine)
        rebuilt = True
    orphans = list(db.scalars(select(Location).where(Location.user_id.is_(None))))
    for row in orphans:
        row.user_id = owner.id
    db.commit()
    return {"owner": owner.username, "locations_assigned": len(orphans), "rebuilt": int(rebuilt)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="command", required=True)
    bf = sub.add_parser("backfill", help="assign ownerless rows to the admin (or --to USERNAME)")
    bf.add_argument("--to", dest="to_username", default=None, help="owner's username")
    args = ap.parse_args(argv)

    from app.db import get_engine, init_db

    init_db()
    with Session(get_engine()) as db:
        bootstrap(db)
        try:
            result = backfill(db, to_username=args.to_username)
        except AccountError as exc:
            print(f"backfill refused: {exc}", file=sys.stderr)
            return 2
    print(
        f"backfill: {result['locations_assigned']} location(s) assigned to "
        f"'{result['owner']}'"
        + ("; locations table rebuilt without the global unique name" if result["rebuilt"] else "")
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
