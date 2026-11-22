import hashlib
import json

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.catalog.importer import (
    CATALOG_FILE,
    IMAGES_MANIFEST,
    ImportError_,
    build_catalog,
    check_catalog,
    check_images,
    load_selection,
)
from app.catalog.loader import load_catalog, sync_catalog_to_db, sync_images_to_db
from app.catalog.schema import CATALOG_MAX, CATALOG_MIN, Catalog, CatalogExercise, Equipment
from app.db import init_db, make_engine
from app.models import Exercise, ExerciseImage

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


@pytest.mark.parametrize("item", ["kettlebells", "barbell", "bands"])
def test_committed_catalog_gives_each_new_equipment_item_exercises(item: str) -> None:
    """#44: a location that ticks one of these gets a real set of exercises, beginners included."""
    catalog = load_catalog()
    needing = [e for e in catalog.exercises if item in {x.value for x in e.equipment}]
    assert len(needing) >= 10, f"{item} unlocks only {len(needing)} exercises"
    assert any(e.level.value == "beginner" for e in needing)
    patterns = {e.pattern.value for e in needing}
    assert {"squat", "hinge", "push_horizontal", "pull_horizontal"} <= patterns
    # every one of them needs the item plus at most one support item (bench or mat)
    assert all(
        set(e.equipment) - {Equipment(item)} <= {Equipment.bench, Equipment.mat} for e in needing
    )


def test_pre_44_exercises_are_unchanged() -> None:
    """The evaluation fixtures rest on the 57 exercises imported in #2: same ids, same fields."""
    catalog = load_catalog()
    selection = load_selection()["selection"]
    weighted_new = {"kettlebells", "barbell", "bands"}
    original = [
        e for e in catalog.exercises if not set(selection[e.id]["equipment"]) & weighted_new
    ]
    assert len(original) == 57
    assert all(set(x.value for x in e.equipment) <= {"dumbbells", "bench", "mat"} for e in original)


@pytest.mark.parametrize(
    "patch, message",
    [
        ({"equipment": ["cable"]}, "Input should be"),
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
    with pytest.raises(ValidationError, match="30-100"):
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
        build_catalog(_source([{"id": "A", "equipment": "cable"}]), selection)
    # #44: the same cross-checks for the other weighted items
    selection = {"selection": {"A": {"equipment": ["mat"], "pattern": "core", "tags": []}}}
    with pytest.raises(ImportError_, match="needs kettlebells"):
        build_catalog(_source([{"id": "A", "equipment": "kettlebells"}]), selection)
    selection = {"selection": {"A": {"equipment": ["barbell"], "pattern": "core", "tags": []}}}
    with pytest.raises(ImportError_, match="requires barbell but source is kettlebells"):
        build_catalog(_source([{"id": "A", "equipment": "kettlebells"}]), selection)
    # a support item (bench, mat) next to the weighted one is fine
    filler = [{"id": f"B{i:02d}", "equipment": "body only"} for i in range(CATALOG_MIN - 1)]
    rules = {
        f"B{i:02d}": {"equipment": [], "pattern": "core", "tags": []}
        for i in range(CATALOG_MIN - 1)
    }
    rules["A"] = {"equipment": ["bands", "bench"], "pattern": "arms", "tags": []}
    built = build_catalog(
        _source([{"id": "A", "equipment": "bands"}, *filler]), {"selection": rules}
    )
    assert [e.value for e in built.by_id()["A"].equipment] == ["bands", "bench"]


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
    assert body["equipment_options"] == [
        "bodyweight",
        "dumbbells",
        "bench",
        "mat",
        "kettlebells",
        "barbell",
        "bands",
    ]
    assert CATALOG_MIN <= len(body["exercises"]) <= CATALOG_MAX
    assert body["provenance"]["repository"].endswith("free-exercise-db")
    assert all("bodyweight" not in e["equipment"] for e in body["exercises"])


# ---- photos (issue #35) ----


def test_committed_photos_match_manifest() -> None:
    catalog = load_catalog()
    manifest = check_images(catalog)
    assert set(manifest["frames"]) == set(catalog.by_id())
    assert all(len(entries) == 2 for entries in manifest["frames"].values())
    assert manifest["source"]["commit"] == catalog.provenance.commit


def test_photo_check_detects_a_changed_file(tmp_path) -> None:
    catalog = load_catalog()
    manifest = json.loads(IMAGES_MANIFEST.read_text())
    ex_id = next(iter(manifest["frames"]))
    broken = tmp_path / "images"
    for entries in manifest["frames"].values():
        for e in entries:
            target = broken / e["file"]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((IMAGES_MANIFEST.parent / "images" / e["file"]).read_bytes())
    (broken / manifest["frames"][ex_id][1]["file"]).write_bytes(b"\xff\xd8not the photo")
    with pytest.raises(ImportError_, match="differs from the manifest"):
        check_images(catalog, images_dir=broken)
    (broken / manifest["frames"][ex_id][0]["file"]).unlink()
    with pytest.raises(ImportError_, match="missing"):
        check_images(catalog, images_dir=broken)


def test_sync_photos_to_db_is_idempotent(tmp_path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'p.db'}")
    init_db(engine)
    catalog = load_catalog()
    with Session(engine) as session:
        sync_catalog_to_db(session, catalog)
        assert sync_images_to_db(session, catalog) == 2 * len(catalog.exercises)
        assert sync_images_to_db(session, catalog) == 2 * len(catalog.exercises)
        assert session.query(ExerciseImage).count() == 2 * len(catalog.exercises)
        # a checkout without the photos still starts
        assert sync_images_to_db(session, catalog, manifest_path=tmp_path / "none.json") == 0


def test_photo_endpoint_serves_the_committed_bytes(client: TestClient) -> None:
    manifest = json.loads(IMAGES_MANIFEST.read_text())
    ex_id, entries = next(iter(manifest["frames"].items()))
    res = client.get(f"/api/exercises/{ex_id}/images/0")
    assert res.status_code == 200, res.text
    assert res.headers["content-type"] == "image/jpeg"
    assert hashlib.sha256(res.content).hexdigest() == entries[0]["sha256"]
    assert "immutable" in res.headers["cache-control"]
    assert res.headers["etag"] == f'"{entries[0]["sha256"]}"'
    assert client.get(f"/api/exercises/{ex_id}/images/1").status_code == 200
    assert client.get(f"/api/exercises/{ex_id}/images/2").status_code == 404
    assert client.get("/api/exercises/Not_An_Exercise/images/0").status_code == 404
