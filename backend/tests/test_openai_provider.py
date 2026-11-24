"""Issue #66: OpenAI provider for hybrid reranking — same guarantees as the Claude provider.

Fake SDK client throughout; nothing here reaches the network.
"""

import json
from collections.abc import Iterator

import httpx2
import pytest
from fastapi.testclient import TestClient

from app.ai import factory
from app.ai.provider import (
    OPENAI_REASONING_HEADROOM,
    ClaudeProvider,
    MockProvider,
    OpenAIProvider,
    ProviderError,
    SelectionRequest,
    strict_schema,
)
from app.ai.reranker import OUTPUT_SCHEMA, OUTPUT_SCHEMA_LOADS, make_reranker
from app.catalog.loader import load_catalog
from app.catalog.schema import Equipment, Level
from app.config import Settings
from app.planner import rules
from app.planner.engine import filter_catalog
from app.planner.models import PlannerInput

CATALOG = load_catalog()
ALL = {Equipment.bodyweight, Equipment.dumbbells, Equipment.bench, Equipment.mat}


@pytest.fixture(autouse=True)
def _clear_override() -> Iterator[None]:
    yield
    factory.set_provider_override(None, active=False)


# ---- fake SDK objects ---------------------------------------------------------------------


class _FakeResponses:
    def __init__(self, behaviour):
        self.behaviour = behaviour
        self.kwargs = None
        self.calls = 0

    def create(self, **kwargs):
        self.calls += 1
        self.kwargs = kwargs
        if isinstance(self.behaviour, Exception):
            raise self.behaviour
        return self.behaviour


class _FakeClient:
    def __init__(self, behaviour):
        self.responses = _FakeResponses(behaviour)


class _Part:
    def __init__(self, type_, text="", refusal=""):
        self.type, self.text, self.refusal = type_, text, refusal


class _Item:
    def __init__(self, type_, content=()):
        self.type, self.content = type_, list(content)


class _Response:
    def __init__(self, output, status="completed"):
        self.output, self.status = output, status


def _message(text: str) -> _Item:
    return _Item("message", [_Part("output_text", text)])


REQ = SelectionRequest(system="s", user="u", schema=OUTPUT_SCHEMA, candidate_ids=("a",))
_HTTP_REQ = httpx2.Request("POST", "https://api.openai.com/v1/responses")


def _provider(behaviour) -> OpenAIProvider:
    return OpenAIProvider(
        api_key="test-key-not-real",
        model="test-model",
        timeout_seconds=5,
        client=_FakeClient(behaviour),
    )


def _candidates(**kw):
    base = dict(available_equipment=ALL, minutes=30, level=Level.intermediate)
    base.update(kw)
    inp = PlannerInput(**base)
    return filter_catalog(CATALOG, inp).main, inp


# ---- strict schema ------------------------------------------------------------------------


def test_strict_schema_requires_every_property_and_makes_optional_ones_nullable() -> None:
    strict = strict_schema(OUTPUT_SCHEMA_LOADS)
    assert set(strict["required"]) == {"selected_ids", "rationale", "loads"}
    assert strict["properties"]["loads"]["type"] == ["array", "null"]
    assert strict["properties"]["selected_ids"]["type"] == "array"  # already required: untouched
    item = strict["properties"]["loads"]["items"]
    assert set(item["required"]) == {"exercise_id", "weight_kg"}
    assert strict["additionalProperties"] is False and item["additionalProperties"] is False
    assert OUTPUT_SCHEMA_LOADS["required"] == ["selected_ids", "rationale"]  # input not mutated
    assert strict_schema(OUTPUT_SCHEMA) == OUTPUT_SCHEMA


# ---- provider call shape and success -----------------------------------------------------


def test_openai_provider_returns_text_and_sends_strict_schema() -> None:
    reasoning = _Item("reasoning")
    p = _provider(_Response([reasoning, _message('{"selected_ids": ["a"], "rationale": ""}')]))
    assert p.select(REQ) == '{"selected_ids": ["a"], "rationale": ""}'
    sent = p._client.responses.kwargs
    assert sent["model"] == "test-model" and sent["instructions"] == "s" and sent["input"] == "u"
    fmt = sent["text"]["format"]
    assert fmt["type"] == "json_schema" and fmt["strict"] is True and fmt["name"]
    assert fmt["schema"] == strict_schema(OUTPUT_SCHEMA)
    assert sent["reasoning"] == {"effort": "low"} and sent["store"] is False
    assert sent["max_output_tokens"] == REQ.max_output_tokens + OPENAI_REASONING_HEADROOM
    assert p._client.responses.calls == 1  # one call, no retries in the adapter
    assert p.name == "openai" and p.model == "test-model"


def test_openai_provider_concatenates_text_parts() -> None:
    item = _Item("message", [_Part("output_text", '{"a":'), _Part("output_text", " 1}")])
    assert _provider(_Response([item])).select(REQ) == '{"a": 1}'


@pytest.mark.parametrize(
    "behaviour, code",
    [
        (_Response([_Item("message", [_Part("refusal", refusal="no")])]), "refusal"),
        (_Response([_Item("reasoning")]), "provider_error"),
        (_Response([]), "provider_error"),
        (_Response([_message("")], status="incomplete"), "provider_error"),
    ],
)
def test_openai_provider_refusal_and_empty(behaviour, code: str) -> None:
    with pytest.raises(ProviderError) as exc:
        _provider(behaviour).select(REQ)
    assert exc.value.code == code


