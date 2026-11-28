"""Issue #50: the live equipment-recognition evaluation harness, exercised on the synthetic replay.

Nothing here talks to Roboflow. run_live.py is driven with an httpx mock transport or refused
before any request (no key, missing photo); score.py is pure.
"""

import hashlib
import importlib.util
import io
import json
import sys
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from PIL import Image

from app.config import get_settings

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / "evaluation" / "equipment_recognition"
REPLAY = HARNESS / "fixtures" / "replay.json"
REPLAY_MANIFEST = HARNESS / "fixtures" / "manifest.replay.json"
TEST_KEY = "test-key-not-a-real-credential"


def _module(name: str):
    if str(HARNESS) not in sys.path:
        sys.path.insert(0, str(HARNESS))
    spec = importlib.util.spec_from_file_location(f"eqrec_{name}", HARNESS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = mod  # pydantic resolves forward references through sys.modules
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def fresh_settings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    """No key from the environment or a developer .env; settings re-read on every call."""
    monkeypatch.delenv("AWP_ROBOFLOW_API_KEY", raising=False)
    monkeypatch.delenv("ROBOFLOW_API_KEY", raising=False)
    monkeypatch.chdir(tmp_path)  # Settings reads ./.env relative to the working directory
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _score_replay(tmp_path: Path, name: str, *extra: str) -> dict:
    score = _module("score")
    out = tmp_path / name
    rc = score.main(
        [
            "--replay",
            str(REPLAY),
            "--manifest",
            str(REPLAY_MANIFEST),
            "--threshold",
            "0.4",
            "--out",
            str(out),
            *extra,
        ]
    )
    assert rc == 0
    return json.loads(out.read_text())


# --- score.py -----------------------------------------------------------------------------------


def test_replay_scoring_is_byte_identical_twice(tmp_path: Path, capsys) -> None:
    _score_replay(tmp_path, "a.json")
    _score_replay(tmp_path, "b.json")
    a, b = (tmp_path / "a.json").read_bytes(), (tmp_path / "b.json").read_bytes()
    assert a == b
    assert json.loads(a)["status"] == "replay-synthetic"
    assert "SYNTHETIC REPLAY" in capsys.readouterr().out


def test_designed_cases_give_expected_tp_fp_fn(tmp_path: Path) -> None:
    rep = _score_replay(tmp_path, "r.json")
    assert rep["images"]["listed_in_manifest"] == 7
    assert rep["images"]["scored"] == 6
    assert rep["images"]["per_split"] == {"tune": 3, "eval": 4}
    assert len(rep["images"]["per_group"]) == 7
    [skipped] = rep["images"]["not_evaluated"]
    assert skipped["file"] == "photos/replay/leg_press_dark.jpg" and "timeout" in skipped["reason"]

    m = rep["micro"]
    assert (m["tp"], m["fp"], m["fn"]) == (4, 1, 1)
    assert m["precision"] == 0.8 and m["recall"] == 0.8
    assert m["fp_unattributed_ambiguous"] == 0

    pc = rep["per_class"]
    assert pc["lat_pulldown_machine"] == {  # duplicate detection collapsed to one TP
        "tp": 1,
        "fp": 0,
        "fn": 0,
        "labelled_images": 1,
        "precision": 1.0,
        "recall": 1.0,
    }
    assert pc["leg_curl_machine"]["tp"] == 1  # ambiguous label, candidate present → clarified
    assert pc["dip_station"]["tp"] == 1 and pc["pull_up_bar"]["tp"] == 1  # one label, two items
    assert pc["smith_machine"]["fp"] == 1 and pc["smith_machine"]["recall"] == "n/a"
    assert pc["chest_press_machine"]["fn"] == 1 and pc["chest_press_machine"]["precision"] == "n/a"
    assert "lateral" not in json.dumps(pc)  # unsupported label never becomes a suggestion

    assert rep["negatives"] == {
        "pure_negative_images": 2,
        "false_suggestions_on_pure_negatives": 0,
        "images_with_unsupported_present": 3,
        "false_suggestions_on_images_with_unsupported_present": 0,
    }
    lab = rep["labels"]
    assert lab["ambiguous_labels_needing_clarification"] == 1
    assert lab["ambiguous_clarified_correct"] == 1 and lab["ambiguous_wrong"] == 0
    assert lab["unsupported_detections_images"] == 1
    assert lab["unknown_labels"] == ["cable crossover"]
    assert lab["below_threshold_detections"] == 1
    assert rep["missed"] == [
        {"file": "photos/replay/chest_press_corner.jpg", "equipment": ["chest_press_machine"]}
    ]
    assert "smith_machine" in rep["class_coverage"]["supported_equipment_without_labelled_photo"]
    assert rep["source"]["model_id"] == "gym-equipment-ersfc-ae34r/1"
    assert rep["source"]["mapping_version"] == 1 and rep["threshold"] == 0.4
    assert len(rep["image_hashes"]) == 7


def test_latency_median_and_p95_are_nearest_rank(tmp_path: Path) -> None:
    score = _module("score")
    rep = _score_replay(tmp_path, "r.json")
    # recorded: 412, 388, 455, 1210, 377, 402 (the timed-out image is excluded)
    expected = {"n": 6, "median": 402, "p95": 1210, "min": 377, "max": 1210}
    assert rep["latency_ms"] == {"roboflow": expected, "end_to_end": expected}  # one provider
    assert score.nearest_rank([4, 1, 3, 2], 50) == 2
    assert score.nearest_rank(list(range(1, 21)), 95) == 19
    assert score.nearest_rank([], 50) is None


def test_threshold_sweep_uses_only_the_tune_split(tmp_path: Path, capsys) -> None:
    rep = _score_replay(tmp_path, "r.json", "--threshold-sweep")
    sweep = rep["threshold_sweep_tune"]
    assert [r["threshold"] for r in sweep] == [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]
    assert all(r["images_scored"] == 3 for r in sweep)  # the 3 tune images, never the 4 eval ones
    by_t = {r["threshold"]: r for r in sweep}
    # chin/dip tower and leg curl are eval images: their 3 TPs never appear in the sweep
    assert (by_t[0.3]["tp"], by_t[0.3]["fp"], by_t[0.3]["fn"]) == (2, 1, 0)
    assert (by_t[0.4]["tp"], by_t[0.4]["fp"], by_t[0.4]["fn"]) == (1, 1, 1)
    assert (by_t[0.6]["tp"], by_t[0.6]["fp"], by_t[0.6]["fn"]) == (1, 0, 1)
    assert "TUNE split only" in capsys.readouterr().out


def test_split_filter_and_end_to_end_counts(tmp_path: Path) -> None:
    rep = _score_replay(tmp_path, "r.json", "--split", "eval")
    assert rep["images"]["selected_by_split"] == 4 and rep["images"]["scored"] == 3
    assert rep["micro"]["fp"] == 0  # the smith-machine FP is a tune image
    rep = _score_replay(tmp_path, "all.json")
    per = {s["file"]: s for s in rep["per_image"]}
    for s in per.values():
        for level in ("beginner", "intermediate"):
            e = s["end_to_end"][level]
            assert e["feasible_with_confirmed_tp"] <= e["feasible_with_labelled"]
    chest = per["photos/replay/chest_press_corner.jpg"]["end_to_end"]["beginner"]
    # a wrongly confirmed smith machine unlocks exercises the labelled chest press does not
    assert chest["wrongly_unlocked_by_fp"] > 0
    assert chest["feasible_with_confirmed_tp"] < chest["feasible_with_labelled"]
    negatives = [
        per["photos/replay/treadmill_row.jpg"],
        per["photos/replay/lateral_raise_machine.jpg"],
    ]
    bodyweight_only = negatives[0]["end_to_end"]["beginner"]["feasible_with_labelled"]
    for s in negatives:
        e = s["end_to_end"]["beginner"]
        assert e == {
            "feasible_with_labelled": bodyweight_only,
            "feasible_with_confirmed_tp": bodyweight_only,
            "wrongly_unlocked_by_fp": 0,
            "valid_exercises_lost": 0,
        }
    e2e = rep["end_to_end"]["beginner"]
    assert e2e["sum_wrongly_unlocked_by_fp"] == chest["wrongly_unlocked_by_fp"]
    assert e2e["mean_feasible_with_labelled"] == round(e2e["sum_feasible_with_labelled"] / 6, 2)


def test_manifest_rejects_a_group_on_both_sides_of_the_split() -> None:
    common = _module("common")
    doc = json.loads(REPLAY_MANIFEST.read_text())
    doc["images"][0]["group"] = doc["images"][1]["group"]  # tune image joins an eval group
    with pytest.raises(ValueError, match="both sides"):
        common.Manifest.model_validate(doc)


# --- run_live.py --------------------------------------------------------------------------------


def _refusing_transport() -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no request may be sent when the run is refused")

    return httpx.MockTransport(handler)


def test_run_live_is_not_run_without_a_key(fresh_settings, tmp_path: Path, capsys) -> None:
    run_live = _module("run_live")
    rc = run_live.main(
        ["--manifest", str(REPLAY_MANIFEST), "--out", str(tmp_path / "run")],
        transport=_refusing_transport(),
    )
    assert rc == 2
    assert capsys.readouterr().out.startswith("NOT RUN:")
    assert not (tmp_path / "run").exists()


def test_run_live_is_not_run_when_a_photo_is_missing(
    fresh_settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys
) -> None:
    monkeypatch.setenv("AWP_ROBOFLOW_API_KEY", TEST_KEY)
    get_settings.cache_clear()
    run_live = _module("run_live")
    rc = run_live.main(
        ["--manifest", str(REPLAY_MANIFEST), "--out", str(tmp_path / "run")],
        transport=_refusing_transport(),
    )
    out = capsys.readouterr().out
    assert rc == 2 and "NOT RUN:" in out and "missing photo" in out
    assert not (tmp_path / "run").exists()


def _jpeg(width: int, height: int, colour: tuple[int, int, int]) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), colour).save(buf, format="JPEG")
    return buf.getvalue()


