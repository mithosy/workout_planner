"""Baseline-v2 measurements (issue #46): what the frozen v1 metrics do not cover.

Everything here works on the plain dicts the runner already records and on the raw catalog file
through `eval_validator`, so none of it trusts the planner's own counters. Per scenario:

* constraint violations by rule (equipment, experience, restrictions, volume, duration, catalog);
* eligible-exercise coverage: how many catalog exercises the scenario could use, by pattern;
* plan completeness: distinct patterns and movement families covered, time budget met;
* variety across repeated sessions: the planner is run K times for the same scenario, each plan
  becoming the most recent session of the next call, and consecutive plans are compared.

Generation time is measured by the runner and kept out of the compared files.
"""

from __future__ import annotations

from collections.abc import Callable

import eval_validator as ev

VARIETY_SESSIONS = 4  # plans generated in a row per scenario (first + three follow-ups)
HISTORY_WINDOW = 3
MAIN_PATTERNS = [
    "squat",
    "lunge",
    "hinge",
    "push_horizontal",
    "push_vertical",
    "pull_horizontal",
    "pull_vertical",
    "core",
    "arms",
    "shoulders",
    "calves",
    "neck",  # #53
]
# a balanced session touches these five families (docs/planner-rules.md §2 priority list)
FAMILIES = {
    "knee": {"squat", "lunge"},
    "hip": {"hinge"},
    "push": {"push_horizontal", "push_vertical"},
    "pull": {"pull_horizontal", "pull_vertical"},
    "core": {"core"},
}
RULES = ("equipment", "experience", "restrictions", "volume", "duration", "catalog")


def violations_by_rule(violations: list[str] | None) -> dict[str, int]:
    out = dict.fromkeys(RULES, 0)
    for v in violations or []:
        rule = v.split(":", 1)[0]
        out[rule if rule in out else "catalog"] += 1
    return out


def coverage(eval_catalog: dict[str, dict], inp: dict) -> dict:
    """Eligible exercises for the scenario, independently of the planner."""
    level = inp["level"]
    if level not in ev.USER_LEVELS:
        return {
            "catalog_size": len(eval_catalog),
            "eligible": 0,
            "eligible_share": 0.0,
            "by_pattern": {},
            "patterns_available": 0,
            "families_available": 0,
            "warm_up_options": 0,
        }
    equipment = set(inp["equipment"]) | {"bodyweight"}
    main = ev.feasible_main(
        eval_catalog, equipment, level, set(inp["excluded_exercise_ids"]), set(inp["excluded_tags"])
    )
    by_pattern: dict[str, int] = {}
    for e in main:
        by_pattern[e["pattern"]] = by_pattern.get(e["pattern"], 0) + 1
    warm = [
        e
        for e in eval_catalog.values()
        if e["pattern"] in ev.WARM_UP_PATTERNS
        and set(e["equipment"]) <= equipment
        and e["level"] in ev.LEVEL_ALLOWS[level]
        and e["id"] not in set(inp["excluded_exercise_ids"])
        and not set(e["tags"]) & set(inp["excluded_tags"])
    ]
    present = set(by_pattern)
    return {
        "catalog_size": len(eval_catalog),
        "eligible": len(main),
        "eligible_share": round(len(main) / len(eval_catalog), 4) if eval_catalog else 0.0,
        "by_pattern": dict(sorted(by_pattern.items())),
        "patterns_available": len(present),
        "families_available": sum(1 for members in FAMILIES.values() if present & members),
        "warm_up_options": len(warm),
    }


def completeness(
    plan: dict | None, eval_catalog: dict[str, dict], inp: dict, cov: dict
) -> dict | None:
    if not plan:
        return None
    patterns = [e["pattern"] for e in plan["exercises"]]
    distinct = set(patterns)
    families = sum(1 for members in FAMILIES.values() if distinct & members)
    budget = inp["minutes"] * 60
    total = plan["total_seconds"]
    n = len(patterns)
    return {
        "exercises": n,
        "distinct_patterns": len(distinct),
        "patterns_covered_share": round(len(distinct) / n, 4) if n else 0.0,
        "families_covered": families,
        "families_covered_of_available": (
            round(families / cov["families_available"], 4) if cov["families_available"] else None
        ),
        "warm_up_named": plan["warm_up"].get("exercise_id") is not None,
        "total_seconds": total,
        "budget_seconds": budget,
        "within_budget": total <= budget,
        "budget_utilisation": round(total / budget, 4) if budget else None,
    }


