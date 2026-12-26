"""Unit tests for Sprint 1 Identity services.

Run with: PYTHONPATH=apps/api/src pytest apps/api/tests/unit/test_session_service.py

Tests focus on pure logic that doesn't need a live DB:
- password hash + verify
- token issue + verify
- refresh-token hash
"""

from __future__ import annotations

import uuid

from docintel_api.modules.identity.services import (
    SessionService,
    hash_password,
    verify_password,
)


def test_password_hash_roundtrip() -> None:
    """Hash then verify returns True (argon2id PHC format)."""
    pw = "super-secret-password"
    stored = hash_password(pw)
    # argon2id PHC strings start with ``$argon2id$v=19$m=...,t=...,p=...``.
    assert stored.startswith("$argon2id$")
    assert verify_password(pw, stored) is True


def test_password_verification_rejects_wrong_password() -> None:
    stored = hash_password("correct-password-123")
    assert verify_password("wrong", stored) is False


def test_password_verification_rejects_malformed() -> None:
    assert verify_password("anything", "not-a-valid-format") is False


def test_password_verification_rejects_empty_hash() -> None:
    """An account with no password_hash (OAuth-only) must not authenticate."""
    assert verify_password("anything", None) is False
    assert verify_password("anything", "") is False


def test_password_hash_includes_salt() -> None:
    """Same password hashed twice should produce different hashes (random salt)."""
    a = hash_password("pw-correct-horse-battery-staple")
    b = hash_password("pw-correct-horse-battery-staple")
    assert a != b
    # But both verify.
    assert verify_password("pw-correct-horse-battery-staple", a) is True
    assert verify_password("pw-correct-horse-battery-staple", b) is True


def test_password_rejects_short_passwords() -> None:
    """Sub-minimum-length passwords are refused at hash time."""
    import pytest

    with pytest.raises(ValueError):
        hash_password("short")


def test_session_service_issues_access_token() -> None:
    """Issue + verify a signed access token."""
    svc = SessionService(session=None, access_token_secret="test-secret-key-for-unit-tests")  # type: ignore[arg-type]

    session_id = uuid.uuid7()
    user_id = uuid.uuid7()
    org_id = uuid.uuid7()

    token, expires_in = svc.issue_access_token(
        session_id=session_id, user_id=user_id, org_id=org_id
    )
    assert expires_in > 0
    claims = svc.verify_access_token(token)
    assert claims["session_id"] == str(session_id)
    assert claims["user_id"] == str(user_id)
    assert claims["org_id"] == str(org_id)


def test_session_service_rejects_tampered_token() -> None:
    svc = SessionService(session=None, access_token_secret="secret-A")  # type: ignore[arg-type]
    token, _ = svc.issue_access_token(
        session_id=uuid.uuid7(), user_id=uuid.uuid7(), org_id=uuid.uuid7()
    )

    other_svc = SessionService(session=None, access_token_secret="secret-B")  # type: ignore[arg-type]
    from docintel_api.kernel.errors import Unauthenticated

    try:
        other_svc.verify_access_token(token)
    except Unauthenticated:
        pass
    else:
        raise AssertionError("Expected Unauthenticated on tampered token")


def test_session_service_rejects_malformed_token() -> None:
    svc = SessionService(session=None, access_token_secret="k")  # type: ignore[arg-type]
    from docintel_api.kernel.errors import Unauthenticated

    try:
        svc.verify_access_token("not-a-valid-jwt")
    except Unauthenticated:
        pass
    else:
        raise AssertionError("Expected Unauthenticated on malformed token")


def test_refresh_token_hash_deterministic_per_input() -> None:
    svc = SessionService(session=None, access_token_secret="k")  # type: ignore[arg-type]
    a = svc.hash_refresh_token("abc123")
    b = svc.hash_refresh_token("abc123")
    assert a == b
    assert len(a) == 64  # SHA-256 hex


def test_refresh_token_issue_produces_long_opaque_token() -> None:
    svc = SessionService(session=None, access_token_secret="k")  # type: ignore[arg-type]
    t = svc.issue_refresh_token()
    assert isinstance(t, str)
    assert len(t) > 40


def test_session_service_default_ttl_is_positive() -> None:
    from datetime import UTC, datetime, timedelta

    from docintel_api.modules.identity.services import DEFAULT_SESSION_TTL

    assert DEFAULT_SESSION_TTL > timedelta(minutes=1)
    assert DEFAULT_SESSION_TTL < timedelta(days=1)