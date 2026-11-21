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
    assert rep["latency_ms"] == {"n": 6, "median": 402, "p95": 1210, "min": 377, "max": 1210}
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
    assert rep["images"]["not_evaluated"][0]["reason"] == "error in run: unavailable, HTTP 503"
