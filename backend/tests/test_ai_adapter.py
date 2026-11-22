"""Issue #4: provider adapter, prompt content, strict parsing and id validation (no live calls)."""

import json

import httpx2
import pytest

from app.ai.provider import ClaudeProvider, MockProvider, ProviderError, SelectionRequest
from app.ai.reranker import (
    PROMPT_VERSION,
    build_request,
    make_reranker,
    parse_selection,
)
from app.catalog.loader import load_catalog
from app.catalog.schema import Equipment, Level
from app.planner import rules
from app.planner.engine import filter_catalog
from app.planner.models import PlannerInput

CATALOG = load_catalog()
ALL = {Equipment.bodyweight, Equipment.dumbbells, Equipment.bench, Equipment.mat}


def _candidates(**kw):
    base = dict(available_equipment=ALL, minutes=30, level=Level.intermediate)
    base.update(kw)
    inp = PlannerInput(**base)
    return filter_catalog(CATALOG, inp).main, inp


# ---- prompt -------------------------------------------------------------------------------


def test_prompt_contains_only_feasible_ids_and_non_sensitive_context() -> None:
    excluded = {"Pushups"}
    cands, inp = _candidates(excluded_exercise_ids=excluded, recent_sessions=[["Plank"]])
    req = build_request(cands, inp, rules.MAX_EXERCISES)
    ctx = json.loads(req.user)
    assert {c["id"] for c in ctx["candidates"]} == {c.id for c in cands}
    assert '"Pushups"' not in req.user  # excluded id never reaches the model (#46: as an id)
    assert ctx["recent_sessions_exercise_ids"] == [["Plank"]]
    assert ctx["experience_level"] == "intermediate" and ctx["time_budget_minutes"] == 30
    assert set(ctx) == {
        "task",
        "goal",
        "experience_level",
        "time_budget_minutes",
        "available_equipment",
        "recent_sessions_exercise_ids",
        "candidates",
    }
    assert req.schema["additionalProperties"] is False
    assert "medical" in req.system.lower()


# ---- parsing ------------------------------------------------------------------------------


def test_parse_keeps_order_drops_unknown_and_duplicates() -> None:
    valid, dropped, why = parse_selection(
        '{"selected_ids": ["b", "zzz", "a", "b", "c"], "rationale": "  short   note  "}',
        {"a", "b", "c"},
    )
    assert valid == ["b", "a", "c"] and dropped == ["zzz"] and why == "short note"


@pytest.mark.parametrize(
    "text",
    [
        "",
        "not json",
        "[]",
        '{"rationale": "x"}',
        '{"selected_ids": "a", "rationale": "x"}',
        '{"selected_ids": [1, 2], "rationale": "x"}',
        '{"selected_ids": ["a"], "rationale": 5}',
    ],
)
def test_parse_rejects_malformed(text: str) -> None:
    with pytest.raises(ValueError):
        parse_selection(text, {"a"})


def test_rationale_is_truncated() -> None:
    _, _, why = parse_selection(json.dumps({"selected_ids": ["a"], "rationale": "x" * 1000}), {"a"})
    assert len(why) == 300


# ---- reranker outcomes ---------------------------------------------------------------------


def test_reranker_used_with_valid_ids() -> None:
    cands, inp = _candidates()
    ids = [c.id for c in cands]
    provider = MockProvider(response=json.dumps({"selected_ids": ids[:4], "rationale": "because"}))
    out = make_reranker(provider)(cands, inp, rules.MAX_EXERCISES)
    assert out.info.status == "used" and out.ranking_ids == ids[:4]
    assert out.info.provider == "mock" and out.info.prompt_version == PROMPT_VERSION
    assert out.info.returned_ids == 4 and out.info.dropped_ids == []
    assert out.info.rationale == "because" and out.info.latency_ms is not None


def test_reranker_drops_invalid_ids_and_falls_back_when_too_few() -> None:
    cands, inp = _candidates(excluded_exercise_ids={"Pushups"})
    ids = [c.id for c in cands]
    bad = [
        "Pushups",
        "Not_A_Real_Exercise",
        "Bench_Press_Powerlifting",
    ]  # excluded / unknown / infeasible
    provider = MockProvider(response=json.dumps({"selected_ids": bad + ids[:3], "rationale": ""}))
    out = make_reranker(provider)(cands, inp, rules.MAX_EXERCISES)
    assert out.info.status == "used" and out.ranking_ids == ids[:3]
    assert set(out.info.dropped_ids) == set(bad)
    assert not set(bad) & set(out.ranking_ids)

    provider = MockProvider(response=json.dumps({"selected_ids": bad + ids[:2], "rationale": ""}))
    out = make_reranker(provider)(cands, inp, rules.MAX_EXERCISES)
    assert out.info.status == "fallback" and out.info.fallback_reason == "invalid_ids"
    assert out.ranking_ids == []


