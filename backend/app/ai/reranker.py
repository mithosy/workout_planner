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
from app.planner.progression import LoadHint, within_band

PROMPT_VERSION = "v1"
PROMPT_VERSION_LOADS = "v2"  # the v1 prompt plus load hints and the optional `loads` output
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
OUTPUT_SCHEMA_LOADS: dict = {
    **OUTPUT_SCHEMA,
    "properties": {
        **OUTPUT_SCHEMA["properties"],
        "loads": {
            "type": "array",
            "maxItems": 10,
            "items": {
                "type": "object",
                "properties": {
                    "exercise_id": {"type": "string"},
                    "weight_kg": {"type": "number"},
                },
                "required": ["exercise_id", "weight_kg"],
                "additionalProperties": False,
            },
        },
    },
}
LOADS_PROMPT = (
    " Some candidates carry load_hints: the rule's suggested working weight (rule_kg), the step it "
    "moves in, and the user's last performance. For selected exercises with a hint you may also "
    "return loads: a weight_kg within one step of rule_kg, never outside that band, based on the "
    "last performance. Omit loads for exercises without a hint."
)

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
    hints = {ex.id: inp.load_hints[ex.id] for ex in candidates if ex.id in inp.load_hints}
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
    if hints:
        context["load_hints"] = [
            {"id": eid, "rule_kg": h.rule_kg, "step": h.step, "last": h.basis}
            for eid, h in hints.items()
        ]
    return SelectionRequest(
        system=SYSTEM_PROMPT + (LOADS_PROMPT if hints else ""),
        user=json.dumps(context, separators=(",", ":")),
        schema=OUTPUT_SCHEMA_LOADS if hints else OUTPUT_SCHEMA,
        candidate_ids=tuple(ex.id for ex in candidates),
        load_hints=tuple((eid, h.rule_kg, h.step) for eid, h in hints.items()),
        prompt_version=PROMPT_VERSION_LOADS if hints else PROMPT_VERSION,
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


def parse_loads(
    text: str, valid_ids: list[str], hints: dict[str, LoadHint]
) -> tuple[dict[str, float], int]:
    """(kept loads, dropped count). Never raises: a bad `loads` block only loses the loads."""
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return {}, 0
    items = data.get("loads") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return {}, 0
    kept: dict[str, float] = {}
    dropped = 0
    for item in items:
        eid = item.get("exercise_id") if isinstance(item, dict) else None
        kg = item.get("weight_kg") if isinstance(item, dict) else None
        hint = hints.get(eid) if isinstance(eid, str) else None
        ok = (
            hint is not None
            and eid in valid_ids
            and isinstance(kg, int | float)
            and not isinstance(kg, bool)
            and within_band(float(kg), hint)
        )
        if ok and eid not in kept:
            kept[eid] = round(float(kg), 1)  # type: ignore[arg-type]
        else:
            dropped += 1
    return kept, dropped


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
        info.prompt_version = request.prompt_version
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
        hints = {ex.id: inp.load_hints[ex.id] for ex in candidates if ex.id in inp.load_hints}
        loads, dropped_loads = parse_loads(text, valid[:n], hints) if hints else ({}, 0)
        return RerankOutcome(
            ranking_ids=valid[:n], info=info, loads=loads, dropped_loads=dropped_loads
        )

    return rerank
