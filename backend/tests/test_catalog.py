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
from app.catalog.schema import CATALOG_MIN, Catalog, CatalogExercise, Equipment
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
    assert len(catalog.exercises) >= CATALOG_MIN
    assert len(catalog.exercises) > 400, "#46: every suitable source exercise is imported"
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
    # every one of them needs the item, support items (bench, mat) and since #46 at most one more
    # implement (a band attached to a bar, a bar for a band-assisted pull-up)
    assert all(
        len(set(e.equipment) - {Equipment(item), Equipment.bench, Equipment.mat}) <= 1
        for e in needing
    )


def test_pre_44_exercises_are_unchanged() -> None:
    """The v1 evaluation fixtures rest on the 57 exercises imported in #2: same ids, same fields.

    `evaluation/fixtures/catalog-v1.json` is that catalog, frozen; every exercise in it must
    still be in the committed catalog with identical fields (#46).
    """
    frozen = Catalog.model_validate_json(
        (CATALOG_FILE.parents[2] / "evaluation" / "fixtures" / "catalog-v1.json").read_text()
    )
    assert len(frozen.exercises) == 57
    by_id = load_catalog().by_id()
    for ex in frozen.exercises:
        assert by_id[ex.id] == ex, f"{ex.id} changed since #2"


def test_annotation_layer_governs_the_catalog() -> None:
    """#46: imported = reviewed + auto; flagged entries are never imported; every imported entry
    carries its complete equipment list, a pattern and tags with a source."""
    annotations = load_selection()
    assert annotations["version"] == 1
    entries = annotations["entries"]
    catalog = load_catalog()
    ids = set(catalog.by_id())
    statuses = {e["status"] for e in entries.values()}
    assert statuses == {"reviewed", "auto", "flagged"}
    for sid, entry in entries.items():
        if entry["status"] == "flagged":
            assert sid not in ids, f"{sid} is flagged but imported"
            assert entry["reasons"], f"{sid} flagged without a reason"
        else:
            assert sid in ids, f"{sid} is {entry['status']} but not imported"
            assert entry["source"] and entry["pattern"]
    reviewed = [sid for sid, e in entries.items() if e["status"] == "reviewed"]
    # the #2 and #44 selections (95), the #50 machine exercises (41) and the #53 implement, cable,
    # machine, pattern and neck decisions (195), values copied verbatim
    assert len(reviewed) == 95 + 41 + 195 + 14  # + the #54 cardio entries
    assert sum(1 for e in entries.values() if e["status"] == "flagged") == 115  # #53/#54
    # the equipment convention: implements first, then bench / mat
    for ex in catalog.exercises:
        items = [e.value for e in ex.equipment]
        support = [i for i in items if i in ("bench", "mat")]
        assert items[len(items) - len(support) :] == support, ex.id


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
    with pytest.raises(ValidationError, match="at least 30"):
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
            "instructions": e.get("instructions", ["Step one."]),
            "category": "strength",
            "mechanic": None,
            "force": None,
        }
        for e in entries
    ]
    return json.dumps(full).encode()


def _annotations(rules: dict[str, dict]) -> dict:
    return {
        "version": 1,
        "entries": {
            sid: {"status": "auto", "source": "test", **rule} for sid, rule in rules.items()
        },
    }


