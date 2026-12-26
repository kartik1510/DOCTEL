"""Admin routes — Complete administration APIs for Enterprise Administration Platform.

Sprint 16 — Enterprise Administration & Operations Platform.

Implements:
- API Key Management (/v1/admin/api-keys/*)
- Feature Flags (/v1/admin/feature-flags/*)
- Quotas (/v1/admin/quotas/*)
- Usage Analytics (/v1/admin/analytics/usage/*)
- Cost Analytics (/v1/admin/analytics/cost/*)
- Alerts (/v1/admin/alerts/*)
- System Health (/v1/admin/health/*)
- Dashboard (/v1/admin/dashboard/*)
"""

import uuid
from datetime import UTC, datetime, date, timedelta
from decimal import Decimal
from typing import Annotated, Optional, AsyncIterator

from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.kernel.audit import emit as audit_emit
from docintel_api.kernel.auth import resolve_session_principal
from docintel_api.kernel.db.session import session_scope
from docintel_api.kernel.db.tenant import (
    TenantContext,
    current_tenant_id,
    tenant_context_async,
)
from docintel_api.kernel.errors import (
    Conflict,
    NotFound,
    PermissionDenied,
    Unauthenticated,
)
from docintel_api.kernel.log import get_logger
from docintel_api.kernel.security import get_access_token_secret
from docintel_api.modules.admin.services import (
    AlertService,
    APIKeyService,
    CostAnalyticsService,
    DashboardService,
    FeatureFlagService,
    QuotaService,
    SystemHealthService,
    UsageAnalyticsService,
)
from docintel_api.modules.identity.services import SessionService, load_session_with_principal
from docintel_api.modules.orgs.models import UserMembership
from docintel_api.modules.rbac.models import Role
from docintel_api.shared.schemas.admin import (
    APIKeyCreate,
    APIKeyOut,
    APIKeyResponse,
    APIKeyUpdate,
    AlertAcknowledge,
    AlertOut,
    AlertResolve,
    AlertStatsResponse,
    BudgetAlertResponse,
    CostAnalyticsResponse,
    CostTrackingCreate,
    CostTrackingOut,
    DashboardActivityResponse,
    DashboardStatsResponse,
    FeatureFlagCheckResponse,
    FeatureFlagCreate,
    FeatureFlagOut,
    FeatureFlagUpdate,
    HealthCheckResponse,
    QuotaCreate,
    QuotaOut,
    QuotaUpdate,
    QuotaUsageResponse,
    SystemHealthOut,
    SystemHealthSummary,
    UsageAnalyticsResponse as UsageAnalyticsResponseSchema,
    UsageMetricCreate,
    UsageMetricOut,
)
from docintel_api.shared.schemas.auth import SessionPrincipal

logger = get_logger(__name__)

router = APIRouter(prefix="/v1/admin", tags=["admin"])


def _access_token_secret() -> str:
    return get_access_token_secret()


async def get_session() -> AsyncIterator[AsyncSession]:
    async with session_scope() as session:
        yield session


async def require_admin_session(
    session: Annotated[AsyncSession, Depends(get_session)],
    authorization: str | None = Header(default=None),
    cookie_access: str | None = Cookie(default=None, alias="docintel_at"),
) -> SessionPrincipal:
    """Resolve the current session and verify admin permissions.

    Accepts the access token from the ``Authorization: Bearer`` header OR
    the HttpOnly ``docintel_at`` cookie so SPAs (which set cookies on
    login) and API clients (which send Bearer tokens) both work.
    """
    principal = await resolve_session_principal(
        session=session,
        authorization=authorization,
        cookie_access=cookie_access,
    )
    permissions = list(principal.permissions)
    if "admin.read" not in permissions:
        raise PermissionDenied("Admin permissions required")
    # Admin routes return the legacy tuple shape for backwards compat.
    return (principal.user_id, principal.org_id, permissions)


def require_admin_permission(permissions: list[str], permission: str) -> None:
    """Check if user has required admin permission."""
    if permission not in permissions:
        raise PermissionDenied(f"Missing admin permission: {permission}")


# ----------------------------------------------------------------------
# Dashboard Routes
# ----------------------------------------------------------------------


