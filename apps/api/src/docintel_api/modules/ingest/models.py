"""Ingest module — ORM models for the upload + processing pipeline.

Per Phase 4 §3.3 + §3.11 (background jobs) and Phase 7 §1.6 (ingest module).

Tables implemented:
- uploads           — presign → complete lifecycle
- file_metadata     — generic k/v bag for extracted metadata
- processing_jobs   — pipeline queue + DLQ
- storage_objects   — tracks every byte path; enables signed URLs + audits
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from docintel_api.kernel.db.base import (
    Base,
    OrgScopedMixin,
    TimestampMixin,
    UUIDv7PrimaryKeyMixin,
)


UPLOAD_STATUSES = frozenset(
    {"presigned", "uploading", "completed", "expired", "failed"}
)
PROCESSING_JOB_STATUSES = frozenset(
    {"queued", "running", "succeeded", "failed", "dlq"}
)
PROCESSING_JOB_TYPES = frozenset(
    {"verify", "scan", "metadata", "parse", "ocr", "chunk", "embed", "index"}
)


class Upload(Base, OrgScopedMixin, UUIDv7PrimaryKeyMixin, TimestampMixin):
    """Per-upload session lifecycle.

    Per Phase 7 §1.6: presign → upload → complete → enqueue pipeline.
    """

    __tablename__ = "uploads"

    document_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
    )
    filename: Mapped[str] = mapped_column(String(512), nullable=False)
    declared_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    declared_mime_type: Mapped[str] = mapped_column(String(255), nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    s3_bucket: Mapped[str] = mapped_column(String(255), nullable=False)
    s3_key: Mapped[str] = mapped_column(String(1024), nullable=False)
    s3_etag: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="presigned",
        server_default=text("'presigned'"),
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    declared_checksum_sha256: Mapped[bytes | None] = mapped_column(
        LargeBinary, nullable=True
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), nullable=True
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('presigned','uploading','completed','expired','failed')",
            name="ck_uploads_status_valid",
        ),
        Index("ix_uploads_org_id", "org_id"),
        Index("ix_uploads_org_document", "org_id", "document_id"),
    )


class FileMetadata(Base, OrgScopedMixin, UUIDv7PrimaryKeyMixin):
    """Per-document extracted metadata key/value.

    Per Phase 4 §3.3.7 (document_metadata). This is the same table in our
    implementation; named `file_metadata` here for clarity within ingest.
    """

    __tablename__ = "file_metadata"

    document_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
    )
    version_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("document_versions.id", ondelete="CASCADE"),
        nullable=True,
    )
    kind: Mapped[str] = mapped_column(String(64), nullable=False)
    key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    value: Mapped[dict] = mapped_column(JSONB, nullable=False)
    source: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default="extracted",
        server_default=text("'extracted'"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        Index("ix_file_metadata_org_document", "org_id", "document_id"),
    )


class ProcessingJob(Base, OrgScopedMixin, UUIDv7PrimaryKeyMixin, TimestampMixin):
    """Background-job row tracking + DLQ destination.

    Per Phase 4 §3.11. Each Celery task enqueues a row and updates it on
    success/failure/DLQ.
    """

    __tablename__ = "processing_jobs"

    document_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
    )
    version_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("document_versions.id", ondelete="SET NULL"),
        nullable=True,
    )
    job_type: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="queued",
        server_default=text("'queued'"),
    )
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    max_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=5, server_default=text("5")
    )
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    scheduled_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    trace_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), nullable=True
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('queued','running','succeeded','failed','dlq')",
            name="ck_processing_jobs_status_valid",
        ),
        CheckConstraint(
            "job_type IN ('verify','scan','metadata','parse','ocr','chunk','embed','index')",
            name="ck_processing_jobs_job_type_valid",
        ),
        Index("ix_processing_jobs_org_id", "org_id"),
        Index("ix_processing_jobs_org_document", "org_id", "document_id"),
        Index("ix_processing_jobs_status_scheduled", "status", "scheduled_at"),
    )


class StorageObject(Base, OrgScopedMixin, UUIDv7PrimaryKeyMixin):
    """Tracks every byte path in S3 so we can sign URLs + audit."""

    __tablename__ = "storage_objects"

    document_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
    )
    version_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("document_versions.id", ondelete="SET NULL"),
        nullable=True,
    )
    bucket: Mapped[str] = mapped_column(String(255), nullable=False)
    key: Mapped[str] = mapped_column(String(1024), nullable=False)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    sha256: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    etag: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("bucket", "key", name="uq_storage_objects_bucket_key"),
        Index("ix_storage_objects_org_document", "org_id", "document_id"),
    )


__all__ = [
    "FileMetadata",
    "PROCESSING_JOB_STATUSES",
    "PROCESSING_JOB_TYPES",
    "ProcessingJob",
    "StorageObject",
    "UPLOAD_STATUSES",
    "Upload",
]