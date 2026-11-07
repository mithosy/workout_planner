from fastapi import APIRouter
from pydantic import BaseModel

from app import __version__
from app.config import get_settings
from app.db import database_ready

router = APIRouter(prefix="/api", tags=["health"])


class HealthResponse(BaseModel):
    status: str
    app: str
    version: str
    environment: str
    database_ready: bool


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    settings = get_settings()
    ready = database_ready()
    return HealthResponse(
        status="ok" if ready else "degraded",
        app=settings.app_name,
        version=__version__,
        environment=settings.environment,
        database_ready=ready,
    )
