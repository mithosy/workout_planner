"""Issues #39/#40: the progression rule, the API fields and the AI band."""

import json

import pytest
from fastapi.testclient import TestClient

from app.ai.factory import set_provider_override
from app.ai.provider import MockProvider
from app.ai.reranker import PROMPT_VERSION, PROMPT_VERSION_LOADS, build_request, parse_loads
from app.catalog.loader import load_catalog
from app.catalog.schema import Equipment, Level
from app.planner.models import PlannerInput
from app.planner.progression import (
    LastPerformance,
    LoadHint,
    PastSet,
    gear_for,
    hint_from,
    step_for,
    suggest,
    within_band,
)
from tests.test_sessions import _location, _plan, _start_body


def _last(weights, reps, efforts=None, planned=10) -> LastPerformance:
    efforts = efforts or [None] * len(weights)
    rows = zip(weights, reps, efforts, strict=True)
    return LastPerformance(
        planned_reps=planned,
        sets=[PastSet(reps=r, weight_kg=w, effort=e) for w, r, e in rows],
    )


# ---- the rule ---------------------------------------------------------------------------------


def test_rule_steps_up_when_reps_reached_and_effort_easy_or_missing() -> None:
    h = hint_from(_last([12, 12, 12], [10, 10, 10], [6, 6, 5]))
    assert h is not None and (h.rule_kg, h.step, h.change) == (14.0, 2.0, "up")
    assert h.basis == "Last time 12 kg × 10/10/10 reps, effort 6/10 · one step up"
    h = hint_from(_last([8, 8], [10, 10]))  # no effort recorded
    assert h is not None and (h.rule_kg, h.step, h.change) == (9.0, 1.0, "up")


def test_rule_holds_when_effort_is_moderate_or_reps_slightly_short() -> None:
    h = hint_from(_last([12, 12, 12], [10, 10, 10], [7, 8, 7]))
    assert h is not None and (h.rule_kg, h.change) == (12.0, "same")
    h = hint_from(_last([12, 12, 12], [10, 10, 9], [5, 5, 5]))  # 9 is not clearly short
    assert h is not None and (h.rule_kg, h.change) == (12.0, "same")


def test_rule_steps_down_when_very_hard_or_clearly_short() -> None:
    h = hint_from(_last([12, 12, 12], [10, 10, 10], [9, 9, 10]))
    assert h is not None and (h.rule_kg, h.change) == (10.0, "down")
    h = hint_from(_last([12, 12, 12], [10, 7, 6], [6, 6, 6]))  # 6 < 80 % of 10
    assert h is not None and (h.rule_kg, h.change) == (10.0, "down")
    h = hint_from(_last([1, 1], [5, 5], [10, 10]))  # never below one step
    assert h is not None and h.rule_kg == 1.0


def test_rule_needs_a_weight_in_history() -> None:
    assert hint_from(None) is None
    assert hint_from(_last([None, None], [10, 10])) is None


def test_gear_and_its_step() -> None:
    """#90: dumbbells step 1/2 kg, a bar 2.5 kg, a pin stack 5 kg; bands and balls take no load."""
    assert gear_for([Equipment.dumbbells, Equipment.bench]) == "free"
    assert gear_for([Equipment.barbell]) == "bar"
    assert gear_for([Equipment.seated_row_machine]) == "stack"
    assert gear_for([Equipment.cable_station, Equipment.bench]) == "stack"
    assert gear_for([Equipment.dip_station]) is None
    assert gear_for([Equipment.bands]) is None and gear_for([]) is None
    assert step_for(8) == 1.0 and step_for(10) == 2.0
    assert step_for(8, "bar") == 2.5 and step_for(40, "stack") == 5.0
    h = hint_from(_last([12, 12, 12], [10, 10, 10], [6, 6, 5]), gear="stack")
    assert h is not None and (h.rule_kg, h.step, h.change) == (17.0, 5.0, "up")