@router.get("/dashboard/stats", response_model=DashboardStatsResponse)
async def get_dashboard_stats(
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_admin_session)],
) -> DashboardStatsResponse:
    """Get dashboard statistics."""
    user_id, org_id, perms = user_id_org_permissions
    require_admin_permission(perms, "admin.dashboard.read")
    
    async with session_scope() as session:
        svc = DashboardService(session)
        stats = await svc.get_dashboard_stats(org_id if "admin.dashboard.org" in perms else None)
        await session.commit()
    
    return DashboardStatsResponse(**stats)


@router.get("/dashboard/activity", response_model=DashboardActivityResponse)
async def get_dashboard_activity(
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_admin_session)],
    limit: int = Query(default=20, ge=1, le=100),
) -> DashboardActivityResponse:
    """Get dashboard activity data."""
    user_id, org_id, perms = user_id_org_permissions
    require_admin_permission(perms, "admin.dashboard.read")
    
    async with session_scope() as session:
        # This is a placeholder - actual implementation would query recent activities
        activity_data = {
            "recent_activities": [],
            "top_users": [],
            "top_workspaces": [],
            "top_connectors": [],
        }
        await session.commit()
    
    return DashboardActivityResponse(**activity_data)


# ----------------------------------------------------------------------
# API Key Routes
# ----------------------------------------------------------------------


@router.post(
    "/api-keys",
    response_model=APIKeyResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_api_key(
    payload: APIKeyCreate,
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_admin_session)],
) -> APIKeyResponse:
    """Create a new API key."""
    user_id, org_id, perms = user_id_org_permissions
    require_admin_permission(perms, "admin.api_keys.create")
    
    async with session_scope() as session:
        svc = APIKeyService(session, actor_id=user_id)
        raw_key, api_key = await svc.create_api_key(
            org_id=org_id,
            user_id=user_id,
            name=payload.name,
            scopes=payload.scopes,
            expires_in_days=payload.expires_in_days,
        )
        await session.commit()
    
    return APIKeyResponse(
        api_key=raw_key,
        api_key_out=APIKeyOut.model_validate(api_key),
    )


@router.get("/api-keys", response_model=list[APIKeyOut])
async def list_api_keys(
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_admin_session)],
) -> list[APIKeyOut]:
    """List all API keys for the organization."""
    user_id, org_id, perms = user_id_org_permissions
    require_admin_permission(perms, "admin.api_keys.read")
    
    async with session_scope() as session:
        svc = APIKeyService(session, actor_id=user_id)
        api_keys = await svc.list_api_keys(org_id)
        await session.commit()
    
    return [APIKeyOut.model_validate(key) for key in api_keys]


@router.delete("/api-keys/{api_key_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_api_key(
    api_key_id: uuid.UUID,
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_admin_session)],
) -> Response:
    """Revoke an API key."""
    user_id, org_id, perms = user_id_org_permissions
    require_admin_permission(perms, "admin.api_keys.delete")
    
    async with session_scope() as session:
        svc = APIKeyService(session, actor_id=user_id)
        await svc.revoke_api_key(api_key_id, org_id)
        await session.commit()
    
    return Response(status_code=204)


# ----------------------------------------------------------------------
# Feature Flag Routes
# ----------------------------------------------------------------------


@router.post(
    "/feature-flags",
    response_model=FeatureFlagOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_feature_flag(
    payload: FeatureFlagCreate,
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_admin_session)],
) -> FeatureFlagOut:
    """Create a new feature flag."""
    user_id, org_id, perms = user_id_org_permissions
    require_admin_permission(perms, "admin.feature_flags.create")
    
    # Only system admins can create global flags
    org_id_for_flag = None if payload.target_type == "all" else org_id
    
    async with session_scope() as session:
        svc = FeatureFlagService(session, actor_id=user_id)
        flag = await svc.create_feature_flag(
            org_id=org_id_for_flag,
            name=payload.name,
            description=payload.description,
            is_enabled=payload.is_enabled,
            target_type=payload.target_type,
            target_ids=payload.target_ids,
            rollout_percentage=payload.rollout_percentage,
        )
        await session.commit()
    
    return FeatureFlagOut.model_validate(flag)