def test_run_live_records_provider_output_and_errors_without_the_key(
    fresh_settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys
) -> None:
    monkeypatch.setenv("AWP_ROBOFLOW_API_KEY", TEST_KEY)
    get_settings.cache_clear()
    photos = tmp_path / "photos"
    photos.mkdir()
    (photos / "a.jpg").write_bytes(_jpeg(1600, 1200, (120, 120, 120)))
    (photos / "b.jpg").write_bytes(_jpeg(300, 400, (30, 60, 90)))
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "version": 1,
                "images": [
                    {
                        "file": "photos/a.jpg",
                        "sha256": None,
                        "group": "a",
                        "split": "tune",
                        "equipment": ["leg_press_machine"],
                    },
                    {
                        "file": "photos/b.jpg",
                        "sha256": None,
                        "group": "b",
                        "split": "eval",
                        "equipment": [],
                        "unsupported_present": ["treadmill"],
                    },
                ],
            }
        )
    )
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if len(seen) == 1:
            body = {
                "predictions": [
                    {
                        "x": 512.0,
                        "y": 384.0,
                        "width": 600.0,
                        "height": 500.0,
                        "confidence": 0.81,
                        "class": "leg press",
                        "class_id": 7,
                        "detection_id": "d-1",
                    }
                ],
                "image": {"width": 1024, "height": 768},
                "time": 0.2,
                "inference_id": "inf-1",
            }
            return httpx.Response(200, json=body)
        return httpx.Response(503, text="down")

    run_live = _module("run_live")
    out_dir = tmp_path / "run"
    rc = run_live.main(
        ["--manifest", str(manifest), "--out", str(out_dir)], transport=httpx.MockTransport(handler)
    )
    assert rc == 0
    assert len(seen) == 2
    assert seen[0].url.params["confidence"] == "0.050"  # the low provider request, not 0.4
    assert seen[0].headers["Authorization"] == f"Bearer {TEST_KEY}"

    text = (out_dir / "raw.json").read_text()
    assert TEST_KEY not in text and TEST_KEY not in capsys.readouterr().out
    raw = json.loads(text)
    assert raw["status"] == "live" and raw["mapping_version"] == 1
    assert raw["requested_provider_confidence"] == 0.05
    assert raw["settings"]["recognition_confidence"] == 0.4
    assert raw["api_url"] == "https://serverless.roboflow.com"
    a, b = raw["images"]
    assert a["sha256"] == hashlib.sha256((photos / "a.jpg").read_bytes()).hexdigest()
    assert a["prepared"]["width"] == 1024 and a["prepared"]["original_width"] == 1600
    assert a["provider"]["predictions"][0]["class"] == "leg press"
    assert a["error"] is None and isinstance(a["latency_ms"], int)
    assert b["provider"] is None
    assert b["error"]["kind"] == "unavailable" and b["error"]["status"] == 503
    # the manifest's null hashes were filled in from the files
    filled = json.loads(manifest.read_text())
    assert filled["images"][0]["sha256"] == a["sha256"]

    score = _module("score")
    rc = score.main(
        [
            "--raw",
            str(out_dir / "raw.json"),
            "--manifest",
            str(manifest),
            "--threshold",
            "0.4",
            "--out",
            str(tmp_path / "report.json"),
        ]
    )
    assert rc == 0
    rep = json.loads((tmp_path / "report.json").read_text())
    assert rep["status"] == "live"
    assert rep["micro"]["tp"] == 1 and rep["micro"]["fp"] == 0 and rep["micro"]["fn"] == 0
    assert (
        rep["images"]["not_evaluated"][0]["reason"]
        == "error in run: roboflow: unavailable, HTTP 503"
    )


