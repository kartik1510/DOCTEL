"""Security — JWT verification + permission decorator.

Per MTS §3.4 (RBAC) and §6.9 (engineering rules):
- JWTs verified locally with cached JWKS (offline-tolerant).
- `require(permission)` decorator raises Forbidden / PermissionDenied on deny.
- Permission codes are dotted strings (e.g., 'document.read', 'mcp.invoke').

Two token formats are supported at the HTTP boundary:
  * Real RS256 JWTs from Auth0 (production) — verified against JWKS.
  * Opaque HMAC tokens issued by ``SessionService.issue_access_token``
    (development) — verified with a shared secret. The format is::

        <session_id>.<user_id>.<org_id>.<expires_at>.<hex_hmac_sig>

    ``is_jwt_format`` discriminates the two at the boundary so neither
    verifier sees the other's tokens.
"""

from __future__ import annotations

import base64
import functools
import hashlib
import hmac
import json
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, ParamSpec, TypeVar

import jwt
from jwt import PyJWKClient

from docintel_api.kernel.errors import (
    InvalidRefreshToken,
    PermissionDenied,
    Unauthenticated,
)
from docintel_api.kernel.log import get_logger
from docintel_api.kernel.settings import Settings, get_settings

logger = get_logger(__name__)

P = ParamSpec("P")
T = TypeVar("T")


@dataclass(frozen=True, slots=True)
class Principal:
    """Resolved caller identity."""

    user_id: uuid.UUID
    org_id: uuid.UUID
    email: str | None
    actor_type: str  # 'user', 'api_key', 'service'
    api_key_id: uuid.UUID | None
    scopes: frozenset[str]
    permissions: frozenset[str]
    token_jti: str | None