def test_suggest_first_time_bodyweight_and_ai_band() -> None:
    assert suggest(None, gear=None, planned_reps=10) is None
    first = suggest(None, gear="free", planned_reps=12)
    assert first is not None and first.change == "start" and first.weight_kg is None
    assert "12 reps" in first.basis and first.gear == "free"
    machine = suggest(None, gear="stack", planned_reps=12)
    assert machine is not None and machine.gear == "stack" and "pin" in machine.basis
    hint = LoadHint(rule_kg=14.0, step=2.0, change="up", basis="Last time 12 kg")
    assert within_band(12.0, hint) and within_band(16.0, hint)
    assert not within_band(16.5, hint) and not within_band(0, hint)
    rules_only = suggest(hint, "free", 10)
    assert rules_only is not None
    assert (rules_only.weight_kg, rules_only.source) == (14.0, "rules")
    ai = suggest(hint, "free", 10, ai_kg=15.0)
    assert ai is not None and (ai.weight_kg, ai.source) == (15.0, "ai")
    assert ai.basis.endswith("· tuned by AI")
    outside = suggest(hint, "free", 10, ai_kg=20.0)
    assert outside is not None and (outside.weight_kg, outside.source) == (14.0, "rules")


# ---- the prompt and the parse -----------------------------------------------------------------


def _inp(hints=None) -> PlannerInput:
    return PlannerInput(
        available_equipment={Equipment.bodyweight, Equipment.dumbbells},
        minutes=30,
        level=Level.beginner,
        load_hints=hints or {},
    )


def test_prompt_is_v1_without_hints_and_v2_with_them() -> None:
    cands = [e for e in load_catalog().exercises if Equipment.dumbbells in e.equipment][:4]
    plain = build_request(cands, _inp(), 4)
    assert plain.prompt_version == PROMPT_VERSION and plain.load_hints == ()
    assert "load_hints" not in plain.user and "loads" not in plain.schema["properties"]
    hint = LoadHint(rule_kg=9.0, step=1.0, change="up", basis="Last time 8 kg × 10/10 reps")
    rich = build_request(cands, _inp({cands[0].id: hint, "Not_A_Candidate": hint}), 4)
    assert rich.prompt_version == PROMPT_VERSION_LOADS
    assert rich.load_hints == ((cands[0].id, 9.0, 1.0),)  # only candidates' hints are sent
    ctx = json.loads(rich.user)
    expected = {"id": cands[0].id, "rule_kg": 9.0, "step": 1.0, "last": hint.basis}
    assert ctx["load_hints"] == [expected]
    assert "loads" in rich.schema["properties"] and "weight_kg" in rich.system


def _reply(loads, selected=("a",)) -> str:
    return json.dumps({"selected_ids": list(selected), "rationale": "", "loads": loads})


@pytest.mark.parametrize(
    ("text", "kept", "dropped"),
    [
        (_reply([{"exercise_id": "a", "weight_kg": 10}], ("a", "b")), {"a": 10.0}, 0),
        (_reply([{"exercise_id": "a", "weight_kg": 12.5}]), {}, 1),  # outside the band
        (_reply([{"exercise_id": "b", "weight_kg": 9}]), {}, 1),  # hinted but not selected
        (_reply([{"exercise_id": "zzz", "weight_kg": 9}]), {}, 1),  # unknown id
        (_reply([{"exercise_id": "a", "weight_kg": "9"}]), {}, 1),  # not a number
        (_reply("nope"), {}, 0),  # malformed block: ignored, selection unaffected
        ('{"selected_ids":["a"],"rationale":""}', {}, 0),  # no loads at all
    ],
)
def test_parse_loads_keeps_only_in_band_selected_hinted_numbers(text, kept, dropped) -> None:
    hints = {
        "a": LoadHint(rule_kg=9.0, step=1.0, change="up", basis="x"),
        "b": LoadHint(rule_kg=9.0, step=1.0, change="up", basis="x"),
    }
    assert parse_loads(text, ["a"], hints) == (kept, dropped)


# ---- end to end: history → suggestion in the plan and the session ------------------------------


