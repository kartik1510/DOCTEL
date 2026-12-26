"""Pydantic schemas — ingest module.

Per Phase 7 §1.6 (ingest module public interface) + §2.3 (REST API).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


# ----------------------------------------------------------------------
# Presign
# ----------------------------------------------------------------------


class UploadPresignRequest(BaseModel):
    """POST /v1/uploads/presign body (Phase 7 §2.3).

    The server validates:
    - size_bytes against per-org + hard caps
    - mime_type against the allow-list
    - checksum_sha256 against hex format (when supplied)
    - idempotency_key against the in-flight set
    """

    model_config = ConfigDict(extra="forbid")

    filename: str = Field(..., min_length=1, max_length=512)
    size_bytes: int = Field(..., gt=0, le=2_684_354_560)  # hard cap 2.5 GiB
    mime_type: str = Field(..., min_length=1, max_length=255)
    workspace_id: Optional[uuid.UUID] = None
    folder_id: Optional[uuid.UUID] = None
    checksum_sha256: Optional[str] = Field(
        default=None,
        min_length=64,
        max_length=64,
        description="Optional hex-encoded SHA-256 of the bytes the client will PUT.",
    )
    idempotency_key: Optional[str] = Field(default=None, min_length=8, max_length=128)


class UploadPresignResponse(BaseModel):
    """POST /v1/uploads/presign response."""

    model_config = ConfigDict(extra="forbid")

    document_id: uuid.UUID
    upload_id: uuid.UUID
    upload_url: str
    object_key: str
    bucket: str
    expires_at: datetime


# ----------------------------------------------------------------------
# Complete
# ----------------------------------------------------------------------


class UploadCompleteRequest(BaseModel):
    """POST /v1/uploads/{document_id}/complete body."""

    model_config = ConfigDict(extra="forbid")

    upload_id: Optional[uuid.UUID] = None
    s3_etag: Optional[str] = Field(default=None, min_length=1, max_length=255)
    sha256: Optional[str] = Field(default=None, min_length=64, max_length=64)
    idempotency_key: Optional[str] = Field(default=None, min_length=8, max_length=128)


class UploadCompleteResponse(BaseModel):
    """POST /v1/uploads/{document_id}/complete response (202)."""

    model_config = ConfigDict(extra="forbid")

    document_id: uuid.UUID
    status: str
    version_id: uuid.UUID
    object_key: str


# ----------------------------------------------------------------------
# Processing job
# ----------------------------------------------------------------------


class ProcessingJobOut(BaseModel):
    """Status of a queued worker task."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    org_id: uuid.UUID
    document_id: uuid.UUID
    version_id: Optional[uuid.UUID]
    job_type: str
    status: str
    attempts: int
    max_attempts: int
    last_error: Optional[str]
    scheduled_at: datetime
    started_at: Optional[datetime]
    finished_at: Optional[datetime]
    trace_id: Optional[uuid.UUID]
    created_at: datetime
    updated_at: datetime


__all__ = [
    "ProcessingJobOut",
    "UploadCompleteRequest",
    "UploadCompleteResponse",
    "UploadPresignRequest",
    "UploadPresignResponse",
]