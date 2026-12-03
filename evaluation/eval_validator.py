"""Independent validator for the evaluation (brief §5).

Deliberately imports nothing from `app.planner`: every constant below is transcribed from
docs/planner-rules.md, so a bug in the planner's own validator cannot hide itself here. Works on
plain dicts (the JSON the API returns) and the raw catalog file.
"""

from __future__ import annotations

import json
from pathlib import Path

# ---- rules transcribed from docs/planner-rules.md (keep in sync by hand; tests cross-check) ----
WARM_UP_SECONDS = 3 * 60
TRANSITION_SECONDS = 60
REST_SECONDS = {"beginner": 60, "intermediate": 75}
SECONDS_PER_REP = {"compound": 4, "isolation": 3}  # None mechanic counts as compound
HOLD_SECONDS = {"beginner": 30, "intermediate": 45}
REPS = {"beginner": 10, "intermediate": 12}
CORE_REPS = {"beginner": 12, "intermediate": 15}
MIN_EXERCISES, MAX_EXERCISES = 3, 5
MIN_SETS, MAX_SETS = 2, 4
MIN_REPS, MAX_REPS = 5, 20
MIN_HOLD, MAX_HOLD = 15, 60
MAX_TOTAL_SETS = 18
MIN_MINUTES, MAX_MINUTES = 10, 90
LEVEL_ALLOWS = {"beginner": {"beginner"}, "intermediate": {"beginner", "intermediate"}}
USER_LEVELS = set(LEVEL_ALLOWS)
WARM_UP_PATTERNS = {"mobility", "conditioning"}
EQUIPMENT = {
    "bodyweight",
    "dumbbells",
    "bench",
    "mat",
    "kettlebells",
    "barbell",
    "bands",
    "pull_up_bar",
    "medicine_ball",
    "exercise_ball",
    "ez_curl_bar",
    "foam_roller",
    # #50: specific machines (photo recognition); each unlocks only its reviewed exercises
    "lat_pulldown_machine",
    "seated_row_machine",
    "leg_press_machine",
    "leg_extension_machine",
    "leg_curl_machine",
    "seated_leg_curl_machine",
    "chest_press_machine",
    "chest_fly_machine",
    "shoulder_press_machine",
    "arm_curl_machine",
    "seated_dip_machine",
    "dip_station",
    "smith_machine",
    # #53: implements and machines of the hand-reviewed import; each unlocks only its entries
    "weight_plate",
    "chains",
    "trap_bar",
    "suspension_trainer",
    "gymnastic_rings",
    "battle_rope",
    "climbing_rope",
    "sled",
    "plyo_box",
    "cones",
    "towel",
    "ab_roller",
    "wrist_roller",
    "balance_board",
    "heavy_bag",
    "dip_belt",
    "neck_harness",
    "atlas_stone",
    "axle_bar",
    "keg",
    "strongman_log",
    "sandbag",
    "tire",
    "sledgehammer",
    "yoke",
    "rickshaw_frame",
    "cable_station",
    "cable_crossover_station",
    "hack_squat_machine",
    "standing_calf_raise_machine",
    "seated_calf_raise_machine",
    "ab_crunch_machine",
    "triceps_extension_machine",
    "incline_chest_press_machine",
    "decline_chest_press_machine",
    "high_row_machine",
    "lever_row_machine",
    "t_bar_row_machine",
    "rear_delt_fly_machine",
    "standing_leg_curl_machine",
    "leverage_shrug_machine",
    "glute_ham_developer",
    "back_extension_bench",
    # #54: cardio machines, kit and the outdoors flag
    "stationary_bike",
    "treadmill",
    "elliptical",
    "rowing_machine",
    "stair_climber",
    "jump_rope",
    "bicycle",
    "skates",
    "outdoors",
}
NECK_MAX_PER_PLAN = 1  # #53: neck is an accessory block — one exercise, placed last
# #54: cardio is a duration, never sets and reps (docs/planner-rules.md §13)
CARDIO_PATTERNS = {"cardio"}
CARDIO_SESSION_MINUTES = (5, 60)
CARDIO_BLOCK_MINUTES = (5, 10)
CARDIO_BLOCK_MIN_BUDGET = 30
TAGS = {
    "overhead",
    "jump",
    "floor",
    "spinal_flexion",
    "rotation",
    "single_leg",
    "inverted",
    "bent_over",
}
# #87: body areas to rest → the catalog's primary-muscle strings (docs/planner-rules.md §14).
# An exercise is out when ANY of its primary muscles is in a rested area; secondary muscles do
# not count. Transcribed by hand from app/catalog/body_areas.py; a test cross-checks the two.
BODY_AREAS = {
    "neck": {"neck"},
    "shoulders": {"shoulders"},
    "chest": {"chest"},
    "upper_back": {"middle back", "lats", "traps"},
    "lower_back": {"lower back"},
    "core": {"abdominals"},
    "arms": {"biceps", "triceps", "forearms"},
    "hips": {"adductors", "abductors"},
    "quads": {"quadriceps"},
    "hamstrings": {"hamstrings"},
    "glutes": {"glutes"},
    "calves": {"calves"},
}