def _complete_with_weights(client: TestClient, loc: int, weight: float, effort: int) -> dict:
    plan = _plan(client, loc)
    s = client.post("/api/sessions", json=_start_body(loc, plan)).json()
    for ex in s["exercises"]:
        if ex["reps"] is not None:
            unit = {"reps": ex["reps"]}
        else:
            unit = {"hold_seconds": ex["hold_seconds"]}
        for n in range(1, ex["sets"] + 1):
            body = {"set_number": n, **unit, "effort": effort}
            if "umbbell" in ex["name"]:
                body["weight_kg"] = weight
            res = client.post(f"/api/sessions/{s['id']}/exercises/{ex['id']}/sets", json=body)
            assert res.status_code == 200, res.text
    assert client.post(f"/api/sessions/{s['id']}/complete").status_code == 200
    return s


def test_plan_and_session_carry_the_suggested_load(client: TestClient) -> None:
    loc = _location(client)  # Home gym: dumbbells, bench, mat (tests.test_sessions)
    done = _complete_with_weights(client, loc, weight=8.0, effort=6)
    lifted = {e["exercise_id"] for e in done["exercises"] if "umbbell" in e["name"]}
    assert lifted, "the test location should plan at least one dumbbell exercise"

    personal = client.post(  # unlike tests.test_sessions._plan, this call may use history
        "/api/workouts/generate", json={"location_id": loc, "minutes": 30, "level": "beginner"}
    ).json()
    plan = personal["plan"]
    seen = {e["exercise_id"]: e for e in plan["exercises"]}
    for eid, ex in seen.items():
        if eid in lifted:
            assert ex["load"]["weight_kg"] == 9.0 and ex["load"]["change"] == "up"
            assert ex["load"]["source"] == "rules"
            assert ex["load"]["basis"].startswith("Last time 8 kg")
        elif gear_for(Equipment(e) for e in ex["equipment"]) is not None:
            assert ex["load"]["change"] == "start" and ex["load"]["weight_kg"] is None
        else:
            assert ex["load"] is None

    # the suggestion travels with the session and comes back on the session response
    body = {
        "location_id": loc,
        "level": "beginner",
        "minutes": plan["minutes_budget"],
        "exercises": [
            {
                "exercise_id": e["exercise_id"],
                "sets": e["sets"],
                "reps": e["reps"],
                "hold_seconds": e["hold_seconds"],
                "reason": e["reason"],
                "load": e["load"],
            }
            for e in plan["exercises"]
        ],
    }
    started = client.post("/api/sessions", json=body)
    assert started.status_code == 201, started.text
    s = started.json()
    for ex in s["exercises"]:
        assert ex["load"] == seen[ex["exercise_id"]]["load"]
    again = client.get(f"/api/sessions/{s['id']}").json()
    assert [e["load"] for e in again["exercises"]] == [e["load"] for e in s["exercises"]]


def test_anonymous_generate_is_refused(gated_client: TestClient) -> None:
    """#72: suggestions come from the caller's own history, so there is no anonymous plan."""
    res = gated_client.post(
        "/api/workouts/generate", json={"location_id": 1, "minutes": 30, "level": "beginner"}
    )
    assert res.status_code == 401


def test_hybrid_mock_tunes_loads_within_the_band(client: TestClient) -> None:
    loc = _location(client)
    _complete_with_weights(client, loc, weight=8.0, effort=5)
    set_provider_override(MockProvider())
    try:
        res = client.post(
            "/api/workouts/generate",
            json={"location_id": loc, "minutes": 30, "level": "beginner", "mode": "hybrid"},
        )
    finally:
        set_provider_override(None, active=False)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["actual_mode"] == "hybrid"
    assert body["ai"]["prompt_version"] == PROMPT_VERSION_LOADS
    tuned = [e for e in body["plan"]["exercises"] if e["load"] and e["load"]["source"] == "ai"]
    assert tuned, "the mock proposes a load for every selected exercise with a hint"
    for e in tuned:
        assert e["load"]["weight_kg"] == 10.0  # rule 9 kg + the mock's one step
        assert e["load"]["basis"].endswith("· tuned by AI")
    assert any("AI load suggestions" in line for line in body["explanation"])
