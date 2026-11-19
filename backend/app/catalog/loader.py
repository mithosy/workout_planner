"""Load the committed catalog and mirror it (and its photos) into the database (idempotent)."""

import json
from functools import lru_cache
from pathlib import Path

from sqlalchemy.orm import Session

from app.catalog.importer import CATALOG_FILE, IMAGES_DIR, IMAGES_MANIFEST
from app.catalog.schema import Catalog, CatalogExercise
from app.models import Exercise, ExerciseImage


@lru_cache
def load_catalog(path: Path = CATALOG_FILE) -> Catalog:
    return Catalog.model_validate_json(path.read_text())


def sync_catalog_to_db(session: Session, catalog: Catalog | None = None) -> int:
    """Upsert every catalog exercise. Returns the number of rows written. Safe to repeat."""
    catalog = catalog or load_catalog()
    existing = {e.id: e for e in session.query(Exercise).all()}
    for ex in catalog.exercises:
        row = existing.get(ex.id) or Exercise(id=ex.id)
        _apply(row, ex)
        session.add(row)
    session.commit()
    return len(catalog.exercises)


def sync_images_to_db(
    session: Session,
    catalog: Catalog | None = None,
    images_dir: Path = IMAGES_DIR,
    manifest_path: Path = IMAGES_MANIFEST,
) -> int:
    """Store every committed photo in exercise_images; rewrite a row only when its hash changed.

    Returns the number of photos present afterwards. Safe to repeat; a missing manifest (a checkout
    without the photos) leaves the table alone so the app still starts.
    """
    if not manifest_path.is_file():
        return 0
    catalog = catalog or load_catalog()
    frames: dict[str, list[dict]] = json.loads(manifest_path.read_text())["frames"]
    existing = {(r.exercise_id, r.position): r for r in session.query(ExerciseImage).all()}
    count = 0
    for ex in catalog.exercises:
        for position, entry in enumerate(frames.get(ex.id, [])):
            row = existing.get((ex.id, position))
            if row is None or row.sha256 != entry["sha256"]:
                data = (images_dir / entry["file"]).read_bytes()
                row = row or ExerciseImage(exercise_id=ex.id, position=position)
                row.content_type = "image/jpeg"
                row.sha256 = entry["sha256"]
                row.data = data
                session.add(row)
            count += 1
    session.commit()
    return count


def _apply(row: Exercise, ex: CatalogExercise) -> None:
    row.name = ex.name
    row.level = ex.level.value
    row.equipment = ",".join(e.value for e in ex.equipment)
    row.pattern = ex.pattern.value
    row.tags = ",".join(t.value for t in ex.tags)
    row.primary_muscles = ",".join(ex.primary_muscles)
    row.category = ex.category
    row.instructions = json.dumps(ex.instructions)
    row.source_id = ex.source_id
