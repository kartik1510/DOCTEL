"""Unit tests — Sprint 2 OpenAPI schema additions.

Verifies the documents + ingest routes register cleanly + the OpenAPI
registry includes the request/response schemas Sprint 2 introduces.
"""

from __future__ import annotations

import os
from typing import Any


def _env_setup() -> None:
    """Minimal env so the app constructs without a live broker."""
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


def test_sprint2_paths_registered() -> None:
    _env_setup()
    from docintel_api.main import create_app

    app = create_app()
    paths = app.openapi()["paths"]
    expected = {
        "/v1/uploads/presign",
        "/v1/uploads/{document_id}/complete",
        "/v1/documents",
        "/v1/documents/{document_id}",
        "/v1/documents/{document_id}/restore",
        "/v1/documents/{document_id}/versions",
        "/v1/documents/{document_id}/versions/{version_id}",
        "/v1/documents/{document_id}/status",
    }
    missing = expected - paths.keys()
    assert not missing, f"Missing Sprint 2 paths: {missing}"


def test_sprint2_schemas_present() -> None:
    _env_setup()
    from docintel_api.main import create_app

    app = create_app()
    schemas = app.openapi()["components"]["schemas"]
    expected = {
        "DocumentOut",
        "DocumentUpdate",
        "DocumentListResponse",
        "DocumentStatusOut",
        "DocumentStatusEventOut",
        "DocumentVersionOut",
        "NewVersionRequest",
        "NewVersionResponse",
        "UploadPresignRequest",
        "UploadPresignResponse",
        "UploadCompleteRequest",
        "UploadCompleteResponse",
    }
    missing = expected - schemas.keys()
    assert not missing, f"Missing Sprint 2 schemas: {missing}"


def test_sprint2_status_endpoint_returns_correct_response_model() -> None:
    """GET /v1/documents/{id}/status declares DocumentStatusOut."""
    _env_setup()
    from docintel_api.main import create_app

    app = create_app()
    schema = app.openapi()
    op = schema["paths"]["/v1/documents/{document_id}/status"]["get"]
    ref = op["responses"]["200"]["content"]["application/json"]["schema"]["$ref"]
    assert ref.endswith("/DocumentStatusOut")


def test_sprint2_presign_request_validation() -> None:
    """The presign request schema enforces size_bytes max."""
    _env_setup()
    from docintel_api.main import create_app

    app = create_app()
    schemas = app.openapi()["components"]["schemas"]
    presign = schemas["UploadPresignRequest"]
    size_field = presign["properties"]["size_bytes"]
    # Either explicit max ≤ 2.5 GiB, or default is 2.5 GiB.
    maximum = size_field.get("maximum")
    assert maximum is not None
    assert maximum <= 2_684_354_560


def test_sprint2_new_version_response_has_upload_url() -> None:
    """POST /v1/documents/{id}/versions returns NewVersionResponse with upload_url."""
    _env_setup()
    from docintel_api.main import create_app

    app = create_app()
    schemas = app.openapi()["components"]["schemas"]
    nv = schemas["NewVersionResponse"]
    assert "upload_url" in nv["properties"]
    assert "object_key" in nv["properties"]
    assert "version" in nv["properties"]
    assert "expires_at" in nv["properties"]