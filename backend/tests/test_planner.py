import itertools
import json
from pathlib import Path

import pytest

from app.catalog.loader import load_catalog
from app.catalog.schema import Equipment, Level, Tag
from app.planner import rules
from app.planner.engine import generate, order_patterns
from app.planner.models import PlannerInput
from app.planner.validator import validate_plan

# The planner is pure; these tests pin its behaviour on the 57-exercise catalog the rules were
# designed and evaluated with (evaluation/fixtures/catalog-v1.json), so that the catalog growing
# (#44, #46) cannot change what "only three bodyweight exercises exist" means below. The live
# catalog is covered by test_live_catalog_bodyweight_beginner_has_alternatives and the API tests.
V1_CATALOG = Path(__file__).resolve().parents[2] / "evaluation" / "fixtures" / "catalog-v1.json"
CATALOG = load_catalog(V1_CATALOG)
BY_ID = CATALOG.by_id()
BW = {Equipment.bodyweight}
ALL = {Equipment.bodyweight, Equipment.dumbbells, Equipment.bench, Equipment.mat}
EQUIPMENT_SETS = [BW, BW | {Equipment.mat}, BW | {Equipment.dumbbells}, BW | {Equipment.bench}, ALL]
TAG_SETS = [set(), {Tag.floor}, {Tag.overhead, Tag.jump}, {Tag.bent_over, Tag.single_leg}]
GRID = list(itertools.product(EQUIPMENT_SETS, [10, 20, 30, 45], list(rules.USER_LEVELS), TAG_SETS))


def gen(**kw):
    base = dict(available_equipment=ALL, minutes=30, level=Level.beginner)
    base.update(kw)
    return generate(CATALOG, PlannerInput(**base))


@pytest.mark.parametrize("equipment, minutes, level, tags", GRID)
def test_grid_every_outcome_defined_and_rule_compliant(equipment, minutes, level, tags) -> None:
    inp = PlannerInput(
        available_equipment=equipment, minutes=minutes, level=level, excluded_tags=tags
    )
    res = generate(CATALOG, inp)
    assert res.status in ("plan", "no_plan")
    if res.status == "no_plan":
        assert res.plan is None and res.no_plan is not None and res.no_plan.message
        return
    plan = res.plan
    assert plan is not None and res.validator.passed
    # independent re-validation of the returned plan
    again = validate_plan(
        plan,
        CATALOG,
        available_equipment=equipment,
        level=level,
        excluded_exercise_ids=set(),
        excluded_tags=tags,
        minutes=minutes,
    )
    assert again.passed, again.violations
    for ex in plan.exercises:
        cat = BY_ID[ex.exercise_id]
        assert set(cat.equipment) <= equipment
        assert cat.level in rules.LEVEL_ALLOWS[level]
        assert not set(cat.tags) & tags
        assert ex.reason and ex.instructions
    assert rules.MIN_EXERCISES <= len(plan.exercises) <= rules.MAX_EXERCISES
    assert plan.time.total_seconds <= minutes * 60
    assert plan.time.total_seconds == (
        plan.time.warm_up_seconds
        + plan.time.work_seconds
        + plan.time.rest_seconds
        + plan.time.transition_seconds
    )


def test_feasible_grid_cases_mostly_produce_plans() -> None:
    feasible = [g for g in GRID if g[1] >= 20]
    plans = sum(
        generate(
            CATALOG, PlannerInput(available_equipment=e, minutes=m, level=lv, excluded_tags=t)
        ).status
        == "plan"
        for e, m, lv, t in feasible
    )
    assert plans == len(feasible), (
        "every >=20 min grid case has >=3 feasible exercises in this catalog"
    )


def test_deterministic_for_same_input_and_seed() -> None:
    a = gen(level=Level.intermediate, seed=7).model_dump_json()
    b = gen(level=Level.intermediate, seed=7).model_dump_json()
    assert a == b
    assert json.loads(a)["status"] == "plan"


def test_seed_only_changes_tie_breaks_never_validity() -> None:
    ids = set()
    for seed in range(5):
        res = gen(level=Level.intermediate, minutes=45, seed=seed)
        assert res.status == "plan" and res.validator.passed
        ids.add(tuple(e.exercise_id for e in res.plan.exercises))
    assert ids  # may or may not differ; must all be valid


def test_beginner_never_gets_intermediate_or_expert() -> None:
    for seed in range(3):
        res = gen(level=Level.beginner, minutes=45, seed=seed)
        assert res.status == "plan"
        assert all(BY_ID[e.exercise_id].level == Level.beginner for e in res.plan.exercises)


def test_intermediate_never_gets_expert() -> None:
    res = gen(level=Level.intermediate, minutes=45)
    assert all(BY_ID[e.exercise_id].level != Level.expert for e in res.plan.exercises)
    assert "Handstand_Push-Ups" not in {e.exercise_id for e in res.plan.exercises}


def test_equipment_only_from_location() -> None:
    res = gen(available_equipment=BW | {Equipment.mat}, minutes=45)
    assert res.status == "plan"
    for e in res.plan.exercises:
        assert set(BY_ID[e.exercise_id].equipment) <= {Equipment.mat}