def rested_muscles(areas) -> set[str]:
    """The primary-muscle strings the excluded body areas cover."""
    out: set[str] = set()
    for a in areas:
        out |= BODY_AREAS[a]
    return out


def excluded_areas_of(inp: dict) -> set[str]:
    return set(inp.get("excluded_body_areas") or [])

ROOT = Path(__file__).resolve().parents[1]
CATALOG_FILE = ROOT / "data" / "sample" / "exercises.json"


def load_catalog(path: Path = CATALOG_FILE) -> dict[str, dict]:
    data = json.loads(path.read_text())
    return {e["id"]: e for e in data["exercises"]}


def is_main_feasible(
    ex: dict,
    equipment: set[str],
    level: str,
    excluded_ids: set[str],
    excluded_tags: set[str],
    rested: set[str] = frozenset(),  # #87: primary muscles of the rested body areas
) -> bool:
    return (
        set(ex["equipment"]) <= equipment
        and ex["level"] in LEVEL_ALLOWS[level]
        and ex["id"] not in excluded_ids
        and not (set(ex["tags"]) & excluded_tags)
        and not (set(ex.get("primary_muscles", ())) & rested)
        and ex["pattern"] not in WARM_UP_PATTERNS
        and ex["pattern"] not in CARDIO_PATTERNS
    )


def feasible_cardio(
    catalog: dict[str, dict],
    equipment: set[str],
    level: str,
    excluded_ids: set[str],
    excluded_tags: set[str],
    rested: set[str] = frozenset(),
) -> list[dict]:
    """#54: the cardio exercises the location, level and restrictions allow."""
    return [
        e
        for e in catalog.values()
        if e["pattern"] in CARDIO_PATTERNS
        and set(e["equipment"]) <= equipment
        and e["level"] in LEVEL_ALLOWS[level]
        and e["id"] not in excluded_ids
        and not set(e["tags"]) & excluded_tags
        and not set(e.get("primary_muscles", ())) & rested
    ]


def feasible_main(
    catalog: dict[str, dict],
    equipment: set[str],
    level: str,
    excluded_ids: set[str],
    excluded_tags: set[str],
    rested: set[str] = frozenset(),
) -> list[dict]:
    return [
        e
        for e in catalog.values()
        if is_main_feasible(e, equipment, level, excluded_ids, excluded_tags, rested)
    ]


def work_rest_transition(
    ex: dict, sets: int, reps: int | None, hold: int | None, level: str
) -> tuple[int, int, int]:
    if hold is not None:
        work = sets * hold
    else:
        spr = SECONDS_PER_REP.get(ex.get("mechanic") or "compound", SECONDS_PER_REP["compound"])
        work = sets * (reps or 0) * spr
    return work, (sets - 1) * REST_SECONDS[level], TRANSITION_SECONDS


def documented_prescription(ex: dict, level: str) -> tuple[int | None, int | None]:
    """(reps, hold) the rules would prescribe for this exercise (docs §4)."""
    if ex.get("force") == "static":
        return None, HOLD_SECONDS[level]
    return (CORE_REPS if ex["pattern"] == "core" else REPS)[level], None


def two_set_seconds(ex: dict, level: str) -> int:
    reps, hold = documented_prescription(ex, level)
    return sum(work_rest_transition(ex, MIN_SETS, reps, hold, level))


