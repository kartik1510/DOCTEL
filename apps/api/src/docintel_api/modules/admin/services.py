"""Admin services — API Keys, Feature Flags, Quotas, Usage, Cost, Alerts, System Health, Analytics.

Sprint 16 — Enterprise Administration & Operations Platform.
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta, date
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import and_, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.kernel.audit import emit as audit_emit
from docintel_api.kernel.errors import (
    AlreadyExists,
    Conflict,
    NotFound,
    PermissionDenied,
)
from docintel_api.kernel.log import get_logger
from docintel_api.modules.admin.models import (
    Alert,
    APIKey,
    CostTracking,
    FeatureFlag,
    Quota,
    SystemHealth,
    UsageMetrics,
)
from docintel_api.modules.identity.models import User
from docintel_api.modules.orgs.models import UserMembership
from docintel_api.modules.orgs.models import Organization, Workspace
from docintel_api.shared.schemas.admin import (
    AlertAcknowledge,
    AlertResolve,
    FeatureFlagCreate,
    FeatureFlagUpdate,
    UsageAnalyticsResponse,
)

logger = get_logger(__name__)


class APIKeyService:
    """Service for API key management."""

    def __init__(self, session: AsyncSession, *, actor_id: Optional[uuid.UUID]) -> None:
        self.session = session
        self.actor_id = actor_id

    async def create_api_key(
        self,
        *,
        org_id: uuid.UUID,
        user_id: uuid.UUID,
        name: str,
        scopes: list[str],
        expires_in_days: Optional[int] = None,
    ) -> tuple[str, APIKey]:
        """Create a new API key."""
        raw_key = f"di_{secrets.token_urlsafe(32)}"
        key_hash = hashlib.sha256(raw_key.encode()).hexdigest()
        key_prefix = raw_key[:8]
        
        expires_at = None
        if expires_in_days:
            expires_at = datetime.now(UTC) + timedelta(days=expires_in_days)

        api_key = APIKey(
            id=uuid.uuid7(),
            
            user_id=user_id,
            name=name,
            key_hash=key_hash,
            key_prefix=key_prefix,
            scopes=scopes,
            is_active=True,
            expires_at=expires_at,
            usage_count=0,
        )
        self.session.add(api_key)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            logger.error(f"Failed to create API key: {exc}")
            raise Conflict("API key creation failed") from exc

        # Emit audit event
        await audit_emit(
            session=self.session,
            
            actor_id=self.actor_id,
            actor_type="user",
            action="api_key.create",
            resource_type="api_key",
            resource_id=api_key.id,
            detail={"name": name, "scopes": scopes},
        )

        return raw_key, api_key

    async def get_api_key(self, api_key_id: uuid.UUID) -> APIKey:
        """Get API key by ID."""
        result = await self.session.execute(
            select(APIKey).where(APIKey.id == api_key_id)
        )
        api_key = result.scalar_one_or_none()
        if not api_key:
            raise NotFound(f"API key {api_key_id} not found")
        return api_key

    async def list_api_keys(self, org_id: uuid.UUID) -> list[APIKey]:
        """List all API keys for organization."""
        result = await self.session.execute(
            select(APIKey)
            .where(APIKey.org_id == org_id)
            .where(APIKey.deleted_at.is_(None))
            .order_by(APIKey.created_at.desc())
        )
        return list(result.scalars().all())

    async def verify_api_key(self, raw_key: str) -> Optional[APIKey]:
        """Verify API key and return the record if valid."""
        key_hash = hashlib.sha256(raw_key.encode()).hexdigest()
        result = await self.session.execute(
            select(APIKey)
            .where(APIKey.key_hash == key_hash)
            .where(APIKey.is_active.is_(True))
            .where(APIKey.deleted_at.is_(None))
        )
        api_key = result.scalar_one_or_none()
        
        if api_key:
            # Check expiration
            if api_key.expires_at and api_key.expires_at < datetime.now(UTC):
                return None
            
            # Update usage
            api_key.last_used_at = datetime.now(UTC)
            api_key.usage_count = (api_key.usage_count or 0) + 1
            await self.session.flush()
        
        return api_key

    async def revoke_api_key(self, api_key_id: uuid.UUID, org_id: uuid.UUID) -> APIKey:
        """Revoke (soft delete) an API key."""
        api_key = await self.get_api_key(api_key_id)
        if api_key.org_id != org_id:
            raise PermissionDenied("API key does not belong to this organization")
        
        api_key.deleted_at = datetime.now(UTC)
        api_key.is_active = False
        await self.session.flush()

        # Emit audit event
        await audit_emit(
            session=self.session,
            
            actor_id=self.actor_id,
            actor_type="user",
            action="api_key.revoke",
            resource_type="api_key",
            resource_id=api_key.id,
            detail={"name": api_key.name},
        )

        return api_key


class FeatureFlagService:
    """Service for feature flag management."""

    def __init__(self, session: AsyncSession, *, actor_id: Optional[uuid.UUID]) -> None:
        self.session = session
        self.actor_id = actor_id

    async def create_feature_flag(
        self,
        *,
        org_id: Optional[uuid.UUID],
        name: str,
        description: Optional[str],
        is_enabled: bool,
        target_type: str,
        target_ids: Optional[list[uuid.UUID]],
        rollout_percentage: int,
    ) -> FeatureFlag:
        """Create a new feature flag."""
        feature_flag = FeatureFlag(
            id=uuid.uuid7(),
            
            name=name,
            description=description,
            is_enabled=is_enabled,
            target_type=target_type,
            target_ids=target_ids,
            rollout_percentage=rollout_percentage,
            created_by=self.actor_id,
        )
        self.session.add(feature_flag)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            logger.error(f"Failed to create feature flag: {exc}")
            raise Conflict("Feature flag creation failed") from exc

        # Emit audit event
        if org_id:
            await audit_emit(
                session=self.session,
                
                actor_id=self.actor_id,
                actor_type="user",
                action="feature_flag.create",
                resource_type="feature_flag",
                resource_id=feature_flag.id,
                detail={"name": name, "is_enabled": is_enabled},
            )

        return feature_flag

    async def get_feature_flag(self, flag_id: uuid.UUID) -> FeatureFlag:
        """Get feature flag by ID."""
        result = await self.session.execute(
            select(FeatureFlag).where(FeatureFlag.id == flag_id)
        )
        flag = result.scalar_one_or_none()
        if not flag:
            raise NotFound(f"Feature flag {flag_id} not found")
        return flag

    async def list_feature_flags(
        self, org_id: Optional[uuid.UUID] = None
    ) -> list[FeatureFlag]:
        """List feature flags, optionally filtered by organization."""
        query = select(FeatureFlag)
        if org_id:
            query = query.where(FeatureFlag.org_id == org_id)
        else:
            query = query.where(FeatureFlag.org_id.is_(None))
        
        result = await self.session.execute(query.order_by(FeatureFlag.name))
        return list(result.scalars().all())

    async def update_feature_flag(
        self, flag_id: uuid.UUID, updates: FeatureFlagUpdate
    ) -> FeatureFlag:
        """Update feature flag."""
        flag = await self.get_feature_flag(flag_id)
        
        update_data = updates.model_dump(exclude_unset=True)
        for field, value in update_data.items():
            setattr(flag, field, value)
        
        await self.session.flush()

        # Emit audit event
        if flag.org_id:
            await audit_emit(
                session=self.session,
                org_id=flag.org_id,
                actor_id=self.actor_id,
                actor_type="user",
                action="feature_flag.update",
                resource_type="feature_flag",
                resource_id=flag.id,
                detail={"name": flag.name, "updates": update_data},
            )

        return flag

    async def check_feature_flag(
        self,
        flag_name: str,
        org_id: uuid.UUID,
        user_id: Optional[uuid.UUID] = None,
        workspace_id: Optional[uuid.UUID] = None,
    ) -> tuple[bool, str]:
        """Check if a feature flag is enabled for the given context."""
        result = await self.session.execute(
            select(FeatureFlag).where(FeatureFlag.name == flag_name)
        )
        flag = result.scalar_one_or_none()
        
        if not flag:
            return False, "Feature flag not found"
        
        if not flag.is_enabled:
            return False, "Feature flag is disabled"
        
        # Check targeting logic
        if flag.target_type == "all":
            return True, "Enabled for all"
        elif flag.target_type == "orgs":
            if flag.target_ids and org_id in flag.target_ids:
                return True, "Enabled for organization"
            return False, "Not enabled for this organization"
        elif flag.target_type == "users":
            if user_id and flag.target_ids and user_id in flag.target_ids:
                return True, "Enabled for user"
            return False, "Not enabled for this user"
        elif flag.target_type == "workspaces":
            if workspace_id and flag.target_ids and workspace_id in flag.target_ids:
                return True, "Enabled for workspace"
            return False, "Not enabled for this workspace"
        
        # Rollout percentage logic
        if flag.rollout_percentage < 100:
            hash_value = int(hashlib.sha256(f"{org_id}:{flag_name}".encode()).hexdigest(), 16)
            if (hash_value % 100) >= flag.rollout_percentage:
                return False, "Not in rollout percentage"
        
        return True, "Enabled"


class QuotaService:
    """Service for quota management and enforcement."""

    def __init__(self, session: AsyncSession, *, actor_id: Optional[uuid.UUID]) -> None:
        self.session = session
        self.actor_id = actor_id

    async def create_quota(
        self,
        *,
        org_id: uuid.UUID,
        workspace_id: Optional[uuid.UUID],
        quota_type: str,
        limit_value: int,
        period: str,
        alert_threshold: int = 80,
    ) -> Quota:
        """Create a new quota."""
        reset_at = self._calculate_reset_at(period)
        
        quota = Quota(
            id=uuid.uuid7(),
            
            workspace_id=workspace_id,
            quota_type=quota_type,
            limit_value=limit_value,
            period=period,
            current_usage=0,
            reset_at=reset_at,
            is_active=True,
            alert_threshold=alert_threshold,
            alert_sent=False,
        )
        self.session.add(quota)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            logger.error(f"Failed to create quota: {exc}")
            raise Conflict("Quota creation failed") from exc

        # Emit audit event
        await audit_emit(
            session=self.session,
            
            actor_id=self.actor_id,
            actor_type="user",
            action="quota.create",
            resource_type="quota",
            resource_id=quota.id,
            detail={"quota_type": quota_type, "limit_value": limit_value},
        )

        return quota

    def _calculate_reset_at(self, period: str) -> datetime:
        """Calculate the reset time for a quota period."""
        now = datetime.now(UTC)
        if period == "hourly":
            return now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
        elif period == "daily":
            return now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
        elif period == "weekly":
            return now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=7 - now.weekday())
        elif period == "monthly":
            if now.month == 12:
                return now.replace(year=now.year + 1, month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
            else:
                return now.replace(month=now.month + 1, day=1, hour=0, minute=0, second=0, microsecond=0)
        elif period == "yearly":
            return now.replace(year=now.year + 1, month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
        return now + timedelta(days=30)  # Default to 30 days

    async def check_quota(
        self,
        org_id: uuid.UUID,
        quota_type: str,
        workspace_id: Optional[uuid.UUID] = None,
        increment: int = 1,
    ) -> tuple[bool, Quota | None]:
        """Check if quota allows the operation and optionally increment usage."""
        # Get applicable quota
        result = await self.session.execute(
            select(Quota)
            .where(Quota.org_id == org_id)
            .where(Quota.quota_type == quota_type)
            .where(Quota.is_active.is_(True))
            .where(
                (Quota.workspace_id == workspace_id) | (Quota.workspace_id.is_(None))
            )
            .order_by(Quota.workspace_id.desc().nulls_last())  # Prefer workspace-specific quota
            .limit(1)
        )
        quota = result.scalar_one_or_none()
        
        if not quota:
            # No quota set, allow operation
            return True, None
        
        # Check if quota needs reset
        if quota.reset_at and quota.reset_at <= datetime.now(UTC):
            quota.current_usage = 0
            quota.alert_sent = False
            quota.reset_at = self._calculate_reset_at(quota.period)
        
        # Check if operation would exceed quota
        if quota.current_usage + increment > quota.limit_value:
            return False, quota
        
        # Increment usage
        quota.current_usage += increment
        
        # Check if alert threshold exceeded
        usage_percentage = (quota.current_usage / quota.limit_value) * 100
        if not quota.alert_sent and usage_percentage >= quota.alert_threshold:
            await self._send_quota_alert(quota, usage_percentage)
            quota.alert_sent = True
        
        await self.session.flush()
        return True, quota

    async def _send_quota_alert(self, quota: Quota, usage_percentage: float) -> None:
        """Send alert when quota threshold is exceeded."""
        alert = Alert(
            id=uuid.uuid7(),
            org_id=quota.org_id,
            alert_type="quota_exceeded",
            severity="warning",
            title=f"Quota threshold exceeded: {quota.quota_type}",
            description=f"Usage has reached {usage_percentage:.1f}% of the {quota.limit_value} {quota.period} limit for {quota.quota_type}.",
            status="open",
            source="quota_service",
            source_id=str(quota.id),
        )
        self.session.add(alert)

    async def get_quota_usage(
        self,
        org_id: uuid.UUID,
        quota_type: Optional[str] = None,
        workspace_id: Optional[uuid.UUID] = None,
    ) -> list[dict[str, Any]]:
        """Get current quota usage information."""
        query = select(Quota).where(Quota.org_id == org_id)
        
        if quota_type:
            query = query.where(Quota.quota_type == quota_type)
        if workspace_id:
            query = query.where(Quota.workspace_id == workspace_id)
        
        result = await self.session.execute(query)
        quotas = result.scalars().all()
        
        usage_info = []
        for quota in quotas:
            usage_percentage = (quota.current_usage / quota.limit_value) * 100 if quota.limit_value > 0 else 0
            usage_info.append({
                "quota_id": quota.id,
                "quota_type": quota.quota_type,
                "current_usage": quota.current_usage,
                "limit_value": quota.limit_value,
                "usage_percentage": usage_percentage,
                "is_exceeded": quota.current_usage >= quota.limit_value,
                "reset_at": quota.reset_at,
            })
        
        return usage_info


class UsageAnalyticsService:
    """Service for usage metrics and analytics."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def record_usage_metric(
        self,
        *,
        org_id: uuid.UUID,
        metric_type: str,
        metric_value: int,
        metric_unit: Optional[str],
        resource_type: Optional[str],
        resource_id: Optional[str],
        workspace_id: Optional[uuid.UUID],
        user_id: Optional[uuid.UUID],
        extra_metadata: Optional[dict[str, Any]],
    ) -> UsageMetrics:
        """Record a usage metric."""
        metric = UsageMetrics(
            id=uuid.uuid7(),
            timestamp=datetime.now(UTC),
            org_id=org_id,
            workspace_id=workspace_id,
            user_id=user_id,
            metric_type=metric_type,
            metric_value=metric_value,
            metric_unit=metric_unit,
            resource_type=resource_type,
            resource_id=resource_id,
            extra_metadata=extra_metadata,
        )
        self.session.add(metric)
        await self.session.flush()
        return metric

    async def get_usage_analytics(
        self,
        org_id: uuid.UUID,
        metric_type: str,
        period_start: datetime,
        period_end: datetime,
        group_by: str = "resource",
    ) -> dict[str, Any]:
        """Get usage analytics for a metric type and time period."""
        # Get total value
        total_result = await self.session.execute(
            select(func.sum(UsageMetrics.metric_value))
            .where(UsageMetrics.org_id == org_id)
            .where(UsageMetrics.metric_type == metric_type)
            .where(UsageMetrics.timestamp >= period_start)
            .where(UsageMetrics.timestamp <= period_end)
        )
        total_value = total_result.scalar() or 0
        
        # Get breakdown by resource
        breakdown_by_resource = []
        if group_by == "resource":
            resource_result = await self.session.execute(
                select(
                    UsageMetrics.resource_type,
                    UsageMetrics.resource_id,
                    func.sum(UsageMetrics.metric_value).label("total")
                )
                .where(UsageMetrics.org_id == org_id)
                .where(UsageMetrics.metric_type == metric_type)
                .where(UsageMetrics.timestamp >= period_start)
                .where(UsageMetrics.timestamp <= period_end)
                .group_by(UsageMetrics.resource_type, UsageMetrics.resource_id)
                .order_by(func.sum(UsageMetrics.metric_value).desc())
                .limit(10)
            )
            for row in resource_result:
                breakdown_by_resource.append({
                    "resource_type": row.resource_type,
                    "resource_id": row.resource_id,
                    "total": row.total,
                })
        
        # Get breakdown by user
        user_result = await self.session.execute(
            select(
                UsageMetrics.user_id,
                func.sum(UsageMetrics.metric_value).label("total")
            )
            .where(UsageMetrics.org_id == org_id)
            .where(UsageMetrics.metric_type == metric_type)
            .where(UsageMetrics.timestamp >= period_start)
            .where(UsageMetrics.timestamp <= period_end)
            .group_by(UsageMetrics.user_id)
            .order_by(func.sum(UsageMetrics.metric_value).desc())
            .limit(10)
        )
        breakdown_by_user = []
        for row in user_result:
            breakdown_by_user.append({
                "user_id": row.user_id,
                "total": row.total,
            })
        
        # Get breakdown by workspace
        workspace_result = await self.session.execute(
            select(
                UsageMetrics.workspace_id,
                func.sum(UsageMetrics.metric_value).label("total")
            )
            .where(UsageMetrics.org_id == org_id)
            .where(UsageMetrics.metric_type == metric_type)
            .where(UsageMetrics.timestamp >= period_start)
            .where(UsageMetrics.timestamp <= period_end)
            .group_by(UsageMetrics.workspace_id)
            .order_by(func.sum(UsageMetrics.metric_value).desc())
            .limit(10)
        )
        breakdown_by_workspace = []
        for row in workspace_result:
            breakdown_by_workspace.append({
                "workspace_id": row.workspace_id,
                "total": row.total,
            })
        
        # Get trend data (daily)
        trend_result = await self.session.execute(
            select(
                func.date_trunc("day", UsageMetrics.timestamp).label("day"),
                func.sum(UsageMetrics.metric_value).label("total")
            )
            .where(UsageMetrics.org_id == org_id)
            .where(UsageMetrics.metric_type == metric_type)
            .where(UsageMetrics.timestamp >= period_start)
            .where(UsageMetrics.timestamp <= period_end)
            .group_by(func.date_trunc("day", UsageMetrics.timestamp))
            .order_by(func.date_trunc("day", UsageMetrics.timestamp))
        )
        trend_data = []
        for row in trend_result:
            trend_data.append({
                "date": row.day.isoformat(),
                "total": row.total,
            })
        
        # Get metric unit from the most recent record
        unit_result = await self.session.execute(
            select(UsageMetrics.metric_unit)
            .where(UsageMetrics.org_id == org_id)
            .where(UsageMetrics.metric_type == metric_type)
            .where(UsageMetrics.metric_unit.isnot(None))
            .order_by(UsageMetrics.timestamp.desc())
            .limit(1)
        )
        unit = unit_result.scalar()
        
        return {
            "metric_type": metric_type,
            "total_value": total_value,
            "unit": unit,
            "period_start": period_start.isoformat(),
            "period_end": period_end.isoformat(),
            "breakdown_by_resource": breakdown_by_resource,
            "breakdown_by_user": breakdown_by_user,
            "breakdown_by_workspace": breakdown_by_workspace,
            "trend_data": trend_data,
        }