def test_importer_detects_annotation_source_mismatch() -> None:
    ann = _annotations({"A": {"equipment": [], "pattern": "core", "tags": []}})
    with pytest.raises(ImportError_, match="needs dumbbells"):
        build_catalog(_source([{"id": "A", "equipment": "dumbbell"}]), ann)
    ann = _annotations({"A": {"equipment": ["dumbbells"], "pattern": "core", "tags": []}})
    with pytest.raises(ImportError_, match="body-only"):
        build_catalog(_source([{"id": "A", "equipment": "body only"}]), ann)
    with pytest.raises(ImportError_, match="not found"):
        build_catalog(_source([]), ann)
    # #50: cable/machine sources are imported only through a reviewed annotation that names
    # exactly one specific machine the source text also names
    with pytest.raises(ImportError_, match="only when reviewed"):
        build_catalog(_source([{"id": "A", "equipment": "cable"}]), ann)
    rev = {"status": "reviewed", "pattern": "core", "tags": []}
    ann = _annotations({"A": {"equipment": ["bench"], **rev}})
    with pytest.raises(ImportError_, match="exactly one machine"):
        build_catalog(_source([{"id": "A", "equipment": "machine"}]), ann)
    ann = _annotations({"A": {"equipment": ["leg_press_machine"], **rev}})
    with pytest.raises(ImportError_, match="never names it"):
        build_catalog(_source([{"id": "A", "equipment": "machine"}]), ann)
    ann = _annotations({"Leg_Press": {"equipment": ["leg_press_machine"], **rev}})
    # named in the text: the machine cross-check passes (only the catalog-size rule fires)
    with pytest.raises(ValidationError, match="at least"):
        build_catalog(
            _source(
                [
                    {
                        "id": "Leg_Press",
                        "equipment": "machine",
                        "instructions": ["Sit on the leg press machine."],
                    }
                ]
            ),
            ann,
        )
    ann = _annotations({"A": {"equipment": [], **rev}})
    with pytest.raises(ImportError_, match="unsupported"):
        build_catalog(_source([{"id": "A", "equipment": "treadmill"}]), ann)
    # #44: the same cross-checks for the other weighted items
    ann = _annotations({"A": {"equipment": ["mat"], "pattern": "core", "tags": []}})
    with pytest.raises(ImportError_, match="needs kettlebells"):
        build_catalog(_source([{"id": "A", "equipment": "kettlebells"}]), ann)
    ann = _annotations({"A": {"equipment": ["barbell"], "pattern": "core", "tags": []}})
    with pytest.raises(ImportError_, match="requires barbell but source is kettlebells"):
        build_catalog(_source([{"id": "A", "equipment": "kettlebells"}]), ann)


def test_importer_imports_reviewed_and_auto_but_never_flagged() -> None:
    filler = [{"id": f"B{i:02d}", "equipment": "body only"} for i in range(CATALOG_MIN)]
    rules = {
        f"B{i:02d}": {"equipment": [], "pattern": "core", "tags": []} for i in range(CATALOG_MIN)
    }
    ann = _annotations(rules)
    ann["entries"]["B00"]["status"] = "reviewed"
    ann["entries"]["B01"]["status"] = "flagged"
    ann["entries"]["B01"]["reasons"] = ["test"]
    # a support item next to the weighted one is fine; a band named in the title is allowed
    ann["entries"]["A"] = {
        "status": "auto",
        "source": "test",
        "equipment": ["barbell", "bands", "bench"],
        "pattern": "arms",
        "tags": [],
    }
    source = _source([{"id": "A", "equipment": "barbell"}, *filler])
    source = source.replace(b'"name": "A"', b'"name": "Curl with Bands on a bench"')
    built = build_catalog(source, ann)
    assert "B01" not in built.by_id() and "B00" in built.by_id()
    assert [e.value for e in built.by_id()["A"].equipment] == ["barbell", "bands", "bench"]
    # a band that neither the title nor the text names cannot be required
    ann["entries"]["A"]["equipment"] = ["barbell", "kettlebells"]
    with pytest.raises(ImportError_, match="requires kettlebells but source is barbell"):
        build_catalog(source, ann)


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
        "pull_up_bar",
        "medicine_ball",
        "exercise_ball",
        "ez_curl_bar",
        "foam_roller",
        # #50: the specific machines the photo recognition can suggest
        "lat_pulldown_machine",
        "seated_row_machine",
        "leg_press_machine",
        "leg_extension_machine",
        "leg_curl_machine",
        "seated_leg_curl_machine",
        "chest_press_machine",
        "chest_fly_machine",
        "shoulder_press_machine",
        "arm_curl_machine",
        "seated_dip_machine",
        "dip_station",
        "smith_machine",
        # #53: implements, strongman kit and more machines (appended: the order above is stable)
        *[e.value for e in Equipment][25:],
    ]
    assert len(body["equipment_options"]) == len(Equipment) == 77  # 68 after #53, 77 after #54
    assert len(body["exercises"]) >= CATALOG_MIN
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
