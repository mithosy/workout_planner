"""Photos of a location (#62): a cover for the cards and a gallery fed by photo recognition.

    GET    /api/locations/{id}/photos               — the gallery (metadata only)
    POST   /api/locations/{id}/photos               — multipart `photo` (+ source, caption,
                                                       detections) → stored, 201
    DELETE /api/locations/{id}/photos/{pid}         — remove one; the cover moves on if needed
    PUT    /api/locations/{id}/cover                — choose the cover
    GET    /api/locations/{id}/photos/{pid}/image   — the bytes, ?size=full|thumb

Everything here needs a signed-in user and is scoped to their own locations (#72): a photo of
someone's home or gym is personal data. Uploads go through the recognition pipeline's image checks
(JPEG/PNG/WebP, EXIF orientation, long side 1024 px, metadata stripped) and a 256 px square
thumbnail is derived; the original bytes are never kept. Deleting a photo never changes the
location's equipment; deleting a location removes its photos.
"""

from __future__ import annotations

import hashlib
import io
import json
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import Response
from PIL import Image, ImageOps
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import require_user
from app.catalog.schema import Equipment
from app.config import Settings, get_settings
from app.db import get_session
from app.models import Location, LocationPhoto, User
from app.recognition.service import ImageProblem, prepare_image
from app.routes.locations import owned_location

router = APIRouter(prefix="/api/locations", tags=["location photos"])

MAX_PHOTOS = 20
THUMB_SIDE = 256


class SavedBox(BaseModel):
    """A detection kept with a recognition photo, in the stored image's frame (centre-based)."""

    id: int
    label: str = Field(max_length=80)
    kind: str = Field(max_length=20)
    confidence: float = Field(ge=0, le=1)
    x: float
    y: float
    width: float
    height: float


class PhotoOut(BaseModel):
    id: int
    location_id: int
    source: Literal["upload", "recognition"]
    caption_items: list[Equipment]
    detections: list[SavedBox]
    width: int
    height: int
    is_cover: bool
    created_at: datetime


class CoverIn(BaseModel):
    photo_id: int | None


def _location(session: Session, user: User, location_id: int) -> Location:
    """The caller's location, or 404 (#72: someone else's id is indistinguishable from none)."""
    return owned_location(session, user, location_id)


def _photo(session: Session, location: Location, photo_id: int) -> LocationPhoto:
    row = session.get(LocationPhoto, photo_id)
    if row is None or row.location_id != location.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Photo not found")
    return row


def _out(row: LocationPhoto, location: Location) -> PhotoOut:
    items = [Equipment(e) for e in row.caption_items.split(",") if e]
    try:
        boxes = [SavedBox.model_validate(b) for b in json.loads(row.detections or "[]")]
    except (ValueError, TypeError):
        boxes = []
    return PhotoOut(
        id=row.id,
        location_id=row.location_id,
        source="recognition" if row.source == "recognition" else "upload",
        caption_items=items,
        detections=boxes,
        width=row.width,
        height=row.height,
        is_cover=location.cover_photo_id == row.id,
        created_at=row.created_at,
    )


def _thumbnail(full_jpeg: bytes) -> bytes:
    img = Image.open(io.BytesIO(full_jpeg))
    img = ImageOps.fit(img, (THUMB_SIDE, THUMB_SIDE), method=Image.Resampling.LANCZOS)
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=82, optimize=True)
    return out.getvalue()


def _parse_caption(raw: str | None) -> list[Equipment]:
    items: list[Equipment] = []
    for code in (raw or "").split(","):
        code = code.strip()
        if not code or code == "bodyweight":
            continue
        try:
            item = Equipment(code)
        except ValueError as exc:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, f"Unknown equipment in caption: {code}"
            ) from exc
        if item not in items:
            items.append(item)
    return items


def _parse_detections(raw: str | None) -> list[SavedBox]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
        if not isinstance(data, list) or len(data) > 50:
            raise ValueError("expected a list of at most 50 boxes")
        return [SavedBox.model_validate(b) for b in data]
    except (ValueError, TypeError) as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "detections must be a JSON list of boxes"
        ) from exc


