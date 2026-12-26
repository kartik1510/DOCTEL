"""Initial documents + ingest schema (Sprint 2).

Creates:
- documents
- document_versions
- document_status_events
- uploads
- file_metadata
- processing_jobs
- storage_objects
- All RLS policies for the multi-tenant tables above.

Per Phase 4 §3.3 (Documents / Content) and §3.11 (Background Jobs).
Per Phase 7 §1.5 (documents module) and §1.6 (ingest module).
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0002_initial_documents"
down_revision: Union[str, None] = "0001_initial_identity"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Multi-tenant tables (have org_id + RLS).
_RLS_TABLES = (
    "documents",
    "document_versions",
    "document_status_events",
    "uploads",
    "file_metadata",
    "processing_jobs",
    "storage_objects",
)


def upgrade() -> None:
    # ----------------------------------------------------------------------
    # documents
    # ----------------------------------------------------------------------
    op.create_table(
        "documents",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("folder_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "source_type",
            sa.String(32),
            nullable=False,
            server_default=sa.text("'local'"),
        ),  # local | github | drive | jira | slack | confluence (Sprint 2 = local only)
        sa.Column("source_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("external_id", sa.String(512), nullable=True),
        sa.Column("external_url", sa.String(2048), nullable=True),
        sa.Column("title", sa.String(512), nullable=True),
        sa.Column("filename", sa.String(512), nullable=True),
        sa.Column("mime_type", sa.String(255), nullable=True),
        sa.Column("language", sa.String(32), nullable=True),
        sa.Column("checksum_sha256", postgresql.BYTEA, nullable=True),
        sa.Column("size_bytes", sa.BigInteger, nullable=True),
        sa.Column("page_count", sa.Integer, nullable=True),
        sa.Column(
            "status",
            sa.String(32),
            nullable=False,
            server_default=sa.text("'pending_upload'"),
        ),
        sa.Column("current_version_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("last_indexed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_reason", sa.Text, nullable=True),
        sa.Column(
            "metadata",
            postgresql.JSONB,
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "pii_flags",
            postgresql.JSONB,
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("updated_by", postgresql.UUID(as_uuid=True), nullable=True),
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
            ["workspace_id"], ["workspaces.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["folder_id"], ["folders.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"], ["users.id"], ondelete="SET NULL"
        ),
        sa.CheckConstraint(
            "status IN ('pending_upload','queued','scanning',"
            "'metadata_extracted','ready','failed','quarantined')",
            name="ck_documents_status_valid",
        ),
        sa.CheckConstraint(
            "source_type IN ('local','github','drive','jira','slack','confluence')",
            name="ck_documents_source_type_valid",
        ),
    )
    op.create_index("ix_documents_org_id", "documents", ["org_id"])
    op.create_index("ix_documents_org_status", "documents", ["org_id", "status"])
    op.create_index(
        "ix_documents_org_workspace_deleted",
        "documents",
        ["org_id", "workspace_id", "deleted_at"],
    )
    op.create_index(
        "ix_documents_org_source_external",
        "documents",
        ["org_id", "source_type", "external_id"],
    )
    # Partial unique index on checksum (only for active rows that have a checksum).
    op.execute(
        "CREATE UNIQUE INDEX uq_documents_org_checksum_active "
        "ON documents (org_id, checksum_sha256) "
        "WHERE deleted_at IS NULL AND checksum_sha256 IS NOT NULL;"
    )

    # ----------------------------------------------------------------------
    # document_versions
    # ----------------------------------------------------------------------
    op.create_table(
        "document_versions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("document_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("object_key", sa.String(1024), nullable=True),
        sa.Column("mime_type", sa.String(255), nullable=True),
        sa.Column("size_bytes", sa.BigInteger, nullable=True),
        sa.Column("page_count", sa.Integer, nullable=True),
        sa.Column("checksum_sha256", postgresql.BYTEA, nullable=True),
        sa.Column("parser", sa.String(64), nullable=True),
        sa.Column("parser_version", sa.String(32), nullable=True),
        sa.Column("ocr_engine", sa.String(64), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(
            ["document_id"], ["documents.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], ondelete="SET NULL"
        ),
        sa.UniqueConstraint(
            "org_id",
            "document_id",
            "version",
            name="uq_document_versions_org_doc_version",
        ),
    )
    op.create_index(
        "ix_document_versions_org_document",
        "document_versions",
        ["org_id", "document_id", "version"],
    )
    # Now add the FK from documents.current_version_id → document_versions.id
    op.create_foreign_key(
        "fk_documents_current_version",
        "documents",
        "document_versions",
        ["current_version_id"],
        ["id"],
        ondelete="SET NULL",
    )

    # ----------------------------------------------------------------------
    # document_status_events (append-only)
    # ----------------------------------------------------------------------
    op.create_table(
        "document_status_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("document_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("from_status", sa.String(32), nullable=True),
        sa.Column("to_status", sa.String(32), nullable=False),
        sa.Column("reason", sa.Text, nullable=True),
        sa.Column("actor_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "actor_type",
            sa.String(32),
            nullable=False,
            server_default=sa.text("'system'"),
        ),
        sa.Column("trace_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(
            ["document_id"], ["documents.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["actor_id"], ["users.id"], ondelete="SET NULL"
        ),
    )
    op.create_index(
        "ix_document_status_events_org_doc_created",
        "document_status_events",
        ["org_id", "document_id", "created_at"],
    )

    # ----------------------------------------------------------------------
    # uploads (presign/upload lifecycle)
    # ----------------------------------------------------------------------
    op.create_table(
        "uploads",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("document_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("filename", sa.String(512), nullable=False),
        sa.Column("declared_size_bytes", sa.BigInteger, nullable=False),
        sa.Column("declared_mime_type", sa.String(255), nullable=False),
        sa.Column(
            "idempotency_key",
            sa.String(128),
            nullable=True,
        ),
        sa.Column("s3_bucket", sa.String(255), nullable=False),
        sa.Column("s3_key", sa.String(1024), nullable=False),
        sa.Column("s3_etag", sa.String(255), nullable=True),
        sa.Column(
            "status",
            sa.String(32),
            nullable=False,
            server_default=sa.text("'presigned'"),
        ),  # presigned | uploading | completed | expired | failed
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("declared_checksum_sha256", postgresql.BYTEA, nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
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
        sa.ForeignKeyConstraint(
            ["document_id"], ["documents.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], ondelete="SET NULL"
        ),
        sa.CheckConstraint(
            "status IN ('presigned','uploading','completed','expired','failed')",
            name="ck_uploads_status_valid",
        ),
    )
    op.create_index("ix_uploads_org_id", "uploads", ["org_id"])
    op.create_index("ix_uploads_org_document", "uploads", ["org_id", "document_id"])
    # Idempotency key unique per org (when present).
    op.execute(
        "CREATE UNIQUE INDEX uq_uploads_org_idempotency "
        "ON uploads (org_id, idempotency_key) "
        "WHERE idempotency_key IS NOT NULL;"
    )

    # ----------------------------------------------------------------------
    # file_metadata (key/value bag per document/version)
    # ----------------------------------------------------------------------
    op.create_table(
        "file_metadata",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("document_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("version_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("kind", sa.String(64), nullable=False),  # mime | size | page_count | checksum | language | custom
        sa.Column("key", sa.String(128), nullable=True),  # optional sub-key for `kind='custom'`
        sa.Column(
            "value",
            postgresql.JSONB,
            nullable=False,
        ),
        sa.Column(
            "source",
            sa.String(64),
            nullable=False,
            server_default=sa.text("'extracted'"),
        ),  # extracted | scanner | parser | upload | user
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(
            ["document_id"], ["documents.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["version_id"], ["document_versions.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], ondelete="CASCADE"
        ),
    )
    op.create_index(
        "ix_file_metadata_org_document",
        "file_metadata",
        ["org_id", "document_id"],
    )
    op.create_index("ix_file_metadata_value_gin", "file_metadata", ["value"], postgresql_using="gin")

    # ----------------------------------------------------------------------
    # processing_jobs (queue lifecycle + DLQ)
    # ----------------------------------------------------------------------
    op.create_table(
        "processing_jobs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("document_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("version_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "job_type",
            sa.String(64),
            nullable=False,
        ),  # verify | scan | metadata (Sprint 3+: parse | ocr | chunk | embed | index)
        sa.Column(
            "status",
            sa.String(32),
            nullable=False,
            server_default=sa.text("'queued'"),
        ),  # queued | running | succeeded | failed | dlq
        sa.Column("attempts", sa.Integer, nullable=False, server_default=sa.text("0")),
        sa.Column("max_attempts", sa.Integer, nullable=False, server_default=sa.text("5")),
        sa.Column("last_error", sa.Text, nullable=True),
        sa.Column(
            "scheduled_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("trace_id", postgresql.UUID(as_uuid=True), nullable=True),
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
        sa.ForeignKeyConstraint(
            ["document_id"], ["documents.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["version_id"], ["document_versions.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], ondelete="CASCADE"
        ),
        sa.CheckConstraint(
            "status IN ('queued','running','succeeded','failed','dlq')",
            name="ck_processing_jobs_status_valid",
        ),
        sa.CheckConstraint(
            "job_type IN ('verify','scan','metadata','parse','ocr','chunk','embed','index')",
            name="ck_processing_jobs_job_type_valid",
        ),
    )
    op.create_index("ix_processing_jobs_org_id", "processing_jobs", ["org_id"])
    op.create_index(
        "ix_processing_jobs_org_document",
        "processing_jobs",
        ["org_id", "document_id"],
    )
    op.create_index(
        "ix_processing_jobs_status_scheduled",
        "processing_jobs",
        ["status", "scheduled_at"],
    )

    # ----------------------------------------------------------------------
    # storage_objects (mirror of bytes; enables signed URLs + audits)
    # ----------------------------------------------------------------------
    op.create_table(
        "storage_objects",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("document_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("version_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("bucket", sa.String(255), nullable=False),
        sa.Column("key", sa.String(1024), nullable=False),
        sa.Column("size_bytes", sa.BigInteger, nullable=True),
        sa.Column("sha256", postgresql.BYTEA, nullable=True),
        sa.Column("etag", sa.String(255), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(
            ["document_id"], ["documents.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["version_id"], ["document_versions.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], ondelete="CASCADE"
        ),
        sa.UniqueConstraint(
            "bucket", "key", name="uq_storage_objects_bucket_key"
        ),
    )
    op.create_index(
        "ix_storage_objects_org_document",
        "storage_objects",
        ["org_id", "document_id"],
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


def downgrade() -> None:
    for table in reversed(_RLS_TABLES):
        op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation ON {table};")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")

    # Drop the FK from documents.current_version_id before dropping document_versions.
    op.drop_constraint("fk_documents_current_version", "documents", type_="foreignkey")

    op.drop_table("storage_objects")
    op.drop_table("processing_jobs")
    op.drop_table("file_metadata")
    op.drop_table("uploads")
    op.drop_table("document_status_events")
    op.drop_table("document_versions")
    op.drop_table("documents")