# --- harness v2 (#77): both providers recorded, scored per mode ---------------------------------

VISION_REPLAY = HARNESS / "fixtures" / "replay.vision.json"
VISION_MANIFEST = HARNESS / "fixtures" / "manifest.replay.vision.json"


def _score_vision_replay(tmp_path: Path, mode: str, *extra: str) -> dict:
    score = _module("score")
    out = tmp_path / f"report-{mode}.json"
    rc = score.main(
        [
            "--replay",
            str(VISION_REPLAY),
            "--manifest",
            str(VISION_MANIFEST),
            "--mode",
            mode,
            "--threshold",
            "0.4",
            "--out",
            str(out),
            *extra,
        ]
    )
    assert rc == 0
    return json.loads(out.read_text())


def test_vision_replay_scores_every_mode_from_one_run(tmp_path: Path) -> None:
    rf = _score_vision_replay(tmp_path, "roboflow")
    vi = _score_vision_replay(tmp_path, "vision")
    both = _score_vision_replay(tmp_path, "both")
    # the detector alone: misses the owner's biceps curl machine, the free weights, the treadmill
    assert (rf["micro"]["tp"], rf["micro"]["fp"], rf["micro"]["fn"]) == (3, 1, 5)
    assert rf["images"]["scored"] == 8 and rf["per_class"]["arm_curl_machine"]["fn"] == 1
    assert rf["per_class"]["chest_press_machine"]["fp"] == 1  # the pec deck called a chest press
    assert rf["labels"]["suggestions_by_source"] == {"roboflow": 3}
    assert rf["usage"] is None and set(rf["latency_ms"]) == {"roboflow", "end_to_end"}
    # the vision model alone: the timed-out image is not evaluated, one invented id dropped
    assert (vi["micro"]["tp"], vi["micro"]["fp"], vi["micro"]["fn"]) == (7, 1, 0)
    assert vi["images"]["scored"] == 7
    [skipped] = vi["images"]["not_evaluated"]
    assert skipped["file"].endswith("smith_dark.jpg") and "vision: timeout" in skipped["reason"]
    assert vi["per_class"]["incline_chest_press_machine"] == {
        "tp": 0,
        "fp": 1,
        "fn": 0,
        "labelled_images": 0,
        "precision": 0.0,
        "recall": "n/a",
    }
    assert vi["labels"]["vision_ids_outside_vocabulary_dropped"] == 1
    assert vi["labels"]["below_threshold_detections"] == 1
    assert len(vi["class_coverage"]["supported_equipment"]) == 76  # the whole vocabulary
    assert vi["threshold_below_provider_request"] is False  # no detector floor applies
    # both: the detector label under the vision box is dropped, the conflict becomes a question
    # the user answers correctly, the detector's ambiguity is resolved, the timeout is survived
    assert (both["micro"]["tp"], both["micro"]["fp"], both["micro"]["fn"]) == (8, 1, 0)
    assert both["images"]["scored"] == 8
    assert both["images"]["provider_failures_on_scored_images"] == {"roboflow": 0, "vision": 1}
    assert both["labels"]["detector_labels_superseded_by_vision"] == 1
    assert both["labels"]["ambiguous_labels_needing_clarification"] == 1
    assert both["labels"]["ambiguous_clarified_correct"] == 1
    assert both["labels"]["suggestions_by_source"] == {"vision": 5, "both": 2, "roboflow": 1}
    per = {s["file"].rsplit("/", 1)[1]: s for s in both["per_image"]}
    assert per["arm_curl_front.jpg"]["tp"] == ["arm_curl_machine"]
    assert per["arm_curl_front.jpg"]["superseded_detector_labels"] == 1
    assert per["arm_curl_front.jpg"]["unsupported_labels"] == []
    assert per["pec_deck_conflict.jpg"]["clarified_correct"] == ["chest_fly_machine"]
    assert per["pec_deck_conflict.jpg"]["suggested"] == []
    assert per["smith_dark.jpg"]["provider_failed"] == ["vision"]
    assert per["leg_curl_lying.jpg"]["suggestion_sources"] == {"both": 1}
    assert per["lateral_raise_only.jpg"]["unsupported_labels"] == ["lateral raises machine"]
    for rep in (rf, vi, both):
        assert rep["negatives"]["false_suggestions_on_pure_negatives"] == 0
        assert rep["status"] == "replay-synthetic" and rep["harness_version"] == 2