@router.get("/{location_id}/photos", response_model=list[PhotoOut])
def list_photos(
    location_id: int,
    session: Session = Depends(get_session),
    user: User = Depends(require_user),
) -> list[PhotoOut]:
    location = _location(session, user, location_id)
    rows = session.scalars(
        select(LocationPhoto)
        .where(LocationPhoto.location_id == location_id)
        .order_by(LocationPhoto.id)
    ).all()
    return [_out(r, location) for r in rows]


@router.post("/{location_id}/photos", response_model=PhotoOut, status_code=201)
async def add_photo(
    location_id: int,
    request: Request,
    photo: UploadFile,
    source: Literal["upload", "recognition"] = Form(default="upload"),
    caption_items: str | None = Form(default=None),
    detections: str | None = Form(default=None),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    user: User = Depends(require_user),
) -> PhotoOut:
    location = _location(session, user, location_id)
    count = session.scalar(
        select(func.count())
        .select_from(LocationPhoto)
        .where(LocationPhoto.location_id == location_id)
    )
    if (count or 0) >= MAX_PHOTOS:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"This location already has {MAX_PHOTOS} photos; delete one to add another",
        )
    items = _parse_caption(caption_items)
    boxes = _parse_detections(detections)

    limit = settings.recognition_max_upload_mb * 1024 * 1024
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > limit + 8192:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE,
            f"The photo is larger than {settings.recognition_max_upload_mb} MB",
        )
    data = await photo.read(limit + 1)
    await photo.close()
    if len(data) > limit:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE,
            f"The photo is larger than {settings.recognition_max_upload_mb} MB",
        )
    if not data:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The upload is empty")
    try:
        prepared = prepare_image(data)
    except ImageProblem as exc:
        code = (
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE
            if exc.code == "unsupported_type"
            else status.HTTP_413_CONTENT_TOO_LARGE
            if exc.code == "too_large"
            else status.HTTP_422_UNPROCESSABLE_CONTENT
        )
        raise HTTPException(code, exc.message) from exc

    row = LocationPhoto(
        location_id=location.id,
        source=source,
        caption_items=",".join(e.value for e in items),
        detections=json.dumps([b.model_dump() for b in boxes]),
        width=prepared.width,
        height=prepared.height,
        content_type="image/jpeg",
        sha256=hashlib.sha256(prepared.jpeg).hexdigest(),
        data=prepared.jpeg,
        thumb=_thumbnail(prepared.jpeg),
    )
    session.add(row)
    session.flush()
    if location.cover_photo_id is None:
        location.cover_photo_id = row.id  # the first photo is the cover until chosen otherwise
    session.commit()
    session.refresh(row)
    return _out(row, location)


@router.delete("/{location_id}/photos/{photo_id}", status_code=204)
def delete_photo(
    location_id: int,
    photo_id: int,
    session: Session = Depends(get_session),
    user: User = Depends(require_user),
) -> None:
    location = _location(session, user, location_id)
    row = _photo(session, location, photo_id)
    session.delete(row)
    session.flush()
    if location.cover_photo_id == photo_id:
        location.cover_photo_id = session.scalar(
            select(LocationPhoto.id)
            .where(LocationPhoto.location_id == location_id)
            .order_by(LocationPhoto.id)
            .limit(1)
        )
    session.commit()


class LocationCoverOut(BaseModel):
    id: int
    cover_photo_id: int | None


@router.put("/{location_id}/cover", response_model=LocationCoverOut)
def set_cover(
    location_id: int,
    body: CoverIn,
    session: Session = Depends(get_session),
    user: User = Depends(require_user),
) -> LocationCoverOut:
    location = _location(session, user, location_id)
    if body.photo_id is not None:
        _photo(session, location, body.photo_id)
    location.cover_photo_id = body.photo_id
    session.commit()
    return LocationCoverOut(id=location.id, cover_photo_id=location.cover_photo_id)


@router.get("/{location_id}/photos/{photo_id}/image", response_class=Response)
def photo_image(
    location_id: int,
    photo_id: int,
    size: Literal["full", "thumb"] = Query(default="full"),
    session: Session = Depends(get_session),
    user: User = Depends(require_user),
) -> Response:
    location = _location(session, user, location_id)
    row = _photo(session, location, photo_id)
    content = row.thumb if size == "thumb" else row.data
    return Response(
        content=content,
        media_type=row.content_type,
        headers={
            # personal: cache in the browser only, and revalidate by hash
            "Cache-Control": "private, max-age=86400",
            "ETag": f'"{row.sha256}-{size}"',
        },
    )
