from pathlib import Path

from sqlalchemy import inspect

from app.db import database_ready, init_db, make_engine

EXPECTED_TABLES = {
    "users",  # #72
    "app_meta",  # #72: the cookie signing key
    "profiles",  # #72 PR 2
    "locations",
    "location_photos",
    "exercises",
    "exercise_images",
    "sessions",
    "session_exercises",
    "set_logs",
}


def test_init_db_is_idempotent(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'schema.db'}")
    first = init_db(engine)
    second = init_db(engine)  # must not fail or duplicate anything
    assert set(first) == EXPECTED_TABLES
    assert first == second
    assert set(inspect(engine).get_table_names()) == EXPECTED_TABLES
    assert database_ready(engine)


def test_database_not_ready_before_init(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'empty.db'}")
    assert database_ready(engine) is False


def test_engine_creates_parent_directory(tmp_path: Path) -> None:
    target = tmp_path / "nested" / "dir" / "awp.db"
    init_db(make_engine(f"sqlite:///{target}"))
    assert target.exists()
