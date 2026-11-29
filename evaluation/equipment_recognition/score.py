#!/usr/bin/env python
"""Offline, deterministic scoring of a recorded recognition run against the labelled manifest.

    cd backend
    uv run python ../evaluation/equipment_recognition/score.py \
        --raw ../evaluation/equipment_recognition/runs/<stamp>/raw.json \
        --manifest ../evaluation/equipment_recognition/manifest.json \
        [--mode roboflow|vision|both|auto|all] [--threshold 0.4] [--split eval] [--threshold-sweep]
    uv run python ../evaluation/equipment_recognition/score.py \
        --replay ../evaluation/equipment_recognition/fixtures/replay.vision.json \
        --manifest ../evaluation/equipment_recognition/fixtures/manifest.replay.vision.json \
        --mode all

No network. The recorded answers go through the SAME code path as the API: the detector's
predictions through `map_detections` with the versioned label map, the vision model's JSON text
through `vision.map_text` with the equipment vocabulary, and, for mode `both`, the two through
`combine.combine` — so what is scored is what a user would have been shown. One recorded `both`
run therefore scores all three modes (`--mode all`). Writes report.json (sorted keys, no
timestamps of its own) and prints a Markdown summary. The scoring rules are spelled out in RULES
below and copied into every report.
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
    MODES,
    STATUS_REPLAY,
    Manifest,
    ManifestImage,
    cost_usd,
    dump_json,
    load_manifest,
    load_pricing,
)

from app.catalog.loader import load_catalog  # noqa: E402
from app.catalog.schema import Equipment, Level  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.planner.rules import LEVEL_ALLOWS  # noqa: E402
from app.recognition.client import ProviderError  # noqa: E402
from app.recognition.combine import combine  # noqa: E402
from app.recognition.mapping import (  # noqa: E402
    Box,
    LabelMap,
    Mapped,
    RawDetection,
    load_label_map,
    map_detections,
)
from app.recognition.vision import map_text  # noqa: E402
from app.recognition.vocabulary import VOCABULARY  # noqa: E402

DEFAULT_MANIFEST = HARNESS_DIR / "manifest.json"
SWEEP_THRESHOLDS = [round(i / 10, 1) for i in range(1, 10)]  # 0.1 .. 0.9
USER_LEVELS = (Level.beginner, Level.intermediate)
NA = "n/a"

RULES = {
    "unit": (
        "Image-level set matching per equipment class. Duplicate detections of one class in one "
        "image collapse to a single presence (the mappers merge them). This is NOT mAP: no box "
        "overlap, no ranking, no per-class AP is computed."
    ),
    "modes": (
        "roboflow = the detector's predictions through label_map.v1.json; vision = the vision "
        "model's JSON answer through the equipment vocabulary (ids outside it are dropped and "
        "counted); both = the two merged exactly as the API merges them (vision first, detector "
        "labels under a vision box dropped, conflicts become an ambiguity question). One recorded "
        "run that holds both providers' answers is scored in every mode from the same bytes."
    ),
    "tp": "equipment id suggested AND labelled present in the image",
    "fp": "equipment id suggested but NOT labelled present",
    "fn": "equipment id labelled present but NOT suggested",
    "suggested_set": (
        "the equipment of the mapped suggestions at the threshold; unsupported and unknown "
        "detector labels and vocabulary-foreign vision ids never become suggestions and are only "
        "counted"
    ),
    "ambiguous": (
        "a question with several candidate ids (the detector's 'reg curl machine', or a "
        "vision/detector conflict in mode both) is counted as 'needs clarification'. It is scored "
        "as correct when ANY candidate is labelled present: every candidate that is present is "
        "added to the suggested set as a TP (the user would pick it). When no candidate is "
        "present it is one false suggestion in the micro totals (micro.fp_unattributed_ambiguous) "
        "but cannot be attributed to a per-class row."
    ),
    "precision_recall": (
        "precision = tp / (tp + fp), recall = tp / (tp + fn); written as 'n/a' when the "
        "denominator is 0, never as 0.0"
    ),
    "negatives": (
        "pure negative = image whose labels list no supported equipment; false suggestions on "
        "them are reported separately, as are those on images listing unsupported_present"
    ),
    "latency": (
        "median = nearest-rank p50 and p95 of the recorded latency_ms per provider; end_to_end "
        "= their sum per image, since the API calls the providers one after the other"
    ),
    "cost": (
        "the vision model's recorded input and output tokens times the prices in pricing.json "
        "(USD per 1M tokens, dated); 'n/a' when the model has no recorded price. The detector "
        "is billed per image in Roboflow credits and has no token price."
    ),
    "end_to_end": (
        "catalog exercises feasible (every required item in the set, bodyweight implicit, level "
        "allowed) with (a) the labelled equipment, (b) the confirmed correct suggestions (TP), "
        "and (c) the number WRONGLY unlocked: feasible with TP∪FP but not with the labelled set"
    ),
    "not_evaluated": (
        "an image is 'not evaluated' when the run recorded an image error, when every provider "
        "the mode needs failed or is missing from the record (in mode both one surviving "
        "provider is enough, as in the API, and the failure is listed under provider_failures), "
        "when it is missing from the run (e.g. --limit), or when its sha256 in the run differs "
        "from the manifest; it is listed, never silently dropped or counted as 0"
    ),
    "sweep": "--threshold-sweep uses the TUNE split only; the eval split is never used to tune",
    "coverage": (
        "full = every catalog equipment id (76; what the app can use); shared = only the ids the "
        "detector's label map can name (its 13 classes): labels and suggestions outside that set "
        "are ignored on BOTH sides, so the two recognisers are compared on the same vocabulary"
    ),
    "valid_exercises_lost": (
        "per user level, catalog exercises feasible with the labelled equipment that are NOT "
        "feasible with the confirmed TP set: what a user who trusts the suggestions would miss"
    ),
    "correction_burden": (
        "per image: unticks = FP + ambiguity questions with no present candidate; ticks = FN the "
        "user must add by hand; questions = ambiguity prompts to answer; total = their sum"
    ),
}


def ratio(num: int, den: int) -> float | str:
    return NA if den == 0 else round(num / den, 4)


def nearest_rank(values: list[int], pct: float) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(pct / 100 * len(ordered)))
    return ordered[rank - 1]


def _latency_summary(values: list[int]) -> dict:
    return {
        "n": len(values),
        "median": nearest_rank(values, 50),
        "p95": nearest_rank(values, 95),
        "min": min(values) if values else None,
        "max": max(values) if values else None,
    }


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


# --- a record → the Mapped the user would have seen --------------------------------------------


def provider_records(rec: dict) -> dict[str, dict]:
    """Harness v2 records carry `providers`; v1 records hold the detector's answer at the top."""
    if "providers" in rec:
        return rec["providers"]
    return {
        "roboflow": {
            "body": rec.get("provider"),
            "latency_ms": rec.get("latency_ms"),
            "inference_id": rec.get("inference_id"),
            "error": rec.get("error"),
        }
    }