@pytest.mark.parametrize(
    "response, reason",
    [
        ("{not json", "malformed_output"),
        ('{"selected_ids": "oops", "rationale": ""}', "malformed_output"),
        (ProviderError("timeout"), "timeout"),
        (ProviderError("provider_error", "http 500"), "provider_error"),
        (ProviderError("refusal"), "refusal"),
    ],
)
def test_reranker_fallback_reasons(response, reason: str) -> None:
    cands, inp = _candidates()
    out = make_reranker(MockProvider(response=response))(cands, inp, rules.MAX_EXERCISES)
    assert out.info.status == "fallback" and out.info.fallback_reason == reason
    assert out.ranking_ids == []


def test_reranker_without_provider_reports_reason() -> None:
    cands, inp = _candidates()
    out = make_reranker(None, unavailable_reason="no_key")(cands, inp, rules.MAX_EXERCISES)
    assert out.info.status == "fallback" and out.info.fallback_reason == "no_key"
    assert out.info.provider is None and out.info.model is None


def test_scripted_mock_is_deterministic_and_valid() -> None:
    cands, inp = _candidates()
    a = make_reranker(MockProvider())(cands, inp, rules.MAX_EXERCISES)
    b = make_reranker(MockProvider())(cands, inp, rules.MAX_EXERCISES)
    assert a.info.status == "used" and a.ranking_ids == b.ranking_ids
    assert set(a.ranking_ids) <= {c.id for c in cands}


# ---- Claude provider error mapping (fake SDK client; no network) ----------------------------


class _FakeMessages:
    def __init__(self, behaviour):
        self.behaviour = behaviour
        self.kwargs = None

    def create(self, **kwargs):
        self.kwargs = kwargs
        if isinstance(self.behaviour, Exception):
            raise self.behaviour
        return self.behaviour


class _FakeClient:
    def __init__(self, behaviour):
        self.messages = _FakeMessages(behaviour)


class _Block:
    def __init__(self, type_, text=""):
        self.type, self.text = type_, text


class _Response:
    def __init__(self, blocks, stop_reason="end_turn"):
        self.content, self.stop_reason = blocks, stop_reason


REQ = SelectionRequest(system="s", user="u", schema={"type": "object"}, candidate_ids=("a",))
_HTTP_REQ = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")


def _provider(behaviour) -> ClaudeProvider:
    return ClaudeProvider(
        api_key="test-key-not-real",
        model="test-model",
        timeout_seconds=5,
        client=_FakeClient(behaviour),
    )


def test_claude_provider_returns_text_and_sends_schema() -> None:
    p = _provider(_Response([_Block("thinking"), _Block("text", '{"selected_ids": ["a"]}')]))
    assert p.select(REQ) == '{"selected_ids": ["a"]}'
    sent = p._client.messages.kwargs
    assert sent["model"] == "test-model" and sent["system"] == "s"
    assert sent["output_config"]["format"] == {"type": "json_schema", "schema": {"type": "object"}}
    assert sent["messages"] == [{"role": "user", "content": "u"}]


@pytest.mark.parametrize(
    "behaviour, code",
    [
        (_Response([], stop_reason="refusal"), "refusal"),
        (_Response([_Block("thinking")]), "provider_error"),
    ],
)
def test_claude_provider_refusal_and_empty(behaviour, code: str) -> None:
    with pytest.raises(ProviderError) as exc:
        _provider(behaviour).select(REQ)
    assert exc.value.code == code


def test_claude_provider_maps_sdk_errors() -> None:
    import anthropic

    cases = [
        (anthropic.APITimeoutError(request=_HTTP_REQ), "timeout"),
        (
            anthropic.APIStatusError(
                "boom", response=httpx2.Response(500, request=_HTTP_REQ), body=None
            ),
            "provider_error",
        ),
        (anthropic.APIConnectionError(request=_HTTP_REQ), "provider_error"),
    ]
    for err, code in cases:
        with pytest.raises(ProviderError) as exc:
            _provider(err).select(REQ)
        assert exc.value.code == code
