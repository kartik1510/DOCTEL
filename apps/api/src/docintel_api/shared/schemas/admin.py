"""Admin schemas — API Keys, Feature Flags, Quotas, Usage, Cost, Alerts, System Health, Dashboard.

Sprint 16 — Enterprise Administration & Operations Platform.
"""

from __future__ import annotations

import uuid
from datetime import datetime, date
from decimal import Decimal
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field


# ----------------------------------------------------------------------
# API Keys
# ----------------------------------------------------------------------


class APIKeyCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=255)
    scopes: list[str] = Field(..., min_length=1)
    expires_in_days: Optional[int] = Field(default=None, ge=1, le=365)


class APIKeyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    org_id: uuid.UUID
    user_id: Optional[uuid.UUID]
    name: str
    key_prefix: str
    scopes: list[str]
    is_active: bool
    expires_at: Optional[datetime]
    last_used_at: Optional[datetime]
    usage_count: int
    created_at: datetime
    updated_at: datetime


class APIKeyUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    is_active: Optional[bool] = None
    scopes: Optional[list[str]] = None


class APIKeyResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    api_key: str
    api_key_out: APIKeyOut


# ----------------------------------------------------------------------
# Feature Flags
# ----------------------------------------------------------------------


class FeatureFlagCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=128)
    description: Optional[str] = Field(default=None, max_length=512)
    is_enabled: bool = False
    target_type: str = Field(default="all", pattern="^(all|orgs|users|workspaces)$")
    target_ids: Optional[list[uuid.UUID]] = None
    rollout_percentage: int = Field(default=0, ge=0, le=100)


class FeatureFlagOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    org_id: Optional[uuid.UUID]
    name: str
    description: Optional[str]
    is_enabled: bool
    target_type: str
    target_ids: Optional[list[uuid.UUID]]
    rollout_percentage: int
    created_by: Optional[uuid.UUID]
    created_at: datetime
    updated_at: datetime


class FeatureFlagUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: Optional[str] = Field(default=None, max_length=512)
    is_enabled: Optional[bool] = None
    target_type: Optional[str] = Field(default=None, pattern="^(all|orgs|users|workspaces)$")
    target_ids: Optional[list[uuid.UUID]] = None
    rollout_percentage: Optional[int] = Field(default=None, ge=0, le=100)


class FeatureFlagCheckResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    flag_name: str
    is_enabled: bool
    reason: str


# ----------------------------------------------------------------------
# Quotas
# ----------------------------------------------------------------------


class QuotaCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quota_type: str = Field(
        ...,
        pattern="^(api_requests|storage|connectors|ai_requests|agent_executions)$"
    )
    limit_value: int = Field(..., gt=0)
    period: str = Field(default="monthly", pattern="^(hourly|daily|weekly|monthly|yearly)$")
    alert_threshold: int = Field(default=80, ge=1, le=100)
    workspace_id: Optional[uuid.UUID] = None


class QuotaOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    org_id: Optional[uuid.UUID]
    workspace_id: Optional[uuid.UUID]
    quota_type: str
    limit_value: int
    period: str
    current_usage: int
    reset_at: Optional[datetime]
    is_active: bool
    alert_threshold: int
    alert_sent: bool
    created_at: datetime
    updated_at: datetime


class QuotaUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    limit_value: Optional[int] = Field(default=None, gt=0)
    alert_threshold: Optional[int] = Field(default=None, ge=1, le=100)
    is_active: Optional[bool] = None


class QuotaUsageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quota_id: uuid.UUID
    quota_type: str
    current_usage: int
    limit_value: int
    usage_percentage: float
    is_exceeded: bool
    reset_at: Optional[datetime]


# ----------------------------------------------------------------------
# Usage Metrics
# ----------------------------------------------------------------------


class UsageMetricCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    metric_type: str = Field(..., pattern="^(api_request|ai_request|token_usage|storage|sync|search)$")
    metric_value: int = Field(..., ge=0)
    metric_unit: Optional[str] = None
    resource_type: Optional[str] = None
    resource_id: Optional[str] = None
    workspace_id: Optional[uuid.UUID] = None
    user_id: Optional[uuid.UUID] = None
    metadata: Optional[dict[str, Any]] = None


class UsageMetricOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    timestamp: datetime
    org_id: uuid.UUID
    workspace_id: Optional[uuid.UUID]
    user_id: Optional[uuid.UUID]
    metric_type: str
    metric_value: int
    metric_unit: Optional[str]
    resource_type: Optional[str]
    resource_id: Optional[str]
    metadata: Optional[dict[str, Any]]


class UsageAnalyticsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    metric_type: str
    total_value: int
    unit: Optional[str]
    period_start: datetime
    period_end: datetime
    breakdown_by_resource: list[dict[str, Any]]
    breakdown_by_user: list[dict[str, Any]]
    breakdown_by_workspace: list[dict[str, Any]]
    trend_data: list[dict[str, Any]]


# ----------------------------------------------------------------------
# Cost Tracking
# ----------------------------------------------------------------------


class CostTrackingCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cost_type: str = Field(..., pattern="^(ai_tokens|api_calls|storage|connector|compute)$")
    provider: str = Field(..., min_length=1, max_length=32)
    service: Optional[str] = Field(default=None, max_length=64)
    usage_quantity: int = Field(..., ge=0)
    usage_unit: Optional[str] = None
    unit_cost: Decimal = Field(..., gt=0)
    currency: str = Field(default="USD", min_length=3, max_length=3)
    period_start: date
    period_end: date
    metadata: Optional[dict[str, Any]] = None


class CostTrackingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    org_id: uuid.UUID
    cost_type: str
    provider: str
    service: Optional[str]
    usage_quantity: int
    usage_unit: Optional[str]
    unit_cost: Decimal
    total_cost: Decimal
    currency: str
    period_start: date
    period_end: date
    metadata: Optional[dict[str, Any]]
    created_at: datetime
    updated_at: datetime


class CostAnalyticsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total_cost: Decimal
    currency: str
    period_start: date
    period_end: date
    breakdown_by_type: list[dict[str, Any]]
    breakdown_by_provider: list[dict[str, Any]]
    breakdown_by_service: list[dict[str, Any]]
    trend_data: list[dict[str, Any]]
    forecast: Optional[dict[str, Any]]


class BudgetAlertResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    budget_limit: Decimal
    current_spend: Decimal
    usage_percentage: float
    is_exceeded: bool
    projected_end_of_month: Decimal
    period_start: date
    period_end: date


# ----------------------------------------------------------------------
# Alerts
# ----------------------------------------------------------------------


class AlertCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    alert_type: str = Field(
        ...,
        pattern="^(quota_exceeded|system_down|high_latency|security|budget_exceeded)$"
    )
    severity: str = Field(default="info", pattern="^(info|warning|error|critical)$")
    title: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = None
    source: Optional[str] = None
    source_id: Optional[str] = None
    metadata: Optional[dict[str, Any]] = None


class AlertOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    org_id: Optional[uuid.UUID]
    alert_type: str
    severity: str
    title: str
    description: Optional[str]
    status: str
    source: Optional[str]
    source_id: Optional[str]
    metadata: Optional[dict[str, Any]]
    acknowledged_by: Optional[uuid.UUID]
    acknowledged_at: Optional[datetime]
    resolved_by: Optional[uuid.UUID]
    resolved_at: Optional[datetime]
    resolved_comment: Optional[str]
    created_at: datetime
    updated_at: datetime


class AlertUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Optional[str] = Field(default=None, pattern="^(open|acknowledged|resolved)$")
    resolved_comment: Optional[str] = None


class AlertAcknowledge(BaseModel):
    model_config = ConfigDict(extra="forbid")

    comment: Optional[str] = None


class AlertResolve(BaseModel):
    model_config = ConfigDict(extra="forbid")

    comment: Optional[str] = None


class AlertStatsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total_alerts: int
    open_alerts: int
    acknowledged_alerts: int
    resolved_alerts: int
    critical_alerts: int
    warning_alerts: int
    by_type: dict[str, int]
    by_severity: dict[str, int]


# ----------------------------------------------------------------------
# System Health
# ----------------------------------------------------------------------


class SystemHealthCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    component: str = Field(..., min_length=1, max_length=64)
    component_id: Optional[str] = None
    status: str = Field(..., pattern="^(healthy|degraded|unhealthy|unknown)$")
    latency_ms: Optional[int] = Field(default=None, ge=0)
    error_rate: Optional[Decimal] = Field(default=None, ge=0, le=1)
    throughput: Optional[int] = Field(default=None, ge=0)
    cpu_usage: Optional[Decimal] = Field(default=None, ge=0, le=100)
    memory_usage: Optional[int] = Field(default=None, ge=0)
    disk_usage: Optional[int] = Field(default=None, ge=0)
    metadata: Optional[dict[str, Any]] = None


class SystemHealthOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    timestamp: datetime
    component: str
    component_id: Optional[str]
    status: str
    latency_ms: Optional[int]
    error_rate: Optional[Decimal]
    throughput: Optional[int]
    cpu_usage: Optional[Decimal]
    memory_usage: Optional[int]
    disk_usage: Optional[int]
    metadata: Optional[dict[str, Any]]


class SystemHealthSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    overall_status: str
    components: dict[str, dict[str, Any]]
    last_updated: datetime
    uptime_percentage: Optional[float]


class HealthCheckResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str
    timestamp: datetime
    version: str
    components: dict[str, dict[str, Any]]


# ----------------------------------------------------------------------
# Dashboard
# ----------------------------------------------------------------------


class DashboardStatsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    organizations: dict[str, Any]
    users: dict[str, Any]
    workspaces: dict[str, Any]
    connectors: dict[str, Any]
    api_requests: dict[str, Any]
    ai_requests: dict[str, Any]
    storage: dict[str, Any]
    costs: dict[str, Any]
    alerts: dict[str, Any]


class DashboardActivityResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recent_activities: list[dict[str, Any]]
    top_users: list[dict[str, Any]]
    top_workspaces: list[dict[str, Any]]
    top_connectors: list[dict[str, Any]]


class ConnectorHealthResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    connector_type: str
    connector_id: Optional[str]
    status: str
    last_sync: Optional[datetime]
    sync成功率: float
    error_rate: float
    latency_ms: Optional[int]
    documents_processed: int
    active_connections: int


class WorkerDashboardResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    worker_status: str
    active_tasks: int
    pending_tasks: int
    failed_tasks: int
    queue_depth: int
    avg_processing_time: float
    worker_instances: int
    memory_usage: Optional[int]
    cpu_usage: Optional[Decimal]