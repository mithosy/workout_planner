"""Build or check the catalog from the pinned free-exercise-db revision.

    uv run python -m app.catalog.importer check
    uv run python -m app.catalog.importer build --source /path/to/exercises.json
    uv run python -m app.catalog.importer images   # fetch the two photos per exercise (#35)

`build` regenerates data/sample/exercises.json from the annotation layer
(data/sample/annotations.v1.json: every entry whose status is `reviewed` or `auto`; `flagged`
entries are never imported, see app/catalog/annotate.py) and the pinned source (download it from
SOURCE_URL first, or pass --source URL to fetch it). `images` downloads the start/end photo of
every catalog exercise from the same pinned commit into data/sample/images and writes a manifest
with their hashes (photos already on disk are hashed, not downloaded again). `check` validates
the committed catalog and photos offline against the schema, the annotation file and the
manifest; CI runs `check`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from app.catalog.annotate import (
    ANNOTATIONS_FILE,
    MACHINE_ITEMS,
    PLACE_ITEMS,
    REVIEWED_ONLY_ITEMS,
    SOURCE_EQUIPMENT,
    TEXT_ITEMS,
)
from app.catalog.schema import Catalog, CatalogExercise, Equipment, Provenance

REPO_ROOT = Path(__file__).resolve().parents[3]
DATA_DIR = REPO_ROOT / "data" / "sample"
SELECTION_FILE = ANNOTATIONS_FILE  # the annotation layer replaced catalog_selection.json (#46)
IMPORT_STATUSES = frozenset({"reviewed", "auto"})  # `flagged` entries are never imported
CATALOG_FILE = DATA_DIR / "exercises.json"
IMAGES_DIR = DATA_DIR / "images"
IMAGES_MANIFEST = DATA_DIR / "images.manifest.json"
FRAMES = (0, 1)  # start and end position

SOURCE_REPOSITORY = "https://github.com/yuhonas/free-exercise-db"
SOURCE_COMMIT = "f00c92c7dcf1216a928a52c3706c7ce8e2f71ed5"  # pinned 2026-11-07
SOURCE_FILE = "dist/exercises.json"
SOURCE_LICENSE = (
    "Unlicense (public domain) — metadata and the two photos per exercise, imported at the pinned "
    "commit; the photos' original authorship is not documented upstream"
)
SOURCE_URL = (
    f"https://raw.githubusercontent.com/yuhonas/free-exercise-db/{SOURCE_COMMIT}/{SOURCE_FILE}"
)
SOURCE_IMAGE_URL = (
    f"https://raw.githubusercontent.com/yuhonas/free-exercise-db/{SOURCE_COMMIT}/exercises/"
    "{id}/{n}.jpg"
)


class ImportError_(Exception):
    pass


def load_selection(path: Path = SELECTION_FILE) -> dict:
    """The annotation file; `selection` keeps the name the #2 selection file had."""
    return json.loads(path.read_text())


def imported_entries(annotations: dict) -> dict[str, dict]:
    return {
        sid: e for sid, e in annotations["entries"].items() if e.get("status") in IMPORT_STATUSES
    }


def _named_in(item: Equipment, text: str) -> bool:
    if item in MACHINE_ITEMS:  # #50: the specific machines have their own word list
        return re.search(MACHINE_ITEMS[item], text, re.I) is not None
    if item in REVIEWED_ONLY_ITEMS:  # #53: so do the reviewed-only implements
        return re.search(REVIEWED_ONLY_ITEMS[item], text, re.I) is not None
    return any(i == item and re.search(pat, text, re.I) for i, pat in TEXT_ITEMS)


def _read_source(source: str) -> bytes:
    if source.startswith(("http://", "https://")):
        with urllib.request.urlopen(source, timeout=60) as res:  # noqa: S310 - pinned URL
            return res.read()
    return Path(source).read_bytes()