def _raw_detections(body: dict) -> list[RawDetection]:
    return [
        RawDetection(
            label=p["class"],
            confidence=p["confidence"],
            box=Box(x=p["x"], y=p["y"], width=p["width"], height=p["height"]),
        )
        for p in body["predictions"]
    ]


def _frame(rec: dict, body: dict | None) -> tuple[int, int]:
    prepared = rec.get("prepared") or {}
    if prepared.get("width") and prepared.get("height"):
        return int(prepared["width"]), int(prepared["height"])
    if body and body.get("image"):
        image = body["image"][0] if isinstance(body["image"], list) else body["image"]
        return int(image["width"]), int(image["height"])
    return 1024, 1024


class NotEvaluated(Exception):
    pass


def mapped_for(rec: dict, mode: str, threshold: float, label_map: LabelMap) -> tuple[Mapped, dict]:
    """The mapping the API would have produced for this record in this mode, plus per-provider
    status (`latency_ms`, `error`) for the report. Raises NotEvaluated with the reason."""
    if rec.get("error") and str(rec["error"].get("kind", "")).startswith("image_"):
        raise NotEvaluated(f"error in run: {rec['error']['kind']}")
    provs = provider_records(rec)
    status: dict[str, dict] = {}
    roboflow_mapped: Mapped | None = None
    vision_mapped: Mapped | None = None
    if mode in ("roboflow", "both"):
        r = provs.get("roboflow")
        if r is None:
            status["roboflow"] = {"latency_ms": None, "error": "no detector record in the run"}
        elif r.get("error"):
            err = r["error"]
            http = f", HTTP {err['status']}" if err.get("status") is not None else ""
            status["roboflow"] = {
                "latency_ms": r.get("latency_ms"),
                "error": f"{err['kind']}{http}",
            }
        elif r.get("body") is None:
            status["roboflow"] = {"latency_ms": r.get("latency_ms"), "error": "no body recorded"}
        else:
            roboflow_mapped = map_detections(_raw_detections(r["body"]), threshold, label_map)
            status["roboflow"] = {"latency_ms": r.get("latency_ms"), "error": None}
    if mode in ("vision", "both"):
        v = provs.get("vision")
        if v is None:
            status["vision"] = {"latency_ms": None, "error": "no vision record in the run"}
        elif v.get("error"):
            err = v["error"]
            http = f", HTTP {err['status']}" if err.get("status") is not None else ""
            status["vision"] = {"latency_ms": v.get("latency_ms"), "error": f"{err['kind']}{http}"}
        elif v.get("text") is None:
            status["vision"] = {"latency_ms": v.get("latency_ms"), "error": "no answer recorded"}
        else:
            width, height = _frame(rec, (provs.get("roboflow") or {}).get("body"))
            try:
                vision_mapped = map_text(v["text"], width, height, threshold)
            except ProviderError as exc:
                status["vision"] = {"latency_ms": v.get("latency_ms"), "error": exc.kind}
            else:
                status["vision"] = {"latency_ms": v.get("latency_ms"), "error": None}
    if roboflow_mapped is None and vision_mapped is None:
        reasons = "; ".join(f"{k}: {s['error']}" for k, s in status.items())
        raise NotEvaluated(f"error in run: {reasons}")
    return combine(vision_mapped, roboflow_mapped), status