class CostAnalyticsService:
    """Service for cost tracking and analytics."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def record_cost(
        self,
        *,
        org_id: uuid.UUID,
        cost_type: str,
        provider: str,
        service: Optional[str],
        usage_quantity: int,
        usage_unit: Optional[str],
        unit_cost: Decimal,
        currency: str = "USD",
        period_start: date,
        period_end: date,
        extra_metadata: Optional[dict[str, Any]],
    ) -> CostTracking:
        """Record a cost entry."""
        total_cost = unit_cost * Decimal(usage_quantity)
        
        cost = CostTracking(
            id=uuid.uuid7(),
            
            cost_type=cost_type,
            provider=provider,
            service=service,
            usage_quantity=usage_quantity,
            usage_unit=usage_unit,
            unit_cost=unit_cost,
            total_cost=total_cost,
            currency=currency,
            period_start=period_start,
            period_end=period_end,
            extra_metadata=extra_metadata,
        )
        self.session.add(cost)
        await self.session.flush()
        return cost

    async def get_cost_analytics(
        self,
        org_id: uuid.UUID,
        period_start: date,
        period_end: date,
    ) -> dict[str, Any]:
        """Get cost analytics for a period."""
        # Get total cost
        total_result = await self.session.execute(
            select(
                func.sum(CostTracking.total_cost).label("total_cost"),
                func.min(CostTracking.currency).label("currency")
            )
            .where(CostTracking.org_id == org_id)
            .where(CostTracking.period_start >= period_start)
            .where(CostTracking.period_end <= period_end)
        )
        row = total_result.one()
        total_cost = row.total_cost or Decimal("0")
        currency = row.currency or "USD"
        
        # Breakdown by cost type
        type_result = await self.session.execute(
            select(
                CostTracking.cost_type,
                func.sum(CostTracking.total_cost).label("total")
            )
            .where(CostTracking.org_id == org_id)
            .where(CostTracking.period_start >= period_start)
            .where(CostTracking.period_end <= period_end)
            .group_by(CostTracking.cost_type)
            .order_by(func.sum(CostTracking.total_cost).desc())
        )
        breakdown_by_type = [{"cost_type": row.cost_type, "total": float(row.total)} for row in type_result]
        
        # Breakdown by provider
        provider_result = await self.session.execute(
            select(
                CostTracking.provider,
                func.sum(CostTracking.total_cost).label("total")
            )
            .where(CostTracking.org_id == org_id)
            .where(CostTracking.period_start >= period_start)
            .where(CostTracking.period_end <= period_end)
            .group_by(CostTracking.provider)
            .order_by(func.sum(CostTracking.total_cost).desc())
        )
        breakdown_by_provider = [{"provider": row.provider, "total": float(row.total)} for row in provider_result]
        
        # Breakdown by service
        service_result = await self.session.execute(
            select(
                CostTracking.service,
                func.sum(CostTracking.total_cost).label("total")
            )
            .where(CostTracking.org_id == org_id)
            .where(CostTracking.period_start >= period_start)
            .where(CostTracking.period_end <= period_end)
            .group_by(CostTracking.service)
            .order_by(func.sum(CostTracking.total_cost).desc())
            .limit(10)
        )
        breakdown_by_service = [{"service": row.service, "total": float(row.total)} for row in service_result]
        
        # Trend data (daily)
        trend_result = await self.session.execute(
            select(
                CostTracking.period_start,
                func.sum(CostTracking.total_cost).label("total")
            )
            .where(CostTracking.org_id == org_id)
            .where(CostTracking.period_start >= period_start)
            .where(CostTracking.period_end <= period_end)
            .group_by(CostTracking.period_start)
            .order_by(CostTracking.period_start)
        )
        trend_data = [{"date": row.period_start.isoformat(), "total": float(row.total)} for row in trend_result]
        
        # Simple forecast (linear projection)
        forecast = None
        if len(trend_data) >= 2:
            daily_avg = total_cost / Decimal(len(trend_data))
            days_in_month = 30
            forecast = {
                "projected_monthly_cost": float(daily_avg * days_in_month),
                "method": "linear_projection",
            }
        
        return {
            "total_cost": float(total_cost),
            "currency": currency,
            "period_start": period_start.isoformat(),
            "period_end": period_end.isoformat(),
            "breakdown_by_type": breakdown_by_type,
            "breakdown_by_provider": breakdown_by_provider,
            "breakdown_by_service": breakdown_by_service,
            "trend_data": trend_data,
            "forecast": forecast,
        }


class AlertService:
    """Service for alert management."""

    def __init__(self, session: AsyncSession, *, actor_id: Optional[uuid.UUID] = None) -> None:
        self.session = session
        self.actor_id = actor_id

    async def create_alert(
        self,
        *,
        org_id: Optional[uuid.UUID],
        alert_type: str,
        severity: str,
        title: str,
        description: Optional[str],
        source: Optional[str],
        source_id: Optional[str],
        extra_metadata: Optional[dict[str, Any]],
    ) -> Alert:
        """Create a new alert."""
        alert = Alert(
            id=uuid.uuid7(),
            
            alert_type=alert_type,
            severity=severity,
            title=title,
            description=description,
            status="open",
            source=source,
            source_id=source_id,
            extra_metadata=extra_metadata,
        )
        self.session.add(alert)
        await self.session.flush()
        return alert

    async def list_alerts(
        self,
        org_id: Optional[uuid.UUID],
        status: Optional[str] = None,
        severity: Optional[str] = None,
        limit: int = 50,
    ) -> list[Alert]:
        """List alerts, optionally filtered."""
        query = select(Alert)
        
        if org_id:
            query = query.where(Alert.org_id == org_id)
        else:
            query = query.where(Alert.org_id.is_(None))
        
        if status:
            query = query.where(Alert.status == status)
        if severity:
            query = query.where(Alert.severity == severity)
        
        result = await self.session.execute(
            query.order_by(Alert.created_at.desc()).limit(limit)
        )
        return list(result.scalars().all())

    async def acknowledge_alert(
        self, alert_id: uuid.UUID, acknowledge_data: AlertAcknowledge, actor_id: uuid.UUID
    ) -> Alert:
        """Acknowledge an alert."""
        result = await self.session.execute(
            select(Alert).where(Alert.id == alert_id)
        )
        alert = result.scalar_one_or_none()
        if not alert:
            raise NotFound(f"Alert {alert_id} not found")
        
        alert.status = "acknowledged"
        alert.acknowledged_by = actor_id
        alert.acknowledged_at = datetime.now(UTC)
        if acknowledge_data.comment:
            alert.extra_metadata = alert.extra_metadata or {}
            alert.extra_metadata["acknowledgment_comment"] = acknowledge_data.comment
        
        await self.session.flush()
        return alert

    async def resolve_alert(
        self, alert_id: uuid.UUID, resolve_data: AlertResolve, actor_id: uuid.UUID
    ) -> Alert:
        """Resolve an alert."""
        result = await self.session.execute(
            select(Alert).where(Alert.id == alert_id)
        )
        alert = result.scalar_one_or_none()
        if not alert:
            raise NotFound(f"Alert {alert_id} not found")
        
        alert.status = "resolved"
        alert.resolved_by = actor_id
        alert.resolved_at = datetime.now(UTC)
        alert.resolved_comment = resolve_data.comment
        
        await self.session.flush()
        return alert

    async def get_alert_stats(self, org_id: Optional[uuid.UUID] = None) -> dict[str, Any]:
        """Get alert statistics."""
        query = select(Alert)
        if org_id:
            query = query.where(Alert.org_id == org_id)
        else:
            query = query.where(Alert.org_id.is_(None))
        
        result = await self.session.execute(query)
        alerts = result.scalars().all()
        
        stats = {
            "total_alerts": len(alerts),
            "open_alerts": sum(1 for a in alerts if a.status == "open"),
            "acknowledged_alerts": sum(1 for a in alerts if a.status == "acknowledged"),
            "resolved_alerts": sum(1 for a in alerts if a.status == "resolved"),
            "critical_alerts": sum(1 for a in alerts if a.severity == "critical"),
            "warning_alerts": sum(1 for a in alerts if a.severity == "warning"),
            "by_type": {},
            "by_severity": {},
        }
        
        # Count by type
        for alert in alerts:
            stats["by_type"][alert.alert_type] = stats["by_type"].get(alert.alert_type, 0) + 1
            stats["by_severity"][alert.severity] = stats["by_severity"].get(alert.severity, 0) + 1
        
        return stats


class SystemHealthService:
    """Service for system health monitoring."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def record_health_metric(
        self,
        *,
        component: str,
        component_id: Optional[str],
        status: str,
        latency_ms: Optional[int],
        error_rate: Optional[Decimal],
        throughput: Optional[int],
        cpu_usage: Optional[Decimal],
        memory_usage: Optional[int],
        disk_usage: Optional[int],
        extra_metadata: Optional[dict[str, Any]],
    ) -> SystemHealth:
        """Record a system health metric."""
        health = SystemHealth(
            id=uuid.uuid7(),
            timestamp=datetime.now(UTC),
            component=component,
            component_id=component_id,
            status=status,
            latency_ms=latency_ms,
            error_rate=error_rate,
            throughput=throughput,
            cpu_usage=cpu_usage,
            memory_usage=memory_usage,
            disk_usage=disk_usage,
            extra_metadata=extra_metadata,
        )
        self.session.add(health)
        await self.session.flush()
        return health

    async def get_health_summary(self) -> dict[str, Any]:
        """Get overall system health summary."""
        # Get latest metrics for each component
        components_query = select(
            SystemHealth.component,
            SystemHealth.component_id,
            SystemHealth.status,
            SystemHealth.latency_ms,
            SystemHealth.error_rate,
            SystemHealth.throughput,
            func.max(SystemHealth.timestamp).label("latest_timestamp")
        ).group_by(
            SystemHealth.component,
            SystemHealth.component_id,
            SystemHealth.status,
            SystemHealth.latency_ms,
            SystemHealth.error_rate,
            SystemHealth.throughput,
        )
        
        result = await self.session.execute(components_query)
        components = {}
        overall_status = "healthy"
        
        for row in result:
            component_key = f"{row.component}_{row.component_id}" if row.component_id else row.component
            components[component_key] = {
                "status": row.status,
                "latency_ms": row.latency_ms,
                "error_rate": float(row.error_rate) if row.error_rate else None,
                "throughput": row.throughput,
                "last_updated": row.latest_timestamp.isoformat(),
            }
            
            # Determine overall status
            if row.status == "unhealthy":
                overall_status = "unhealthy"
            elif row.status == "degraded" and overall_status != "unhealthy":
                overall_status = "degraded"
        
        return {
            "overall_status": overall_status,
            "components": components,
            "last_updated": datetime.now(UTC).isoformat(),
        }

    async def get_component_history(
        self,
        component: str,
        component_id: Optional[str],
        hours: int = 24,
    ) -> list[SystemHealth]:
        """Get health history for a component."""
        cutoff_time = datetime.now(UTC) - timedelta(hours=hours)
        
        query = select(SystemHealth).where(
            SystemHealth.component == component,
            SystemHealth.timestamp >= cutoff_time
        )
        
        if component_id:
            query = query.where(SystemHealth.component_id == component_id)
        
        result = await self.session.execute(
            query.order_by(SystemHealth.timestamp.desc())
        )
        return list(result.scalars().all())


