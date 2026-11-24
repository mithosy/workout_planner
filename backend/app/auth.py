"""Sign-in with username and password (#72), replacing the single shared secret of brief §3.

A successful login sets an HttpOnly cookie holding an HMAC-signed token with the user id, the
user's session version and an expiry. Every personal endpoint depends on `require_user`, which
re-reads the user on each request: a deactivated account or a bumped session version (password
change) ends the session on the next request. Failed logins are rate limited per address.
"""

import hmac
import secrets
import time
from collections import defaultdict
from hashlib import sha256
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app import accounts
from app.config import Settings, get_settings
from app.db import get_session
from app.models import User

router = APIRouter(prefix="/api/auth", tags=["auth"])

_FAILS: dict[str, list[float]] = defaultdict(list)
_MAX_FAILS, _WINDOW_S = 5, 60.0
TOKEN_VERSION = "v2"


def _sign(secret: str, payload: str) -> str:
    return hmac.new(secret.encode(), payload.encode(), sha256).hexdigest()


def make_token(
    secret: str, user_id: int, session_version: int, ttl_seconds: int, now: float | None = None
) -> str:
    exp = int((now or time.time()) + ttl_seconds)
    payload = f"{TOKEN_VERSION}.{user_id}.{session_version}.{exp}.{secrets.token_hex(8)}"
    return f"{payload}.{_sign(secret, payload)}"


def parse_token(secret: str, token: str | None, now: float | None = None) -> tuple[int, int] | None:
    """(user_id, session_version) for a well-signed, unexpired token; None otherwise."""
    if not token:
        return None
    try:
        version, uid, sver, exp, nonce, sig = token.split(".")
    except ValueError:
        return None
    payload = f"{version}.{uid}.{sver}.{exp}.{nonce}"
    if version != TOKEN_VERSION or not hmac.compare_digest(sig, _sign(secret, payload)):
        return None
    try:
        if int(exp) <= (now or time.time()):
            return None
        return int(uid), int(sver)
    except ValueError:
        return None


def _too_many_failures(ip: str, now: float) -> bool:
    recent = [t for t in _FAILS[ip] if now - t < _WINDOW_S]
    _FAILS[ip] = recent
    return len(recent) >= _MAX_FAILS


def reset_rate_limit() -> None:
    _FAILS.clear()


def current_user(
    request: Request,
    db: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> User | None:
    """The signed-in, active user whose cookie matches their current session version, or None."""
    parsed = parse_token(accounts.signing_key(db), request.cookies.get(settings.cookie_name))
    if parsed is None:
        return None
    user = db.get(User, parsed[0])
    if user is None or not user.is_active or user.session_version != parsed[1]:
        return None
    return user


def require_user(user: User | None = Depends(current_user)) -> User:
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in required")
    if user.must_change_password:
        # a temporary password (admin-created or reset) opens nothing but the change form
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Change your temporary password first")
    return user


def require_admin(user: User = Depends(require_user)) -> User:
    """Admin-only endpoints answer 404 to everyone else: the admin surface is not discoverable."""
    if user.role != "admin":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    return user


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=accounts.USERNAME_MAX)
    password: str = Field(min_length=1, max_length=accounts.PASSWORD_MAX)


class ChangePasswordIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=accounts.PASSWORD_MAX)
    new_password: str = Field(min_length=1, max_length=accounts.PASSWORD_MAX)


class UserOut(BaseModel):
    id: int
    username: str
    display_name: str
    role: Literal["admin", "member"]
    must_change_password: bool


class AuthStatus(BaseModel):
    authenticated: bool
    # False while no account exists (the first admin has not been configured yet)
    configured: bool
    user: UserOut | None = None


def user_out(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        username=user.username,
        display_name=user.display_name,
        role=user.role,  # type: ignore[arg-type]
        must_change_password=user.must_change_password,
    )


def _status(db: Session, user: User | None) -> AuthStatus:
    return AuthStatus(
        authenticated=user is not None,
        configured=accounts.count_users(db) > 0,
        user=user_out(user) if user else None,
    )


def set_session_cookie(response: Response, settings: Settings, db: Session, user: User) -> None:
    ttl = settings.access_token_ttl_days * 86400
    response.set_cookie(
        settings.cookie_name,
        make_token(accounts.signing_key(db), user.id, user.session_version, ttl),
        max_age=ttl,
        httponly=True,
        # one origin for frontend and API (the VPS, deploy/vps) → Lax; two sites (the retired
        # Vercel + Render layout) → None + Secure. AWP_COOKIE_SAMESITE decides, see config.py.
        samesite=settings.effective_cookie_samesite,
        secure=settings.cookie_secure,
        path="/",
    )


@router.get("/status", response_model=AuthStatus)
def auth_status(
    db: Session = Depends(get_session), user: User | None = Depends(current_user)
) -> AuthStatus:
    return _status(db, user)


@router.post("/login", response_model=AuthStatus)
def login(
    body: LoginIn,
    request: Request,
    response: Response,
    db: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> AuthStatus:
    if accounts.count_users(db) == 0:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "No accounts configured: set AWP_ADMIN_USERNAME and AWP_ADMIN_PASSWORD",
        )
    ip = request.client.host if request.client else "unknown"
    now = time.time()
    if _too_many_failures(ip, now):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts; wait a minute")
    user = accounts.authenticate(db, body.username, body.password)
    if user is None:
        _FAILS[ip].append(now)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid username or password")
    if not user.is_active:
        _FAILS[ip].append(now)
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This account has been deactivated")
    accounts.record_login(db, user)
    db.commit()
    set_session_cookie(response, settings, db, user)
    return _status(db, user)


@router.post("/change-password", response_model=AuthStatus)
def change_password(
    body: ChangePasswordIn,
    response: Response,
    db: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    user: User | None = Depends(current_user),
) -> AuthStatus:
    """Replace the caller's password (also the way out of a temporary one). Every other cookie
    dies; this browser gets a fresh one so the user stays signed in."""
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in required")
    if not accounts.verify_password(user.password_hash, body.current_password):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Current password is wrong")
    if body.new_password == body.current_password:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Choose a password you have not used just now"
        )
    try:
        accounts.set_password(db, user, body.new_password)
    except accounts.AccountError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    db.commit()
    set_session_cookie(response, settings, db, user)
    return _status(db, user)


@router.post("/logout", response_model=AuthStatus)
def logout(
    response: Response,
    db: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> AuthStatus:
    response.delete_cookie(settings.cookie_name, path="/")
    return _status(db, None)
