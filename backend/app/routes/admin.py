"""User management for the admin role (#72, PR 2). Everyone else gets 404 on the whole router.

    GET   /api/admin/users                      — every account, with role, active flag, last login
    POST  /api/admin/users                      — create one; the temporary password is returned
                                                  once and must be changed at the first sign-in
    PATCH /api/admin/users/{id}                 — activate / deactivate, promote / demote
    POST  /api/admin/users/{id}/reset-password  — a new temporary password, returned once

No self-signup, no email: the admin hands the temporary password over out of band. The admin
cannot deactivate or demote themselves, so there is always one admin who can sign in.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import accounts
from app.auth import require_admin
from app.db import get_session
from app.models import User

router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_admin)])


class AdminUserOut(BaseModel):
    id: int
    username: str
    display_name: str
    role: Literal["admin", "member"]
    is_active: bool
    must_change_password: bool
    created_at: datetime
    last_login_at: datetime | None


class CreateUserIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=accounts.USERNAME_MAX)
    display_name: str | None = Field(default=None, max_length=accounts.DISPLAY_NAME_MAX)
    role: Literal["admin", "member"] = "member"


class CreatedUserOut(BaseModel):
    user: AdminUserOut
    temporary_password: str  # shown once; never stored or logged


class UpdateUserIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_active: bool | None = None
    role: Literal["admin", "member"] | None = None


class ResetPasswordOut(BaseModel):
    user: AdminUserOut
    temporary_password: str


def _out(user: User) -> AdminUserOut:
    return AdminUserOut(
        id=user.id,
        username=user.username,
        display_name=user.display_name,
        role=user.role,  # type: ignore[arg-type]
        is_active=user.is_active,
        must_change_password=user.must_change_password,
        created_at=user.created_at,
        last_login_at=user.last_login_at,
    )


def _user(db: Session, user_id: int) -> User:
    row = db.get(User, user_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    return row


@router.get("/users", response_model=list[AdminUserOut])
def list_users(db: Session = Depends(get_session)) -> list[AdminUserOut]:
    return [_out(u) for u in db.scalars(select(User).order_by(User.id))]


@router.post("/users", response_model=CreatedUserOut, status_code=201)
def create_user(body: CreateUserIn, db: Session = Depends(get_session)) -> CreatedUserOut:
    temporary = accounts.temporary_password()
    try:
        user = accounts.create_user(
            db,
            body.username,
            temporary,
            display_name=body.display_name,
            role=body.role,
            must_change_password=True,
        )
    except accounts.AccountError as exc:
        code = (
            status.HTTP_409_CONFLICT
            if "exists" in str(exc)
            else status.HTTP_422_UNPROCESSABLE_CONTENT
        )
        raise HTTPException(code, str(exc)) from exc
    db.commit()
    db.refresh(user)
    return CreatedUserOut(user=_out(user), temporary_password=temporary)


@router.patch("/users/{user_id}", response_model=AdminUserOut)
def update_user(
    user_id: int,
    body: UpdateUserIn,
    db: Session = Depends(get_session),
    me: User = Depends(require_admin),
) -> AdminUserOut:
    user = _user(db, user_id)
    if user.id == me.id and (body.is_active is False or body.role == "member"):
        raise HTTPException(
            status.HTTP_409_CONFLICT, "You cannot deactivate or demote your own account"
        )
    if body.is_active is not None and body.is_active != user.is_active:
        user.is_active = body.is_active
        if not body.is_active:
            user.session_version += 1  # belt and braces: the active check already ends cookies
    if body.role is not None:
        user.role = body.role
    db.commit()
    db.refresh(user)
    return _out(user)


@router.post("/users/{user_id}/reset-password", response_model=ResetPasswordOut)
def reset_password(user_id: int, db: Session = Depends(get_session)) -> ResetPasswordOut:
    user = _user(db, user_id)
    temporary = accounts.temporary_password()
    accounts.set_password(db, user, temporary, temporary=True)  # signs them out everywhere
    db.commit()
    db.refresh(user)
    return ResetPasswordOut(user=_out(user), temporary_password=temporary)
