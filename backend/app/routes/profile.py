"""The signed-in user's profile (#72, PR 2): name, goal, default level, AI toggle and avatar.

    GET /api/profile   — the profile (defaults plus `saved: false` until the user saved once)
    PUT /api/profile   — replace it; the avatar travels as a JPEG data URL and is re-encoded
                         server-side to a 128 px square so the stored blob is small and clean

Replaces the browser-only profile of #41: the frontend imports its local copy once on first
sign-in (when the server has none yet) and then clears it. Server-side so it follows the user
between devices and so #68 / #69 can read the goal and level.
"""

from __future__ import annotations

import base64
import binascii
import io
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session

from app import accounts
from app.auth import require_user
from app.catalog.body_areas import BodyArea
from app.catalog.loader import load_catalog
from app.catalog.schema import Tag
from app.db import get_session
from app.models import Profile, User

router = APIRouter(prefix="/api/profile", tags=["profile"])

GOALS = ("fitness", "strength", "cardio")
LEVELS = ("beginner", "intermediate")
AVATAR_SIDE = 128
AVATAR_MAX_UPLOAD = 256 * 1024  # the data URL the browser sends; it already downsized the image
_DATA_URL_PREFIX = "data:image/jpeg;base64,"


class ProfileOut(BaseModel):
    display_name: str
    goal: Literal["fitness", "strength", "cardio"]
    level: Literal["beginner", "intermediate"]
    ai: bool
    photo: str | None  # JPEG data URL, or None for an initials avatar
    saved: bool  # False until the user saved a profile once (drives the one-time import)
    # #87: limits for every workout; the generate route merges them into each request
    always_excluded_tags: list[Tag] = Field(default_factory=list)
    always_excluded_body_areas: list[BodyArea] = Field(default_factory=list)
    always_excluded_exercise_ids: list[str] = Field(default_factory=list)


class ProfileIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: str = Field(min_length=0, max_length=accounts.DISPLAY_NAME_MAX)
    goal: Literal["fitness", "strength", "cardio"] = "fitness"
    level: Literal["beginner", "intermediate"] = "beginner"
    ai: bool = True
    photo: str | None = Field(default=None, max_length=AVATAR_MAX_UPLOAD)
    always_excluded_tags: list[Tag] = Field(default_factory=list)
    always_excluded_body_areas: list[BodyArea] = Field(default_factory=list)
    always_excluded_exercise_ids: list[str] = Field(default_factory=list, max_length=60)

    @field_validator("display_name")
    @classmethod
    def _tidy(cls, v: str) -> str:
        return " ".join(v.split())

    @field_validator(
        "always_excluded_tags", "always_excluded_body_areas", "always_excluded_exercise_ids"
    )
    @classmethod
    def _dedupe(cls, v: list) -> list:
        return list(dict.fromkeys(v))


def _decode_avatar(data_url: str) -> bytes:
    """A `data:image/jpeg;base64,…` URL → a clean 128 px square JPEG (re-encoded, no metadata)."""
    if not data_url.startswith("data:image/"):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "photo must be an image data URL"
        )
    try:
        raw = base64.b64decode(data_url.split(",", 1)[1], validate=True)
        img = Image.open(io.BytesIO(raw))
        img.load()
    except (IndexError, binascii.Error, UnidentifiedImageError, OSError, ValueError) as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "photo could not be read as an image"
        ) from exc
    img = ImageOps.exif_transpose(img).convert("RGB")
    img = ImageOps.fit(img, (AVATAR_SIDE, AVATAR_SIDE), method=Image.Resampling.LANCZOS)
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=85, optimize=True)
    return out.getvalue()


def _encode_avatar(blob: bytes | None) -> str | None:
    return _DATA_URL_PREFIX + base64.b64encode(blob).decode() if blob else None


def _out(user: User, row: Profile | None) -> ProfileOut:
    if row is None:
        return ProfileOut(
            display_name=user.display_name,
            goal="fitness",
            level="beginner",
            ai=True,
            photo=None,
            saved=False,
        )
    return ProfileOut(
        display_name=user.display_name,
        goal=row.goal if row.goal in GOALS else "fitness",  # type: ignore[arg-type]
        level=row.level if row.level in LEVELS else "beginner",  # type: ignore[arg-type]
        ai=row.ai,
        photo=_encode_avatar(row.avatar),
        saved=True,
        **_limits_out(accounts.profile_limits_of(row)),
    )


def _limits_out(limits: accounts.ProfileLimits) -> dict:
    return {
        "always_excluded_tags": sorted(limits.tags),
        "always_excluded_body_areas": sorted(limits.body_areas),
        "always_excluded_exercise_ids": sorted(limits.exercise_ids),
    }


@router.get("", response_model=ProfileOut)
def get_profile(
    db: Session = Depends(get_session), user: User = Depends(require_user)
) -> ProfileOut:
    return _out(user, db.get(Profile, user.id))


@router.put("", response_model=ProfileOut)
def put_profile(
    body: ProfileIn, db: Session = Depends(get_session), user: User = Depends(require_user)
) -> ProfileOut:
    avatar = _decode_avatar(body.photo) if body.photo else None
    known = load_catalog().by_id()
    unknown = [i for i in body.always_excluded_exercise_ids if i not in known]
    if unknown:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"Unknown exercise id(s): {unknown[:5]}"
        )
    row = db.get(Profile, user.id)
    if row is None:
        row = Profile(user_id=user.id)
        db.add(row)
    row.goal, row.level, row.ai, row.avatar = body.goal, body.level, body.ai, avatar
    accounts.store_profile_limits(
        row,
        accounts.ProfileLimits(
            tags=frozenset(body.always_excluded_tags),
            body_areas=frozenset(body.always_excluded_body_areas),
            exercise_ids=frozenset(body.always_excluded_exercise_ids),
        ),
    )
    user.display_name = body.display_name or user.username
    db.commit()
    db.refresh(row)
    db.refresh(user)
    return _out(user, row)
