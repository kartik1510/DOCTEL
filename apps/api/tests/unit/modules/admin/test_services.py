"""Unit tests for admin services.

Sprint 16 — Enterprise Administration & Operations Platform.
"""

import pytest
from datetime import datetime, timedelta, date, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch
import uuid
import hashlib

UTC = timezone.utc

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


@pytest.fixture
def mock_session():
    """Create a mock database session.

    Uses an async wrapper for ``execute`` whose result is controlled via
    ``session._result``. The kernel audit module reads the result via
    sync attribute access (e.g. ``result.scalar_one_or_none()``), so
    AsyncMock alone won't work — we hand back a ``MagicMock``.
    """
    session = AsyncMock()
    session.add = MagicMock()
    session.flush = AsyncMock()
    session.commit = AsyncMock()

    default_result = MagicMock()
    default_result.scalar_one_or_none.return_value = None
    default_result.scalars.return_value.all.return_value = []
    default_result.scalars.return_value.first.return_value = None
    session._result = default_result

    async def _async_execute(stmt, *args, **kwargs):
        return session._result

    def set_result(result):
        session._result = result

    session.set_result = set_result
    session.execute = _async_execute
    return session


@pytest.fixture
def sample_org_id():
    """Sample organization ID."""
    return uuid.UUID("123e4567-e89b-12d3-a456-426614174000")


@pytest.fixture
def sample_user_id():
    """Sample user ID."""
    return uuid.UUID("123e4567-e89b-12d3-a456-426614174001")


class TestAPIKeyService:
    """Test APIKeyService."""

    @pytest.mark.asyncio
    async def test_create_api_key(self, mock_session, sample_org_id, sample_user_id, admin_tenant):
        """Test API key creation."""
        service = APIKeyService(mock_session, actor_id=sample_user_id)

        raw_key, api_key = await service.create_api_key(
            org_id=sample_org_id,
            user_id=sample_user_id,
            name="Test Key",
            scopes=["read", "write"],
            expires_in_days=30,
        )

        assert raw_key.startswith("di_")
        assert len(raw_key) == 46  # "di_" + 43 chars from token_urlsafe(32)
        assert api_key.name == "Test Key"
        assert api_key.scopes == ["read", "write"]
        assert api_key.is_active is True
        assert api_key.expires_at is not None
        assert mock_session.add.called  # entity + audit + anchor
        assert mock_session.flush.called

    @pytest.mark.asyncio
    async def test_verify_api_key(self, mock_session, sample_org_id, sample_user_id, admin_tenant):
        """Test API key verification."""
        service = APIKeyService(mock_session, actor_id=sample_user_id)

        raw_key = "di_test_key_123456789012345678901234"
        key_hash = hashlib.sha256(raw_key.encode()).hexdigest()

        mock_api_key = APIKey(
            id=uuid.uuid7(),
            org_id=sample_org_id,
            user_id=sample_user_id,
            name="Test Key",
            key_hash=key_hash,
            key_prefix=raw_key[:8],
            scopes=["read"],
            is_active=True,
            expires_at=None,
            usage_count=0,
        )

        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = mock_api_key
        mock_session.set_result(mock_result)

        verified_key = await service.verify_api_key(raw_key)

        assert verified_key is not None
        assert verified_key.id == mock_api_key.id
        assert verified_key.usage_count == 1

    @pytest.mark.asyncio
    async def test_verify_api_key_expired(self, mock_session, sample_org_id, sample_user_id, admin_tenant):
        """Test expired key verification."""
        service = APIKeyService(mock_session, actor_id=sample_user_id)

        raw_key = "di_test_key_123456789012345678901234"
        key_hash = hashlib.sha256(raw_key.encode()).hexdigest()

        mock_api_key = APIKey(
            id=uuid.uuid7(),
            org_id=sample_org_id,
            user_id=sample_user_id,
            name="Test Key",
            key_hash=key_hash,
            key_prefix=raw_key[:8],
            scopes=["read"],
            is_active=True,
            expires_at=datetime.now(UTC) - timedelta(days=1),
            usage_count=0,
        )

        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = mock_api_key
        mock_session.set_result(mock_result)

        verified_key = await service.verify_api_key(raw_key)

        assert verified_key is None  # Expired keys should not be verified