def test_openai_provider_maps_sdk_errors() -> None:
    import openai

    cases = [
        (openai.APITimeoutError(request=_HTTP_REQ), "timeout"),
        (
            openai.APIStatusError(
                "boom", response=httpx2.Response(500, request=_HTTP_REQ), body=None
            ),
            "provider_error",
        ),
        (openai.APIConnectionError(request=_HTTP_REQ), "provider_error"),
    ]
    for err, code in cases:
        with pytest.raises(ProviderError) as exc:
            _provider(err).select(REQ)
        assert exc.value.code == code


def test_openai_client_is_built_with_timeout_and_no_retries() -> None:
    p = OpenAIProvider(api_key="test-key-not-real", model="m", timeout_seconds=7)
    assert p._client.max_retries == 0
    assert p._client.timeout == 7


# ---- through the reranker: fallback reasons and the ai block --------------------------------


def test_reranker_with_openai_provider_uses_valid_ids_and_records_provider() -> None:
    cands, inp = _candidates()
    ids = [c.id for c in cands]
    text = json.dumps({"selected_ids": ids[:4] + ["Not_Real"], "rationale": "ok"})
    out = make_reranker(_provider(_Response([_message(text)])))(cands, inp, rules.MAX_EXERCISES)
    assert out.info.status == "used" and out.ranking_ids == ids[:4]
    assert out.info.provider == "openai" and out.info.model == "test-model"
    assert out.info.dropped_ids == ["Not_Real"] and out.info.returned_ids == 5


@pytest.mark.parametrize(
    "behaviour, reason",
    [
        (_Response([_message("{not json")]), "malformed_output"),
        (
            _Response([_message('{"selected_ids": ["x", "y", "z"], "rationale": ""}')]),
            "invalid_ids",
        ),
        (_Response([_Item("message", [_Part("refusal", refusal="no")])]), "refusal"),
        (_Response([]), "provider_error"),
    ],
)
def test_reranker_with_openai_provider_falls_back(behaviour, reason: str) -> None:
    cands, inp = _candidates()
    out = make_reranker(_provider(behaviour))(cands, inp, rules.MAX_EXERCISES)
    assert out.info.status == "fallback" and out.info.fallback_reason == reason
    assert out.ranking_ids == [] and out.info.provider == "openai"


def test_reranker_with_openai_timeout_falls_back() -> None:
    import openai

    cands, inp = _candidates()
    out = make_reranker(_provider(openai.APITimeoutError(request=_HTTP_REQ)))(
        cands, inp, rules.MAX_EXERCISES
    )
    assert out.info.status == "fallback" and out.info.fallback_reason == "timeout"


# ---- factory selection ----------------------------------------------------------------------


def _settings(**kw) -> Settings:
    base = dict(_env_file=None)
    base.update(kw)
    return Settings(**base)


def test_factory_selects_openai_provider() -> None:
    s = _settings(ai_provider="openai", ai_api_key="test-key-not-real", ai_model="gpt-test")
    provider, reason = factory.provider_from_settings(s)
    assert isinstance(provider, OpenAIProvider) and reason == ""
    assert provider.name == "openai" and provider.model == "gpt-test"
    assert provider._client.max_retries == 0 and provider._client.timeout == s.ai_timeout_seconds


def test_factory_selects_claude_mock_none_and_no_key() -> None:
    claude, _ = factory.provider_from_settings(_settings(ai_api_key="test-key-not-real"))
    assert isinstance(claude, ClaudeProvider)
    mock, _ = factory.provider_from_settings(_settings(ai_provider="mock"))
    assert isinstance(mock, MockProvider)
    assert factory.provider_from_settings(_settings(ai_provider="none")) == (None, "disabled")
    assert factory.provider_from_settings(_settings(ai_provider="openai")) == (None, "no_key")


def test_live_provider_rejects_non_live_settings_and_warns_on_model_mismatch(caplog) -> None:
    with pytest.raises(ValueError):
        factory.live_provider_from_settings(_settings(ai_provider="mock"))
    with pytest.raises(ValueError, match="no_key"):
        factory.live_provider_from_settings(_settings(ai_provider="openai"))
    with caplog.at_level("WARNING", logger="awp.ai"):
        factory.live_provider_from_settings(
            _settings(ai_provider="openai", ai_api_key="test-key-not-real")  # Claude model default
        )
    assert "looks like a claude model" in caplog.text
    assert "test-key-not-real" not in caplog.text


def test_settings_reject_unknown_provider() -> None:
    with pytest.raises(ValueError):
        _settings(ai_provider="gemini")


def test_openai_no_key_reranker_reports_no_key() -> None:
    cands, inp = _candidates()
    out = factory.reranker_from_settings(_settings(ai_provider="openai"))(
        cands, inp, rules.MAX_EXERCISES
    )
    assert out.info.status == "fallback" and out.info.fallback_reason == "no_key"


# ---- through the API: the ai block --------------------------------------------------------


def test_hybrid_response_records_openai_provider_and_model(client: TestClient) -> None:
    loc = client.post(
        "/api/locations", json={"name": "Gym", "equipment": ["dumbbells", "bench", "mat"]}
    ).json()["id"]
    inp = PlannerInput(available_equipment=ALL, minutes=30, level=Level.intermediate)
    ids = [e.id for e in filter_catalog(CATALOG, inp).main]
    text = json.dumps({"selected_ids": ids[-5:], "rationale": "variety"})
    factory.set_provider_override(_provider(_Response([_message(text)])))
    res = client.post(
        "/api/workouts/generate",
        json={"location_id": loc, "minutes": 30, "level": "intermediate", "mode": "hybrid"},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["actual_mode"] == "hybrid"
    assert body["ai"]["provider"] == "openai" and body["ai"]["model"] == "test-model"
    assert body["ai"]["status"] == "used" and body["ai"]["rationale"] == "variety"
    assert "test-key-not-real" not in res.text
