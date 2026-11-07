"""Minimal single-user access gate (brief §3).

One shared secret from the environment; a successful login sets an HttpOnly cookie holding an
HMAC-signed expiry token. Write endpoints (and later, personal history) depend on
`require_access`. There are no accounts, roles or registration.
"""

import hmac
import secrets
import time
from collections import defaultdict
from hashlib import sha256

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field

from app.config import Settings, get_settings

router = APIRouter(prefix="/api/auth", tags=["auth"])

_FAILS: dict[str, list[float]] = defaultdict(list)
_MAX_FAILS, _WINDOW_S = 5, 60.0


def _sign(secret: str, payload: str) -> str:
    return hmac.new(secret.encode(), payload.encode(), sha256).hexdigest()


def make_token(secret: str, ttl_seconds: int, now: float | None = None) -> str:
    exp = int((now or time.time()) + ttl_seconds)
    payload = f"v1.{exp}.{secrets.token_hex(8)}"
    return f"{payload}.{_sign(secret, payload)}"


def verify_token(secret: str, token: str | None, now: float | None = None) -> bool:
    if not token:
        return False
    try:
        version, exp, nonce, sig = token.split(".")
    except ValueError:
        return False
    payload = f"{version}.{exp}.{nonce}"
    if version != "v1" or not hmac.compare_digest(sig, _sign(secret, payload)):
        return False
    return int(exp) > (now or time.time())


def _too_many_failures(ip: str, now: float) -> bool:
    recent = [t for t in _FAILS[ip] if now - t < _WINDOW_S]
    _FAILS[ip] = recent
    return len(recent) >= _MAX_FAILS


def reset_rate_limit() -> None:
    _FAILS.clear()


def has_access(request: Request, settings: Settings) -> bool:
    """True when the caller may read personal data: gate disabled, or a valid cookie."""
    if not settings.gate_enabled:
        return True
    if not settings.access_secret:
        return False
    return verify_token(settings.access_secret, request.cookies.get(settings.cookie_name))


def require_access(request: Request, settings: Settings = Depends(get_settings)) -> None:
    if not settings.gate_enabled:
        return
    if not settings.access_secret:  # production without a secret: fail closed
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Access gate not configured")
    if not verify_token(settings.access_secret, request.cookies.get(settings.cookie_name)):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in required")


class LoginIn(BaseModel):
    secret: str = Field(min_length=1, max_length=256)


class AuthStatus(BaseModel):
    gate_enabled: bool
    authenticated: bool


@router.get("/status", response_model=AuthStatus)
def auth_status(request: Request, settings: Settings = Depends(get_settings)) -> AuthStatus:
    if not settings.gate_enabled:
        return AuthStatus(gate_enabled=False, authenticated=True)
    ok = bool(settings.access_secret) and verify_token(
        settings.access_secret or "", request.cookies.get(settings.cookie_name)
    )
    return AuthStatus(gate_enabled=True, authenticated=ok)


@router.post("/login", response_model=AuthStatus)
def login(
    body: LoginIn, request: Request, response: Response, settings: Settings = Depends(get_settings)
) -> AuthStatus:
    if not settings.gate_enabled:
        return AuthStatus(gate_enabled=False, authenticated=True)
    if not settings.access_secret:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Access gate not configured")
    ip = request.client.host if request.client else "unknown"
    now = time.time()
    if _too_many_failures(ip, now):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts; wait a minute")
    if not hmac.compare_digest(body.secret.encode(), settings.access_secret.encode()):
        _FAILS[ip].append(now)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid secret")
    ttl = settings.access_token_ttl_days * 86400
    response.set_cookie(
        settings.cookie_name,
        make_token(settings.access_secret, ttl),
        max_age=ttl,
        httponly=True,
        # production serves the frontend from another site (Vercel) than the API (Render), so the
        # cookie must be SameSite=None + Secure there; locally both are "localhost" → Lax
        samesite="none" if settings.is_production else "lax",
        secure=settings.is_production,
        path="/",
    )
    return AuthStatus(gate_enabled=True, authenticated=True)


@router.post("/logout", response_model=AuthStatus)
def logout(response: Response, settings: Settings = Depends(get_settings)) -> AuthStatus:
    response.delete_cookie(settings.cookie_name, path="/")
    return AuthStatus(gate_enabled=settings.gate_enabled, authenticated=not settings.gate_enabled)
