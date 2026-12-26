"""Knowledge indexing models.

Sprint 4: Database models for chunks, embeddings, and search indexes.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Optional

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Mapped, mapped_column

from docintel_api.kernel.db.base import (
    Base,
    SoftDeleteMixin,
    TimestampMixin,
    UUIDv7PrimaryKeyMixin,
    OrgScopedMixin,
)


class DocumentChunk(Base, UUIDv7PrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, OrgScopedMixin):
    """Represents a chunk of document content for indexing.

    Stores chunked content with metadata for search and retrieval.
    Supports multiple chunking strategies and hierarchical chunking.
    """

    __tablename__ = "document_chunks"

    # Core identifiers
    document_id: Mapped[uuid.UUID] = mapped_column(
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("document_versions.id", ondelete="CASCADE"),
        nullable=True,
    )
    parent_chunk_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("document_chunks.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Chunking strategy and metadata
    chunk_type: Mapped[str] = mapped_column(
        sa.String(32),
        nullable=False,
        server_default="recursive",
        index=True,
    )
    page_number: Mapped[Optional[int]] = mapped_column(sa.Integer, nullable=True, index=True)
    section: Mapped[Optional[str]] = mapped_column(sa.String(256), nullable=True)
    heading_path: Mapped[Optional[list[str]]] = mapped_column(
        postgresql.ARRAY(sa.String(256)), nullable=True
    )
    chunk_order: Mapped[int] = mapped_column(sa.Integer, nullable=False, index=True)
    character_offset: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    character_end: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    token_count: Mapped[Optional[int]] = mapped_column(sa.Integer, nullable=True)
    overlap_tokens: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default="0"
    )
    checksum_sha256: Mapped[bytes] = mapped_column(postgresql.BYTEA, nullable=False)
    content: Mapped[str] = mapped_column(sa.Text, nullable=False)
    # Full-text search vector — populated by a BEFORE INSERT/UPDATE trigger
    # (see alembic 0003). Use ``deferred`` so reads don't pull it unless
    # explicitly asked for, and the ORM marks it read-only on insert so
    # we never try to write a value (the trigger computes it).
    search_vector: Mapped[Any] = mapped_column(
        postgresql.TSVECTOR,
        nullable=True,
        index=True,
        deferred=True,
        server_default=None,
    )
    chunk_metadata: Mapped[dict[str, Any]] = mapped_column(
        "metadata",
        postgresql.JSONB,
        nullable=False,
        server_default="{}",
    )


class Embedding(Base, UUIDv7PrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, OrgScopedMixin):
    """Represents a vector embedding for a document chunk.

    Stores vector embeddings with metadata for similarity search.
    Supports versioned embeddings and multiple models.
    """

    __tablename__ = "embeddings"

    # Core identifiers
    chunk_id: Mapped[uuid.UUID] = mapped_column(
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("document_chunks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Embedding model information
    model_name: Mapped[str] = mapped_column(sa.String(128), nullable=False, index=True)
    model_version: Mapped[Optional[str]] = mapped_column(sa.String(32), nullable=True)
    vector_dimension: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    embedding_vector: Mapped[Any] = mapped_column(
        # 1024 = NVIDIA nv-embedqa-e5-v5. Must match settings.embedding_dim
        # and the HNSW index; see migration 0016.
        Vector(dim=1024), nullable=False
    )
    is_normalized: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, server_default="true"
    )

    # Status and metadata
    status: Mapped[str] = mapped_column(
        sa.String(32), nullable=False, server_default="active", index=True
    )
    embedding_cost_usd: Mapped[Optional[Decimal]] = mapped_column(
        sa.Numeric(10, 6), nullable=True
    )
    token_count: Mapped[Optional[int]] = mapped_column(sa.Integer, nullable=True)
    embedding_latency_ms: Mapped[Optional[int]] = mapped_column(sa.Integer, nullable=True)
    cached: Mapped[bool] = mapped_column(sa.Boolean, nullable=False, server_default="false")


class SearchIndex(Base, UUIDv7PrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, OrgScopedMixin):
    """Represents a search index for a document.

    Tracks the status and metadata of different index types
    (BM25, vector, metadata, keyword, hybrid) for each document.
    """

    __tablename__ = "search_indexes"

    # Core identifiers
    document_id: Mapped[uuid.UUID] = mapped_column(
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("document_versions.id", ondelete="CASCADE"),
        nullable=True,
    )

    # Index type and status
    index_type: Mapped[str] = mapped_column(
        sa.String(32), nullable=False, index=True
    )
    index_status: Mapped[str] = mapped_column(
        sa.String(32), nullable=False, server_default="building", index=True
    )

    # Index statistics
    chunk_count: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default="0"
    )
    vector_count: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default="0"
    )
    indexed_at: Mapped[Optional[datetime]] = mapped_column(
        sa.DateTime(timezone=True), nullable=True
    )

    # Additional metadata
    index_metadata: Mapped[dict[str, Any]] = mapped_column(
        postgresql.JSONB, nullable=False, server_default="{}"
    )

    # Unique constraint on org_id + document_id + version_id + index_type
    __table_args__ = (
        sa.UniqueConstraint(
            "org_id", "document_id", "version_id", "index_type",
            name="uq_search_indexes_org_doc_version_type"
        ),
    )


class IndexMetric(Base, UUIDv7PrimaryKeyMixin, TimestampMixin, OrgScopedMixin):
    """Represents a performance metric for indexing operations.

    Tracks various metrics like latency, throughput, and quality
    for monitoring and optimization.
    """

    __tablename__ = "index_metrics"

    # Core identifiers
    document_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("documents.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    index_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("search_indexes.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Metric information
    metric_type: Mapped[str] = mapped_column(
        sa.String(64), nullable=False, index=True
    )
    metric_value: Mapped[Decimal] = mapped_column(
        sa.Numeric(20, 4), nullable=False
    )
    metric_unit: Mapped[Optional[str]] = mapped_column(sa.String(32), nullable=True)
    metric_dimensions: Mapped[dict[str, Any]] = mapped_column(
        postgresql.JSONB, nullable=False, server_default="{}"
    )

    # Timestamp
    collected_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default="now()", index=True
    )


# Import UUID for type annotations