def test_explicit_exclusions_and_tags_respected() -> None:
    base = gen(minutes=45)
    first = base.plan.exercises[0].exercise_id
    res = gen(minutes=45, excluded_exercise_ids={first})
    assert first not in {e.exercise_id for e in res.plan.exercises}
    res = gen(minutes=45, excluded_tags={Tag.floor, Tag.overhead})
    assert all(
        not {Tag.floor, Tag.overhead} & set(BY_ID[e.exercise_id].tags) for e in res.plan.exercises
    )
    assert res.filter_summary.removed_excluded_tag > 0


def test_time_budget_too_small_returns_no_plan_with_minimum() -> None:
    res = gen(minutes=10)
    assert res.status == "no_plan" and res.no_plan.reason_code == "time_budget_too_small"
    assert res.no_plan.minimum_minutes and res.no_plan.minimum_minutes > 10
    assert gen(minutes=res.no_plan.minimum_minutes).status == "plan"


def test_tight_budget_reduces_sets_before_giving_up() -> None:
    res = gen(minutes=14, available_equipment=BW)
    assert res.status == "plan"
    assert all(e.sets == rules.REDUCED_SETS for e in res.plan.exercises)


def test_impossible_inputs_return_no_plan_not_forced_workout() -> None:
    bw_beginner_main = [
        e.id
        for e in CATALOG.exercises
        if not e.equipment and e.level == Level.beginner and e.pattern not in rules.WARM_UP_PATTERNS
    ]
    assert len(bw_beginner_main) == 3
    res = gen(available_equipment=BW, excluded_exercise_ids=set(bw_beginner_main))
    assert res.status == "no_plan" and res.no_plan.reason_code == "no_feasible_exercises"
    res = gen(available_equipment=BW, excluded_exercise_ids={bw_beginner_main[0]})
    assert res.status == "no_plan" and res.no_plan.reason_code == "too_few_feasible_exercises"
    assert res.filter_summary.feasible == 2


def test_recovery_heuristic_avoids_last_session_when_alternatives_exist() -> None:
    first = gen(level=Level.intermediate, minutes=45)
    last_ids = [e.exercise_id for e in first.plan.exercises]
    second = gen(level=Level.intermediate, minutes=45, recent_sessions=[last_ids])
    assert second.status == "plan"
    repeated = set(last_ids) & {e.exercise_id for e in second.plan.exercises}
    assert not repeated, f"repeated {repeated} although alternatives exist"
    assert any("Recovery heuristic" in line for line in second.explanation)


def test_recovery_heuristic_still_plans_when_no_alternative() -> None:
    first = gen(available_equipment=BW, minutes=20)
    ids = [e.exercise_id for e in first.plan.exercises]
    second = gen(available_equipment=BW, minutes=20, recent_sessions=[ids])
    assert second.status == "plan"  # only three feasible exercises exist; repeating is allowed
    assert all("lower priority" in e.reason for e in second.plan.exercises)


def test_live_catalog_bodyweight_beginner_has_alternatives() -> None:
    """#46: with the expanded catalog a bodyweight beginner is no longer stuck with three moves;
    the recovery heuristic can now pick different exercises after a session."""
    live = load_catalog()
    first = generate(live, PlannerInput(available_equipment=BW, minutes=30, level=Level.beginner))
    assert first.status == "plan" and first.filter_summary.feasible >= 8
    ids = [e.exercise_id for e in first.plan.exercises]
    second = generate(
        live,
        PlannerInput(
            available_equipment=BW, minutes=30, level=Level.beginner, recent_sessions=[ids]
        ),
    )
    assert second.status == "plan"
    repeated = set(ids) & {e.exercise_id for e in second.plan.exercises}
    # pattern coverage still wins over novelty: the only bodyweight squat and lunge may repeat,
    # but the push and core slots now have alternatives and must change
    assert len(repeated) <= 2 and repeated <= {"Bodyweight_Squat", "Bodyweight_Walking_Lunge"}


def test_pattern_order_moves_recent_patterns_last() -> None:
    from app.catalog.schema import Pattern

    order = order_patterns({Pattern.squat, Pattern.core})
    assert order[0] == Pattern.push_horizontal and order[-2:] == [Pattern.squat, Pattern.core]
    assert set(order) == set(rules.PATTERN_PRIORITY)


def test_warm_up_present_and_feasible() -> None:
    res = gen(minutes=30, excluded_tags={Tag.jump})
    wu = res.plan.warm_up
    assert wu.minutes == rules.WARM_UP_MINUTES and wu.suggestion
    if wu.exercise_id:
        assert Tag.jump not in BY_ID[wu.exercise_id].tags


def test_tight_budget_uses_cheapest_fit_before_refusing() -> None:
    """Found by the #6 evaluation (TB-09): mat-only beginner at 12 min is feasible only with
    cheap isolation/static picks; the pattern-priority mix (780 s) does not fit 720 s."""
    res = gen(available_equipment=BW | {Equipment.mat}, minutes=12)
    assert res.status == "plan", res.no_plan
    plan = res.plan
    assert plan.time.total_seconds <= 12 * 60 and res.validator.passed
    assert all(ex.sets == rules.REDUCED_SETS for ex in plan.exercises)
    assert any("Tight budget" in line for line in res.explanation)
    # still refuses when nothing fits
    assert gen(available_equipment=BW, minutes=12).status == "no_plan"
    assert gen(available_equipment=BW | {Equipment.mat}, minutes=11).status == "no_plan"
