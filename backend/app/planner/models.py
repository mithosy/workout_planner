"""Request/response models for workout generation."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.catalog.body_areas import BodyArea
from app.catalog.schema import Equipment, Level, Pattern, Tag
from app.planner import rules
from app.planner.progression import LoadHint, LoadSuggestion

Mode = Literal["rules", "hybrid"]
Goal = Literal["general_strength", "cardio"]  # #54: a cardio session is one timed block
PlanKind = Literal["strength", "cardio"]
ActualMode = Literal["rules", "hybrid", "rules_fallback"]
AiStatus = Literal["not_requested", "used", "fallback"]
FallbackReason = Literal[
    "disabled",  # AWP_AI_PROVIDER=none
    "no_key",  # provider configured but no credential
    "timeout",
    "provider_error",
    "refusal",
    "malformed_output",
    "invalid_ids",  # fewer than MIN_EXERCISES valid candidate ids returned
    "no_candidates",  # nothing feasible to rank: the no_plan is decided before any AI call
    "validation_failed",  # AI order could not be prescribed within the rules/time budget
]


class RecentSession(BaseModel):
    """A completed session, most recent first in the list. #5 supplies these from the database."""

    model_config = ConfigDict(extra="forbid")
    exercise_ids: list[str] = Field(max_length=10)


class GenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    location_id: int
    minutes: int = Field(ge=rules.MIN_MINUTES, le=rules.MAX_MINUTES)
    level: Literal["beginner", "intermediate"]
    goal: Goal = "general_strength"
    # #54: add a 5–10 min cardio finisher to a strength session when the location has cardio
    # equipment, the budget is 30 min or more and time is left after the strength selection
    cardio_block: bool = True
    excluded_exercise_ids: list[str] = Field(default_factory=list, max_length=60)
    excluded_tags: list[Tag] = Field(default_factory=list)
    # #87: body areas to rest; an exercise is out when any of its primary muscles is in one
    excluded_body_areas: list[BodyArea] = Field(default_factory=list)
    recent_sessions: list[RecentSession] = Field(
        default_factory=list, max_length=rules.HISTORY_WINDOW
    )
    mode: Mode = "rules"
    seed: int = Field(default=0, ge=0, le=2**31 - 1)
    # When recent_sessions is empty and the caller is signed in (or the gate is off), the server
    # fills it from the last completed sessions in the database (#5). False = stateless call.
    use_history: bool = True

    @field_validator("excluded_exercise_ids", "excluded_tags", "excluded_body_areas")
    @classmethod
    def _dedupe(cls, v: list) -> list:
        return list(dict.fromkeys(v))


class PlannerInput(BaseModel):
    """Pure planner input (no database): derived from GenerateRequest + the location."""

    model_config = ConfigDict(extra="forbid")

    available_equipment: set[Equipment]
    minutes: int
    level: Level
    excluded_exercise_ids: set[str] = Field(default_factory=set)
    excluded_tags: set[Tag] = Field(default_factory=set)
    excluded_body_areas: set[BodyArea] = Field(default_factory=set)  # #87
    recent_sessions: list[list[str]] = Field(default_factory=list)  # most recent first
    seed: int = 0
    goal: Goal = "general_strength"  # #54
    cardio_block: bool = True  # #54
    # the progression rule's answer per exercise id (#39); the AI may tune within its band (#40)
    load_hints: dict[str, LoadHint] = Field(default_factory=dict)


class PlannedExercise(BaseModel):
    model_config = ConfigDict(extra="forbid")

    exercise_id: str
    name: str
    pattern: Pattern
    level: Level
    equipment: list[Equipment]
    sets: int
    reps: int | None = None  # dynamic exercises
    hold_seconds: int | None = None  # static exercises
    duration_seconds: int | None = None  # #54: cardio — exactly one of reps / hold / duration
    rest_seconds: int
    estimated_seconds: int  # work + rest + transition
    reason: str
    instructions: list[str]
    load: LoadSuggestion | None = None  # suggested working weight (#39); attached by the route


class WarmUp(BaseModel):
    minutes: int
    suggestion: str
    exercise_id: str | None = None


class TimeBreakdown(BaseModel):
    warm_up_seconds: int
    work_seconds: int
    rest_seconds: int
    transition_seconds: int
    total_seconds: int
    budget_seconds: int


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    level: Level
    minutes_budget: int
    kind: PlanKind = "strength"  # #54: a cardio session is one duration block after the warm-up
    warm_up: WarmUp
    exercises: list[PlannedExercise]
    time: TimeBreakdown
    estimated_minutes: float


class Violation(BaseModel):
    rule: str
    message: str


class ValidationResult(BaseModel):
    passed: bool
    violations: list[Violation]


class FilterSummary(BaseModel):
    catalog_size: int
    feasible: int
    removed_equipment: int
    removed_level: int
    removed_excluded_id: int
    removed_excluded_tag: int
    removed_warm_up_only: int
    cardio_options: int = 0  # #54: feasible cardio exercises (never part of the strength pool)
    removed_excluded_body_area: int = 0  # #87: a primary muscle in an excluded body area


class NoPlan(BaseModel):
    reason_code: Literal[
        "no_feasible_exercises",
        "too_few_feasible_exercises",
        "time_budget_too_small",
        "internal_validation_failed",
        "no_cardio_option",  # #54: a cardio session was asked for and nothing cardio is feasible
    ]
    message: str
    minimum_minutes: int | None = None


class AiInfo(BaseModel):
    """What the AI step did — recorded for the UI and the evaluation; never contains secrets."""

    status: AiStatus = "not_requested"
    provider: str | None = None
    model: str | None = None
    prompt_version: str | None = None
    fallback_reason: FallbackReason | None = None
    latency_ms: int | None = None
    returned_ids: int = 0
    dropped_ids: list[str] = Field(default_factory=list)  # unknown / excluded / infeasible ids
    rationale: str | None = None  # model's short free-text reason, truncated


class RerankOutcome(BaseModel):
    """Output of the reranker callable the engine receives (see app/ai/reranker.py)."""

    ranking_ids: list[str]  # validated candidate ids, best first; empty on fallback
    info: AiInfo
    loads: dict[str, float] = Field(default_factory=dict)  # AI loads kept within the rule's band
    dropped_loads: int = 0  # AI loads outside the band, for unknown ids, or malformed


class ProfileLimits(BaseModel):
    """#87: the limits that came from the user's profile and were merged into this request, so the
    plan form can draw them as fixed (dashed) chips. Empty for a stateless or anonymous call."""

    excluded_tags: list[Tag] = Field(default_factory=list)
    excluded_body_areas: list[BodyArea] = Field(default_factory=list)
    excluded_exercise_ids: list[str] = Field(default_factory=list)


class GenerateResponse(BaseModel):
    status: Literal["plan", "no_plan"]
    requested_mode: Mode
    actual_mode: ActualMode
    ai: AiInfo = Field(default_factory=AiInfo)
    validator: ValidationResult
    filter_summary: FilterSummary
    explanation: list[str]
    plan: Plan | None = None
    no_plan: NoPlan | None = None
    history_sessions_used: int = 0  # completed sessions loaded from the database (#5)
    ai_loads: dict[str, float] = Field(default_factory=dict)  # validated AI load tweaks (#40)
    from_profile: ProfileLimits = Field(default_factory=ProfileLimits)  # #87
