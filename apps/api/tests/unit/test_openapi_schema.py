"""Tests for the API contract — OpenAPI schema export.

Per MTS §7.3 / Phase 7 §7: the OpenAPI spec is the contract source.
"""

from __future__ import annotations

import os
from typing import Any


def _env_setup() -> None:
    """Set minimal env for app construction."""
    os.environ.setdefault("APP_ENV", "test")
    os.environ.setdefault("APP_DB_URL", "postgresql+asyncpg://docintel:docintel@localhost:5432/docintel_test")
    os.environ.setdefault("APP_DB_URL_SYNC", "postgresql+psycopg://docintel:docintel@localhost:5432/docintel_test")
    os.environ.setdefault("APP_REDIS_URL", "redis://localhost:6379/1")
    os.environ.setdefault("APP_CELERY_BROKER_URL", "redis://localhost:6379/1")
    os.environ.setdefault(
        "APP_CELERY_RESULT_BACKEND",
        "postgresql+psycopg://docintel:docintel@localhost:5432/docintel_test",
    )
    os.environ.setdefault("APP_AUTH0_DOMAIN", "test.auth0.com")
    os.environ.setdefault("APP_AUTH0_CLIENT_ID", "test-client")
    os.environ.setdefault("APP_AUTH0_CLIENT_SECRET", "test-secret")
    os.environ.setdefault("APP_AUTH0_AUDIENCE", "https://api.test.docintel")
    os.environ.setdefault("APP_JWT_ISSUER", "https://test.auth0.com/")
    os.environ.setdefault("APP_JWT_AUDIENCE", "https://api.test.docintel")
    os.environ.setdefault("APP_S3_ACCESS_KEY", "test")
    os.environ.setdefault("APP_S3_SECRET_KEY", "test-secret")
    os.environ.setdefault("APP_ANTHROPIC_API_KEY", "test-key")
    os.environ.setdefault("APP_OPENAI_API_KEY", "test-key")


def test_openapi_generates_without_recursion() -> None:
    """OpenAPI generation must not hit a RecursionError (regression for Sprint 0→1)."""
    _env_setup()
    from docintel_api.main import create_app

    app = create_app()
    schema = app.openapi()
    assert "paths" in schema
    assert "components" in schema
    assert schema["info"]["title"] == "DocIntel API"


def test_openapi_contains_sprint1_paths() -> None:
    _env_setup()
    from docintel_api.main import create_app

    app = create_app()
    schema = app.openapi()
    paths = set(schema["paths"].keys())
    # Required Sprint 1 paths (Phase 7 §2.2-2.3).
    expected_paths = {
        "/v1/auth/signup",
        "/v1/auth/login",
        "/v1/auth/oauth/{provider}/start",
        "/v1/auth/oauth/{provider}/callback",
        "/v1/auth/refresh",
        "/v1/auth/logout",
        "/v1/auth/session",
        "/v1/orgs",
        "/v1/orgs/{org_id}",
        "/v1/orgs/{org_id}/members",
        "/v1/invitations/accept",
        "/v1/audit/log",
        "/v1/audit/integrity",
        # Plus health / readyz
        "/healthz",
        "/readyz",
        # Sprint 2 paths (Phase 7 §2.3 + §2.1):
        "/v1/uploads/presign",
        "/v1/documents",
        "/v1/documents/{document_id}",
        "/v1/documents/{document_id}/versions",
        "/v1/documents/{document_id}/status",
    }
    missing = expected_paths - paths
    assert not missing, f"Missing paths in OpenAPI: {missing}"


def test_openapi_includes_typical_response_schemas() -> None:
    """Verify the OpenAPI registry has request/response shape generators."""
    _env_setup()
    from docintel_api.main import create_app

    app = create_app()
    schema = app.openapi()
    schemas = list(schema["components"]["schemas"].keys())
    # OrganizationOut is a common response type across multiple endpoints.
    assert any("Organization" in s for s in schemas), (
        f"No organization schemas in components: {schemas[:5]}"
    )


def test_openapi_includes_session_out_schema() -> None:
    _env_setup()
    from docintel_api.main import create_app

    app = create_app()
    schema = app.openapi()
    schemas = schema["components"]["schemas"]
    # The schema generated from SessionOut should appear.
    has_session = any(
        s for s in schemas.values()
        if "session_id" in s.get("properties", {})
        and "expires_at" in s.get("properties", {})
    )
    assert has_session, "SessionOut shape missing from schemas"