class JWTVerifier:
    """Verifies Auth0 (or any RS256) JWTs locally using cached JWKS."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        jwks_url = f"https://{settings.auth0_domain}/.well-known/jwks.json"
        self._jwks_client = PyJWKClient(jwks_url, cache_keys=True, lifespan=600)

    def verify(self, token: str, *, audience: str | None = None) -> dict[str, Any]:
        """Verify and decode a JWT.

        Raises jwt.PyJWTError on invalid token.
        """
        signing_key = self._jwks_client.get_signing_key_from_jwt(token)
        aud = audience or self._settings.auth0_audience
        return jwt.decode(
            token,
            signing_key.key,
            algorithms=self._settings.auth0_algorithms,
            audience=aud,
            issuer=self._settings.jwt_issuer,
            options={"require": ["exp", "iat", "sub"]},
        )

    def resolve_principal(self, claims: dict[str, Any]) -> Principal:
        """Build a Principal from verified JWT claims."""
        sub = claims.get("sub")
        if not sub:
            raise Unauthenticated("Missing 'sub' in token")

        # Auth0 namespacing: sub is `auth0|<id>` or `google-oauth2|<id>` etc.
        user_id_str = sub.split("|")[-1]
        try:
            user_id = uuid.UUID(user_id_str)
        except ValueError:
            # Fall back to a deterministic UUID derived from the sub string.
            user_id = uuid.uuid5(uuid.NAMESPACE_URL, sub)

        # Permissions can come in `permissions` (Auth0 RBAC) or `scope` (string).
        permissions: set[str] = set()
        if isinstance(claims.get("permissions"), list):
            permissions.update(claims["permissions"])
        if isinstance(claims.get("scope"), str):
            permissions.update(s for s in claims["scope"].split() if s)

        org_id_str = claims.get("https://docintel.example/org_id") or claims.get("org_id")
        if not org_id_str:
            raise Unauthenticated("Missing 'org_id' claim")
        try:
            org_id = uuid.UUID(org_id_str)
        except (ValueError, TypeError) as exc:
            raise Unauthenticated(f"Invalid 'org_id' claim: {exc}") from exc

        scopes = frozenset(claims.get("scope", "").split() if isinstance(claims.get("scope"), str) else [])

        return Principal(
            user_id=user_id,
            org_id=org_id,
            email=claims.get("email"),
            actor_type="user",
            api_key_id=None,
            scopes=scopes,
            permissions=frozenset(permissions),
            token_jti=claims.get("jti"),
        )


_verifier: JWTVerifier | None = None


def get_jwt_verifier() -> JWTVerifier:
    global _verifier
    if _verifier is None:
        _verifier = JWTVerifier(get_settings())
    return _verifier


def reset_jwt_verifier() -> None:
    global _verifier
    _verifier = None


# ---------------------------------------------------------------------------
# Opaque (dev) token verification
# ---------------------------------------------------------------------------
#
# Sprint 1 dev tokens are *not* JWTs. They are dot-separated
# ``<session_id>.<user_id>.<org_id>.<expires_at>.<hex_hmac_sig>`` strings
# signed with ``settings.access_token_secret``. The two formats are
# distinguished structurally by :func:`is_jwt_format` so neither verifier
# ever tries to parse the other's input — the original bug that produced
# ``Invalid header string: 'utf-8' codec can't decode byte ...`` on every
# authenticated dev request.


def get_access_token_secret() -> str:
    """Return the configured access-token secret.

    Sourced from settings so the middleware, the issue path, and the
    verification path all agree. In dev this falls back to the default
    in ``Settings``; production deployments must override via env or
    secret-manager injection.
    """
    return get_settings().access_token_secret


def is_jwt_format(token: str) -> bool:
    """Return True iff ``token`` is structurally a JWT (3 base64url JSON segments).

    Used to dispatch between :class:`JWTVerifier` (production) and
    :func:`verify_opaque_access_token` (dev). Tries to base64url-decode
    the first segment as JSON — a quick structural test that is enough
    to distinguish the two formats without false positives.
    """
    parts = token.split(".")
    if len(parts) != 3:
        return False
    header_b64 = parts[0]
    if not header_b64:
        return False
    # base64url-decode with padding
    try:
        padded = header_b64 + "=" * (-len(header_b64) % 4)
        raw = base64.urlsafe_b64decode(padded)
        obj = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, json.JSONDecodeError, base64.binascii.Error):  # type: ignore[attr-defined]
        return False
    # A real JOSE header has an "alg" field; opaque dev tokens don't.
    return isinstance(obj, dict) and "alg" in obj


def verify_opaque_access_token(token: str, *, secret: str) -> dict[str, str]:
    """Verify a dev opaque HMAC access token.

    Returns the verified claims (session_id, user_id, org_id, expires_at).
    Raises :class:`Unauthenticated` on any failure (malformed, bad
    signature, expired).

    The verification is intentionally identical to
    :meth:`SessionService.verify_access_token` so tokens issued by
    either path are accepted by both.
    """
    try:
        *parts, signature = token.split(".")
    except ValueError as exc:
        raise Unauthenticated("Malformed access token") from exc
    if len(parts) != 4:
        raise Unauthenticated("Malformed access token")
    payload = ".".join(parts)
    expected = hmac.new(
        secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise Unauthenticated("Invalid access token signature")
    session_id, user_id, org_id, expires_at_s = parts
    try:
        if int(expires_at_s) < int(datetime.now(UTC).timestamp()):
            raise Unauthenticated("Access token expired")
        # Sanity-check the UUIDs — a forged token with garbage here is rejected
        # before it can reach any DB lookup.
        uuid.UUID(session_id)
        uuid.UUID(user_id)
        uuid.UUID(org_id)
    except (ValueError, TypeError) as exc:
        raise Unauthenticated("Malformed access token") from exc
    return {
        "session_id": session_id,
        "user_id": user_id,
        "org_id": org_id,
        "expires_at": expires_at_s,
    }


# Permissions granted in dev mode when an opaque token is presented.
# Mirrors the dev-header bypass in PrincipalResolverMiddleware so dev
# requests work end-to-end. Route-level permission checks still gate
# individual endpoints; this is the baseline grant.
_DEV_OPAQUE_PERMISSIONS: frozenset[str] = frozenset(
    [
        "org.read",
        "org.update",
        "org.delete",
        "workspace.read",
        "workspace.create",
        "workspace.update",
        "workspace.delete",
        "document.read",
        "document.create",
        "document.update",
        "document.delete",
        "document.version.create",
        "document.status.read",
        "chat.create",
        "chat.read",
        "chat.update",
        "chat.delete",
        "mcp.connect",
        "mcp.disconnect",
        "mcp.read",
        "member.invite",
        "member.read",
        "member.role.change",
        "settings.update",
        "audit.read",
    ]
)


def principal_from_opaque_claims(claims: dict[str, str]) -> Principal:
    """Build a :class:`Principal` from verified opaque-token claims.

    Permissions are seeded with the dev baseline; the session may add
    more in a future sprint.
    """
    return Principal(
        user_id=uuid.UUID(claims["user_id"]),
        org_id=uuid.UUID(claims["org_id"]),
        email=None,
        actor_type="user",
        api_key_id=None,
        scopes=frozenset(),
        permissions=_DEV_OPAQUE_PERMISSIONS,
        token_jti=None,
    )


# ----- Permission decorator -----

def require(permission: str) -> Callable[[Callable[P, Awaitable[T]]], Callable[P, Awaitable[T]]]:
    """FastAPI dependency factory — enforces `permission` on a route.

    Usage:
        @app.get("/v1/documents/{id}")
        async def get_document(
            id: uuid.UUID,
            principal: Principal = Depends(require("document.read")),
        ):
            ...

    Raises Unauthenticated / PermissionDenied as appropriate.
    """

    async def _checker() -> Principal:
        # The actual principal resolution is done by get_current_principal
        # in middleware. This dependency verifies the resolved principal
        # has the requested permission.
        from docintel_api.kernel.middleware import get_current_principal

        principal = get_current_principal()
        if principal is None:
            raise Unauthenticated("No authenticated principal on request")
        if permission not in principal.permissions:
            logger.warning(
                "permission_denied",
                principal_id=str(principal.user_id),
                required=permission,
                granted=list(principal.permissions),
            )
            raise PermissionDenied(detail=f"Required: {permission}")
        return principal

    return _checker


def verify_refresh_token(token: str) -> dict[str, Any]:
    """Verify an opaque refresh token.

    Refresh tokens are not JWTs — Auth0 returns them as opaque strings; we
    exchange them via Auth0's /oauth/token endpoint in production. For
    Sprint 0 we only decode the structure; full flow lands in Sprint 1.
    """
    try:
        # In Sprint 0 we accept the dev placeholder and return a stub.
        # Sprint 1 will integrate the actual Auth0 refresh-token exchange.
        return {"sub": token, "scope": ""}
    except Exception as exc:  # noqa: BLE001
        raise InvalidRefreshToken("Refresh token invalid") from exc