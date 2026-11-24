"""Locations (#2), owned per user since #72: every endpoint needs a signed-in user and only ever
sees that user's rows. Another user's id answers 404, never 403, so ids do not leak."""

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import require_user
from app.catalog.schema import Equipment
from app.db import get_session
from app.models import Location, LocationPhoto, User, WorkoutSession

router = APIRouter(prefix="/api/locations", tags=["locations"])


class LocationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=80)
    equipment: list[Equipment] = Field(default_factory=list, max_length=len(Equipment))

    @field_validator("name")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = " ".join(v.split())
        if not v:
            raise ValueError("name must not be blank")
        return v

    @field_validator("equipment")
    @classmethod
    def _normalise(cls, v: list[Equipment]) -> list[Equipment]:
        # bodyweight is implicit (brief §4); keep the rest unique and in enum order
        order = list(Equipment)
        return sorted({e for e in v if e != Equipment.bodyweight}, key=order.index)


class LocationOut(BaseModel):
    id: int
    name: str
    equipment: list[Equipment]
    # #62: the photo shown on cards (None until one is added) and how many the gallery holds
    cover_photo_id: int | None = None
    photo_count: int = 0


def owned_location(session: Session, user: User, location_id: int) -> Location:
    """The user's location with this id, or 404. The one place ownership of a location is
    checked; photos, sessions and the generate endpoint go through it."""
    row = session.get(Location, location_id)
    if row is None or row.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Location not found")
    return row


def _photo_counts(session: Session, user: User) -> dict[int, int]:
    rows = session.execute(
        select(LocationPhoto.location_id, func.count())
        .join(Location, Location.id == LocationPhoto.location_id)
        .where(Location.user_id == user.id)
        .group_by(LocationPhoto.location_id)
    ).all()
    return {location_id: n for location_id, n in rows}


def _out(row: Location, photo_count: int = 0) -> LocationOut:
    items = [Equipment(e) for e in row.equipment.split(",") if e and e != "bodyweight"]
    return LocationOut(
        id=row.id,
        name=row.name,
        equipment=items,
        cover_photo_id=row.cover_photo_id,
        photo_count=photo_count,
    )


def _store(items: list[Equipment]) -> str:
    return ",".join(e.value for e in items)


def _name_taken(session: Session, user: User, name: str, except_id: int | None = None) -> bool:
    query = select(Location.id).where(Location.user_id == user.id, Location.name == name)
    if except_id is not None:
        query = query.where(Location.id != except_id)
    return session.scalar(query) is not None


@router.get("", response_model=list[LocationOut])
def list_locations(
    session: Session = Depends(get_session), user: User = Depends(require_user)
) -> list[LocationOut]:
    counts = _photo_counts(session, user)
    rows = session.scalars(
        select(Location).where(Location.user_id == user.id).order_by(Location.id)
    ).all()
    return [_out(r, counts.get(r.id, 0)) for r in rows]


@router.post("", response_model=LocationOut, status_code=201)
def create_location(
    body: LocationIn,
    session: Session = Depends(get_session),
    user: User = Depends(require_user),
) -> LocationOut:
    if _name_taken(session, user, body.name):
        raise HTTPException(status.HTTP_409_CONFLICT, "A location with this name already exists")
    row = Location(name=body.name, equipment=_store(body.equipment), user_id=user.id)
    session.add(row)
    session.commit()
    session.refresh(row)
    return _out(row)


@router.put("/{location_id}", response_model=LocationOut)
def update_location(
    location_id: int,
    body: LocationIn,
    session: Session = Depends(get_session),
    user: User = Depends(require_user),
) -> LocationOut:
    row = owned_location(session, user, location_id)
    if _name_taken(session, user, body.name, except_id=row.id):
        raise HTTPException(status.HTTP_409_CONFLICT, "A location with this name already exists")
    row.name, row.equipment = body.name, _store(body.equipment)
    session.commit()
    session.refresh(row)
    return _out(row, _photo_counts(session, user).get(row.id, 0))


@router.delete("/{location_id}", status_code=204)
def delete_location(
    location_id: int,
    session: Session = Depends(get_session),
    user: User = Depends(require_user),
) -> None:
    row = owned_location(session, user, location_id)
    # Issue #43: a location with logged workouts stays, so Progress keeps its name.
    logged = session.scalar(
        select(func.count())
        .select_from(WorkoutSession)
        .where(WorkoutSession.location_id == location_id)
    )
    if logged:
        noun = "workout" if logged == 1 else "workouts"
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"This location has {logged} logged {noun} and cannot be deleted",
        )
    session.delete(row)
    session.commit()
