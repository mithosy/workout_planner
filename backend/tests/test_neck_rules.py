"""#53: the `neck` pattern is an accessory block — at most one per plan, always last, and never a
way to make up the minimum of three exercises. Pinned on the live catalog, which has two bodyweight
neck isometrics (beginner) and three loaded neck movements (intermediate)."""

from app.catalog.loader import load_catalog
from app.catalog.schema import Equipment, Level, Pattern
from app.planner import rules
from app.planner.engine import filter_catalog, generate, usable_count
from app.planner.models import PlannerInput
from app.planner.validator import validate_plan

CATALOG = load_catalog()
BY_ID = CATALOG.by_id()
BW = {Equipment.bodyweight}


def _inp(**kw) -> PlannerInput:
    base = dict(available_equipment=BW, minutes=30, level=Level.beginner)
    base.update(kw)
    return PlannerInput(**base)


def _bodyweight_mains(level: Level) -> list[str]:
    return [ex.id for ex in filter_catalog(CATALOG, _inp(level=level)).main]


def test_catalog_has_the_neck_entries_and_neck_is_last_in_priority() -> None:
    neck = [ex for ex in CATALOG.exercises if ex.pattern == Pattern.neck]
    assert len(neck) == 5
    assert {ex.id for ex in neck if not ex.equipment} == {
        "Isometric_Neck_Exercise_-_Front_And_Back",
        "Isometric_Neck_Exercise_-_Sides",
    }
    assert rules.PATTERN_PRIORITY[-1] == Pattern.neck and rules.NECK_MAX_PER_PLAN == 1


def test_a_second_neck_exercise_never_makes_up_the_minimum() -> None:
    """Only the two neck isometrics and one other main left → too few, not an invalid plan."""
    keep = "Plank"
    excluded = {i for i in _bodyweight_mains(Level.beginner) if i != keep} - {
        "Isometric_Neck_Exercise_-_Front_And_Back",
        "Isometric_Neck_Exercise_-_Sides",
    }
    res = generate(CATALOG, _inp(excluded_exercise_ids=excluded))
    assert res.status == "no_plan" and res.no_plan.reason_code == "too_few_feasible_exercises"
    assert res.filter_summary.feasible == 3  # three feasible, but only two usable
    assert usable_count(filter_catalog(CATALOG, _inp(excluded_exercise_ids=excluded)).main) == 2


def test_one_neck_exercise_closes_a_short_plan() -> None:
    keep = {"Plank", "Pushups"}
    excluded = {i for i in _bodyweight_mains(Level.beginner) if i not in keep} - {
        "Isometric_Neck_Exercise_-_Front_And_Back",
        "Isometric_Neck_Exercise_-_Sides",
    }
    res = generate(CATALOG, _inp(excluded_exercise_ids=excluded))
    assert res.status == "plan" and res.validator.passed
    ids = [e.exercise_id for e in res.plan.exercises]
    assert len(ids) == 3 and BY_ID[ids[-1]].pattern == Pattern.neck
    assert sum(1 for i in ids if BY_ID[i].pattern == Pattern.neck) == 1


def test_a_location_with_five_other_patterns_spends_no_slot_on_the_neck() -> None:
    for level in rules.USER_LEVELS:
        res = generate(
            CATALOG,
            _inp(
                level=level,
                available_equipment=BW
                | {Equipment.weight_plate, Equipment.neck_harness, Equipment.bench},
            ),
        )
        assert res.status == "plan"
        assert not any(BY_ID[e.exercise_id].pattern == Pattern.neck for e in res.plan.exercises)


def test_validator_rejects_two_neck_exercises_and_a_neck_exercise_before_the_rest() -> None:
    keep = {"Plank", "Pushups"}
    excluded = {i for i in _bodyweight_mains(Level.beginner) if i not in keep} - {
        "Isometric_Neck_Exercise_-_Front_And_Back",
        "Isometric_Neck_Exercise_-_Sides",
    }
    inp = _inp(excluded_exercise_ids=excluded)
    plan = generate(CATALOG, inp).plan
    kw = dict(
        available_equipment=inp.available_equipment,
        level=inp.level,
        excluded_exercise_ids=inp.excluded_exercise_ids,
        excluded_tags=inp.excluded_tags,
        minutes=inp.minutes,
    )
    assert validate_plan(plan, CATALOG, **kw).passed
    # the neck exercise moved first
    moved = plan.model_copy(deep=True)
    moved.exercises.insert(0, moved.exercises.pop())
    msgs = [v.message for v in validate_plan(moved, CATALOG, **kw).violations]
    assert any("close the session" in m for m in msgs)
    # a second neck exercise
    doubled = plan.model_copy(deep=True)
    other = BY_ID["Isometric_Neck_Exercise_-_Sides"]
    extra = doubled.exercises[-1].model_copy(update={"exercise_id": other.id, "name": other.name})
    doubled.exercises.append(extra)
    msgs = [v.message for v in validate_plan(doubled, CATALOG, **kw).violations]
    assert any("neck exercises; allowed 1" in m for m in msgs)
