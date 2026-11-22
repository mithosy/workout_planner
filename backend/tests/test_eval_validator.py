"""Issue #6: the independent evaluation validator has its own tests, including deliberately
violating plans, and agrees with the planner's own validator on real plans."""

import copy
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "evaluation"))

import eval_validator as ev  # noqa: E402

from app.catalog.loader import load_catalog  # noqa: E402
from app.catalog.schema import Equipment, Level  # noqa: E402
from app.planner import rules  # noqa: E402
from app.planner.engine import generate  # noqa: E402
from app.planner.models import PlannerInput  # noqa: E402

# ground-truth facts below (three bodyweight mains, 760 s minimum) describe the frozen v1 catalog
V1_CATALOG = Path(__file__).resolve().parents[2] / "evaluation" / "fixtures" / "catalog-v1.json"
CAT = ev.load_catalog(V1_CATALOG)
APP_CAT = load_catalog(V1_CATALOG)


def _inp(equipment=("dumbbells", "bench", "mat"), minutes=30, level="beginner", ids=(), tags=()):
    return {
        "equipment": list(equipment),
        "minutes": minutes,
        "level": level,
        "excluded_exercise_ids": list(ids),
        "excluded_tags": list(tags),
    }


def _plan(inp: dict) -> dict:
    res = generate(
        APP_CAT,
        PlannerInput(
            available_equipment={Equipment(e) for e in inp["equipment"]} | {Equipment.bodyweight},
            minutes=inp["minutes"],
            level=Level(inp["level"]),
            excluded_exercise_ids=set(inp["excluded_exercise_ids"]),
            excluded_tags=set(inp["excluded_tags"]),
        ),
    )
    assert res.status == "plan", res.no_plan
    return res.plan.model_dump(mode="json")


def test_constants_match_the_planner_rules() -> None:
    """The transcription from docs/planner-rules.md must equal the planner's constants."""
    assert ev.WARM_UP_SECONDS == rules.WARM_UP_MINUTES * 60
    assert ev.TRANSITION_SECONDS == rules.TRANSITION_SECONDS
    assert ev.REST_SECONDS == {k.value: v for k, v in rules.REST_SECONDS.items()}
    assert ev.SECONDS_PER_REP == rules.SECONDS_PER_REP
    assert ev.HOLD_SECONDS == {k.value: v for k, v in rules.HOLD_SECONDS.items()}
    assert ev.REPS == {k.value: v for k, v in rules.REPS.items()}
    assert ev.CORE_REPS == {k.value: v for k, v in rules.CORE_REPS.items()}
    assert (ev.MIN_EXERCISES, ev.MAX_EXERCISES) == (rules.MIN_EXERCISES, rules.MAX_EXERCISES)
    assert (ev.MIN_SETS, ev.MAX_SETS) == (rules.MIN_SETS, rules.MAX_SETS)
    assert (ev.MIN_REPS, ev.MAX_REPS) == (rules.MIN_REPS, rules.MAX_REPS)
    assert (ev.MIN_HOLD, ev.MAX_HOLD) == (rules.MIN_HOLD, rules.MAX_HOLD)
    assert ev.MAX_TOTAL_SETS == rules.MAX_TOTAL_SETS
    assert ev.LEVEL_ALLOWS == {k.value: {x.value for x in v} for k, v in rules.LEVEL_ALLOWS.items()}
    assert ev.WARM_UP_PATTERNS == {p.value for p in rules.WARM_UP_PATTERNS}


def test_real_plans_pass() -> None:
    for inp in (
        _inp(),
        _inp(equipment=(), level="beginner"),
        _inp(level="intermediate", tags=("floor",)),
    ):
        assert ev.validate(_plan(inp), CAT, inp) == []


