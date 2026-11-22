"""#54: cardio is a modality of its own — one steady-state block prescribed as a duration, offered
as a session (goal: cardio) or as a 5–10 min finisher after strength; never sets and reps, never
forced, and the restriction tags apply exactly as for strength."""

import pytest
from fastapi.testclient import TestClient

from app.catalog.loader import load_catalog
from app.catalog.schema import Equipment, Level, Pattern, Tag
from app.planner import rules
from app.planner.engine import generate
from app.planner.models import PlannerInput
from app.planner.validator import validate_plan

CATALOG = load_catalog()
BY_ID = CATALOG.by_id()
BW = {Equipment.bodyweight}
GYM = BW | {Equipment.dumbbells, Equipment.bench, Equipment.mat}


def _inp(**kw) -> PlannerInput:
    base = dict(available_equipment=BW, minutes=30, level=Level.beginner)
    base.update(kw)
    return PlannerInput(**base)


def _kw(inp: PlannerInput) -> dict:
    return dict(
        available_equipment=inp.available_equipment,
        level=inp.level,
        excluded_exercise_ids=inp.excluded_exercise_ids,
        excluded_tags=inp.excluded_tags,
        minutes=inp.minutes,
    )


def test_catalog_has_the_fourteen_cardio_entries_with_their_kit() -> None:
    cardio = {ex.id: ex for ex in CATALOG.exercises if ex.pattern == Pattern.cardio}
    assert len(cardio) == 14
    assert cardio["Bicycling"].equipment == [Equipment.bicycle, Equipment.outdoors]
    assert cardio["Trail_Running_Walking"].equipment == [Equipment.outdoors]
    assert (
        Tag.jump in cardio["Running_Treadmill"].tags
        and Tag.jump not in cardio["Walking_Treadmill"].tags
    )
    assert all(ex.equipment for ex in cardio.values())  # no cardio entry is bodyweight-only


def test_a_bike_and_an_hour_become_a_cycling_session() -> None:
    inp = _inp(goal="cardio", minutes=60, available_equipment=BW | {Equipment.stationary_bike})
    res = generate(CATALOG, inp)
    assert res.status == "plan" and res.plan.kind == "cardio" and res.validator.passed
    [block] = res.plan.exercises
    assert BY_ID[block.exercise_id].pattern == Pattern.cardio
    assert block.duration_seconds == (60 - rules.WARM_UP_MINUTES - 1) * 60
    assert block.sets == 1 and block.reps is None and block.hold_seconds is None
    assert res.plan.time.total_seconds <= 60 * 60
    assert res.plan.time.work_seconds == block.duration_seconds


def test_cardio_session_is_capped_and_refused_when_too_short() -> None:
    bike = BW | {Equipment.stationary_bike}
    long = generate(CATALOG, _inp(goal="cardio", minutes=90, available_equipment=bike))
    assert long.plan.exercises[0].duration_seconds == rules.CARDIO_SESSION_MAX_MINUTES * 60
    short = generate(CATALOG, _inp(goal="cardio", minutes=8, available_equipment=bike))
    assert short.status == "no_plan" and short.no_plan.reason_code == "time_budget_too_small"
    assert short.no_plan.minimum_minutes == rules.WARM_UP_MINUTES + 5 + 1
    exact = generate(CATALOG, _inp(goal="cardio", minutes=9, available_equipment=bike))
    assert exact.status == "plan" and exact.plan.exercises[0].duration_seconds == 300


def test_no_cardio_equipment_means_no_cardio_session_never_a_silent_strength_plan() -> None:
    res = generate(CATALOG, _inp(goal="cardio", available_equipment=GYM))
    assert res.status == "no_plan" and res.no_plan.reason_code == "no_cardio_option"
    assert res.filter_summary.cardio_options == 0


