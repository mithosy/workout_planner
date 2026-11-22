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


# ---- scenario set version 2 (issue #48): the equipment imported in #44 and #46 ----

NEW_EQUIPMENT = {
    "kettlebells",
    "barbell",
    "bands",
    "pull_up_bar",
    "medicine_ball",
    "exercise_ball",
    "ez_curl_bar",
    "foam_roller",
}


def test_scenarios_v2_file_covers_the_new_equipment_and_is_labelled_by_the_validator() -> None:
    import eval_validator as ev

    v1 = json.loads((ROOT / "evaluation" / "scenarios.json").read_text())
    doc = json.loads((ROOT / "evaluation" / "scenarios.v2.json").read_text())
    s = doc["scenarios"]
    assert v1["version"] == 1 and doc["version"] == 2
    assert len({x["id"] for x in s}) == len(s) >= 40
    assert not {x["id"] for x in s} & {x["id"] for x in v1["scenarios"]}
    assert set(x["category"] for x in s) == {
        "equipment",
        "time",
        "restriction",
        "history",
        "failure",
    }
    assert doc["mix"] == {
        c: sum(1 for x in s if x["category"] == c) for c in dict.fromkeys(x["category"] for x in s)
    }
    # every new item appears on its own, in a combination, and for both user levels
    for item in NEW_EQUIPMENT:
        alone = [x for x in s if x["input"]["equipment"] == [item]]
        combined = [
            x for x in s if item in x["input"]["equipment"] and len(x["input"]["equipment"]) > 1
        ]
        assert alone and combined, item
        assert {x["input"]["level"] for x in alone} == {"beginner", "intermediate"}, item
    # restriction tags that bite on the new entries, history and failure injection
    assert any(
        "overhead" in x["input"]["excluded_tags"] and "pull_up_bar" in x["input"]["equipment"]
        for x in s
    )
    assert any(
        "bent_over" in x["input"]["excluded_tags"] and "barbell" in x["input"]["equipment"]
        for x in s
    )
    assert any(
        "jump" in x["input"]["excluded_tags"] and "medicine_ball" in x["input"]["equipment"]
        for x in s
    )
    assert sum(1 for x in s if x["input"]["recent_sessions"]) >= 3
    assert any(x["ai_failure"] for x in s)
    assert {x["expected"]["outcome"] for x in s} >= {"plan", "no_plan"}
    # labels are the independent validator's answer on the catalog the file names
    catalog = ev.load_catalog(ROOT / doc["catalog"]["file"])
    assert len(catalog) == doc["catalog"]["count"]
    for x in s:
        truth = ev.feasibility(catalog, x["input"])
        assert x["expected"]["feasible"] == truth["feasible"], x["id"]
        assert x["expected"]["outcome"] == ("plan" if truth["feasible"] else "no_plan"), x["id"]
        assert x["expected"]["no_plan_reason"] == (
            None if truth["feasible"] else truth["reason"]
        ), x["id"]
        assert x["expected"]["note"].strip(), x["id"]
        for session in x["input"]["recent_sessions"]:
            assert session  # never an empty session
        for eid in x["input"]["excluded_exercise_ids"]:
            assert eid in catalog, (x["id"], eid)


def test_scenarios_v2_run_is_deterministic_with_zero_violations(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.delenv("AWP_AI_API_KEY", raising=False)
    mod = _runner()
    a = mod.run_scenarios_v2(tmp_path / "a")
    mod.run_scenarios_v2(tmp_path / "b")
    assert a["scenarios_version"] == 2 and a["catalog"]["size"] > 400
    n = a["scenarios"]
    for arm in ("rules", "hybrid_mock"):
        row = a["arms"][arm]
        assert row["violations_total"] == 0 and row["plans"] + row["no_plans"] == n
        assert row["label_disagreements"] == [] and row["incorrect_no_plans"] == []
        assert row["plans_within_budget"] == row["plans"]
        records = json.loads((tmp_path / "a" / arm / "per_scenario.json").read_text())
        summary = json.loads((tmp_path / "a" / arm / "summary.json").read_text())
        assert summary["generator_reliability"]["unhandled_errors"] == []
        assert summary["generator_reliability"]["defined_outcomes"] == n
        for r in records:
            if r["outcome"] == "plan":
                assert r["independent_violations"] == [], r["id"]
                assert r["app_validator_passed"] is True, r["id"]
            assert r["outcome"] == r["expected"]["outcome"], r["id"]
        for name in mod.V2_COMPARED_FILES:
            assert (tmp_path / "a" / arm / name).read_bytes() == (
                tmp_path / "b" / arm / name
            ).read_bytes()
        assert (tmp_path / "a" / arm / "timing.json").exists()
    assert (tmp_path / "a" / "comparison.json").read_bytes() == (
        tmp_path / "b" / "comparison.json"
    ).read_bytes()
    # the hybrid arm fell back on every injected failure and never let the AI order violate a rule
    ai = json.loads((tmp_path / "a" / "hybrid_mock" / "summary.json").read_text())["ai_arm"]
    assert ai["injected_failures"] == ai["injected_failures_fell_back"] >= 2
    assert ai["violations_after_ai_order"] == 0


def test_run_v2_also_writes_the_scenarios_v2_set(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("AWP_AI_API_KEY", raising=False)
    mod = _runner()
    mod.run_v2(tmp_path)
    for arm in ("rules", "hybrid_mock"):
        for name in mod.V2_COMPARED_FILES:
            assert (tmp_path / mod.SCENARIOS_V2_LABEL / arm / name).exists()
    assert (tmp_path / mod.SCENARIOS_V2_LABEL / "comparison.json").exists()
    # the version-1 comparison file does not change shape because of the second set
    comparison = json.loads((tmp_path / "comparison.json").read_text())
    assert set(comparison["catalogs"]) == {"catalog-v1", "catalog-expanded"}
    assert mod.SCENARIOS_V2_LABEL not in comparison
