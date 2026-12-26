"""Pydantic schemas — documents module.

Per Phase 7 §2.3 (Documents REST API) and Sprint 2 brief.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, List, Optional

from pydantic import BaseModel, ConfigDict, Field
from pydantic import AliasChoices


# ----------------------------------------------------------------------
# Document — request / response
# ----------------------------------------------------------------------


class DocumentOut(BaseModel):
    """Canonical response for GET /v1/documents/{id}.

    Per Phase 7 §2.3.
    """

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    org_id: uuid.UUID
    workspace_id: Optional[uuid.UUID]
    folder_id: Optional[uuid.UUID]
    source_type: str
    source_id: Optional[uuid.UUID]
    external_id: Optional[str]
    external_url: Optional[str]
    title: Optional[str]
    filename: Optional[str]
    mime_type: Optional[str]
    language: Optional[str]
    size_bytes: Optional[int]
    page_count: Optional[int]
    status: str
    current_version_id: Optional[uuid.UUID]
    last_indexed_at: Optional[datetime]
    error_reason: Optional[str]
    document_metadata: dict[str, Any] = Field(
        default_factory=dict,
        # Validation from a SQLAlchemy Document: read the ORM attribute
        # `document_metadata` (the JSONB column maps to this Python name).
        # `metadata` is intentionally NOT first because SQLAlchemy's
        # Declarative Base exposes `.metadata` as the table-registry
        # ``MetaData()`` object, which is the wrong type here.
        validation_alias=AliasChoices("document_metadata", "metadata"),
        # Serialization contract: JSON field name is `metadata` (per
        # Phase 7 §2.3 public API).
        serialization_alias="metadata",
    )
    created_by: Optional[uuid.UUID]
    updated_by: Optional[uuid.UUID]
    created_at: datetime
    updated_at: datetime
    deleted_at: Optional[datetime] = None
    download_url: Optional[str] = None


class DocumentUpdate(BaseModel):
    """PATCH /v1/documents/{id} body."""

    model_config = ConfigDict(extra="forbid")

    title: Optional[str] = Field(default=None, min_length=1, max_length=512)
    folder_id: Optional[uuid.UUID] = None
    workspace_id: Optional[uuid.UUID] = None
    metadata: Optional[dict[str, Any]] = None


class DocumentListResponse(BaseModel):
    """Cursor-paginated list response."""

    model_config = ConfigDict(extra="forbid")

    items: List[DocumentOut]
    next_cursor: Optional[str] = None


# ----------------------------------------------------------------------
# Versions
# ----------------------------------------------------------------------


class DocumentVersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    org_id: uuid.UUID
    document_id: uuid.UUID
    version: int
    object_key: Optional[str]
    mime_type: Optional[str]
    size_bytes: Optional[int]
    page_count: Optional[int]
    parser: Optional[str]
    parser_version: Optional[str]
    ocr_engine: Optional[str]
    created_by: Optional[uuid.UUID]
    created_at: datetime


class NewVersionResponse(BaseModel):
    """Response of POST /v1/documents/{id}/versions — version + presigned PUT URL.

    The URL is returned in the response body (rather than a custom header)
    so it round-trips through the OpenAPI schema cleanly.
    """

    model_config = ConfigDict(extra="forbid")

    version: DocumentVersionOut
    upload_url: str
    expires_at: datetime
    object_key: str


# ----------------------------------------------------------------------
# Status
# ----------------------------------------------------------------------


class DocumentStatusEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    org_id: uuid.UUID
    document_id: uuid.UUID
    from_status: Optional[str]
    to_status: str
    reason: Optional[str]
    actor_id: Optional[uuid.UUID]
    actor_type: str
    trace_id: Optional[uuid.UUID]
    created_at: datetime


class DocumentStatusOut(BaseModel):
    """Response for GET /v1/documents/{id}/status."""

    model_config = ConfigDict(extra="forbid")

    document_id: uuid.UUID
    current_status: str
    history: List[DocumentStatusEventOut]


# ----------------------------------------------------------------------
# New version request
# ----------------------------------------------------------------------


class NewVersionRequest(BaseModel):
    """POST /v1/documents/{id}/versions body — replaces bytes.

    Mirrors the presign request (Phase 7 §2.3) without workspace/folder
    (those are inherited from the parent document).
    """

    model_config = ConfigDict(extra="forbid")

    filename: str = Field(..., min_length=1, max_length=512)
    size_bytes: int = Field(..., gt=0, le=2_684_354_560)  # hard cap; per-org cap is lower
    mime_type: str = Field(..., min_length=1, max_length=255)
    checksum_sha256: Optional[str] = Field(
        default=None,
        min_length=64,
        max_length=64,
        description="Optional hex-encoded SHA-256 of the new bytes.",
    )
    idempotency_key: Optional[str] = Field(default=None, min_length=8, max_length=128)


__all__ = [
    "DocumentListResponse",
    "DocumentOut",
    "DocumentStatusEventOut",
    "DocumentStatusOut",
    "DocumentUpdate",
    "DocumentVersionOut",
    "NewVersionRequest",
    "NewVersionResponse",
]