def minimum_seconds(feasible: list[dict], level: str) -> int | None:
    """Cheapest rule-compliant workout: warm-up + the 3 cheapest exercises at 2 sets (at most
    one of them a neck exercise, docs §12)."""
    if len(feasible) < MIN_EXERCISES:
        return None
    ordered = sorted(feasible, key=lambda e: two_set_seconds(e, level))
    costs: list[int] = []
    neck = 0
    for e in ordered:
        if e["pattern"] == "neck":
            if neck >= NECK_MAX_PER_PLAN:
                continue
            neck += 1
        costs.append(two_set_seconds(e, level))
    if len(costs) < MIN_EXERCISES:
        return None
    return WARM_UP_SECONDS + sum(costs[:MIN_EXERCISES])


def feasibility(catalog: dict[str, dict], inp: dict) -> dict:
    """Ground truth for 'feasible-case coverage' from the scenario input alone."""
    level = inp["level"]
    if level not in USER_LEVELS or not MIN_MINUTES <= inp["minutes"] <= MAX_MINUTES:
        return {
            "feasible": False,
            "reason": "invalid_input",
            "n_feasible": 0,
            "minimum_seconds": None,
        }
    equipment = set(inp["equipment"]) | {"bodyweight"}
    rested = rested_muscles(excluded_areas_of(inp))  # #87
    if inp.get("goal") == "cardio":  # #54: one cardio block after the warm-up
        options = feasible_cardio(
            catalog,
            equipment,
            level,
            set(inp["excluded_exercise_ids"]),
            set(inp["excluded_tags"]),
            rested,
        )
        if not options:
            return {
                "feasible": False,
                "reason": "no_cardio_option",
                "n_feasible": 0,
                "minimum_seconds": None,
            }
        minimum = WARM_UP_SECONDS + CARDIO_SESSION_MINUTES[0] * 60 + TRANSITION_SECONDS
        ok = minimum <= inp["minutes"] * 60
        return {
            "feasible": ok,
            "reason": None if ok else "time_budget_too_small",
            "n_feasible": len(options),
            "minimum_seconds": minimum,
        }
    main = feasible_main(
        catalog,
        equipment,
        level,
        set(inp["excluded_exercise_ids"]),
        set(inp["excluded_tags"]),
        rested,
    )
    minimum = minimum_seconds(main, level)
    if not main:
        return {
            "feasible": False,
            "reason": "no_feasible_exercises",
            "n_feasible": 0,
            "minimum_seconds": None,
        }
    if minimum is None:
        return {
            "feasible": False,
            "reason": "too_few_feasible_exercises",
            "n_feasible": len(main),
            "minimum_seconds": None,
        }
    ok = minimum <= inp["minutes"] * 60
    return {
        "feasible": ok,
        "reason": None if ok else "time_budget_too_small",
        "n_feasible": len(main),
        "minimum_seconds": minimum,
    }