def test_vision_replay_latency_and_cost(tmp_path: Path) -> None:
    both = _score_vision_replay(tmp_path, "both")
    lat = both["latency_ms"]
    assert lat["roboflow"]["n"] == 8 and lat["vision"]["n"] == 7
    assert lat["vision"]["median"] == 2100 and lat["vision"]["p95"] == 2800
    assert lat["end_to_end"]["n"] == 8 and lat["end_to_end"]["p95"] == 2800 + 455
    usage = both["usage"]
    assert usage["model"] == "claude-sonnet-5-5" and usage["photos_with_usage"] == 7
    assert usage["pricing_usd_per_1m_tokens"]["input"] == 2.0
    # 17000 input and 515 output tokens over seven photos at $2 / $10 per million
    assert usage["input_tokens_total"] == 17000 and usage["output_tokens_total"] == 515
    assert usage["cost_usd_total"] == round(17000 / 1e6 * 2 + 515 / 1e6 * 10, 6)
    assert usage["cost_usd_per_photo_mean"] == round(usage["cost_usd_total"] / 7, 6)
    assert usage["cost_note"] is None


def test_unknown_model_price_is_reported_not_guessed() -> None:
    common = _module("common")
    pricing = {"claude-sonnet-5-5": {"input": 2.0, "output": 10.0}, "mystery": None}
    assert common.cost_usd(pricing, "claude-sonnet-5-5", 1_000_000, 100_000) == 3.0
    assert common.cost_usd(pricing, "mystery", 10, 10) is None
    assert common.cost_usd(pricing, "never-heard-of", 10, 10) is None
    assert common.cost_usd(pricing, "claude-sonnet-5-5", None, 10) is None
    recorded = common.load_pricing()
    assert recorded["claude-opus-5-5"]["input"] == 4.0 and recorded["gpt-6-luna"]["output"] == 0.5