class TestFeatureFlagService:
    """Test FeatureFlagService."""

    @pytest.mark.asyncio
    async def test_create_feature_flag(self, mock_session, sample_org_id, sample_user_id, admin_tenant):
        """Test feature flag creation."""
        service = FeatureFlagService(mock_session, actor_id=sample_user_id)

        flag = await service.create_feature_flag(
            org_id=sample_org_id,
            name="new_feature",
            description="A new feature",
            is_enabled=True,
            target_type="all",
            target_ids=None,
            rollout_percentage=50,
        )

        assert flag.name == "new_feature"
        assert flag.is_enabled is True
        assert flag.rollout_percentage == 50
        assert mock_session.add.called
        assert mock_session.flush.called

    @pytest.mark.asyncio
    async def test_check_feature_flag_enabled_for_all(self, mock_session, sample_org_id):
        """Test feature flag with 100% rollout."""
        service = FeatureFlagService(mock_session, actor_id=sample_user_id)

        mock_flag = FeatureFlag(
            id=uuid.uuid7(),
            org_id=sample_org_id,
            name="global_feature",
            description="Test",
            is_enabled=True,
            target_type="all",
            target_ids=None,
            rollout_percentage=100,
        )

        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = mock_flag
        mock_session.set_result(mock_result)

        is_enabled, reason = await service.check_feature_flag(
            flag_name="global_feature",
            org_id=sample_org_id,
        )

        assert is_enabled is True

    @pytest.mark.asyncio
    async def test_check_feature_flag_rollout_percentage(self, mock_session, sample_org_id, admin_tenant):
        """Test feature flag rollout percentage logic."""
        service = FeatureFlagService(mock_session, actor_id=sample_user_id)

        mock_flag = FeatureFlag(
            id=uuid.uuid7(),
            org_id=sample_org_id,
            name="rollout_feature",
            description="Test",
            is_enabled=True,
            target_type="orgs",
            target_ids=[],  # empty list = not in rollout
            rollout_percentage=0,
        )

        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = mock_flag
        mock_session.set_result(mock_result)

        is_enabled, reason = await service.check_feature_flag(
            flag_name="rollout_feature",
            org_id=sample_org_id,
        )

        assert is_enabled is False