@router.get("/feature-flags", response_model=list[FeatureFlagOut])
async def list_feature_flags(
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_admin_session)],
    include_global: bool = Query(default=False),
) -> list[FeatureFlagOut]:
    """List feature flags."""
    user_id, org_id, perms = user_id_org_permissions
    require_admin_permission(perms, "admin.feature_flags.read")
    
    async with session_scope() as session:
        svc = FeatureFlagService(session, actor_id=user_id)
        flags = await svc.list_feature_flags(
            org_id=None if include_global else org_id
        )
        await session.commit()
    
    return [FeatureFlagOut.model_validate(flag) for flag in flags]


@router.patch("/feature-flags/{flag_id}", response_model=FeatureFlagOut)
async def update_feature_flag(
    flag_id: uuid.UUID,
    payload: FeatureFlagUpdate,
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_admin_session)],
) -> FeatureFlagOut:
    """Update a feature flag."""
    user_id, org_id, perms = user_id_org_permissions
    require_admin_permission(perms, "admin.feature_flags.update")
    
    async with session_scope() as session:
        svc = FeatureFlagService(session, actor_id=user_id)
        flag = await svc.update_feature_flag(flag_id, payload)
        await session.commit()
    
    return FeatureFlagOut.model_validate(flag)


@router.get("/feature-flags/check/{flag_name}", response_model=FeatureFlagCheckResponse)
async def check_feature_flag(
    flag_name: str,
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_admin_session)],
    workspace_id: Optional[uuid.UUID] = Query(default=None),
) -> FeatureFlagCheckResponse:
    """Check if a feature flag is enabled."""
    user_id, org_id, perms = user_id_org_permissions
    require_admin_permission(perms, "admin.feature_flags.read")
    
    async with session_scope() as session:
        svc = FeatureFlagService(session, actor_id=user_id)
        is_enabled, reason = await svc.check_feature_flag(
            flag_name=flag_name,
            org_id=org_id,
            user_id=user_id,
            workspace_id=workspace_id,
        )
        await session.commit()
    
    return FeatureFlagCheckResponse(
        flag_name=flag_name,
        is_enabled=is_enabled,
        reason=reason,
    )


# ----------------------------------------------------------------------
# Quota Routes
# ----------------------------------------------------------------------


@router.post(
    "/quotas",
    response_model=QuotaOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_quota(
    payload: QuotaCreate,
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_admin_session)],
) -> QuotaOut:
    """Create a new quota."""
    user_id, org_id, perms = user_id_org_permissions
    require_admin_permission(perms, "admin.quotas.create")
    
    async with session_scope() as session:
        svc = QuotaService(session, actor_id=user_id)
        quota = await svc.create_quota(
            org_id=org_id,
            workspace_id=payload.workspace_id,
            quota_type=payload.quota_type,
            limit_value=payload.limit_value,
            period=payload.period,
            alert_threshold=payload.alert_threshold,
        )
        await session.commit()
    
    return QuotaOut.model_validate(quota)


@router.get("/quotas", response_model=list[QuotaOut])
async def list_quotas(
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_admin_session)],
    quota_type: Optional[str] = Query(default=None),
) -> list[QuotaOut]:
    """List quotas."""
    user_id, org_id, perms = user_id_org_permissions
    require_admin_permission(perms, "admin.quotas.read")
    
    async with session_scope() as session:
        svc = QuotaService(session, actor_id=user_id)
        usage_info = await svc.get_quota_usage(org_id, quota_type)
        await session.commit()
    
    return [QuotaUsageResponse(**info) for info in usage_info]


@router.patch("/quotas/{quota_id}", response_model=QuotaOut)
async def update_quota(
    quota_id: uuid.UUID,
    payload: QuotaUpdate,
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_admin_session)],
) -> QuotaOut:
    """Update a quota."""
    user_id, org_id, perms = user_id_org_permissions
    require_admin_permission(perms, "admin.quotas.update")
    
    # This is a simplified implementation
    async with session_scope() as session:
        from docintel_api.modules.admin.models import Quota
        from sqlalchemy import update as sql_update
        
        stmt = (
            sql_update(Quota)
            .where(Quota.id == quota_id)
            .where(Quota.org_id == org_id)
            .values(**payload.model_dump(exclude_unset=True))
        )
        await session.execute(stmt)
        await session.flush()
        
        result = await session.execute(select(Quota).where(Quota.id == quota_id))
        quota = result.scalar_one_or_none()
        if not quota:
            raise NotFound(f"Quota {quota_id} not found")
        
        await session.commit()
    
    return QuotaOut.model_validate(quota)


