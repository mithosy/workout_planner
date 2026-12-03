from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app import accounts
from app.ai.factory import reranker_from_settings
from app.auth import require_user
from app.catalog.loader import load_catalog
from app.catalog.schema import Equipment, Level
from app.config import Settings, get_settings
from app.db import get_session
from app.models import Location, User
from app.planner import rules
from app.planner.engine import generate
from app.planner.models import GenerateRequest, GenerateResponse, PlannerInput, ProfileLimits
from app.planner.progression import LoadHint, gear_for, suggest
from app.routes.locations import owned_location
from app.routes.sessions import load_hints_from_history, recent_exercise_ids

router = APIRouter(prefix="/api/workouts", tags=["workouts"])


def location_equipment(row: Location) -> set[Equipment]:
    return {Equipment(e) for e in row.equipment.split(",") if e} | {Equipment.bodyweight}


@router.post("/generate", response_model=GenerateResponse)
def generate_workout(
    body: GenerateRequest,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    user: User = Depends(require_user),
) -> GenerateResponse:
    location = owned_location(session, user, body.location_id)  # #72: the caller's own
    catalog = load_catalog()
    known = catalog.by_id()
    unknown = [i for i in body.excluded_exercise_ids if i not in known]
    if unknown:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"Unknown exercise id(s): {unknown[:5]}"
        )
    # Recent history: explicit in the request (evaluation, tests) or the caller's own last
    # completed sessions from the database (#5, per user since #72).
    recent = [s.exercise_ids for s in body.recent_sessions]
    history_used = 0
    hints: dict[str, LoadHint] = {}
    personal = body.use_history
    if not recent and personal:
        recent = recent_exercise_ids(session, user, rules.HISTORY_WINDOW)
        history_used = len(recent)
    if personal:
        hints = load_hints_from_history(session, user)  # the progression rule per exercise (#39)
    # #87: limits for every workout come from the profile and are unioned in here, whatever the
    # request says (use_history included), so a client can add to them for the day but never
    # drop one. The evaluation calls the engine directly and never sees a profile.
    always = accounts.profile_limits(session, user)
    inp = PlannerInput(
        available_equipment=location_equipment(location),
        minutes=body.minutes,
        level=Level(body.level),
        excluded_exercise_ids=set(body.excluded_exercise_ids) | always.exercise_ids,
        excluded_tags=set(body.excluded_tags) | always.tags,
        excluded_body_areas=set(body.excluded_body_areas) | always.body_areas,
        recent_sessions=recent,
        seed=body.seed,
        load_hints=hints,
        goal=body.goal,  # #54
        cardio_block=body.cardio_block,
    )
    reranker = reranker_from_settings(settings) if body.mode == "hybrid" else None
    response = generate(catalog, inp, requested_mode=body.mode, reranker=reranker)
    response.history_sessions_used = history_used
    response.from_profile = ProfileLimits(
        excluded_tags=sorted(always.tags),
        excluded_body_areas=sorted(always.body_areas),
        excluded_exercise_ids=sorted(always.exercise_ids),
    )
    if personal and response.plan:
        for ex in response.plan.exercises:
            ex.load = suggest(
                hints.get(ex.exercise_id),
                gear_for(ex.equipment),  # #90: None for an exercise that takes no load in kg
                ex.reps,
                response.ai_loads.get(ex.exercise_id),
            )
    return response
