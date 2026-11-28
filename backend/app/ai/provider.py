"""Provider adapter. One small interface, three implementations: Claude and OpenAI (live) and a
mock.

The adapter returns the model's raw JSON text; parsing and validation happen in `reranker.py`
so that every failure mode maps to one explicit fallback reason. No retries: a failed call
falls back to the rules planner instead of silently spending more.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Literal, Protocol

log = logging.getLogger("awp.ai")

FailureCode = Literal["no_key", "timeout", "provider_error", "refusal"]


class ProviderError(Exception):
    """A call that produced no usable text. `code` is what the API response reports."""

    def __init__(self, code: FailureCode, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code: FailureCode = code


@dataclass(frozen=True)
class SelectionRequest:
    system: str
    user: str
    schema: dict
    candidate_ids: tuple[str, ...]  # only used by the mock; the live provider reads the text
    max_output_tokens: int = 600
    # (exercise id, rule kg, step) for candidates with a progression hint (#40); empty = v1 prompt
    load_hints: tuple[tuple[str, float, float], ...] = ()
    prompt_version: str = "v1"


class Provider(Protocol):
    name: str
    model: str

    def select(self, request: SelectionRequest) -> str: ...


@dataclass
class MockProvider:
    """Deterministic stand-in for CI, tests and local demos. Demonstrates integration and
    fallback behaviour only — never AI recommendation quality."""

    name: str = "mock"
    model: str = "mock-reverse-order"
    response: str | Exception | None = None  # fixed text or exception to raise; None = scripted
    calls: list[SelectionRequest] = field(default_factory=list)

    def select(self, request: SelectionRequest) -> str:
        self.calls.append(request)
        if isinstance(self.response, Exception):
            raise self.response
        if self.response is not None:
            return self.response
        ids = list(reversed(request.candidate_ids))[:10]
        rationale = "mock provider: candidates in reverse order (integration check, not AI quality)"
        text = '{"selected_ids": ' + _json_list(ids) + f', "rationale": "{rationale}"'
        if request.load_hints:  # one step above the rule, always inside the band (#40)
            import json

            loads = [
                {"exercise_id": eid, "weight_kg": round(rule + step, 1)}
                for eid, rule, step in request.load_hints
                if eid in ids
            ]
            text += ', "loads": ' + json.dumps(loads)
        return text + "}"


def _json_list(items: list[str]) -> str:
    import json

    return json.dumps(items)


def _usage_of(response: object) -> dict | None:
    """Input/output token counts as the SDK reports them (None when absent). Evaluation only."""
    usage = getattr(response, "usage", None)
    if usage is None:
        return None
    return {
        "input_tokens": getattr(usage, "input_tokens", None),
        "output_tokens": getattr(usage, "output_tokens", None),
    }


class ClaudeProvider:
    """Claude Messages API via the official SDK, structured JSON output, bounded timeout.

    The key is read once from settings and only ever handed to the SDK client; it is never
    logged, stored on the response, or echoed in an error message.
    """

    name = "claude"

    def __init__(
        self,
        api_key: str,
        model: str,
        timeout_seconds: float,
        client: object | None = None,
    ) -> None:
        import anthropic

        self.model = model
        self.last_usage: dict | None = None  # tokens of the last call, for the evaluation
        self._client = client or anthropic.Anthropic(
            api_key=api_key, timeout=timeout_seconds, max_retries=0
        )

    def select(self, request: SelectionRequest) -> str:
        import anthropic

        try:
            response = self._client.messages.create(  # type: ignore[attr-defined]
                model=self.model,
                max_tokens=request.max_output_tokens,
                system=request.system,
                messages=[{"role": "user", "content": request.user}],
                output_config={
                    "effort": "low",  # a short ordering task; keeps latency and cost small
                    "format": {"type": "json_schema", "schema": request.schema},
                },
            )
        except anthropic.APITimeoutError as exc:
            log.warning("ai provider timeout")
            raise ProviderError("timeout") from exc
        except anthropic.APIStatusError as exc:
            log.warning("ai provider http error status=%s", exc.status_code)
            raise ProviderError("provider_error", f"http {exc.status_code}") from exc
        except anthropic.APIConnectionError as exc:
            log.warning("ai provider connection error")
            raise ProviderError("provider_error", "connection") from exc
        self.last_usage = _usage_of(response)
        if getattr(response, "stop_reason", None) == "refusal":
            raise ProviderError("refusal")
        text = next((b.text for b in response.content if getattr(b, "type", "") == "text"), "")
        if not text:
            raise ProviderError("provider_error", "empty response")
        return text


# The Responses API counts reasoning tokens against max_output_tokens; the reranker's budget is
# sized for the JSON answer alone, so the OpenAI call gets fixed headroom for low-effort reasoning.
OPENAI_REASONING_HEADROOM = 1000


def strict_schema(schema: dict) -> dict:
    """Copy of a JSON schema that satisfies OpenAI strict mode: every property listed in
    `required` and optional properties made nullable. Nothing else changes, so the answer still
    fits the reranker's parser (a null `loads` block is read as "no loads")."""
    import copy

    def walk(node: object) -> None:
        if isinstance(node, dict):
            if node.get("type") == "object" and isinstance(node.get("properties"), dict):
                required = list(node.get("required", []))
                for key, prop in node["properties"].items():
                    if key not in required:
                        required.append(key)
                        if isinstance(prop, dict) and isinstance(prop.get("type"), str):
                            prop["type"] = [prop["type"], "null"]
                node["required"] = required
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    out = copy.deepcopy(schema)
    walk(out)
    return out