def test_mode_all_writes_three_reports_and_a_comparison(tmp_path: Path, capsys) -> None:
    score = _module("score")
    rc = score.main(
        [
            "--replay",
            str(VISION_REPLAY),
            "--manifest",
            str(VISION_MANIFEST),
            "--mode",
            "all",
            "--threshold",
            "0.4",
            "--out",
            str(tmp_path),
            "--threshold-sweep",
        ]
    )
    assert rc == 0
    for mode in ("roboflow", "vision", "both"):
        rep = json.loads((tmp_path / f"report.{mode}.json").read_text())
        assert rep["mode"] == mode and len(rep["threshold_sweep_tune"]) == 9
    comparison = (tmp_path / "comparison.md").read_text()
    assert "| roboflow | full | 8 | 3 | 1 | 5 |" in comparison
    assert "| vision | full | 7 | 7 | 1 | 0 |" in comparison
    assert "| both | full | 8 | 8 | 1 | 0 |" in comparison
    assert "SYNTHETIC REPLAY" in capsys.readouterr().out
    # a v1 run (detector only) cannot be scored as vision
    rc = score.main(
        ["--replay", str(REPLAY), "--manifest", str(REPLAY_MANIFEST), "--mode", "vision"]
    )
    assert rc == 1 and "no answers for mode(s) ['vision']" in capsys.readouterr().err


def test_vision_replay_is_byte_identical_twice(tmp_path: Path) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    _score_vision_replay(tmp_path / "a", "both")
    _score_vision_replay(tmp_path / "b", "both")
    assert (tmp_path / "a" / "report-both.json").read_bytes() == (
        tmp_path / "b" / "report-both.json"
    ).read_bytes()


