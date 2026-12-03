"""Shared post-validation: every returned plan — rules-only (#3), AI-selected (#4) — must pass.

The validator never trusts the planner's own numbers: it recomputes time from the prescription
with the same documented time model and checks every hard constraint of brief §4C.
"""

from app.catalog.body_areas import BodyArea, areas_hit
from app.catalog.schema import Catalog, Equipment, Level, Pattern, Tag
from app.planner import rules
from app.planner.models import Plan, PlannedExercise, ValidationResult, Violation


def exercise_seconds(
    ex: PlannedExercise, level: Level, mechanic: str | None
) -> tuple[int, int, int]:
    """(work, rest, transition) seconds for one prescribed exercise."""
    if ex.duration_seconds is not None:  # #54: one timed cardio block, no rest between sets
        return ex.duration_seconds, 0, rules.TRANSITION_SECONDS
    if ex.hold_seconds is not None:
        work = ex.sets * ex.hold_seconds
    else:
        spr = rules.SECONDS_PER_REP.get(mechanic or "compound", rules.SECONDS_PER_REP["compound"])
        work = ex.sets * (ex.reps or 0) * spr
    rest = (ex.sets - 1) * rules.REST_SECONDS[level]
    return work, rest, rules.TRANSITION_SECONDS


def validate_plan(
    plan: Plan,
    catalog: Catalog,
    *,
    available_equipment: set[Equipment],
    level: Level,
    excluded_exercise_ids: set[str],
    excluded_tags: set[Tag],
    minutes: int,
    excluded_body_areas: set[BodyArea] | frozenset[BodyArea] = frozenset(),  # #87
) -> ValidationResult:
    v: list[Violation] = []
    by_id = catalog.by_id()
    # #54: cardio blocks are counted apart from the strength exercises
    cardio_at = [
        i
        for i, ex in enumerate(plan.exercises)
        if (c := by_id.get(ex.exercise_id)) is not None and c.pattern in rules.CARDIO_PATTERNS
    ]
    strength = [ex for i, ex in enumerate(plan.exercises) if i not in cardio_at]
    n = len(strength)
    if plan.kind == "cardio":
        if len(plan.exercises) != 1 or len(cardio_at) != 1:
            v.append(
                Violation(rule="volume", message="a cardio session is exactly one cardio block")
            )
    else:
        if not rules.MIN_EXERCISES <= n <= rules.MAX_EXERCISES:
            v.append(
                Violation(
                    rule="volume",
                    message=f"{n} exercises; allowed {rules.MIN_EXERCISES}-{rules.MAX_EXERCISES}",
                )
            )
        if len(cardio_at) > 1:
            v.append(Violation(rule="volume", message="at most one cardio block per session"))
        if cardio_at and cardio_at[-1] != len(plan.exercises) - 1:
            v.append(Violation(rule="volume", message="a cardio block must close the session"))
    seen: set[str] = set()
    total_sets = 0
    total = rules.WARM_UP_MINUTES * 60 if plan.warm_up.minutes else 0
    for ex in plan.exercises:
        cat = by_id.get(ex.exercise_id)
        if cat is None:
            v.append(Violation(rule="catalog", message=f"{ex.exercise_id}: unknown exercise id"))
            continue
        if ex.exercise_id in seen:
            v.append(Violation(rule="volume", message=f"{ex.exercise_id}: listed twice"))
        seen.add(ex.exercise_id)
        missing = set(cat.equipment) - available_equipment
        if missing:
            v.append(
                Violation(
                    rule="equipment",
                    message=f"{ex.exercise_id}: needs {sorted(m.value for m in missing)}",
                )
            )
        if cat.level not in rules.LEVEL_ALLOWS[level]:
            v.append(
                Violation(
                    rule="experience",
                    message=f"{ex.exercise_id}: {cat.level.value} exceeds {level.value}",
                )
            )
        if ex.exercise_id in excluded_exercise_ids:
            v.append(
                Violation(rule="restrictions", message=f"{ex.exercise_id}: explicitly excluded")
            )
        hit = set(cat.tags) & excluded_tags
        if hit:
            v.append(
                Violation(
                    rule="restrictions",
                    message=f"{ex.exercise_id}: has excluded tag(s) {sorted(t.value for t in hit)}",
                )
            )
        rested = areas_hit(cat.primary_muscles, excluded_body_areas)  # #87
        if rested:
            v.append(
                Violation(
                    rule="restrictions",
                    message=f"{ex.exercise_id}: works rested body area(s) "
                    f"{[a.value for a in rested]}",
                )
            )
        if cat.pattern in rules.CARDIO_PATTERNS:  # #54: a duration and nothing else
            if ex.duration_seconds is None or ex.reps is not None or ex.hold_seconds is not None:
                v.append(
                    Violation(
                        rule="volume",
                        message=f"{ex.exercise_id}: cardio is prescribed as a duration only",
                    )
                )
            elif ex.sets != 1:
                v.append(
                    Violation(rule="volume", message=f"{ex.exercise_id}: a cardio block is one set")
                )
            else:
                lo, hi = (
                    (rules.CARDIO_SESSION_MIN_MINUTES, rules.CARDIO_SESSION_MAX_MINUTES)
                    if plan.kind == "cardio"
                    else (rules.CARDIO_BLOCK_MIN_MINUTES, rules.CARDIO_BLOCK_MAX_MINUTES)
                )
                if not lo * 60 <= ex.duration_seconds <= hi * 60:
                    v.append(
                        Violation(
                            rule="volume",
                            message=f"{ex.exercise_id}: {ex.duration_seconds}s outside "
                            f"{lo}-{hi} min",
                        )
                    )
            work, rest, trans = exercise_seconds(ex, level, cat.mechanic)
            total += work + rest + trans
            continue
        if ex.duration_seconds is not None:
            v.append(
                Violation(
                    rule="volume",
                    message=f"{ex.exercise_id}: only a cardio exercise has a duration",
                )
            )
        if not rules.MIN_SETS <= ex.sets <= rules.MAX_SETS:
            v.append(
                Violation(
                    rule="volume",
                    message=f"{ex.exercise_id}: {ex.sets} sets outside "
                    f"{rules.MIN_SETS}-{rules.MAX_SETS}",
                )
            )
        if (ex.reps is None) == (ex.hold_seconds is None):
            v.append(
                Violation(
                    rule="volume",
                    message=f"{ex.exercise_id}: exactly one of reps/hold_seconds required",
                )
            )
        if ex.reps is not None and not rules.MIN_REPS <= ex.reps <= rules.MAX_REPS:
            v.append(
                Violation(
                    rule="volume",
                    message=f"{ex.exercise_id}: {ex.reps} reps outside "
                    f"{rules.MIN_REPS}-{rules.MAX_REPS}",
                )
            )
        if ex.hold_seconds is not None and not rules.MIN_HOLD <= ex.hold_seconds <= rules.MAX_HOLD:
            v.append(
                Violation(
                    rule="volume",
                    message=f"{ex.exercise_id}: {ex.hold_seconds}s hold outside "
                    f"{rules.MIN_HOLD}-{rules.MAX_HOLD}",
                )
            )
        total_sets += ex.sets
        work, rest, trans = exercise_seconds(ex, level, cat.mechanic)
        total += work + rest + trans
    if total_sets > rules.MAX_TOTAL_SETS:
        v.append(
            Violation(
                rule="volume", message=f"{total_sets} total sets exceeds {rules.MAX_TOTAL_SETS}"
            )
        )
    # #53: neck work is an accessory block — at most one exercise, and never before the rest
    # (a cardio finisher, #54, may still follow it)
    neck_positions = [
        i
        for i, ex in enumerate(strength)
        if (c := by_id.get(ex.exercise_id)) is not None and c.pattern == Pattern.neck
    ]
    if len(neck_positions) > rules.NECK_MAX_PER_PLAN:
        v.append(
            Violation(
                rule="volume",
                message=f"{len(neck_positions)} neck exercises; allowed {rules.NECK_MAX_PER_PLAN}",
            )
        )
    if neck_positions and neck_positions[-1] != n - 1:
        v.append(Violation(rule="volume", message="a neck exercise must close the session"))
    if total > minutes * 60:
        v.append(
            Violation(rule="time", message=f"estimated {total}s exceeds budget {minutes * 60}s")
        )
    if plan.warm_up.exercise_id is not None:
        w = by_id.get(plan.warm_up.exercise_id)
        if w is None:
            v.append(Violation(rule="catalog", message="warm-up: unknown exercise id"))
        else:
            if set(w.equipment) - available_equipment:
                v.append(Violation(rule="equipment", message="warm-up: equipment unavailable"))
            if (
                w.id in excluded_exercise_ids
                or set(w.tags) & excluded_tags
                or areas_hit(w.primary_muscles, excluded_body_areas)
            ):
                v.append(Violation(rule="restrictions", message="warm-up: excluded"))
            if w.level not in rules.LEVEL_ALLOWS[level]:
                v.append(Violation(rule="experience", message="warm-up: level too high"))
    return ValidationResult(passed=not v, violations=v)
