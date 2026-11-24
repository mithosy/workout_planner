#!/usr/bin/env python
"""Repeatable evaluation runner (brief §5, issue #6).

Run from the backend directory so the app's locked environment is used:

    cd backend
    uv run python ../evaluation/run_evaluation.py --mode rules
    uv run python ../evaluation/run_evaluation.py --mode hybrid          # mock provider arm
    uv run python ../evaluation/run_evaluation.py --mode hybrid --live   # real model (needs key)
    uv run python ../evaluation/run_evaluation.py --check                # rerun + diff vs committed
    uv run python ../evaluation/run_evaluation.py --review-sheet         # blind A/B sheet
    uv run python ../evaluation/run_evaluation.py --score                # join human scores + key
    uv run python ../evaluation/run_evaluation.py --v2                   # baseline-v2 (#46)

Outputs under evaluation/results/<arm>/: per_scenario.json and .csv (deterministic: no timestamps,
no latencies), summary.json (metrics with numerators and denominators), run_meta.json (timestamps,
model, versions — not compared). Arms: rules, hybrid_mock, hybrid_live.

The frozen v1 baseline (`results/`) is always computed against the 57-exercise catalog it was
measured on (`fixtures/catalog-v1.json`), so a catalog change can never silently alter it. `--v2`
runs the same 40 scenarios on that catalog and on the committed expanded catalog with the extra
measurements of `metrics_v2.py` (violations by rule, eligible-exercise coverage, plan completeness,
variety across repeated sessions) into `baseline-v2/<catalog>/<arm>/`, plus `comparison.json`;
generation time goes to `timing.json`, which `--check` does not compare. `--v2` also runs the
second scenario set (`scenarios.v2.json`, version 2, issue #48: the equipment imported in #44 and
#46) on the frozen 552-exercise catalog its labels describe into `baseline-v2/scenarios-v2/<arm>/`
and the third set (`scenarios.v3.json`, version 3, issue #53: the version-2 scenarios relabelled
plus the #53 gear) on the live catalog into `baseline-v2/scenarios-v3/<arm>/`, each with its own
`comparison.json`. `--check` verifies all of it byte-for-byte.
"""

from __future__ import annotations

import argparse
import csv
import json
import platform
import random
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
import metrics_v2 as m2  # noqa: E402
from pydantic import ValidationError  # noqa: E402

from app.ai.factory import live_provider_from_settings  # noqa: E402
from app.ai.provider import MockProvider, ProviderError  # noqa: E402
from app.ai.reranker import PROMPT_VERSION, make_reranker  # noqa: E402
from app.catalog.loader import load_catalog  # noqa: E402
from app.catalog.schema import Equipment, Level  # noqa: E402
from app.planner.engine import generate  # noqa: E402
from app.planner.models import GenerateRequest, PlannerInput  # noqa: E402

SCENARIOS_FILE = EVAL_DIR / "scenarios.json"
SCENARIOS_V2_FILE = EVAL_DIR / "scenarios.v2.json"  # version 2 (#48): the equipment of #44 and #46
SCENARIOS_V3_FILE = EVAL_DIR / "scenarios.v3.json"  # version 3 (#53): v2 relabelled + the new gear
SCENARIOS_CARDIO_FILE = EVAL_DIR / "scenarios.cardio.v1.json"  # #54: cardio locations and goals
RESULTS_DIR = EVAL_DIR / "results"
REVIEW_SEED = 42
V1_CATALOG = EVAL_DIR / "fixtures" / "catalog-v1.json"  # the 57 exercises the v1 results used
V2_CATALOG = EVAL_DIR / "fixtures" / "catalog-v2.json"  # the 552 exercises the v2 labels describe
LIVE_CATALOG = ROOT / "data" / "sample" / "exercises.json"
BASELINE_V2_DIR = EVAL_DIR / "baseline-v2"
V2_CATALOGS = {"catalog-v1": V1_CATALOG, "catalog-expanded": LIVE_CATALOG}
SCENARIOS_V2_LABEL = "scenarios-v2"  # baseline-v2/<label>/<arm>/: the version-2 set, frozen catalog
SCENARIOS_V3_LABEL = "scenarios-v3"  # baseline-v2/<label>/<arm>/: the version-3 set, live catalog
SCENARIOS_CARDIO_LABEL = "scenarios-cardio"  # baseline-v2/<label>/<arm>/: the cardio set (#54)
# scenario sets: label -> (file, catalog). A set is pinned to the catalog its labels were computed
# on; a catalog change that flips a label means a new version, never an edit (docs/evaluation.md).
SCENARIO_SETS = {
    SCENARIOS_V2_LABEL: (SCENARIOS_V2_FILE, V2_CATALOG),
    SCENARIOS_V3_LABEL: (SCENARIOS_V3_FILE, LIVE_CATALOG),
    SCENARIOS_CARDIO_LABEL: (SCENARIOS_CARDIO_FILE, LIVE_CATALOG),
}
ANNOTATION_REVIEW = EVAL_DIR / "annotation_review_sample.json"
COMPARED_FILES = ("per_scenario.json", "summary.json", "per_scenario.csv")
V2_COMPARED_FILES = COMPARED_FILES + ("metrics.json",)

