"""Issue #4: hybrid mode through the API — AI order is validated by the same rules; every
failure mode falls back to the rules planner with `actual_mode` reported; no secret leaks."""

import json
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.ai import factory
from app.ai.provider import MockProvider, ProviderError
from app.catalog.loader import load_catalog
from app.catalog.schema import Equipment, Level
from app.planner import rules
from app.planner.engine import filter_catalog
from app.planner.models import PlannerInput
from app.planner.validator import validate_plan

CATALOG = load_catalog()
BY_ID = CATALOG.by_id()


@pytest.fixture(autouse=True)
def _clear_override() -> Iterator[None]:
    yield
    factory.set_provider_override(None, active=False)


def _loc(client: TestClient, equipment: list[str]) -> int:
    return client.post("/api/locations", json={"name": "Gym", "equipment": equipment}).json()["id"]


def _feasible(level: str, equipment: set[Equipment], **kw) -> list[str]:
    inp = PlannerInput(available_equipment=equipment, minutes=30, level=Level(level), **kw)
    return [e.id for e in filter_catalog(CATALOG, inp).main]


FULL = {Equipment.bodyweight, Equipment.dumbbells, Equipment.bench, Equipment.mat}


def _hybrid(client: TestClient, loc: int, **extra) -> dict:
    body = {"location_id": loc, "minutes": 30, "level": "intermediate", "mode": "hybrid"}
    body.update(extra)
    res = client.post("/api/workouts/generate", json=body)
    assert res.status_code == 200, res.text
    return res.json()


def test_valid_ai_selection_is_used_and_rule_compliant(client: TestClient) -> None:
    loc = _loc(client, ["dumbbells", "bench", "mat"])
    ids = _feasible("intermediate", FULL)
    picked = ids[-5:]  # a different order than the rules planner would choose
    factory.set_provider_override(
        MockProvider(response=json.dumps({"selected_ids": picked, "rationale": "variety"}))
    )
    body = _hybrid(client, loc)
    assert body["requested_mode"] == "hybrid" and body["actual_mode"] == "hybrid"
    assert body["status"] == "plan" and body["validator"]["passed"]
    plan_ids = [e["exercise_id"] for e in body["plan"]["exercises"]]
    assert plan_ids == picked[: len(plan_ids)]  # AI order kept, possibly trimmed to fit the budget
    assert all("AI reranker choice" in e["reason"] for e in body["plan"]["exercises"])
    ai = body["ai"]
    assert ai["status"] == "used" and ai["provider"] == "mock" and ai["prompt_version"] == "v1"
    assert ai["rationale"] == "variety" and ai["fallback_reason"] is None
    assert any("Model rationale" in line for line in body["explanation"])
    # independent re-validation with the same inputs the API used
    from app.planner.models import Plan

    again = validate_plan(
        Plan.model_validate(body["plan"]),
        CATALOG,
        available_equipment=FULL,
        level=Level.intermediate,
        excluded_exercise_ids=set(),
        excluded_tags=set(),
        minutes=30,
    )
    assert again.passed, again.violations


def test_unknown_excluded_and_infeasible_ids_never_appear(client: TestClient) -> None:
    loc = _loc(client, ["mat"])  # bodyweight + mat only, beginner
    ids = _feasible("beginner", {Equipment.bodyweight, Equipment.mat})
    excluded = ids[0]
    bad = [
        "Not_A_Real_Exercise",  # unknown
        excluded,  # explicitly excluded
        "Dumbbell_Bench_Press",  # infeasible: needs dumbbells + bench
        "Barbell_Deadlift",  # not in catalog at all
    ]
    good = [i for i in ids if i != excluded][:3]
    factory.set_provider_override(
        MockProvider(response=json.dumps({"selected_ids": bad + good, "rationale": ""}))
    )
    body = _hybrid(client, loc, level="beginner", excluded_exercise_ids=[excluded])
    assert body["actual_mode"] == "hybrid"
    plan_ids = {e["exercise_id"] for e in body["plan"]["exercises"]}
    assert not plan_ids & set(bad) and plan_ids <= set(good)
    assert set(body["ai"]["dropped_ids"]) == set(bad)
    assert body["validator"]["passed"]


@pytest.mark.parametrize(
    "response, reason",
    [
        ("<html>not json</html>", "malformed_output"),
        (
            json.dumps({"selected_ids": ["Nope_1", "Nope_2", "Nope_3"], "rationale": ""}),
            "invalid_ids",
        ),
        (ProviderError("timeout"), "timeout"),
        (ProviderError("provider_error", "http 503"), "provider_error"),
        (ProviderError("refusal"), "refusal"),
    ],
)
def test_each_failure_falls_back_to_validated_rules(client: TestClient, response, reason) -> None:
    loc = _loc(client, ["dumbbells", "bench", "mat"])
    factory.set_provider_override(MockProvider(response=response))
    body = _hybrid(client, loc)
    assert body["requested_mode"] == "hybrid" and body["actual_mode"] == "rules_fallback"
    assert body["ai"]["status"] == "fallback" and body["ai"]["fallback_reason"] == reason
    assert body["status"] == "plan" and body["validator"]["passed"]
    assert any("rules planner instead" in line for line in body["explanation"])
    # identical to a plain rules call
    rules_only = client.post(
        "/api/workouts/generate",
        json={"location_id": loc, "minutes": 30, "level": "intermediate", "mode": "rules"},
    ).json()
    assert body["plan"]["exercises"] == rules_only["plan"]["exercises"]


