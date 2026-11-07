from fastapi import APIRouter
from pydantic import BaseModel

from app.catalog.loader import load_catalog
from app.catalog.schema import CatalogExercise, Equipment, Pattern, Provenance, Tag

router = APIRouter(prefix="/api/exercises", tags=["catalog"])


class CatalogOut(BaseModel):
    provenance: Provenance
    equipment_options: list[Equipment]
    patterns: list[Pattern]
    tags: list[Tag]
    exercises: list[CatalogExercise]


@router.get("", response_model=CatalogOut)
def list_exercises() -> CatalogOut:
    catalog = load_catalog()
    return CatalogOut(
        provenance=catalog.provenance,
        equipment_options=list(Equipment),
        patterns=list(Pattern),
        tags=list(Tag),
        exercises=catalog.exercises,
    )
