"""Documents module — ORM models.

Per Phase 4 §3.3 (Documents / Content) and Sprint 2 brief.

Tables implemented:
- documents
- document_versions
- document_status_events

The uploads / file_metadata / processing_jobs / storage_objects tables live in
the `ingest` module since they describe the upload-and-pipeline workflow rather
than the document catalog proper.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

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
    SoftDeleteMixin,
    TimestampMixin,
    UUIDv7PrimaryKeyMixin,
)


# Status machine — must mirror the CHECK constraint in the migration AND the
# StateMachine class in services.py.
DOCUMENT_STATES = frozenset(
    {
        "pending_upload",
        "queued",
        "scanning",
        "metadata_extracted",
        "ready",
        "indexing",       # being chunked + embedded
        "index_failed",   # indexing blew up; the user can retry via Reindex
        "failed",
        "quarantined",
    }
)


class Document(Base, OrgScopedMixin, UUIDv7PrimaryKeyMixin, TimestampMixin, SoftDeleteMixin):
    """Source-of-truth metadata for every ingested resource.

    Per Phase 4 §3.3.1.
    """

    __tablename__ = "documents"

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="RESTRICT"),
        nullable=False,
    )
    folder_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("folders.id", ondelete="SET NULL"),
        nullable=True,
    )
    source_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="local", server_default=text("'local'")
    )
    source_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), nullable=True
    )
    external_id: Mapped[str | None] = mapped_column(String(512), nullable=True)
    external_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)

    title: Mapped[str | None] = mapped_column(String(512), nullable=True)
    filename: Mapped[str | None] = mapped_column(String(512), nullable=True)
    mime_type: Mapped[str | None] = mapped_column(String(255), nullable=True)
    language: Mapped[str | None] = mapped_column(String(32), nullable=True)

    checksum_sha256: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)

    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending_upload", server_default=text("'pending_upload'")
    )
    # FK is added in the migration AFTER document_versions exists.
    current_version_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), nullable=True
    )
    last_indexed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    error_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    document_metadata: Mapped[dict[str, Any]] = mapped_column(
        "metadata",  # DB column name
        JSONB,
        nullable=False,
        default=text("'{}'::jsonb"),
        server_default=text("'{}'::jsonb"),
    )
    pii_flags: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=text("'{}'::jsonb"),
        server_default=text("'{}'::jsonb"),
    )

    created_by: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), nullable=True
    )
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), nullable=True
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending_upload','queued','scanning',"
            "'metadata_extracted','ready','failed','quarantined')",
            name="ck_documents_status_valid",
        ),
        CheckConstraint(
            "source_type IN ('local','github','drive','jira','slack','confluence')",
            name="ck_documents_source_type_valid",
        ),
        Index("ix_documents_org_id", "org_id"),
        Index("ix_documents_org_status", "org_id", "status"),
        Index(
            "ix_documents_org_workspace_deleted",
            "org_id",
            "workspace_id",
            "deleted_at",
        ),
        Index(
            "ix_documents_org_source_external",
            "org_id",
            "source_type",
            "external_id",
        ),
    )


class DocumentVersion(Base, OrgScopedMixin, UUIDv7PrimaryKeyMixin):
    """Immutable history per document. One row per parser pass / upload.

    Per Phase 4 §3.3.2.
    """

    __tablename__ = "document_versions"

    document_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    object_key: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    mime_type: Mapped[str | None] = mapped_column(String(255), nullable=True)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    checksum_sha256: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    parser: Mapped[str | None] = mapped_column(String(64), nullable=True)
    parser_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    ocr_engine: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint(
            "org_id",
            "document_id",
            "version",
            name="uq_document_versions_org_doc_version",
        ),
        Index(
            "ix_document_versions_org_document",
            "org_id",
            "document_id",
            "version",
        ),
    )


class DocumentStatusEvent(Base, OrgScopedMixin, UUIDv7PrimaryKeyMixin):
    """Append-only log of state transitions.

    Per Phase 4 §3.3.3.
    """

    __tablename__ = "document_status_events"

    document_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
    )
    from_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    to_status: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), nullable=True
    )
    actor_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="system", server_default=text("'system'")
    )
    trace_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        Index(
            "ix_document_status_events_org_doc_created",
            "org_id",
            "document_id",
            "created_at",
        ),
    )


__all__ = [
    "DOCUMENT_STATES",
    "Document",
    "DocumentStatusEvent",
    "DocumentVersion",
]