class TestQuotaService:
    """Test QuotaService."""

    @pytest.mark.asyncio
    async def test_create_quota(self, mock_session, sample_org_id, sample_user_id, admin_tenant):
        """Test quota creation."""
        service = QuotaService(mock_session, actor_id=sample_user_id)

        quota = await service.create_quota(
            org_id=sample_org_id,
            workspace_id=None,
            quota_type="api_requests",
            limit_value=10000,
            period="monthly",
        )

        assert quota.quota_type == "api_requests"
        assert quota.limit_value == 10000
        assert mock_session.add.called
        assert mock_session.flush.called

    @pytest.mark.asyncio
    async def test_check_quota_within_limit(self, mock_session, sample_org_id, admin_tenant):
        """Test quota check within limit."""
        service = QuotaService(mock_session, actor_id=sample_user_id)

        mock_quota = Quota(
            id=uuid.uuid7(),
            org_id=sample_org_id,
            quota_type="api_requests",
            limit_value=10000,
            current_usage=5000,
            period="monthly",
            is_active=True,
            alert_threshold=80,
            alert_sent=False,
        )

        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = mock_quota
        mock_session.set_result(mock_result)

        is_allowed, returned_quota = await service.check_quota(
            org_id=sample_org_id,
            quota_type="api_requests",
            increment=100,
        )

        assert is_allowed is True
        assert returned_quota is not None
        assert returned_quota.current_usage == 5100  # 5000 + 100

    @pytest.mark.asyncio
    async def test_check_quota_exceeded(self, mock_session, sample_org_id, admin_tenant):
        """Test quota check exceeded."""
        service = QuotaService(mock_session, actor_id=sample_user_id)

        mock_quota = Quota(
            id=uuid.uuid7(),
            org_id=sample_org_id,
            quota_type="api_requests",
            limit_value=1000,
            current_usage=990,
            period="monthly",
            is_active=True,
            alert_threshold=80,
            alert_sent=False,
        )

        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = mock_quota
        mock_session.set_result(mock_result)

        is_allowed, returned_quota = await service.check_quota(
            org_id=sample_org_id,
            quota_type="api_requests",
            increment=100,
        )

        assert is_allowed is False

    @pytest.mark.asyncio
    async def test_quota_alert_triggering(self, mock_session, sample_org_id, admin_tenant):
        """Test quota alert triggering when threshold reached."""
        service = QuotaService(mock_session, actor_id=sample_user_id)

        mock_quota = Quota(
            id=uuid.uuid7(),
            org_id=sample_org_id,
            quota_type="api_requests",
            limit_value=1000,
            current_usage=850,  # 85% usage
            period="monthly",
            is_active=True,
            alert_threshold=80,
            alert_sent=False,
        )

        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = mock_quota
        mock_session.set_result(mock_result)

        is_allowed, returned_quota = await service.check_quota(
            org_id=sample_org_id,
            quota_type="api_requests",
            increment=50,  # would push to 90%
        )

        assert is_allowed is True
        assert returned_quota.alert_sent is True


class TestUsageAnalyticsService:
    """Test UsageAnalyticsService."""

    @pytest.mark.asyncio
    async def test_record_usage_metric(self, mock_session, sample_org_id, admin_tenant):
        """Test recording usage metric."""
        service = UsageAnalyticsService(mock_session)

        metric = await service.record_usage_metric(
            org_id=sample_org_id,
            metric_type="ai_request",
            metric_value=1000,
            metric_unit="tokens",
            resource_type="model",
            resource_id="gpt-4",
            workspace_id=None,
            user_id=None,
            extra_metadata=None,
        )

        assert metric.metric_type == "ai_request"
        assert metric.metric_value == 1000
        assert metric.org_id == sample_org_id
        assert mock_session.add.called
        assert mock_session.flush.called

    @pytest.mark.asyncio
    async def test_get_usage_analytics(self, mock_session, sample_org_id, admin_tenant):
        """Test getting usage analytics."""
        service = UsageAnalyticsService(mock_session)

        period_start = datetime.now() - timedelta(days=7)
        period_end = datetime.now()

        total_result = MagicMock()
        total_result.scalar.return_value = 10000

        breakdown_result = MagicMock()
        breakdown_result.all.return_value = [
            MagicMock(resource_type="model", resource_id="gpt-4", total=7000),
            MagicMock(resource_type="model", resource_id="gpt-3.5-turbo", total=3000),
        ]

        # Set result with custom scalar behavior
        analytics_result = MagicMock()
        analytics_result.scalar.return_value = 10000
        analytics_result.all.return_value = breakdown_result.all.return_value
        analytics_result.scalars.return_value.all.return_value = breakdown_result.all.return_value
        mock_session.set_result(analytics_result)

        analytics = await service.get_usage_analytics(
            org_id=sample_org_id,
            metric_type="ai_request",
            period_start=period_start,
            period_end=period_end,
            group_by="resource",
        )

        assert analytics["metric_type"] == "ai_request"
        assert analytics["total_value"] == 10000


