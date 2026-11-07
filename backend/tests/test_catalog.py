import json

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.catalog.importer import CATALOG_FILE, ImportError_, build_catalog, check_catalog
from app.catalog.loader import load_catalog, sync_catalog_to_db
from app.catalog.schema import CATALOG_MAX, CATALOG_MIN, Catalog, CatalogExercise
from app.db import init_db, make_engine
from app.models import Exercise

BASE = {
    "id": "Test_Move",
    "name": "Test move",
    "level": "beginner",
    "equipment": ["dumbbells"],
    "pattern": "squat",
    "tags": [],
    "primary_muscles": ["quadriceps"],
    "secondary_muscles": [],
    "category": "strength",
    "instructions": ["Do the thing."],
    "source_id": "Test_Move",
}


def test_committed_catalog_is_valid_and_matches_selection() -> None:
    catalog = check_catalog()
    assert CATALOG_MIN <= len(catalog.exercises) <= CATALOG_MAX
    assert catalog.provenance.commit == "f00c92c7dcf1216a928a52c3706c7ce8e2f71ed5"
    assert "Unlicense" in catalog.provenance.license


def test_committed_catalog_covers_each_equipment_and_level() -> None:
    catalog = load_catalog()
    equipment_sets = {tuple(e.equipment) for e in catalog.exercises}
    assert () in equipment_sets, "bodyweight-only exercises are required"
    assert any("dumbbells" in s for s in equipment_sets)
    assert any("bench" in s for s in equipment_sets)
    assert any("mat" in s for s in equipment_sets)
    levels = {e.level.value for e in catalog.exercises}
    assert {"beginner", "intermediate", "expert"} <= levels


@pytest.mark.parametrize(
    "patch, message",
    [
        ({"equipment": ["barbell"]}, "Input should be"),
        ({"equipment": ["bodyweight"]}, "implicit"),
        ({"equipment": ["dumbbells", "dumbbells"]}, "duplicate"),
        ({"tags": ["jump", "jump"]}, "duplicate"),
        ({"instructions": []}, "at least 1"),
        ({"instructions": ["  "]}, "blank"),
        ({"level": "pro"}, "Input should be"),
        ({"id": "has space"}, "pattern"),
        ({"unknown": 1}, "Extra inputs"),
    ],
)
def test_schema_rejects_invalid_exercise(patch: dict, message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        CatalogExercise(**{**BASE, **patch})


def _catalog_json(n: int, sort: bool = True) -> dict:
    ids = [f"Ex_{i:02d}" for i in range(n)]
    if not sort:
        ids = ids[::-1]
    data = json.loads(CATALOG_FILE.read_text())
    prov = {**data["provenance"], "count": n}
    return {"provenance": prov, "exercises": [{**BASE, "id": i, "source_id": i} for i in ids]}


def test_catalog_integrity_rules() -> None:
    Catalog.model_validate(_catalog_json(CATALOG_MIN))
    with pytest.raises(ValidationError, match="30-60"):
        Catalog.model_validate(_catalog_json(CATALOG_MIN - 1))
    with pytest.raises(ValidationError, match="sorted"):
        Catalog.model_validate(_catalog_json(CATALOG_MIN, sort=False))
    dup = _catalog_json(CATALOG_MIN)
    dup["exercises"][1]["id"] = dup["exercises"][0]["id"]
    with pytest.raises(ValidationError, match="duplicate"):
        Catalog.model_validate(dup)


def _source(entries: list[dict]) -> bytes:
    full = [
        {
            "id": e["id"],
            "name": e["id"],
            "level": "beginner",
            "equipment": e["equipment"],
            "primaryMuscles": ["chest"],
            "secondaryMuscles": [],
            "instructions": ["Step one."],
            "category": "strength",
            "mechanic": None,
            "force": None,
        }
        for e in entries
    ]
    return json.dumps(full).encode()


def test_importer_detects_selection_source_mismatch() -> None:
    selection = {"selection": {"A": {"equipment": [], "pattern": "core", "tags": []}}}
    with pytest.raises(ImportError_, match="needs dumbbells"):
        build_catalog(_source([{"id": "A", "equipment": "dumbbell"}]), selection)
    selection = {"selection": {"A": {"equipment": ["dumbbells"], "pattern": "core", "tags": []}}}
    with pytest.raises(ImportError_, match="body-only"):
        build_catalog(_source([{"id": "A", "equipment": "body only"}]), selection)
    with pytest.raises(ImportError_, match="not found"):
        build_catalog(_source([]), selection)
    with pytest.raises(ImportError_, match="unsupported"):
        build_catalog(_source([{"id": "A", "equipment": "barbell"}]), selection)


def test_sync_catalog_to_db_is_idempotent(tmp_path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'c.db'}")
    init_db(engine)
    catalog = load_catalog()
    with Session(engine) as session:
        assert sync_catalog_to_db(session, catalog) == len(catalog.exercises)
        assert sync_catalog_to_db(session, catalog) == len(catalog.exercises)
        rows = session.query(Exercise).all()
        assert len(rows) == len(catalog.exercises)
        row = {r.id: r for r in rows}["Pushups"]
        assert row.pattern == "push_horizontal" and row.equipment == ""
        assert json.loads(row.instructions)


def test_exercises_endpoint(client: TestClient) -> None:
    res = client.get("/api/exercises")
    assert res.status_code == 200
    body = res.json()
    assert body["equipment_options"] == ["bodyweight", "dumbbells", "bench", "mat"]
    assert CATALOG_MIN <= len(body["exercises"]) <= CATALOG_MAX
    assert body["provenance"]["repository"].endswith("free-exercise-db")
    assert all("bodyweight" not in e["equipment"] for e in body["exercises"])