def test_run_live_refuses_the_vision_arm_without_an_ai_key(
    fresh_settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys
) -> None:
    monkeypatch.setenv("AWP_ROBOFLOW_API_KEY", TEST_KEY)
    monkeypatch.delenv("AWP_AI_API_KEY", raising=False)
    get_settings.cache_clear()
    run_live = _module("run_live")
    for provider in ("vision", "both"):
        rc = run_live.main(
            [
                "--manifest",
                str(VISION_MANIFEST),
                "--provider",
                provider,
                "--out",
                str(tmp_path / "run"),
            ],
            transport=_refusing_transport(),
        )
        out = capsys.readouterr().out
        assert rc == 2 and out.startswith("NOT RUN:") and "no vision model" in out
    assert not (tmp_path / "run").exists()


def test_run_live_records_both_providers_in_the_v2_shape(
    fresh_settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys
) -> None:
    from app.recognition.client import ProviderError
    from app.recognition.vision import MockVisionClient, VisionReply, VisionUsage

    monkeypatch.setenv("AWP_ROBOFLOW_API_KEY", TEST_KEY)
    get_settings.cache_clear()
    photos = tmp_path / "photos"
    photos.mkdir()
    (photos / "a.jpg").write_bytes(_jpeg(1600, 1200, (120, 120, 120)))
    (photos / "b.jpg").write_bytes(_jpeg(300, 400, (30, 60, 90)))
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "version": 1,
                "images": [
                    {
                        "file": "photos/a.jpg",
                        "sha256": None,
                        "group": "a",
                        "split": "eval",
                        "equipment": ["arm_curl_machine"],
                    },
                    {
                        "file": "photos/b.jpg",
                        "sha256": None,
                        "group": "b",
                        "split": "eval",
                        "equipment": ["treadmill"],
                    },
                ],
            }
        )
    )

    class _Vision(MockVisionClient):
        def describe(self, jpeg, system, user, schema):
            self.calls.append({"jpeg_bytes": len(jpeg), "system": system, "user": user})
            if len(self.calls) == 2:
                raise ProviderError("timeout", "The vision model did not answer in time")
            return VisionReply(
                text=json.dumps(
                    {
                        "items": [
                            {
                                "equipment_id": "arm_curl_machine",
                                "confidence": 0.9,
                                "box": {"x": 0.2, "y": 0.1, "width": 0.6, "height": 0.8},
                                "note": "curl pad",
                            }
                        ],
                        "none_visible": False,
                    }
                ),
                latency_ms=1234,
                response_id="resp-a",
                usage=VisionUsage(input_tokens=2000, output_tokens=40),
            )

    vision = _Vision("", name="openai", model="gpt-6-luna")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "predictions": [
                    {
                        "x": 512.0,
                        "y": 384.0,
                        "width": 400.0,
                        "height": 500.0,
                        "confidence": 0.41,
                        "class": "lateral raises machine",
                        "class_id": 5,
                    }
                ],
                "image": {"width": 1024, "height": 768},
                "time": 0.2,
                "inference_id": "inf-1",
            },
        )

    run_live = _module("run_live")
    out_dir = tmp_path / "run"
    rc = run_live.main(
        ["--manifest", str(manifest), "--out", str(out_dir), "--provider", "both"],
        transport=httpx.MockTransport(handler),
        vision_client=vision,
    )
    assert rc == 0 and len(vision.calls) == 2
    assert "- arm_curl_machine: Arm curl machine" in vision.calls[0]["user"]
    text = (out_dir / "raw.json").read_text()
    assert TEST_KEY not in text and TEST_KEY not in capsys.readouterr().out
    raw = json.loads(text)
    assert raw["harness_version"] == 2 and raw["mode"] == "both"
    assert raw["vision"] == {
        "provider": "openai",
        "model": "gpt-6-luna",
        "prompt_version": "v1",
        "timeout_seconds": 30.0,
    }
    assert raw["roboflow"]["model_id"] == "gym-equipment-ersfc-ae34r/1"
    a, b = raw["images"]
    assert a["providers"]["vision"]["usage"] == {"input_tokens": 2000, "output_tokens": 40}
    assert a["providers"]["vision"]["response_id"] == "resp-a"
    assert a["providers"]["roboflow"]["body"]["predictions"][0]["class"] == "lateral raises machine"
    assert a["provider"] == a["providers"]["roboflow"]["body"]  # legacy keys mirror the detector
    assert b["providers"]["vision"]["error"]["kind"] == "timeout"
    assert b["providers"]["vision"]["text"] is None and b["providers"]["roboflow"]["error"] is None
    # ...and the three modes read back from that one run
    score = _module("score")
    rc = score.main(
        [
            "--raw",
            str(out_dir / "raw.json"),
            "--manifest",
            str(manifest),
            "--mode",
            "all",
            "--threshold",
            "0.4",
            "--out",
            str(tmp_path / "reports"),
        ]
    )
    assert rc == 0
    both = json.loads((tmp_path / "reports" / "report.both.json").read_text())
    assert both["status"] == "live" and both["images"]["scored"] == 2
    assert (
        both["micro"]["tp"] == 1 and both["micro"]["fn"] == 1
    )  # the treadmill image lost its vision answer
    assert both["labels"]["detector_labels_superseded_by_vision"] == 1
    assert both["usage"]["cost_usd_per_photo_mean"] == round((2000 * 0.1 + 40 * 0.5) / 1e6, 6)
    vision_only = json.loads((tmp_path / "reports" / "report.vision.json").read_text())
    assert vision_only["images"]["scored"] == 1 and vision_only["micro"]["tp"] == 1