# ----------------------------------------------------------------------
# Usage Analytics Routes
# ----------------------------------------------------------------------


@router.post("/analytics/usage", response_model=UsageMetricOut, status_code=status.HTTP_201_CREATED)
async def record_usage_metric(
    payload: UsageMetricCreate,
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_admin_session)],
) -> UsageMetricOut:
    """Record a usage metric."""
    user_id, org_id, perms = user_id_org_permissions
    require_admin_permission(perms, "admin.analytics.write")
    
    async with session_scope() as session:
        svc = UsageAnalyticsService(session)
        metric = await svc.record_usage_metric(
            org_id=org_id,
            metric_type=payload.metric_type,
            metric_value=payload.metric_value,
            metric_unit=payload.metric_unit,
            resource_type=payload.resource_type,
            resource_id=payload.resource_id,
            workspace_id=payload.workspace_id,
            user_id=payload.user_id,
            extra_metadata=payload.metadata,
        )
        await session.commit()
    
    return UsageMetricOut.model_validate(metric)


@router.get("/analytics/usage/{metric_type}", response_model=UsageAnalyticsResponseSchema)
async def get_usage_analytics(
    metric_type: str,
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_admin_session)],
    period_start: datetime = Query(...),
    period_end: datetime = Query(...),
    group_by: str = Query(default="resource"),
) -> UsageAnalyticsResponseSchema:
    """Get usage analytics for a metric type."""
    user_id, org_id, perms = user_id_org_permissions
    require_admin_permission(perms, "admin.analytics.read")
    
    async with session_scope() as session:
        svc = UsageAnalyticsService(session)
        analytics = await svc.get_usage_analytics(
            org_id=org_id,
            metric_type=metric_type,
            period_start=period_start,
            period_end=period_end,
            group_by=group_by,
        )
        await session.commit()
    
    return UsageAnalyticsResponseSchema(**analytics)


# ----------------------------------------------------------------------
# Cost Analytics Routes
# ----------------------------------------------------------------------


@router.post(
    "/analytics/cost",
    response_model=CostTrackingOut,
    status_code=status.HTTP_201_CREATED,
)
async def record_cost(
    payload: CostTrackingCreate,
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_admin_session)],
) -> CostTrackingOut:
    """Record cost data."""
    user_id, org_id, perms = user_id_org_permissions
    require_admin_permission(perms, "admin.analytics.write")
    
    async with session_scope() as session:
        svc = CostAnalyticsService(session)
        cost = await svc.record_cost(
            org_id=org_id,
            cost_type=payload.cost_type,
            provider=payload.provider,
            service=payload.service,
            usage_quantity=payload.usage_quantity,
            usage_unit=payload.usage_unit,
            unit_cost=payload.unit_cost,
            currency=payload.currency,
            period_start=payload.period_start,
            period_end=payload.period_end,
            extra_metadata=payload.metadata,
        )
        await session.commit()
    
    return CostTrackingOut.model_validate(cost)


@router.get("/analytics/cost", response_model=CostAnalyticsResponse)
async def get_cost_analytics(
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_admin_session)],
    period_start: date = Query(...),
    period_end: date = Query(...),
) -> CostAnalyticsResponse:
    """Get cost analytics."""
    user_id, org_id, perms = user_id_org_permissions
    require_admin_permission(perms, "admin.analytics.read")
    
    async with session_scope() as session:
        svc = CostAnalyticsService(session)
        analytics = await svc.get_cost_analytics(
            org_id=org_id,
            period_start=period_start,
            period_end=period_end,
        )
        await session.commit()
    
    return CostAnalyticsResponse(**analytics)


