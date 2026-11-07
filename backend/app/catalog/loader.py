"""Load the committed catalog and mirror it into the exercises table (idempotent)."""

import json
from functools import lru_cache
from pathlib import Path

from sqlalchemy.orm import Session

from app.catalog.importer import CATALOG_FILE
from app.catalog.schema import Catalog, CatalogExercise
from app.models import Exercise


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