# --- per image ---------------------------------------------------------------------------------


def score_image(
    mapped: Mapped, img: ManifestImage, feas: Feasibility, shared: set[Equipment] | None = None
) -> dict:
    """Score one image; `shared` restricts labels and suggestions to that equipment set (the
    shared-class coverage view), None scores the full vocabulary."""
    gt = set(img.equipment)
    suggested = {s.equipment for s in mapped.suggestions}
    if shared is not None:
        gt &= shared
        suggested &= shared
    clarified: set[Equipment] = set()
    ambiguous_wrong: list[str] = []
    seen_labels: set[str] = set()
    for a in mapped.ambiguous:
        if a.label in seen_labels:  # one clarification question per label per image
            continue
        candidates = set(a.candidates) if shared is None else set(a.candidates) & shared
        if shared is not None and not candidates:
            continue  # a question about equipment outside the shared set is not this view's
        seen_labels.add(a.label)
        matched = candidates & gt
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
            "valid_exercises_lost": len(with_gt - with_tp),
        }
    burden = {
        "unticks": len(fp) + len(ambiguous_wrong),
        "ticks": len(fn),
        "questions": len(seen_labels),
    }
    burden["total"] = burden["unticks"] + burden["ticks"] + burden["questions"]
    sources: dict[str, int] = {}
    for s in mapped.suggestions:
        sources[s.source] = sources.get(s.source, 0) + 1
    return {
        "file": img.file,
        "group": img.group,
        "split": img.split,
        "labelled": sorted(e.value for e in gt),
        "unsupported_present": list(img.unsupported_present),
        "suggested": sorted(e.value for e in suggested),
        "suggestion_sources": sources,
        "clarified_correct": sorted(e.value for e in clarified),
        "ambiguous_labels": sorted(seen_labels),
        "ambiguous_wrong": sorted(ambiguous_wrong),
        "unsupported_labels": sorted({u.label for u in mapped.unsupported}),
        "unknown_labels": sorted({u.label for u in mapped.unknown}),
        "detections": len(mapped.detections),
        "below_threshold": mapped.below_threshold,
        "dropped_unknown_ids": mapped.dropped_unknown_ids,
        "superseded_detector_labels": mapped.superseded,
        "tp": sorted(e.value for e in tp),
        "fp": sorted(e.value for e in fp),
        "fn": sorted(e.value for e in fn),
        "end_to_end": e2e,
        "correction_burden": burden,
    }


