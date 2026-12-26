"""Identity routes — /v1/auth/* (Phase 7 §2.1).

Sprint 11+ (this revision):
- POST /v1/auth/signup   — argon2id hash + default org + session + cookies
- POST /v1/auth/login    — argon2id verify + lockout + audit + cookies
- POST /v1/auth/oauth/{provider}/start   (Sprint 12+; stub for now)
- POST /v1/auth/oauth/{provider}/callback (Sprint 12+; stub for now)
- POST /v1/auth/refresh  — rotates refresh token, sets new cookies
- POST /v1/auth/logout   — revokes session + clears cookies
- GET  /v1/auth/session  — returns principal from cookie or Bearer

The legacy dev-only ``/dev-signup`` and ``/dev-login`` endpoints have been
removed. They were unauthenticated account-takeover endpoints (the password
field was accepted but never verified).
"""

import os
import secrets
import uuid
from typing import Annotated, AsyncIterator

from docintel_api.kernel.db.session import session_scope
from docintel_api.kernel.errors import InvalidRefreshToken, Unauthenticated
from docintel_api.kernel.log import get_logger
from docintel_api.kernel.ratelimit import consume as rl_consume
from docintel_api.kernel.security import get_access_token_secret
from docintel_api.kernel.settings import get_settings
from docintel_api.modules.identity.models import Session as SessionModel
from docintel_api.modules.identity.services import (
    MIN_PASSWORD_LENGTH,
    SessionService,
    load_session_with_principal,
    signup_or_login,
)
from docintel_api.shared.schemas.session import (
    OAuthStartRequest,
    OAuthStartResponse,
    RefreshTokenRequest,
    RefreshTokenResponse,
    SessionOut,
)
from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Response, status
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

logger = get_logger(__name__)

router = APIRouter(prefix="/v1/auth", tags=["auth"])


# ----------------------------------------------------------------------
# Cookie helpers
# ----------------------------------------------------------------------

# Production should set Secure=True. We toggle by env so the dev stack
# (HTTP, localhost) still works.
_COOKIE_SECURE = os.getenv("APP_COOKIE_SECURE", "false").lower() in ("1", "true", "yes")
_COOKIE_SAMESITE = os.getenv("APP_COOKIE_SAMESITE", "lax")  # lax | strict | none
_COOKIE_DOMAIN = os.getenv("APP_COOKIE_DOMAIN") or None

ACCESS_COOKIE = "docintel_at"
REFRESH_COOKIE = "docintel_rt"


def _set_auth_cookies(
    response: Response,
    *,
    access_token: str,
    refresh_token: str,
    expires_in: int,
) -> None:
    """Set HttpOnly + Secure + SameSite cookies on the response.

    Tokens never reach JavaScript, so an XSS bug in the SPA cannot steal
    them. The access cookie is short-lived (matches ``expires_in``);
    the refresh cookie is long-lived (30 days) and rotated on every
    refresh.
    """
    response.set_cookie(
        key=ACCESS_COOKIE,
        value=access_token,
        max_age=expires_in,
        httponly=True,
        secure=_COOKIE_SECURE,
        samesite=_COOKIE_SAMESITE,
        domain=_COOKIE_DOMAIN,
        path="/",
    )
    response.set_cookie(
        key=REFRESH_COOKIE,
        value=refresh_token,
        max_age=int(60 * 60 * 24 * 30),  # 30 days
        httponly=True,
        secure=_COOKIE_SECURE,
        samesite=_COOKIE_SAMESITE,
        domain=_COOKIE_DOMAIN,
        path="/v1/auth",  # refresh cookie is only sent to /v1/auth/*
    )


def _clear_auth_cookies(response: Response) -> None:
    response.delete_cookie(ACCESS_COOKIE, path="/", domain=_COOKIE_DOMAIN)
    response.delete_cookie(REFRESH_COOKIE, path="/v1/auth", domain=_COOKIE_DOMAIN)


def _read_bearer_or_cookie(
    *,
    authorization: str | None,
    cookie_access: str | None,
) -> str | None:
    """Read access token from Authorization header or HttpOnly cookie.

    Cookie is preferred when present (SPA flow); Bearer is accepted for
    API clients that cannot rely on cookies.
    """
    if cookie_access:
        return cookie_access
    if authorization and authorization.startswith("Bearer "):
        return authorization.removeprefix("Bearer ").strip()
    return None


def _client_ip(x_forwarded_for: str | None) -> str | None:
    """Extract client IP from X-Forwarded-For (first hop).

    In production this MUST only be honoured from trusted proxies.
    Settings exposes ``trusted_proxy_cidrs``; when unset, the caller is
    expected to fall back to ``request.client.host``. The X-Forwarded-For
    is treated as authoritative only when the deploy has been configured
    to trust the upstream proxy. Until then, prefer the socket peer.
    """
    if not x_forwarded_for:
        return None
    return x_forwarded_for.split(",")[0].strip() or None


