#!/usr/bin/env python
"""Live inference over the labelled photos of a manifest (issue #50). Costs Roboflow credits.

    cd backend
    uv run python ../evaluation/equipment_recognition/run_live.py \
        --manifest ../evaluation/equipment_recognition/manifest.json

Refuses to run (exit code 2, "NOT RUN: ...") when no API key is configured, when a listed photo is
missing, or when a photo's sha256 differs from the manifest (the labels would then describe a
different picture). A manifest entry whose sha256 is null is filled in from the file before the run.

Per image the ORIGINAL file is hashed, the photo is prepared exactly as the API does
(`app.recognition.service.prepare_image`: EXIF orientation, long side 1024 px, JPEG without
metadata) and the downsized JPEG is sent once with a LOW provider confidence (default 0.05) so that
the production threshold can be chosen offline by score.py. The result goes to
`runs/<UTC timestamp>/raw.json`: the actual provider body per image, latency, image sizes, hashes,
and any ProviderError (kind + status; the run continues with the next image). The API key is never
printed or written. Scoring is a separate, offline step: score.py.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import common  # noqa: E402  (also puts backend/ on sys.path)
from common import HARNESS_VERSION, STATUS_LIVE, dump_json, load_manifest, sha256_file  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.recognition.client import ProviderError, RoboflowClient  # noqa: E402
from app.recognition.mapping import load_label_map  # noqa: E402
from app.recognition.service import MAX_SIDE, ImageProblem, prepare_image  # noqa: E402

DEFAULT_MANIFEST = common.HARNESS_DIR / "manifest.json"
RUNS_DIR = common.HARNESS_DIR / "runs"
PROVIDER_CONFIDENCE_FLOOR = 0.05  # ask for (almost) everything; the threshold is applied offline


def _not_run(reason: str) -> int:
    print(f"NOT RUN: {reason}")
    return 2


def _preflight(manifest_path: Path) -> tuple[list[tuple[Path, str]], list[str]]:
    """Check every listed photo exists and matches its hash. Returns (ok entries, problems)."""
    manifest = load_manifest(manifest_path)
    base = manifest_path.parent
    problems: list[str] = []
    entries: list[tuple[Path, str]] = []
    for img in manifest.images:
        path = base / img.file
        if not path.is_file():
            problems.append(f"missing photo: {img.file}")
            continue
        digest = sha256_file(path)
        if img.sha256 is not None and img.sha256 != digest:
            problems.append(f"sha256 mismatch (photo changed since it was labelled): {img.file}")
            continue
        entries.append((path, digest))
    return entries, problems


def _fill_hashes(manifest_path: Path, digests: dict[str, str]) -> int:
    """Write the computed sha256 into entries that have none. Returns how many were filled."""
    doc = json.loads(manifest_path.read_text())
    filled = 0
    for entry in doc["images"]:
        if entry.get("sha256") is None and entry["file"] in digests:
            entry["sha256"] = digests[entry["file"]]
            filled += 1
    if filled:
        manifest_path.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n")
    return filled


def main(argv: list[str] | None = None, transport=None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    ap.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Directory for raw.json (default: runs/<UTC timestamp>/ next to this script).",
    )
    ap.add_argument(
        "--confidence",
        type=float,
        default=PROVIDER_CONFIDENCE_FLOOR,
        help=(
            "Confidence requested FROM THE PROVIDER (default %(default)s, deliberately low). The "
            "production threshold (settings.recognition_confidence) is recorded alongside and "
            "applied offline by score.py, so one paid run serves every threshold."
        ),
    )
    ap.add_argument("--limit", type=int, default=None, help="Only the first N manifest entries.")
    args = ap.parse_args(argv)

    settings = get_settings()  # read at call time: tests clear the cache and unset the key
    if not settings.roboflow_api_key:
        return _not_run(
            "no Roboflow API key configured (set AWP_ROBOFLOW_API_KEY or ROBOFLOW_API_KEY); "
            "nothing was sent"
        )
    if not args.manifest.is_file():
        return _not_run(f"manifest not found: {args.manifest}")
    try:
        entries, problems = _preflight(args.manifest)
    except ValueError as exc:
        return _not_run(f"manifest invalid: {exc}")
    if problems:
        for p in problems:
            print(f"  - {p}")
        return _not_run(f"{len(problems)} photo(s) missing or changed; nothing was sent")
    if not (0.0 < args.confidence < 1.0):
        return _not_run("--confidence must be strictly between 0 and 1")

    manifest = load_manifest(args.manifest)
    filled = _fill_hashes(
        args.manifest, {p.relative_to(args.manifest.parent).as_posix(): d for p, d in entries}
    )
    if filled:
        print(f"filled sha256 for {filled} manifest entr{'y' if filled == 1 else 'ies'}")
    label_map = load_label_map()
    client = RoboflowClient(
        api_url=settings.roboflow_api_url,
        api_key=settings.roboflow_api_key,
        model_id=settings.roboflow_model_id,
        timeout_seconds=settings.roboflow_timeout_seconds,
        transport=transport,
    )
    started = datetime.now(UTC)
    out_dir = args.out or RUNS_DIR / started.strftime("%Y-%m-%dT%H-%M-%SZ")
    out_dir.mkdir(parents=True, exist_ok=True)

    todo = list(zip(manifest.images, entries, strict=True))[: args.limit]
    records: list[dict] = []
    errors = 0
    for img, (path, digest) in todo:
        rec: dict = {
            "file": img.file,
            "sha256": digest,
            "prepared": None,
            "latency_ms": None,
            "provider": None,
            "inference_id": None,
            "provider_time_s": None,
            "error": None,
        }
        try:
            prepared = prepare_image(path.read_bytes())
        except ImageProblem as exc:
            rec["error"] = {"kind": f"image_{exc.code}", "status": None, "message": exc.message}
            errors += 1
            records.append(rec)
            print(f"  {img.file}: image problem ({exc.code})")
            continue
        rec["prepared"] = {
            "width": prepared.width,
            "height": prepared.height,
            "original_width": prepared.original_width,
            "original_height": prepared.original_height,
            "original_format": prepared.original_format,
            "jpeg_bytes": len(prepared.jpeg),
        }
        t0 = time.perf_counter()
        try:
            result = client.detect(prepared.jpeg, confidence=args.confidence)
        except ProviderError as exc:
            rec["latency_ms"] = int((time.perf_counter() - t0) * 1000)
            rec["error"] = {"kind": exc.kind, "status": exc.status, "message": exc.message}
            errors += 1
            print(f"  {img.file}: provider error {exc.kind} (HTTP {exc.status})")
        else:
            rec["latency_ms"] = int((time.perf_counter() - t0) * 1000)
            rec["provider"] = result.raw
            rec["inference_id"] = result.inference_id
            rec["provider_time_s"] = result.provider_time_s
            print(f"  {img.file}: {len(result.detections)} detection(s), {rec['latency_ms']} ms")
        records.append(rec)

    raw = {
        "status": STATUS_LIVE,
        "harness_version": HARNESS_VERSION,
        "run_started_utc": started.isoformat(timespec="seconds"),
        "run_finished_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "model_id": settings.roboflow_model_id,
        "api_url": settings.roboflow_api_url,
        "mapping_version": label_map.version,
        "requested_provider_confidence": args.confidence,
        "settings": {
            "recognition_confidence": settings.recognition_confidence,
            "roboflow_timeout_seconds": settings.roboflow_timeout_seconds,
            "prepare_max_side_px": MAX_SIDE,
        },
        "manifest": {
            "path": args.manifest.name,
            "sha256": sha256_file(args.manifest),
            "images_listed": len(manifest.images),
            "limit": args.limit,
        },
        "images": records,
    }
    (out_dir / "raw.json").write_text(dump_json(raw))
    print(
        f"wrote {out_dir / 'raw.json'}: {len(records)} image(s), {errors} error(s); "
        f"score with score.py --raw {out_dir / 'raw.json'} --manifest {args.manifest}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
