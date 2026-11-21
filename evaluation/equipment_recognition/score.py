#!/usr/bin/env python
"""Offline, deterministic scoring of a recorded recognition run against the labelled manifest.

    cd backend
    uv run python ../evaluation/equipment_recognition/score.py \
        --raw ../evaluation/equipment_recognition/runs/<stamp>/raw.json \
        --manifest ../evaluation/equipment_recognition/manifest.json \
        [--threshold 0.4] [--split eval] [--threshold-sweep]
    uv run python ../evaluation/equipment_recognition/score.py \
        --replay ../evaluation/equipment_recognition/fixtures/replay.json \
        --manifest ../evaluation/equipment_recognition/fixtures/manifest.replay.json

No network. The recorded provider predictions go through the SAME code path as the API
(`app.recognition.mapping.map_detections` with the chosen threshold and the versioned label map),
so what is scored is what a user would have been shown. Writes report.json (sorted keys, no
timestamps of its own) next to the raw.json and prints a Markdown summary. The scoring rules are
spelled out in RULES below and copied into every report.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from common import (  # noqa: E402  (also puts backend/ on sys.path)
    HARNESS_DIR,
    HARNESS_VERSION,
    STATUS_REPLAY,
    Manifest,
    ManifestImage,
    dump_json,
    load_manifest,
)

from app.catalog.loader import load_catalog  # noqa: E402
from app.catalog.schema import Equipment, Level  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.planner.rules import LEVEL_ALLOWS  # noqa: E402
from app.recognition.mapping import Box, LabelMap, RawDetection, load_label_map, map_detections  # noqa: E402

DEFAULT_MANIFEST = HARNESS_DIR / "manifest.json"
SWEEP_THRESHOLDS = [round(i / 10, 1) for i in range(1, 10)]  # 0.1 .. 0.9
USER_LEVELS = (Level.beginner, Level.intermediate)
NA = "n/a"

RULES = {
    "unit": (
        "Image-level set matching per equipment class. Duplicate detections of one class in one "
        "image collapse to a single presence (map_detections merges them). This is NOT mAP: no "
        "box overlap, no ranking, no per-class AP is computed."
    ),
    "tp": "equipment id suggested AND labelled present in the image",
    "fp": "equipment id suggested but NOT labelled present",
    "fn": "equipment id labelled present but NOT suggested",
    "suggested_set": (
        "the equipment of map_detections(...).suggestions at the threshold; unsupported and "
        "unknown labels never become suggestions and are only counted"
    ),
    "ambiguous": (
        "a label with several candidate ids (e.g. 'reg curl machine') is counted as 'needs "
        "clarification'. It is scored as correct when ANY candidate is labelled present: every "
        "candidate that is present is added to the suggested set as a TP (the user would pick "
        "it). When no candidate is present it is one false suggestion in the micro totals "
        "(micro.fp_unattributed_ambiguous) but cannot be attributed to a per-class row."
    ),
    "precision_recall": (
        "precision = tp / (tp + fp), recall = tp / (tp + fn); written as 'n/a' when the "
        "denominator is 0, never as 0.0"
    ),
    "negatives": (
        "pure negative = image whose labels list no supported equipment; false suggestions on "
        "them are reported separately, as are those on images listing unsupported_present"
    ),
    "latency": "median = nearest-rank p50 and p95 of the recorded latency_ms of successful calls",
    "end_to_end": (
        "catalog exercises feasible (every required item in the set, bodyweight implicit, level "
        "allowed) with (a) the labelled equipment, (b) the confirmed correct suggestions (TP), "
        "and (c) the number WRONGLY unlocked: feasible with TP∪FP but not with the labelled set"
    ),
    "not_evaluated": (
        "an image is 'not evaluated' when the run recorded a provider or image error for it, when "
        "it is missing from the run (e.g. --limit), or when its sha256 in the run differs from "
        "the manifest; it is listed, never silently dropped or counted as 0"
    ),
    "sweep": "--threshold-sweep uses the TUNE split only; the eval split is never used to tune",
}


def ratio(num: int, den: int) -> float | str:
    return NA if den == 0 else round(num / den, 4)


def nearest_rank(values: list[int], pct: float) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(pct / 100 * len(ordered)))
    return ordered[rank - 1]


# --- end-to-end feasibility -------------------------------------------------------------------


class Feasibility:
    def __init__(self, catalog) -> None:
        self.exercises = [
            (ex.id, frozenset(ex.equipment) - {Equipment.bodyweight}, ex.level)
            for ex in catalog.exercises
        ]

    def feasible(self, available: set[Equipment], level: Level) -> set[str]:
        allowed = LEVEL_ALLOWS[level]
        return {i for i, need, lvl in self.exercises if need <= available and lvl in allowed}


# --- per image ---------------------------------------------------------------------------------


def _raw_detections(provider: dict) -> list[RawDetection]:
    return [
        RawDetection(
            label=p["class"],
            confidence=p["confidence"],
            box=Box(x=p["x"], y=p["y"], width=p["width"], height=p["height"]),
        )
        for p in provider["predictions"]
    ]


def score_image(
    provider: dict, img: ManifestImage, threshold: float, label_map: LabelMap, feas: Feasibility
) -> dict:
    mapped = map_detections(_raw_detections(provider), threshold, label_map)
    gt = set(img.equipment)
    suggested = {s.equipment for s in mapped.suggestions}
    clarified: set[Equipment] = set()
    ambiguous_wrong: list[str] = []
    seen_labels: set[str] = set()
    for a in mapped.ambiguous:
        if a.label in seen_labels:  # one clarification question per label per image
            continue
        seen_labels.add(a.label)
        matched = set(a.candidates) & gt
        if matched:
            clarified |= matched
        else:
            ambiguous_wrong.append(a.label)
    final = suggested | clarified
    tp, fp, fn = final & gt, final - gt, gt - final
    e2e = {}
    for level in USER_LEVELS:
        with_gt = feas.feasible(gt, level)
        with_tp = feas.feasible(tp, level)
        wrongly = feas.feasible(tp | fp, level) - with_gt
        e2e[level.value] = {
            "feasible_with_labelled": len(with_gt),
            "feasible_with_confirmed_tp": len(with_tp),
            "wrongly_unlocked_by_fp": len(wrongly),
        }
    return {
        "file": img.file,
        "group": img.group,
        "split": img.split,
        "labelled": sorted(e.value for e in gt),
        "unsupported_present": list(img.unsupported_present),
        "suggested": sorted(e.value for e in suggested),
        "clarified_correct": sorted(e.value for e in clarified),
        "ambiguous_labels": sorted(seen_labels),
        "ambiguous_wrong": sorted(ambiguous_wrong),
        "unsupported_labels": sorted({u.label for u in mapped.unsupported}),
        "unknown_labels": sorted({u.label for u in mapped.unknown}),
        "detections_recorded": len(provider["predictions"]),
        "below_threshold": mapped.below_threshold,
        "tp": sorted(e.value for e in tp),
        "fp": sorted(e.value for e in fp),
        "fn": sorted(e.value for e in fn),
        "end_to_end": e2e,
    }


# --- the report ---------------------------------------------------------------------------------


def _supported_equipment(label_map: LabelMap) -> set[Equipment]:
    out: set[Equipment] = set()
    for rule in label_map.labels.values():
        if rule.kind == "equipment":
            out |= set(rule.equipment)
        elif rule.kind == "ambiguous":
            out |= set(rule.candidates)
    return out


def score(
    raw: dict,
    manifest: Manifest,
    threshold: float,
    split: str,
    label_map: LabelMap,
    feas: Feasibility,
) -> dict:
    by_file = manifest.by_file()
    recorded = {r["file"]: r for r in raw["images"]}
    selected = [i for i in manifest.images if split == "all" or i.split == split]
    not_evaluated: list[dict] = []
    scored: list[dict] = []
    latencies: list[int] = []
    hashes: dict[str, str] = {}
    for img in selected:
        rec = recorded.get(img.file)
        if rec is None:
            not_evaluated.append(
                {"file": img.file, "reason": "not in the run (missing from raw.json)"}
            )
            continue
        hashes[img.file] = rec["sha256"]
        if img.sha256 is not None and rec["sha256"] != img.sha256:
            not_evaluated.append(
                {"file": img.file, "reason": "sha256 differs between manifest and run"}
            )
            continue
        if rec.get("error") is not None:
            err = rec["error"]
            status = f", HTTP {err['status']}" if err.get("status") is not None else ""
            not_evaluated.append(
                {"file": img.file, "reason": f"error in run: {err['kind']}{status}"}
            )
            continue
        if rec.get("provider") is None:
            not_evaluated.append({"file": img.file, "reason": "no provider output recorded"})
            continue
        if rec.get("latency_ms") is not None:
            latencies.append(int(rec["latency_ms"]))
        scored.append(score_image(rec["provider"], img, threshold, label_map, feas))
    for file in sorted(set(recorded) - set(by_file)):
        not_evaluated.append(
            {"file": file, "reason": "in the run but not in the manifest (unlabelled)"}
        )

    per_class: dict[str, dict] = {}
    labelled_count: dict[str, int] = {}
    for s in scored:
        for e in s["labelled"]:
            labelled_count[e] = labelled_count.get(e, 0) + 1
        for key in ("tp", "fp", "fn"):
            for e in s[key]:
                row = per_class.setdefault(e, {"tp": 0, "fp": 0, "fn": 0})
                row[key] += 1
    for e, row in per_class.items():
        row["labelled_images"] = labelled_count.get(e, 0)
        row["precision"] = ratio(row["tp"], row["tp"] + row["fp"])
        row["recall"] = ratio(row["tp"], row["tp"] + row["fn"])
    tp = sum(len(s["tp"]) for s in scored)
    fp_attr = sum(len(s["fp"]) for s in scored)
    fp_amb = sum(len(s["ambiguous_wrong"]) for s in scored)
    fp = fp_attr + fp_amb
    fn = sum(len(s["fn"]) for s in scored)

    pure = [s for s in scored if not s["labelled"]]
    with_unsup = [s for s in scored if s["unsupported_present"]]

    def false_on(rows: list[dict]) -> int:
        return sum(len(s["fp"]) + len(s["ambiguous_wrong"]) for s in rows)

    e2e: dict[str, dict] = {}
    n = len(scored)
    for level in USER_LEVELS:
        sums = {
            k: sum(s["end_to_end"][level.value][k] for s in scored)
            for k in (
                "feasible_with_labelled",
                "feasible_with_confirmed_tp",
                "wrongly_unlocked_by_fp",
            )
        }
        e2e[level.value] = {
            **{f"sum_{k}": v for k, v in sums.items()},
            **{f"mean_{k}": (NA if n == 0 else round(v / n, 2)) for k, v in sums.items()},
            "share_of_labelled_unlocked_by_tp": ratio(
                sums["feasible_with_confirmed_tp"], sums["feasible_with_labelled"]
            ),
        }

    per_group: dict[str, int] = {}
    per_split = {"tune": 0, "eval": 0}
    for img in selected:
        per_group[img.group] = per_group.get(img.group, 0) + 1
        per_split[img.split] += 1
    supported = sorted(e.value for e in _supported_equipment(label_map))
    unknown_labels = sorted({u for s in scored for u in s["unknown_labels"]})
    return {
        "status": raw["status"],
        "harness_version": HARNESS_VERSION,
        "scoring_rules": RULES,
        "source": {
            "run_started_utc": raw.get("run_started_utc"),
            "model_id": raw["model_id"],
            "api_url": raw["api_url"],
            "mapping_version": raw["mapping_version"],
            "requested_provider_confidence": raw["requested_provider_confidence"],
            "settings_at_run": raw.get("settings"),
        },
        "threshold": threshold,
        "threshold_below_provider_request": threshold < raw["requested_provider_confidence"],
        "split": split,
        "images": {
            "listed_in_manifest": len(manifest.images),
            "selected_by_split": len(selected),
            "scored": n,
            "per_split": per_split,
            "per_group": per_group,
            "not_evaluated": not_evaluated,
        },
        "class_coverage": {
            "labelled_images_per_equipment": labelled_count,
            "supported_equipment": supported,
            "supported_equipment_without_labelled_photo": [
                e for e in supported if e not in labelled_count
            ],
        },
        "per_class": per_class,
        "micro": {
            "tp": tp,
            "fp": fp,
            "fp_attributed_to_a_class": fp_attr,
            "fp_unattributed_ambiguous": fp_amb,
            "fn": fn,
            "precision": ratio(tp, tp + fp),
            "recall": ratio(tp, tp + fn),
        },
        "negatives": {
            "pure_negative_images": len(pure),
            "false_suggestions_on_pure_negatives": false_on(pure),
            "images_with_unsupported_present": len(with_unsup),
            "false_suggestions_on_images_with_unsupported_present": false_on(with_unsup),
        },
        "missed": [{"file": s["file"], "equipment": s["fn"]} for s in scored if s["fn"]],
        "labels": {
            "ambiguous_labels_needing_clarification": sum(
                len(s["ambiguous_labels"]) for s in scored
            ),
            "ambiguous_images": sum(1 for s in scored if s["ambiguous_labels"]),
            "ambiguous_clarified_correct": sum(1 for s in scored if s["clarified_correct"]),
            "ambiguous_wrong": fp_amb,
            "unsupported_detections_images": sum(1 for s in scored if s["unsupported_labels"]),
            "unknown_detections_images": sum(1 for s in scored if s["unknown_labels"]),
            "unknown_labels": unknown_labels,
            "below_threshold_detections": sum(s["below_threshold"] for s in scored),
        },
        "latency_ms": {
            "n": len(latencies),
            "median": nearest_rank(latencies, 50),
            "p95": nearest_rank(latencies, 95),
            "min": min(latencies) if latencies else None,
            "max": max(latencies) if latencies else None,
        },
        "end_to_end": e2e,
        "image_hashes": hashes,
        "per_image": scored,
    }


def threshold_sweep(
    raw: dict, manifest: Manifest, label_map: LabelMap, feas: Feasibility
) -> list[dict]:
    """Micro precision/recall on the TUNE split only, one row per threshold."""
    rows = []
    for t in SWEEP_THRESHOLDS:
        rep = score(raw, manifest, t, "tune", label_map, feas)
        m = rep["micro"]
        rows.append(
            {
                "threshold": t,
                "images_scored": rep["images"]["scored"],
                "tp": m["tp"],
                "fp": m["fp"],
                "fn": m["fn"],
                "precision": m["precision"],
                "recall": m["recall"],
                "below_provider_request": rep["threshold_below_provider_request"],
            }
        )
    return rows


# --- Markdown ------------------------------------------------------------------------------------


def _fmt(v: float | str | None, nd: int = 3) -> str:
    if v is None:
        return "–"
    return v if isinstance(v, str) else f"{v:.{nd}f}" if isinstance(v, float) else str(v)


def render_markdown(report: dict, sweep: list[dict] | None) -> str:
    out: list[str] = []
    status = report["status"]
    out.append("# Equipment recognition — image-level scoring")
    if status == STATUS_REPLAY:
        out.append(
            "\n> **SYNTHETIC REPLAY.** The predictions below are hand-written stand-ins, not "
            "provider output. These numbers say nothing about the model; they only show the "
            "harness works."
        )
    else:
        out.append(f"\n> Status: **{status}**")
    src = report["source"]
    out.append(
        f"\nModel `{src['model_id']}`, label map v{src['mapping_version']}, run started "
        f"{src['run_started_utc']}; provider asked at confidence "
        f"{src['requested_provider_confidence']}, scored at threshold **{report['threshold']}**, "
        f"split **{report['split']}**."
    )
    if report["threshold_below_provider_request"]:
        out.append(
            "\n**Warning:** the threshold is below the confidence the provider was asked for, so "
            "detections between the two were never recorded: this threshold is not evaluated."
        )
    im = report["images"]
    out.append(
        f"\n## Images\n\n{im['scored']} scored of {im['selected_by_split']} selected "
        f"({im['listed_in_manifest']} in the manifest); tune {im['per_split']['tune']}, eval "
        f"{im['per_split']['eval']}; {len(im['per_group'])} group(s) (physical machines)."
    )
    if im["not_evaluated"]:
        out.append("\nNot evaluated:")
        out.extend(f"- `{x['file']}`: {x['reason']}" for x in im["not_evaluated"])
    cov = report["class_coverage"]
    out.append("\n## Class coverage (labelled images per equipment id)\n")
    out.append("| equipment | labelled images |\n|---|---|")
    out.extend(f"| {e} | {n} |" for e, n in sorted(cov["labelled_images_per_equipment"].items()))
    missing = cov["supported_equipment_without_labelled_photo"]
    if missing:
        out.append(
            f"\nSupported equipment with no labelled photo (not evaluated): {', '.join(missing)}"
        )
    out.append("\n## Per-class precision / recall (image level; not mAP)\n")
    out.append("| equipment | TP | FP | FN | precision | recall |\n|---|---|---|---|---|---|")
    for e, r in sorted(report["per_class"].items()):
        out.append(
            f"| {e} | {r['tp']} | {r['fp']} | {r['fn']} | {_fmt(r['precision'])} | "
            f"{_fmt(r['recall'])} |"
        )
    m = report["micro"]
    out.append(
        f"\nMicro: TP {m['tp']}, FP {m['fp']} (of which {m['fp_unattributed_ambiguous']} ambiguous "
        f"labels with no present candidate), FN {m['fn']} → precision {_fmt(m['precision'])} "
        f"= {m['tp']}/{m['tp'] + m['fp']}, recall {_fmt(m['recall'])} "
        f"= {m['tp']}/{m['tp'] + m['fn']}."
    )
    neg = report["negatives"]
    out.append(
        f"\n## Negatives\n\n{neg['false_suggestions_on_pure_negatives']} false suggestion(s) on "
        f"{neg['pure_negative_images']} pure-negative image(s); "
        f"{neg['false_suggestions_on_images_with_unsupported_present']} on "
        f"{neg['images_with_unsupported_present']} image(s) listing unsupported equipment."
    )
    if report["missed"]:
        out.append("\nMissed (FN):")
        out.extend(f"- `{x['file']}`: {', '.join(x['equipment'])}" for x in report["missed"])
    lab = report["labels"]
    out.append(
        f"\n## Labels\n\nAmbiguous labels needing clarification: "
        f"{lab['ambiguous_labels_needing_clarification']} ({lab['ambiguous_clarified_correct']} "
        f"image(s) clarified correct, {lab['ambiguous_wrong']} wrong); images with unsupported "
        f"detections: {lab['unsupported_detections_images']}; images with unknown labels: "
        f"{lab['unknown_detections_images']}"
        + (f" ({', '.join(lab['unknown_labels'])})" if lab["unknown_labels"] else "")
        + f"; detections below threshold: {lab['below_threshold_detections']}."
    )
    lat = report["latency_ms"]
    out.append(
        f"\n## Latency (recorded, ms)\n\nn = {lat['n']}, median {_fmt(lat['median'])}, "
        f"p95 {_fmt(lat['p95'])}, min {_fmt(lat['min'])}, max {_fmt(lat['max'])} (nearest-rank)."
    )
    out.append("\n## End-to-end compatibility (catalog exercises feasible)\n")
    out.append(
        "| level | Σ with labelled | Σ with confirmed TP | share | Σ wrongly unlocked by FP | "
        "mean labelled / TP / wrongly |\n|---|---|---|---|---|---|"
    )
    for level, r in report["end_to_end"].items():
        out.append(
            f"| {level} | {r['sum_feasible_with_labelled']} | "
            f"{r['sum_feasible_with_confirmed_tp']} | "
            f"{_fmt(r['share_of_labelled_unlocked_by_tp'])} | {r['sum_wrongly_unlocked_by_fp']} | "
            f"{_fmt(r['mean_feasible_with_labelled'], 2)} / "
            f"{_fmt(r['mean_feasible_with_confirmed_tp'], 2)} / "
            f"{_fmt(r['mean_wrongly_unlocked_by_fp'], 2)} |"
        )
    if sweep is not None:
        out.append("\n## Threshold sweep (TUNE split only)\n")
        out.append(
            "| threshold | images | TP | FP | FN | precision | recall |\n"
            "|---|---|---|---|---|---|---|"
        )
        for r in sweep:
            note = " (below provider request: not evaluated)" if r["below_provider_request"] else ""
            out.append(
                f"| {r['threshold']} | {r['images_scored']} | {r['tp']} | {r['fp']} | {r['fn']} | "
                f"{_fmt(r['precision'])} | {_fmt(r['recall'])} |{note}"
            )
    return "\n".join(out) + "\n"


# --- CLI ------------------------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--raw", type=Path, help="raw.json written by run_live.py")
    src.add_argument("--replay", type=Path, help="a recorded or synthetic raw.json (same format)")
    ap.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    ap.add_argument(
        "--threshold",
        type=float,
        default=None,
        help="Applied offline to the recorded predictions (default: recognition_confidence).",
    )
    ap.add_argument("--split", choices=["tune", "eval", "all"], default="all")
    ap.add_argument(
        "--out", type=Path, default=None, help="report.json (default: next to the raw.json)"
    )
    ap.add_argument(
        "--threshold-sweep",
        action="store_true",
        help="Also print micro precision/recall at 0.1..0.9 on the TUNE split only.",
    )
    args = ap.parse_args(argv)
    raw_path: Path = args.raw or args.replay
    if not raw_path.is_file():
        print(f"not found: {raw_path}", file=sys.stderr)
        return 1
    if not args.manifest.is_file():
        print(f"manifest not found: {args.manifest}", file=sys.stderr)
        return 1
    threshold = (
        args.threshold if args.threshold is not None else get_settings().recognition_confidence
    )
    raw = json.loads(raw_path.read_text())
    manifest = load_manifest(args.manifest)
    label_map = load_label_map()
    feas = Feasibility(load_catalog())
    report = score(raw, manifest, threshold, args.split, label_map, feas)
    sweep = threshold_sweep(raw, manifest, label_map, feas) if args.threshold_sweep else None
    if sweep is not None:
        report["threshold_sweep_tune"] = sweep
    out = args.out or raw_path.with_name("report.json")
    out.write_text(dump_json(report))
    sys.stdout.write(render_markdown(report, sweep))
    print(f"\nreport: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