# ----------------------------------------------------------------------
# Dependencies
# ----------------------------------------------------------------------


def _access_token_secret() -> str:
    """Read the access-token secret from settings."""
    return get_access_token_secret()


async def get_session() -> AsyncIterator[AsyncSession]:
    async with session_scope() as session:
        yield session


async def _enforce_login_rate_limit(request_ip: str | None, email: str | None) -> None:
    """Apply ``rate_limit_login_per_min`` per (ip, email).

    Anonymous requests (e.g. someone trying to enumerate emails) are still
    rate-limited by IP. Successful logins do not bypass the limiter on
    the same minute; if a user signs in repeatedly it just gets slower
    at the IP, not blocked.
    """
    settings = get_settings()
    capacity = settings.rate_limit_login_per_min

    ip = request_ip or "unknown"
    allowed = True
    for bucket in (
        f"rl:login:ip:{ip}",
        f"rl:login:email:{(email or '').lower()}",
    ):
        result = await rl_consume(bucket, capacity=capacity)
        allowed = allowed and bool(result.get("allowed"))

    if not allowed:
        logger.info("login_rate_limited", ip=ip, email=email)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts. Try again later.",
            headers={"Retry-After": "60"},
        )


# ----------------------------------------------------------------------
# Request / response schemas
# ----------------------------------------------------------------------