class DashboardService:
    """Service for dashboard data aggregation."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_dashboard_stats(self, org_id: Optional[uuid.UUID] = None) -> dict[str, Any]:
        """Get dashboard statistics."""
        stats = {
            "organizations": {},
            "users": {},
            "workspaces": {},
            "connectors": {},
            "api_requests": {},
            "ai_requests": {},
            "storage": {},
            "costs": {},
            "alerts": {},
        }
        
        # Organization stats
        if not org_id:  # Only show org stats for system admin
            org_result = await self.session.execute(
                select(
                    func.count(Organization.id).label("total"),
                    func.sum(case((Organization.status == "active", 1), else_=0)).label("active"),
                    func.sum(case((Organization.status == "suspended", 1), else_=0)).label("suspended"),
                )
            )
            org_row = org_result.one()
            stats["organizations"] = {
                "total": org_row.total,
                "active": org_row.active,
                "suspended": org_row.suspended,
            }
        
        # User stats
        user_query = select(func.count(User.id))
        if org_id:
            user_query = user_query.join(UserMembership, User.id == UserMembership.user_id).where(
                UserMembership.org_id == org_id
            )
        user_result = await self.session.execute(user_query)
        stats["users"]["total"] = user_result.scalar() or 0
        
        # Workspace stats
        workspace_query = select(func.count(Workspace.id))
        if org_id:
            workspace_query = workspace_query.where(Workspace.org_id == org_id)
        workspace_result = await self.session.execute(workspace_query)
        stats["workspaces"]["total"] = workspace_result.scalar() or 0
        
        # API request stats (last 24 hours)
        api_cutoff = datetime.now(UTC) - timedelta(hours=24)
        api_result = await self.session.execute(
            select(
                func.sum(UsageMetrics.metric_value).label("total"),
                func.count(UsageMetrics.id).label("count")
            )
            .where(UsageMetrics.metric_type == "api_request")
            .where(UsageMetrics.timestamp >= api_cutoff)
        )
        api_row = api_result.one()
        stats["api_requests"] = {
            "total": api_row.total or 0,
            "count": api_row.count or 0,
        }
        
        # AI request stats (last 24 hours)
        ai_result = await self.session.execute(
            select(
                func.sum(UsageMetrics.metric_value).label("total"),
                func.count(UsageMetrics.id).label("count")
            )
            .where(UsageMetrics.metric_type == "ai_request")
            .where(UsageMetrics.timestamp >= api_cutoff)
        )
        ai_row = ai_result.one()
        stats["ai_requests"] = {
            "total": ai_row.total or 0,
            "count": ai_row.count or 0,
        }
        
        # Cost stats (current month)
        today = date.today()
        month_start = today.replace(day=1)
        cost_result = await self.session.execute(
            select(func.sum(CostTracking.total_cost))
            .where(CostTracking.period_start >= month_start)
            .where(CostTracking.period_end <= today)
        )
        stats["costs"]["current_month"] = float(cost_result.scalar() or Decimal("0"))
        
        # Alert stats
        alert_query = select(func.count(Alert.id))
        if org_id:
            alert_query = alert_query.where(Alert.org_id == org_id)
        else:
            alert_query = alert_query.where(Alert.org_id.is_(None))
        
        for status in ["open", "acknowledged", "resolved"]:
            status_result = await self.session.execute(alert_query.where(Alert.status == status))
            stats["alerts"][status] = status_result.scalar() or 0
        
        return stats


# Helper for case statements
from sqlalchemy import case