def validate(plan: dict, catalog: dict[str, dict], inp: dict) -> list[str]:
    """Violations of the documented hard rules for a returned plan (empty list = compliant)."""
    v: list[str] = []
    level = inp["level"]
    if level not in USER_LEVELS:
        return [f"experience: unsupported level {level}"]
    equipment = set(inp["equipment"]) | {"bodyweight"}
    excluded_ids = set(inp["excluded_exercise_ids"])
    excluded_tags = set(inp["excluded_tags"])
    rested = rested_muscles(excluded_areas_of(inp))  # #87
    exercises = plan.get("exercises", [])
    cardio_goal = inp.get("goal") == "cardio"
    cardio_at = [
        i
        for i, ex in enumerate(exercises)
        if (catalog.get(ex.get("exercise_id")) or {}).get("pattern") in CARDIO_PATTERNS
    ]
    strength_n = len(exercises) - len(cardio_at)
    if cardio_goal:
        if len(exercises) != 1 or len(cardio_at) != 1:
            v.append("volume: a cardio session is exactly one cardio block")
    else:
        if not MIN_EXERCISES <= strength_n <= MAX_EXERCISES:
            v.append(f"volume: {strength_n} exercises (allowed {MIN_EXERCISES}-{MAX_EXERCISES})")
        if len(cardio_at) > 1:
            v.append("volume: at most one cardio block")
        if cardio_at and cardio_at[-1] != len(exercises) - 1:
            v.append("volume: a cardio block must be the last exercise")
        if cardio_at and inp["minutes"] < CARDIO_BLOCK_MIN_BUDGET:
            v.append(f"volume: a cardio block needs a budget of {CARDIO_BLOCK_MIN_BUDGET} min")
    total = WARM_UP_SECONDS if plan.get("warm_up", {}).get("minutes") else 0
    total_sets = 0
    seen: set[str] = set()
    for ex in exercises:
        eid = ex.get("exercise_id")
        cat = catalog.get(eid)
        if cat is None:
            v.append(f"catalog: {eid} not in catalog")
            continue
        if eid in seen:
            v.append(f"volume: {eid} repeated")
        seen.add(eid)
        if cat["pattern"] in WARM_UP_PATTERNS:
            v.append(f"catalog: {eid} is a warm-up-only pattern")
        missing = set(cat["equipment"]) - equipment
        if missing:
            v.append(f"equipment: {eid} needs {sorted(missing)}")
        if cat["level"] not in LEVEL_ALLOWS[level]:
            v.append(f"experience: {eid} is {cat['level']} for a {level}")
        if eid in excluded_ids:
            v.append(f"restrictions: {eid} explicitly excluded")
        hit = set(cat["tags"]) & excluded_tags
        if hit:
            v.append(f"restrictions: {eid} has excluded tag(s) {sorted(hit)}")
        worked = set(cat.get("primary_muscles", ())) & rested
        if worked:
            v.append(f"restrictions: {eid} works rested body area muscle(s) {sorted(worked)}")
        sets, reps, hold = ex.get("sets"), ex.get("reps"), ex.get("hold_seconds")
        duration = ex.get("duration_seconds")
        if cat["pattern"] in CARDIO_PATTERNS:  # #54: a duration and nothing else
            if not isinstance(duration, int) or reps is not None or hold is not None:
                v.append(f"volume: {eid} cardio must have duration_seconds only")
                continue
            if sets != 1:
                v.append(f"volume: {eid} a cardio block is one set")
            lo, hi = CARDIO_SESSION_MINUTES if cardio_goal else CARDIO_BLOCK_MINUTES
            if not lo * 60 <= duration <= hi * 60:
                v.append(f"volume: {eid} duration={duration}s (allowed {lo}-{hi} min)")
            total += duration + TRANSITION_SECONDS
            continue
        if duration is not None:
            v.append(f"volume: {eid} only a cardio exercise has a duration")
        if not isinstance(sets, int) or not MIN_SETS <= sets <= MAX_SETS:
            v.append(f"volume: {eid} sets={sets} (allowed {MIN_SETS}-{MAX_SETS})")
            continue
        if (reps is None) == (hold is None):
            v.append(f"volume: {eid} must have exactly one of reps/hold_seconds")
            continue
        if reps is not None and not MIN_REPS <= reps <= MAX_REPS:
            v.append(f"volume: {eid} reps={reps} (allowed {MIN_REPS}-{MAX_REPS})")
        if hold is not None and not MIN_HOLD <= hold <= MAX_HOLD:
            v.append(f"volume: {eid} hold={hold}s (allowed {MIN_HOLD}-{MAX_HOLD})")
        total_sets += sets
        total += sum(work_rest_transition(cat, sets, reps, hold, level))
    if total_sets > MAX_TOTAL_SETS:
        v.append(f"volume: {total_sets} total sets > {MAX_TOTAL_SETS}")
    strength = [ex for i, ex in enumerate(exercises) if i not in cardio_at]
    neck_at = [
        i
        for i, ex in enumerate(strength)
        if (catalog.get(ex.get("exercise_id")) or {}).get("pattern") == "neck"
    ]
    if len(neck_at) > NECK_MAX_PER_PLAN:
        v.append(f"volume: {len(neck_at)} neck exercises > {NECK_MAX_PER_PLAN}")
    if neck_at and neck_at[-1] != len(strength) - 1:
        v.append("volume: a neck exercise must be the last strength exercise")
    budget = inp["minutes"] * 60
    if total > budget:
        v.append(f"duration: recomputed {total}s > budget {budget}s")
    wid = plan.get("warm_up", {}).get("exercise_id")
    if wid is not None:
        w = catalog.get(wid)
        if w is None:
            v.append("catalog: warm-up id not in catalog")
        else:
            if set(w["equipment"]) - equipment:
                v.append("equipment: warm-up needs unavailable equipment")
            if (
                wid in excluded_ids
                or set(w["tags"]) & excluded_tags
                or set(w.get("primary_muscles", ())) & rested
            ):
                v.append("restrictions: warm-up excluded")
            if w["level"] not in LEVEL_ALLOWS[level]:
                v.append("experience: warm-up level too high")
    return v
