"""#87: body areas to rest — the mapping, the filter, both validators, the profile fields and the
server-side merge of the profile's limits into every generate call."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "evaluation"))

import eval_validator as ev  # noqa: E402

from app.catalog import body_areas as ba  # noqa: E402
from app.catalog.loader import load_catalog  # noqa: E402
from app.catalog.schema import Equipment, Level, Tag  # noqa: E402
from app.planner.engine import filter_catalog, generate  # noqa: E402
from app.planner.models import GenerateRequest, PlannerInput  # noqa: E402
from app.planner.validator import validate_plan  # noqa: E402

CATALOG = load_catalog()
ALL = {Equipment.bodyweight, Equipment.dumbbells, Equipment.bench, Equipment.mat}


def _inp(**kw) -> PlannerInput:
    base = dict(available_equipment=ALL, minutes=45, level=Level.intermediate)
    base.update(kw)
    return PlannerInput(**base)


# ---- the mapping ----------------------------------------------------------------------------


def test_every_catalog_primary_muscle_maps_to_exactly_one_area() -> None:
    used = {m for ex in CATALOG.exercises for m in ex.primary_muscles}
    owners = {m: [a for a, ms in ba.BODY_AREA_MUSCLES.items() if m in ms] for m in used}
    assert all(len(v) == 1 for v in owners.values()), owners
    assert set(ba.BODY_AREA_LABELS) == set(ba.BodyArea) == set(ba.BODY_AREA_MUSCLES)


def test_mapping_is_the_one_from_the_issue() -> None:
    assert ba.muscles_for([ba.BodyArea.upper_back]) == {"middle back", "lats", "traps"}
    assert ba.muscles_for([ba.BodyArea.arms]) == {"biceps", "triceps", "forearms"}
    assert ba.muscles_for([ba.BodyArea.hips]) == {"adductors", "abductors"}
    assert ba.muscles_for([ba.BodyArea.core]) == {"abdominals"}
    assert ba.muscles_for([ba.BodyArea.quads]) == {"quadriceps"}
    assert ba.muscles_for([]) == frozenset()
    assert ba.areas_hit(["shoulders", "triceps"], [ba.BodyArea.arms, ba.BodyArea.shoulders]) == [
        ba.BodyArea.shoulders,
        ba.BodyArea.arms,
    ]
    assert ba.areas_hit(["chest"], [ba.BodyArea.arms]) == []


def test_api_serves_the_list_so_the_frontend_hard_codes_nothing(client: TestClient) -> None:
    body = client.get("/api/exercises").json()
    areas = body["body_areas"]
    assert [a["id"] for a in areas] == [a.value for a in ba.BodyArea]
    assert areas[3] == {
        "id": "upper_back",
        "label": "Upper back",
        "muscles": ["lats", "middle back", "traps"],
    }


def test_eval_validator_transcription_matches_the_app_module() -> None:
    assert ev.BODY_AREAS == {a.value: set(ms) for a, ms in ba.BODY_AREA_MUSCLES.items()}


# ---- the filter -----------------------------------------------------------------------------


def test_filter_removes_exercises_whose_primary_muscle_is_rested_primary_only() -> None:
    plain = filter_catalog(CATALOG, _inp())
    rested = filter_catalog(CATALOG, _inp(excluded_body_areas={ba.BodyArea.shoulders}))
    assert rested.summary.removed_excluded_body_area > 0
    assert plain.summary.removed_excluded_body_area == 0
    assert rested.summary.feasible < plain.summary.feasible
    for ex in rested.main + rested.warm_up + rested.cardio:
        assert "shoulders" not in ex.primary_muscles
    # secondary muscles do not count: an exercise with shoulders only as a secondary stays
    secondary_only = [
        ex
        for ex in plain.main
        if "shoulders" in ex.secondary_muscles and "shoulders" not in ex.primary_muscles
    ]
    assert secondary_only, "the catalog has exercises with shoulders as a secondary muscle"
    kept = {ex.id for ex in rested.main}
    assert all(ex.id in kept for ex in secondary_only)


def test_generate_honours_body_areas_and_names_them() -> None:
    res = generate(CATALOG, _inp(excluded_body_areas={ba.BodyArea.lower_back, ba.BodyArea.quads}))
    assert res.status == "plan" and res.plan is not None and res.validator.passed
    by_id = CATALOG.by_id()
    for ex in res.plan.exercises:
        assert not set(by_id[ex.exercise_id].primary_muscles) & {"lower back", "quadriceps"}
    assert "rested body areas: lower back, quads" in res.explanation[0]
    assert res.filter_summary.removed_excluded_body_area > 0
    # nothing requested: the explanation is byte-identical to before #87
    assert "rested" not in generate(CATALOG, _inp()).explanation[0]


def test_all_areas_rested_is_a_no_plan_not_a_forced_workout() -> None:
    res = generate(CATALOG, _inp(excluded_body_areas=set(ba.BodyArea)))
    assert res.status == "no_plan" and res.no_plan is not None
    assert res.no_plan.reason_code == "no_feasible_exercises"
    assert res.filter_summary.feasible == 0


def test_request_model_accepts_and_dedupes_body_areas() -> None:
    req = GenerateRequest(
        location_id=1, minutes=30, level="beginner", excluded_body_areas=["core", "core", "neck"]
    )
    assert req.excluded_body_areas == [ba.BodyArea.core, ba.BodyArea.neck]
    with pytest.raises(ValueError):
        GenerateRequest(location_id=1, minutes=30, level="beginner", excluded_body_areas=["knee"])


# ---- both validators ------------------------------------------------------------------------


def test_both_validators_flag_a_plan_that_works_a_rested_area() -> None:
    res = generate(CATALOG, _inp())
    assert res.status == "plan" and res.plan is not None
    by_id = CATALOG.by_id()
    first = by_id[res.plan.exercises[0].exercise_id]
    area = ba.areas_hit(first.primary_muscles, list(ba.BodyArea))[0]
    shared = validate_plan(
        res.plan,
        CATALOG,
        available_equipment=ALL,
        level=Level.intermediate,
        excluded_exercise_ids=set(),
        excluded_tags=set(),
        excluded_body_areas={area},
        minutes=45,
    )
    assert any(
        v.rule == "restrictions" and "rested body area" in v.message for v in shared.violations
    )
    inp = {
        "equipment": ["dumbbells", "bench", "mat"],
        "minutes": 45,
        "level": "intermediate",
        "excluded_exercise_ids": [],
        "excluded_tags": [],
        "excluded_body_areas": [area.value],
    }
    plan = res.plan.model_dump(mode="json")
    violations = ev.validate(plan, ev.load_catalog(), inp)
    assert any("rested body area" in v for v in violations), violations
    # without the key (older scenario files) nothing changes
    assert ev.validate(plan, ev.load_catalog(), {**inp, "excluded_body_areas": []}) == []
    del inp["excluded_body_areas"]
    assert ev.validate(plan, ev.load_catalog(), inp) == []


def test_eval_feasibility_counts_rested_areas() -> None:
    cat = ev.load_catalog()
    base = {
        "equipment": ["dumbbells", "bench", "mat"],
        "minutes": 45,
        "level": "intermediate",
        "excluded_exercise_ids": [],
        "excluded_tags": [],
    }
    plain = ev.feasibility(cat, base)
    rested = ev.feasibility(cat, {**base, "excluded_body_areas": ["shoulders", "chest"]})
    assert rested["n_feasible"] < plain["n_feasible"]
    every_area = [a.value for a in ba.BodyArea]
    everything = ev.feasibility(cat, {**base, "excluded_body_areas": every_area})
    assert everything == {
        "feasible": False,
        "reason": "no_feasible_exercises",
        "n_feasible": 0,
        "minimum_seconds": None,
    }


# ---- profile fields and the server-side merge ---------------------------------------------------


def _loc(client: TestClient, equipment: list[str]) -> int:
    return client.post("/api/locations", json={"name": "Home", "equipment": equipment}).json()["id"]


def test_profile_limits_round_trip_and_validation(client: TestClient) -> None:
    body = {
        "display_name": "x",
        "always_excluded_tags": ["overhead", "overhead", "jump"],
        "always_excluded_body_areas": ["lower_back"],
        "always_excluded_exercise_ids": ["Pushups"],
    }
    saved = client.put("/api/profile", json=body).json()
    assert saved["always_excluded_tags"] == ["jump", "overhead"]
    assert saved["always_excluded_body_areas"] == ["lower_back"]
    assert saved["always_excluded_exercise_ids"] == ["Pushups"]
    assert client.get("/api/profile").json() == saved
    bad = {"display_name": "x", "always_excluded_exercise_ids": ["Not_A_Move"]}
    assert client.put("/api/profile", json=bad).status_code == 422
    bad = {"display_name": "x", "always_excluded_body_areas": ["knee"]}
    assert client.put("/api/profile", json=bad).status_code == 422
    bad = {"display_name": "x", "always_excluded_tags": ["sideways"]}
    assert client.put("/api/profile", json=bad).status_code == 422
    assert client.get("/api/profile").json() == saved  # nothing was written
    cleared = client.put("/api/profile", json={"display_name": "x"}).json()
    assert cleared["always_excluded_tags"] == [] and cleared["always_excluded_exercise_ids"] == []


def test_generate_merges_profile_limits_as_a_union(client: TestClient) -> None:
    loc = _loc(client, ["dumbbells", "bench", "mat"])
    by_id = CATALOG.by_id()
    client.put(
        "/api/profile",
        json={
            "display_name": "x",
            "always_excluded_tags": ["overhead"],
            "always_excluded_body_areas": ["lower_back"],
            "always_excluded_exercise_ids": ["Pushups"],
        },
    )
    # the request omits every profile limit and adds one of its own: all four apply
    res = client.post(
        "/api/workouts/generate",
        json={
            "location_id": loc,
            "minutes": 45,
            "level": "intermediate",
            "excluded_body_areas": ["quads"],
            "excluded_tags": [],
            "excluded_exercise_ids": [],
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "plan", body["no_plan"]
    assert body["from_profile"] == {
        "excluded_tags": ["overhead"],
        "excluded_body_areas": ["lower_back"],
        "excluded_exercise_ids": ["Pushups"],
    }
    for ex in body["plan"]["exercises"]:
        cat = by_id[ex["exercise_id"]]
        assert ex["exercise_id"] != "Pushups"
        assert Tag.overhead not in cat.tags
        assert not set(cat.primary_muscles) & {"lower back", "quadriceps"}
    assert "rested body areas: lower back, quads" in body["explanation"][0]
    # no flag drops them: a stateless call (no history) still carries the profile's limits
    stateless = client.post(
        "/api/workouts/generate",
        json={"location_id": loc, "minutes": 45, "level": "intermediate", "use_history": False},
    ).json()
    assert stateless["history_sessions_used"] == 0
    assert stateless["from_profile"] == body["from_profile"]
    for ex in stateless["plan"]["exercises"]:
        assert ex["exercise_id"] != "Pushups"
        assert Tag.overhead not in by_id[ex["exercise_id"]].tags


def test_profile_limits_are_per_user(two_users: tuple[TestClient, TestClient]) -> None:
    admin, member = two_users
    admin.put("/api/profile", json={"display_name": "A", "always_excluded_body_areas": ["neck"]})
    assert member.get("/api/profile").json()["always_excluded_body_areas"] == []
    loc = member.post("/api/locations", json={"name": "M", "equipment": ["mat"]}).json()["id"]
    res = member.post(
        "/api/workouts/generate", json={"location_id": loc, "minutes": 30, "level": "beginner"}
    ).json()
    assert res["from_profile"]["excluded_body_areas"] == []