class TestCostAnalyticsService:
    """Test CostAnalyticsService."""

    @pytest.mark.asyncio
    async def test_record_cost(self, mock_session, sample_org_id, admin_tenant):
        """Test cost recording."""
        service = CostAnalyticsService(mock_session)

        cost = await service.record_cost(
            org_id=sample_org_id,
            cost_type="ai_tokens",
            provider="openai",
            service="gpt-4",
            usage_quantity=1000,
            usage_unit="tokens",
            unit_cost=Decimal("0.00003"),
            period_start=date.today(),
            period_end=date.today(),
            extra_metadata=None,
        )

        assert cost.cost_type == "ai_tokens"
        assert cost.provider == "openai"
        assert cost.total_cost == Decimal("0.03")
        assert mock_session.add.called
        assert mock_session.flush.called

    @pytest.mark.asyncio
    async def test_get_cost_analytics(self, mock_session, sample_org_id):
        """Test cost analytics retrieval."""
        service = CostAnalyticsService(mock_session)

        # Default mock returns empty results
        analytics = await service.get_cost_analytics(
            org_id=sample_org_id,
            period_start=date.today(),
            period_end=date.today(),
        )

        assert "total_cost" in analytics


class TestAlertService:
    """Test AlertService."""

    @pytest.mark.asyncio
    async def test_create_alert(self, mock_session, sample_org_id, admin_tenant):
        """Test alert creation."""
        service = AlertService(mock_session, actor_id=sample_user_id)

        alert = await service.create_alert(
            org_id=sample_org_id,
            alert_type="quota_exceeded",
            severity="warning",
            title="Quota exceeded",
            description="API quota exceeded for this month",
            source="api",
            source_id=None,
            extra_metadata=None,
        )

        assert alert.alert_type == "quota_exceeded"
        assert alert.severity == "warning"
        assert alert.status == "open"
        assert mock_session.add.called
        assert mock_session.flush.called

    @pytest.mark.asyncio
    async def test_acknowledge_alert(self, mock_session, sample_org_id, sample_user_id, admin_tenant):
        """Test alert acknowledgment."""
        service = AlertService(mock_session, actor_id=sample_user_id)

        mock_alert = Alert(
            id=uuid.uuid7(),
            org_id=sample_org_id,
            alert_type="quota_exceeded",
            severity="warning",
            title="Quota exceeded",
            description="API quota exceeded",
            status="open",
            extra_metadata={},
        )

        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = mock_alert
        mock_session.set_result(mock_result)

        acknowledged = await service.acknowledge_alert(
            alert_id=mock_alert.id,
            acknowledge_data=MagicMock(comment="Working on it"),
            actor_id=sample_user_id,
        )

        assert acknowledged.status == "acknowledged"


class TestSystemHealthService:
    """Test SystemHealthService."""

    @pytest.mark.asyncio
    async def test_record_health_metric(self, mock_session, admin_tenant):
        """Test health metric recording."""
        service = SystemHealthService(mock_session)

        health = await service.record_health_metric(
            component="api",
            component_id=None,
            status="healthy",
            latency_ms=42,
            error_rate=Decimal("0.001"),
            throughput=1000,
            cpu_usage=Decimal("25.5"),
            memory_usage=512 * 1024 * 1024,
            disk_usage=10 * 1024 * 1024 * 1024,
            extra_metadata=None,
        )

        assert health.component == "api"
        assert health.status == "healthy"
        assert health.latency_ms == 42
        assert mock_session.add.called
        assert mock_session.flush.called

    @pytest.mark.asyncio
    async def test_get_health_summary(self, mock_session, sample_org_id):
        """Test health summary retrieval."""
        service = SystemHealthService(mock_session)

        summary = await service.get_health_summary()

        assert summary is not None


class TestDashboardService:
    """Test DashboardService."""

    @pytest.mark.asyncio
    async def test_get_dashboard_stats(self, mock_session, sample_org_id, admin_tenant):
        """Test dashboard stats retrieval."""
        service = DashboardService(mock_session)

        stats = await service.get_dashboard_stats(org_id=sample_org_id)

        assert "api_requests" in stats
        assert "costs" in stats
        assert "alerts" in stats