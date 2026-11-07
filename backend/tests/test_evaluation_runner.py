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