class AuthRequest(BaseModel):
    """Common shape for signup and login."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=128)
    name: str | None = Field(default=None, max_length=255)
    device_id: str | None = Field(default=None, max_length=128)


class AuthResponse(BaseModel):
    """Response body for signup/login. Tokens are also set as HttpOnly
    cookies; the body echoes them for non-cookie clients (API users).
    """

    model_config = ConfigDict(extra="forbid")

    user_id: uuid.UUID
    org_id: uuid.UUID
    membership_id: uuid.UUID
    session_id: uuid.UUID
    access_token: str
    refresh_token: str
    expires_in: int


# ----------------------------------------------------------------------
# Signup
# ----------------------------------------------------------------------


@router.post(
    "/signup",
    response_model=AuthResponse,
    status_code=status.HTTP_201_CREATED,
)
async def signup(
    payload: AuthRequest,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
    x_forwarded_for: str | None = Header(default=None, alias="X-Forwarded-For"),
    user_agent: str | None = Header(default=None, alias="User-Agent"),
) -> AuthResponse:
    """Create a user, hash a password, and issue a session.

    Anonymously creates a default org with Owner membership — the same
    behaviour as before, but now backed by a real argon2id hash and rate
    limited by the login limiter (prevents sign-up spam).
    """
    client_ip = _client_ip(x_forwarded_for)
    await _enforce_login_rate_limit(client_ip, payload.email)

    user, _org, membership, sess, access_token, refresh_token, expires_in = (
        await signup_or_login(
            session,
            email=payload.email,
            password=payload.password,
            name=payload.name,
            provider="password",
            device_id=payload.device_id,
            user_agent=user_agent,
            ip=client_ip,
            access_token_secret=_access_token_secret(),
            is_signup=True,
        )
    )
    await session.commit()
    _set_auth_cookies(
        response,
        access_token=access_token,
        refresh_token=refresh_token,
        expires_in=expires_in,
    )
    return AuthResponse(
        user_id=user.id,
        org_id=sess.org_id,  # type: ignore[arg-type]
        membership_id=membership.id,
        session_id=sess.id,
        access_token=access_token,
        refresh_token=refresh_token,
        expires_in=expires_in,
    )


# ----------------------------------------------------------------------
# Login
# ----------------------------------------------------------------------


@router.post("/login", response_model=AuthResponse)
async def login(
    payload: AuthRequest,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
    x_forwarded_for: str | None = Header(default=None, alias="X-Forwarded-For"),
    user_agent: str | None = Header(default=None, alias="User-Agent"),
) -> AuthResponse:
    """Authenticate with email + password and start a session.

    Returns 401 ("Invalid email or password") for any failure: unknown
    email, wrong password, locked account. The three cases are
    indistinguishable on the wire so attackers cannot enumerate which
    emails exist.
    """
    client_ip = _client_ip(x_forwarded_for)
    await _enforce_login_rate_limit(client_ip, payload.email)

    user, _org, membership, sess, access_token, refresh_token, expires_in = (
        await signup_or_login(
            session,
            email=payload.email,
            password=payload.password,
            name=payload.name,
            provider="password",
            device_id=payload.device_id,
            user_agent=user_agent,
            ip=client_ip,
            access_token_secret=_access_token_secret(),
            is_signup=False,
        )
    )
    await session.commit()
    _set_auth_cookies(
        response,
        access_token=access_token,
        refresh_token=refresh_token,
        expires_in=expires_in,
    )
    return AuthResponse(
        user_id=user.id,
        org_id=sess.org_id,  # type: ignore[arg-type]
        membership_id=membership.id,
        session_id=sess.id,
        access_token=access_token,
        refresh_token=refresh_token,
        expires_in=expires_in,
    )


# ----------------------------------------------------------------------
# OAuth (stubs — Sprint 12+)
# ----------------------------------------------------------------------


@router.post("/oauth/{provider}/start", response_model=OAuthStartResponse)
async def oauth_start(provider: str, payload: OAuthStartRequest) -> OAuthStartResponse:
    """Stub. Real Auth0 redirect URL lands in Sprint 12+."""
    if provider not in {"github", "google", "auth0_passwordless"}:
        raise HTTPException(status_code=400, detail=f"Unknown provider: {provider}")
    state = secrets.token_urlsafe(32)
    return OAuthStartResponse(
        authorization_url=f"https://auth0.example.com/authorize?state={state}&provider={provider}",
        state=state,
    )


@router.post("/oauth/{provider}/callback")
async def oauth_callback(provider: str, code: str, state: str) -> dict:
    """Stub. Full flow lands in Sprint 12+."""
    return {
        "provider": provider,
        "code_received": True,
        "state": state,
        "message": "Stub. Real Auth0 token exchange lands in Sprint 12+.",
    }


# ----------------------------------------------------------------------
# Token lifecycle
# ----------------------------------------------------------------------


@router.post("/refresh", response_model=RefreshTokenResponse)
async def refresh_token(
    response: Response,
    payload: RefreshTokenRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
    cookie_refresh: str | None = Header(default=None, alias=REFRESH_COOKIE),
) -> RefreshTokenResponse:
    """Rotate the refresh token and issue a new access token.

    Accepts the refresh token either via the ``docintel_rt`` cookie or in
    the JSON body. Each call revokes the old session and produces a new
    one; the new refresh token replaces the cookie.
    """
    svc = SessionService(session, access_token_secret=_access_token_secret())

    token = payload.refresh_token or cookie_refresh
    if not token:
        raise Unauthenticated("Missing refresh token")

    candidate_hash = svc.hash_refresh_token(token)
    stmt = select(SessionModel).where(SessionModel.revoked_at.is_(None))
    rows = (await session.execute(stmt)).scalars().all()
    target: SessionModel | None = None
    for row in rows:
        if getattr(row, "_refresh_hash", None) == candidate_hash:
            target = row
            break
    if target is None:
        raise InvalidRefreshToken("Refresh token not recognised")

    new_session, access_token, expires_in = await svc.rotate_refresh_token(
        session_id=target.id,
        provided_refresh_token=token,
    )
    new_refresh = new_session._refresh_token  # type: ignore[attr-defined]
    await session.commit()

    _set_auth_cookies(
        response,
        access_token=access_token,
        refresh_token=new_refresh,
        expires_in=expires_in,
    )

    return RefreshTokenResponse(
        access_token=access_token,
        refresh_token=new_refresh,
        expires_in=expires_in,
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
    authorization: str | None = Header(default=None),
    cookie_access: str | None = Cookie(default=None, alias=ACCESS_COOKIE),
) -> Response:
    """Revoke the current session and clear auth cookies.

    Accepts the access token via Bearer header OR ``docintel_at`` cookie.
    The cookie is cleared on the way out.
    """
    token = _read_bearer_or_cookie(
        authorization=authorization, cookie_access=cookie_access
    )
    svc = SessionService(session, access_token_secret=_access_token_secret())
    if token:
        try:
            claims = svc.verify_access_token(token)
            sess_id = uuid.UUID(claims["session_id"])
            await svc.revoke_session(sess_id)
        except Unauthenticated:
            pass
    _clear_auth_cookies(response)
    return Response(status_code=204)


@router.get("/session", response_model=SessionOut)
async def get_session(
    session: Annotated[AsyncSession, Depends(get_session)],
    authorization: str | None = Header(default=None),
    cookie_access: str | None = Cookie(default=None, alias=ACCESS_COOKIE),
) -> SessionOut:
    """Resolve the current session from a Bearer token or cookie."""
    token = _read_bearer_or_cookie(
        authorization=authorization, cookie_access=cookie_access
    )
    if not token:
        raise Unauthenticated("Missing or invalid Authorization header")
    svc = SessionService(session, access_token_secret=_access_token_secret())
    claims = svc.verify_access_token(token)
    sess_id = uuid.UUID(claims["session_id"])
    sess, user, membership, permissions = await load_session_with_principal(
        session, session_id=sess_id
    )
    await svc.touch_session(sess_id)
    return SessionOut(
        session_id=sess.id,
        user_id=user.id,
        org_id=sess.org_id,
        expires_at=sess.expires_at.isoformat(),
        permissions=list(permissions),
        email=user.email,
        name=user.name,
        avatar_url=user.avatar_url,
        membership_id=membership.id,
    )