# --- the report ---------------------------------------------------------------------------------


def _supported_equipment(label_map: LabelMap, mode: str) -> set[Equipment]:
    if mode in ("vision", "both"):
        return {v.id for v in VOCABULARY}
    out: set[Equipment] = set()
    for rule in label_map.labels.values():
        if rule.kind == "equipment":
            out |= set(rule.equipment)
        elif rule.kind == "ambiguous":
            out |= set(rule.candidates)
    return out


def _usage(raw: dict, recorded: dict[str, dict], scored_files: list[str], pricing: dict) -> dict:
    vision_cfg = raw.get("vision") or {}
    model = vision_cfg.get("model")
    rows = []
    for file in scored_files:
        v = provider_records(recorded[file]).get("vision") or {}
        usage = v.get("usage") or {}
        if usage.get("input_tokens") is None:
            continue
        rows.append(
            (
                usage["input_tokens"],
                usage.get("output_tokens") or 0,
                cost_usd(pricing, model or "", usage["input_tokens"], usage.get("output_tokens")),
            )
        )
    n = len(rows)
    total_in = sum(r[0] for r in rows)
    total_out = sum(r[1] for r in rows)
    costs = [r[2] for r in rows if r[2] is not None]
    price = pricing.get(model) if model else None
    return {
        "model": model,
        "pricing_usd_per_1m_tokens": price,
        "photos_with_usage": n,
        "input_tokens_total": total_in,
        "output_tokens_total": total_out,
        "input_tokens_mean": NA if n == 0 else round(total_in / n, 1),
        "output_tokens_mean": NA if n == 0 else round(total_out / n, 1),
        "cost_usd_total": round(sum(costs), 6) if costs else NA,
        "cost_usd_per_photo_mean": round(sum(costs) / len(costs), 6) if costs else NA,
        "cost_note": (
            "no price recorded for this model in pricing.json"
            if model and price is None
            else "no vision model in this run"
            if not model
            else None
        ),
    }