# --- issue #85: coverage views, valid exercises lost, correction burden, request caps ------------


def test_shared_coverage_scores_both_recognisers_on_the_detector_classes(tmp_path: Path) -> None:
    full = _score_vision_replay(tmp_path, "vision")
    shared = _score_vision_replay(tmp_path, "vision", "--coverage", "shared")
    assert full["coverage"]["view"] == "full" and full["coverage"]["equipment_ids_in_view"] == 76
    assert shared["coverage"]["view"] == "shared"
    assert shared["coverage"]["equipment_ids_in_view"] < full["coverage"]["equipment_ids_in_view"]
    # the vision model's free-weight answers do not count in the shared view, for or against it
    assert shared["micro"]["tp"] < full["micro"]["tp"]
    assert shared["micro"]["fp"] <= full["micro"]["fp"]
    rf_full = _score_vision_replay(tmp_path, "roboflow")
    rf_shared = _score_vision_replay(tmp_path, "roboflow", "--coverage", "shared")
    # the detector is no longer blamed for free weights it cannot name
    assert rf_shared["micro"]["fn"] < rf_full["micro"]["fn"]
    assert rf_shared["micro"]["tp"] == rf_full["micro"]["tp"]


def test_valid_exercises_lost_and_correction_burden(tmp_path: Path) -> None:
    rf = _score_vision_replay(tmp_path, "roboflow")
    per = {s["file"].rsplit("/", 1)[1]: s for s in rf["per_image"]}
    missed = per["arm_curl_front.jpg"]  # labelled arm curl machine, detector says lateral raises
    for level in ("beginner", "intermediate"):
        e = missed["end_to_end"][level]
        assert e["valid_exercises_lost"] == (
            e["feasible_with_labelled"] - e["feasible_with_confirmed_tp"]
        )
        assert e["valid_exercises_lost"] > 0
    assert missed["correction_burden"] == {"unticks": 0, "ticks": 1, "questions": 0, "total": 1}
    conflict = per["pec_deck_conflict.jpg"]  # detector: chest press (FP) on a pec deck
    assert (
        conflict["correction_burden"]["unticks"] == 1
        and conflict["correction_burden"]["ticks"] == 1
    )
    agg = rf["correction_burden"]
    assert agg["sum_total"] == sum(s["correction_burden"]["total"] for s in rf["per_image"])
    assert agg["mean_total_per_image"] == round(agg["sum_total"] / rf["images"]["scored"], 2)
    assert rf["end_to_end"]["beginner"]["sum_valid_exercises_lost"] == sum(
        s["end_to_end"]["beginner"]["valid_exercises_lost"] for s in rf["per_image"]
    )
    both = _score_vision_replay(tmp_path, "both")
    questions = both["per_image"][[s["file"] for s in both["per_image"]].index(conflict["file"])]
    assert questions["correction_burden"]["questions"] == 1  # the conflict became a question


def test_coverage_both_writes_one_report_per_view_and_a_comparison(tmp_path: Path, capsys) -> None:
    score = _module("score")
    out = tmp_path / "all"
    rc = score.main(
        [
            "--replay",
            str(VISION_REPLAY),
            "--manifest",
            str(VISION_MANIFEST),
            "--mode",
            "all",
            "--coverage",
            "both",
            "--threshold",
            "0.4",
            "--out",
            str(out),
        ]
    )
    assert rc == 0
    names = sorted(p.name for p in out.iterdir())
    assert names == [
        "comparison.md",
        "report.both.json",
        "report.both.shared.json",
        "report.roboflow.json",
        "report.roboflow.shared.json",
        "report.vision.json",
        "report.vision.shared.json",
    ]
    table = (out / "comparison.md").read_text()
    assert "| roboflow | shared |" in table and "| vision | full |" in table
    assert "valid exercises lost" in table and "correction burden" in table
    assert "SYNTHETIC REPLAY" in table