def test_restriction_tags_apply_to_cardio() -> None:
    treadmill = BW | {Equipment.treadmill}
    free = generate(CATALOG, _inp(goal="cardio", available_equipment=treadmill))
    assert free.filter_summary.cardio_options == 3
    no_impact = generate(
        CATALOG, _inp(goal="cardio", available_equipment=treadmill, excluded_tags={Tag.jump})
    )
    assert no_impact.status == "plan"
    assert no_impact.plan.exercises[0].exercise_id == "Walking_Treadmill"
    rower = generate(
        CATALOG,
        _inp(
            goal="cardio",
            level=Level.intermediate,
            available_equipment=BW | {Equipment.rowing_machine},
            excluded_tags={Tag.bent_over},
        ),
    )
    assert rower.status == "no_plan" and rower.no_plan.reason_code == "no_cardio_option"
    beginner_rower = generate(
        CATALOG, _inp(goal="cardio", available_equipment=BW | {Equipment.rowing_machine})
    )
    assert beginner_rower.no_plan.reason_code == "no_cardio_option"  # the rower is intermediate


def test_history_rotates_the_cardio_option() -> None:
    both = BW | {Equipment.stationary_bike, Equipment.treadmill}
    first = generate(CATALOG, _inp(goal="cardio", available_equipment=both)).plan.exercises[0]
    again = generate(
        CATALOG,
        _inp(goal="cardio", available_equipment=both, recent_sessions=[[first.exercise_id]]),
    ).plan.exercises[0]
    assert again.exercise_id != first.exercise_id


def test_strength_session_gets_a_finisher_only_when_it_fits() -> None:
    with_bike = GYM | {Equipment.stationary_bike}
    res = generate(CATALOG, _inp(minutes=45, available_equipment=with_bike))
    assert res.status == "plan" and res.plan.kind == "strength" and res.validator.passed
    last = res.plan.exercises[-1]
    assert BY_ID[last.exercise_id].pattern == Pattern.cardio
    assert rules.CARDIO_BLOCK_MIN_MINUTES * 60 <= last.duration_seconds <= 600
    assert len(res.plan.exercises) == 6  # five strength exercises plus the block
    assert res.plan.time.total_seconds <= 45 * 60
    # the same request without the bike is the plain strength plan
    plain = generate(CATALOG, _inp(minutes=45, available_equipment=GYM))
    assert [e.exercise_id for e in plain.plan.exercises] == [
        e.exercise_id for e in res.plan.exercises[:-1]
    ]
    # under 30 minutes, or when declined, no finisher
    short = generate(CATALOG, _inp(minutes=20, available_equipment=with_bike))
    assert all(e.duration_seconds is None for e in short.plan.exercises)
    declined = generate(
        CATALOG, _inp(minutes=45, available_equipment=with_bike, cardio_block=False)
    )
    assert all(e.duration_seconds is None for e in declined.plan.exercises)


def test_validator_rejects_misshapen_cardio_prescriptions() -> None:
    inp = _inp(minutes=45, available_equipment=GYM | {Equipment.stationary_bike})
    plan = generate(CATALOG, inp).plan
    assert validate_plan(plan, CATALOG, **_kw(inp)).passed
    # a cardio block with reps
    bad = plan.model_copy(deep=True)
    bad.exercises[-1].reps, bad.exercises[-1].duration_seconds = 10, None
    msgs = [v.message for v in validate_plan(bad, CATALOG, **_kw(inp)).violations]
    assert any("duration only" in m for m in msgs)
    # a strength exercise with a duration
    bad = plan.model_copy(deep=True)
    bad.exercises[0].duration_seconds = 300
    msgs = [v.message for v in validate_plan(bad, CATALOG, **_kw(inp)).violations]
    assert any("only a cardio exercise has a duration" in m for m in msgs)
    # the block before the strength work, or two blocks, or too long
    bad = plan.model_copy(deep=True)
    bad.exercises.insert(0, bad.exercises.pop())
    assert any(
        "close the session" in v.message for v in validate_plan(bad, CATALOG, **_kw(inp)).violations
    )
    bad = plan.model_copy(deep=True)
    bad.exercises.append(bad.exercises[-1].model_copy(update={"exercise_id": "Recumbent_Bike"}))
    assert any(
        "at most one cardio block" in v.message
        for v in validate_plan(bad, CATALOG, **_kw(inp)).violations
    )
    bad = plan.model_copy(deep=True)
    bad.exercises[-1].duration_seconds = 20 * 60
    assert any(
        "outside 5-10 min" in v.message for v in validate_plan(bad, CATALOG, **_kw(inp)).violations
    )