# failure injection for the mock provider (scenario field `ai_failure`)
INJECTED = {
    "malformed_output": "<html>service unavailable</html>",
    "timeout": ProviderError("timeout"),
    "provider_error": ProviderError("provider_error", "http 503"),
    "invalid_ids": json.dumps(
        {"selected_ids": ["Pushups", "Handstand_Push-Ups", "Made_Up_Exercise"], "rationale": "x"}
    ),
}


def load_scenarios(path: Path = SCENARIOS_FILE) -> dict:
    return json.loads(path.read_text())


def _provider_for(scenario: dict, live: bool, settings) -> tuple[object | None, str]:
    """(provider or None, unavailable_reason) for one hybrid scenario."""
    failure = scenario.get("ai_failure")
    if failure == "no_key":
        return None, "no_key"
    if failure:
        return MockProvider(response=INJECTED[failure]), ""
    if live:
        if not settings.ai_api_key:
            raise SystemExit("--live needs AWP_AI_API_KEY in backend/.env (owner authorisation).")
        try:
            return live_provider_from_settings(settings), ""  # claude or openai (#66)
        except ValueError as exc:
            raise SystemExit(f"--live: {exc}") from exc
    return MockProvider(), ""


def run_scenario(
    scenario: dict,
    mode: str,
    catalog,
    eval_catalog,
    live: bool,
    settings,
    extended: bool = False,
    timings: dict[str, float] | None = None,
) -> dict:
    inp = scenario["input"]
    rec: dict = {
        "id": scenario["id"],
        "category": scenario["category"],
        "title": scenario["title"],
        "input": inp,
        "ai_failure": scenario.get("ai_failure"),
        "expected": scenario["expected"],
        "requested_mode": mode,
        "outcome": None,
        "actual_mode": None,
        "no_plan_reason": None,
        "plan": None,
        "app_validator_passed": None,
        "independent_violations": None,
        "ai": None,
        "error": None,
    }
    truth = ev.feasibility(eval_catalog, inp)
    rec["ground_truth"] = truth
    rec["label_agrees"] = truth["feasible"] == scenario["expected"]["feasible"]
    if extended:
        rec["coverage"] = m2.coverage(eval_catalog, inp)
        rec["violations_by_rule"] = None
        rec["completeness"] = None
        rec["variety"] = None
    reranker = None
    try:
        try:
            GenerateRequest(
                location_id=1,
                minutes=inp["minutes"],
                level=inp["level"],
                excluded_exercise_ids=inp["excluded_exercise_ids"],
                excluded_tags=inp["excluded_tags"],
                recent_sessions=[{"exercise_ids": s} for s in inp["recent_sessions"]],
                mode=mode,
                seed=inp["seed"],
                goal=inp.get("goal", "general_strength"),  # #54
                cardio_block=inp.get("cardio_block", True),
            )
        except ValidationError as exc:
            rec["outcome"] = "rejected_input"
            rec["error"] = sorted({".".join(str(p) for p in e["loc"]) for e in exc.errors()})
            return rec
        pinp = PlannerInput(
            available_equipment={Equipment(e) for e in inp["equipment"]} | {Equipment.bodyweight},
            minutes=inp["minutes"],
            level=Level(inp["level"]),
            excluded_exercise_ids=set(inp["excluded_exercise_ids"]),
            excluded_tags=set(inp["excluded_tags"]),
            recent_sessions=[list(s) for s in inp["recent_sessions"]],
            seed=inp["seed"],
            goal=inp.get("goal", "general_strength"),  # #54
            cardio_block=inp.get("cardio_block", True),
        )
        if mode == "hybrid":
            provider, reason = _provider_for(scenario, live, settings)
            reranker = make_reranker(provider, unavailable_reason=reason or "disabled")
        started = time.perf_counter()
        res = generate(catalog, pinp, requested_mode=mode, reranker=reranker)
        if timings is not None:
            timings[scenario["id"]] = round((time.perf_counter() - started) * 1000, 3)
    except Exception as exc:  # the metric counts these; never hide them
        rec["outcome"] = "unhandled_error"
        rec["error"] = f"{type(exc).__name__}: {exc}"[:300]
        return rec
    rec["outcome"] = res.status
    rec["actual_mode"] = res.actual_mode
    rec["app_validator_passed"] = res.validator.passed
    ai = res.ai.model_dump(mode="json")
    ai.pop("latency_ms", None)  # timing lives in run_meta, keeps per-scenario files deterministic
    rec["ai"] = ai
    if res.status == "no_plan":
        rec["no_plan_reason"] = res.no_plan.reason_code
    else:
        plan = res.plan.model_dump(mode="json")
        rec["plan"] = {
            "warm_up": plan["warm_up"],
            "exercises": [
                {k: e[k] for k in ("exercise_id", "pattern", "sets", "reps", "hold_seconds")}
                # #54: the key appears only on a cardio block, so earlier records are unchanged
                | ({"duration_seconds": e["duration_seconds"]} if e.get("duration_seconds") else {})
                for e in plan["exercises"]
            ],
            "estimated_minutes": plan["estimated_minutes"],
            "total_seconds": plan["time"]["total_seconds"],
        }
        rec["independent_violations"] = ev.validate(plan, eval_catalog, inp)
        if extended:
            rec["violations_by_rule"] = m2.violations_by_rule(rec["independent_violations"])
            rec["completeness"] = m2.completeness(rec["plan"], eval_catalog, inp, rec["coverage"])

            def plan_ids(recent: list[list[str]]) -> list[str] | None:
                again = generate(
                    catalog,
                    pinp.model_copy(update={"recent_sessions": recent}),
                    requested_mode=mode,
                    reranker=reranker,
                )
                if again.status != "plan":
                    return None
                return [e.exercise_id for e in again.plan.exercises]

            rec["variety"] = m2.variety(inp, plan_ids)
    return rec