def variety(
    inp: dict,
    generate_plan: Callable[[list[list[str]]], list[str] | None],
    sessions: int = VARIETY_SESSIONS,
) -> dict | None:
    """Run the planner `sessions` times with a rolling history and compare consecutive plans.

    `generate_plan(recent_sessions)` returns the exercise ids of the plan, or None for no_plan.
    """
    history = [list(s) for s in inp["recent_sessions"]]
    plans: list[list[str]] = []
    for _ in range(sessions):
        ids = generate_plan(history[:HISTORY_WINDOW])
        if ids is None:
            break
        plans.append(ids)
        history = [ids] + history
    if len(plans) < 2:
        return None
    overlaps = []
    for a, b in zip(plans, plans[1:], strict=False):
        overlaps.append(len(set(a) & set(b)) / len(b) if b else 0.0)
    all_ids = [i for p in plans for i in p]
    return {
        "sessions": len(plans),
        "plans": plans,
        "mean_consecutive_overlap": round(sum(overlaps) / len(overlaps), 4),
        "max_consecutive_overlap": round(max(overlaps), 4),
        "distinct_exercises": len(set(all_ids)),
        "slots": len(all_ids),
        "distinct_share": round(len(set(all_ids)) / len(all_ids), 4),
        "identical_consecutive_plans": sum(
            1 for a, b in zip(plans, plans[1:], strict=False) if a == b
        ),
    }


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 4) if values else None


def summarise(records: list[dict]) -> dict:
    """Aggregate the v2 fields of a run's records (deterministic; no timing)."""
    plans = [r for r in records if r["outcome"] == "plan"]
    valid = [r for r in records if r["ground_truth"]["reason"] != "invalid_input"]
    cov = [r["coverage"] for r in valid]
    comp = [r["completeness"] for r in plans if r.get("completeness")]
    var = [r["variety"] for r in plans if r.get("variety")]
    by_rule = dict.fromkeys(RULES, 0)
    for r in plans:
        for rule, n in violations_by_rule(r["independent_violations"]).items():
            by_rule[rule] += n
    return {
        "scenarios": len(records),
        "plans_returned": len(plans),
        "no_plans": sum(1 for r in records if r["outcome"] == "no_plan"),
        "feasible_per_ground_truth": sum(1 for r in records if r["ground_truth"]["feasible"]),
        "constraint_violations": {
            "total": sum(by_rule.values()),
            "by_rule": by_rule,
            "plans_with_violations": sum(1 for r in plans if r["independent_violations"]),
        },
        "coverage": {
            "catalog_size": cov[0]["catalog_size"] if cov else None,
            "mean_eligible": _mean([c["eligible"] for c in cov]),
            "median_eligible": sorted(c["eligible"] for c in cov)[len(cov) // 2] if cov else None,
            "min_eligible": min((c["eligible"] for c in cov), default=None),
            "mean_eligible_share": _mean([c["eligible_share"] for c in cov]),
            "mean_patterns_available": _mean([c["patterns_available"] for c in cov]),
            "scenarios_with_all_five_families": sum(1 for c in cov if c["families_available"] == 5),
            "scenarios_with_a_warm_up_option": sum(1 for c in cov if c["warm_up_options"]),
        },
        "completeness": {
            "mean_distinct_patterns": _mean([c["distinct_patterns"] for c in comp]),
            "mean_patterns_covered_share": _mean([c["patterns_covered_share"] for c in comp]),
            "mean_families_covered": _mean([c["families_covered"] for c in comp]),
            "plans_covering_all_available_families": sum(
                1 for c in comp if c["families_covered_of_available"] == 1.0
            ),
            "plans_with_named_warm_up": sum(1 for c in comp if c["warm_up_named"]),
            "plans_within_budget": sum(1 for c in comp if c["within_budget"]),
            "mean_budget_utilisation": _mean([c["budget_utilisation"] for c in comp]),
        },
        "variety": {
            "scenarios_measured": len(var),
            "sessions_per_scenario": VARIETY_SESSIONS,
            "mean_consecutive_overlap": _mean([v["mean_consecutive_overlap"] for v in var]),
            "scenarios_with_identical_consecutive_plans": sum(
                1 for v in var if v["identical_consecutive_plans"]
            ),
            "mean_distinct_share": _mean([v["distinct_share"] for v in var]),
            "mean_distinct_exercises": _mean([v["distinct_exercises"] for v in var]),
        },
    }