@router.get("/analytics/cost/budget-alert", response_model=BudgetAlertResponse)
async def get_budget_alert(
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_admin_session)],
    budget_limit: Decimal = Query(..., gt=0),
) -> BudgetAlertResponse:
    """Get budget alert status."""
    user_id, org_id, perms = user_id_org_permissions
    require_admin_permission(perms, "admin.analytics.read")
    
    today = date.today()
    month_start = today.replace(day=1)
    
    async with session_scope() as session:
        from docintel_api.modules.admin.models import CostTracking
        from sqlalchemy import func as sql_func
        
        result = await session.execute(
            select(sql_func.sum(CostTracking.total_cost))
            .where(CostTracking.org_id == org_id)
            .where(CostTracking.period_start >= month_start)
            .where(CostTracking.period_end <= today)
        )
        current_spend = result.scalar() or Decimal("0")
        
        usage_percentage = float((current_spend / budget_limit) * 100) if budget_limit > 0 else 0
        
        # Simple projection
        days_passed = (today - month_start).days
        days_in_month = 30
        projected_end_of_month = current_spend * (days_in_month / days_passed) if days_passed > 0 else current_spend
        
        await session.commit()
    
    return BudgetAlertResponse(
        budget_limit=budget_limit,
        current_spend=current_spend,
        usage_percentage=usage_percentage,
        is_exceeded=current_spend >= budget_limit,
        projected_end_of_month=projected_end_of_month,
        period_start=month_start,
        period_end=today,
    )


# ----------------------------------------------------------------------
# Alert Routes
# ----------------------------------------------------------------------


@router.post("/alerts", response_model=AlertOut, status_code=status.HTTP_201_CREATED)
async def create_alert(
    payload: dict,  # Using dict for flexibility
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_admin_session)],
) -> AlertOut:
    """Create a new alert."""
    user_id, org_id, perms = user_id_org_permissions
    require_admin_permission(perms, "admin.alerts.create")
    
    async with session_scope() as session:
        svc = AlertService(session, actor_id=user_id)
        alert = await svc.create_alert(
            org_id=org_id,
            alert_type=payload.get("alert_type", "info"),
            severity=payload.get("severity", "info"),
            title=payload.get("title", ""),
            description=payload.get("description"),
            source=payload.get("source"),
            source_id=payload.get("source_id"),
            extra_metadata=payload.get("metadata"),
        )
        await session.commit()
    
    return AlertOut.model_validate(alert)


@router.get("/alerts", response_model=list[AlertOut])
async def list_alerts(
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_admin_session)],
    status: Optional[str] = Query(default=None),
    severity: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[AlertOut]:
    """List alerts."""
    user_id, org_id, perms = user_id_org_permissions
    require_admin_permission(perms, "admin.alerts.read")
    
    async with session_scope() as session:
        svc = AlertService(session, actor_id=user_id)
        alerts = await svc.list_alerts(
            org_id=org_id,
            status=status,
            severity=severity,
            limit=limit,
        )
        await session.commit()
    
    return [AlertOut.model_validate(alert) for alert in alerts]


@router.post("/alerts/{alert_id}/acknowledge", response_model=AlertOut)
async def acknowledge_alert(
    alert_id: uuid.UUID,
    payload: AlertAcknowledge,
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_admin_session)],
) -> AlertOut:
    """Acknowledge an alert."""
    user_id, org_id, perms = user_id_org_permissions
    require_admin_permission(perms, "admin.alerts.update")
    
    async with session_scope() as session:
        svc = AlertService(session, actor_id=user_id)
        alert = await svc.acknowledge_alert(alert_id, payload, user_id)
        await session.commit()
    
    return AlertOut.model_validate(alert)


@router.post("/alerts/{alert_id}/resolve", response_model=AlertOut)
async def resolve_alert(
    alert_id: uuid.UUID,
    payload: AlertResolve,
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_admin_session)],
) -> AlertOut:
    """Resolve an alert."""
    user_id, org_id, perms = user_id_org_permissions
    require_admin_permission(perms, "admin.alerts.update")
    
    async with session_scope() as session:
        svc = AlertService(session, actor_id=user_id)
        alert = await svc.resolve_alert(alert_id, payload, user_id)
        await session.commit()
    
    return AlertOut.model_validate(alert)


