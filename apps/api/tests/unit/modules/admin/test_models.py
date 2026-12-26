"""Unit tests for admin models.

Sprint 16 — Enterprise Administration & Operations Platform.
"""

import pytest
from datetime import datetime, timedelta
from decimal import Decimal

from docintel_api.modules.admin.models import (
    Alert,
    APIKey,
    CostTracking,
    FeatureFlag,
    Quota,
    SystemHealth,
    UsageMetrics,
)


class TestAPIKey:
    """Test APIKey model."""

    def test_api_key_creation(self):
        """Test API key model creation."""
        key = APIKey(
            name="Test API Key",
            org_id="123e4567-e89b-12d3-a456-426614174000",
            user_id="123e4567-e89b-12d3-a456-426614174001",
            key_hash="hash",
            key_prefix="prefix",
            scopes=["read", "write"],
            is_active=True,
        )
        assert key.name == "Test API Key"
        assert key.is_active is True
        # Defaults are applied at flush time, so direct constructor calls leave
        # the attribute unassigned. Treat ``None`` and missing as 0 here.
        assert (key.usage_count or 0) == 0

    def test_api_key_expiration(self):
        """Test API key expiration logic."""
        future = datetime.now() + timedelta(days=30)
        past = datetime.now() - timedelta(days=1)
        
        future_key = APIKey(
            name="Future Key",
            org_id="123e4567-e89b-12d3-a456-426614174000",
            key_hash="hash",
            key_prefix="prefix",
            scopes=["read"],
            expires_at=future,
        )
        
        past_key = APIKey(
            name="Past Key",
            org_id="123e4567-e89b-12d3-a456-426614174000",
            key_hash="hash",
            key_prefix="prefix",
            scopes=["read"],
            expires_at=past,
        )
        
        assert future_key.expires_at > datetime.now()
        assert past_key.expires_at < datetime.now()


class TestFeatureFlag:
    """Test FeatureFlag model."""

    def test_feature_flag_creation(self):
        """Test feature flag model creation."""
        flag = FeatureFlag(
            name="new_feature",
            org_id="123e4567-e89b-12d3-a456-426614174000",
            description="A new feature",
            is_enabled=True,
            target_type="orgs",
            target_ids=["123e4567-e89b-12d3-a456-426614174001"],
            rollout_percentage=50,
        )
        assert flag.name == "new_feature"
        assert flag.is_enabled is True
        assert flag.rollout_percentage == 50

    def test_global_feature_flag(self):
        """Test global feature flag (no org_id)."""
        flag = FeatureFlag(
            name="global_feature",
            description="Global feature",
            is_enabled=False,
            target_type="all",
            rollout_percentage=0,
        )
        assert flag.org_id is None
        assert flag.target_type == "all"


class TestQuota:
    """Test Quota model."""

    def test_quota_creation(self):
        """Test quota model creation."""
        reset_time = datetime.now() + timedelta(days=30)
        quota = Quota(
            org_id="123e4567-e89b-12d3-a456-426614174000",
            workspace_id="123e4567-e89b-12d3-a456-426614174001",
            quota_type="api_requests",
            limit_value=10000,
            period="monthly",
            current_usage=5000,
            reset_at=reset_time,
            is_active=True,
            alert_threshold=80,
            alert_sent=False,
        )
        assert quota.quota_type == "api_requests"
        assert quota.limit_value == 10000
        assert quota.current_usage == 5000
        assert quota.alert_threshold == 80

    def test_quota_usage_percentage(self):
        """Test quota usage percentage calculation."""
        quota = Quota(
            org_id="123e4567-e89b-12d3-a456-426614174000",
            quota_type="storage",
            limit_value=1000,
            period="monthly",
            current_usage=750,
        )
        percentage = (quota.current_usage / quota.limit_value) * 100
        assert percentage == 75.0


class TestUsageMetrics:
    """Test UsageMetrics model."""

    def test_usage_metrics_creation(self):
        """Test usage metrics model creation."""
        metric = UsageMetrics(
            org_id="123e4567-e89b-12d3-a456-426614174000",
            workspace_id="123e4567-e89b-12d3-a456-426614174001",
            user_id="123e4567-e89b-12d3-a456-426614174002",
            metric_type="ai_request",
            metric_value=1000,
            metric_unit="tokens",
            resource_type="model",
            resource_id="gpt-4",
        )
        assert metric.metric_type == "ai_request"
        assert metric.metric_value == 1000
        assert metric.metric_unit == "tokens"


