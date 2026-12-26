"""MCP framework and tool runtime schema (Sprint 7).

Creates:
- tools
- tool_permissions
- tool_manifests
- tool_executions
- oauth_tokens
- tool_metrics
- tool_health_status
- All RLS policies for the multi-tenant tables above.
- Indexes for performance and queries.

Per Sprint 7 requirements for MCP Framework & Tool Runtime.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0005_mcp_tool_runtime"
down_revision: Union[str, None] = "0004_ai_generation_engine"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Multi-tenant tables (have org_id + RLS).
_RLS_TABLES = (
    "tools",
    "tool_permissions",
    "tool_executions",
    "oauth_tokens",
    "tool_metrics",
)

# Non-multi-tenant tables (tool manifest cache).
_NON_RLS_TABLES = (
    "tool_manifests",
    "tool_health_status",
)


def upgrade() -> None:
    # ----------------------------------------------------------------------
    # tools - Tool registry
    # ----------------------------------------------------------------------
    op.create_table(
        "tools",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("version", sa.String(32), nullable=False, server_default="1.0.0"),
        sa.Column("description", sa.Text, nullable=False),
        sa.Column("category", sa.String(64), nullable=False),
        sa.Column("tool_type", sa.String(32), nullable=False),
        sa.Column("endpoint_url", sa.String(512), nullable=True),
        sa.Column("auth_type", sa.String(32), nullable=False, server_default="none"),
        sa.Column("timeout_seconds", sa.Integer, nullable=False, server_default="30"),
        sa.Column("max_retries", sa.Integer, nullable=False, server_default="3"),
        sa.Column("rate_limit_per_minute", sa.Integer, nullable=True),
        sa.Column("enabled", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("requires_approval", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("input_schema", postgresql.JSONB, nullable=False, server_default=sa.text("'{}'")),
        sa.Column("output_schema", postgresql.JSONB, nullable=False, server_default=sa.text("'{}'")),
        sa.Column("capabilities", postgresql.JSONB, nullable=False, server_default=sa.text("'[]'")),
        sa.Column("configuration", postgresql.JSONB, nullable=False, server_default=sa.text("'{}'")),
        sa.Column("metadata", postgresql.JSONB, nullable=False, server_default=sa.text("'{}'")),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("org_id", "name", "version", name="uq_tools_org_name_version"),
        sa.Index("ix_tools_org_id", "org_id"),
        sa.Index("ix_tools_name", "name"),
        sa.Index("ix_tools_category", "category"),
        sa.Index("ix_tools_tool_type", "tool_type"),
        sa.Index("ix_tools_enabled", "enabled"),
    )

    # ----------------------------------------------------------------------
    # tool_permissions - Permission mapping
    # ----------------------------------------------------------------------
    op.create_table(
        "tool_permissions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tool_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("role_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("permission_level", sa.String(32), nullable=False),
        sa.Column("granted_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("conditions", postgresql.JSONB, nullable=False, server_default=sa.text("'{}'")),
        sa.Column("metadata", postgresql.JSONB, nullable=False, server_default=sa.text("'{}'")),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tool_id"], ["tools.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["role_id"], ["roles.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["granted_by"], ["users.id"], ondelete="SET NULL"),
        sa.Index("ix_tool_permissions_org_id", "org_id"),
        sa.Index("ix_tool_permissions_tool_id", "tool_id"),
        sa.Index("ix_tool_permissions_workspace_id", "workspace_id"),
        sa.Index("ix_tool_permissions_role_id", "role_id"),
        sa.Index("ix_tool_permissions_user_id", "user_id"),
        sa.Index("ix_tool_permissions_permission_level", "permission_level"),
    )

    # ----------------------------------------------------------------------
    # tool_manifests - Tool manifest cache (non-multi-tenant)
    # ----------------------------------------------------------------------
    op.create_table(
        "tool_manifests",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("tool_name", sa.String(128), nullable=False, unique=True),
        sa.Column("manifest_version", sa.String(32), nullable=False),
        sa.Column("schema_version", sa.String(32), nullable=False),
        sa.Column("manifest_data", postgresql.JSONB, nullable=False),
        sa.Column("capabilities", postgresql.JSONB, nullable=False, server_default=sa.text("'[]'")),
        sa.Column("dependencies", postgresql.JSONB, nullable=False, server_default=sa.text("'[]'")),
        sa.Column("validation_rules", postgresql.JSONB, nullable=False, server_default=sa.text("'{}'")),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Index("ix_tool_manifests_tool_name", "tool_name"),
        sa.Index("ix_tool_manifests_is_active", "is_active"),
    )

    # ----------------------------------------------------------------------
    # tool_executions - Tool execution audit logs
    # ----------------------------------------------------------------------
    op.create_table(
        "tool_executions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("tool_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("execution_id", sa.String(128), nullable=False, unique=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("input_data", postgresql.JSONB, nullable=False, server_default=sa.text("'{}'")),
        sa.Column("output_data", postgresql.JSONB, nullable=True),
        sa.Column("error_message", sa.Text, nullable=True),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_ms", sa.Integer, nullable=True),
        sa.Column("retry_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("timeout_seconds", sa.Integer, nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=True),
        sa.Column("ip_address", sa.String(64), nullable=True),
        sa.Column("user_agent", sa.String(512), nullable=True),
        sa.Column("metadata", postgresql.JSONB, nullable=False, server_default=sa.text("'{}'")),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tool_id"], ["tools.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="SET NULL"),
        sa.Index("ix_tool_executions_org_id", "org_id"),
        sa.Index("ix_tool_executions_tool_id", "tool_id"),
        sa.Index("ix_tool_executions_user_id", "user_id"),
        sa.Index("ix_tool_executions_execution_id", "execution_id"),
        sa.Index("ix_tool_executions_status", "status"),
        sa.Index("ix_tool_executions_started_at", "started_at"),
        sa.Index("ix_tool_executions_idempotency_key", "idempotency_key"),
    )

    # ----------------------------------------------------------------------
    # oauth_tokens - OAuth token management
    # ----------------------------------------------------------------------
    op.create_table(
        "oauth_tokens",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tool_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("provider", sa.String(64), nullable=False),
        sa.Column("access_token", sa.Text, nullable=False),
        sa.Column("refresh_token", sa.Text, nullable=True),
        sa.Column("token_type", sa.String(32), nullable=False, server_default="Bearer"),
        sa.Column("scope", sa.Text, nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("refresh_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_encrypted", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("status", sa.String(32), nullable=False, server_default="active"),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("metadata", postgresql.JSONB, nullable=False, server_default=sa.text("'{}'")),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tool_id"], ["tools.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="SET NULL"),
        sa.Index("ix_oauth_tokens_org_id", "org_id"),
        sa.Index("ix_oauth_tokens_tool_id", "tool_id"),
        sa.Index("ix_oauth_tokens_user_id", "user_id"),
        sa.Index("ix_oauth_tokens_provider", "provider"),
        sa.Index("ix_oauth_tokens_status", "status"),
        sa.Index("ix_oauth_tokens_expires_at", "expires_at"),
    )

    # ----------------------------------------------------------------------
    # tool_metrics - Tool performance metrics
    # ----------------------------------------------------------------------
    op.create_table(
        "tool_metrics",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("tool_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("metric_type", sa.String(64), nullable=False),
        sa.Column("metric_value", sa.Numeric(20, 4), nullable=False),
        sa.Column("metric_unit", sa.String(32), nullable=True),
        sa.Column("metric_dimensions", postgresql.JSONB, nullable=False, server_default=sa.text("'{}'")),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tool_id"], ["tools.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="SET NULL"),
        sa.Index("ix_tool_metrics_org_id", "org_id"),
        sa.Index("ix_tool_metrics_tool_id", "tool_id"),
        sa.Index("ix_tool_metrics_metric_type", "metric_type"),
        sa.Index("ix_tool_metrics_collected_at", "collected_at"),
        sa.Index("ix_tool_metrics_workspace_id", "workspace_id"),
    )

    # ----------------------------------------------------------------------
    # tool_health_status - Tool health monitoring (non-multi-tenant)
    # ----------------------------------------------------------------------
    op.create_table(
        "tool_health_status",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("tool_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("health_status", sa.String(32), nullable=False, server_default="unknown"),
        sa.Column("last_check_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("uptime_percentage", sa.Numeric(5, 2), nullable=True),
        sa.Column("avg_response_time_ms", sa.Integer, nullable=True),
        sa.Column("success_rate", sa.Numeric(5, 2), nullable=True),
        sa.Column("error_count_last_hour", sa.Integer, nullable=False, server_default="0"),
        sa.Column("last_error_message", sa.Text, nullable=True),
        sa.Column("consecutive_failures", sa.Integer, nullable=False, server_default="0"),
        sa.Column("is_healthy", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("health_check_data", postgresql.JSONB, nullable=False, server_default=sa.text("'{}'")),
        sa.ForeignKeyConstraint(["tool_id"], ["tools.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("tool_id", name="uq_tool_health_status_tool_id"),
        sa.Index("ix_tool_health_status_health_status", "health_status"),
        sa.Index("ix_tool_health_status_is_healthy", "is_healthy"),
        sa.Index("ix_tool_health_status_last_check_at", "last_check_at"),
    )

    # ----------------------------------------------------------------------
    # RLS Policies for multi-tenant tables
    # ----------------------------------------------------------------------
    for table_name in _RLS_TABLES:
        # Enable RLS
        op.execute(f"ALTER TABLE {table_name} ENABLE ROW LEVEL SECURITY")

        # Create policy: users can access rows from their org
        op.execute(f"""
            CREATE POLICY {table_name}_org_isolation ON {table_name}
            USING (org_id = current_setting('app.tenant_id')::uuid)
        """)

        # Create policy: service role can bypass
        op.execute(f"""
            CREATE POLICY {table_name}_service_bypass ON {table_name}
            TO service_role
            USING (true)
        """)

    # ----------------------------------------------------------------------
    # Performance indexes
    # ----------------------------------------------------------------------
    # Tool discovery by category and type
    op.create_index(
        "idx_tools_category_type_enabled",
        "tools",
        ["category", "tool_type", "enabled"]
    )

    # Permission lookup by tool and role/user
    op.create_index(
        "idx_tool_permissions_tool_role_level",
        "tool_permissions",
        ["tool_id", "role_id", "permission_level"]
    )

    op.create_index(
        "idx_tool_permissions_tool_user_level",
        "tool_permissions",
        ["tool_id", "user_id", "permission_level"]
    )

    # Execution lookup by tool and time range
    op.create_index(
        "idx_tool_executions_tool_started_status",
        "tool_executions",
        ["tool_id", "started_at", "status"]
    )

    # OAuth token lookup by provider and user
    op.create_index(
        "idx_oauth_tokens_provider_user_status",
        "oauth_tokens",
        ["provider", "user_id", "status"]
    )

    # Metrics aggregation by tool and time
    op.create_index(
        "idx_tool_metrics_tool_type_collected",
        "tool_metrics",
        ["tool_id", "metric_type", "collected_at"]
    )


def downgrade() -> None:
    # ----------------------------------------------------------------------
    # Drop performance indexes
    # ----------------------------------------------------------------------
    op.drop_index("idx_tool_metrics_tool_type_collected", "tool_metrics")
    op.drop_index("idx_oauth_tokens_provider_user_status", "oauth_tokens")
    op.drop_index("idx_tool_executions_tool_started_status", "tool_executions")
    op.drop_index("idx_tool_permissions_tool_user_level", "tool_permissions")
    op.drop_index("idx_tool_permissions_tool_role_level", "tool_permissions")
    op.drop_index("idx_tools_category_type_enabled", "tools")

    # ----------------------------------------------------------------------
    # Drop RLS policies
    # ----------------------------------------------------------------------
    for table_name in reversed(_RLS_TABLES):
        op.execute(f"DROP POLICY IF EXISTS {table_name}_org_isolation ON {table_name}")
        op.execute(f"DROP POLICY IF EXISTS {table_name}_service_bypass ON {table_name}")
        op.execute(f"ALTER TABLE {table_name} DISABLE ROW LEVEL SECURITY")

    # ----------------------------------------------------------------------
    # Drop tables
    # ----------------------------------------------------------------------
    op.drop_table("tool_health_status")
    op.drop_table("tool_metrics")
    op.drop_table("oauth_tokens")
    op.drop_table("tool_executions")
    op.drop_table("tool_manifests")
    op.drop_table("tool_permissions")
    op.drop_table("tools")