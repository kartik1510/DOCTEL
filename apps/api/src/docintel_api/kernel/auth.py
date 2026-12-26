"""Authentication / principal-resolution helpers.

This module exposes a small set of FastAPI dependency-injection helpers used
across the bounded contexts. The heavy lifting happens in
:class:`docintel_api.kernel.middleware.PrincipalResolverMiddleware`, which
populates ``request.state.principal`` for every authenticated request. The
helpers here simply expose that state (or raise ``HTTPException(401)`` when
the request is anonymous).
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any, AsyncIterator

from fastapi import Cookie, Depends, Header, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.kernel.db.session import session_scope
from docintel_api.kernel.db.tenant import TenantContext, _tenant_context_var
from docintel_api.kernel.errors import Unauthenticated
from docintel_api.kernel.security import get_access_token_secret
from docintel_api.modules.identity.services import (
    SessionService,
    load_session_with_principal,
)
from docintel_api.shared.schemas.auth import SessionPrincipal


ACCESS_COOKIE = "docintel_at"


def _principal_to_dict(principal: Any) -> dict[str, Any]:
    """Serialize a Principal-like object to the legacy ``{id, type, scopes}``
    dict that older routes (e.g. ``/googledrive/oauth/url``) depend on.

    The :class:`docintel_api.kernel.security.Principal` dataclass uses
    ``user_id``/``org_id``/``actor_type``; the older route helper keyspace
    is ``id`` (alias for ``user_id``), ``org_id``, ``type``, ``scopes``,
    and ``permissions``. We map both so callers can pick the name they
    need.
    """
    if isinstance(principal, dict):
        return principal
    if hasattr(principal, "to_dict"):
        return principal.to_dict()
    return {
        "id": str(getattr(principal, "user_id", "")) or None,
        "user_id": str(getattr(principal, "user_id", "")) or None,
        "org_id": str(getattr(principal, "org_id", "")) or None,
        "email": getattr(principal, "email", None),
        "type": getattr(principal, "actor_type", "user"),
        "actor_type": getattr(principal, "actor_type", "user"),
        "scopes": list(getattr(principal, "scopes", frozenset())),
        "permissions": list(getattr(principal, "permissions", frozenset())),
    }


async def get_current_user(request: Request) -> dict[str, Any]:
    """FastAPI dependency returning the authenticated principal as a dict.

    Falls back to an anonymous principal if the middleware has not run
    (e.g. during local development with no auth enabled). Callers that need
    a strictly authenticated principal should pair this with their own
    permission check or use ``require_session`` from the relevant module.
    """
    principal = getattr(request.state, "principal", None)
    if principal is None:
        # Anonymous principal — matches the platform's guest-mode.
        return {"id": None, "user_id": None, "org_id": None, "type": "anonymous", "scopes": []}
    return _principal_to_dict(principal)


async def require_authenticated(request: Request) -> dict[str, Any]:
    """Like :func:`get_current_user` but raises 401 for anonymous calls."""
    user = await get_current_user(request)
    if user.get("type") == "anonymous" or not user.get("id"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )
    return user


async def get_session_dep() -> AsyncIterator[AsyncSession]:
    """Shared async session dependency."""
    async with session_scope() as session:
        yield session


async def resolve_session_principal(
    session: Annotated[AsyncSession, Depends(get_session_dep)],
    authorization: str | None = Header(default=None),
    cookie_access: str | None = Cookie(default=None, alias=ACCESS_COOKIE),
) -> SessionPrincipal:
    """Resolve the current session from a Bearer header OR HttpOnly cookie.

    Bearer tokens are used by API clients / mobile. The HttpOnly cookie is
    set by ``/v1/auth/login`` for the SPA flow — the SPA doesn't need to
    ship the bearer explicitly, so falling back to the cookie lets the
    session persist across page loads without forcing the client to read
    the access_token from the JSON body.

    Returns a ``SessionPrincipal`` carrying ``user_id``, ``org_id``, and
    ``permissions`` and installs a ``TenantContext`` for downstream queries.
    """
    if cookie_access:
        token = cookie_access
    elif authorization and authorization.startswith("Bearer "):
        token = authorization.removeprefix("Bearer ").strip()
    else:
        raise Unauthenticated("Missing or invalid Authorization header")

    svc = SessionService(session, access_token_secret=get_access_token_secret())
    claims = svc.verify_access_token(token)
    sess_id = uuid.UUID(claims["session_id"])
    sess, user, membership, permissions = await load_session_with_principal(
        session, session_id=sess_id
    )
    if sess.org_id is None:
        raise Unauthenticated("Session has no active org")

    _tenant_context_var.set(
        TenantContext(org_id=sess.org_id, user_id=user.id, actor_type="user")
    )
    return SessionPrincipal(
        user_id=user.id,
        org_id=sess.org_id,
        permissions=frozenset(permissions),
    )


require_session = resolve_session_principal  # backwards-compatible alias
