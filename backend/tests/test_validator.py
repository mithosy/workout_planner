import pytest

from app.catalog.loader import load_catalog
from app.catalog.schema import Equipment, Level, Tag
from app.planner import rules
from app.planner.models import Plan, PlannedExercise, TimeBreakdown, WarmUp
from app.planner.validator import validate_plan

ALL = {Equipment.bodyweight, Equipment.dumbbells, Equipment.bench, Equipment.mat}


def pe(
    exercise_id: str, sets: int = 3, reps: int | None = 10, hold: int | None = None
) -> PlannedExercise:
    cat = load_catalog().by_id()[exercise_id]
    return PlannedExercise(
        exercise_id=exercise_id,
        name=cat.name,
        pattern=cat.pattern,
        level=cat.level,
        equipment=list(cat.equipment),
        sets=sets,
        reps=reps,
        hold_seconds=hold,
        rest_seconds=60,
        estimated_seconds=0,
        reason="test",
        instructions=cat.instructions,
    )


def plan(*exercises: PlannedExercise, minutes: int = 45, warm_up_id: str | None = None) -> Plan:
    return Plan(
        level=Level.beginner,
        minutes_budget=minutes,
        warm_up=WarmUp(minutes=rules.WARM_UP_MINUTES, suggestion="x", exercise_id=warm_up_id),
        exercises=list(exercises),
        time=TimeBreakdown(
            warm_up_seconds=0,
            work_seconds=0,
            rest_seconds=0,
            transition_seconds=0,
            total_seconds=0,
            budget_seconds=0,
        ),
        estimated_minutes=0,
    )


def run(p: Plan, **kw):
    args = dict(
        available_equipment=ALL,
        level=Level.beginner,
        excluded_exercise_ids=set(),
        excluded_tags=set(),
        minutes=p.minutes_budget,
    )
    args.update(kw)
    return validate_plan(p, load_catalog(), **args)


GOOD = ("Bodyweight_Squat", "Pushups", "Dumbbell_Bench_Press")


def test_valid_plan_passes() -> None:
    res = run(plan(*(pe(i) for i in GOOD), warm_up_id="Inchworm"))
    assert res.passed and res.violations == []


def test_unknown_exercise_id() -> None:
    bad = pe("Pushups")
    bad.exercise_id = "Not_A_Move"
    res = run(plan(pe(GOOD[0]), pe(GOOD[1]), bad))
    assert [v.rule for v in res.violations] == ["catalog"]


def test_equipment_not_available() -> None:
    res = run(plan(*(pe(i) for i in GOOD)), available_equipment={Equipment.bodyweight})
    assert any(v.rule == "equipment" and "dumbbells" in v.message for v in res.violations)


def test_level_rules() -> None:
    p = plan(pe("Bodyweight_Squat"), pe("Pushups"), pe("Handstand_Push-Ups"))
    assert any(v.rule == "experience" for v in run(p, level=Level.beginner).violations)
    assert any(v.rule == "experience" for v in run(p, level=Level.intermediate).violations)
    p2 = plan(pe("Bodyweight_Squat"), pe("Pushups"), pe("Clock_Push-Up"))  # intermediate move
    assert any(v.rule == "experience" for v in run(p2, level=Level.beginner).violations)
    assert run(p2, level=Level.intermediate).passed


def test_restrictions() -> None:
    p = plan(*(pe(i) for i in GOOD))
    assert any(
        v.rule == "restrictions" for v in run(p, excluded_exercise_ids={"Pushups"}).violations
    )
    p2 = plan(pe("Bodyweight_Squat"), pe("Pushups"), pe("Standing_Dumbbell_Press"))
    assert any(v.rule == "restrictions" for v in run(p2, excluded_tags={Tag.overhead}).violations)
    assert run(p2, excluded_tags={Tag.jump}).passed


@pytest.mark.parametrize(
    "exercises, rule",
    [
        ([pe(GOOD[0]), pe(GOOD[1])], "volume"),  # too few
        (
            [pe(i) for i in GOOD]
            + [pe("Dumbbell_Lunges"), pe("Plank", reps=None, hold=30), pe("Hammer_Curls")],
            "volume",
        ),
        ([pe(GOOD[0]), pe(GOOD[1]), pe(GOOD[1])], "volume"),  # duplicate
        ([pe(GOOD[0], sets=5), pe(GOOD[1]), pe(GOOD[2])], "volume"),
        ([pe(GOOD[0], reps=25), pe(GOOD[1]), pe(GOOD[2])], "volume"),
        ([pe(GOOD[0], reps=None, hold=90), pe(GOOD[1]), pe(GOOD[2])], "volume"),
        ([pe(GOOD[0], reps=None, hold=None), pe(GOOD[1]), pe(GOOD[2])], "volume"),
        ([pe(GOOD[0], reps=10, hold=30), pe(GOOD[1]), pe(GOOD[2])], "volume"),
    ],
)
def test_volume_rules(exercises: list[PlannedExercise], rule: str) -> None:
    res = run(plan(*exercises))
    assert not res.passed and any(v.rule == rule for v in res.violations)


def test_total_sets_cap() -> None:
    p = plan(*(pe(i, sets=4) for i in (*GOOD, "Dumbbell_Lunges", "Hammer_Curls")), minutes=90)
    res = run(p)
    assert any("total sets" in v.message for v in res.violations)


def test_time_budget_recomputed_independently() -> None:
    p = plan(*(pe(i) for i in GOOD), minutes=10)  # 3 x (3*10*4 + 2*60 + 60) + 180 = 1080s > 600s
    res = run(p)
    assert any(v.rule == "time" for v in res.violations)
    assert run(plan(*(pe(i) for i in GOOD), minutes=19)).passed


def test_warm_up_exercise_is_validated_too() -> None:
    p = plan(*(pe(i) for i in GOOD), warm_up_id="Star_Jump")
    assert any(v.rule == "restrictions" for v in run(p, excluded_tags={Tag.jump}).violations)
    p.warm_up.exercise_id = "Nope"
    assert any(v.rule == "catalog" for v in run(p).violations)