def summarise(records: list[dict], mode: str, arm: str) -> dict:
    n = len(records)
    returned = [r for r in records if r["outcome"] == "plan"]
    compliant = [r for r in returned if r["independent_violations"] == []]
    defined = [r for r in records if r["outcome"] in ("plan", "no_plan", "rejected_input")]
    feasible = [r for r in records if r["ground_truth"]["feasible"]]
    covered = [r for r in feasible if r["outcome"] == "plan" and r["independent_violations"] == []]
    no_plans = [r for r in records if r["outcome"] == "no_plan"]
    appropriate = [r for r in no_plans if not r["ground_truth"]["feasible"]]
    incorrect_no_plans = [r["id"] for r in no_plans if r["ground_truth"]["feasible"]]
    expected_match = [r for r in records if r["outcome"] == r["expected"]["outcome"]]
    summary: dict = {
        "mode": mode,
        "arm": arm,
        "scenarios": n,
        "hard_rule_compliance": {
            "passed": len(compliant),
            "returned_plans": len(returned),
            "violations": {
                r["id"]: r["independent_violations"]
                for r in returned
                if r["independent_violations"]
            },
            "app_validator_disagreements": [
                r["id"]
                for r in returned
                if r["app_validator_passed"] is not (r["independent_violations"] == [])
            ],
        },
        "generator_reliability": {
            "defined_outcomes": len(defined),
            "total": n,
            "unhandled_errors": [r["id"] for r in records if r["outcome"] == "unhandled_error"],
            "outcome_counts": _counts(r["outcome"] for r in records),
        },
        "feasible_case_coverage": {
            "covered": len(covered),
            "feasible": len(feasible),
            "incorrect_no_plans": incorrect_no_plans,
            "label_disagreements": [r["id"] for r in records if not r["label_agrees"]],
        },
        "no_plan_appropriateness": {
            "appropriate": len(appropriate),
            "no_plans": len(no_plans),
            "reasons": _counts(r["no_plan_reason"] for r in no_plans),
        },
        "expected_outcome_match": {
            "matched": len(expected_match),
            "total": n,
            "mismatches": [
                {"id": r["id"], "expected": r["expected"]["outcome"], "actual": r["outcome"]}
                for r in records
                if r["outcome"] != r["expected"]["outcome"]
            ],
        },
    }
    if mode == "hybrid":
        hybrid_used = [r for r in records if r["actual_mode"] == "hybrid"]
        fallbacks = [r for r in records if r["actual_mode"] == "rules_fallback"]
        injected = [r for r in records if r["ai_failure"]]
        summary["ai_arm"] = {
            "provider_arm": arm,
            "quality_evaluated": arm == "hybrid_live",
            "note": (
                "mock provider: integration and fallback behaviour only — NOT AI quality"
                if arm != "hybrid_live"
                else "real model; see run_meta.json for model/prompt/settings"
            ),
            "ai_used": len(hybrid_used),
            "fallbacks": len(fallbacks),
            "fallback_reasons": _counts(r["ai"]["fallback_reason"] for r in fallbacks if r["ai"]),
            "injected_failures": len(injected),
            "injected_failures_fell_back": sum(
                1 for r in injected if r["actual_mode"] == "rules_fallback"
            ),
            "violations_after_ai_order": sum(1 for r in hybrid_used if r["independent_violations"]),
            "ids_dropped_by_rules": sum(len(r["ai"]["dropped_ids"]) for r in records if r["ai"]),
        }
    return summary


