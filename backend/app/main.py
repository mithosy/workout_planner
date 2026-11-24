"""FastAPI application factory. Run with: uv run uvicorn app.main:app --reload --port 8000"""

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app import __version__, accounts, auth
from app.catalog.loader import sync_catalog_to_db, sync_images_to_db
from app.config import get_settings
from app.db import get_engine, init_db
from app.routes import (
    admin,
    equipment,
    exercises,
    health,
    location_photos,
    locations,
    profile,
    sessions,
    workouts,
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()  # idempotent (see app/db.py)
    with Session(get_engine()) as session:
        sync_catalog_to_db(session)  # idempotent upsert of the pinned catalog
        sync_images_to_db(session)  # the committed photos, rewritten only when a hash changes
        accounts.bootstrap(session)  # #72: cookie signing key, first admin from the environment
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title=settings.app_name, version=__version__, lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "Authorization"],
    )
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(profile.router)
    app.include_router(admin.router)
    app.include_router(exercises.router)
    app.include_router(locations.router)
    app.include_router(location_photos.router)
    app.include_router(equipment.router)
    app.include_router(workouts.router)
    app.include_router(sessions.router)

    @app.exception_handler(Exception)
    async def unhandled(_: Request, exc: Exception) -> JSONResponse:  # safe error responses
        return JSONResponse(status_code=500, content={"detail": "Internal server error"})

    return app


app = create_app()