def score(
    raw: dict,
    manifest: Manifest,
    threshold: float,
    split: str,
    label_map: LabelMap,
    feas: Feasibility,
    mode: str,
    pricing: dict | None = None,
    coverage: str = "full",
) -> dict:
    pricing = pricing if pricing is not None else load_pricing()
    shared = _supported_equipment(label_map, "roboflow") if coverage == "shared" else None
    by_file = manifest.by_file()
    recorded = {r["file"]: r for r in raw["images"]}
    selected = [i for i in manifest.images if split == "all" or i.split == split]
    not_evaluated: list[dict] = []
    scored: list[dict] = []
    latencies: dict[str, list[int]] = {"roboflow": [], "vision": [], "end_to_end": []}
    provider_failures: dict[str, int] = {"roboflow": 0, "vision": 0}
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
        try:
            mapped, status = mapped_for(rec, mode, threshold, label_map)
        except NotEvaluated as exc:
            not_evaluated.append({"file": img.file, "reason": str(exc)})
            continue
        total = 0
        for name, st in status.items():
            if st["error"] is not None:
                provider_failures[name] += 1
            elif st["latency_ms"] is not None:
                latencies[name].append(int(st["latency_ms"]))
                total += int(st["latency_ms"])
        latencies["end_to_end"].append(total)
        row = score_image(mapped, img, feas, shared)
        row["provider_failed"] = sorted(k for k, s in status.items() if s["error"] is not None)
        scored.append(row)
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
                "valid_exercises_lost",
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
    supported = sorted(
        e.value for e in (shared if shared is not None else _supported_equipment(label_map, mode))
    )
    burden_keys = ("unticks", "ticks", "questions", "total")
    burden_sums = {k: sum(s["correction_burden"][k] for s in scored) for k in burden_keys}
    correction_burden = {
        **{f"sum_{k}": v for k, v in burden_sums.items()},
        **{
            f"mean_{k}_per_image": (NA if n == 0 else round(v / n, 2))
            for k, v in burden_sums.items()
        },
        "images_needing_no_correction": sum(
            1 for s in scored if s["correction_burden"]["total"] == 0
        ),
    }
    unknown_labels = sorted({u for s in scored for u in s["unknown_labels"]})
    sources: dict[str, int] = {}
    for s in scored:
        for k, v in s["suggestion_sources"].items():
            sources[k] = sources.get(k, 0) + v
    used = [k for k in ("roboflow", "vision") if k in latencies and (mode == k or mode == "both")]
    return {
        "status": raw["status"],
        "harness_version": HARNESS_VERSION,
        "scoring_rules": RULES,
        "mode": mode,
        "coverage": {
            "view": coverage,
            "equipment_ids_in_view": len(supported),
            "note": RULES["coverage"],
        },
        "source": {
            "run_started_utc": raw.get("run_started_utc"),
            "mode_recorded": raw.get("mode", "roboflow"),
            "model_id": raw["model_id"],
            "api_url": raw["api_url"],
            "roboflow": raw.get("roboflow"),
            "vision": raw.get("vision"),
            "mapping_version": raw["mapping_version"],
            "requested_provider_confidence": raw["requested_provider_confidence"],
            "settings_at_run": raw.get("settings"),
        },
        "threshold": threshold,
        "threshold_below_provider_request": (
            mode != "vision" and threshold < raw["requested_provider_confidence"]
        ),
        "split": split,
        "images": {
            "listed_in_manifest": len(manifest.images),
            "selected_by_split": len(selected),
            "scored": n,
            "per_split": per_split,
            "per_group": per_group,
            "not_evaluated": not_evaluated,
            "provider_failures_on_scored_images": {k: provider_failures[k] for k in used},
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
            "vision_ids_outside_vocabulary_dropped": sum(s["dropped_unknown_ids"] for s in scored),
            "detector_labels_superseded_by_vision": sum(
                s["superseded_detector_labels"] for s in scored
            ),
            "suggestions_by_source": sources,
        },
        "latency_ms": {
            **{k: _latency_summary(latencies[k]) for k in used},
            "end_to_end": _latency_summary(latencies["end_to_end"]),
        },
        "usage": _usage(raw, recorded, [s["file"] for s in scored], pricing)
        if mode in ("vision", "both")
        else None,
        "end_to_end": e2e,
        "correction_burden": correction_burden,
        "per_image": scored,
        "image_hashes": hashes,
    }


def threshold_sweep(
    raw: dict, manifest: Manifest, label_map: LabelMap, feas: Feasibility, mode: str
) -> list[dict]:
    rows = []
    for t in SWEEP_THRESHOLDS:
        rep = score(raw, manifest, t, "tune", label_map, feas, mode, pricing={})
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


# --- Markdown -------------------------------------------------------------------------------------


def _fmt(v: float | str | None, nd: int = 3) -> str:
    if v is None:
        return "–"
    return v if isinstance(v, str) else f"{v:.{nd}f}" if isinstance(v, float) else str(v)


