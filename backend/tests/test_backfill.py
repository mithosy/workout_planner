"""#72 migration: a database file from before user accounts (no `users` table, `locations`
without `user_id` and with the global UNIQUE(name)) starts, gets the admin from the
environment, and `python -m app.accounts backfill` hands every old row to that admin."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import Session

from app import accounts
from app.db import init_db
from tests.conftest import TEST_ADMIN, TEST_MEMBER, create_member, make_client, sign_in

# what SQLAlchemy emitted for the pre-#72 model (`name` with unique=True)
OLD_LOCATIONS_DDL = """
CREATE TABLE locations (
    id INTEGER NOT NULL,
    name VARCHAR(80) NOT NULL,
    equipment TEXT NOT NULL,
    created_at DATETIME,
    cover_photo_id INTEGER,
    PRIMARY KEY (id),
    UNIQUE (name)
)
"""


def _old_database(db_path: Path) -> None:
    """A pre-#72 file: today's tables minus users/app_meta, and the old `locations` shape, with
    one location, one photo row and one completed session with a logged set."""
    engine = create_engine(f"sqlite:///{db_path}")
    init_db(engine)
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE users"))
        conn.execute(text("DROP TABLE app_meta"))
        conn.execute(text("DROP TABLE locations"))
        conn.execute(text(OLD_LOCATIONS_DDL))
        conn.execute(
            text(
                "INSERT INTO locations (id, name, equipment, created_at, cover_photo_id) "
                "VALUES (1, 'Home', 'dumbbells,mat', '2026-11-01 10:00:00', NULL), "
                "(2, 'Gym', 'barbell', '2026-11-02 10:00:00', NULL)"
            )
        )
        conn.execute(
            text(
                "INSERT INTO location_photos (id, location_id, source, caption_items, detections, "
                "width, height, content_type, sha256, data, thumb, created_at) VALUES "
                "(1, 1, 'upload', '', '[]', 4, 4, 'image/jpeg', 'abc', X'00', X'00', "
                "'2026-11-01 10:05:00')"
            )
        )
        conn.execute(text("UPDATE locations SET cover_photo_id = 1 WHERE id = 1"))
        conn.execute(
            text(
                "INSERT INTO sessions (id, location_id, level, minutes, requested_mode, "
                "actual_mode, status, started_at, completed_at) VALUES (1, 1, 'beginner', 30, "
                "'rules', 'rules', 'completed', '2026-11-03 10:00:00', '2026-11-03 10:30:00')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO session_exercises (id, session_id, exercise_id, position, "
                "planned_sets, planned_reps, reason) VALUES (1, 1, 'Pushups', 1, 3, 10, '')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO set_logs (id, session_exercise_id, set_number, reps, logged_at) "
                "VALUES (1, 1, 1, 10, '2026-11-03 10:10:00')"
            )
        )
    engine.dispose()


def _unique_name_constraint(db_path: Path) -> bool:
    engine = create_engine(f"sqlite:///{db_path}")
    try:
        return accounts._has_global_name_constraint(engine)
    finally:
        engine.dispose()


def test_old_file_starts_and_backfill_hands_rows_to_the_admin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "pre72.db"
    _old_database(db_path)
    assert _unique_name_constraint(db_path)

    with make_client(db_path, monkeypatch, authed=True) as c:
        # startup added the nullable column and the two new tables; the old rows have no owner
        cols = {col["name"] for col in inspect(_engine()).get_columns("locations")}
        assert "user_id" in cols
        assert c.get("/api/locations").json() == []  # ownerless rows are nobody's
        assert c.get("/api/sessions").json() == []
        assert c.get("/api/locations/1/photos").status_code == 404

        with Session(_engine()) as db:
            result = accounts.backfill(db)
        assert result == {"owner": TEST_ADMIN["username"], "locations_assigned": 2, "rebuilt": 1}

        # the admin now owns everything, photos and sessions included, ids unchanged
        locs = c.get("/api/locations").json()
        assert [(x["id"], x["name"], x["cover_photo_id"], x["photo_count"]) for x in locs] == [
            (1, "Home", 1, 1),
            (2, "Gym", None, 0),
        ]
        assert c.get("/api/locations/1/photos").json()[0]["is_cover"] is True
        history = c.get("/api/sessions").json()
        assert len(history) == 1 and history[0]["location_name"] == "Home"
        assert history[0]["sets_logged"] == 1
        assert c.get("/api/sessions/stats").json()["completed_sessions"] == 1

        # the global unique name is gone: a second user may also have a "Home"
        assert not _unique_name_constraint(db_path)
        # and the child tables still reference `locations`, not a renamed/dropped table
        with Session(_engine()) as db:
            ddl = db.execute(text("SELECT name, sql FROM sqlite_master WHERE type='table'")).all()
        by_name = dict(ddl)
        assert "locations__old" not in by_name and "locations__new" not in by_name
        for child in ("location_photos", "sessions"):
            assert "REFERENCES locations (id)" in by_name[child].replace('"', ""), by_name[child]
        assert "UNIQUE (user_id, name)" in by_name["locations"]
        create_member()
        member = TestClient(c.app)
        sign_in(member, **TEST_MEMBER)
        assert member.post("/api/locations", json={"name": "Home"}).status_code == 201
        assert member.get("/api/locations").json()[0]["id"] == 3
        assert c.post("/api/locations", json={"name": "Home"}).status_code == 409  # own clash

        # idempotent
        with Session(_engine()) as db:
            assert accounts.backfill(db)["locations_assigned"] == 0
    from app import db as app_db

    app_db.reset_engine_for_tests()


def test_backfill_cli_and_named_owner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    db_path = tmp_path / "cli.db"
    _old_database(db_path)
    with make_client(db_path, monkeypatch, authed=True) as c:
        create_member()
        # an unknown owner is refused before anything changes
        assert accounts.main(["backfill", "--to", "nobody"]) == 2
        assert "No user named" in capsys.readouterr().err
        assert c.get("/api/locations").json() == []
        assert accounts.main(["backfill", "--to", TEST_MEMBER["username"]]) == 0
        out = capsys.readouterr().out
        assert "2 location(s) assigned to 'test-member'" in out and "rebuilt" in out, out
        assert c.get("/api/locations").json() == []  # the admin got nothing this time
        member = TestClient(c.app)
        sign_in(member, **TEST_MEMBER)
        assert [x["name"] for x in member.get("/api/locations").json()] == ["Home", "Gym"]
        assert accounts.main(["backfill"]) == 0
        assert "0 location(s)" in capsys.readouterr().out
    from app import db as app_db

    app_db.reset_engine_for_tests()


def test_backfill_without_an_admin_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "noadmin.db"
    _old_database(db_path)
    with make_client(db_path, monkeypatch, admin=None):
        with Session(_engine()) as db, pytest.raises(accounts.AccountError, match="No admin"):
            accounts.backfill(db)
    from app import db as app_db

    app_db.reset_engine_for_tests()


def _engine():
    from app.db import get_engine

    return get_engine()