def _five_photo_manifest(tmp_path: Path, duplicate: bool = False) -> Path:
    photos = tmp_path / "photos"
    photos.mkdir()
    images = []
    for i in range(5):
        colour = (40 * i, 90, 120) if not (duplicate and i == 4) else (0, 90, 120)
        (photos / f"p{i}.jpg").write_bytes(_jpeg(640, 480, colour))
        images.append(
            {
                "file": f"photos/p{i}.jpg",
                "sha256": None,
                "group": f"g{i}",
                "split": "eval",
                "equipment": ["leg_press_machine"],
            }
        )
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"version": 1, "images": images}))
    return manifest


def test_run_live_refuses_above_the_request_cap(
    fresh_settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys
) -> None:
    monkeypatch.setenv("AWP_ROBOFLOW_API_KEY", TEST_KEY)
    get_settings.cache_clear()
    manifest = _five_photo_manifest(tmp_path)
    run_live = _module("run_live")
    rc = run_live.main(
        ["--manifest", str(manifest), "--out", str(tmp_path / "run"), "--max-requests", "4"],
        transport=_refusing_transport(),
    )
    out = capsys.readouterr().out
    assert rc == 2 and "exceed --max-requests 4" in out and "planned 5 requests" in out
    assert not (tmp_path / "run").exists()


def test_run_live_refuses_duplicate_photos(
    fresh_settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys
) -> None:
    monkeypatch.setenv("AWP_ROBOFLOW_API_KEY", TEST_KEY)
    get_settings.cache_clear()
    manifest = _five_photo_manifest(tmp_path, duplicate=True)
    run_live = _module("run_live")
    rc = run_live.main(
        ["--manifest", str(manifest), "--out", str(tmp_path / "run")],
        transport=_refusing_transport(),
    )
    out = capsys.readouterr().out
    assert rc == 2 and "duplicate photo" in out and "identical photos" in out


def test_run_live_estimate_sends_nothing_and_counts_requests(
    fresh_settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys
) -> None:
    monkeypatch.setenv("AWP_ROBOFLOW_API_KEY", TEST_KEY)
    monkeypatch.setenv("AWP_AI_PROVIDER", "openai")
    monkeypatch.setenv("AWP_AI_API_KEY", TEST_KEY)
    monkeypatch.setenv("AWP_AI_MODEL", "gpt-6-luna")
    get_settings.cache_clear()
    manifest = _five_photo_manifest(tmp_path)
    run_live = _module("run_live")

    class RefusingVision:
        name, model = "openai", "gpt-6-luna"

        def describe(self, *a, **k):
            raise AssertionError("no vision call may be made by --estimate")

    rc = run_live.main(
        [
            "--manifest",
            str(manifest),
            "--out",
            str(tmp_path / "run"),
            "--provider",
            "both",
            "--estimate",
            "--max-requests",
            "10",
        ],
        transport=_refusing_transport(),
        vision_client=RefusingVision(),
    )
    out = capsys.readouterr().out
    assert rc == 0
    assert "planned provider requests: 10 (5 photo(s) × 2 provider(s)" in out
    assert "retries: 0" in out and "gpt-6-luna" in out and "no request is made" in out
    assert TEST_KEY not in out
    assert not (tmp_path / "run").exists()


def test_run_live_records_retries_and_caps(
    fresh_settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("AWP_ROBOFLOW_API_KEY", TEST_KEY)
    get_settings.cache_clear()
    manifest = _five_photo_manifest(tmp_path)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "predictions": [],
                "image": {"width": 640, "height": 480},
                "time": 0.1,
                "inference_id": "i",
            },
        )

    run_live = _module("run_live")
    rc = run_live.main(
        ["--manifest", str(manifest), "--out", str(tmp_path / "run"), "--max-requests", "5"],
        transport=httpx.MockTransport(handler),
    )
    assert rc == 0
    raw = json.loads((tmp_path / "run" / "raw.json").read_text())
    assert raw["caps"] == {"max_requests": 5, "planned_requests": 5}
    assert raw["retries"]["roboflow"] == 0 and raw["retries"]["vision_sdk_max_retries"] is None
    assert "git_commit" in raw
