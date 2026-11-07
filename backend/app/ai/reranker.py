"""Prompt, parsing and id validation for the hybrid planner (docs/planner-rules.md §6).

Guarantees enforced here, independent of the model:
- the prompt carries only feasible candidate ids plus short non-sensitive context;
- the output is parsed strictly; anything that is not the documented JSON shape is
  `malformed_output`;
- every returned id must be one of the candidates (unknown, excluded or infeasible ids are dropped
  and counted); fewer than MIN_EXERCISES valid ids is `invalid_ids`;
- the engine then prescribes and validates exactly as for the rules planner.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable

from app.ai.provider import Provider, ProviderError, SelectionRequest
from app.catalog.schema import CatalogExercise
from app.planner import rules
from app.planner.models import AiInfo, PlannerInput, RerankOutcome

PROMPT_VERSION = "v1"
MAX_RATIONALE = 300
OUTPUT_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "selected_ids": {"type": "array", "items": {"type": "string"}, "maxItems": 10},
        "rationale": {"type": "string"},
    },
    "required": ["selected_ids", "rationale"],
    "additionalProperties": False,
}

SYSTEM_PROMPT = (
    "You order strength exercises for one workout. You receive a list of candidate exercises "
    "that already satisfy every hard rule (equipment, experience level, restrictions). "
    "Pick the best ordered subset for the user's context: cover different movement patterns, "
    "prefer compound movements first, avoid exercises done in recent sessions, and respect the "
    "time budget by choosing fewer exercises when it is short. Return only ids from the "
    "candidate list, most important first. Never invent ids. No medical advice."
)

Reranker = Callable[[list[CatalogExercise], PlannerInput, int], RerankOutcome]


def build_request(candidates: list[CatalogExercise], inp: PlannerInput, n: int) -> SelectionRequest:
    context = {
        "task": f"Select and order up to {n} exercise ids (at least {rules.MIN_EXERCISES}).",
        "goal": "general strength",
        "experience_level": inp.level.value,
        "time_budget_minutes": inp.minutes,
        "available_equipment": sorted(e.value for e in inp.available_equipment),
        "recent_sessions_exercise_ids": [list(s) for s in inp.recent_sessions],
        "candidates": [
            {
                "id": ex.id,
                "name": ex.name,
                "pattern": ex.pattern.value,
                "level": ex.level.value,
                "mechanic": ex.mechanic,
                "equipment": [e.value for e in ex.equipment],
            }
            for ex in candidates
        ],
    }
    return SelectionRequest(
        system=SYSTEM_PROMPT,
        user=json.dumps(context, separators=(",", ":")),
        schema=OUTPUT_SCHEMA,
        candidate_ids=tuple(ex.id for ex in candidates),
    )


def parse_selection(text: str, candidate_ids: set[str]) -> tuple[list[str], list[str], str]:
    """Return (valid ordered ids, dropped ids, rationale). Raises ValueError when malformed."""
    try:
        data = json.loads(text)
    except (TypeError, ValueError) as exc:
        raise ValueError("not JSON") from exc
    if not isinstance(data, dict) or not isinstance(data.get("selected_ids"), list):
        raise ValueError("missing selected_ids list")
    rationale = data.get("rationale", "")
    if not isinstance(rationale, str):
        raise ValueError("rationale must be a string")
    valid: list[str] = []
    dropped: list[str] = []
    for item in data["selected_ids"]:
        if not isinstance(item, str):
            raise ValueError("ids must be strings")
        if item in candidate_ids and item not in valid:
            valid.append(item)
        elif item not in candidate_ids:
            dropped.append(item)
    return valid, dropped, " ".join(rationale.split())[:MAX_RATIONALE]


def make_reranker(provider: Provider | None, unavailable_reason: str = "disabled") -> Reranker:
    """Wrap a provider (or its absence) into the engine's reranker callable."""

    def rerank(candidates: list[CatalogExercise], inp: PlannerInput, n: int) -> RerankOutcome:
        info = AiInfo(
            status="fallback",
            provider=provider.name if provider else None,
            model=provider.model if provider else None,
            prompt_version=PROMPT_VERSION,
        )
        if provider is None:
            info.fallback_reason = unavailable_reason
            return RerankOutcome(ranking_ids=[], info=info)
        request = build_request(candidates, inp, n)
        started = time.perf_counter()
        try:
            text = provider.select(request)
        except ProviderError as exc:
            info.fallback_reason = exc.code
            info.latency_ms = int((time.perf_counter() - started) * 1000)
            return RerankOutcome(ranking_ids=[], info=info)
        info.latency_ms = int((time.perf_counter() - started) * 1000)
        try:
            valid, dropped, rationale = parse_selection(text, set(request.candidate_ids))
        except ValueError:
            info.fallback_reason = "malformed_output"
            return RerankOutcome(ranking_ids=[], info=info)
        info.returned_ids = len(valid) + len(dropped)
        info.dropped_ids = dropped[:10]
        info.rationale = rationale or None
        if len(valid) < rules.MIN_EXERCISES:
            info.fallback_reason = "invalid_ids"
            return RerankOutcome(ranking_ids=[], info=info)
        info.status = "used"
        return RerankOutcome(ranking_ids=valid[:n], info=info)

    return rerank
