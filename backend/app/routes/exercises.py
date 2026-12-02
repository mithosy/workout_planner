from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.catalog.body_areas import BodyAreaOut, body_area_options
from app.catalog.loader import load_catalog
from app.catalog.schema import CatalogExercise, Equipment, Pattern, Provenance, Tag
from app.db import get_session
from app.models import ExerciseImage

router = APIRouter(prefix="/api/exercises", tags=["catalog"])


class CatalogOut(BaseModel):
    provenance: Provenance
    equipment_options: list[Equipment]
    patterns: list[Pattern]
    tags: list[Tag]
    body_areas: list[BodyAreaOut]  # #87: areas to rest → primary muscles, in display order
    exercises: list[CatalogExercise]


@router.get("", response_model=CatalogOut)
def list_exercises() -> CatalogOut:
    catalog = load_catalog()
    return CatalogOut(
        provenance=catalog.provenance,
        equipment_options=list(Equipment),
        patterns=list(Pattern),
        tags=list(Tag),
        body_areas=body_area_options(),
        exercises=catalog.exercises,
    )


@router.get("/{exercise_id}/images/{position}", response_class=Response)
def exercise_image(exercise_id: str, position: int, db: Session = Depends(get_session)) -> Response:
    """One photo of an exercise from the app database (#35): position 0 = start, 1 = end."""
    row = db.scalar(
        select(ExerciseImage).where(
            ExerciseImage.exercise_id == exercise_id, ExerciseImage.position == position
        )
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such exercise photo")
    return Response(
        content=row.data,
        media_type=row.content_type,
        headers={
            "Cache-Control": "public, max-age=31536000, immutable",
            "ETag": f'"{row.sha256}"',
        },
    )