@router.get("/alerts/stats", response_model=AlertStatsResponse)
async def get_alert_stats(
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_admin_session)],
) -> AlertStatsResponse:
    """Get alert statistics."""
    user_id, org_id, perms = user_id_org_permissions
    require_admin_permission(perms, "admin.alerts.read")
    
    async with session_scope() as session:
        svc = AlertService(session, actor_id=user_id)
        stats = await svc.get_alert_stats(org_id)
        await session.commit()
    
    return AlertStatsResponse(**stats)


# ----------------------------------------------------------------------
# System Health Routes
# ----------------------------------------------------------------------


@router.get("/health/summary", response_model=SystemHealthSummary)
async def get_health_summary(
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_admin_session)],
) -> SystemHealthSummary:
    """Get system health summary."""
    user_id, org_id, perms = user_id_org_permissions
    require_admin_permission(perms, "admin.health.read")
    
    async with session_scope() as session:
        svc = SystemHealthService(session)
        summary = await svc.get_health_summary()
        await session.commit()
    
    return SystemHealthSummary(**summary)


@router.get("/health/components/{component}", response_model=list[SystemHealthOut])
async def get_component_health_history(
    component: str,
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_admin_session)],
    component_id: Optional[str] = Query(default=None),
    hours: int = Query(default=24, ge=1, le=168),
) -> list[SystemHealthOut]:
    """Get health history for a component."""
    user_id, org_id, perms = user_id_org_permissions
    require_admin_permission(perms, "admin.health.read")
    
    async with session_scope() as session:
        svc = SystemHealthService(session)
        history = await svc.get_component_history(
            component=component,
            component_id=component_id,
            hours=hours,
        )
        await session.commit()
    
    return [SystemHealthOut.model_validate(health) for health in history]


@router.post("/health/check", response_model=HealthCheckResponse)
async def perform_health_check(
    payload: dict,  # Using dict for flexibility
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_admin_session)],
) -> HealthCheckResponse:
    """Perform a health check on a component."""
    user_id, org_id, perms = user_id_org_permissions
    require_admin_permission(perms, "admin.health.read")
    
    component = payload.get("component", "unknown")
    component_id = payload.get("component_id")
    
    # Simulated health check - in production, this would actually check the component
    status = "healthy"
    details = {
        "status": "operational",
        "latency_ms": 50,
        "last_check": datetime.now().isoformat(),
    }
    
    async with session_scope() as session:
        svc = SystemHealthService(session)
        await svc.record_health_metric(
            component=component,
            component_id=component_id,
            status=status,
            latency_ms=details["latency_ms"],
            error_rate=None,
            throughput=None,
            cpu_usage=None,
            memory_usage=None,
            disk_usage=None,
            extra_metadata=details,
        )
        await session.commit()
    
    return HealthCheckResponse(
        status=status,
        timestamp=datetime.now(),
        version="1.0.0",
        components={component: details},
    )


# ----------------------------------------------------------------------
# Admin user management (Sprint 17+)
# ----------------------------------------------------------------------
#
# Lets an existing admin list the members of their org, see who holds the
# ``admin`` role, and grant / revoke that role for other users. All four
# endpoints require ``admin.read`` (inherited via ``require_admin_session``)
# PLUS ``member.role.change`` so a non-admin with audit-only access cannot
# grant themselves admin.


class AdminMemberOut(BaseModel):
    """Summary of one member's admin status."""

    model_config = ConfigDict(extra="forbid")

    user_id: uuid.UUID
    email: str
    name: str | None = None
    is_admin: bool
    role_id: uuid.UUID
    role_name: str
    membership_id: uuid.UUID
    membership_status: str


class GrantAdminRequest(BaseModel):
    """Grant the ``admin`` role to a user (by email) in the caller's org."""

    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=320)


class RevokeAdminRequest(BaseModel):
    """Revoke the ``admin`` role from a user (by user_id) in the caller's org."""

    model_config = ConfigDict(extra="forbid")

    user_id: uuid.UUID


