from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session

from app.auth import require_access
from app.catalog.schema import Equipment
from app.db import get_session
from app.models import Location, WorkoutSession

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


def _out(row: Location) -> LocationOut:
    items = [Equipment(e) for e in row.equipment.split(",") if e and e != "bodyweight"]
    return LocationOut(id=row.id, name=row.name, equipment=items)


def _store(items: list[Equipment]) -> str:
    return ",".join(e.value for e in items)


@router.get("", response_model=list[LocationOut])
def list_locations(session: Session = Depends(get_session)) -> list[LocationOut]:
    return [_out(r) for r in session.query(Location).order_by(Location.id).all()]


@router.post(
    "", response_model=LocationOut, status_code=201, dependencies=[Depends(require_access)]
)
def create_location(body: LocationIn, session: Session = Depends(get_session)) -> LocationOut:
    if session.query(Location).filter(Location.name == body.name).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "A location with this name already exists")
    row = Location(name=body.name, equipment=_store(body.equipment))
    session.add(row)
    session.commit()
    session.refresh(row)
    return _out(row)


@router.put("/{location_id}", response_model=LocationOut, dependencies=[Depends(require_access)])
def update_location(
    location_id: int, body: LocationIn, session: Session = Depends(get_session)
) -> LocationOut:
    row = session.get(Location, location_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Location not found")
    clash = (
        session.query(Location).filter(Location.name == body.name, Location.id != row.id).first()
    )
    if clash:
        raise HTTPException(status.HTTP_409_CONFLICT, "A location with this name already exists")
    row.name, row.equipment = body.name, _store(body.equipment)
    session.commit()
    session.refresh(row)
    return _out(row)


@router.delete("/{location_id}", status_code=204, dependencies=[Depends(require_access)])
def delete_location(location_id: int, session: Session = Depends(get_session)) -> None:
    row = session.get(Location, location_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Location not found")
    # Issue #43: a location with logged workouts stays, so Progress keeps its name.
    logged = session.query(WorkoutSession).filter(WorkoutSession.location_id == location_id).count()
    if logged:
        noun = "workout" if logged == 1 else "workouts"
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"This location has {logged} logged {noun} and cannot be deleted",
        )
    session.delete(row)
    session.commit()
