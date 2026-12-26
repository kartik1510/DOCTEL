"""Tests for error model — RFC 7807 mapping."""

from __future__ import annotations

from typing import Any

import pytest


def test_app_error_basic() -> None:
    """AppError exposes http_status, code, title."""
    from docintel_api.kernel.errors import AppError

    err = AppError("boom")
    assert err.http_status == 500
    assert err.code == "internal_error"
    assert err.title == "Internal error"


def test_not_found_error() -> None:
    """NotFound is 404 with the right code."""
    from docintel_api.kernel.errors import NotFound

    err = NotFound("Document missing")
    assert err.http_status == 404
    assert err.code == "not_found"
    assert "Document missing" in err.detail


def test_unauthenticated_error() -> None:
    """Unauthenticated is 401."""
    from docintel_api.kernel.errors import Unauthenticated

    err = Unauthenticated()
    assert err.http_status == 401


def test_permission_denied_error() -> None:
    """PermissionDenied is 403."""
    from docintel_api.kernel.errors import PermissionDenied

    err = PermissionDenied("Missing: document.read")
    assert err.http_status == 403
    assert err.code == "permission_denied"


def test_quota_exceeded_is_retryable() -> None:
    """QuotaExceeded carries retry semantics."""
    from docintel_api.kernel.errors import QuotaExceeded

    err = QuotaExceeded("LLM tokens exhausted")
    assert err.http_status == 429
    assert err.retryable is True
    assert err.retry_after_seconds is not None
    assert err.retry_after_seconds > 0


def test_rate_limited_is_retryable() -> None:
    """RateLimited carries retry semantics."""
    from docintel_api.kernel.errors import RateLimited

    err = RateLimited("Slow down")
    assert err.http_status == 429
    assert err.retryable is True


def test_validation_failed_carries_field_errors() -> None:
    """ValidationFailed supports per-field errors."""
    from docintel_api.kernel.errors import FieldError, ValidationFailed

    err = ValidationFailed(
        "Invalid input",
        errors=[
            FieldError(field="name", code="max_length", message="too long"),
            FieldError(field="email", code="format", message="invalid"),
        ],
    )
    assert len(err.errors) == 2
    assert err.errors[0].field == "name"


def test_problem_serialization() -> None:
    """Problem JSON serializes correctly with exclude_none."""
    from docintel_api.kernel.errors import Problem

    p = Problem(
        type="https://errors.example/foo",
        title="Foo",
        status=400,
        code="foo_error",
        detail=None,
        trace_id="trace-1",
    )
    serialized = p.model_dump(exclude_none=True)
    assert serialized["type"] == "https://errors.example/foo"
    assert serialized["code"] == "foo_error"
    assert serialized["status"] == 400
    assert "detail" not in serialized
    assert serialized["trace_id"] == "trace-1"


def test_ai_service_unavailable_is_retryable() -> None:
    """AIServiceUnavailable is 503 + retryable."""
    from docintel_api.kernel.errors import AIServiceUnavailable

    err = AIServiceUnavailable("Anthropic 503")
    assert err.http_status == 503
    assert err.retryable is True


def test_connector_token_expired() -> None:
    """ConnectorTokenExpired is 409 with connector type URI."""
    from docintel_api.kernel.errors import ConnectorTokenExpired

    err = ConnectorTokenExpired("GitHub")
    assert err.http_status == 409
    assert "connector" in err.type_uri


def test_last_owner_cannot_leave() -> None:
    """LastOwnerCannotLeave is 409."""
    from docintel_api.kernel.errors import LastOwnerCannotLeave

    err = LastOwnerCannotLeave()
    assert err.http_status == 409
    assert err.code == "last_owner_cannot_leave"


def test_to_problem_method() -> None:
    """AppError.to_problem() returns a fully-populated Problem."""
    from docintel_api.kernel.errors import NotFound

    err = NotFound("x")
    p = err.to_problem(trace_id="trace-1", instance="/v1/x")
    assert p.status == 404
    assert p.code == "not_found"
    assert p.trace_id == "trace-1"
    assert p.instance == "/v1/x"


def test_app_error_inherits_exception() -> None:
    """AppError is a proper Exception."""
    from docintel_api.kernel.errors import AppError

    err = AppError("x")
    assert isinstance(err, Exception)
    assert str(err) == "x"