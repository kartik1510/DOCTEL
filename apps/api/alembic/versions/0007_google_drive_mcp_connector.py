"""Google Drive MCP Connector schema (Sprint 9).

Creates:
- google_drive_connections
- google_drives
- google_drive_folders
- google_drive_file_sync
- google_drive_sync_history
- google_drive_webhooks
- google_drive_metrics
- All RLS policies for the multi-tenant tables above.
- Indexes for performance and queries.

Per Sprint 9 requirements for Google Drive MCP Connector.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0007_google_drive_mcp_connector"
down_revision: Union[str, None] = "0006_github_mcp_connector"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Multi-tenant tables (have org_id + RLS).
_RLS_TABLES = (
    "google_drive_connections",
    "google_drives",
    "google_drive_folders",
    "google_drive_file_sync",
    "google_drive_sync_history",
    "google_drive_metrics",
)

# Non-multi-tenant tables (webhook configurations).
_NON_RLS_TABLES = (
    "google_drive_webhooks",
)


def upgrade() -> None:
    # ----------------------------------------------------------------------
    # Create Enums
    # ----------------------------------------------------------------------
    # Idempotent: a previous partial upgrade may have left the types in place.
    # Catch duplicate_object (SQLSTATE 42710) so re-running ``alembic upgrade``
    # against an unclean DB is safe.
    op.execute(
        "DO $$ BEGIN "
        "CREATE TYPE google_drive_connection_status AS ENUM ('active', 'inactive', 'expired', 'error'); "
        "EXCEPTION WHEN duplicate_object THEN NULL; END $$;"
    )
    op.execute(
        "DO $$ BEGIN "
        "CREATE TYPE google_drive_type AS ENUM ('my_drive', 'shared_drive'); "
        "EXCEPTION WHEN duplicate_object THEN NULL; END $$;"
    )
    op.execute(
        "DO $$ BEGIN "
        "CREATE TYPE google_drive_sync_status AS ENUM ('pending', 'running', 'success', 'failed', 'cancelled', 'partial'); "
        "EXCEPTION WHEN duplicate_object THEN NULL; END $$;"
    )
    
    # ----------------------------------------------------------------------
    # google_drive_connections - Google Drive OAuth connections
    # ----------------------------------------------------------------------
    op.create_table(
        "google_drive_connections",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
        ),
        sa.Column(
            "org_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("google_user_id", sa.String(255), nullable=False, index=True),
        sa.Column("google_email", sa.String(255), nullable=False),
        sa.Column("google_name", sa.String(255), nullable=False),
        sa.Column("google_picture_url", sa.String(512), nullable=True),
        sa.Column("access_token", sa.Text(), nullable=False),
        sa.Column("refresh_token", sa.Text(), nullable=False),
        sa.Column(
            "token_expires_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.Column(
            "status",
            postgresql.ENUM("active", "inactive", "expired", "error", name="google_drive_connection_status", create_type=False),
            nullable=False,
            default="active",
            index=True,
        ),
        sa.Column(
            "scopes",
            postgresql.JSONB(),
            default=list,
            nullable=False,
        ),
        sa.Column(
            "last_used_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "last_sync_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column(
            "last_error_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), onupdate=sa.func.now(), nullable=False),
    )
    
    # ----------------------------------------------------------------------
    # google_drives - Google Drive instances (My Drive and Shared Drives)
    # ----------------------------------------------------------------------
    op.create_table(
        "google_drives",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
        ),
        sa.Column(
            "org_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "connection_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("google_drive_connections.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("google_drive_id", sa.String(100), nullable=False, unique=True, index=True),
        sa.Column("drive_name", sa.String(255), nullable=False, index=True),
        sa.Column(
            "drive_type",
            postgresql.ENUM("my_drive", "shared_drive", name="google_drive_type", create_type=False),
            nullable=False,
            index=True,
        ),
        sa.Column("is_active", sa.Boolean(), default=True, nullable=False),
        sa.Column("sync_enabled", sa.Boolean(), default=True, nullable=False),
        sa.Column("auto_sync_enabled", sa.Boolean(), default=True, nullable=False),
        sa.Column("sync_interval_hours", sa.Integer(), default=24, nullable=False),
        sa.Column("created_by_email", sa.String(255), nullable=True),
        sa.Column(
            "created_date",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column("webhook_enabled", sa.Boolean(), default=True, nullable=False),
        sa.Column("start_page_token", sa.String(255), nullable=True),
        sa.Column("last_change_token", sa.String(255), nullable=True),
        sa.Column("last_sync_error", sa.Text(), nullable=True),
        sa.Column(
            "last_sync_error_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "last_sync_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "last_successful_sync_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "next_sync_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), onupdate=sa.func.now(), nullable=False),
    )
    
    # Create indexes for google_drives
    op.create_index(
        "idx_google_drive_org_connection",
        "google_drives",
        ["org_id", "connection_id"],
    )
    op.create_index(
        "idx_google_drive_type_status",
        "google_drives",
        ["drive_type", "is_active"],
    )
    
    # ----------------------------------------------------------------------
    # google_drive_folders - Folders selected for synchronization
    # ----------------------------------------------------------------------
    op.create_table(
        "google_drive_folders",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
        ),
        sa.Column(
            "org_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "drive_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("google_drives.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("google_folder_id", sa.String(100), nullable=False, index=True),
        sa.Column("folder_name", sa.String(255), nullable=False),
        sa.Column("folder_path", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), default=True, nullable=False),
        sa.Column("sync_enabled", sa.Boolean(), default=True, nullable=False),
        sa.Column(
            "sync_status",
            postgresql.ENUM("pending", "running", "success", "failed", "cancelled", "partial", name="google_drive_sync_status", create_type=False),
            nullable=False,
            default="pending",
            index=True,
        ),
        sa.Column("total_files", sa.Integer(), default=0, nullable=False),
        sa.Column("synced_files", sa.Integer(), default=0, nullable=False),
        sa.Column("failed_files", sa.Integer(), default=0, nullable=False),
        sa.Column(
            "last_sync_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "last_successful_sync_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "sync_file_types",
            postgresql.JSONB(),
            default=list,
            nullable=False,
        ),
        sa.Column("last_sync_error", sa.Text(), nullable=True),
        sa.Column(
            "last_sync_error_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column("created_by_email", sa.String(255), nullable=True),
        sa.Column(
            "created_date",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "modified_date",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), onupdate=sa.func.now(), nullable=False),
    )
    
    # Create indexes for google_drive_folders
    op.create_index(
        "idx_google_folder_drive_sync",
        "google_drive_folders",
        ["drive_id", "sync_status"],
    )
    op.create_index(
        "idx_google_folder_google_id",
        "google_drive_folders",
        ["google_folder_id", "drive_id"],
    )
    
    # ----------------------------------------------------------------------
    # google_drive_file_sync - File synchronization state tracking
    # ----------------------------------------------------------------------
    op.create_table(
        "google_drive_file_sync",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
        ),
        sa.Column(
            "org_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "folder_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("google_drive_folders.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("google_file_id", sa.String(100), nullable=False, index=True),
        sa.Column("file_name", sa.String(255), nullable=False),
        sa.Column("file_type", sa.String(50), nullable=False, index=True),
        sa.Column("mime_type", sa.String(100), nullable=False),
        sa.Column("file_size", sa.Integer(), default=0, nullable=False),
        sa.Column("google_version_id", sa.String(100), nullable=False),
        sa.Column("md5_checksum", sa.String(100), nullable=True),
        sa.Column(
            "docintel_document_id",
            postgresql.UUID(as_uuid=True),
            nullable=True,
            index=True,
        ),
        sa.Column(
            "sync_status",
            postgresql.ENUM("pending", "running", "success", "failed", "cancelled", "partial", name="google_drive_sync_status", create_type=False),
            nullable=False,
            default="pending",
            index=True,
        ),
        sa.Column(
            "last_sync_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "last_successful_sync_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "downloaded_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column("download_attempts", sa.Integer(), default=0, nullable=False),
        sa.Column("last_sync_error", sa.Text(), nullable=True),
        sa.Column(
            "last_sync_error_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column("created_by_email", sa.String(255), nullable=True),
        sa.Column(
            "created_date",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column("modified_by_email", sa.String(255), nullable=True),
        sa.Column(
            "modified_date",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "last_webhook_event_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column("last_webhook_event_type", sa.String(50), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), onupdate=sa.func.now(), nullable=False),
    )
    
    # Create indexes for google_drive_file_sync
    op.create_index(
        "idx_google_file_folder_sync",
        "google_drive_file_sync",
        ["folder_id", "sync_status"],
    )
    op.create_index(
        "idx_google_file_google_id",
        "google_drive_file_sync",
        ["google_file_id", "folder_id"],
    )
    op.create_index(
        "idx_google_file_docintel_id",
        "google_drive_file_sync",
        ["docintel_document_id"],
    )
    
    # ----------------------------------------------------------------------
    # google_drive_sync_history - Synchronization history tracking
    # ----------------------------------------------------------------------
    op.create_table(
        "google_drive_sync_history",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
        ),
        sa.Column(
            "org_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "drive_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("google_drives.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "folder_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("google_drive_folders.id", ondelete="CASCADE"),
            nullable=True,
            index=True,
        ),
        sa.Column("sync_type", sa.String(20), nullable=False, index=True),
        sa.Column(
            "status",
            postgresql.ENUM("pending", "running", "success", "failed", "cancelled", "partial", name="google_drive_sync_status", create_type=False),
            nullable=False,
            default="pending",
            index=True,
        ),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "completed_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column("duration_seconds", sa.Integer(), nullable=True),
        sa.Column("files_processed", sa.Integer(), default=0, nullable=False),
        sa.Column("files_succeeded", sa.Integer(), default=0, nullable=False),
        sa.Column("files_failed", sa.Integer(), default=0, nullable=False),
        sa.Column("files_skipped", sa.Integer(), default=0, nullable=False),
        sa.Column(
            "content_stats",
            postgresql.JSONB(),
            default=dict,
            nullable=False,
        ),
        sa.Column("triggered_by", sa.String(50), nullable=True),
        sa.Column(
            "triggered_by_user_id",
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
        sa.Column("webhook_event_id", sa.String(100), nullable=True),
        sa.Column("start_page_token", sa.String(255), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("error_details", postgresql.JSONB(), nullable=True),
        sa.Column("retry_count", sa.Integer(), default=0, nullable=False),
        sa.Column("is_retry", sa.Boolean(), default=False, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), onupdate=sa.func.now(), nullable=False),
    )
    
    # Create indexes for google_drive_sync_history
    op.create_index(
        "idx_google_sync_drive_status",
        "google_drive_sync_history",
        ["drive_id", "status"],
    )
    op.create_index(
        "idx_google_sync_folder_status",
        "google_drive_sync_history",
        ["folder_id", "status"],
    )
    op.create_index(
        "idx_google_sync_type_status",
        "google_drive_sync_history",
        ["sync_type", "status"],
    )
    op.create_index(
        "idx_google_sync_started_at",
        "google_drive_sync_history",
        ["started_at"],
    )
    
    # ----------------------------------------------------------------------
    # google_drive_webhooks - Webhook configuration and tracking
    # ----------------------------------------------------------------------
    op.create_table(
        "google_drive_webhooks",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
        ),
        sa.Column(
            "connection_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("google_drive_connections.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "drive_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("google_drives.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
            index=True,
        ),
        sa.Column("webhook_id", sa.String(100), nullable=True, unique=True),
        sa.Column("webhook_url", sa.String(512), nullable=False),
        sa.Column("webhook_channel_id", sa.String(100), nullable=True),
        sa.Column("webhook_channel_token", sa.String(100), nullable=True),
        sa.Column("resource_id", sa.String(100), nullable=True),
        sa.Column("resource_uri", sa.String(512), nullable=True),
        sa.Column(
            "events",
            postgresql.JSONB(),
            default=list,
            nullable=False,
        ),
        sa.Column(
            "expiration",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column("is_active", sa.Boolean(), default=True, nullable=False),
        sa.Column(
            "last_notification_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column("last_notification_status", sa.String(20), nullable=True),
        sa.Column("total_notifications", sa.Integer(), default=0, nullable=False),
        sa.Column("successful_notifications", sa.Integer(), default=0, nullable=False),
        sa.Column("failed_notifications", sa.Integer(), default=0, nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column(
            "last_error_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), onupdate=sa.func.now(), nullable=False),
    )
    
    # ----------------------------------------------------------------------
    # google_drive_metrics - Integration metrics tracking
    # ----------------------------------------------------------------------
    op.create_table(
        "google_drive_metrics",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
        ),
        sa.Column(
            "org_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "metric_date",
            sa.DateTime(timezone=True),
            nullable=False,
            index=True,
        ),
        sa.Column("metric_hour", sa.Integer(), nullable=True),
        sa.Column("active_connections", sa.Integer(), default=0, nullable=False),
        sa.Column("total_connections", sa.Integer(), default=0, nullable=False),
        sa.Column("active_drives", sa.Integer(), default=0, nullable=False),
        sa.Column("total_drives", sa.Integer(), default=0, nullable=False),
        sa.Column("my_drive_count", sa.Integer(), default=0, nullable=False),
        sa.Column("shared_drive_count", sa.Integer(), default=0, nullable=False),
        sa.Column("active_folders", sa.Integer(), default=0, nullable=False),
        sa.Column("total_folders", sa.Integer(), default=0, nullable=False),
        sa.Column("syncs_completed", sa.Integer(), default=0, nullable=False),
        sa.Column("syncs_failed", sa.Integer(), default=0, nullable=False),
        sa.Column("syncs_cancelled", sa.Integer(), default=0, nullable=False),
        sa.Column("initial_syncs", sa.Integer(), default=0, nullable=False),
        sa.Column("incremental_syncs", sa.Integer(), default=0, nullable=False),
        sa.Column("webhook_syncs", sa.Integer(), default=0, nullable=False),
        sa.Column("files_indexed", sa.Integer(), default=0, nullable=False),
        sa.Column("files_failed", sa.Integer(), default=0, nullable=False),
        sa.Column("files_updated", sa.Integer(), default=0, nullable=False),
        sa.Column("avg_sync_duration_seconds", sa.Integer(), nullable=True),
        sa.Column("avg_webhook_latency_ms", sa.Integer(), nullable=True),
        sa.Column("avg_download_latency_ms", sa.Integer(), nullable=True),
        sa.Column("api_calls_made", sa.Integer(), default=0, nullable=False),
        sa.Column("api_rate_limit_hits", sa.Integer(), default=0, nullable=False),
        sa.Column("webhooks_received", sa.Integer(), default=0, nullable=False),
        sa.Column("webhooks_processed", sa.Integer(), default=0, nullable=False),
        sa.Column("webhooks_failed", sa.Integer(), default=0, nullable=False),
        sa.Column(
            "content_type_stats",
            postgresql.JSONB(),
            default=dict,
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), onupdate=sa.func.now(), nullable=False),
    )
    
    # Create indexes for google_drive_metrics
    op.create_index(
        "idx_google_metrics_org_date",
        "google_drive_metrics",
        ["org_id", "metric_date"],
    )
    op.create_index(
        "idx_google_metrics_date_hour",
        "google_drive_metrics",
        ["metric_date", "metric_hour"],
    )
    
    # ----------------------------------------------------------------------
    # RLS Policies for multi-tenant tables
    # ----------------------------------------------------------------------
    for table in _RLS_TABLES:
        # Enable RLS
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        
        # Create policy for organization isolation
        op.execute(f"""
            CREATE POLICY {table}_org_isolation ON {table}
            USING (org_id = current_setting('app.tenant_id')::uuid)
            WITH CHECK (org_id = current_setting('app.tenant_id')::uuid)
        """)
        
        # Create policy for service accounts (bypass org check)
        op.execute(f"""
            CREATE POLICY {table}_service_account ON {table}
            TO service_account
            USING (true)
            WITH CHECK (true)
        """)


def downgrade() -> None:
    # Drop RLS policies first
    for table in reversed(_RLS_TABLES):
        op.execute(f"DROP POLICY IF EXISTS {table}_service_account ON {table}")
        op.execute(f"DROP POLICY IF EXISTS {table}_org_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    
    # Drop tables in reverse order
    op.drop_table("google_drive_metrics")
    op.drop_table("google_drive_webhooks")
    op.drop_table("google_drive_sync_history")
    op.drop_table("google_drive_file_sync")
    op.drop_table("google_drive_folders")
    op.drop_table("google_drives")
    op.drop_table("google_drive_connections")
    
    # Drop enums
    op.execute("DROP TYPE IF EXISTS google_drive_sync_status")
    op.execute("DROP TYPE IF EXISTS google_drive_type")
    op.execute("DROP TYPE IF EXISTS google_drive_connection_status")