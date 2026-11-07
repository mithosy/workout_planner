"""Build or check the curated catalog from the pinned free-exercise-db revision.

    uv run python -m app.catalog.importer check
    uv run python -m app.catalog.importer build --source /path/to/exercises.json

`build` regenerates data/sample/exercises.json from the selection file and the pinned source
(download it from SOURCE_URL first, or pass --source URL to fetch it). `check` validates the
committed catalog offline against the schema and the selection file; CI runs `check`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from app.catalog.schema import Catalog, CatalogExercise, Equipment, Provenance

REPO_ROOT = Path(__file__).resolve().parents[3]
DATA_DIR = REPO_ROOT / "data" / "sample"
SELECTION_FILE = DATA_DIR / "catalog_selection.json"
CATALOG_FILE = DATA_DIR / "exercises.json"

SOURCE_REPOSITORY = "https://github.com/yuhonas/free-exercise-db"
SOURCE_COMMIT = "f00c92c7dcf1216a928a52c3706c7ce8e2f71ed5"  # pinned 2026-11-07
SOURCE_FILE = "dist/exercises.json"
SOURCE_LICENSE = "Unlicense (public domain) — metadata only; images not imported"
SOURCE_URL = (
    f"https://raw.githubusercontent.com/yuhonas/free-exercise-db/{SOURCE_COMMIT}/{SOURCE_FILE}"
)

# source "equipment" values the MVP supports and the required item they imply
SOURCE_EQUIPMENT = {"body only": None, "dumbbell": Equipment.dumbbells}


class ImportError_(Exception):
    pass


def load_selection(path: Path = SELECTION_FILE) -> dict:
    return json.loads(path.read_text())


def _read_source(source: str) -> bytes:
    if source.startswith(("http://", "https://")):
        with urllib.request.urlopen(source, timeout=60) as res:  # noqa: S310 - pinned URL
            return res.read()
    return Path(source).read_bytes()


def build_catalog(source_bytes: bytes, selection: dict) -> Catalog:
    source = {e["id"]: e for e in json.loads(source_bytes)}
    problems: list[str] = []
    exercises: list[CatalogExercise] = []
    for sid, rule in sorted(selection["selection"].items()):
        src = source.get(sid)
        if src is None:
            problems.append(f"{sid}: not found in source")
            continue
        implied = SOURCE_EQUIPMENT.get(src.get("equipment"), "unsupported")
        if implied == "unsupported":
            problems.append(f"{sid}: source equipment {src.get('equipment')!r} unsupported")
            continue
        required = list(rule["equipment"])
        if implied is not None and implied.value not in required:
            problems.append(f"{sid}: source needs {implied.value} but selection omits it")
        if implied is None and Equipment.dumbbells.value in required:
            problems.append(f"{sid}: selection requires dumbbells but source is body-only")
        try:
            exercises.append(
                CatalogExercise(
                    id=sid,
                    name=src["name"],
                    level=src["level"],
                    equipment=required,
                    pattern=rule["pattern"],
                    tags=rule["tags"],
                    primary_muscles=src.get("primaryMuscles", []),
                    secondary_muscles=src.get("secondaryMuscles", []),
                    category=src["category"],
                    mechanic=src.get("mechanic"),
                    force=src.get("force"),
                    instructions=src["instructions"],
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
    """Offline validation: schema + agreement with the selection file. Raises on any problem."""
    catalog = Catalog.model_validate_json(catalog_path.read_text())
    selection = load_selection(selection_path)["selection"]
    problems: list[str] = []
    ids = set(catalog.by_id())
    for missing in sorted(set(selection) - ids):
        problems.append(f"{missing}: in selection but not in catalog")
    for extra in sorted(ids - set(selection)):
        problems.append(f"{extra}: in catalog but not in selection")
    for ex in catalog.exercises:
        rule = selection.get(ex.id)
        if rule is None:
            continue
        if [e.value for e in ex.equipment] != list(rule["equipment"]):
            problems.append(f"{ex.id}: equipment differs from selection")
        if ex.pattern.value != rule["pattern"] or [t.value for t in ex.tags] != list(rule["tags"]):
            problems.append(f"{ex.id}: pattern/tags differ from selection")
    if problems:
        raise ImportError_("\n".join(problems))
    return catalog


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="regenerate data/sample/exercises.json")
    b.add_argument("--source", default=SOURCE_URL, help="path or URL of the pinned exercises.json")
    b.add_argument("--out", default=str(CATALOG_FILE))
    sub.add_parser("check", help="validate the committed catalog offline")
    args = parser.parse_args(argv)
    try:
        if args.cmd == "build":
            catalog = build_catalog(_read_source(args.source), load_selection())
            Path(args.out).write_text(catalog.model_dump_json(indent=2) + "\n")
            print(
                f"wrote {args.out}: {catalog.provenance.count} exercises from {SOURCE_COMMIT[:7]}"
            )
        else:
            catalog = check_catalog()
            short = catalog.provenance.commit[:7]
            print(f"catalog OK: {catalog.provenance.count} exercises, source {short}")
    except (ImportError_, ValidationError, OSError) as exc:
        print(f"catalog check FAILED:\n{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