class OpenAIProvider:
    """OpenAI Responses API via the official SDK, structured JSON output, bounded timeout.

    Same contract as `ClaudeProvider`: the key is read once from settings and only ever handed to
    the SDK client; one call, no retries; timeout, HTTP and connection failures map to
    `ProviderError` codes so the reranker's fallback path is identical for both providers.
    """

    name = "openai"

    def __init__(
        self,
        api_key: str,
        model: str,
        timeout_seconds: float,
        client: object | None = None,
    ) -> None:
        import openai

        self.model = model
        self.last_usage: dict | None = None  # tokens of the last call, for the evaluation
        self._client = client or openai.OpenAI(
            api_key=api_key, timeout=timeout_seconds, max_retries=0
        )

    def select(self, request: SelectionRequest) -> str:
        import openai

        try:
            response = self._client.responses.create(  # type: ignore[attr-defined]
                model=self.model,
                instructions=request.system,
                input=request.user,
                max_output_tokens=request.max_output_tokens + OPENAI_REASONING_HEADROOM,
                reasoning={"effort": "low"},  # a short ordering task; keeps latency and cost small
                text={
                    "format": {
                        "type": "json_schema",
                        "name": "exercise_selection",
                        "schema": strict_schema(request.schema),
                        "strict": True,
                    }
                },
                store=False,
            )
        except openai.APITimeoutError as exc:
            log.warning("ai provider timeout")
            raise ProviderError("timeout") from exc
        except openai.APIStatusError as exc:
            log.warning("ai provider http error status=%s", exc.status_code)
            raise ProviderError("provider_error", f"http {exc.status_code}") from exc
        except openai.APIConnectionError as exc:
            log.warning("ai provider connection error")
            raise ProviderError("provider_error", "connection") from exc
        self.last_usage = _usage_of(response)
        text = ""
        for item in getattr(response, "output", None) or []:
            if getattr(item, "type", "") != "message":
                continue
            for part in getattr(item, "content", None) or []:
                kind = getattr(part, "type", "")
                if kind == "refusal":
                    raise ProviderError("refusal")
                if kind == "output_text":
                    text += part.text
        if getattr(response, "status", "completed") == "incomplete":
            log.warning("ai provider response incomplete")
        if not text:
            raise ProviderError("provider_error", "empty response")
        return text
