"""Knowledge indexing schema (Sprint 4).

Creates:
- document_chunks
- embeddings
- search_indexes
- index_metrics
- All RLS policies for the multi-tenant tables above.
- GIN indexes for full-text search
- HNSW indexes for vector similarity

Per Sprint 4 requirements for Knowledge Indexing Engine.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0003_knowledge_indexing"
down_revision: Union[str, None] = "0002_initial_documents"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Multi-tenant tables (have org_id + RLS).
_RLS_TABLES = (
    "document_chunks",
    "embeddings",
    "search_indexes",
    "index_metrics",
)


def upgrade() -> None:
    # ----------------------------------------------------------------------
    # document_chunks
    # ----------------------------------------------------------------------
    op.create_table(
        "document_chunks",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("document_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("version_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("parent_chunk_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "chunk_type",
            sa.String(32),
            nullable=False,
            server_default=sa.text("'recursive'"),
        ),  # recursive | heading | paragraph | code | table | markdown | slide
        sa.Column("page_number", sa.Integer, nullable=True),
        sa.Column("section", sa.String(256), nullable=True),
        sa.Column("heading_path", postgresql.ARRAY(sa.String(256)), nullable=True),
        sa.Column("chunk_order", sa.Integer, nullable=False),
        sa.Column("character_offset", sa.Integer, nullable=False),
        sa.Column("character_end", sa.Integer, nullable=False),
        sa.Column("token_count", sa.Integer, nullable=True),
        sa.Column("overlap_tokens", sa.Integer, nullable=False, server_default=sa.text("0")),
        sa.Column("checksum_sha256", postgresql.BYTEA, nullable=False),
        sa.Column("content", sa.Text, nullable=False),
        sa.Column(
            "metadata",
            postgresql.JSONB,
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["document_id"], ["documents.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["version_id"], ["document_versions.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["parent_chunk_id"], ["document_chunks.id"], ondelete="SET NULL"
        ),
        sa.CheckConstraint(
            "chunk_type IN ('recursive','heading','paragraph','code','table','markdown','slide')",
            name="ck_document_chunks_chunk_type_valid",
        ),
    )
    op.create_index("ix_document_chunks_org_id", "document_chunks", ["org_id"])
    op.create_index(
        "ix_document_chunks_org_document",
        "document_chunks",
        ["org_id", "document_id", "version_id"],
    )
    op.create_index(
        "ix_document_chunks_org_document_order",
        "document_chunks",
        ["org_id", "document_id", "chunk_order"],
    )
    op.create_index(
        "ix_document_chunks_org_document_page",
        "document_chunks",
        ["org_id", "document_id", "page_number"],
    )
    # GIN index for full-text search
    op.create_index(
        "ix_document_chunks_content_gin",
        "document_chunks",
        ["content"],
        postgresql_using="gin",
        postgresql_ops={"content": "gin_trgm_ops"},
    )
    # GIN index on metadata for filtering
    op.create_index(
        "ix_document_chunks_metadata_gin",
        "document_chunks",
        ["metadata"],
        postgresql_using="gin",
    )

    # ----------------------------------------------------------------------
    # embeddings
    # ----------------------------------------------------------------------
    op.create_table(
        "embeddings",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("chunk_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("model_name", sa.String(128), nullable=False),
        sa.Column("model_version", sa.String(32), nullable=True),
        sa.Column("vector_dimension", sa.Integer, nullable=False),
        sa.Column("embedding_vector", Vector(dim=1536), nullable=False),
        sa.Column("is_normalized", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column(
            "status",
            sa.String(32),
            nullable=False,
            server_default=sa.text("'active'"),
        ),  # active | superseded | failed
        sa.Column("embedding_cost_usd", sa.Numeric(10, 6), nullable=True),
        sa.Column("token_count", sa.Integer, nullable=True),
        sa.Column("embedding_latency_ms", sa.Integer, nullable=True),
        sa.Column("cached", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["chunk_id"], ["document_chunks.id"], ondelete="CASCADE"
        ),
        sa.CheckConstraint(
            "status IN ('active','superseded','failed')",
            name="ck_embeddings_status_valid",
        ),
    )
    op.create_index("ix_embeddings_org_id", "embeddings", ["org_id"])
    op.create_index(
        "ix_embeddings_org_chunk",
        "embeddings",
        ["org_id", "chunk_id"],
    )
    op.create_index(
        "ix_embeddings_model_status",
        "embeddings",
        ["model_name", "status"],
    )
    # HNSW index for vector similarity (pgvector)
    # Note: This will be created after pgvector extension is enabled
    # The actual index creation will be done in a separate step

    # ----------------------------------------------------------------------
    # search_indexes
    # ----------------------------------------------------------------------
    op.create_table(
        "search_indexes",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("document_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("version_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "index_type",
            sa.String(32),
            nullable=False,
        ),  # bm25 | vector | metadata | keyword | hybrid
        sa.Column(
            "index_status",
            sa.String(32),
            nullable=False,
            server_default=sa.text("'building'"),
        ),  # building | active | stale | failed
        sa.Column("chunk_count", sa.Integer, nullable=False, server_default=sa.text("0")),
        sa.Column("vector_count", sa.Integer, nullable=False, server_default=sa.text("0")),
        sa.Column("indexed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "metadata",
            postgresql.JSONB,
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["document_id"], ["documents.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["version_id"], ["document_versions.id"], ondelete="CASCADE"
        ),
        sa.CheckConstraint(
            "index_type IN ('bm25','vector','metadata','keyword','hybrid')",
            name="ck_search_indexes_index_type_valid",
        ),
        sa.CheckConstraint(
            "index_status IN ('building','active','stale','failed')",
            name="ck_search_indexes_index_status_valid",
        ),
    )
    op.create_index("ix_search_indexes_org_id", "search_indexes", ["org_id"])
    op.create_index(
        "ix_search_indexes_org_document",
        "search_indexes",
        ["org_id", "document_id", "version_id"],
    )
    op.create_index(
        "ix_search_indexes_type_status",
        "search_indexes",
        ["index_type", "index_status"],
    )
    # Unique constraint on org_id + document_id + version_id + index_type
    op.create_unique_constraint(
        "uq_search_indexes_org_doc_version_type",
        "search_indexes",
        ["org_id", "document_id", "version_id", "index_type"],
    )

    # ----------------------------------------------------------------------
    # index_metrics
    # ----------------------------------------------------------------------
    op.create_table(
        "index_metrics",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("document_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("index_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "metric_type",
            sa.String(64),
            nullable=False,
        ),  # chunk_latency | embedding_latency | index_latency | worker_throughput | embedding_failure | chunk_quality | index_size | vector_count | token_count
        sa.Column(
            "metric_value",
            sa.Numeric(20, 4),
            nullable=False,
        ),
        sa.Column(
            "metric_unit",
            sa.String(32),
            nullable=True,
        ),  # ms | tokens | bytes | count | percentage
        sa.Column(
            "dimensions",
            postgresql.JSONB,
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),  # Additional dimensions (e.g., chunk_type, model_name, worker_type)
        sa.Column(
            "collected_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["document_id"], ["documents.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["index_id"], ["search_indexes.id"], ondelete="SET NULL"
        ),
        sa.CheckConstraint(
            "metric_type IN ('chunk_latency','embedding_latency','index_latency','worker_throughput','embedding_failure','chunk_quality','index_size','vector_count','token_count')",
            name="ck_index_metrics_metric_type_valid",
        ),
    )
    op.create_index("ix_index_metrics_org_id", "index_metrics", ["org_id"])
    op.create_index(
        "ix_index_metrics_org_document",
        "index_metrics",
        ["org_id", "document_id"],
    )
    op.create_index(
        "ix_index_metrics_type_collected",
        "index_metrics",
        ["metric_type", "collected_at"],
    )
    op.create_index(
        "ix_index_metrics_dimensions_gin",
        "index_metrics",
        ["dimensions"],
        postgresql_using="gin",
    )

    # ----------------------------------------------------------------------
    # Enable pgvector extension for vector operations
    # ----------------------------------------------------------------------
    op.execute('CREATE EXTENSION IF NOT EXISTS vector;')

    # ----------------------------------------------------------------------
    # Create HNSW index for vector similarity
    # ----------------------------------------------------------------------
    op.execute("""
        CREATE INDEX ix_embeddings_embedding_vector_hnsw
        ON embeddings USING hnsw (embedding_vector vector_cosine_ops)
        WHERE deleted_at IS NULL AND status = 'active';
    """)

    # ----------------------------------------------------------------------
    # Create text search vector column and GIN index for BM25
    # ----------------------------------------------------------------------
    op.add_column(
        "document_chunks",
        sa.Column(
            "search_vector",
            postgresql.TSVECTOR,
            nullable=True
        )
    )
    op.create_index(
        "ix_document_chunks_search_vector_gin",
        "document_chunks",
        ["search_vector"],
        postgresql_using="gin",
    )

    # ----------------------------------------------------------------------
    # Row-Level Security (defense-in-depth tenant boundary)
    # ----------------------------------------------------------------------
    for table in _RLS_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")
        op.execute(
            f"""
            CREATE POLICY {table}_tenant_isolation ON {table}
            USING (org_id = current_setting('app.tenant_id', true)::uuid)
            WITH CHECK (org_id = current_setting('app.tenant_id', true)::uuid);
            """
        )

    # ----------------------------------------------------------------------
    # Create trigger to update search_vector on content change
    # ----------------------------------------------------------------------
    op.execute("""
        CREATE OR REPLACE FUNCTION update_document_chunks_search_vector()
        RETURNS TRIGGER AS $$
        BEGIN
            NEW.search_vector := to_tsvector('english', coalesce(NEW.content, ''));
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;

        CREATE TRIGGER trigger_document_chunks_search_vector
        BEFORE INSERT OR UPDATE OF content ON document_chunks
        FOR EACH ROW
        EXECUTE FUNCTION update_document_chunks_search_vector();
    """)

    # ----------------------------------------------------------------------
    # Update existing chunks' search vectors
    # ----------------------------------------------------------------------
    op.execute("""
        UPDATE document_chunks
        SET search_vector = to_tsvector('english', coalesce(content, ''))
        WHERE search_vector IS NULL;
    """)


def downgrade() -> None:
    # Drop trigger and function
    op.execute("DROP TRIGGER IF EXISTS trigger_document_chunks_search_vector ON document_chunks;")
    op.execute("DROP FUNCTION IF EXISTS update_document_chunks_search_vector();")

    # Drop RLS policies
    for table in reversed(_RLS_TABLES):
        op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation ON {table};")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")

    # Drop HNSW index
    op.execute("DROP INDEX IF EXISTS ix_embeddings_embedding_vector_hnsw;")

    # Drop GIN index
    op.execute("DROP INDEX IF EXISTS ix_document_chunks_search_vector_gin;")

    # Drop search_vector column
    op.drop_column("document_chunks", "search_vector")

    # Drop tables
    op.drop_table("index_metrics")
    op.drop_table("search_indexes")
    op.drop_table("embeddings")
    op.drop_table("document_chunks")

    # Drop pgvector extension
    op.execute("DROP EXTENSION IF EXISTS vector;")