def render_markdown(report: dict, sweep: list[dict] | None) -> str:
    out: list[str] = []
    status = report["status"]
    out.append(
        f"# Equipment recognition — image-level scoring, mode **{report['mode']}**, coverage "
        f"**{report['coverage']['view']}** ({report['coverage']['equipment_ids_in_view']} ids)"
    )
    if status == STATUS_REPLAY:
        out.append(
            "\n> **SYNTHETIC REPLAY.** The answers below are hand-written stand-ins, not "
            "provider output. These numbers say nothing about any model; they only show the "
            "harness works."
        )
    else:
        out.append(f"\n> Status: **{status}**")
    src = report["source"]
    providers = []
    if src.get("roboflow") and report["mode"] in ("roboflow", "both"):
        providers.append(f"detector `{src['roboflow']['model_id']}`")
    if src.get("vision") and report["mode"] in ("vision", "both"):
        providers.append(f"vision `{src['vision']['provider']}` / `{src['vision']['model']}`")
    if not providers:
        providers.append(f"model `{src['model_id']}`")
    out.append(
        f"\n{', '.join(providers)}, label map v{src['mapping_version']}, run started "
        f"{src['run_started_utc']} (recorded mode {src['mode_recorded']}); detector asked at "
        f"confidence {src['requested_provider_confidence']}, scored at threshold "
        f"**{report['threshold']}**, split **{report['split']}**."
    )
    if report["threshold_below_provider_request"]:
        out.append(
            "\n**Warning:** the threshold is below the confidence the detector was asked for, so "
            "detections between the two were never recorded: this threshold is not evaluated."
        )
    im = report["images"]
    out.append(
        f"\n## Images\n\n{im['scored']} scored of {im['selected_by_split']} selected "
        f"({im['listed_in_manifest']} in the manifest); tune {im['per_split']['tune']}, eval "
        f"{im['per_split']['eval']}; {len(im['per_group'])} group(s) (physical machines)."
    )
    fails = im["provider_failures_on_scored_images"]
    if any(fails.values()):
        out.append(
            "\nProvider failures on scored images (the other provider answered): "
            + ", ".join(f"{k} {v}" for k, v in fails.items())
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
            f"\nSupported equipment with no labelled photo (not evaluated): {len(missing)} of "
            f"{len(cov['supported_equipment'])} ids ({', '.join(missing[:12])}"
            + (", …" if len(missing) > 12 else "")
            + ")"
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
        + f"; answers below threshold: {lab['below_threshold_detections']}; vision ids outside "
        f"the vocabulary dropped: {lab['vision_ids_outside_vocabulary_dropped']}; detector labels "
        f"superseded by the vision model: {lab['detector_labels_superseded_by_vision']}; "
        f"suggestions by source: {lab['suggestions_by_source'] or '–'}."
    )
    out.append("\n## Latency (recorded, ms, nearest-rank)\n")
    out.append("| provider | n | median | p95 | min | max |\n|---|---|---|---|---|---|")
    for name, lat in report["latency_ms"].items():
        out.append(
            f"| {name} | {lat['n']} | {_fmt(lat['median'])} | {_fmt(lat['p95'])} | "
            f"{_fmt(lat['min'])} | {_fmt(lat['max'])} |"
        )
    usage = report.get("usage")
    if usage:
        price = usage["pricing_usd_per_1m_tokens"]
        price_txt = (
            f"${price['input']} in / ${price['output']} out per 1M tokens (checked "
            f"{price.get('checked', '?')})"
            if price
            else "no price recorded"
        )
        out.append(
            f"\n## Vision model usage and cost\n\nModel `{usage['model']}`, {price_txt}; "
            f"{usage['photos_with_usage']} photo(s) with recorded usage; mean "
            f"{_fmt(usage['input_tokens_mean'], 1)} input / {_fmt(usage['output_tokens_mean'], 1)} "
            f"output tokens per photo; cost per photo "
            f"**{_fmt(usage['cost_usd_per_photo_mean'], 6)} USD** "
            f"(total {_fmt(usage['cost_usd_total'], 6)})."
            + (f" Note: {usage['cost_note']}." if usage.get("cost_note") else "")
        )
    cb = report["correction_burden"]
    out.append(
        "\n## Correction burden (what the user must fix before saving)\n\n"
        f"Unticks {cb['sum_unticks']}, "
        f"ticks {cb['sum_ticks']}, questions {cb['sum_questions']}, total {cb['sum_total']} over "
        f"{report['images']['scored']} image(s) "
        f"(mean {_fmt(cb['mean_total_per_image'], 2)} per image); "
        f"{cb['images_needing_no_correction']} image(s) needed no correction."
    )
    out.append("\n## End-to-end compatibility (catalog exercises feasible)\n")
    out.append(
        "| level | Σ with labelled | Σ with confirmed TP | share | Σ valid exercises lost | "
        "Σ wrongly unlocked by FP | mean labelled / TP / lost / wrongly |\n"
        "|---|---|---|---|---|---|---|"
    )
    for level, r in report["end_to_end"].items():
        out.append(
            f"| {level} | {r['sum_feasible_with_labelled']} | "
            f"{r['sum_feasible_with_confirmed_tp']} | "
            f"{_fmt(r['share_of_labelled_unlocked_by_tp'])} | {r['sum_valid_exercises_lost']} | "
            f"{r['sum_wrongly_unlocked_by_fp']} | "
            f"{_fmt(r['mean_feasible_with_labelled'], 2)} / "
            f"{_fmt(r['mean_feasible_with_confirmed_tp'], 2)} / "
            f"{_fmt(r['mean_valid_exercises_lost'], 2)} / "
            f"{_fmt(r['mean_wrongly_unlocked_by_fp'], 2)} |"
        )
    if sweep is not None:
        out.append("\n## Threshold sweep (TUNE split only)\n")
        out.append(
            "| threshold | images | TP | FP | FN | precision | recall |\n"
            "|---|---|---|---|---|---|---|"
        )
        for r in sweep:
            note = " (below detector request: not evaluated)" if r["below_provider_request"] else ""
            out.append(
                f"| {r['threshold']} | {r['images_scored']} | {r['tp']} | {r['fp']} | {r['fn']} | "
                f"{_fmt(r['precision'])} | {_fmt(r['recall'])} |{note}"
            )
    return "\n".join(out) + "\n"


