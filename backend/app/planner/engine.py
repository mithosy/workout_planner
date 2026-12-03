"""Deterministic filter → order → select → prescribe → estimate pipeline (docs/planner-rules.md)."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass, field

from app.catalog.body_areas import BODY_AREA_LABELS, muscles_for
from app.catalog.schema import Catalog, CatalogExercise, Level, Pattern
from app.planner import rules
from app.planner.models import (
    AiInfo,
    FilterSummary,
    GenerateResponse,
    NoPlan,
    Plan,
    PlannedExercise,
    PlannerInput,
    RerankOutcome,
    TimeBreakdown,
    ValidationResult,
    WarmUp,
)
from app.planner.validator import exercise_seconds, validate_plan

Reranker = Callable[[list[CatalogExercise], PlannerInput, int], RerankOutcome]


@dataclass
class Filtered:
    main: list[CatalogExercise]
    warm_up: list[CatalogExercise]
    summary: FilterSummary
    removed: dict[str, list[str]] = field(default_factory=dict)
    cardio: list[CatalogExercise] = field(default_factory=list)  # #54: never in the strength pool


def filter_catalog(catalog: Catalog, inp: PlannerInput) -> Filtered:
    main: list[CatalogExercise] = []
    warm: list[CatalogExercise] = []
    cardio: list[CatalogExercise] = []
    counts = dict.fromkeys(
        ["equipment", "level", "excluded_id", "excluded_tag", "excluded_body_area", "warm_up_only"],
        0,
    )
    rested = muscles_for(inp.excluded_body_areas)  # #87: primary muscles of the rested areas
    for ex in catalog.exercises:
        if set(ex.equipment) - inp.available_equipment:
            counts["equipment"] += 1
        elif ex.level not in rules.LEVEL_ALLOWS[inp.level]:
            counts["level"] += 1
        elif ex.id in inp.excluded_exercise_ids:
            counts["excluded_id"] += 1
        elif set(ex.tags) & inp.excluded_tags:
            counts["excluded_tag"] += 1
        elif rested and set(ex.primary_muscles) & rested:
            counts["excluded_body_area"] += 1
        elif ex.pattern in rules.WARM_UP_PATTERNS:
            counts["warm_up_only"] += 1
            warm.append(ex)
        elif ex.pattern in rules.CARDIO_PATTERNS:
            cardio.append(ex)
        else:
            main.append(ex)
    summary = FilterSummary(
        catalog_size=len(catalog.exercises),
        feasible=len(main),
        removed_equipment=counts["equipment"],
        removed_level=counts["level"],
        removed_excluded_id=counts["excluded_id"],
        removed_excluded_tag=counts["excluded_tag"],
        removed_warm_up_only=counts["warm_up_only"],
        cardio_options=len(cardio),
        removed_excluded_body_area=counts["excluded_body_area"],
    )
    return Filtered(main=main, warm_up=warm, summary=summary, cardio=cardio)


def usable_count(candidates: list[CatalogExercise]) -> int:
    """How many of the feasible exercises a plan could hold: every non-neck one, plus at most
    NECK_MAX_PER_PLAN neck exercises (#53)."""
    neck = sum(1 for ex in candidates if ex.pattern == Pattern.neck)
    return len(candidates) - neck + min(neck, rules.NECK_MAX_PER_PLAN)


def _tiebreak(seed: int, exercise_id: str) -> str:
    return hashlib.sha256(f"{seed}:{exercise_id}".encode()).hexdigest()


def recent_patterns(catalog: Catalog, session_ids: list[str]) -> set[Pattern]:
    by_id = catalog.by_id()
    return {by_id[i].pattern for i in session_ids if i in by_id}


def score(
    ex: CatalogExercise, inp: PlannerInput, last_patterns: set[Pattern]
) -> tuple[float, list[str]]:
    s, why = 1.0, []
    if ex.mechanic == "compound":
        s += rules.SCORE_COMPOUND
        why.append("compound movement")
    if ex.level == inp.level:
        s += rules.SCORE_LEVEL_MATCH
    recent = [i for i, session in enumerate(inp.recent_sessions) if ex.id in session]
    if recent and recent[0] == 0:
        s += rules.PENALTY_LAST_SESSION
        why.append("done in your last session (lower priority)")
    elif recent:
        s += rules.PENALTY_OLDER_SESSION
        why.append(f"done {recent[0] + 1} sessions ago (slightly lower priority)")
    else:
        why.append("not in your recent sessions")
    if ex.pattern in last_patterns:
        s += rules.PENALTY_PATTERN_LAST_SESSION
    return s, why


def order_patterns(last_patterns: set[Pattern]) -> list[Pattern]:
    """Priority order, with patterns trained in the most recent session moved to the end."""
    fresh = [p for p in rules.PATTERN_PRIORITY if p not in last_patterns]
    stale = [p for p in rules.PATTERN_PRIORITY if p in last_patterns]
    return fresh + stale


def select(
    candidates: list[CatalogExercise], inp: PlannerInput, last_patterns: set[Pattern], n: int
) -> list[tuple[CatalogExercise, list[str]]]:
    scored = {ex.id: score(ex, inp, last_patterns) for ex in candidates}
    ranked = sorted(
        candidates, key=lambda ex: (-scored[ex.id][0], _tiebreak(inp.seed, ex.id), ex.id)
    )
    chosen: list[tuple[CatalogExercise, list[str]]] = []
    used: set[str] = set()
    neck = 0
    for p in order_patterns(last_patterns):  # one exercise per pattern, best first
        if len(chosen) == n:
            break
        for ex in ranked:
            if ex.pattern == p and ex.id not in used:
                chosen.append((ex, scored[ex.id][1]))
                used.add(ex.id)
                neck += ex.pattern == Pattern.neck
                break
    for ex in ranked:  # second pass: allow a second exercise of an already covered pattern
        if len(chosen) == n:
            break
        if ex.pattern == Pattern.neck and neck >= rules.NECK_MAX_PER_PLAN:
            continue  # #53: never a second neck exercise
        if ex.id not in used:
            chosen.append((ex, scored[ex.id][1] + ["adds volume to a pattern already covered"]))
            used.add(ex.id)
            neck += ex.pattern == Pattern.neck
    # #53: accessory patterns close the session whatever the recovery reordering did
    return sorted(chosen, key=lambda pair: pair[0].pattern in rules.ACCESSORY_PATTERNS)


def prescribe(ex: CatalogExercise, level: Level, sets: int) -> PlannedExercise:
    static = ex.force == "static"
    reps = (
        None if static else (rules.CORE_REPS if ex.pattern == Pattern.core else rules.REPS)[level]
    )
    hold = rules.HOLD_SECONDS[level] if static else None
    pe = PlannedExercise(
        exercise_id=ex.id,
        name=ex.name,
        pattern=ex.pattern,
        level=ex.level,
        equipment=list(ex.equipment),
        sets=sets,
        reps=reps,
        hold_seconds=hold,
        rest_seconds=rules.REST_SECONDS[level],
        estimated_seconds=0,
        reason="",
        instructions=ex.instructions,
    )
    work, rest, trans = exercise_seconds(pe, level, ex.mechanic)
    pe.estimated_seconds = work + rest + trans
    return pe


def prescribe_cardio(ex: CatalogExercise, minutes: int, why: str) -> PlannedExercise:
    """#54: one steady-state block of `minutes`; no sets, reps, holds or rest."""
    gear = ", ".join(e.value for e in ex.equipment) or "no equipment"
    return PlannedExercise(
        exercise_id=ex.id,
        name=ex.name,
        pattern=ex.pattern,
        level=ex.level,
        equipment=list(ex.equipment),
        sets=1,
        duration_seconds=minutes * 60,
        rest_seconds=0,
        estimated_seconds=minutes * 60 + rules.TRANSITION_SECONDS,
        reason=f"Cardio: {minutes} min at a steady pace; {gear}; {why}",
        instructions=ex.instructions,
    )


def pick_cardio(options: list[CatalogExercise], inp: PlannerInput) -> tuple[CatalogExercise, str]:
    """The best cardio option: level match first, recently done ones last, then the seeded
    tie-break (the same score rule as strength, minus the compound bonus)."""
    scored = {ex.id: score(ex, inp, set()) for ex in options}
    best = sorted(options, key=lambda ex: (-scored[ex.id][0], _tiebreak(inp.seed, ex.id), ex.id))[0]
    return best, "; ".join(w for w in scored[best.id][1] if "compound" not in w)


def with_time(plan: Plan) -> Plan:
    """Recompute the plan's time breakdown from its exercises (after a block was appended)."""
    work = rest = trans = 0
    for pe in plan.exercises:
        w, r, t = exercise_seconds(pe, plan.level, None if pe.duration_seconds else "compound")
        if pe.duration_seconds is None:  # keep the per-exercise estimate the planner made
            w = pe.estimated_seconds - r - t
        work, rest, trans = work + w, rest + r, trans + t
    wu = plan.warm_up.minutes * 60
    total = wu + work + rest + trans
    plan.time = TimeBreakdown(
        warm_up_seconds=wu,
        work_seconds=work,
        rest_seconds=rest,
        transition_seconds=trans,
        total_seconds=total,
        budget_seconds=plan.minutes_budget * 60,
    )
    plan.estimated_minutes = round(total / 60, 1)
    return plan


def build_plan(
    chosen: list[tuple[CatalogExercise, list[str]]], inp: PlannerInput, sets: int, warm_up: WarmUp
) -> Plan:
    exercises: list[PlannedExercise] = []
    work = rest = trans = 0
    for ex, why in chosen:
        pe = prescribe(ex, inp.level, sets)
        gear = ", ".join(e.value for e in ex.equipment) or "no equipment"
        pe.reason = (
            f"Covers the {ex.pattern.value.replace('_', ' ')} pattern; {gear}; " + "; ".join(why)
        )
        w, r, t = exercise_seconds(pe, inp.level, ex.mechanic)
        work, rest, trans = work + w, rest + r, trans + t
        exercises.append(pe)
    wu = warm_up.minutes * 60
    total = wu + work + rest + trans
    return Plan(
        level=inp.level,
        minutes_budget=inp.minutes,
        warm_up=warm_up,
        exercises=exercises,
        time=TimeBreakdown(
            warm_up_seconds=wu,
            work_seconds=work,
            rest_seconds=rest,
            transition_seconds=trans,
            total_seconds=total,
            budget_seconds=inp.minutes * 60,
        ),
        estimated_minutes=round(total / 60, 1),
    )


def pick_warm_up(options: list[CatalogExercise], inp: PlannerInput) -> WarmUp:
    if options:
        best = sorted(options, key=lambda e: (_tiebreak(inp.seed, e.id), e.id))[0]
        return WarmUp(
            minutes=rules.WARM_UP_MINUTES,
            suggestion=f"{rules.WARM_UP_MINUTES} min easy: {best.name} plus light movement",
            exercise_id=best.id,
        )
    return WarmUp(
        minutes=rules.WARM_UP_MINUTES,
        suggestion=f"{rules.WARM_UP_MINUTES} min easy movement (march on the spot, arm circles)",
    )


def _fits_and_validates(plan: Plan, catalog: Catalog, inp: PlannerInput) -> ValidationResult | None:
    """The plan's validator result when it fits the budget, else None."""
    if plan.time.total_seconds > inp.minutes * 60:
        return None
    return validate_plan(
        plan,
        catalog,
        available_equipment=inp.available_equipment,
        level=inp.level,
        excluded_exercise_ids=inp.excluded_exercise_ids,
        excluded_tags=inp.excluded_tags,
        excluded_body_areas=inp.excluded_body_areas,
        minutes=inp.minutes,
    )


def generate(
    catalog: Catalog,
    inp: PlannerInput,
    requested_mode: str = "rules",
    reranker: Reranker | None = None,
) -> GenerateResponse:
    """Rules planner, or — for `requested_mode="hybrid"` with a reranker — the AI-ordered
    candidates prescribed and validated by exactly the same code, falling back to rules."""
    f = filter_catalog(catalog, inp)
    s = f.summary
    # #87: body areas are named only when some were excluded, so older outputs are unchanged
    rested = (
        f", {s.removed_excluded_body_area} (rested body areas: "
        + ", ".join(BODY_AREA_LABELS[a].lower() for a in sorted(inp.excluded_body_areas))
        + ")"
        if inp.excluded_body_areas
        else ""
    )
    explanation = [
        f"Catalog: {s.catalog_size} exercises; {s.feasible} feasible after removing "
        f"{s.removed_equipment} (equipment), {s.removed_level} (level), "
        f"{s.removed_excluded_id} (excluded), {s.removed_excluded_tag} (excluded tags){rested}; "
        f"{s.removed_warm_up_only} reserved for warm-up.",
        f"Level {inp.level.value}: only "
        + " / ".join(lv.value for lv in sorted(rules.LEVEL_ALLOWS[inp.level]))
        + " exercises are allowed.",
    ]
    hybrid = requested_mode == "hybrid"
    ai = AiInfo()
    base: dict = dict(
        requested_mode=requested_mode,
        actual_mode="rules_fallback" if hybrid else "rules",
        filter_summary=s,
    )
    empty = ValidationResult(passed=True, violations=[])

    def no_plan(code: str, msg: str, minimum: int | None = None) -> GenerateResponse:
        return GenerateResponse(
            status="no_plan",
            validator=empty,
            explanation=explanation + [msg],
            no_plan=NoPlan(reason_code=code, message=msg, minimum_minutes=minimum),
            ai=ai,
            **base,
        )

    if hybrid:  # nothing to rank yet; corrected below if the AI step actually runs
        ai = AiInfo(status="fallback", fallback_reason="no_candidates")
    if s.cardio_options:
        explanation.append(
            f"Cardio: {s.cardio_options} cardio option(s) at this location"
            + (" (goal: cardio session)." if inp.goal == "cardio" else ".")
        )

    # ---- #54: a cardio session is one steady-state block after the warm-up ----------------
    if inp.goal == "cardio":
        if hybrid:
            ai = AiInfo(status="not_requested")  # nothing to rank: one block, rules only
            base["actual_mode"] = "rules"
        if not f.cardio:
            return no_plan(
                "no_cardio_option",
                "No cardio exercise fits this location's equipment, your level and exclusions.",
            )
        warm_up = pick_warm_up(f.warm_up, inp)
        minimum = (
            warm_up.minutes + rules.CARDIO_SESSION_MIN_MINUTES + rules.TRANSITION_SECONDS // 60
        )
        available = inp.minutes - warm_up.minutes - rules.TRANSITION_SECONDS // 60
        if available < rules.CARDIO_SESSION_MIN_MINUTES:
            return no_plan(
                "time_budget_too_small",
                f"A cardio session needs the {warm_up.minutes} min warm-up plus at least "
                f"{rules.CARDIO_SESSION_MIN_MINUTES} min; budget is {inp.minutes} min.",
                minimum,
            )
        minutes = min(available, rules.CARDIO_SESSION_MAX_MINUTES)
        best, why = pick_cardio(f.cardio, inp)
        plan = with_time(
            Plan(
                level=inp.level,
                minutes_budget=inp.minutes,
                kind="cardio",
                warm_up=warm_up,
                exercises=[prescribe_cardio(best, minutes, why)],
                time=TimeBreakdown(
                    warm_up_seconds=0,
                    work_seconds=0,
                    rest_seconds=0,
                    transition_seconds=0,
                    total_seconds=0,
                    budget_seconds=inp.minutes * 60,
                ),
                estimated_minutes=0,
            )
        )
        result = _fits_and_validates(plan, catalog, inp)
        if result is None or not result.passed:  # must never happen; fail closed
            return GenerateResponse(
                status="no_plan",
                validator=result or empty,
                explanation=explanation + ["Internal validation failed; no plan returned."],
                no_plan=NoPlan(
                    reason_code="internal_validation_failed",
                    message="Generated plan failed validation.",
                ),
                ai=ai,
                **base,
            )
        explanation.append(
            f"Cardio session: {best.name} for {minutes} min at a steady pace after the "
            f"{warm_up.minutes} min warm-up ({plan.estimated_minutes} of {inp.minutes} min)."
        )
        return GenerateResponse(
            status="plan", validator=result, explanation=explanation, plan=plan, ai=ai, **base
        )

    def finished(plan: Plan, result: ValidationResult) -> tuple[Plan, ValidationResult]:
        """#54: append a 5–10 min cardio finisher when the location has one, the budget is
        30 min or more and the time is left; never when it would break a rule."""
        if not (inp.cardio_block and f.cardio and inp.minutes >= rules.CARDIO_BLOCK_MIN_BUDGET):
            return plan, result
        spare = inp.minutes * 60 - plan.time.total_seconds - rules.TRANSITION_SECONDS
        minutes = min(rules.CARDIO_BLOCK_MAX_MINUTES, spare // 60)
        if minutes < rules.CARDIO_BLOCK_MIN_MINUTES:
            return plan, result
        best, why = pick_cardio(f.cardio, inp)
        trial = plan.model_copy(deep=True)
        trial.exercises.append(prescribe_cardio(best, minutes, why))
        trial = with_time(trial)
        check = _fits_and_validates(trial, catalog, inp)
        if check is None or not check.passed:
            return plan, result
        explanation.append(
            f"Cardio finisher: {best.name} for {minutes} min in the time left "
            f"({trial.estimated_minutes} of {inp.minutes} min)."
        )
        return trial, check

    if not f.main:
        return no_plan(
            "no_feasible_exercises",
            "No exercise in the catalog fits the selected equipment, level and exclusions.",
        )
    # #53: a plan may hold at most one neck exercise, so a second one cannot make up the numbers
    usable = usable_count(f.main)
    if usable < rules.MIN_EXERCISES:
        return no_plan(
            "too_few_feasible_exercises",
            f"Only {usable} feasible exercise(s); a session needs at least {rules.MIN_EXERCISES}.",
        )

    last_patterns = (
        recent_patterns(catalog, inp.recent_sessions[0]) if inp.recent_sessions else set()
    )
    if last_patterns:
        explanation.append(
            "Recovery heuristic: patterns from your last session ("
            + ", ".join(sorted(p.value for p in last_patterns))
            + ") are ordered last and their exercises score lower."
        )
    warm_up = pick_warm_up(f.warm_up, inp)
    budget = inp.minutes * 60

    if hybrid:
        outcome = (
            reranker(f.main, inp, rules.MAX_EXERCISES)
            if reranker is not None
            else RerankOutcome(
                ranking_ids=[], info=AiInfo(status="fallback", fallback_reason="disabled")
            )
        )
        ai = outcome.info
        by_id = {ex.id: ex for ex in f.main}
        ranking = [by_id[i] for i in outcome.ranking_ids if i in by_id]  # defence in depth
        if ai.status == "used" and len(ranking) >= rules.MIN_EXERCISES:
            explanation.append(
                f"AI reranking ({ai.provider}, model {ai.model}, prompt {ai.prompt_version}): "
                f"ordered {len(ranking)} of {len(f.main)} feasible candidates"
                + (f"; dropped {len(ai.dropped_ids)} invalid id(s)" if ai.dropped_ids else "")
                + "; prescription and every rule check are the same as the rules planner."
            )
            if ai.rationale:
                explanation.append(f"Model rationale: {ai.rationale}")
            if outcome.loads or outcome.dropped_loads:
                explanation.append(
                    f"AI load suggestions: {len(outcome.loads)} kept within one step of the "
                    f"progression rule, {outcome.dropped_loads} dropped."
                )
            for sets in (rules.DEFAULT_SETS, rules.REDUCED_SETS):
                for n in range(min(rules.MAX_EXERCISES, len(ranking)), rules.MIN_EXERCISES - 1, -1):
                    chosen = [
                        (ex, [f"AI reranker choice #{k + 1} of {n}", "validated by the rules"])
                        for k, ex in enumerate(ranking[:n])
                    ]
                    plan = build_plan(chosen, inp, sets, warm_up)
                    result = _fits_and_validates(plan, catalog, inp)
                    if result is not None and result.passed:
                        t = plan.time
                        explanation.append(
                            f"Selected {n} AI-ordered exercises x {sets} sets; estimated "
                            f"{plan.estimated_minutes} min of a {inp.minutes} min budget "
                            f"(work {t.work_seconds // 60} min, rest {t.rest_seconds // 60} min)."
                        )
                        base["actual_mode"] = "hybrid"
                        plan, result = finished(plan, result)
                        return GenerateResponse(
                            status="plan",
                            validator=result,
                            explanation=explanation,
                            plan=plan,
                            ai=ai,
                            ai_loads=outcome.loads,
                            **base,
                        )
            ai.status, ai.fallback_reason = "fallback", "validation_failed"
        explanation.append(
            f"AI reranking unavailable or rejected ({ai.fallback_reason}); "
            "using the deterministic rules planner instead."
        )

    minimum_needed: int | None = None
    for sets in (rules.DEFAULT_SETS, rules.REDUCED_SETS):
        for n in range(min(rules.MAX_EXERCISES, usable), rules.MIN_EXERCISES - 1, -1):
            plan = build_plan(select(f.main, inp, last_patterns, n), inp, sets, warm_up)
            minimum_needed = (
                plan.time.total_seconds
                if minimum_needed is None
                else min(minimum_needed, plan.time.total_seconds)
            )
            if plan.time.total_seconds <= budget:
                result = validate_plan(
                    plan,
                    catalog,
                    available_equipment=inp.available_equipment,
                    level=inp.level,
                    excluded_exercise_ids=inp.excluded_exercise_ids,
                    excluded_tags=inp.excluded_tags,
                    excluded_body_areas=inp.excluded_body_areas,
                    minutes=inp.minutes,
                )
                if not result.passed:  # must never happen; fail closed rather than return it
                    return GenerateResponse(
                        status="no_plan",
                        validator=result,
                        explanation=explanation + ["Internal validation failed; no plan returned."],
                        no_plan=NoPlan(
                            reason_code="internal_validation_failed",
                            message="Generated plan failed validation.",
                        ),
                        ai=ai,
                        **base,
                    )
                t = plan.time
                explanation.append(
                    f"Selected {n} exercises x {sets} sets; estimated {plan.estimated_minutes} min "
                    f"of a {inp.minutes} min budget (warm-up {warm_up.minutes} min, work "
                    f"{t.work_seconds // 60} min, rest {t.rest_seconds // 60} min, transitions "
                    f"{t.transition_seconds // 60} min)."
                )
                plan, result = finished(plan, result)
                return GenerateResponse(
                    status="plan",
                    validator=result,
                    explanation=explanation,
                    plan=plan,
                    ai=ai,
                    **base,
                )

    # Tight-budget fallback (found by the #6 evaluation): the pattern-priority pick above can
    # miss a budget that cheaper feasible exercises would fit. Try the cheapest rule-compliant
    # combinations at the reduced set count before refusing. Deterministic; same validator.
    def cost(ex: CatalogExercise) -> tuple[int, str, str]:
        pe = prescribe(ex, inp.level, rules.REDUCED_SETS)
        return pe.estimated_seconds, _tiebreak(inp.seed, ex.id), ex.id

    cheapest = sorted(f.main, key=cost)
    # #53: the cap on neck exercises holds here too (they are cheap, being short holds)
    kept: list[CatalogExercise] = []
    neck = 0
    for ex in cheapest:
        if ex.pattern == Pattern.neck:
            if neck >= rules.NECK_MAX_PER_PLAN:
                continue
            neck += 1
        kept.append(ex)
    cheapest = kept
    for n in range(min(rules.MAX_EXERCISES, len(cheapest)), rules.MIN_EXERCISES - 1, -1):
        chosen = sorted(
            ((ex, ["cheapest rule-compliant option for a tight budget"]) for ex in cheapest[:n]),
            key=lambda pair: pair[0].pattern in rules.ACCESSORY_PATTERNS,
        )
        plan = build_plan(chosen, inp, rules.REDUCED_SETS, warm_up)
        minimum_needed = min(minimum_needed or plan.time.total_seconds, plan.time.total_seconds)
        result = _fits_and_validates(plan, catalog, inp)
        if result is not None and result.passed:
            explanation.append(
                f"Tight budget: the preferred pattern mix did not fit, so the {n} cheapest "
                f"feasible exercises x {rules.REDUCED_SETS} sets were chosen "
                f"({plan.estimated_minutes} of {inp.minutes} min)."
            )
            plan, result = finished(plan, result)
            return GenerateResponse(
                status="plan", validator=result, explanation=explanation, plan=plan, ai=ai, **base
            )

    minimum = -(-(minimum_needed or 0) // 60)
    return no_plan(
        "time_budget_too_small",
        f"Even {rules.MIN_EXERCISES} exercises x {rules.REDUCED_SETS} sets plus warm-up need "
        f"about {minimum} min; budget is {inp.minutes} min.",
        minimum,
    )
