#!/usr/bin/env python
"""Live inference over the labelled photos of a manifest (issues #50, #77). Costs provider money.

    cd backend
    uv run python ../evaluation/equipment_recognition/run_live.py \
        --manifest ../evaluation/equipment_recognition/manifest.json [--provider both]

`--provider` is roboflow, vision or both (default: what the settings resolve to,
`Settings.effective_recognition_provider`). Refuses to run (exit code 2, "NOT RUN: ...") when
the chosen provider's key is missing, when a listed photo is missing, or when a photo's sha256
differs from the manifest (the labels would then describe a different picture). A manifest entry
whose sha256 is null is filled in from the file before the run.

Per image the ORIGINAL file is hashed, the photo is prepared exactly as the API does
(`app.recognition.service.prepare_image`: EXIF orientation, long side 1024 px, JPEG without
metadata) and the downsized JPEG is sent once per provider. The Roboflow detector is asked at a
LOW confidence (default 0.05) and the vision model is asked exactly as the API asks it, so the
production threshold can be chosen offline by score.py. Nothing is mapped here: the result goes
to `runs/<UTC timestamp>/raw.json` as the providers' actual answers (the detector's JSON body;
the vision model's JSON text, token usage and response id), latency, image sizes, hashes, and any
ProviderError (kind + status; the run continues with the next image). Keys are never printed or
written. Scoring is a separate, offline step: score.py.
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

from app.config import get_settings, resolve_recognition_mode  # noqa: E402
from app.recognition.client import ProviderError, RoboflowClient  # noqa: E402
from app.recognition.mapping import load_label_map  # noqa: E402
from app.recognition.service import MAX_SIDE, ImageProblem, prepare_image  # noqa: E402
from app.recognition.vision import (  # noqa: E402
    OUTPUT_SCHEMA,
    PROMPT_VERSION,
    SYSTEM_PROMPT,
    ClaudeVisionClient,
    OpenAIVisionClient,
    VisionClient,
    user_prompt,
)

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


def _error(exc: ProviderError) -> dict:
    return {"kind": exc.kind, "status": exc.status, "message": exc.message}


CHARS_PER_TOKEN = 4.0
IMAGE_TOKENS_ASSUMED = (
    1600  # upper-bound assumption per prepared photo (≤ 1024 px); stated, not measured
)


def _sdk_max_retries(client: object | None) -> int | None:
    """The retry count the SDK client will apply, or None when it cannot be read (test doubles)."""
    inner = getattr(client, "_client", None)
    value = getattr(inner, "max_retries", None)
    return value if isinstance(value, int) else None


def _duplicates(entries: list[tuple[Path, str]]) -> list[str]:
    seen: dict[str, Path] = {}
    dupes = []
    for path, digest in entries:
        if digest in seen:
            dupes.append(f"{path.name} = {seen[digest].name} (sha256 {digest[:12]}…)")
        else:
            seen[digest] = path
    return dupes


def _estimate(
    n_photos: int, providers: list[str], vision_model: str | None, prompt_chars: int
) -> str:
    pricing = common.load_pricing()
    lines = [
        f"planned provider requests: {n_photos * len(providers)} ({n_photos} photo(s) × "
        f"{len(providers)} provider(s): {', '.join(providers)})",
        "retries: 0 (asserted at start; a non-zero SDK retry count refuses the run)",
    ]
    if "vision" in providers:
        text_tokens = -(-prompt_chars // int(CHARS_PER_TOKEN))
        per_photo = text_tokens + IMAGE_TOKENS_ASSUMED
        lines.append(
            f"vision input per photo ≈ {text_tokens} prompt tokens (chars/{CHARS_PER_TOKEN:g}) + "
            f"≤ {IMAGE_TOKENS_ASSUMED} image tokens (assumption) = ≤ {per_photo}; "
            "output ≤ 400 tokens"
        )
        price = pricing.get(vision_model or "")
        if price:
            total_in = per_photo * n_photos
            cost = (total_in * price["input"] + 400 * n_photos * price["output"]) / 1e6
            lines.append(
                f"vision cost at the bound for {vision_model}: ≤ {cost:.5f} USD "
                f"(prices checked {price.get('checked', '?')})"
            )
        else:
            lines.append(f"vision model {vision_model}: no price in pricing.json; cost n/a")
    if "roboflow" in providers:
        lines.append(
            f"detector: {n_photos} hosted inference call(s); Roboflow's free tier states 10 "
            "credits a month ≈ 160,000 Cloud API images, i.e. a small fraction of one credit "
            "for this run (pricing page, 29 Nov 2026; check the dashboard balance)"
        )
    lines.append("no request is made by --estimate")
    return "\n".join(lines)


def main(
    argv: list[str] | None = None, transport=None, vision_client: VisionClient | None = None
) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    ap.add_argument(
        "--provider",
        choices=["roboflow", "vision", "both"],
        default=None,
        help="Which recogniser(s) to call (default: what the settings resolve to).",
    )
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
            "Confidence requested FROM THE DETECTOR (default %(default)s, deliberately low). The "
            "production threshold (settings.recognition_confidence) is recorded alongside and "
            "applied offline by score.py, so one paid run serves every threshold."
        ),
    )
    ap.add_argument("--limit", type=int, default=None, help="Only the first N manifest entries.")
    ap.add_argument(
        "--max-requests",
        type=int,
        default=None,
        help="Hard cap on provider requests (photos × providers); the run is refused above it.",
    )
    ap.add_argument(
        "--estimate",
        action="store_true",
        help="Print the planned request count and a token/cost estimate; exit without calling.",
    )
    args = ap.parse_args(argv)

    settings = get_settings()  # read at call time: tests clear the cache and unset the key
    has_vision = settings.vision_configured or vision_client is not None
    has_roboflow = bool(settings.roboflow_api_key)
    mode = args.provider or settings.effective_recognition_provider
    if mode == "none":
        return _not_run(
            "no recogniser configured (set AWP_AI_API_KEY for the vision model and/or "
            "AWP_ROBOFLOW_API_KEY for the detector); nothing was sent"
        )
    if mode in ("vision", "both") and not has_vision:
        return _not_run(
            "no vision model configured (AWP_AI_PROVIDER=claude|openai with AWP_AI_API_KEY); "
            "nothing was sent"
        )
    if mode in ("roboflow", "both") and not has_roboflow:
        return _not_run(
            "no Roboflow API key configured (set AWP_ROBOFLOW_API_KEY or ROBOFLOW_API_KEY); "
            "nothing was sent"
        )
    assert resolve_recognition_mode(mode, has_vision, has_roboflow) == mode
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
    planned_entries = entries[: args.limit]
    dupes = _duplicates(planned_entries)
    if dupes:
        for d in dupes:
            print(f"  - duplicate photo: {d}")
        return _not_run(
            "identical photos would be sent twice; remove the duplicates (nothing was sent)"
        )
    providers = [p for p in ("vision", "roboflow") if mode in (p, "both")]
    planned_requests = len(planned_entries) * len(providers)
    if args.max_requests is not None and planned_requests > args.max_requests:
        return _not_run(
            f"planned {planned_requests} requests ({len(planned_entries)} photo(s) × "
            f"{len(providers)} provider(s)) exceed --max-requests {args.max_requests}; "
            "use --limit (nothing was sent)"
        )
    if args.estimate:
        prompt_chars = len(SYSTEM_PROMPT) + len(user_prompt())
        print(
            _estimate(
                len(planned_entries),
                providers,
                settings.recognition_vision_model_id if "vision" in providers else None,
                prompt_chars,
            )
        )
        return 0
    roboflow: RoboflowClient | None = None
    vision: VisionClient | None = None
    if mode in ("roboflow", "both"):
        roboflow = RoboflowClient(
            api_url=settings.roboflow_api_url,
            api_key=settings.roboflow_api_key or "",
            model_id=settings.roboflow_model_id,
            timeout_seconds=settings.roboflow_timeout_seconds,
            transport=transport,
        )
    if mode in ("vision", "both"):
        if vision_client is not None:
            vision = vision_client
        else:
            cls = {"claude": ClaudeVisionClient, "openai": OpenAIVisionClient}[settings.ai_provider]
            vision = cls(
                api_key=settings.ai_api_key or "",
                model=settings.recognition_vision_model_id,
                timeout_seconds=settings.recognition_vision_timeout_seconds,
            )
    vision_retries = _sdk_max_retries(vision) if vision is not None else None
    if vision_retries not in (None, 0):
        return _not_run(f"the vision SDK client would retry ({vision_retries}); nothing was sent")
    started = datetime.now(UTC)
    out_dir = args.out or RUNS_DIR / started.strftime("%Y-%m-%dT%H-%M-%SZ")
    out_dir.mkdir(parents=True, exist_ok=True)

    todo = list(zip(manifest.images, entries, strict=True))[: args.limit]
    records: list[dict] = []
    errors = 0
    prompt = user_prompt()
    for img, (path, digest) in todo:
        rec: dict = {
            "file": img.file,
            "sha256": digest,
            "prepared": None,
            "providers": {},
            # legacy (harness v1) keys, the detector's, so older readers still work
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
        summary: list[str] = []
        if vision is not None:
            v: dict = {
                "name": vision.name,
                "model": vision.model,
                "latency_ms": None,
                "response_id": None,
                "usage": None,
                "text": None,
                "error": None,
            }
            t0 = time.perf_counter()
            try:
                reply = vision.describe(prepared.jpeg, SYSTEM_PROMPT, prompt, OUTPUT_SCHEMA)
            except ProviderError as exc:
                v["latency_ms"] = int((time.perf_counter() - t0) * 1000)
                v["error"] = _error(exc)
                errors += 1
                summary.append(f"vision error {exc.kind} (HTTP {exc.status})")
            else:
                v["latency_ms"] = reply.latency_ms
                v["response_id"] = reply.response_id
                v["usage"] = {
                    "input_tokens": reply.usage.input_tokens,
                    "output_tokens": reply.usage.output_tokens,
                }
                v["text"] = reply.text
                summary.append(f"vision {len(reply.text)} chars, {reply.latency_ms} ms")
            rec["providers"]["vision"] = v
        if roboflow is not None:
            r: dict = {
                "name": "roboflow",
                "model": roboflow.model_id,
                "latency_ms": None,
                "inference_id": None,
                "provider_time_s": None,
                "body": None,
                "error": None,
            }
            t0 = time.perf_counter()
            try:
                result = roboflow.detect(prepared.jpeg, confidence=args.confidence)
            except ProviderError as exc:
                r["latency_ms"] = int((time.perf_counter() - t0) * 1000)
                r["error"] = _error(exc)
                errors += 1
                summary.append(f"detector error {exc.kind} (HTTP {exc.status})")
            else:
                r["latency_ms"] = int((time.perf_counter() - t0) * 1000)
                r["inference_id"] = result.inference_id
                r["provider_time_s"] = result.provider_time_s
                r["body"] = result.raw
                summary.append(
                    f"detector {len(result.detections)} detection(s), {r['latency_ms']} ms"
                )
            rec["providers"]["roboflow"] = r
            rec["latency_ms"] = r["latency_ms"]
            rec["provider"] = r["body"]
            rec["inference_id"] = r["inference_id"]
            rec["provider_time_s"] = r["provider_time_s"]
            rec["error"] = r["error"]
        records.append(rec)
        print(f"  {img.file}: {'; '.join(summary)}")

    raw = {
        "status": STATUS_LIVE,
        "harness_version": HARNESS_VERSION,
        "mode": mode,
        "run_started_utc": started.isoformat(timespec="seconds"),
        "run_finished_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        # legacy keys: the primary model of the mode (the vision model when it ran)
        "model_id": vision.model if vision is not None else settings.roboflow_model_id,
        "api_url": settings.roboflow_api_url,
        "roboflow": (
            {
                "model_id": settings.roboflow_model_id,
                "api_url": settings.roboflow_api_url,
                "timeout_seconds": settings.roboflow_timeout_seconds,
                "requested_confidence": args.confidence,
            }
            if roboflow is not None
            else None
        ),
        "vision": (
            {
                "provider": vision.name,
                "model": vision.model,
                "prompt_version": PROMPT_VERSION,
                "timeout_seconds": settings.recognition_vision_timeout_seconds,
            }
            if vision is not None
            else None
        ),
        "mapping_version": label_map.version,
        "requested_provider_confidence": args.confidence,
        "retries": {
            "vision_sdk_max_retries": vision_retries if vision is not None else None,
            "vision_sdk_max_retries_source": (
                "sdk client attribute"
                if vision_retries is not None
                else ("not readable (injected client)" if vision is not None else None)
            ),
            "roboflow": 0,
            "note": (
                "one request per photo per provider; a timeout or error is recorded, never retried"
            ),
        },
        "caps": {"max_requests": args.max_requests, "planned_requests": planned_requests},
        "git_commit": common.git_commit() if hasattr(common, "git_commit") else None,
        "settings": {
            "recognition_confidence": settings.recognition_confidence,
            "roboflow_timeout_seconds": settings.roboflow_timeout_seconds,
            "recognition_vision_timeout_seconds": settings.recognition_vision_timeout_seconds,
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
        f"wrote {out_dir / 'raw.json'}: {len(records)} image(s), {errors} error(s), mode {mode}; "
        f"score with score.py --raw {out_dir / 'raw.json'} --manifest {args.manifest} --mode all"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