def build_catalog(source_bytes: bytes, selection: dict) -> Catalog:
    source = {e["id"]: e for e in json.loads(source_bytes)}
    problems: list[str] = []
    exercises: list[CatalogExercise] = []
    for sid, entry in sorted(imported_entries(selection).items()):
        src = source.get(sid)
        if src is None:
            problems.append(f"{sid}: not found in source")
            continue
        implied = SOURCE_EQUIPMENT.get(src.get("equipment"), "unsupported")
        if implied == "unsupported":
            problems.append(f"{sid}: source equipment {src.get('equipment')!r} unsupported")
            continue
        required = list(entry["equipment"])
        text = f"{src['name']}. {' '.join(src.get('instructions') or [])}"
        if implied == "station":
            # #50: a cable/machine entry is importable only when reviewed by hand and it requires
            # exactly one specific machine that its title or instructions name
            machines = [Equipment(e) for e in required if Equipment(e) in MACHINE_ITEMS]
            if entry.get("status") != "reviewed":
                problems.append(f"{sid}: cable/machine entries are imported only when reviewed")
                continue
            if len(machines) != 1:
                problems.append(f"{sid}: a cable/machine entry must require exactly one machine")
                continue
            implied = machines[0]
            if not _named_in(implied, text):
                problems.append(f"{sid}: requires {implied.value} but the source never names it")
        ez_for_barbell = (
            implied == Equipment.barbell
            and Equipment.ez_curl_bar.value in required
            and re.search(r"\be-?z\b", src["name"], re.I)
        )
        smith_for_barbell = (  # #50: "Smith …" entries the source labels "barbell"
            implied == Equipment.barbell
            and Equipment.smith_machine.value in required
            and re.search(r"\bsmith\b", src["name"], re.I)
        )
        if (
            isinstance(implied, Equipment)
            and implied.value not in required
            and not (ez_for_barbell or smith_for_barbell)
        ):
            problems.append(f"{sid}: source needs {implied.value} but the annotation omits it")
        # an implement the source does not name may be required only when the title or the
        # instructions name it (pull-up bars, "with bands" variants, a dumbbell in the title)
        for extra in required:
            item = Equipment(extra)
            if item in (Equipment.bench, Equipment.mat) or item == implied:
                continue
            if item in PLACE_ITEMS:  # #54: a place, not a thing the text names; reviewed-only
                if entry.get("status") != "reviewed":
                    problems.append(
                        f"{sid}: {extra} is imported only through a reviewed annotation"
                    )
                continue
            if item in REVIEWED_ONLY_ITEMS and entry.get("status") != "reviewed":
                problems.append(f"{sid}: {extra} is imported only through a reviewed annotation")
            if not _named_in(item, text):
                source_is = "body-only" if implied is None else implied.value
                problems.append(f"{sid}: annotation requires {extra} but source is {source_is}")
        instructions = [step for step in src.get("instructions") or [] if step.strip()]
        try:
            exercises.append(
                CatalogExercise(
                    id=sid,
                    name=src["name"],
                    level=src["level"],
                    equipment=required,
                    pattern=entry["pattern"],
                    tags=entry["tags"],
                    primary_muscles=src.get("primaryMuscles", []),
                    secondary_muscles=src.get("secondaryMuscles", []),
                    category=src["category"],
                    mechanic=src.get("mechanic"),
                    force=src.get("force"),
                    instructions=instructions,
                    source_id=sid,
                )
            )
        except ValidationError as exc:
            problems.append(f"{sid}: {exc.errors()[0]['msg']}")
    if problems:
        raise ImportError_("\n".join(problems))
    provenance = Provenance(
        repository=SOURCE_REPOSITORY,
        commit=SOURCE_COMMIT,
        file=SOURCE_FILE,
        source_sha256=hashlib.sha256(source_bytes).hexdigest(),
        license=SOURCE_LICENSE,
        imported_at=datetime.now(UTC).date().isoformat(),
        selection_file=str(SELECTION_FILE.relative_to(REPO_ROOT)),
        count=len(exercises),
    )
    return Catalog(provenance=provenance, exercises=exercises)


def check_catalog(
    catalog_path: Path = CATALOG_FILE, selection_path: Path = SELECTION_FILE
) -> Catalog:
    """Offline validation: schema + agreement with the annotation file. Raises on any problem."""
    catalog = Catalog.model_validate_json(catalog_path.read_text())
    selection = imported_entries(load_selection(selection_path))
    problems: list[str] = []
    ids = set(catalog.by_id())
    for missing in sorted(set(selection) - ids):
        problems.append(f"{missing}: importable annotation but not in catalog")
    for extra in sorted(ids - set(selection)):
        problems.append(f"{extra}: in catalog but its annotation is missing or flagged")
    for ex in catalog.exercises:
        rule = selection.get(ex.id)
        if rule is None:
            continue
        if [e.value for e in ex.equipment] != list(rule["equipment"]):
            problems.append(f"{ex.id}: equipment differs from the annotation")
        if ex.pattern.value != rule["pattern"] or [t.value for t in ex.tags] != list(rule["tags"]):
            problems.append(f"{ex.id}: pattern/tags differ from the annotation")
    if problems:
        raise ImportError_("\n".join(problems))
    return catalog


