"""Admin models — API Keys, Feature Flags, Quotas, Usage Metrics, Cost Tracking, Alerts, System Health.

Sprint 16 — Enterprise Administration & Operations Platform.
"""

from __future__ import annotations

import uuid
from datetime import datetime, date
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from docintel_api.kernel.db.base import (
    Base,
    OrgScopedMixin,
    TimestampMixin,
    UUIDv7PrimaryKeyMixin,
)


class APIKey(Base, OrgScopedMixin, UUIDv7PrimaryKeyMixin, TimestampMixin):
    """API key for programmatic access to DocIntel APIs."""

    __tablename__ = "api_keys"

    user_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    key_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    key_prefix: Mapped[str] = mapped_column(String(8), nullable=False)
    scopes: Mapped[list[str]] = mapped_column(
        ARRAY(String(64)), nullable=False
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    usage_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_api_keys_org_user", "org_id", "user_id"),
        Index("ix_api_keys_key_hash", "key_hash", unique=True),
    )


class FeatureFlag(Base, UUIDv7PrimaryKeyMixin, TimestampMixin):
    """Feature flag for controlling feature availability."""

    __tablename__ = "feature_flags"

    org_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )  # NULL means global flag
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(String(512), nullable=True)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    target_type: Mapped[str] = mapped_column(
        String(32), default="all", nullable=False
    )  # all | orgs | users | workspaces
    target_ids: Mapped[list[uuid.UUID] | None] = mapped_column(
        ARRAY(PG_UUID(as_uuid=True)), nullable=True
    )
    rollout_percentage: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)

    __table_args__ = (
        Index("ix_feature_flags_org_name", "org_id", "name"),
        Index("ix_feature_flags_name", "name"),
    )


class Quota(Base, UUIDv7PrimaryKeyMixin, TimestampMixin):
    """Quota limits for organizations and workspaces."""

    __tablename__ = "quotas"

    org_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )  # NULL means global quota
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    quota_type: Mapped[str] = mapped_column(String(32), nullable=False)  # api_requests | storage | connectors | ai_requests | agent_executions
    limit_value: Mapped[int] = mapped_column(BigInteger, nullable=False)
    period: Mapped[str] = mapped_column(String(32), default="monthly", nullable=False)  # hourly | daily | weekly | monthly | yearly
    current_usage: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    reset_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    alert_threshold: Mapped[int] = mapped_column(Integer, default=80, nullable=False)  # percentage
    alert_sent: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    __table_args__ = (
        Index("ix_quotas_org_workspace_type", "org_id", "workspace_id", "quota_type"),
        Index("ix_quotas_reset_at", "reset_at"),
    )


class UsageMetrics(Base, UUIDv7PrimaryKeyMixin):
    """Usage metrics for analytics and monitoring."""

    __tablename__ = "usage_metrics"

    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    org_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    metric_type: Mapped[str] = mapped_column(String(32), nullable=False)  # api_request | ai_request | token_usage | storage | sync | search
    metric_value: Mapped[int] = mapped_column(BigInteger, nullable=False)
    metric_unit: Mapped[str | None] = mapped_column(String(32), nullable=True)  # requests | tokens | bytes | milliseconds
    resource_type: Mapped[str | None] = mapped_column(String(64), nullable=True)  # connector | model | endpoint
    resource_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    extra_metadata: Mapped[dict | None] = mapped_column(
        "metadata", JSONB, nullable=True
    )

    __table_args__ = (
        Index("ix_usage_metrics_org_timestamp", "org_id", "timestamp"),
        Index("ix_usage_metrics_workspace_timestamp", "workspace_id", "timestamp"),
        Index("ix_usage_metrics_type_timestamp", "metric_type", "timestamp"),
    )


class CostTracking(Base, UUIDv7PrimaryKeyMixin, TimestampMixin):
    """Cost tracking for AI providers, connectors, and services."""

    __tablename__ = "cost_tracking"

    org_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    cost_type: Mapped[str] = mapped_column(String(32), nullable=False)  # ai_tokens | api_calls | storage | connector | compute
    provider: Mapped[str] = mapped_column(String(32), nullable=False)  # openai | anthropic | github | google | aws
    service: Mapped[str | None] = mapped_column(String(64), nullable=True)  # gpt-4 | claude-3 | github-api | drive-api
    usage_quantity: Mapped[int] = mapped_column(BigInteger, nullable=False)
    usage_unit: Mapped[str | None] = mapped_column(String(32), nullable=True)  # tokens | requests | bytes | seconds
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(10, 6), nullable=False)
    total_cost: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="USD", nullable=False)
    period_start: Mapped[date] = mapped_column(Date, nullable=False)
    period_end: Mapped[date] = mapped_column(Date, nullable=False)
    extra_metadata: Mapped[dict | None] = mapped_column(
        "metadata", JSONB, nullable=True
    )

    __table_args__ = (
        Index("ix_cost_tracking_org_period", "org_id", "period_start", "period_end"),
        Index("ix_cost_tracking_type_provider", "cost_type", "provider"),
    )


class Alert(Base, UUIDv7PrimaryKeyMixin, TimestampMixin):
    """System alerts for monitoring and notifications."""

    __tablename__ = "alerts"

    org_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )  # NULL means system-wide alert
    alert_type: Mapped[str] = mapped_column(String(32), nullable=False)  # quota_exceeded | system_down | high_latency | security | budget_exceeded
    severity: Mapped[str] = mapped_column(String(16), default="info", nullable=False)  # info | warning | error | critical
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="open", nullable=False)  # open | acknowledged | resolved
    source: Mapped[str | None] = mapped_column(String(64), nullable=True)  # api | worker | connector | monitoring
    source_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    extra_metadata: Mapped[dict | None] = mapped_column(
        "metadata", JSONB, nullable=True
    )
    acknowledged_by: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_by: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_comment: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        Index("ix_alerts_org_status", "org_id", "status"),
        Index("ix_alerts_type_severity", "alert_type", "severity"),
        Index("ix_alerts_created_at", "created_at"),
    )


class SystemHealth(Base, UUIDv7PrimaryKeyMixin):
    """System health metrics for monitoring."""

    __tablename__ = "system_health"

    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    component: Mapped[str] = mapped_column(String(64), nullable=False)  # api | worker | database | redis | connector | mcp_runtime
    component_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False)  # healthy | degraded | unhealthy | unknown
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_rate: Mapped[Decimal | None] = mapped_column(Numeric(5, 4), nullable=True)
    throughput: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cpu_usage: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    memory_usage: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    disk_usage: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    extra_metadata: Mapped[dict | None] = mapped_column(
        "metadata", JSONB, nullable=True
    )

    __table_args__ = (
        Index("ix_system_health_component_timestamp", "component", "timestamp"),
        Index("ix_system_health_status_timestamp", "status", "timestamp"),
    )