"""Suggested working weight per exercise, progressed from the user's own logged sets (#39, #40).

A transparent rule, not a physiological claim: it moves the last working weight one step up when
the last session reached its planned reps at a comfortable effort, one step down when it was very
hard or clearly short, and holds it otherwise. In hybrid mode the AI model may tune the number
within one step either way; anything outside that band is dropped (docs/planner-rules.md §11).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.catalog.schema import Equipment

STEP_SMALL, STEP_LARGE, STEP_FROM_KG = 1.0, 2.0, 10.0  # dumbbell steps: 1 kg below 10 kg, 2 above
STEP_BAR, STEP_STACK = 2.5, 5.0  # #90: the smallest plate pair on a bar; one pin on a weight stack
EASY_EFFORT, HARD_EFFORT = 6.0, 9.0  # mean 1–10 effort: ≤ 6 progress, ≥ 9 back off
SHORT_FRACTION = 0.8  # a set under 80 % of the planned reps counts as clearly short
BASIS_MAX = 200

Change = Literal["up", "same", "down", "start"]
Source = Literal["rules", "ai"]
Gear = Literal["free", "bar", "stack"]  # #90: what the weight is set on, which fixes the step

# Equipment that takes a load in kilograms. Bands, balls, ropes and the strongman kit are left out:
# their resistance is a colour, a fixed object or a distance, not a number the rule can step.
FREE_WEIGHTS = frozenset(
    {
        Equipment.dumbbells,
        Equipment.kettlebells,
        Equipment.weight_plate,
        Equipment.dip_belt,
        Equipment.neck_harness,
    }
)
BARS = frozenset(
    {
        Equipment.barbell,
        Equipment.ez_curl_bar,
        Equipment.trap_bar,
        Equipment.smith_machine,
        Equipment.axle_bar,
    }
)
STACKS = frozenset(
    e for e in Equipment if e.value.endswith("_machine") or e.value.startswith("cable_")
) - {Equipment.dip_station}  # bars or an assisted machine: bodyweight either way


class PastSet(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reps: int | None = None
    hold_seconds: int | None = None
    weight_kg: float | None = None
    effort: int | None = None


class LastPerformance(BaseModel):
    """The most recent completed session's sets for one exercise."""

    model_config = ConfigDict(extra="forbid")

    planned_reps: int | None
    sets: list[PastSet]


class LoadHint(BaseModel):
    """The rule's answer for one exercise, given to the AI as the band it may tune within."""

    model_config = ConfigDict(extra="forbid")

    rule_kg: float
    step: float
    change: Literal["up", "same", "down"]
    basis: str = Field(max_length=BASIS_MAX)


class LoadSuggestion(BaseModel):
    """What the user sees: a number (or none, on first exposure), why, and who decided."""

    model_config = ConfigDict(extra="forbid")

    weight_kg: float | None
    change: Change
    basis: str = Field(max_length=BASIS_MAX)
    source: Source = "rules"
    gear: Gear = "free"  # #90: the player steps the weight by this gear's increment


def gear_for(equipment: Iterable[Equipment]) -> Gear | None:
    """What the exercise's weight is set on, or None when nothing about it is measured in kg."""
    gear = set(equipment)
    if gear & STACKS:
        return "stack"
    if gear & BARS:
        return "bar"
    if gear & FREE_WEIGHTS:
        return "free"
    return None


def step_for(kg: float, gear: Gear = "free") -> float:
    if gear == "stack":
        return STEP_STACK
    if gear == "bar":
        return STEP_BAR
    return STEP_SMALL if kg < STEP_FROM_KG else STEP_LARGE


def hint_from(last: LastPerformance | None, gear: Gear = "free") -> LoadHint | None:
    """The rule: one step up, hold, or one step down from the last working weight."""
    if last is None:
        return None
    weighted = [s.weight_kg for s in last.sets if s.weight_kg]
    if not weighted:
        return None
    working = max(weighted)
    efforts = [s.effort for s in last.sets if s.effort is not None]
    mean_effort = sum(efforts) / len(efforts) if efforts else None
    done = [s.reps for s in last.sets if s.reps is not None]
    target = last.planned_reps
    reached = bool(done) and (target is None or all(r >= target for r in done))
    short = target is not None and any(r < SHORT_FRACTION * target for r in done)
    step = step_for(working, gear)
    if (mean_effort is not None and mean_effort >= HARD_EFFORT) or short:
        change, new = "down", max(step, working - step)
    elif reached and (mean_effort is None or mean_effort <= EASY_EFFORT):
        change, new = "up", working + step
    else:
        change, new = "same", working
    reps_text = "/".join(str(r) for r in done) + " reps" if done else f"{len(last.sets)} sets"
    effort_text = f", effort {mean_effort:.0f}/10" if mean_effort is not None else ""
    verdict = {"up": "one step up", "same": "hold the weight", "down": "one step down"}[change]
    basis = f"Last time {working:g} kg × {reps_text}{effort_text} · {verdict}"
    return LoadHint(rule_kg=round(new, 1), step=step, change=change, basis=basis[:BASIS_MAX])  # type: ignore[arg-type]


def within_band(kg: float, hint: LoadHint) -> bool:
    return kg > 0 and hint.rule_kg - hint.step - 1e-9 <= kg <= hint.rule_kg + hint.step + 1e-9


FIRST_TIME = {
    "free": "First time with a weight here: pick one you can do {reps} with two in reserve.",
    "bar": "First time here: load the bar so you can do {reps} with two in reserve.",
    "stack": "First time on this machine: set the pin where you can do {reps} with two in reserve.",
}


def suggest(
    hint: LoadHint | None,
    gear: Gear | None,
    planned_reps: int | None,
    ai_kg: float | None = None,
) -> LoadSuggestion | None:
    """Combine the rule and a validated AI tweak into what the user sees (None: nothing to say).

    `gear` is None for an exercise that takes no load in kg (bodyweight, bands, a ball): nothing
    is shown for it. Otherwise a first exposure gets the words only, and later sessions the rule.
    """
    if gear is None:
        return None
    if hint is None:
        reps = f"{planned_reps} reps" if planned_reps else "the planned work"
        return LoadSuggestion(
            weight_kg=None, change="start", basis=FIRST_TIME[gear].format(reps=reps), gear=gear
        )
    if ai_kg is not None and within_band(ai_kg, hint):
        return LoadSuggestion(
            weight_kg=round(ai_kg, 1),
            change=hint.change,
            basis=(hint.basis + " · tuned by AI")[:BASIS_MAX],
            source="ai",
            gear=gear,
        )
    return LoadSuggestion(weight_kg=hint.rule_kg, change=hint.change, basis=hint.basis, gear=gear)