def render_comparison(reports: dict[str, dict]) -> str:
    out = ["# Equipment recognition — modes side by side\n"]
    any_replay = any(r["status"] == STATUS_REPLAY for r in reports.values())
    if any_replay:
        out.append("> **SYNTHETIC REPLAY**: harness check only, not model quality.\n")
    out.append(
        "| mode | coverage | scored | TP | FP | FN | precision | recall | false on negatives | "
        "valid exercises lost (beg / int) | wrongly unlocked (beg / int) | correction burden "
        "(total, mean) | latency p50 / p95 (end to end) | cost per photo (USD) |\n"
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"
    )
    for r in reports.values():
        m, lat = r["micro"], r["latency_ms"]["end_to_end"]
        usage = r.get("usage") or {}
        e2e, cb = r["end_to_end"], r["correction_burden"]
        out.append(
            f"| {r['mode']} | {r['coverage']['view']} | {r['images']['scored']} | {m['tp']} | "
            f"{m['fp']} | {m['fn']} | {_fmt(m['precision'])} | {_fmt(m['recall'])} | "
            f"{r['negatives']['false_suggestions_on_pure_negatives']} | "
            f"{e2e['beginner']['sum_valid_exercises_lost']} / "
            f"{e2e['intermediate']['sum_valid_exercises_lost']} | "
            f"{e2e['beginner']['sum_wrongly_unlocked_by_fp']} / "
            f"{e2e['intermediate']['sum_wrongly_unlocked_by_fp']} | "
            f"{cb['sum_total']}, {_fmt(cb['mean_total_per_image'], 2)} | "
            f"{_fmt(lat['median'])} / {_fmt(lat['p95'])} | "
            f"{_fmt(usage.get('cost_usd_per_photo_mean', NA), 6)} |"
        )
    out.append(
        "\nShared coverage scores both recognisers on the detector's own classes only; full "
        "coverage is what the app can use (all catalog equipment)."
    )
    return "\n".join(out) + "\n"