def _ensure_admin_management_perms(perms: list[str]) -> None:
    """Guard for the admin-management endpoints.

    ``admin.read`` is checked by ``require_admin_session``; we additionally
    require ``member.role.change`` so a viewer-only admin token cannot
    promote themselves.
    """
    if "member.role.change" not in perms:
        raise PermissionDenied(
            "Granting or revoking the admin role requires "
            "the ``member.role.change`` permission."
        )


@router.get(
    "/users",
    response_model=list[AdminMemberOut],
)
async def list_org_members(
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_admin_session)],
) -> list[AdminMemberOut]:
    """List all members of the caller's org with their admin status."""
    user_id, org_id, perms = user_id_org_permissions
    require_admin_permission(perms, "admin.read")
    _ensure_admin_management_perms(perms)

    async with session_scope() as session:
        # Find the admin role in this org.
        admin_role = await _get_role_by_name(session, org_id, "admin")

        # Active memberships in this org, joined with users.
        from docintel_api.modules.identity.models import User

        stmt = (
            select(UserMembership, User)
            .join(User, User.id == UserMembership.user_id)
            .where(
                UserMembership.org_id == org_id,
                User.deleted_at.is_(None),
            )
            .order_by(User.email.asc())
        )
        result = await session.execute(stmt)
        rows = result.all()

        out: list[AdminMemberOut] = []
        for membership, user in rows:
            role = await session.get(Role, membership.role_id)
            out.append(
                AdminMemberOut(
                    user_id=user.id,
                    email=user.email,
                    name=user.name,
                    is_admin=(admin_role is not None and membership.role_id == admin_role.id),
                    role_id=membership.role_id,
                    role_name=(role.name if role is not None else "unknown"),
                    membership_id=membership.id,
                    membership_status=membership.status,
                )
            )
        await session.commit()
        return out


@router.post(
    "/users/grant-admin",
    response_model=AdminMemberOut,
)
async def grant_admin_role(
    payload: GrantAdminRequest,
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_admin_session)],
) -> AdminMemberOut:
    """Grant the ``admin`` role to the user identified by ``payload.email``.

    Idempotent: granting admin to an existing admin is a no-op that still
    returns the user's row. Cannot grant admin to the caller themselves
    via this endpoint — they already have admin (the gate that let them
    in) — but they can re-grant themselves if they ever lost the role.
    """
    from docintel_api.modules.identity.models import User

    caller_id, org_id, perms = user_id_org_permissions
    require_admin_permission(perms, "admin.read")
    _ensure_admin_management_perms(perms)

    email = payload.email.lower().strip()

    async with tenant_context_async(
        TenantContext(org_id=org_id, user_id=caller_id, actor_type="user")
    ):
        async with session_scope() as session:
            from docintel_api.modules.admin.bootstrap import (
                ensure_admin_membership,
                ensure_admin_role_for_org,
            )

            # Ensure the role exists with all admin.* permissions first.
            await ensure_admin_role_for_org(session, org_id)

            # Find the user. We require them to already exist so we never
            # accidentally create an account via a role-grant endpoint.
            user = await session.execute(
                select(User).where(
                    User.email == email,
                    User.deleted_at.is_(None),
                )
            )
            user = user.scalar_one_or_none()
            if user is None:
                raise NotFound(
                    f"No user with email {email!r}; ask them to sign up first."
                )

            # Verify the user has a membership in this org. We do not auto-
            # create memberships here.
            existing_membership = await session.execute(
                select(UserMembership).where(
                    UserMembership.user_id == user.id,
                    UserMembership.org_id == org_id,
                )
            )
            if existing_membership.scalar_one_or_none() is None:
                raise PermissionDenied(
                    f"User {email!r} is not a member of this org."
                )

            granted = await ensure_admin_membership(
                session,
                user_id=user.id,
                org_id=org_id,
                actor_id=caller_id,
            )
            if granted:
                # Audit emit happens inside ensure_admin_membership.
                await session.commit()
            else:
                await session.commit()

            admin_role = await _get_role_by_name(session, org_id, "admin")
            membership_stmt = (
                select(UserMembership, User)
                .join(User, User.id == UserMembership.user_id)
                .where(
                    UserMembership.user_id == user.id,
                    UserMembership.org_id == org_id,
                    UserMembership.status == "active",
                )
            )
            result = await session.execute(membership_stmt)
            row = result.first()
            if row is None:
                # Should never happen — we just ensured the membership.
                raise Conflict("Admin grant succeeded but membership row not found")

            membership, refreshed_user = row
            role = await session.get(Role, membership.role_id)
            return AdminMemberOut(
                user_id=refreshed_user.id,
                email=refreshed_user.email,
                name=refreshed_user.name,
                is_admin=(admin_role is not None and membership.role_id == admin_role.id),
                role_id=membership.role_id,
                role_name=(role.name if role is not None else "unknown"),
                membership_id=membership.id,
                membership_status=membership.status,
            )