class TestCostTracking:
    """Test CostTracking model."""

    def test_cost_tracking_creation(self):
        """Test cost tracking model creation."""
        cost = CostTracking(
            org_id="123e4567-e89b-12d3-a456-426614174000",
            cost_type="ai_tokens",
            provider="openai",
            service="gpt-4",
            usage_quantity=1000,
            usage_unit="tokens",
            unit_cost=Decimal("0.01"),
            total_cost=Decimal("10.00"),
            currency="USD",
        )
        assert cost.cost_type == "ai_tokens"
        assert cost.provider == "openai"
        assert cost.total_cost == Decimal("10.00")
        assert cost.currency == "USD"

    def test_cost_calculation(self):
        """Test cost calculation."""
        unit_cost = Decimal("0.01")
        quantity = 1000
        total_cost = unit_cost * Decimal(quantity)
        assert total_cost == Decimal("10.00")


class TestAlert:
    """Test Alert model."""

    def test_alert_creation(self):
        """Test alert model creation."""
        alert = Alert(
            org_id="123e4567-e89b-12d3-a456-426614174000",
            alert_type="quota_exceeded",
            severity="warning",
            title="API quota exceeded",
            description="API request quota has been exceeded",
            status="open",
            source="quota_service",
        )
        assert alert.alert_type == "quota_exceeded"
        assert alert.severity == "warning"
        assert alert.status == "open"

    def test_alert_lifecycle(self):
        """Test alert lifecycle states."""
        alert = Alert(
            org_id="123e4567-e89b-12d3-a456-426614174000",
            alert_type="system_down",
            severity="critical",
            title="System is down",
            status="open",
        )
        
        # Acknowledge
        alert.status = "acknowledged"
        assert alert.status == "acknowledged"
        
        # Resolve
        alert.status = "resolved"
        assert alert.status == "resolved"


class TestSystemHealth:
    """Test SystemHealth model."""

    def test_system_health_creation(self):
        """Test system health model creation."""
        health = SystemHealth(
            component="api",
            component_id="api-1",
            status="healthy",
            latency_ms=50,
            error_rate=Decimal("0.001"),
            throughput=1000,
            cpu_usage=Decimal("45.5"),
            memory_usage=1024 * 1024 * 512,  # 512MB
        )
        assert health.component == "api"
        assert health.status == "healthy"
        assert health.latency_ms == 50
        assert health.cpu_usage == Decimal("45.5")

    def test_health_status_values(self):
        """Test valid health status values."""
        valid_statuses = ["healthy", "degraded", "unhealthy", "unknown"]
        for status in valid_statuses:
            health = SystemHealth(
                component="test",
                status=status,
            )
            assert health.status == status


class TestModelIntegration:
    """Test model integration scenarios."""

    def test_quota_alert_scenario(self):
        """Test scenario where quota triggers alert."""
        # Create quota near limit
        quota = Quota(
            org_id="123e4567-e89b-12d3-a456-426614174000",
            quota_type="api_requests",
            limit_value=10000,
            period="monthly",
            current_usage=8500,  # 85% usage
            alert_threshold=80,
        )
        
        # Should trigger alert
        usage_percentage = (quota.current_usage / quota.limit_value) * 100
        assert usage_percentage >= quota.alert_threshold
        assert (quota.alert_sent or False) is False  # Not sent yet
        
        # Create corresponding alert
        alert = Alert(
            org_id=quota.org_id,
            alert_type="quota_exceeded",
            severity="warning",
            title=f"Quota threshold exceeded: {quota.quota_type}",
            description=f"Usage has reached {usage_percentage:.1f}% of the limit",
            status="open",
            source="quota_service",
            source_id=str(quota.id),
        )
        
        assert alert.alert_type == "quota_exceeded"
        assert "85.0%" in alert.description

    def test_cost_tracking_aggregation(self):
        """Test scenario for cost aggregation."""
        costs = [
            CostTracking(
                org_id="123e4567-e89b-12d3-a456-426614174000",
                cost_type="ai_tokens",
                provider="openai",
                service="gpt-4",
                usage_quantity=1000,
                unit_cost=Decimal("0.01"),
                total_cost=Decimal("10.00"),
                currency="USD",
            ),
            CostTracking(
                org_id="123e4567-e89b-12d3-a456-426614174000",
                cost_type="ai_tokens",
                provider="openai",
                service="gpt-3.5-turbo",
                usage_quantity=5000,
                unit_cost=Decimal("0.001"),
                total_cost=Decimal("5.00"),
                currency="USD",
            ),
        ]
        
        total_cost = sum(cost.total_cost for cost in costs)
        assert total_cost == Decimal("15.00")
        
        by_provider = {}
        for cost in costs:
            by_provider[cost.provider] = by_provider.get(cost.provider, Decimal("0")) + cost.total_cost
        
        assert by_provider["openai"] == Decimal("15.00")