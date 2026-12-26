"""Add admin platform tables.

Sprint 16 - Enterprise Administration & Operations Platform.
Creates:
- api_keys (API key management)
- feature_flags (Feature flag management)
- quotas (Organization and workspace quotas)
- usage_metrics (Usage tracking for analytics)
- cost_tracking (Cost tracking per provider/connector)
- alerts (System alerts and notifications)
- system_health (System health metrics)
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0016_admin_platform"
down_revision: str = "0015_jira_confluence"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    # ----------------------------------------------------------------------
    # API Keys
    # ----------------------------------------------------------------------
    op.create_table(
        "api_keys",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column(
            "org_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("key_hash", sa.String(128), nullable=False, unique=True),
        sa.Column("key_prefix", sa.String(8), nullable=False),
        sa.Column("scopes", postgresql.ARRAY(sa.String(64)), nullable=False),
        sa.Column("is_active", sa.Boolean(), default=True, nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("usage_count", sa.Integer(), default=0, nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Index("ix_api_keys_org_user", "org_id", "user_id"),
        sa.Index("ix_api_keys_key_hash", "key_hash", unique=True),
    )

    # ----------------------------------------------------------------------
    # Feature Flags
    # ----------------------------------------------------------------------
    op.create_table(
        "feature_flags",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column(
            "org_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=True,
            index=True,
        ),  # NULL means global flag
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("description", sa.String(512), nullable=True),
        sa.Column("is_enabled", sa.Boolean(), default=False, nullable=False),
        sa.Column("target_type", sa.String(32), default="all", nullable=False),  # all | orgs | users | workspaces
        sa.Column("target_ids", postgresql.ARRAY(postgresql.UUID(as_uuid=True)), nullable=True),
        sa.Column("rollout_percentage", sa.Integer(), default=0, nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Index("ix_feature_flags_org_name", "org_id", "name"),
        sa.Index("ix_feature_flags_name", "name"),
        sa.UniqueConstraint("org_id", "name", name="uq_feature_flags_org_name"),
    )

    # ----------------------------------------------------------------------
    # Quotas
    # ----------------------------------------------------------------------
    op.create_table(
        "quotas",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column(
            "org_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=True,
            index=True,
        ),  # NULL means global quota
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=True,
            index=True,
        ),
        sa.Column("quota_type", sa.String(32), nullable=False),  # api_requests | storage | connectors | ai_requests | agent_executions
        sa.Column("limit_value", sa.BigInteger(), nullable=False),
        sa.Column("period", sa.String(32), default="monthly", nullable=False),  # hourly | daily | weekly | monthly | yearly
        sa.Column("current_usage", sa.BigInteger(), default=0, nullable=False),
        sa.Column("reset_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_active", sa.Boolean(), default=True, nullable=False),
        sa.Column("alert_threshold", sa.Integer(), default=80, nullable=False),  # percentage
        sa.Column("alert_sent", sa.Boolean(), default=False, nullable=False),
        sa.Index("ix_quotas_org_workspace_type", "org_id", "workspace_id", "quota_type"),
        sa.Index("ix_quotas_reset_at", "reset_at"),
    )

    # ----------------------------------------------------------------------
    # Usage Metrics
    # ----------------------------------------------------------------------
    op.create_table(
        "usage_metrics",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
        ),
        sa.Column("timestamp", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column(
            "org_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("metric_type", sa.String(32), nullable=False),  # api_request | ai_request | token_usage | storage | sync | search
        sa.Column("metric_value", sa.BigInteger(), nullable=False),
        sa.Column("metric_unit", sa.String(32), nullable=True),  # requests | tokens | bytes | milliseconds
        sa.Column("resource_type", sa.String(64), nullable=True),  # connector | model | endpoint
        sa.Column("resource_id", sa.String(128), nullable=True),
        sa.Column("metadata", postgresql.JSONB, nullable=True),
        sa.Index("ix_usage_metrics_org_timestamp", "org_id", "timestamp"),
        sa.Index("ix_usage_metrics_workspace_timestamp", "workspace_id", "timestamp"),
        sa.Index("ix_usage_metrics_type_timestamp", "metric_type", "timestamp"),
    )

    # ----------------------------------------------------------------------
    # Cost Tracking
    # ----------------------------------------------------------------------
    op.create_table(
        "cost_tracking",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column(
            "org_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("cost_type", sa.String(32), nullable=False),  # ai_tokens | api_calls | storage | connector | compute
        sa.Column("provider", sa.String(32), nullable=False),  # openai | anthropic | github | google | aws
        sa.Column("service", sa.String(64), nullable=True),  # gpt-4 | claude-3 | github-api | drive-api
        sa.Column("usage_quantity", sa.BigInteger(), nullable=False),
        sa.Column("usage_unit", sa.String(32), nullable=True),  # tokens | requests | bytes | seconds
        sa.Column("unit_cost", sa.Numeric(10, 6), nullable=False),
        sa.Column("total_cost", sa.Numeric(12, 4), nullable=False),
        sa.Column("currency", sa.String(3), default="USD", nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("metadata", postgresql.JSONB, nullable=True),
        sa.Index("ix_cost_tracking_org_period", "org_id", "period_start", "period_end"),
        sa.Index("ix_cost_tracking_type_provider", "cost_type", "provider"),
    )

    # ----------------------------------------------------------------------
    # Alerts
    # ----------------------------------------------------------------------
    op.create_table(
        "alerts",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column(
            "org_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=True,
            index=True,
        ),  # NULL means system-wide alert
        sa.Column("alert_type", sa.String(32), nullable=False),  # quota_exceeded | system_down | high_latency | security | budget_exceeded
        sa.Column("severity", sa.String(16), default="info", nullable=False),  # info | warning | error | critical
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("status", sa.String(16), default="open", nullable=False),  # open | acknowledged | resolved
        sa.Column("source", sa.String(64), nullable=True),  # api | worker | connector | monitoring
        sa.Column("source_id", sa.String(128), nullable=True),
        sa.Column("metadata", postgresql.JSONB, nullable=True),
        sa.Column("acknowledged_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolved_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolved_comment", sa.Text(), nullable=True),
        sa.Index("ix_alerts_org_status", "org_id", "status"),
        sa.Index("ix_alerts_type_severity", "alert_type", "severity"),
        sa.Index("ix_alerts_created_at", "created_at"),
    )

    # ----------------------------------------------------------------------
    # System Health
    # ----------------------------------------------------------------------
    op.create_table(
        "system_health",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
        ),
        sa.Column("timestamp", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("component", sa.String(64), nullable=False),  # api | worker | database | redis | connector | mcp_runtime
        sa.Column("component_id", sa.String(128), nullable=True),
        sa.Column("status", sa.String(16), nullable=False),  # healthy | degraded | unhealthy | unknown
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("error_rate", sa.Numeric(5, 4), nullable=True),
        sa.Column("throughput", sa.Integer(), nullable=True),
        sa.Column("cpu_usage", sa.Numeric(5, 2), nullable=True),
        sa.Column("memory_usage", sa.BigInteger(), nullable=True),
        sa.Column("disk_usage", sa.BigInteger(), nullable=True),
        sa.Column("metadata", postgresql.JSONB, nullable=True),
        sa.Index("ix_system_health_component_timestamp", "component", "timestamp"),
        sa.Index("ix_system_health_status_timestamp", "status", "timestamp"),
    )


def downgrade() -> None:
    op.drop_table("system_health")
    op.drop_table("alerts")
    op.drop_table("cost_tracking")
    op.drop_table("usage_metrics")
    op.drop_table("quotas")
    op.drop_table("feature_flags")
    op.drop_table("api_keys")