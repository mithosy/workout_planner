"""SQLite engine, session factory and the idempotent schema initializer."""

from collections.abc import Iterator
from pathlib import Path

from sqlalchemy import Engine, create_engine, inspect, text
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.models import Base

_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def make_engine(database_url: str) -> Engine:
    if database_url.startswith("sqlite:///") and ":memory:" not in database_url:
        db_path = Path(database_url.removeprefix("sqlite:///"))
        db_path.parent.mkdir(parents=True, exist_ok=True)
    return create_engine(database_url, connect_args={"check_same_thread": False})


def get_engine() -> Engine:
    global _engine, _session_factory
    if _engine is None:
        _engine = make_engine(get_settings().database_url)
        _session_factory = sessionmaker(bind=_engine, expire_on_commit=False)
    return _engine


def init_db(engine: Engine | None = None) -> list[str]:
    """Create every table that does not exist yet. Safe to run repeatedly.

    Returns the sorted table names present afterwards. This is the documented schema
    initializer for the MVP (brief §3): migrations are added only if they help reproducibility.
    """
    engine = engine or get_engine()
    Base.metadata.create_all(engine, checkfirst=True)
    add_missing_columns(engine)
    return sorted(inspect(engine).get_table_names())


def add_missing_columns(engine: Engine) -> list[str]:
    """Additive schema sync (#17): give existing tables any **nullable** column the models have
    gained since the database file was created, so data is kept instead of deleting the file.

    Deliberately minimal — no renames, drops, type changes or NOT NULL columns; those raise so a
    real migration is written on purpose. Returns the "table.column" names it added.
    """
    added: list[str] = []
    inspector = inspect(engine)
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            existing = {c["name"] for c in inspector.get_columns(table.name)}
            for column in table.columns:
                if column.name in existing:
                    continue
                if not column.nullable:
                    raise RuntimeError(
                        f"{table.name}.{column.name} is missing and NOT NULL: write a migration"
                    )
                ddl_type = column.type.compile(dialect=engine.dialect)
                conn.execute(
                    text(f'ALTER TABLE "{table.name}" ADD COLUMN "{column.name}" {ddl_type}')
                )
                added.append(f"{table.name}.{column.name}")
    return added


def database_ready(engine: Engine | None = None) -> bool:
    engine = engine or get_engine()
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        expected = set(Base.metadata.tables)
        return expected.issubset(set(inspect(engine).get_table_names()))
    except Exception:  # pragma: no cover - defensive; reported as not ready
        return False


def get_session() -> Iterator[Session]:
    get_engine()
    assert _session_factory is not None
    with _session_factory() as session:
        yield session


def reset_engine_for_tests() -> None:
    global _engine, _session_factory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _session_factory = None
    get_settings.cache_clear()