def test_ai_order_that_cannot_fit_the_budget_falls_back(client: TestClient) -> None:
    loc = _loc(client, ["dumbbells", "bench", "mat"])
    ids = _feasible("intermediate", FULL)
    factory.set_provider_override(
        MockProvider(response=json.dumps({"selected_ids": ids[:5], "rationale": ""}))
    )
    # 20 minutes: 3 exercises x 2 sets may still fit; 10 minutes never fits anything
    body = _hybrid(client, loc, minutes=10)
    assert body["status"] == "no_plan" and body["actual_mode"] == "rules_fallback"
    assert body["ai"]["status"] == "fallback"
    assert body["ai"]["fallback_reason"] == "validation_failed"
    assert body["no_plan"]["reason_code"] == "time_budget_too_small"


def test_no_key_and_disabled_provider(tmp_path, monkeypatch) -> None:
    from tests.conftest import make_client

    monkeypatch.setenv("AWP_AI_PROVIDER", "claude")
    monkeypatch.delenv("AWP_AI_API_KEY", raising=False)
    with make_client(tmp_path / "a.db", monkeypatch, authed=True) as c:
        loc = _loc(c, ["dumbbells"])
        body = _hybrid(c, loc)
        assert body["actual_mode"] == "rules_fallback"
        assert body["ai"]["fallback_reason"] == "no_key" and body["ai"]["provider"] is None

    monkeypatch.setenv("AWP_AI_PROVIDER", "none")
    with make_client(tmp_path / "b.db", monkeypatch, authed=True) as c:
        loc = _loc(c, ["dumbbells"])
        body = _hybrid(c, loc)
        assert body["actual_mode"] == "rules_fallback"
        assert body["ai"]["fallback_reason"] == "disabled"

    monkeypatch.setenv("AWP_AI_PROVIDER", "mock")
    with make_client(tmp_path / "c.db", monkeypatch, authed=True) as c:
        loc = _loc(c, ["dumbbells", "bench", "mat"])
        body = _hybrid(c, loc)
        assert body["actual_mode"] == "hybrid" and body["ai"]["provider"] == "mock"
        assert body["validator"]["passed"]
    from app import db

    db.reset_engine_for_tests()


def test_secret_never_appears_in_responses_or_logs(tmp_path, monkeypatch, caplog) -> None:
    from tests.conftest import make_client

    secret = "test-ai-key-value-not-real-7781"
    monkeypatch.setenv("AWP_AI_PROVIDER", "claude")
    monkeypatch.setenv("AWP_AI_API_KEY", secret)
    # a failing provider that never reaches the network
    factory.set_provider_override(MockProvider(response=ProviderError("provider_error", "x")))
    with make_client(tmp_path / "s.db", monkeypatch, authed=True) as c:
        loc = _loc(c, ["dumbbells"])
        res = c.post(
            "/api/workouts/generate",
            json={"location_id": loc, "minutes": 30, "level": "beginner", "mode": "hybrid"},
        )
        assert secret not in res.text
        assert secret not in c.get("/api/health").text
        assert secret not in c.get("/api/exercises").text
    assert secret not in caplog.text
    from app import db

    db.reset_engine_for_tests()


def test_rules_mode_never_calls_the_provider(client: TestClient) -> None:
    provider = MockProvider()
    factory.set_provider_override(provider)
    loc = _loc(client, ["dumbbells"])
    body = client.post(
        "/api/workouts/generate", json={"location_id": loc, "minutes": 30, "level": "beginner"}
    ).json()
    assert body["actual_mode"] == "rules" and body["ai"]["status"] == "not_requested"
    assert provider.calls == []


def test_sessions_accept_fallback_mode(client: TestClient) -> None:
    loc = _loc(client, ["dumbbells"])
    body = _hybrid(client, loc, level="beginner")  # no key → rules_fallback
    res = client.post(
        "/api/sessions",
        json={
            "location_id": loc,
            "level": "beginner",
            "minutes": 30,
            "requested_mode": body["requested_mode"],
            "actual_mode": body["actual_mode"],
            "exercises": [
                {
                    "exercise_id": e["exercise_id"],
                    "sets": e["sets"],
                    "reps": e["reps"],
                    "hold_seconds": e["hold_seconds"],
                }
                for e in body["plan"]["exercises"]
            ],
        },
    )
    assert res.status_code == 201, res.text
    assert res.json()["actual_mode"] == "rules_fallback"
    assert rules.MIN_EXERCISES <= len(res.json()["exercises"])