def fetch_images(
    catalog: Catalog, images_dir: Path = IMAGES_DIR, manifest_path: Path = IMAGES_MANIFEST
) -> dict:
    """Both frames of every catalog exercise from the pinned commit; write the manifest.

    A photo already on disk is hashed rather than downloaded again (the committed manifest is
    the guard that it is the pinned file); missing ones are fetched, eight at a time.
    """

    def one(ex_id: str, n: int) -> dict:
        rel = f"{ex_id}/{n}.jpg"
        target = images_dir / rel
        if target.is_file():
            data = target.read_bytes()
        else:
            data = _read_source(SOURCE_IMAGE_URL.format(id=ex_id, n=n))
            if not data.startswith(b"\xff\xd8"):
                raise ImportError_(f"{rel}: not a JPEG")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        return {"file": rel, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}

    jobs = [(ex.id, n) for ex in catalog.exercises for n in FRAMES]
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda job: one(*job), jobs))
    frames: dict[str, list[dict]] = {}
    for (ex_id, _), entry in zip(jobs, results, strict=True):
        frames.setdefault(ex_id, []).append(entry)
    manifest = {
        "source": {
            "repository": SOURCE_REPOSITORY,
            "commit": SOURCE_COMMIT,
            "path": "exercises/<id>/<n>.jpg",
            "license": SOURCE_LICENSE,
        },
        "fetched_at": datetime.now(UTC).date().isoformat(),
        "frames": dict(sorted(frames.items())),
    }
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def check_images(
    catalog: Catalog, images_dir: Path = IMAGES_DIR, manifest_path: Path = IMAGES_MANIFEST
) -> dict:
    """Offline: every catalog exercise has both frames on disk, byte-identical to the manifest."""
    manifest = json.loads(manifest_path.read_text())
    frames: dict[str, list[dict]] = manifest["frames"]
    problems: list[str] = []
    ids = set(catalog.by_id())
    for extra in sorted(set(frames) - ids):
        problems.append(f"{extra}: photos in manifest but not in catalog")
    for ex in catalog.exercises:
        entries = frames.get(ex.id)
        if not entries or len(entries) != len(FRAMES):
            problems.append(f"{ex.id}: expected {len(FRAMES)} photos in the manifest")
            continue
        for entry in entries:
            path = images_dir / entry["file"]
            if not path.is_file():
                problems.append(f"{entry['file']}: missing")
                continue
            data = path.read_bytes()
            if len(data) != entry["bytes"] or hashlib.sha256(data).hexdigest() != entry["sha256"]:
                problems.append(f"{entry['file']}: differs from the manifest")
    if problems:
        raise ImportError_("\n".join(problems))
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="regenerate data/sample/exercises.json")
    b.add_argument("--source", default=SOURCE_URL, help="path or URL of the pinned exercises.json")
    b.add_argument("--out", default=str(CATALOG_FILE))
    sub.add_parser("images", help="fetch the two photos per exercise from the pinned commit")
    sub.add_parser("check", help="validate the committed catalog and photos offline")
    args = parser.parse_args(argv)
    try:
        if args.cmd == "build":
            catalog = build_catalog(_read_source(args.source), load_selection())
            Path(args.out).write_text(catalog.model_dump_json(indent=2) + "\n")
            print(
                f"wrote {args.out}: {catalog.provenance.count} exercises from {SOURCE_COMMIT[:7]}"
            )
        elif args.cmd == "images":
            manifest = fetch_images(Catalog.model_validate_json(CATALOG_FILE.read_text()))
            total = sum(e["bytes"] for entries in manifest["frames"].values() for e in entries)
            print(
                f"fetched {len(manifest['frames'])} exercises x {len(FRAMES)} photos "
                f"({total / 1_000_000:.1f} MB) into {IMAGES_DIR}"
            )
        else:
            catalog = check_catalog()
            manifest = check_images(catalog)
            short = catalog.provenance.commit[:7]
            print(
                f"catalog OK: {catalog.provenance.count} exercises, source {short}; "
                f"photos OK: {len(manifest['frames'])} exercises x {len(FRAMES)}"
            )
    except (ImportError_, ValidationError, OSError) as exc:
        print(f"catalog check FAILED:\n{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