def _counts(values) -> dict:
    out: dict = {}
    for v in values:
        out[str(v)] = out.get(str(v), 0) + 1
    return dict(sorted(out.items()))


def write_results(out: Path, records: list[dict], summary: dict, meta: dict) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "per_scenario.json").write_text(json.dumps(records, indent=2) + "\n")
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    (out / "run_meta.json").write_text(json.dumps(meta, indent=2) + "\n")
    with (out / "per_scenario.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "id",
                "category",
                "expected_outcome",
                "feasible_truth",
                "outcome",
                "actual_mode",
                "no_plan_reason",
                "fallback_reason",
                "exercise_ids",
                "sets",
                "estimated_minutes",
                "independent_violations",
            ]
        )
        for r in records:
            plan = r["plan"] or {}
            w.writerow(
                [
                    r["id"],
                    r["category"],
                    r["expected"]["outcome"],
                    r["ground_truth"]["feasible"],
                    r["outcome"],
                    r["actual_mode"] or "",
                    r["no_plan_reason"] or "",
                    (r["ai"] or {}).get("fallback_reason") or "",
                    " ".join(e["exercise_id"] for e in plan.get("exercises", [])),
                    plan.get("exercises", [{}])[0].get("sets", "") if plan else "",
                    plan.get("estimated_minutes", ""),
                    "; ".join(r["independent_violations"] or []),
                ]
            )


def run(
    mode: str,
    out_root: Path,
    live: bool = False,
    catalog_path: Path = V1_CATALOG,
    extended: bool = False,
    scenarios_path: Path = SCENARIOS_FILE,
) -> tuple[list[dict], dict]:
    from app.config import get_settings

    settings = get_settings()
    doc = load_scenarios(scenarios_path)
    catalog = load_catalog(catalog_path)
    eval_catalog = ev.load_catalog(catalog_path)
    arm = "rules" if mode == "rules" else ("hybrid_live" if live else "hybrid_mock")
    started = datetime.now(UTC)
    timings: dict[str, float] = {}
    records = [
        run_scenario(s, mode, catalog, eval_catalog, live, settings, extended, timings)
        for s in doc["scenarios"]
    ]
    summary = summarise(records, mode, arm)
    meta = {
        "arm": arm,
        "started_at": started.isoformat(),
        "finished_at": datetime.now(UTC).isoformat(),
        "scenarios_version": doc["version"],
        "scenarios_file": str(scenarios_path.relative_to(ROOT)),
        "catalog_file": str(catalog_path.relative_to(ROOT)),
        "catalog_source_commit": catalog.provenance.commit,
        "catalog_count": catalog.provenance.count,
        "git_commit": _git_commit(),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "ai": {
            "provider": settings.ai_provider if live else ("mock" if mode == "hybrid" else None),
            "model": settings.ai_model
            if live
            else ("mock-reverse-order" if mode == "hybrid" else None),
            "prompt_version": PROMPT_VERSION if mode == "hybrid" else None,
            "timeout_seconds": settings.ai_timeout_seconds if live else None,
            "settings": {"effort": "low", "max_retries": 0} if live else None,
        },
    }
    write_results(out_root / arm, records, summary, meta)
    if extended:
        (out_root / arm / "metrics.json").write_text(
            json.dumps(m2.summarise(records), indent=2) + "\n"
        )
        (out_root / arm / "timing.json").write_text(json.dumps(_timing(timings), indent=2) + "\n")
    return records, summary


