#!/usr/bin/env python
"""History experiment (issue #85): rules-with-history vs AI-without-history vs AI-with-history.

Run from the backend directory so the app's locked environment is used:

    cd backend
    uv run python ../evaluation/history_experiment.py                 # mock arms → mock/
    uv run python ../evaluation/history_experiment.py --estimate      # calls, tokens, cost; offline
    uv run python ../evaluation/history_experiment.py --live          # two live arms (needs key)
    uv run python ../evaluation/history_experiment.py --review-sheet [--live]   # blind sheet
    uv run python ../evaluation/history_experiment.py --score [--live]          # join scores
    uv run python ../evaluation/history_experiment.py --check         # mock arms reproduce

Scenarios: `scenarios.history.v1.json` (12, frozen). Arms (docs/evaluation-audit.md §B2,
rubric §6):

    rules_history       the shipped baseline — recent sessions + the load-progression rule
    ai_nohistory        live model, recent_sessions and load_hints stripped (also from its fallback)
    ai_history          live model, hybrid mode as shipped
    ai_nohistory_mock / ai_history_mock   the same two paths with the deterministic mock provider:
                        a harness check for CI, NEVER a result

Every record carries the independent validator's verdict, the history-awareness numbers, the
load suggestions the user would have seen (the route's `suggest()` applied to the plan), the
model's rationale and dropped ids, and — live arms only — latency and token usage. Scoring reads
only these files; the human sheet carries no arm labels.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import platform
import random
import re
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parent
ROOT = EVAL_DIR.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(EVAL_DIR))

import eval_validator as ev  # noqa: E402

from app.ai.factory import live_provider_from_settings  # noqa: E402
from app.ai.provider import OPENAI_REASONING_HEADROOM, MockProvider  # noqa: E402
from app.ai.reranker import build_request, make_reranker  # noqa: E402
from app.catalog.loader import load_catalog  # noqa: E402
from app.catalog.schema import Equipment, Level  # noqa: E402
from app.planner import rules  # noqa: E402
from app.planner.engine import filter_catalog, generate  # noqa: E402
from app.planner.models import PlannerInput  # noqa: E402
from app.planner.progression import LastPerformance, PastSet, gear_for, hint_from, suggest  # noqa: E402

SCENARIOS_FILE = EVAL_DIR / "scenarios.history.v1.json"
CATALOG_FILE = ROOT / "data" / "sample" / "exercises.json"
OUT_DIR = EVAL_DIR / "history_experiment"
PRICING_FILE = EVAL_DIR / "equipment_recognition" / "pricing.json"
REVIEW_SEED = 85
RULES_ARM = "rules_history"
LIVE_ARMS = ("ai_nohistory", "ai_history")
MOCK_ARMS = ("ai_nohistory_mock", "ai_history_mock")
ALL_ARMS = (RULES_ARM, *LIVE_ARMS, *MOCK_ARMS)
COMPARED_FILES = ("per_scenario.json", "summary.json")
CHARS_PER_TOKEN = 4.0  # rough estimate for English JSON; stated in every estimate
SCHEMA_OVERHEAD_TOKENS = 160  # the JSON schema / structured-output framing per request
CRITERIA = ("relevance", "variety", "practicality", "history_awareness", "progression")


# --- helpers ------------------------------------------------------------------------------------


def load_scenarios(path: Path = SCENARIOS_FILE) -> dict:
    return json.loads(path.read_text())


def hints_from_history(load_history: dict) -> dict:
    """The app's own rule (`progression.hint_from`) applied to the scenario's last performances."""
    hints = {}
    known = load_catalog(CATALOG_FILE).by_id()
    for eid, last in load_history.items():
        hint = hint_from(
            LastPerformance(
                planned_reps=last.get("planned_reps"),
                sets=[PastSet(**s) for s in last["sets"]],
            ),
            (gear_for(known[eid].equipment) if eid in known else None) or "free",  # #90
        )
        if hint is not None:
            hints[eid] = hint
    return hints


def working_weights(load_history: dict) -> dict[str, float]:
    return {
        eid: max(s["weight_kg"] for s in last["sets"] if s.get("weight_kg"))
        for eid, last in load_history.items()
        if any(s.get("weight_kg") for s in last["sets"])
    }


def planner_input(inp: dict, strip_history: bool) -> PlannerInput:
    hints = {} if strip_history else hints_from_history(inp.get("load_history", {}))
    return PlannerInput(
        available_equipment={Equipment(e) for e in inp["equipment"]} | {Equipment.bodyweight},
        minutes=inp["minutes"],
        level=Level(inp["level"]),
        excluded_exercise_ids=set(inp["excluded_exercise_ids"]),
        excluded_tags=set(inp["excluded_tags"]),
        recent_sessions=[] if strip_history else [list(s) for s in inp["recent_sessions"]],
        seed=inp["seed"],
        load_hints=hints,
    )


def arm_kind(arm: str) -> tuple[str, bool, bool]:
    """(mode, strip_history, live) for an arm name."""
    if arm == RULES_ARM:
        return "rules", False, False
    if arm not in LIVE_ARMS + MOCK_ARMS:
        raise SystemExit(f"unknown arm {arm}; choose from {', '.join(ALL_ARMS)}")
    return "hybrid", arm.startswith("ai_nohistory"), not arm.endswith("_mock")


def _sign(x: float) -> int:
    return (x > 0) - (x < 0)


_LOADS_RE = re.compile(
    r"AI load suggestions: (\d+) kept within one step of the progression rule, (\d+) dropped"
)


def history_metrics(plan_ids: list[str], inp: dict, eval_catalog: dict) -> dict | None:
    """Overlap with the recent sessions, next to the alternatives that existed (rubric §6.1)."""
    recent = inp["recent_sessions"]
    if not recent or not plan_ids:
        return None
    last, window = set(recent[0]), set().union(*map(set, recent))
    feasible = ev.feasible_main(
        eval_catalog,
        set(inp["equipment"]) | {"bodyweight"},
        inp["level"],
        set(inp["excluded_exercise_ids"]),
        set(inp["excluded_tags"]),
    )
    feasible_ids = {ex["id"] for ex in feasible}
    last_patterns = {eval_catalog[i]["pattern"] for i in last if i in eval_catalog}
    plan_patterns = [eval_catalog[i]["pattern"] for i in plan_ids if i in eval_catalog]
    feasible_patterns = {ex["pattern"] for ex in feasible}
    n = len(plan_ids)
    return {
        "plan_size": n,
        "in_last_session": sum(1 for i in plan_ids if i in last),
        "overlap_last": round(sum(1 for i in plan_ids if i in last) / n, 4),
        "in_window": sum(1 for i in plan_ids if i in window),
        "overlap_window": round(sum(1 for i in plan_ids if i in window) / n, 4),
        "feasible_alternatives_outside_last": len(feasible_ids - last),
        "feasible_alternatives_outside_window": len(feasible_ids - window),
        "repeated_last_patterns": sum(1 for p in plan_patterns if p in last_patterns),
        "last_session_patterns": sorted(last_patterns),
        "other_patterns_feasible": len(feasible_patterns - last_patterns),
    }


def progression_metrics(res, inp: dict, strip_history: bool) -> dict:
    """What the user would have seen next to each plan exercise, and how the AI used its band."""
    hints = {} if strip_history else hints_from_history(inp.get("load_history", {}))
    working = working_weights(inp.get("load_history", {}))
    rows = []
    agree = disagree = 0
    for ex in res.plan.exercises:
        hint = hints.get(ex.exercise_id)
        ai_kg = res.ai_loads.get(ex.exercise_id)
        shown = suggest(hint, gear_for(ex.equipment), ex.reps, ai_kg)
        row = {
            "exercise_id": ex.exercise_id,
            "hint_kg": hint.rule_kg if hint else None,
            "hint_change": hint.change if hint else None,
            "shown_kg": shown.weight_kg if shown else None,
            "shown_change": shown.change if shown else None,
            "shown_source": shown.source if shown else None,
            "ai_kg": ai_kg,
            "direction_agrees": None,
        }
        if hint and ai_kg is not None and ex.exercise_id in working:
            w = working[ex.exercise_id]
            row["direction_agrees"] = _sign(ai_kg - w) == _sign(hint.rule_kg - w)
            agree += row["direction_agrees"]
            disagree += not row["direction_agrees"]
        rows.append(row)
    kept, dropped = len(res.ai_loads), None
    for line in res.explanation:
        m = _LOADS_RE.search(line)
        if m:
            kept, dropped = int(m.group(1)), int(m.group(2))
    return {
        "history_has_loads": bool(working),
        "hinted_in_plan": sum(1 for r in rows if r["hint_kg"] is not None),
        "loads_shown": sum(1 for r in rows if r["shown_kg"] is not None),
        "first_time_notes": sum(1 for r in rows if r["shown_change"] == "start"),
        "ai_loads_kept": kept,
        "ai_loads_dropped": dropped,
        "direction_agree": agree,
        "direction_disagree": disagree,
        "per_exercise": rows,
    }


# --- one scenario, one arm ----------------------------------------------------------------------


def run_scenario(scenario: dict, arm: str, catalog, eval_catalog: dict, provider) -> dict:
    mode, strip, live = arm_kind(arm)
    inp = scenario["input"]
    rec: dict = {
        "id": scenario["id"],
        "title": scenario["title"],
        "arm": arm,
        "input": inp,
        "expected": scenario["expected"],
        "history_stripped": strip,
        "outcome": None,
        "actual_mode": None,
        "no_plan_reason": None,
        "plan": None,
        "independent_violations": None,
        "ai": None,
        "candidates_sent": None,
        "history": None,
        "progression": None,
        "latency_ms": None,
        "usage": None,
        "error": None,
    }
    try:
        pinp = planner_input(inp, strip)
        rec["candidates_sent"] = (
            len(filter_catalog(catalog, pinp).main) if mode == "hybrid" else None
        )
        reranker = make_reranker(provider) if mode == "hybrid" else None
        if provider is not None and hasattr(provider, "last_usage"):
            provider.last_usage = None
        started = time.perf_counter()
        res = generate(catalog, pinp, requested_mode=mode, reranker=reranker)
        wall_ms = int((time.perf_counter() - started) * 1000)
    except Exception as exc:  # the metric counts these; never hide them
        rec["outcome"] = "unhandled_error"
        rec["error"] = f"{type(exc).__name__}: {exc}"[:300]
        return rec
    rec["outcome"] = res.status
    rec["actual_mode"] = res.actual_mode
    ai = res.ai.model_dump(mode="json")
    latency = ai.pop("latency_ms", None)
    if live:
        rec["latency_ms"] = {"provider_call": latency, "generate_wall": wall_ms}
        rec["usage"] = getattr(provider, "last_usage", None)
    rec["ai"] = ai
    if res.status == "no_plan":
        rec["no_plan_reason"] = res.no_plan.reason_code
        return rec
    plan = res.plan.model_dump(mode="json")
    rec["plan"] = {
        "warm_up": plan["warm_up"],
        "exercises": [
            {k: e[k] for k in ("exercise_id", "pattern", "sets", "reps", "hold_seconds")}
            for e in plan["exercises"]
        ],
        "estimated_minutes": plan["estimated_minutes"],
        "total_seconds": plan["time"]["total_seconds"],
    }
    rec["independent_violations"] = ev.validate(plan, eval_catalog, inp)
    plan_ids = [e["exercise_id"] for e in rec["plan"]["exercises"]]
    rec["history"] = history_metrics(plan_ids, inp, eval_catalog)
    rec["progression"] = progression_metrics(res, inp, strip)
    return rec


# --- an arm -------------------------------------------------------------------------------------


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 4) if values else None


def _nearest_rank(values: list[int], pct: float) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(1, math.ceil(pct / 100 * len(ordered))) - 1]


def summarise(records: list[dict], arm: str) -> dict:
    mode, strip, live = arm_kind(arm)
    n = len(records)
    plans = [r for r in records if r["outcome"] == "plan"]
    with_history = [r for r in plans if r["history"]]
    fallbacks = [r for r in records if r["actual_mode"] == "rules_fallback"]
    reasons: dict[str, int] = {}
    for r in fallbacks:
        key = (r["ai"] or {}).get("fallback_reason") or "?"
        reasons[key] = reasons.get(key, 0) + 1
    prog = [r["progression"] for r in plans if r["progression"]]
    summary: dict = {
        "arm": arm,
        "mode": mode,
        "history_stripped": strip,
        "live": live,
        "quality_evaluated": live,
        "note": (
            "real model; see run_meta.json for model, prompt and settings"
            if live
            else (
                "mock provider: harness check only — NOT a result"
                if mode == "hybrid"
                else "rules baseline"
            )
        ),
        "scenarios": n,
        "defined_outcomes": sum(1 for r in records if r["outcome"] in ("plan", "no_plan")),
        "unhandled_errors": [r["id"] for r in records if r["outcome"] == "unhandled_error"],
        "plans": len(plans),
        "no_plans": sum(1 for r in records if r["outcome"] == "no_plan"),
        "expected_outcome_matched": sum(
            1 for r in records if r["outcome"] == r["expected"]["outcome"]
        ),
        "violations_total": sum(len(r["independent_violations"] or []) for r in plans),
        "plans_with_violations": sum(1 for r in plans if r["independent_violations"]),
        "history": {
            "scenarios_with_history_and_plan": len(with_history),
            "mean_overlap_last": _mean([r["history"]["overlap_last"] for r in with_history]),
            "mean_overlap_window": _mean([r["history"]["overlap_window"] for r in with_history]),
            "mean_repeated_last_patterns": _mean(
                [r["history"]["repeated_last_patterns"] for r in with_history]
            ),
            "plans_repeating_a_last_session_exercise": sum(
                1 for r in with_history if r["history"]["in_last_session"]
            ),
            "plans_with_alternatives_outside_last_ge_plan_size": sum(
                1
                for r in with_history
                if r["history"]["feasible_alternatives_outside_last"] >= r["history"]["plan_size"]
            ),
        },
        "progression": {
            "scenarios_with_loads_in_history": sum(1 for p in prog if p["history_has_loads"]),
            "hinted_exercises_in_plans": sum(p["hinted_in_plan"] for p in prog),
            "loads_shown": sum(p["loads_shown"] for p in prog),
            "first_time_notes": sum(p["first_time_notes"] for p in prog),
            "ai_loads_kept": sum(p["ai_loads_kept"] for p in prog),
            "ai_loads_dropped": sum(p["ai_loads_dropped"] or 0 for p in prog),
            "direction_agree": sum(p["direction_agree"] for p in prog),
            "direction_disagree": sum(p["direction_disagree"] for p in prog),
        },
    }
    if mode == "hybrid":
        summary["ai"] = {
            "ai_used": sum(1 for r in records if r["actual_mode"] == "hybrid"),
            "fallbacks": len(fallbacks),
            "fallback_rate": round(len(fallbacks) / n, 4) if n else None,
            "fallback_reasons": dict(sorted(reasons.items())),
            "ids_dropped_by_rules": sum(
                len((r["ai"] or {}).get("dropped_ids", [])) for r in records
            ),
            "mean_candidates_sent": _mean(
                [r["candidates_sent"] for r in records if r["candidates_sent"]]
            ),
            "violations_after_ai_order": sum(
                1 for r in plans if r["actual_mode"] == "hybrid" and r["independent_violations"]
            ),
        }
    if live:
        calls = [
            r["latency_ms"]["provider_call"]
            for r in records
            if r["latency_ms"] and r["latency_ms"]["provider_call"] is not None
        ]
        usage = [r["usage"] for r in records if r["usage"]]
        summary["latency_ms"] = {
            "calls": len(calls),
            "median": _nearest_rank(calls, 50),
            "p95": _nearest_rank(calls, 95),
            "max": max(calls) if calls else None,
        }
        summary["usage"] = {
            "calls_with_usage": len(usage),
            "input_tokens": sum(u.get("input_tokens") or 0 for u in usage),
            "output_tokens": sum(u.get("output_tokens") or 0 for u in usage),
        }
    return summary


def _git_commit() -> str | None:
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, cwd=ROOT, check=True
        ).stdout.strip()
    except Exception:  # noqa: BLE001 — provenance only
        return None


def run_arm(
    arm: str, out_root: Path, provider=None, allow_live: bool = False
) -> tuple[list[dict], dict]:
    from app.config import get_settings

    settings = get_settings()
    mode, strip, live = arm_kind(arm)
    doc = load_scenarios()
    catalog = load_catalog(CATALOG_FILE)
    eval_catalog = ev.load_catalog(CATALOG_FILE)
    if live and not allow_live:
        raise SystemExit(
            f"{arm} is a live (paid) arm: run it only through the CLI with --live after --estimate"
        )
    if mode == "hybrid" and provider is None:
        if live:
            if not settings.ai_api_key:
                raise SystemExit(
                    "--live needs AWP_AI_API_KEY in backend/.env (owner authorisation)."
                )
            provider = live_provider_from_settings(settings)
        else:
            provider = MockProvider()
    started = datetime.now(UTC)
    records = [run_scenario(s, arm, catalog, eval_catalog, provider) for s in doc["scenarios"]]
    summary = summarise(records, arm)
    meta = {
        "arm": arm,
        "started_at": started.isoformat(),
        "finished_at": datetime.now(UTC).isoformat(),
        "scenarios_file": SCENARIOS_FILE.name,
        "scenarios_sha256": hashlib.sha256(SCENARIOS_FILE.read_bytes()).hexdigest(),
        "scenarios_version": doc["version"],
        "catalog_file": str(CATALOG_FILE.relative_to(ROOT)),
        "catalog_source_commit": catalog.provenance.commit,
        "catalog_count": catalog.provenance.count,
        "git_commit": _git_commit(),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "ai": None
        if mode == "rules"
        else {
            "provider": getattr(provider, "name", "mock"),
            "model": getattr(provider, "model", "mock-reverse-order"),
            "prompt_versions_seen": sorted(
                {(r["ai"] or {}).get("prompt_version") for r in records if r["ai"]} - {None}
            ),
            "timeout_seconds": settings.ai_timeout_seconds if live else None,
            "settings": {"effort": "low", "max_retries": 0, "store": False} if live else None,
            "history_stripped": strip,
        },
    }
    out = out_root / arm
    out.mkdir(parents=True, exist_ok=True)
    (out / "per_scenario.json").write_text(json.dumps(records, indent=2, sort_keys=True) + "\n")
    (out / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    (out / "run_meta.json").write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n")
    return records, summary


# --- comparison ---------------------------------------------------------------------------------


def comparison(out_root: Path, arms: list[str]) -> str:
    summaries = {a: json.loads((out_root / a / "summary.json").read_text()) for a in arms}
    (out_root / "comparison.json").write_text(
        json.dumps(summaries, indent=2, sort_keys=True) + "\n"
    )
    synthetic = any(not s["live"] and s["mode"] == "hybrid" for s in summaries.values())
    lines = ["# History experiment — arms side by side\n"]
    if synthetic:
        lines.append("> **Contains MOCK arms**: harness check only; mock rows are not results.\n")
    lines.append(
        "| arm | plans / no_plans | violations | expected matched | AI used / fallback (rate) | "
        "overlap last · window (n) | repeated last patterns | hinted / loads shown | "
        "AI loads kept / dropped | direction agree / disagree | latency p50 / p95 ms | "
        "tokens in / out |\n|---|---|---|---|---|---|---|---|---|---|---|---|"
    )
    for a, s in summaries.items():
        h, p, ai = s["history"], s["progression"], s.get("ai") or {}
        lat, use = s.get("latency_ms") or {}, s.get("usage") or {}
        tag = " (mock)" if s["mode"] == "hybrid" and not s["live"] else ""
        ai_cell = f"{ai['ai_used']} / {ai['fallbacks']} ({ai['fallback_rate']})" if ai else "—"
        lat_cell = f"{lat.get('median')} / {lat.get('p95')}" if lat else "—"
        use_cell = f"{use.get('input_tokens')} / {use.get('output_tokens')}" if use else "—"
        lines.append(
            f"| {a}{tag} | {s['plans']} / {s['no_plans']} | {s['violations_total']} | "
            f"{s['expected_outcome_matched']}/{s['scenarios']} | {ai_cell} | "
            f"{h['mean_overlap_last']} · {h['mean_overlap_window']} "
            f"({h['scenarios_with_history_and_plan']}) | {h['mean_repeated_last_patterns']} | "
            f"{p['hinted_exercises_in_plans']} / {p['loads_shown']} | "
            f"{p['ai_loads_kept']} / {p['ai_loads_dropped']} | "
            f"{p['direction_agree']} / {p['direction_disagree']} | {lat_cell} | {use_cell} |"
        )
    lines.append(
        "\nOverlap = share of plan exercises that were in the most recent session (last) or in "
        "any of the last three (window), over scenarios with history and a plan; lower is better "
        "only where alternatives existed (per scenario in per_scenario.json → history). "
        "Direction = whether an AI load moved the same way as the rule relative to the last "
        "working weight."
    )
    text = "\n".join(lines) + "\n"
    (out_root / "comparison.md").write_text(text)
    return text


# --- estimate (no network) ----------------------------------------------------------------------


def estimate(arms: tuple[str, ...] = LIVE_ARMS) -> dict:
    from app.config import get_settings

    settings = get_settings()
    doc = load_scenarios()
    catalog = load_catalog(CATALOG_FILE)
    pricing = json.loads(PRICING_FILE.read_text())["models"]
    out: dict = {
        "assumptions": {
            "chars_per_token": CHARS_PER_TOKEN,
            "schema_overhead_tokens": SCHEMA_OVERHEAD_TOKENS,
            "max_output_tokens": 600,
            "openai_reasoning_headroom": OPENAI_REASONING_HEADROOM,
            "retries": 0,
            "note": (
                "input tokens are estimated from the exact prompt bytes the reranker would send "
                "(chars / 4) plus the schema framing; output is the bound, not a measurement; "
                "real usage is recorded by the live run"
            ),
        },
        "arms": {},
    }
    total_calls = total_in = 0
    for arm in arms:
        mode, strip, _ = arm_kind(arm)
        calls, tokens, rows = 0, 0, []
        for s in doc["scenarios"]:
            pinp = planner_input(s["input"], strip)
            candidates = filter_catalog(catalog, pinp).main
            if len(candidates) < rules.MIN_EXERCISES:
                rows.append({"id": s["id"], "call": False, "reason": "no candidates"})
                continue
            req = build_request(candidates, pinp, rules.MAX_EXERCISES)
            est = math.ceil(len(req.system + req.user) / CHARS_PER_TOKEN) + SCHEMA_OVERHEAD_TOKENS
            calls += 1
            tokens += est
            rows.append(
                {
                    "id": s["id"],
                    "call": True,
                    "candidates": len(candidates),
                    "prompt_version": req.prompt_version,
                    "est_input_tokens": est,
                }
            )
        out["arms"][arm] = {"calls": calls, "est_input_tokens": tokens, "per_scenario": rows}
        total_calls += calls
        total_in += tokens
    out["total_calls"] = total_calls
    out["total_est_input_tokens"] = total_in
    out["max_output_tokens_total"] = total_calls * 600
    out["configured"] = {
        "provider": settings.ai_provider,
        "model": settings.ai_model,
        "key_present": bool(settings.ai_api_key),
    }
    costs = {}
    for model, price in pricing.items():
        if not price:
            continue
        headroom = OPENAI_REASONING_HEADROOM if model.startswith("gpt") else 0
        max_out = total_calls * (600 + headroom)
        costs[model] = {
            "input_usd": round(total_in * price["input"] / 1e6, 5),
            "output_usd_at_bound": round(max_out * price["output"] / 1e6, 5),
            "total_usd_at_bound": round(
                (total_in * price["input"] + max_out * price["output"]) / 1e6, 5
            ),
            "price_checked": price.get("checked"),
        }
    out["cost_estimate_usd"] = costs
    return out


def render_estimate(est: dict) -> str:
    a, cfg = est["assumptions"], est["configured"]
    arms = ", ".join(f"{k} {v['calls']}" for k, v in est["arms"].items())
    lines = [
        f"planned calls: {est['total_calls']} ({arms})",
        f"estimated input tokens: {est['total_est_input_tokens']} "
        f"(chars/{a['chars_per_token']:g} + {a['schema_overhead_tokens']} schema per call)",
        f"output tokens: at most {est['max_output_tokens_total']} "
        f"(+ reasoning headroom {a['openai_reasoning_headroom']} per call on OpenAI)",
        f"configured: provider {cfg['provider']}, model {cfg['model']}, "
        f"key present: {cfg['key_present']}",
        "cost at the bound (USD, prices from equipment_recognition/pricing.json):",
    ]
    for model, c in est["cost_estimate_usd"].items():
        lines.append(
            f"  {model}: input {c['input_usd']} + output ≤ {c['output_usd_at_bound']} "
            f"= ≤ {c['total_usd_at_bound']} (price checked {c['price_checked']})"
        )
    lines.append("retries: 0; no call is made by --estimate")
    return "\n".join(lines) + "\n"


# --- blind review sheet and scoring -------------------------------------------------------------


def _dose(e: dict) -> str:
    if e["reps"] is not None:
        return f"{e['sets']}×{e['reps']} reps"
    return f"{e['sets']}×{e['hold_seconds']}s hold"


CHANGE_WORDS = {"up": "one step up", "same": "hold", "down": "one step down"}


def _blind_load(row: dict) -> str:
    """The load as the user would see it, without the source (keeps the sheet blind)."""
    if row["shown_kg"] is not None:
        change = CHANGE_WORDS.get(row["shown_change"], row["shown_change"])
        return f" — {row['shown_kg']:g} kg ({change})"
    if row["shown_change"] == "start":
        return " — first time with a weight: pick one you can do with two in reserve"
    return ""


def _loads_line(load_history: dict) -> str:
    parts = []
    for eid, last in load_history.items():
        sets = last["sets"]
        reps = "/".join(str(x["reps"]) for x in sets)
        kg = max(x["weight_kg"] for x in sets)
        text = f"{eid.replace('_', ' ')} {kg:g} kg × {reps}"
        if all(x.get("effort") is not None for x in sets):
            text += f" (effort {sum(x['effort'] for x in sets) / len(sets):.0f}/10)"
        parts.append(text)
    return "Last logged loads: " + "; ".join(parts)


def review_sheet(out_root: Path, arms: list[str]) -> None:
    recs = {
        a: {r["id"]: r for r in json.loads((out_root / a / "per_scenario.json").read_text())}
        for a in arms
    }
    doc = load_scenarios()
    rng = random.Random(REVIEW_SEED)
    review_dir = out_root / "review"
    review_dir.mkdir(parents=True, exist_ok=True)
    key: dict = {"arms": arms, "seed": REVIEW_SEED, "scenarios": {}}
    lines = [
        "# Blind three-way review sheet (history experiment)",
        "",
        "Three plans per scenario, lettered in a random order. Do **not** open `review_key.json`",
        "before scoring. Score each plan 1–5 on relevance, variety, practicality, history",
        "awareness",
        "(`n/a` when the scenario has no history) and progression (`n/a` when no loads are shown)",
        "in `human_scores.csv`. Identical plans are marked; score them once and copy the row.",
        "",
    ]
    rows = []
    letters = "ABC"
    for s in doc["scenarios"]:
        if not s["paired_review"]:
            continue
        per_arm = {a: recs[a].get(s["id"]) for a in arms}
        if any(r is None or not r["plan"] for r in per_arm.values()):
            key["scenarios"][s["id"]] = {"skipped": "an arm returned no plan"}
            continue
        order = list(arms)
        rng.shuffle(order)
        sig = {a: json.dumps(per_arm[a]["plan"]["exercises"], sort_keys=True) for a in arms}
        groups: dict[str, list[str]] = {}
        for a in order:
            groups.setdefault(sig[a], []).append(letters[order.index(a)])
        identical = [g for g in groups.values() if len(g) > 1]
        key["scenarios"][s["id"]] = {letters[i]: a for i, a in enumerate(order)} | {
            "identical": identical
        }
        inp = s["input"]
        lines += [
            f"## {s['id']} — {s['title']}",
            "Equipment: bodyweight"
            + (", " + ", ".join(inp["equipment"]) if inp["equipment"] else "")
            + f" · {inp['minutes']} min · {inp['level']}",
        ]
        if inp["recent_sessions"]:
            lines.append("Recent sessions (most recent first):")
            lines += [
                f"- {', '.join(i.replace('_', ' ') for i in sess)}"
                for sess in inp["recent_sessions"]
            ]
        if inp.get("load_history"):
            lines.append(_loads_line(inp["load_history"]))
        if identical:
            lines.append("_Identical plans: " + "; ".join(" = ".join(g) for g in identical) + "._")
        lines.append("")
        for i, a in enumerate(order):
            p = per_arm[a]["plan"]
            prog = {
                r["exercise_id"]: r
                for r in (per_arm[a]["progression"] or {}).get("per_exercise", [])
            }
            lines.append(
                f"**Plan {letters[i]}** — warm-up: {p['warm_up']['suggestion']}; "
                f"≈{p['estimated_minutes']} min"
            )
            for k, e in enumerate(p["exercises"], 1):
                lines.append(
                    f"{k}. {e['exercise_id'].replace('_', ' ')} ({e['pattern']}) — {_dose(e)}"
                    + _blind_load(
                        prog.get(e["exercise_id"], {"shown_kg": None, "shown_change": None})
                    )
                )
            lines.append("")
            rows.append(
                [
                    s["id"],
                    letters[i],
                    "",
                    "",
                    "",
                    "" if inp["recent_sessions"] else "n/a",
                    "" if any(r["shown_kg"] is not None for r in prog.values()) else "n/a",
                    "",
                ]
            )
    (review_dir / "review_sheet.md").write_text("\n".join(lines))
    (review_dir / "review_key.json").write_text(json.dumps(key, indent=2) + "\n")
    scores = review_dir / "human_scores.csv"
    if not scores.exists():
        with scores.open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["scenario_id", "plan", *CRITERIA, "comment"])
            w.writerows(rows)
    print(
        f"review sheet: {sum(1 for v in key['scenarios'].values() if 'skipped' not in v)} "
        f"scenarios → {review_dir}"
    )


def score(out_root: Path) -> dict:
    review_dir = out_root / "review"
    key = json.loads((review_dir / "review_key.json").read_text())
    per_arm: dict[str, list[float]] = {a: [] for a in key["arms"]}
    per_crit: dict[str, dict[str, list[float]]] = {
        a: {c: [] for c in CRITERIA} for a in key["arms"]
    }
    per_scenario: dict[str, dict[str, float]] = {}
    with (review_dir / "human_scores.csv").open() as f:
        for row in csv.DictReader(f):
            nums = []
            for c in CRITERIA:
                v = row.get(c, "")
                if v not in ("", "n/a"):
                    nums.append(float(v))
                    per_crit.setdefault(row["scenario_id"], None)  # no-op guard
            if not nums:
                continue
            arm = key["scenarios"][row["scenario_id"]][row["plan"]]
            for c in CRITERIA:
                v = row.get(c, "")
                if v not in ("", "n/a"):
                    per_crit[arm][c].append(float(v))
            mean = sum(nums) / len(nums)
            per_arm[arm].append(mean)
            per_scenario.setdefault(row["scenario_id"], {})[arm] = mean
    rules_arm = key["arms"][0]
    deltas = {
        a: [v[a] - v[rules_arm] for v in per_scenario.values() if {a, rules_arm} <= set(v)]
        for a in key["arms"][1:]
    }
    result = {
        "arms": key["arms"],
        "quality_evaluated": all(not a.endswith("_mock") for a in key["arms"]),
        "scored_scenarios": len(per_scenario),
        "means": {a: _mean(v) for a, v in per_arm.items()},
        "per_criterion_means": {
            a: {c: _mean(v) for c, v in crit.items()}
            for a, crit in per_crit.items()
            if a in key["arms"]
        },
        "delta_vs_rules": {
            a: {
                "mean": _mean(d),
                "better": sum(1 for x in d if x > 0),
                "worse": sum(1 for x in d if x < 0),
                "ties": sum(1 for x in d if x == 0),
            }
            for a, d in deltas.items()
        },
        "note": "single rater; no significance test; n = 12 scenarios",
    }
    (review_dir / "scores.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))
    return result


# --- automated report from saved outputs (no provider call) ---------------------------------------

FAMILIES = {
    "knee": {"squat", "lunge"},
    "hip": {"hinge"},
    "push": {"push_horizontal", "push_vertical"},
    "pull": {"pull_horizontal", "pull_vertical"},
    "core": {"core"},
}
HUMAN_NOT_CONDUCTED = "not conducted"


def _state(scenario_id: str) -> str:
    return {"0": "no history", "1": "one session", "3": "three sessions", "4": "older loads"}[
        scenario_id[-1]
    ]


def report(out_root: Path, arms: list[str] | None = None) -> dict:
    """Predefined metrics (rubric §6.1) as primary results plus clearly labelled exploratory
    analyses, all computed from the saved per_scenario.json files. Writes results.json and
    results.md next to them. Human ratings are reported as not conducted unless scores.json
    exists."""
    arms = arms or [a for a in ALL_ARMS if (out_root / a / "per_scenario.json").exists()]
    pricing = json.loads(PRICING_FILE.read_text())["models"]
    out: dict = {
        "source": str(out_root.relative_to(ROOT))
        if out_root.is_relative_to(ROOT)
        else str(out_root),
        "arms": {},
        "human_evaluation": HUMAN_NOT_CONDUCTED,
        "notes": {
            "primary": "rubric §6.1 metrics, defined before the live run",
            "exploratory": (
                "added after the run from the same saved outputs; descriptive only — no overall "
                "quality score is formed and lower repetition is not read as better training"
            ),
        },
    }
    scores = out_root / "review" / "scores.json"
    if scores.exists():
        out["human_evaluation"] = json.loads(scores.read_text())
    for arm in arms:
        recs = json.loads((out_root / arm / "per_scenario.json").read_text())
        meta = json.loads((out_root / arm / "run_meta.json").read_text())
        n = len(recs)
        plans = [r for r in recs if r["outcome"] == "plan"]
        hist = [r for r in plans if r["history"]]
        prog = [r["progression"] for r in plans if r["progression"]]
        mode, strip, live = arm_kind(arm)
        # --- primary (predefined) -----------------------------------------------------------
        compliant = sum(1 for r in plans if not r["independent_violations"])
        defined = sum(1 for r in recs if r["outcome"] in ("plan", "no_plan"))
        matched = sum(1 for r in recs if r["outcome"] == r["expected"]["outcome"])
        repeating = sum(1 for r in hist if r["history"]["in_last_session"])
        agree = sum(p["direction_agree"] for p in prog)
        judged = agree + sum(p["direction_disagree"] for p in prog)
        fallbacks = [r for r in recs if r["actual_mode"] == "rules_fallback"]
        primary = {
            "compliance": {
                "plans_passing_every_hard_rule": f"{compliant}/{len(plans)}",
                "defined_outcomes": f"{defined}/{n}",
                "expected_outcome_matched": f"{matched}/{n}",
                "violations_total": sum(len(r["independent_violations"] or []) for r in plans),
            },
            "history_overlap": {
                "scenarios_with_history_and_plan": len(hist),
                "mean_share_of_plan_in_last_session": _mean(
                    [r["history"]["overlap_last"] for r in hist]
                ),
                "mean_share_of_plan_in_three_session_window": _mean(
                    [r["history"]["overlap_window"] for r in hist]
                ),
                "plans_repeating_at_least_one_last_session_exercise": f"{repeating}/{len(hist)}",
                "mean_plan_exercises_in_a_last_session_pattern": _mean(
                    [r["history"]["repeated_last_patterns"] for r in hist]
                ),
                "min_feasible_alternatives_outside_last_session": min(
                    (r["history"]["feasible_alternatives_outside_last"] for r in hist), default=None
                ),
            },
            "progression_policy": {
                "scenarios_with_loads_in_history": sum(1 for p in prog if p["history_has_loads"]),
                "hinted_exercises_in_plans": sum(p["hinted_in_plan"] for p in prog),
                "loads_shown": sum(p["loads_shown"] for p in prog),
                "loads_shown_by_source": {
                    src: sum(
                        1
                        for p in prog
                        for x in p["per_exercise"]
                        if x["shown_source"] == src and x["shown_kg"] is not None
                    )
                    for src in ("rules", "ai")
                },
                "ai_loads_kept_within_one_step": sum(p["ai_loads_kept"] for p in prog),
                "ai_loads_dropped_outside_band": sum(p["ai_loads_dropped"] or 0 for p in prog),
                "ai_direction_agrees_with_rule": f"{agree}/{judged}",
                "first_time_notes_shown": sum(p["first_time_notes"] for p in prog),
            },
            "reliability": {
                "provider_calls": n if mode == "hybrid" else 0,
                "ai_used": sum(1 for r in recs if r["actual_mode"] == "hybrid"),
                "fallbacks": f"{len(fallbacks)}/{n}" if mode == "hybrid" else None,
                "fallback_reasons": sorted(
                    {(r["ai"] or {}).get("fallback_reason") for r in fallbacks} - {None}
                ),
                "unhandled_errors": sum(1 for r in recs if r["outcome"] == "unhandled_error"),
                "ids_dropped_by_rules": sum(
                    len((r["ai"] or {}).get("dropped_ids", [])) for r in recs
                ),
                "prompt_versions": sorted(
                    {(r["ai"] or {}).get("prompt_version") for r in recs if r["ai"]} - {None}
                ),
            },
        }
        calls = [
            r["latency_ms"]["provider_call"]
            for r in recs
            if r["latency_ms"] and r["latency_ms"]["provider_call"] is not None
        ]
        if live:
            primary["latency_ms"] = {
                "calls": len(calls),
                "p50": _nearest_rank(calls, 50),
                "p95": _nearest_rank(calls, 95),
                "min": min(calls) if calls else None,
                "max": max(calls) if calls else None,
            }
            usage = [r["usage"] for r in recs if r["usage"]]
            tin = sum(u.get("input_tokens") or 0 for u in usage)
            tout = sum(u.get("output_tokens") or 0 for u in usage)
            model = (meta.get("ai") or {}).get("model")
            price = pricing.get(model or "")
            primary["cost"] = {
                "model": model,
                "calls_with_usage": f"{len(usage)}/{n}",
                "input_tokens": tin,
                "output_tokens": tout,
                "usd_at_dated_prices": round(
                    (tin * price["input"] + tout * price["output"]) / 1e6, 4
                )
                if price
                else None,
                "usd_per_call": round(
                    (tin * price["input"] + tout * price["output"]) / 1e6 / max(len(usage), 1), 5
                )
                if price
                else None,
                "price_checked": price.get("checked") if price else None,
            }

        # --- exploratory --------------------------------------------------------------------
        def families_covered(ex: list[dict]) -> int:
            pats = {e["pattern"] for e in ex}
            return sum(1 for members in FAMILIES.values() if pats & members)

        util = [r["plan"]["total_seconds"] / (r["input"]["minutes"] * 60) for r in plans]
        all_five = sum(1 for r in plans if families_covered(r["plan"]["exercises"]) == 5)
        short_plans = sum(1 for r in plans if len(r["plan"]["exercises"]) < 5)
        under_70 = sum(1 for u in util if u < 0.7)
        by_budget: dict[int, list[float]] = {}
        for r in plans:
            by_budget.setdefault(r["input"]["minutes"], []).append(
                r["plan"]["total_seconds"] / (r["input"]["minutes"] * 60)
            )
        by_state: dict[str, dict] = {}
        for r in plans:
            st = by_state.setdefault(
                _state(r["id"]),
                {"plans": 0, "overlap_last": [], "repeated_last_patterns": [], "loads_shown": 0},
            )
            st["plans"] += 1
            if r["history"]:
                st["overlap_last"].append(r["history"]["overlap_last"])
                st["repeated_last_patterns"].append(r["history"]["repeated_last_patterns"])
            st["loads_shown"] += (r["progression"] or {}).get("loads_shown", 0)
        exploratory = {
            "movement_pattern_coverage": {
                "mean_distinct_patterns_per_plan": _mean(
                    [len({e["pattern"] for e in r["plan"]["exercises"]}) for r in plans]
                ),
                "mean_families_covered_of_5": _mean(
                    [families_covered(r["plan"]["exercises"]) for r in plans]
                ),
                "plans_covering_all_5_families": f"{all_five}/{len(plans)}",
                "mean_exercises_per_plan": _mean([len(r["plan"]["exercises"]) for r in plans]),
                "plans_with_fewer_than_5_exercises": f"{short_plans}/{len(plans)}",
            },
            "time_utilisation": {
                "mean_plan_seconds_over_budget": _mean(util),
                "by_budget_minutes": {
                    str(k): {"plans": len(v), "mean": _mean(v)}
                    for k, v in sorted(by_budget.items())
                },
                "plans_under_70_percent_of_budget": f"{under_70}/{len(util)}",
            },
            "by_history_state": {
                k: {
                    "plans": v["plans"],
                    "mean_share_of_plan_in_last_session": _mean(v["overlap_last"]),
                    "mean_plan_exercises_in_a_last_session_pattern": _mean(
                        v["repeated_last_patterns"]
                    ),
                    "loads_shown": v["loads_shown"],
                }
                for k, v in by_state.items()
            },
        }
        if live:
            walls = [r["latency_ms"]["generate_wall"] for r in recs if r["latency_ms"]]
            exploratory["generate_wall_ms"] = {
                "p50": _nearest_rank(walls, 50),
                "max": max(walls) if walls else None,
            }
        out["arms"][arm] = {
            "mode": mode,
            "history_stripped": strip,
            "live": live,
            "label": "result"
            if live or mode == "rules"
            else "SYNTHETIC mock — harness check, not a result",
            "run_meta": {
                k: meta.get(k)
                for k in ("git_commit", "started_at", "catalog_count", "scenarios_version")
            }
            | {"ai": meta.get("ai")},
            "primary": primary,
            "exploratory": exploratory,
        }
    (out_root / "results.json").write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    (out_root / "results.md").write_text(render_report(out))
    return out


def _row(label: str, cells: list) -> str:
    return f"| {label} | " + " | ".join("—" if c is None else str(c) for c in cells) + " |"


def render_report(out: dict) -> str:
    arms = list(out["arms"])
    A = out["arms"]
    head = "| metric | " + " | ".join(arms) + " |\n|---|" + "---|" * len(arms)
    synthetic = [a for a in arms if "SYNTHETIC" in A[a]["label"]]
    lines = ["# History experiment — automated results from the saved outputs", ""]
    lines.append(
        f"Source: `{out['source']}`. Computed from `per_scenario.json` only; "
        "no provider was called."
    )
    if synthetic:
        lines.append(
            f"\n> **Contains synthetic mock arms** ({', '.join(synthetic)}): harness check "
            "only, not results."
        )
    for a in arms:
        m = A[a]["run_meta"]
        ai = m.get("ai") or {}
        lines.append(
            f"- `{a}`: {A[a]['label']}; commit `{(m.get('git_commit') or '')[:7]}`, "
            f"catalog {m.get('catalog_count')}"
            + (
                f", provider {ai.get('provider')} / {ai.get('model')}, "
                f"prompts {ai.get('prompt_versions_seen')}, settings {ai.get('settings')}"
                if ai
                else ""
            )
        )
    lines += [
        "",
        "## 1. Primary results (predefined in rubric §6.1)",
        "",
        "### Compliance",
        "",
        head,
    ]
    P = {a: A[a]["primary"] for a in arms}
    for key, label in (
        ("plans_passing_every_hard_rule", "plans passing every hard rule (independent validator)"),
        ("defined_outcomes", "defined outcomes"),
        ("expected_outcome_matched", "pre-labelled outcome matched"),
        ("violations_total", "violations, total"),
    ):
        lines.append(_row(label, [P[a]["compliance"][key] for a in arms]))
    lines += ["", "### History overlap (scenarios with history and a plan)", "", head]
    for key, label in (
        ("scenarios_with_history_and_plan", "n"),
        (
            "mean_share_of_plan_in_last_session",
            "mean share of plan exercises that were in the last session",
        ),
        (
            "mean_share_of_plan_in_three_session_window",
            "mean share in any of the last three sessions",
        ),
        (
            "plans_repeating_at_least_one_last_session_exercise",
            "plans repeating ≥ 1 last-session exercise",
        ),
        (
            "mean_plan_exercises_in_a_last_session_pattern",
            "mean plan exercises whose pattern was trained last time",
        ),
        (
            "min_feasible_alternatives_outside_last_session",
            "min feasible alternatives outside the last session",
        ),
    ):
        lines.append(_row(label, [P[a]["history_overlap"][key] for a in arms]))
    lines.append(
        "\nOverlap is reported as a description of behaviour; lower repetition is not read as "
        "better training."
    )
    lines += ["", "### Progression-policy agreement", "", head]
    for key, label in (
        ("scenarios_with_loads_in_history", "scenarios with loads in history"),
        ("hinted_exercises_in_plans", "hinted exercises that appear in plans"),
        ("loads_shown", "loads shown to the user"),
        ("loads_shown_by_source", "loads shown by source"),
        ("ai_loads_kept_within_one_step", "AI loads kept (within one step of the rule)"),
        ("ai_loads_dropped_outside_band", "AI loads dropped (outside the band)"),
        ("ai_direction_agrees_with_rule", "AI load direction agrees with the rule"),
        ("first_time_notes_shown", "first-time notes (no weight yet)"),
    ):
        lines.append(_row(label, [P[a]["progression_policy"][key] for a in arms]))
    lines += ["", "### Reliability", "", head]
    for key, label in (
        ("provider_calls", "provider calls"),
        ("ai_used", "AI order used"),
        ("fallbacks", "fallbacks"),
        ("fallback_reasons", "fallback reasons"),
        ("unhandled_errors", "unhandled errors"),
        ("ids_dropped_by_rules", "ids dropped by the rules"),
        ("prompt_versions", "prompt versions"),
    ):
        lines.append(_row(label, [P[a]["reliability"][key] for a in arms]))
    live_arms = [a for a in arms if A[a]["live"]]
    if live_arms:
        lh = "| metric | " + " | ".join(live_arms) + " |\n|---|" + "---|" * len(live_arms)
        lines += ["", "### Latency (provider call, ms)", "", lh]
        for key in ("calls", "p50", "p95", "min", "max"):
            lines.append(_row(key, [P[a]["latency_ms"][key] for a in live_arms]))
        lines += ["", "### Cost (recorded usage × dated prices)", "", lh]
        for key, label in (
            ("model", "model"),
            ("calls_with_usage", "calls with recorded usage"),
            ("input_tokens", "input tokens"),
            ("output_tokens", "output tokens"),
            ("usd_at_dated_prices", "USD"),
            ("usd_per_call", "USD per call"),
            ("price_checked", "price checked"),
        ):
            lines.append(_row(label, [P[a]["cost"][key] for a in live_arms]))
    lines += ["", "## 2. Exploratory analyses (added after the run; descriptive only)", ""]
    E = {a: A[a]["exploratory"] for a in arms}
    lines += ["### Movement-pattern coverage", "", head]
    for key, label in (
        ("mean_distinct_patterns_per_plan", "mean distinct patterns per plan"),
        (
            "mean_families_covered_of_5",
            "mean movement families covered (of 5: knee, hip, push, pull, core)",
        ),
        ("plans_covering_all_5_families", "plans covering all five families"),
        ("mean_exercises_per_plan", "mean exercises per plan"),
        ("plans_with_fewer_than_5_exercises", "plans with fewer than five exercises"),
    ):
        lines.append(_row(label, [E[a]["movement_pattern_coverage"][key] for a in arms]))
    lines += ["", "### Time utilisation (plan seconds ÷ budget)", "", head]
    lines.append(
        _row(
            "mean, all plans",
            [E[a]["time_utilisation"]["mean_plan_seconds_over_budget"] for a in arms],
        )
    )
    budgets = sorted(
        {b for a in arms for b in E[a]["time_utilisation"]["by_budget_minutes"]}, key=int
    )
    for b in budgets:
        lines.append(
            _row(
                f"mean at {b} min (n per arm)",
                [
                    f"{E[a]['time_utilisation']['by_budget_minutes'].get(b, {}).get('mean')} "
                    f"({E[a]['time_utilisation']['by_budget_minutes'].get(b, {}).get('plans')})"
                    for a in arms
                ],
            )
        )
    lines.append(
        _row(
            "plans under 70 % of budget",
            [E[a]["time_utilisation"]["plans_under_70_percent_of_budget"] for a in arms],
        )
    )
    lines += ["", "### By history state", ""]
    states = ["no history", "one session", "three sessions", "older loads"]
    lines.append(
        "| state | "
        + " | ".join(f"{a}: last-session share · last-pattern count · loads" for a in arms)
        + " |\n|---|"
        + "---|" * len(arms)
    )
    for st in states:
        cells = []
        for a in arms:
            v = E[a]["by_history_state"].get(st)
            if not v:
                cells.append("—")
                continue
            share = v["mean_share_of_plan_in_last_session"]
            pats = v["mean_plan_exercises_in_a_last_session_pattern"]
            cells.append(
                f"{'n/a' if share is None else share} · {'n/a' if pats is None else pats} · "
                f"{v['loads_shown']} (n={v['plans']})"
            )
        lines.append(_row(st, cells))
    if live_arms:
        lines.append("")
        lines.append(
            "Wall-clock for the whole generate() call, live arms: "
            + ", ".join(
                f"{a} p50 {E[a]['generate_wall_ms']['p50']} ms / "
                f"max {E[a]['generate_wall_ms']['max']} ms"
                for a in live_arms
            )
            + "."
        )
    lines += ["", "## 3. Human evaluation", ""]
    he = out["human_evaluation"]
    lines.append(
        f"**{HUMAN_NOT_CONDUCTED}.** The blind sheet exists (`review/review_sheet.md`); "
        "no ratings have been entered or inferred."
        if he == HUMAN_NOT_CONDUCTED
        else f"Scored: {json.dumps(he)}"
    )
    lines += [
        "",
        "## 4. Limitations",
        "",
        "- One model, one prompt-version pair, one run per arm: no variance estimate; n = 15 "
        "synthetic scenarios with hand-written histories and loads.",
        "- Overlap, pattern counts and utilisation describe behaviour; they are not quality "
        "judgements and are not combined into any overall score.",
        "- The no-history arm strips history from the whole planner input, so its fallback would "
        "also be history-blind; it had no fallbacks in this run.",
        "- The independent validator transcribes the documented rules; a shared misunderstanding "
        "would not be caught.",
        "- Time utilisation is bounded by the planner's own cap (at most five exercises, three "
        "sets) for every arm, so it is a planner property, not an arm difference.",
        "- Cost uses the recorded token counts and the dated prices in pricing.json; latency is "
        "one machine, one network, one day.",
    ]
    return "\n".join(lines) + "\n"


# --- check --------------------------------------------------------------------------------------


def check(out_root: Path = OUT_DIR) -> int:
    arms = [RULES_ARM, *MOCK_ARMS]
    committed = out_root / "mock"
    failures = 0
    with tempfile.TemporaryDirectory() as tmp:
        fresh = Path(tmp)
        for arm in arms:
            run_arm(arm, fresh)
            for name in COMPARED_FILES:
                a, b = fresh / arm / name, committed / arm / name
                if not b.exists():
                    print(f"MISSING committed {b.relative_to(ROOT)}")
                    failures += 1
                elif a.read_bytes() != b.read_bytes():
                    print(f"DIFF {b.relative_to(ROOT)}")
                    failures += 1
                else:
                    print(f"ok   {b.relative_to(ROOT)}")
    return 1 if failures else 0


# --- CLI ----------------------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--arms", default=None, help=f"comma-separated subset of {', '.join(ALL_ARMS)}")
    ap.add_argument(
        "--live",
        action="store_true",
        help="run / sheet / score the live arms under history_experiment/live/",
    )
    ap.add_argument(
        "--out",
        type=Path,
        default=None,
        help="output root (default history_experiment/mock or /live)",
    )
    ap.add_argument(
        "--estimate", action="store_true", help="print planned calls, tokens and cost; no network"
    )
    ap.add_argument("--review-sheet", action="store_true")
    ap.add_argument("--score", action="store_true")
    ap.add_argument(
        "--report",
        action="store_true",
        help="results.json/.md from the saved per_scenario files (--out, mock or live); offline",
    )
    ap.add_argument(
        "--check", action="store_true", help="mock arms reproduce the committed files byte for byte"
    )
    args = ap.parse_args(argv)

    if args.check:
        return check()
    if args.estimate:
        sys.stdout.write(render_estimate(estimate()))
        return 0
    out_root = args.out or (OUT_DIR / ("live" if args.live else "mock"))
    arms = (
        args.arms.split(",") if args.arms else [RULES_ARM, *(LIVE_ARMS if args.live else MOCK_ARMS)]
    )
    for a in arms:
        arm_kind(a)
    if args.report:
        report(out_root, arms if args.arms else None)
        sys.stdout.write((out_root / "results.md").read_text())
        return 0
    if args.review_sheet:
        review_sheet(out_root, arms)
        return 0
    if args.score:
        score(out_root)
        return 0
    if any(arm_kind(a)[2] for a in arms):
        est = estimate(tuple(a for a in arms if arm_kind(a)[2]))
        sys.stdout.write(render_estimate(est))
        print("live run starting (approval assumed from the --live flag; retries 0)")
    for a in arms:
        _, summary = run_arm(a, out_root, allow_live=args.live)
        print(
            f"{a}: plans {summary['plans']}, violations {summary['violations_total']}"
            + (f", fallbacks {summary['ai']['fallbacks']}" if summary.get("ai") else "")
        )
    sys.stdout.write(comparison(out_root, arms))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
