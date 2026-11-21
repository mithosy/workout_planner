"""Issue #6: the 40-scenario suite is a fast CI subset in rules and hybrid(mock) modes."""

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "evaluation"))


def _runner():
    spec = importlib.util.spec_from_file_location(
        "run_evaluation", ROOT / "evaluation" / "run_evaluation.py"
    )
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def test_scenarios_file_is_frozen_mix() -> None:
    doc = json.loads((ROOT / "evaluation" / "scenarios.json").read_text())
    s = doc["scenarios"]
    assert len(s) == 40 and len({x["id"] for x in s}) == 40
    cats = {}
    for x in s:
        cats[x["category"]] = cats.get(x["category"], 0) + 1
    assert cats["equipment"] == 10 and cats["time"] == 10
    assert cats["restriction"] + cats["experience"] == 10
    assert cats["history"] + cats["failure"] == 10
    assert sum(x["paired_review"] for x in s) >= 20
    assert {x["expected"]["outcome"] for x in s} == {"plan", "no_plan", "rejected_input"}
    assert any(x["ai_failure"] for x in s)


def test_rules_mode_all_defined_and_deterministic(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("AWP_AI_API_KEY", raising=False)
    mod = _runner()
    _, summary = mod.run("rules", tmp_path / "a")
    assert summary["generator_reliability"]["defined_outcomes"] == 40
    assert summary["generator_reliability"]["unhandled_errors"] == []
    c = summary["hard_rule_compliance"]
    assert c["passed"] == c["returned_plans"] and c["violations"] == {}
    assert c["app_validator_disagreements"] == []
    assert (
        summary["no_plan_appropriateness"]["appropriate"]
        == summary["no_plan_appropriateness"]["no_plans"]
    )
    assert summary["feasible_case_coverage"]["label_disagreements"] == []
    mod.run("rules", tmp_path / "b")
    for name in ("per_scenario.json", "summary.json", "per_scenario.csv"):
        assert (tmp_path / "a/rules" / name).read_bytes() == (
            tmp_path / "b/rules" / name
        ).read_bytes()


def test_hybrid_mock_mode_integration(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("AWP_AI_API_KEY", raising=False)
    mod = _runner()
    _, summary = mod.run("hybrid", tmp_path)
    assert summary["arm"] == "hybrid_mock" and summary["ai_arm"]["quality_evaluated"] is False
    assert summary["generator_reliability"]["defined_outcomes"] == 40
    c = summary["hard_rule_compliance"]
    assert c["passed"] == c["returned_plans"] and c["violations"] == {}
    ai = summary["ai_arm"]
    assert ai["injected_failures"] == 5 and ai["injected_failures_fell_back"] == 5
    assert ai["violations_after_ai_order"] == 0
    assert set(ai["fallback_reasons"]) >= {
        "malformed_output",
        "timeout",
        "no_key",
        "invalid_ids",
        "provider_error",
    }


# ---- baseline v2 (issue #46) ----


def test_v1_results_are_pinned_to_the_frozen_catalog() -> None:
    mod = _runner()
    assert mod.V1_CATALOG.name == "catalog-v1.json"
    frozen = json.loads(mod.V1_CATALOG.read_text())
    assert frozen["provenance"]["count"] == 57
    for arm in ("rules", "hybrid_mock"):
        meta = json.loads((ROOT / "evaluation" / "results" / arm / "run_meta.json").read_text())
        assert meta["catalog_count"] == 57


def test_metrics_v2_functions() -> None:
    import metrics_v2 as m2

    cat = {
        "A": {"id": "A", "pattern": "squat", "equipment": [], "level": "beginner", "tags": []},
        "B": {
            "id": "B",
            "pattern": "push_horizontal",
            "equipment": [],
            "level": "beginner",
            "tags": [],
        },
        "C": {
            "id": "C",
            "pattern": "hinge",
            "equipment": ["mat"],
            "level": "beginner",
            "tags": ["floor"],
        },
        "W": {"id": "W", "pattern": "mobility", "equipment": [], "level": "beginner", "tags": []},
    }
    inp = {
        "equipment": [],
        "minutes": 30,
        "level": "beginner",
        "excluded_exercise_ids": [],
        "excluded_tags": [],
        "recent_sessions": [],
    }
    cov = m2.coverage(cat, inp)
    assert cov["eligible"] == 2 and cov["by_pattern"] == {"push_horizontal": 1, "squat": 1}
    assert cov["families_available"] == 2 and cov["warm_up_options"] == 1
    plan = {
        "warm_up": {"exercise_id": "W"},
        "exercises": [
            {"exercise_id": "A", "pattern": "squat"},
            {"exercise_id": "B", "pattern": "push_horizontal"},
        ],
        "total_seconds": 900,
    }
    comp = m2.completeness(plan, cat, inp, cov)
    assert comp["families_covered"] == 2 and comp["families_covered_of_available"] == 1.0
    assert comp["within_budget"] and comp["budget_utilisation"] == 0.5
    assert m2.violations_by_rule(["equipment: A needs ['mat']", "duration: x"]) == {
        "equipment": 1,
        "experience": 0,
        "restrictions": 0,
        "volume": 0,
        "duration": 1,
        "catalog": 0,
    }
    calls: list[list[list[str]]] = []

    def fake(recent: list[list[str]]) -> list[str] | None:
        calls.append(recent)
        return ["A", "B"] if len(calls) % 2 else ["B", "C"]

    var = m2.variety(inp, fake, sessions=3)
    assert var["sessions"] == 3 and calls[1] == [["A", "B"]] and calls[2][0] == ["B", "C"]
    assert var["mean_consecutive_overlap"] == 0.5 and var["distinct_exercises"] == 3


def test_baseline_v2_runs_both_catalogs_and_is_deterministic(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("AWP_AI_API_KEY", raising=False)
    mod = _runner()
    a = mod.run_v2(tmp_path / "a")
    mod.run_v2(tmp_path / "b")
    assert set(a["catalogs"]) == {"catalog-v1", "catalog-expanded"}
    assert a["catalogs"]["catalog-v1"]["catalog_size"] == 57
    assert a["catalogs"]["catalog-expanded"]["catalog_size"] > 400
    for label in a["catalogs"]:
        for arm in ("rules", "hybrid_mock"):
            summary = a["catalogs"][label]["arms"][arm]
            assert summary["violations_total"] == 0
            assert summary["plans_within_budget"] == summary["plans"]
            for name in mod.V2_COMPARED_FILES:
                assert (tmp_path / "a" / label / arm / name).read_bytes() == (
                    tmp_path / "b" / label / arm / name
                ).read_bytes()
            assert (tmp_path / "a" / label / arm / "timing.json").exists()
    assert (tmp_path / "a" / "comparison.json").read_bytes() == (
        tmp_path / "b" / "comparison.json"
    ).read_bytes()
    # the expanded catalog can only widen what is feasible, never violate a rule
    v1 = a["catalogs"]["catalog-v1"]["arms"]["rules"]
    v2 = a["catalogs"]["catalog-expanded"]["arms"]["rules"]
    assert v2["plans"] >= v1["plans"] and v2["mean_eligible"] > v1["mean_eligible"]
