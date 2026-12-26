"""GitHub MCP Connector schema (Sprint 8).

Creates:
- github_connections
- github_repositories
- github_sync_history
- github_webhooks
- github_metrics
- All RLS policies for the multi-tenant tables above.
- Indexes for performance and queries.

Per Sprint 8 requirements for GitHub MCP Connector.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0006_github_mcp_connector"
down_revision: Union[str, None] = "0005_mcp_tool_runtime"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Multi-tenant tables (have org_id + RLS).
_RLS_TABLES = (
    "github_connections",
    "github_repositories",
    "github_sync_history",
    "github_metrics",
)

# Non-multi-tenant tables (webhook configurations).
_NON_RLS_TABLES = (
    "github_webhooks",
)


def upgrade() -> None:
    # ----------------------------------------------------------------------
    # github_connections - GitHub OAuth connections
    # ----------------------------------------------------------------------
    op.create_table(
        "github_connections",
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
        sa.Column("github_user_id", sa.Integer(), nullable=False, index=True),
        sa.Column("github_username", sa.String(255), nullable=False),
        sa.Column("github_email", sa.String(255), nullable=True),
        sa.Column("access_token", sa.Text(), nullable=False),
        sa.Column("refresh_token", sa.Text(), nullable=True),
        sa.Column(
            "token_expires_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "status",
            sa.Enum("active", "inactive", "expired", "error", name="github_connection_status"),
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
    # github_repositories - Repository synchronization tracking
    # ----------------------------------------------------------------------
    op.create_table(
        "github_repositories",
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
            sa.ForeignKey("github_connections.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "github_repository_id",
            sa.Integer(),
            nullable=False,
            unique=True,
            index=True,
        ),
        sa.Column("repository_name", sa.String(255), nullable=False, index=True),
        sa.Column(
            "repository_full_name",
            sa.String(255),
            nullable=False,
            unique=True,
            index=True,
        ),
        sa.Column("repository_url", sa.String(512), nullable=False),
        sa.Column("default_branch", sa.String(100), default="main", nullable=False),
        sa.Column(
            "sync_branches",
            postgresql.JSONB(),
            default=list,
            nullable=False,
        ),
        sa.Column("is_active", sa.Boolean(), default=True, nullable=False),
        sa.Column("sync_enabled", sa.Boolean(), default=True, nullable=False),
        sa.Column("auto_sync_enabled", sa.Boolean(), default=True, nullable=False),
        sa.Column(
            "sync_content_types",
            postgresql.JSONB(),
            default=list,
            nullable=False,
        ),
        sa.Column(
            "sync_status",
            sa.Enum("pending", "running", "success", "failed", "cancelled", name="github_sync_status"),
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
            "next_sync_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column("total_files", sa.Integer(), default=0, nullable=False),
        sa.Column("synced_files", sa.Integer(), default=0, nullable=False),
        sa.Column("failed_files", sa.Integer(), default=0, nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("language", sa.String(50), nullable=True),
        sa.Column("stargazers_count", sa.Integer(), default=0, nullable=False),
        sa.Column("forks_count", sa.Integer(), default=0, nullable=False),
        sa.Column("open_issues_count", sa.Integer(), default=0, nullable=False),
        sa.Column("is_private", sa.Boolean(), default=False, nullable=False),
        sa.Column("webhook_enabled", sa.Boolean(), default=True, nullable=False),
        sa.Column("webhook_secret", sa.String(100), nullable=True),
        sa.Column("last_sync_error", sa.Text(), nullable=True),
        sa.Column(
            "last_sync_error_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column("sync_interval_hours", sa.Integer(), default=24, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), onupdate=sa.func.now(), nullable=False),
    )
    
    # Create indexes for github_repositories
    op.create_index(
        "idx_github_repo_org_connection",
        "github_repositories",
        ["org_id", "connection_id"],
    )
    op.create_index(
        "idx_github_repo_sync_status",
        "github_repositories",
        ["sync_status", "is_active"],
    )
    
    # ----------------------------------------------------------------------
    # github_sync_history - Synchronization history tracking
    # ----------------------------------------------------------------------
    op.create_table(
        "github_sync_history",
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
            "repository_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("github_repositories.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("sync_type", sa.String(20), nullable=False, index=True),
        sa.Column(
            "status",
            sa.Enum("pending", "running", "success", "failed", "cancelled", name="github_sync_status"),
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
        sa.Column("branch", sa.String(100), nullable=True),
        sa.Column("commit_sha", sa.String(100), nullable=True),
        sa.Column("commit_message", sa.Text(), nullable=True),
        sa.Column("triggered_by", sa.String(50), nullable=True),
        sa.Column(
            "triggered_by_user_id",
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
        sa.Column("webhook_event_id", sa.String(100), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("error_details", postgresql.JSONB(), nullable=True),
        sa.Column("retry_count", sa.Integer(), default=0, nullable=False),
        sa.Column("is_retry", sa.Boolean(), default=False, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), onupdate=sa.func.now(), nullable=False),
    )
    
    # Create indexes for github_sync_history
    op.create_index(
        "idx_github_sync_repo_status",
        "github_sync_history",
        ["repository_id", "status"],
    )
    op.create_index(
        "idx_github_sync_type_status",
        "github_sync_history",
        ["sync_type", "status"],
    )
    op.create_index(
        "idx_github_sync_started_at",
        "github_sync_history",
        ["started_at"],
    )
    
    # ----------------------------------------------------------------------
    # github_webhooks - Webhook configuration and tracking
    # ----------------------------------------------------------------------
    op.create_table(
        "github_webhooks",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
        ),
        sa.Column(
            "connection_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("github_connections.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "repository_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("github_repositories.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
            index=True,
        ),
        sa.Column("webhook_id", sa.Integer(), nullable=True, unique=True),
        sa.Column("webhook_url", sa.String(512), nullable=False),
        sa.Column("webhook_secret", sa.String(100), nullable=False),
        sa.Column(
            "events",
            postgresql.JSONB(),
            default=list,
            nullable=False,
        ),
        sa.Column("is_active", sa.Boolean(), default=True, nullable=False),
        sa.Column(
            "last_delivery_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column("last_delivery_status", sa.String(20), nullable=True),
        sa.Column("total_deliveries", sa.Integer(), default=0, nullable=False),
        sa.Column("successful_deliveries", sa.Integer(), default=0, nullable=False),
        sa.Column("failed_deliveries", sa.Integer(), default=0, nullable=False),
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
    # github_metrics - Integration metrics tracking
    # ----------------------------------------------------------------------
    op.create_table(
        "github_metrics",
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
        sa.Column("active_repositories", sa.Integer(), default=0, nullable=False),
        sa.Column("total_repositories", sa.Integer(), default=0, nullable=False),
        sa.Column("syncs_completed", sa.Integer(), default=0, nullable=False),
        sa.Column("syncs_failed", sa.Integer(), default=0, nullable=False),
        sa.Column("syncs_cancelled", sa.Integer(), default=0, nullable=False),
        sa.Column("files_indexed", sa.Integer(), default=0, nullable=False),
        sa.Column("files_failed", sa.Integer(), default=0, nullable=False),
        sa.Column("avg_sync_duration_seconds", sa.Integer(), nullable=True),
        sa.Column("avg_webhook_latency_ms", sa.Integer(), nullable=True),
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
    
    # Create indexes for github_metrics
    op.create_index(
        "idx_github_metrics_org_date",
        "github_metrics",
        ["org_id", "metric_date"],
    )
    op.create_index(
        "idx_github_metrics_date_hour",
        "github_metrics",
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
    op.drop_table("github_metrics")
    op.drop_table("github_webhooks")
    op.drop_table("github_sync_history")
    op.drop_table("github_repositories")
    op.drop_table("github_connections")
    
    # Drop enums
    op.execute("DROP TYPE IF EXISTS github_sync_status")
    op.execute("DROP TYPE IF EXISTS github_connection_status")