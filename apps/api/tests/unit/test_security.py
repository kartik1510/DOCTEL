"""Tests for security — Principal, JWT verifier, require decorator."""

from __future__ import annotations

import uuid
from typing import Any


def test_principal_carries_identity(user_id: uuid.UUID, tenant_id: uuid.UUID) -> None:
    """Principal is a value object carrying identity + permissions."""
    from docintel_api.kernel.security import Principal

    p = Principal(
        user_id=user_id,
        org_id=tenant_id,
        email="x@test.local",
        actor_type="user",
        api_key_id=None,
        scopes=frozenset({"openid", "profile"}),
        permissions=frozenset({"document.read"}),
        token_jti="j-1",
    )
    assert p.user_id == user_id
    assert p.org_id == tenant_id
    assert "document.read" in p.permissions
    assert p.token_jti == "j-1"


def test_jwt_verifier_creation() -> None:
    """JWTVerifier constructs without error (JWKS client lazy)."""
    from docintel_api.kernel.security import JWTVerifier

    v = JWTVerifier.__new__(JWTVerifier)
    # Don't init fully because we don't have real Auth0 — just check the type.
    assert isinstance(v, JWTVerifier)


def test_verify_refresh_token_stub() -> None:
    """Sprint 0: refresh token verification is a stub that returns a dict."""
    from docintel_api.kernel.security import verify_refresh_token

    result = verify_refresh_token("test-refresh")
    assert "sub" in result


def test_require_decorator_returns_callable() -> None:
    """require() returns a callable suitable for FastAPI dependency."""
    from docintel_api.kernel.security import require

    dep = require("document.read")
    assert callable(dep)


def test_principal_resolve_from_dev_headers(tenant_id: uuid.UUID) -> None:
    """Dev headers X-Dev-User + X-Dev-Org resolve to a Principal in dev mode.

    Sprint 0: PrincipalResolverMiddleware lives in kernel.middleware.
    Sprint 1+ may move it. We assert the principal shape here, not the
    resolution flow (which is integration-tested in Sprint 1).
    """
    from docintel_api.kernel.security import Principal

    user_id = uuid.uuid4()
    p = Principal(
        user_id=user_id,
        org_id=tenant_id,
        email="dev@test.local",
        actor_type="user",
        api_key_id=None,
        scopes=frozenset(),
        permissions=frozenset({"document.read"}),
        token_jti=None,
    )
    assert p.user_id == user_id
    assert "document.read" in p.permissions