# ---- API: sessions log a cardio block in minutes ----------------------------------------------


def _location(client: TestClient, equipment: list[str]) -> int:
    res = client.post("/api/locations", json={"name": "Cardio corner", "equipment": equipment})
    assert res.status_code == 201, res.text
    return res.json()["id"]


def test_cardio_session_is_logged_in_minutes_and_counted(client: TestClient) -> None:
    loc = _location(client, ["stationary_bike", "dumbbells"])
    gen = client.post(
        "/api/workouts/generate",
        json={"location_id": loc, "minutes": 30, "level": "beginner", "goal": "cardio"},
    )
    assert gen.status_code == 200 and gen.json()["status"] == "plan", gen.text
    [block] = gen.json()["plan"]["exercises"]
    assert block["duration_seconds"] == 26 * 60 and block["reps"] is None
    start = client.post(
        "/api/sessions",
        json={
            "location_id": loc,
            "level": "beginner",
            "minutes": 30,
            "exercises": [
                {
                    "exercise_id": block["exercise_id"],
                    "sets": 1,
                    "duration_seconds": block["duration_seconds"],
                    "reason": block["reason"],
                    "role": "cardio",
                }
            ],
        },
    )
    assert start.status_code == 201, start.text
    session = start.json()
    se = session["exercises"][0]
    assert se["role"] == "cardio" and se["duration_seconds"] == 26 * 60
    # reps are refused on a cardio block; minutes are logged in seconds
    wrong = client.post(
        f"/api/sessions/{session['id']}/exercises/{se['id']}/sets",
        json={"set_number": 1, "reps": 10},
    )
    assert wrong.status_code == 422 and "duration_seconds" in wrong.json()["detail"]
    ok = client.post(
        f"/api/sessions/{session['id']}/exercises/{se['id']}/sets",
        json={"set_number": 1, "duration_seconds": 22 * 60, "effort": 5, "active_seconds": 1320},
    )
    assert ok.status_code == 200 and ok.json()["duration_seconds"] == 22 * 60
    done = client.post(f"/api/sessions/{session['id']}/complete")
    assert done.status_code == 200
    history = client.get("/api/sessions").json()
    assert history[0]["cardio_minutes"] == 22 and history[0]["sets_logged"] == 1
    stats = client.get("/api/sessions/stats").json()
    assert stats["cardio_minutes"] == 22 and stats["cardio_sessions"] == 1


@pytest.mark.parametrize(
    "body",
    [
        {"sets": 1, "reps": 10, "duration_seconds": 600},  # two units
        {"sets": 1, "duration_seconds": 600},  # a duration without the cardio role
        {"sets": 2, "duration_seconds": 600, "role": "cardio"},  # a cardio block is one set
        {"sets": 1, "reps": 10, "role": "cardio"},  # the cardio role without a duration
    ],
)
def test_session_rejects_misshapen_cardio_exercises(client: TestClient, body: dict) -> None:
    loc = _location(client, ["stationary_bike"])
    res = client.post(
        "/api/sessions",
        json={
            "location_id": loc,
            "level": "beginner",
            "minutes": 30,
            "exercises": [{"exercise_id": "Bicycling_Stationary", "reason": "", **body}],
        },
    )
    assert res.status_code == 422, res.text