@router.post(
    "/users/revoke-admin",
    response_model=AdminMemberOut,
)
async def revoke_admin_role(
    payload: RevokeAdminRequest,
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_admin_session)],
) -> AdminMemberOut:
    """Revoke the ``admin`` role from a user in the caller's org.

    The user is moved to the per-org ``owner`` role if one exists, so they
    remain a member of the org. If the org has no ``owner`` role, the
    membership is set inactive and the user effectively loses access (they
    can be re-invited). Refuses to revoke the last admin if revoking them
    would leave the org with zero admins.
    """
    from docintel_api.modules.identity.models import User

    caller_id, org_id, perms = user_id_org_permissions
    require_admin_permission(perms, "admin.read")
    _ensure_admin_management_perms(perms)

    async with tenant_context_async(
        TenantContext(org_id=org_id, user_id=caller_id, actor_type="user")
    ):
        async with session_scope() as session:
            admin_role = await _get_role_by_name(session, org_id, "admin")
            owner_role = await _get_role_by_name(session, org_id, "owner")
            if admin_role is None:
                raise NotFound("This org has no admin role configured.")

            # Find the target membership.
            stmt = select(UserMembership).where(
                UserMembership.user_id == payload.user_id,
                UserMembership.org_id == org_id,
                UserMembership.role_id == admin_role.id,
                UserMembership.status == "active",
            )
            result = await session.execute(stmt)
            target = result.scalar_one_or_none()
            if target is None:
                raise NotFound(
                    f"User {payload.user_id} is not an active admin in this org."
                )

            # Refuse to leave zero admins.
            count_stmt = select(UserMembership).where(
                UserMembership.org_id == org_id,
                UserMembership.role_id == admin_role.id,
                UserMembership.status == "active",
            )
            all_admins = list((await session.execute(count_stmt)).scalars().all())
            if len(all_admins) <= 1:
                raise Conflict(
                    "Cannot revoke the last admin",
                    detail="Promote another user to admin before revoking this one.",
                )

            # Move them to owner (or set inactive if no owner role).
            now = datetime.now(UTC)
            target.role_id = owner_role.id if owner_role is not None else target.role_id
            target.status = "active" if owner_role is not None else "inactive"
            target.updated_at = now

            # Refresh user + membership for the response.
            user = await session.get(User, payload.user_id)
            if user is None:
                raise NotFound("User no longer exists")

            await audit_emit(
                action="admin.role.revoke",
                actor_id=caller_id,
                actor_type="user",
                resource_type="membership",
                resource_id=target.id,
                detail={
                    "user_id": str(payload.user_id),
                    "org_id": str(org_id),
                    "from_role_id": str(admin_role.id),
                    "to_role_id": str(target.role_id),
                    "membership_status": target.status,
                },
            )
            await session.commit()

            refreshed_membership = await session.get(UserMembership, target.id)
            role = await session.get(Role, refreshed_membership.role_id)
            return AdminMemberOut(
                user_id=user.id,
                email=user.email,
                name=user.name,
                is_admin=False,
                role_id=refreshed_membership.role_id,
                role_name=(role.name if role is not None else "unknown"),
                membership_id=refreshed_membership.id,
                membership_status=refreshed_membership.status,
            )


async def _get_role_by_name(
    session: AsyncSession, org_id: uuid.UUID, name: str
) -> Optional[Role]:
    """Find a per-org role by name. Returns None if not present."""
    stmt = select(Role).where(
        Role.org_id == org_id,
        Role.name == name,
        Role.deleted_at.is_(None),
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()