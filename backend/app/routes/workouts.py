from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.catalog.loader import load_catalog
from app.catalog.schema import Equipment, Level
from app.db import get_session
from app.models import Location
from app.planner.engine import generate
from app.planner.models import GenerateRequest, GenerateResponse, PlannerInput

router = APIRouter(prefix="/api/workouts", tags=["workouts"])


def location_equipment(row: Location) -> set[Equipment]:
    return {Equipment(e) for e in row.equipment.split(",") if e} | {Equipment.bodyweight}


@router.post("/generate", response_model=GenerateResponse)
def generate_workout(
    body: GenerateRequest, session: Session = Depends(get_session)
) -> GenerateResponse:
    location = session.get(Location, body.location_id)
    if location is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Location not found")
    catalog = load_catalog()
    known = catalog.by_id()
    unknown = [i for i in body.excluded_exercise_ids if i not in known]
    if unknown:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"Unknown exercise id(s): {unknown[:5]}"
        )
    inp = PlannerInput(
        available_equipment=location_equipment(location),
        minutes=body.minutes,
        level=Level(body.level),
        excluded_exercise_ids=set(body.excluded_exercise_ids),
        excluded_tags=set(body.excluded_tags),
        recent_sessions=[s.exercise_ids for s in body.recent_sessions],
        seed=body.seed,
    )
    return generate(catalog, inp, requested_mode=body.mode)
