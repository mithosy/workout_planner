"""Issue #85: the three-arm history experiment harness, on the mock provider only.

Nothing here calls a provider: the live arms are refused without a key, `--estimate` builds the
prompts without sending them, and the mock arms are deterministic.
"""

import csv
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
EVAL = ROOT / "evaluation"
sys.path.insert(0, str(EVAL))


def _module():
    spec = importlib.util.spec_from_file_location(
        "history_experiment", EVAL / "history_experiment.py"
    )
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def no_key(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """No key from the environment or a developer backend/.env: Settings reads ./.env relative to
    the working directory, so the test runs from an empty temporary directory."""
    for var in ("AWP_AI_API_KEY", "AWP_AI_PROVIDER", "AWP_AI_MODEL", "AWP_ROBOFLOW_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.chdir(tmp_path)
    from app.config import get_settings

    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_scenarios_are_frozen_and_labels_rederive() -> None:
    import eval_validator as ev

    doc = json.loads((EVAL / "scenarios.history.v1.json").read_text())
    s = doc["scenarios"]
    assert doc["version"] == 1 and len(s) == 15 and len({x["id"] for x in s}) == 15
    catalog = ev.load_catalog(ROOT / "data" / "sample" / "exercises.json")
    for x in s:
        truth = ev.feasibility(catalog, x["input"])
        assert truth["feasible"] == x["expected"]["feasible"], x["id"]
        for sess in x["input"]["recent_sessions"]:
            assert all(i in catalog for i in sess), x["id"]
        for eid, last in x["input"]["load_history"].items():
            assert eid in catalog and last["sets"], x["id"]
    # the four states per location: none, one, three, three + older loads (bodyweight: no loads)
    states = {x["id"][-1] for x in s}
    assert states == {"0", "1", "3", "4"}
    assert all(not x["input"]["load_history"] for x in s if x["id"].startswith("HX-B"))
    older = next(x for x in s if x["id"] == "HX-A4")
    window = {i for sess in older["input"]["recent_sessions"] for i in sess}
    assert any(eid not in window for eid in older["input"]["load_history"])


def test_hints_use_the_apps_progression_rule() -> None:
    mod = _module()
    doc = json.loads((EVAL / "scenarios.history.v1.json").read_text())
    a1 = next(x for x in doc["scenarios"] if x["id"] == "HX-A1")["input"]
    hints = mod.hints_from_history(a1["load_history"])
    assert hints["Dumbbell_Squat_To_A_Bench"].change == "up"  # 14 kg, reached, effort 6
    assert hints["Dumbbell_Squat_To_A_Bench"].rule_kg == 16.0
    assert hints["Dumbbell_Bench_Press"].change == "same"  # effort 7
    assert hints["Dumbbell_Incline_Row"].change == "same"  # 8 of 10 reps: not short, not reached
    assert hints["Stiff-Legged_Dumbbell_Deadlift"].rule_kg == 20.0


def test_mock_arms_are_deterministic_and_the_no_history_arm_strips(no_key, tmp_path: Path) -> None:
    mod = _module()
    from app.ai.provider import MockProvider

    strip, keep = MockProvider(), MockProvider()
    recs_a, sum_a = mod.run_arm("ai_nohistory_mock", tmp_path / "x", provider=strip)
    recs_b, sum_b = mod.run_arm("ai_history_mock", tmp_path / "x", provider=keep)
    rules_recs, rules_sum = mod.run_arm("rules_history", tmp_path / "x")
    for recs, summ in ((recs_a, sum_a), (recs_b, sum_b), (rules_recs, rules_sum)):
        assert summ["scenarios"] == 15 and summ["defined_outcomes"] == 15
        assert summ["violations_total"] == 0 and summ["expected_outcome_matched"] == 15
        assert all(r["latency_ms"] is None and r["usage"] is None for r in recs)  # mock: stripped
    # what the model was sent: no history and no load hints in the stripped arm, both otherwise
    sent_strip = [json.loads(c.user) for c in strip.calls]
    sent_keep = [json.loads(c.user) for c in keep.calls]
    assert sent_strip and all(c["recent_sessions_exercise_ids"] == [] for c in sent_strip)
    assert all("load_hints" not in c for c in sent_strip)
    assert any(c["recent_sessions_exercise_ids"] for c in sent_keep)
    assert any("load_hints" in c for c in sent_keep)
    assert {c.prompt_version for c in strip.calls} == {"v1"}
    assert "v2" in {c.prompt_version for c in keep.calls}
    assert all(r["history_stripped"] for r in recs_a) and not any(
        r["history_stripped"] for r in recs_b
    )
    # the record keeps the scenario's real history so the metrics judge against it
    assert recs_a[3]["input"]["recent_sessions"]
    assert sum_a["quality_evaluated"] is False and "NOT a result" in sum_a["note"]
    # twice → identical bytes
    mod.run_arm("ai_history_mock", tmp_path / "y", provider=MockProvider())
    for name in ("per_scenario.json", "summary.json"):
        assert (tmp_path / "x/ai_history_mock" / name).read_bytes() == (
            tmp_path / "y/ai_history_mock" / name
        ).read_bytes()


def test_history_and_progression_metrics(no_key, tmp_path: Path) -> None:
    mod = _module()
    recs, summ = mod.run_arm("rules_history", tmp_path / "r")
    by = {r["id"]: r for r in recs}
    assert by["HX-A0"]["history"] is None  # no history → n/a, never 0
    h = by["HX-A3"]["history"]
    assert h["plan_size"] == 5 and 0 <= h["overlap_last"] <= 1
    assert h["feasible_alternatives_outside_last"] >= h["plan_size"]
    # with alternatives for every slot the rules planner repeats nothing from the last session
    assert h["in_last_session"] == 0
    # loads only show where a hinted exercise is picked: the older-loads state makes that happen
    assert by["HX-A4"]["progression"]["loads_shown"] > 0
    assert by["HX-A1"]["progression"]["first_time_notes"] > 0  # dumbbell exercises, no weight yet
    shown = [p for p in by["HX-A4"]["progression"]["per_exercise"] if p["shown_kg"] is not None]
    assert all(p["shown_source"] == "rules" and p["hint_kg"] == p["shown_kg"] for p in shown)
    assert summ["progression"]["loads_shown"] == sum(
        r["progression"]["loads_shown"] for r in recs if r["progression"]
    )
    assert by["HX-B3"]["progression"]["history_has_loads"] is False


def test_estimate_counts_calls_without_sending(no_key, monkeypatch: pytest.MonkeyPatch) -> None:
    mod = _module()
    import app.ai.provider as provider

    def boom(*a, **k):  # any provider construction would be a live call in disguise
        raise AssertionError("no provider may be built by --estimate")

    monkeypatch.setattr(provider, "ClaudeProvider", boom)
    monkeypatch.setattr(provider, "OpenAIProvider", boom)
    est = mod.estimate()
    assert est["total_calls"] == 30 and set(est["arms"]) == {"ai_nohistory", "ai_history"}
    assert all(v["calls"] == 15 for v in est["arms"].values())
    assert est["total_est_input_tokens"] > 30 * 500
    assert est["assumptions"]["retries"] == 0 and est["configured"]["key_present"] is False
    assert "gpt-6-luna" in est["cost_estimate_usd"]
    text = mod.render_estimate(est)
    assert "planned calls: 30" in text and "no call is made" in text


def test_live_arm_is_refused_without_the_cli_flag_and_without_a_key(
    no_key, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mod = _module()
    # 1. direct calls (tests, notebooks) can never start a paid arm, key or no key
    monkeypatch.setenv("AWP_AI_API_KEY", "test-key-not-a-real-credential")
    monkeypatch.setenv("AWP_AI_PROVIDER", "openai")
    from app.config import get_settings

    get_settings.cache_clear()
    with pytest.raises(SystemExit, match="only through the CLI with --live"):
        mod.run_arm("ai_history", tmp_path / "live")
    # 2. the CLI path without a key is refused before any provider is built
    monkeypatch.delenv("AWP_AI_API_KEY")
    get_settings.cache_clear()
    with pytest.raises(SystemExit, match="AWP_AI_API_KEY"):
        mod.run_arm("ai_history", tmp_path / "live", allow_live=True)
    assert not (tmp_path / "live").exists()


def test_review_sheet_is_blind_and_score_joins(no_key, tmp_path: Path) -> None:
    mod = _module()
    from app.ai.provider import MockProvider

    arms = ["rules_history", "ai_nohistory_mock", "ai_history_mock"]
    mod.run_arm(arms[0], tmp_path)
    mod.run_arm(arms[1], tmp_path, provider=MockProvider())
    mod.run_arm(arms[2], tmp_path, provider=MockProvider())
    mod.review_sheet(tmp_path, arms)
    sheet = (tmp_path / "review" / "review_sheet.md").read_text()
    key = json.loads((tmp_path / "review" / "review_key.json").read_text())
    for word in ("rules_history", "ai_nohistory", "ai_history", "mock", "tuned by AI", "rationale"):
        assert word not in sheet, word
    assert "**Plan A**" in sheet and "**Plan C**" in sheet
    assert len([k for k, v in key["scenarios"].items() if "skipped" not in v]) == 15
    letters = {key["scenarios"]["HX-A4"][x] for x in "ABC"}
    assert letters == set(arms)
    assert any(v["identical"] for v in key["scenarios"].values())  # mock arms often coincide
    # a rater fills the csv; --score joins it with the key per arm
    rows = list(csv.DictReader((tmp_path / "review" / "human_scores.csv").open()))
    assert rows and {r["plan"] for r in rows} == {"A", "B", "C"}
    assert all(r["history_awareness"] == "n/a" for r in rows if r["scenario_id"].endswith("0"))
    with (tmp_path / "review" / "human_scores.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=rows[0].keys())
        w.writeheader()
        for r in rows:
            arm = key["scenarios"][r["scenario_id"]][r["plan"]]
            score = {"rules_history": 4, "ai_nohistory_mock": 2, "ai_history_mock": 3}[arm]
            for c in ("relevance", "variety", "practicality"):
                r[c] = score
            w.writerow(r)
    result = mod.score(tmp_path)
    assert result["means"]["rules_history"] == 4.0
    assert result["delta_vs_rules"]["ai_history_mock"]["worse"] == 15
    assert result["quality_evaluated"] is False  # mock arms can never count as quality


def test_check_matches_the_committed_mock_files(no_key) -> None:
    assert _module().check() == 0


def test_report_is_computed_from_saved_files_without_calls(
    no_key, tmp_path: Path, monkeypatch
) -> None:
    mod = _module()
    import app.ai.provider as provider

    def boom(*a, **k):
        raise AssertionError("--report must not build a provider")

    monkeypatch.setattr(provider, "ClaudeProvider", boom)
    monkeypatch.setattr(provider, "OpenAIProvider", boom)
    out = mod.report(mod.OUT_DIR / "mock")  # the committed mock arms
    assert out["human_evaluation"] == "not conducted"
    assert set(out["arms"]) == {"rules_history", "ai_nohistory_mock", "ai_history_mock"}
    rules = out["arms"]["rules_history"]
    assert rules["label"] == "result" and "SYNTHETIC" in out["arms"]["ai_history_mock"]["label"]
    p = rules["primary"]
    assert p["compliance"]["plans_passing_every_hard_rule"] == "15/15"
    assert p["history_overlap"]["scenarios_with_history_and_plan"] == 11
    assert p["progression_policy"]["loads_shown"] == 9
    assert "cost" not in p and "latency_ms" not in p  # mock arms carry neither
    e = rules["exploratory"]
    assert set(e["by_history_state"]) == {
        "no history",
        "one session",
        "three sessions",
        "older loads",
    }
    assert e["time_utilisation"]["by_budget_minutes"]["60"]["plans"] == 4
    text = (mod.OUT_DIR / "mock" / "results.md").read_text()
    assert "Contains synthetic mock arms" in text and "**not conducted.**" in text
    assert "overall" in text.lower() and "not read as better training" in text
    for word in ("quality score", "better than"):
        assert word not in text.split("## 4. Limitations")[0].replace(
            "no overall quality score", ""
        )