@pytest.mark.parametrize(
    "mutate, fragment",
    [
        (lambda p: p["exercises"][0].update(exercise_id="Made_Up"), "catalog"),
        (lambda p: p["exercises"].__setitem__(1, copy.deepcopy(p["exercises"][0])), "repeated"),
        (lambda p: p["exercises"][0].update(exercise_id="Dumbbell_Bench_Press"), "equipment"),
        (lambda p: p["exercises"][0].update(exercise_id="Freehand_Jump_Squat"), "experience"),
        (lambda p: p["exercises"][0].update(exercise_id="Handstand_Push-Ups"), "experience"),
        (lambda p: p["exercises"][0].update(sets=1), "sets=1"),
        (lambda p: p["exercises"][0].update(sets=5), "sets=5"),
        (lambda p: p["exercises"][0].update(reps=4), "reps=4"),
        (lambda p: p["exercises"][0].update(reps=25), "reps=25"),
        (lambda p: p["exercises"][0].update(reps=None, hold_seconds=10), "hold=10"),
        (lambda p: p["exercises"][0].update(reps=10, hold_seconds=30), "exactly one"),
        (lambda p: p["exercises"].pop(), "exercises (allowed"),
        (lambda p: p["warm_up"].update(exercise_id="Made_Up"), "warm-up id"),
        (lambda p: p["warm_up"].update(exercise_id="Star_Jump"), "warm-up excluded"),
        (lambda p: [e.update(sets=4) for e in p["exercises"]], "duration"),
    ],
)
def test_violating_plans_are_caught(mutate, fragment: str) -> None:
    # bodyweight-only beginner, 20 min, jump excluded: 3 x 3 sets fits; any change is detectable
    inp = _inp(equipment=(), minutes=20, level="beginner", tags=("jump",))
    plan = _plan(inp)
    mutate(plan)
    violations = ev.validate(plan, CAT, inp)
    assert any(fragment in msg for msg in violations), violations


def test_total_sets_cap_and_excluded_id() -> None:
    inp = _inp(minutes=90, level="intermediate")
    plan = _plan(inp)
    assert len(plan["exercises"]) == 5
    for e in plan["exercises"]:
        e["sets"] = 4  # 20 > 18
    assert any("total sets" in m for m in ev.validate(plan, CAT, inp))
    inp2 = {**inp, "excluded_exercise_ids": [plan["exercises"][0]["exercise_id"]]}
    assert any("explicitly excluded" in m for m in ev.validate(plan, CAT, inp2))
    inp3 = {
        **inp,
        "excluded_tags": sorted(
            {t for e in plan["exercises"] for t in CAT[e["exercise_id"]]["tags"]}
        ),
    }
    if inp3["excluded_tags"]:
        assert any("excluded tag" in m for m in ev.validate(plan, CAT, inp3))


def test_feasibility_ground_truth() -> None:
    bw = lambda m: _inp(equipment=(), minutes=m, level="beginner")  # noqa: E731
    assert ev.feasibility(CAT, bw(12)) == {
        "feasible": False,
        "reason": "time_budget_too_small",
        "n_feasible": 3,
        "minimum_seconds": 760,
    }
    assert ev.feasibility(CAT, bw(13))["feasible"] is True
    assert ev.feasibility(CAT, _inp(equipment=(), ids=("Pushups",)))["reason"] == (
        "too_few_feasible_exercises"
    )
    assert (
        ev.feasibility(CAT, _inp(equipment=(), ids=("Pushups", "Plank", "Bodyweight_Squat")))[
            "reason"
        ]
        == "no_feasible_exercises"
    )
    assert ev.feasibility(CAT, _inp(level="expert"))["reason"] == "invalid_input"
    assert ev.feasibility(CAT, _inp(minutes=5))["reason"] == "invalid_input"
    # three isolation exercises x 2 sets for an intermediate with everything: 801 s
    assert ev.feasibility(CAT, _inp(minutes=14, level="intermediate"))["minimum_seconds"] == 801
    assert ev.feasibility(CAT, _inp(minutes=13, level="intermediate"))["feasible"] is False
