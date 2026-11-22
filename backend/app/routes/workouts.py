from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.ai.factory import reranker_from_settings
from app.auth import has_access
from app.catalog.loader import load_catalog
from app.catalog.schema import Equipment, Level
from app.config import Settings, get_settings
from app.db import get_session
from app.models import Location
from app.planner import rules
from app.planner.engine import generate
from app.planner.models import GenerateRequest, GenerateResponse, PlannerInput
from app.planner.progression import LoadHint, suggest
from app.routes.sessions import load_hints_from_history, recent_exercise_ids

router = APIRouter(prefix="/api/workouts", tags=["workouts"])


def location_equipment(row: Location) -> set[Equipment]:
    return {Equipment(e) for e in row.equipment.split(",") if e} | {Equipment.bodyweight}


@router.post("/generate", response_model=GenerateResponse)
def generate_workout(
    body: GenerateRequest,
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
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
    # Recent history: explicit in the request (evaluation, tests) or, for a signed-in caller,
    # the last completed sessions from the database (#5). Anonymous callers never see history.
    recent = [s.exercise_ids for s in body.recent_sessions]
    history_used = 0
    hints: dict[str, LoadHint] = {}
    personal = body.use_history and has_access(request, settings)
    if not recent and personal:
        recent = recent_exercise_ids(session, rules.HISTORY_WINDOW)
        history_used = len(recent)
    if personal:
        hints = load_hints_from_history(session)  # the progression rule per exercise (#39)
    inp = PlannerInput(
        available_equipment=location_equipment(location),
        minutes=body.minutes,
        level=Level(body.level),
        excluded_exercise_ids=set(body.excluded_exercise_ids),
        excluded_tags=set(body.excluded_tags),
        recent_sessions=recent,
        seed=body.seed,
        load_hints=hints,
        goal=body.goal,  # #54
        cardio_block=body.cardio_block,
    )
    reranker = reranker_from_settings(settings) if body.mode == "hybrid" else None
    response = generate(catalog, inp, requested_mode=body.mode, reranker=reranker)
    response.history_sessions_used = history_used
    if personal and response.plan:
        for ex in response.plan.exercises:
            ex.load = suggest(
                hints.get(ex.exercise_id),
                Equipment.dumbbells in ex.equipment,
                ex.reps,
                response.ai_loads.get(ex.exercise_id),
            )
    return response