# --- CLI ------------------------------------------------------------------------------------------


def _modes_available(raw: dict) -> list[str]:
    have = {"roboflow": False, "vision": False}
    for rec in raw["images"]:
        for name in provider_records(rec):
            if name in have:
                have[name] = True
    modes = [m for m in ("roboflow", "vision") if have[m]]
    if len(modes) == 2:
        modes.append("both")
    return modes


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--raw", type=Path, help="raw.json written by run_live.py")
    src.add_argument("--replay", type=Path, help="a recorded or synthetic raw.json (same format)")
    ap.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    ap.add_argument(
        "--mode",
        choices=[*MODES, "auto", "all"],
        default="auto",
        help=(
            "Which recogniser's answers to score (default auto = the mode the run recorded; all "
            "= every mode the run holds, one report each plus a comparison table)."
        ),
    )
    ap.add_argument(
        "--threshold",
        type=float,
        default=None,
        help="Applied offline to the recorded answers (default: recognition_confidence).",
    )
    ap.add_argument("--split", choices=["tune", "eval", "all"], default="all")
    ap.add_argument(
        "--out",
        type=Path,
        default=None,
        help=(
            "report.json (default: next to the raw.json). With --mode all: a directory that "
            "receives report.<mode>.json and comparison.md."
        ),
    )
    ap.add_argument(
        "--threshold-sweep",
        action="store_true",
        help="Also print micro precision/recall at 0.1..0.9 on the TUNE split only.",
    )
    ap.add_argument(
        "--coverage",
        choices=["full", "shared", "both"],
        default="full",
        help=(
            "full = all catalog equipment ids; shared = only the detector's classes, so the two "
            "recognisers are compared on the same vocabulary; both = one report per view."
        ),
    )
    args = ap.parse_args(argv)
    coverages = ["full", "shared"] if args.coverage == "both" else [args.coverage]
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
    available = _modes_available(raw)
    if args.mode == "all":
        modes = available
    elif args.mode == "auto":
        modes = [raw.get("mode", "roboflow")]
    else:
        modes = [args.mode]
    missing = [m for m in modes if m not in available]
    if missing:
        print(
            f"the run holds no answers for mode(s) {missing}; available: {available}",
            file=sys.stderr,
        )
        return 1
    reports: dict[str, dict] = {}
    for mode in modes:
        for coverage in coverages:
            report = score(
                raw, manifest, threshold, args.split, label_map, feas, mode, coverage=coverage
            )
            sweep = (
                threshold_sweep(raw, manifest, label_map, feas, mode)
                if args.threshold_sweep and coverage == "full"
                else None
            )
            if sweep is not None:
                report["threshold_sweep_tune"] = sweep
            suffix = "" if coverage == "full" else f".{coverage}"
            if args.mode == "all" or len(coverages) > 1:
                out_dir = args.out or raw_path.parent
                out_dir.mkdir(parents=True, exist_ok=True)
                out = out_dir / f"report.{mode}{suffix}.json"
            else:
                out = args.out or raw_path.with_name(f"report{suffix}.json")
            out.write_text(dump_json(report))
            sys.stdout.write(render_markdown(report, sweep))
            print(f"\nreport: {out}\n")
            reports[f"{mode}{suffix}"] = report
    if args.mode == "all" or len(coverages) > 1:
        comparison = render_comparison(reports)
        out_dir = args.out or raw_path.parent
        (out_dir / "comparison.md").write_text(comparison)
        sys.stdout.write(comparison)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