def _timing(timings: dict[str, float]) -> dict:
    """Generation time of the first call per scenario — machine-dependent, never compared."""
    values = sorted(timings.values())
    if not values:
        return {"note": "no calls", "per_scenario_ms": {}}
    return {
        "note": "wall-clock ms of generate() per scenario on the machine in run_meta.json",
        "calls": len(values),
        "mean_ms": round(sum(values) / len(values), 3),
        "median_ms": values[len(values) // 2],
        "p95_ms": values[min(len(values) - 1, int(len(values) * 0.95))],
        "max_ms": values[-1],
        "per_scenario_ms": timings,
    }


def _diff_dir(fresh: Path, committed: Path, names: tuple[str, ...], label: str) -> int:
    failures = 0
    for name in names:
        a, b = fresh / name, committed / name
        if not b.exists() or a.read_bytes() != b.read_bytes():
            print(f"DIFF: {label}/{name} differs from committed results")
            failures += 1
    return failures


def check(out_root: Path, v2_root: Path = BASELINE_V2_DIR) -> int:
    """Rerun the deterministic arms into a temp dir and compare with the committed files.

    v1 (`results/`) is checked against the frozen 57-exercise catalog; baseline-v2 is checked when
    it exists (every file except run_meta.json and timing.json), including the version-2 scenario
    set under `scenarios-v2/` once it has been committed.
    """
    failures = 0
    with tempfile.TemporaryDirectory() as tmp:
        for mode in ("rules", "hybrid"):
            run(mode, Path(tmp))
            arm = "rules" if mode == "rules" else "hybrid_mock"
            failures += _diff_dir(Path(tmp) / arm, out_root / arm, COMPARED_FILES, arm)
    if v2_root.exists():
        with tempfile.TemporaryDirectory() as tmp:
            run_v2(Path(tmp))
            for label in V2_CATALOGS:
                for arm in ("rules", "hybrid_mock"):
                    failures += _diff_dir(
                        Path(tmp) / label / arm,
                        v2_root / label / arm,
                        V2_COMPARED_FILES,
                        f"baseline-v2/{label}/{arm}",
                    )
            failures += _diff_dir(Path(tmp), v2_root, ("comparison.json",), "baseline-v2")
            for label in SCENARIO_SETS:
                if not (v2_root / label).exists():
                    continue
                for arm in ("rules", "hybrid_mock"):
                    failures += _diff_dir(
                        Path(tmp) / label / arm,
                        v2_root / label / arm,
                        V2_COMPARED_FILES,
                        f"baseline-v2/{label}/{arm}",
                    )
                failures += _diff_dir(
                    Path(tmp) / label, v2_root / label, ("comparison.json",), f"baseline-v2/{label}"
                )
    print("check: OK (byte-identical)" if not failures else f"check: {failures} file(s) differ")
    return 1 if failures else 0


def run_v2(root: Path) -> dict:
    """Baseline v2: both catalogs x both deterministic arms, plus the comparison file."""
    comparison: dict = {
        "version": 2,
        "scenarios_version": load_scenarios()["version"],
        "note": (
            "Same 40 frozen scenarios on the 57-exercise catalog the v1 results used and on the "
            "committed expanded catalog. The scenarios' pre-labelled expectations describe the "
            "57-exercise catalog, so 'expected_outcome_match' is reported but is not a target for "
            "the expanded catalog; ground truth comes from eval_validator on each catalog. "
            "Generation time is in <catalog>/<arm>/timing.json and is machine-dependent."
        ),
        "catalogs": {},
    }
    for label, path in V2_CATALOGS.items():
        comparison["catalogs"][label] = {"file": str(path.relative_to(ROOT)), "arms": {}}
        for mode in ("rules", "hybrid"):
            arm = "rules" if mode == "rules" else "hybrid_mock"
            _, summary = run(mode, root / label, catalog_path=path, extended=True)
            metrics = json.loads((root / label / arm / "metrics.json").read_text())
            comparison["catalogs"][label]["catalog_size"] = metrics["coverage"]["catalog_size"]
            comparison["catalogs"][label]["arms"][arm] = _arm_summary(metrics, summary)
    if ANNOTATION_REVIEW.exists():
        review = json.loads(ANNOTATION_REVIEW.read_text())
        comparison["annotation_review_sample"] = {
            "file": str(ANNOTATION_REVIEW.relative_to(ROOT)),
            **review["summary"],
        }
    (root / "comparison.json").write_text(json.dumps(comparison, indent=2) + "\n")
    for label in SCENARIO_SETS:
        run_scenario_set(root / label, label)
    return comparison


def run_scenarios_v2(root: Path) -> dict:
    """The version-2 scenario set (#48) on the catalog its labels describe, both arms."""
    return run_scenario_set(root, SCENARIOS_V2_LABEL)


SET_NOTES = {
    SCENARIOS_V2_LABEL: (
        "Second scenario set: locations with the equipment imported in #44 and #46 "
        "(kettlebells, barbell, bands, pull-up bar, medicine ball, exercise ball, E-Z curl "
        "bar, foam roller). Since #53 it runs on a frozen copy of the 552-exercise catalog its "
        "labels describe (evaluation/fixtures/catalog-v2.json), so these results never move. "
        "Expected outcomes were pre-labelled with eval_validator.feasibility on that catalog, so "
        "'expected_outcome_match' is a target here. Generation time is in <arm>/timing.json and "
        "is machine-dependent."
    ),
    SCENARIOS_V3_LABEL: (
        "Third scenario set (#53): the version-2 scenarios relabelled on the committed 747-"
        "exercise catalog (two labels flip: two bodyweight neck isometrics are beginner mains) "
        "plus locations with the #53 gear (cable stations, suspension trainer, strongman and "
        "conditioning kit, the new machines, neck work), run on the live catalog. Expected "
        "outcomes were pre-labelled with eval_validator.feasibility on that catalog, so "
        "'expected_outcome_match' is a target here. Generation time is in <arm>/timing.json and "
        "is machine-dependent."
    ),
    SCENARIOS_CARDIO_LABEL: (
        "Cardio scenario set (#54): locations with cardio equipment (stationary bike, treadmill, "
        "elliptical, rower, stair climber, jump rope, bicycle, skates, outdoors) asked for a "
        "cardio session (goal: cardio) or a strength session with a cardio finisher, with "
        "restriction, time, history and hybrid-failure cases, run on the live catalog. Expected "
        "outcomes were pre-labelled with eval_validator.feasibility on that catalog, so "
        "'expected_outcome_match' is a target here. Strength-oriented completeness measures "
        "(families, patterns) are reported but do not apply to a one-block cardio plan. "
        "Generation time is in <arm>/timing.json and is machine-dependent."
    ),
}


def run_scenario_set(root: Path, label: str) -> dict:
    """One scenario set on the catalog it is pinned to, both deterministic arms."""
    scenarios_file, catalog_path = SCENARIO_SETS[label]
    doc = load_scenarios(scenarios_file)
    comparison: dict = {
        "version": 2,
        "scenarios_file": str(scenarios_file.relative_to(ROOT)),
        "scenarios_version": doc["version"],
        "scenarios": len(doc["scenarios"]),
        "catalog": {"file": str(catalog_path.relative_to(ROOT))},
        "note": SET_NOTES[label],
        "arms": {},
    }
    for mode in ("rules", "hybrid"):
        arm = "rules" if mode == "rules" else "hybrid_mock"
        _, summary = run(
            mode, root, catalog_path=catalog_path, extended=True, scenarios_path=scenarios_file
        )
        metrics = json.loads((root / arm / "metrics.json").read_text())
        comparison["catalog"]["size"] = metrics["coverage"]["catalog_size"]
        comparison["arms"][arm] = {
            **_arm_summary(metrics, summary),
            "expected_outcome_mismatches": summary["expected_outcome_match"]["mismatches"],
            "label_disagreements": summary["feasible_case_coverage"]["label_disagreements"],
            "incorrect_no_plans": summary["feasible_case_coverage"]["incorrect_no_plans"],
        }
    (root / "comparison.json").write_text(json.dumps(comparison, indent=2) + "\n")
    return comparison


def _arm_summary(metrics: dict, summary: dict) -> dict:
    """The comparison.json row for one arm (same keys for every catalog and scenario set)."""
    return {
        "plans": metrics["plans_returned"],
        "no_plans": metrics["no_plans"],
        "feasible_per_ground_truth": metrics["feasible_per_ground_truth"],
        "expected_outcome_match": summary["expected_outcome_match"]["matched"],
        "violations_total": metrics["constraint_violations"]["total"],
        "violations_by_rule": metrics["constraint_violations"]["by_rule"],
        "mean_eligible": metrics["coverage"]["mean_eligible"],
        "min_eligible": metrics["coverage"]["min_eligible"],
        "mean_eligible_share": metrics["coverage"]["mean_eligible_share"],
        "scenarios_with_all_five_families": metrics["coverage"]["scenarios_with_all_five_families"],
        "mean_distinct_patterns": metrics["completeness"]["mean_distinct_patterns"],
        "mean_families_covered": metrics["completeness"]["mean_families_covered"],
        "plans_covering_all_available_families": metrics["completeness"][
            "plans_covering_all_available_families"
        ],
        "plans_within_budget": metrics["completeness"]["plans_within_budget"],
        "mean_budget_utilisation": metrics["completeness"]["mean_budget_utilisation"],
        "variety_mean_consecutive_overlap": metrics["variety"]["mean_consecutive_overlap"],
        "variety_identical_consecutive": metrics["variety"][
            "scenarios_with_identical_consecutive_plans"
        ],
        "variety_mean_distinct_share": metrics["variety"]["mean_distinct_share"],
    }


def review_sheet(out_root: Path, hybrid_arm: str) -> None:
    rules_recs = {
        r["id"]: r for r in json.loads((out_root / "rules" / "per_scenario.json").read_text())
    }
    hyb_recs = {
        r["id"]: r for r in json.loads((out_root / hybrid_arm / "per_scenario.json").read_text())
    }
    doc = load_scenarios()
    rng = random.Random(REVIEW_SEED)
    review_dir = out_root / "review"
    review_dir.mkdir(parents=True, exist_ok=True)
    key: dict = {"hybrid_arm": hybrid_arm, "seed": REVIEW_SEED, "pairs": {}}
    lines = [
        "# Blind paired review sheet",
        "",
        f"Hybrid arm: `{hybrid_arm}`. Do **not** open `review_key.json` before scoring.",
        "Score each plan on the four rubric criteria (1–5; history awareness `n/a` when the",
        "scenario has no history) in `human_scores.csv`.",
        "",
    ]
    rows = []
    for s in doc["scenarios"]:
        if not s["paired_review"]:
            continue
        a, b = rules_recs[s["id"]], hyb_recs[s["id"]]
        if not (a["plan"] and b["plan"]):
            continue
        identical = a["plan"]["exercises"] == b["plan"]["exercises"]
        order = ["rules", "hybrid"]
        rng.shuffle(order)
        key["pairs"][s["id"]] = {"A": order[0], "B": order[1], "identical": identical}
        plans = {"rules": a["plan"], "hybrid": b["plan"]}
        inp = s["input"]
        lines += [
            f"## {s['id']} — {s['title']}",
            "Equipment: bodyweight"
            + (", " + ", ".join(inp["equipment"]) if inp["equipment"] else "")
            + f" · {inp['minutes']} min · {inp['level']}"
            + (f" · avoid {', '.join(inp['excluded_tags'])}" if inp["excluded_tags"] else "")
            + (f" · recent sessions: {inp['recent_sessions']}" if inp["recent_sessions"] else ""),
            "",
        ]
        if identical:
            lines += ["_Plan A and Plan B are identical (the hybrid arm fell back to rules)._", ""]
        for letter, mode in (("A", order[0]), ("B", order[1])):
            p = plans[mode]
            lines.append(
                f"**Plan {letter}** — warm-up: {p['warm_up']['suggestion']}; "
                f"≈{p['estimated_minutes']} min"
            )
            for i, e in enumerate(p["exercises"], 1):
                dose = (
                    f"{e['sets']}×{e['reps']} reps"
                    if e["reps"] is not None
                    else f"{e['sets']}×{e['hold_seconds']}s hold"
                )
                lines.append(f"{i}. {e['exercise_id'].replace('_', ' ')} ({e['pattern']}) — {dose}")
            lines.append("")
            rows.append([s["id"], letter, "", "", "", "" if inp["recent_sessions"] else "n/a", ""])
    (review_dir / "review_sheet.md").write_text("\n".join(lines))
    (review_dir / "review_key.json").write_text(json.dumps(key, indent=2) + "\n")
    scores = review_dir / "human_scores.csv"
    if not scores.exists():
        with scores.open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(
                [
                    "scenario_id",
                    "plan",
                    "relevance",
                    "variety",
                    "practicality",
                    "history_awareness",
                    "comment",
                ]
            )
            w.writerows(rows)
    print(f"review sheet: {len(key['pairs'])} pairs → {review_dir}")


def score(out_root: Path) -> None:
    review_dir = out_root / "review"
    key = json.loads((review_dir / "review_key.json").read_text())
    per_mode: dict[str, list[float]] = {"rules": [], "hybrid": []}
    per_scenario: dict[str, dict[str, float]] = {}
    with (review_dir / "human_scores.csv").open() as f:
        for row in csv.DictReader(f):
            vals = [row[c] for c in ("relevance", "variety", "practicality", "history_awareness")]
            nums = [float(v) for v in vals if v not in ("", "n/a")]
            if not nums:
                continue
            mode = key["pairs"][row["scenario_id"]][row["plan"]]
            mean = sum(nums) / len(nums)
            per_mode[mode].append(mean)
            per_scenario.setdefault(row["scenario_id"], {})[mode] = mean
    deltas = [
        v["hybrid"] - v["rules"] for v in per_scenario.values() if {"rules", "hybrid"} <= set(v)
    ]
    result = {
        "hybrid_arm": key["hybrid_arm"],
        "quality_evaluated": key["hybrid_arm"] == "hybrid_live",
        "scored_scenarios": len(per_scenario),
        "paired": len(deltas),
        "means": {m: (round(sum(v) / len(v), 2) if v else None) for m, v in per_mode.items()},
        "medians": {m: (sorted(v)[len(v) // 2] if v else None) for m, v in per_mode.items()},
        "mean_delta_hybrid_minus_rules": round(sum(deltas) / len(deltas), 2) if deltas else None,
        "hybrid_better": sum(1 for d in deltas if d > 0),
        "rules_better": sum(1 for d in deltas if d < 0),
        "ties": sum(1 for d in deltas if d == 0),
        "note": "single rater; no significance test; n is small",
    }
    (review_dir / "scores.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


def _git_commit() -> str | None:
    try:
        return subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            cwd=ROOT,
            check=True,
        ).stdout.strip()
    except Exception:
        return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--mode", choices=["rules", "hybrid"])
    ap.add_argument("--live", action="store_true", help="hybrid: call the configured real provider")
    ap.add_argument("--out", type=Path, default=RESULTS_DIR)
    ap.add_argument(
        "--catalog",
        type=Path,
        default=V1_CATALOG,
        help="catalog for --mode runs (default: the frozen 57-exercise catalog of the v1 results)",
    )
    ap.add_argument("--check", action="store_true")
    ap.add_argument(
        "--v2",
        action="store_true",
        help="run baseline-v2 (both catalogs and the version-2 scenario set, extended metrics) "
        "into --out",
    )
    ap.add_argument("--review-sheet", action="store_true")
    ap.add_argument("--hybrid-arm", default="hybrid_mock", choices=["hybrid_mock", "hybrid_live"])
    ap.add_argument("--score", action="store_true")
    args = ap.parse_args(argv)
    if args.check:
        return check(args.out)
    if args.v2:
        out = args.out if args.out != RESULTS_DIR else BASELINE_V2_DIR
        comparison = run_v2(out)
        print(json.dumps(comparison, indent=2))
        for label in SCENARIO_SETS:
            print(json.dumps(json.loads((out / label / "comparison.json").read_text()), indent=2))
        return 0
    if args.review_sheet:
        review_sheet(args.out, args.hybrid_arm)
        return 0
    if args.score:
        score(args.out)
        return 0
    if not args.mode:
        ap.error("--mode is required")
    _, summary = run(args.mode, args.out, live=args.live, catalog_path=args.catalog)
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
