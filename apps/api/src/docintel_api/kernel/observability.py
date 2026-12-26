"""Observability system with dashboards and alerting.

Per Sprint 11 Phase 4 (Observability):
- Production dashboards for Platform Health, AI, Retrieval, GitHub, Google Drive, Workers, Database, API
- Alerts for API failures, Worker failures, Connector failures, Database failures, High latency, High error rate
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any

from docintel_api.kernel.log import get_logger

logger = get_logger(__name__)


class AlertSeverity(str, Enum):
    """Alert severity levels."""

    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


class MetricType(str, Enum):
    """Types of metrics."""

    COUNTER = "counter"
    GAUGE = "gauge"
    HISTOGRAM = "histogram"
    SUMMARY = "summary"


@dataclass
class AlertConfig:
    """Configuration for alert triggers."""

    name: str
    condition: str  # Condition expression
    severity: AlertSeverity
    enabled: bool = True
    cooldown_seconds: int = 300  # Minimum time between alerts
    description: str = ""


@dataclass
class Alert:
    """Alert instance."""

    id: str
    name: str
    severity: AlertSeverity
    message: str
    metric_name: str
    current_value: float
    threshold: float
    timestamp: datetime
    metadata: dict[str, Any] = field(default_factory=dict)


class MetricsStore:
    """Store metrics for dashboards and alerts."""

    def __init__(self, max_history_hours: int = 24) -> None:
        """Initialize metrics store.

        Args:
            max_history_hours: Maximum history to keep
        """
        self._max_history_hours = max_history_hours
        self._counters: defaultdict[str, float] = defaultdict(float)
        self._gauges: defaultdict[str, list[tuple[datetime, float]]] = defaultdict(list)
        self._histograms: defaultdict[str, list[tuple[datetime, float]]] = defaultdict(list)
        self._summaries: defaultdict[str, dict[str, float]] = defaultdict(dict)
        self._lock = threading.RLock()

    def increment_counter(self, name: str, value: float = 1.0) -> None:
        """Increment a counter metric.

        Args:
            name: Metric name
            value: Value to add
        """
        with self._lock:
            self._counters[name] += value

    def set_gauge(self, name: str, value: float) -> None:
        """Set a gauge metric value.

        Args:
            name: Metric name
            value: Gauge value
        """
        with self._lock:
            now = datetime.now(timezone.utc)
            self._gauges[name].append((now, value))
            self._cleanup_old_gauges(name, now)

    def record_histogram_value(self, name: str, value: float) -> None:
        """Record a histogram value.

        Args:
            name: Metric name
            value: Histogram value
        """
        with self._lock:
            now = datetime.now(timezone.utc)
            self._histograms[name].append((now, value))
            self._cleanup_old_histograms(name, now)

    def update_summary(self, name: str, value: float) -> None:
        """Update a summary statistic.

        Args:
            name: Metric name
            value: Summary value
        """
        with self._lock:
            current = self._summaries[name]

            if "count" not in current:
                current["count"] = 0
                current["sum"] = 0.0
                current["min"] = float("inf")
                current["max"] = float("-inf")

            current["count"] += 1
            current["sum"] += value
            current["min"] = min(current["min"], value)
            current["max"] = max(current["max"], value)
            current["avg"] = current["sum"] / current["count"]
            current["last_value"] = value
            current["last_updated"] = datetime.now(timezone.utc).isoformat()

    def _cleanup_old_gauges(self, name: str, now: datetime) -> None:
        """Remove old gauge values.

        Args:
            name: Metric name
            now: Current timestamp
        """
        cutoff = now - timedelta(hours=self._max_history_hours)
        self._gauges[name] = [
            (ts, val) for ts, val in self._gauges[name] if ts >= cutoff
        ]

    def _cleanup_old_histograms(self, name: str, now: datetime) -> None:
        """Remove old histogram values.

        Args:
            name: Metric name
            now: Current timestamp
        """
        cutoff = now - timedelta(hours=self._max_history_hours)
        self._histograms[name] = [
            (ts, val) for ts, val in self._histograms[name] if ts >= cutoff
        ]

    def get_counter(self, name: str) -> float:
        """Get counter value.

        Args:
            name: Metric name

        Returns:
            Counter value
        """
        with self._lock:
            return self._counters.get(name, 0.0)

    def get_gauge_history(self, name: str) -> list[tuple[datetime, float]]:
        """Get gauge value history.

        Args:
            name: Metric name

        Returns:
            List of (timestamp, value) tuples
        """
        with self._lock:
            return list(self._gauges.get(name, []))

    def get_histogram_stats(self, name: str) -> dict[str, float]:
        """Get histogram statistics.

        Args:
            name: Metric name

        Returns:
            Dictionary of statistics
        """
        with self._lock:
            values = [val for ts, val in self._histograms.get(name, [])]
            if not values:
                return {}

            values_sorted = sorted(values)
            n = len(values)
            return {
                "count": n,
                "min": values_sorted[0],
                "max": values_sorted[-1],
                "mean": sum(values_sorted) / n,
                "p50": values_sorted[int(n * 0.5)] if n > 0 else 0.0,
                "p95": values_sorted[int(n * 0.95)] if n > 0 else 0.0,
                "p99": values_sorted[int(n * 0.99)] if n > 0 else 0.0,
            }

    def get_summary(self, name: str) -> dict[str, float] | None:
        """Get summary statistics.

        Args:
            name: Metric name

        Returns:
            Summary statistics or None
        """
        with self._lock:
            return self._summaries.get(name) if name in self._summaries else None


class Dashboard:
    """Production dashboard for monitoring system health."""

    def __init__(self, name: str, description: str = "") -> None:
        """Initialize dashboard.

        Args:
            name: Dashboard name
            description: Dashboard description
        """
        self._name = name
        self._description = description
        self._metrics_store = MetricsStore()
        self._panels: list[dict[str, Any]] = []
        self._alerts: list[Alert] = []
        self._alert_configs: list[AlertConfig] = []
        self._alert_history: list[Alert] = []
        self._lock = threading.RLock()

    @property
    def name(self) -> str:
        """Get dashboard name."""
        return self._name

    def add_panel(
        self,
        title: str,
        metric_type: MetricType,
        metric_name: str,
        description: str = "",
        chart_type: str = "line",
    ) -> None:
        """Add a panel to the dashboard.

        Args:
            title: Panel title
            metric_type: Type of metric
            metric_name: Metric name
            description: Panel description
            chart_type: Type of chart
        """
        panel = {
            "title": title,
            "metric_type": metric_type.value,
            "metric_name": metric_name,
            "description": description,
            "chart_type": chart_type,
        }
        self._panels.append(panel)
        logger.info("dashboard_panel_added", dashboard=self._name, panel=title, metric=metric_name)

    def add_alert_config(self, config: AlertConfig) -> None:
        """Add alert configuration.

        Args:
            config: Alert configuration
        """
        self._alert_configs.append(config)
        logger.info("alert_config_added", dashboard=self._name, alert=config.name)

    def record_metric(self, metric_type: MetricType, name: str, value: float) -> None:
        """Record a metric value.

        Args:
            metric_type: Type of metric
            name: Metric name
            value: Metric value
        """
        match metric_type:
            case MetricType.COUNTER:
                self._metrics_store.increment_counter(name, value)
            case MetricType.GAUGE:
                self._metrics_store.set_gauge(name, value)
            case MetricType.HISTOGRAM:
                self._metrics_store.record_histogram_value(name, value)
            case MetricType.SUMMARY:
                self._metrics_store.update_summary(name, value)

        # Check alerts
        self._check_alerts(name, value)

    def _check_alerts(self, metric_name: str, value: float) -> None:
        """Check if any alerts should be triggered.

        Args:
            metric_name: Metric name
            value: Current metric value
        """
        now = datetime.now(timezone.utc)

        for config in self._alert_configs:
            if not config.enabled:
                continue

            # Simple condition evaluation (extendable for complex expressions)
            if metric_name in config.condition:
                # Parse condition: "metric_name > threshold"
                try:
                    parts = config.condition.split()
                    if len(parts) >= 3:
                        threshold = float(parts[2])
                        operator = parts[1]

                        triggered = False
                        if operator == ">":
                            triggered = value > threshold
                        elif operator == "<":
                            triggered = value < threshold
                        elif operator == ">=":
                            triggered = value >= threshold
                        elif operator == "<=":
                            triggered = value <= threshold
                        elif operator == "==":
                            triggered = abs(value - threshold) < 0.001
                        elif operator == "!=":
                            triggered = abs(value - threshold) >= 0.001

                        if triggered:
                            self._trigger_alert(config, metric_name, value, threshold, now)
                except Exception as exc:
                    logger.warning("alert_evaluation_failed", alert=config.name, error=str(exc))

    def _trigger_alert(
        self,
        config: AlertConfig,
        metric_name: str,
        value: float,
        threshold: float,
        timestamp: datetime,
    ) -> None:
        """Trigger an alert.

        Args:
            config: Alert configuration
            metric_name: Metric name
            value: Current metric value
            threshold: Alert threshold
            timestamp: Alert timestamp
        """
        # Check cooldown
        recent_alerts = [
            alert for alert in self._alert_history
            if alert.name == config.name
            and (timestamp - alert.timestamp).total_seconds() < config.cooldown_seconds
        ]

        if recent_alerts:
            return

        alert = Alert(
            id=f"{self._name}_{config.name}_{timestamp.timestamp()}",
            name=config.name,
            severity=config.severity,
            message=f"{config.description}: {metric_name} = {value:.2f} (threshold: {threshold:.2f})",
            metric_name=metric_name,
            current_value=value,
            threshold=threshold,
            timestamp=timestamp,
        )

        self._alerts.append(alert)
        self._alert_history.append(alert)

        # Keep only recent alert history
        if len(self._alert_history) > 1000:
            self._alert_history = self._alert_history[-1000:]

        logger.warning(
            "alert_triggered",
            dashboard=self._name,
            alert=config.name,
            severity=config.severity.value,
            metric=metric_name,
            value=value,
            threshold=threshold,
        )

    def get_dashboard_data(self) -> dict[str, Any]:
        """Get complete dashboard data.

        Returns:
            Dashboard data including metrics, alerts, and panels
        """
        with self._lock:
            panels_data = []
            for panel in self._panels:
                panel_data = panel.copy()

                match panel["metric_type"]:
                    case "counter":
                        panel_data["current_value"] = self._metrics_store.get_counter(panel["metric_name"])
                    case "gauge":
                        history = self._metrics_store.get_gauge_history(panel["metric_name"])
                        panel_data["current_value"] = history[-1][1] if history else 0.0
                        panel_data["history"] = [(ts.isoformat(), val) for ts, val in history[-60:]]  # Last 60 data points
                    case "histogram":
                        panel_data["stats"] = self._metrics_store.get_histogram_stats(panel["metric_name"])
                    case "summary":
                        panel_data["stats"] = self._metrics_store.get_summary(panel["metric_name"])

                panels_data.append(panel_data)

            return {
                "name": self._name,
                "description": self._description,
                "panels": panels_data,
                "active_alerts": [
                    {
                        "id": alert.id,
                        "name": alert.name,
                        "severity": alert.severity.value,
                        "message": alert.message,
                        "metric_name": alert.metric_name,
                        "current_value": alert.current_value,
                        "threshold": alert.threshold,
                        "timestamp": alert.timestamp.isoformat(),
                    }
                    for alert in self._alerts
                ],
                "alert_count": len(self._alerts),
                "last_updated": datetime.now(timezone.utc).isoformat(),
            }


# Global dashboard registry
_dashboards: dict[str, Dashboard] = {}
_dashboards_lock = threading.RLock()


def get_dashboard(name: str, description: str = "") -> Dashboard:
    """Get or create a dashboard.

    Args:
        name: Dashboard name
        description: Dashboard description

    Returns:
        Dashboard instance
    """
    with _dashboards_lock:
        if name not in _dashboards:
            _dashboards[name] = Dashboard(name, description)
        return _dashboards[name]


def get_all_dashboard_data() -> dict[str, dict[str, Any]]:
    """Get data from all dashboards.

    Returns:
        Dictionary of dashboard data
    """
    with _dashboards_lock:
        return {name: dashboard.get_dashboard_data() for name, dashboard in _dashboards.items()}


def get_active_alerts(severity: AlertSeverity | None = None) -> list[dict[str, Any]]:
    """Get all active alerts.

    Args:
        severity: Optional severity filter

    Returns:
        List of active alerts
    """
    all_alerts = []

    with _dashboards_lock:
        for dashboard in _dashboards.values():
            for alert in dashboard._alerts:
                if severity is None or alert.severity == severity:
                    all_alerts.append({
                        "dashboard": dashboard.name,
                        "id": alert.id,
                        "name": alert.name,
                        "severity": alert.severity.value,
                        "message": alert.message,
                        "metric_name": alert.metric_name,
                        "current_value": alert.current_value,
                        "threshold": alert.threshold,
                        "timestamp": alert.timestamp.isoformat(),
                    })

    # Sort by timestamp, most recent first
    all_alerts.sort(key=lambda x: x["timestamp"], reverse=True)
    return all_alerts


def initialize_production_dashboards() -> None:
    """Initialize production dashboards with standard configuration."""

    # Platform Health Dashboard
    platform_health = get_dashboard(
        "platform_health",
        "Overall platform health and system status",
    )

    platform_health.add_panel(
        "System Load",
        MetricType.GAUGE,
        "system.load_average",
        "Average system load",
        "gauge",
    )
    platform_health.add_panel(
        "Memory Usage",
        MetricType.GAUGE,
        "system.memory_usage_percent",
        "Memory usage percentage",
        "gauge",
    )
    platform_health.add_panel(
        "Disk Usage",
        MetricType.GAUGE,
        "system.disk_usage_percent",
        "Disk usage percentage",
        "gauge",
    )
    platform_health.add_alert_config(
        AlertConfig(
            name="high_load",
            condition="system.load_average > 4.0",
            severity=AlertSeverity.WARNING,
            description="High system load detected",
        )
    )
    platform_health.add_alert_config(
        AlertConfig(
            name="critical_memory",
            condition="system.memory_usage_percent > 90.0",
            severity=AlertSeverity.CRITICAL,
            description="Critical memory usage",
        )
    )

    # API Dashboard
    api_dashboard = get_dashboard(
        "api",
        "API performance and health monitoring",
    )

    api_dashboard.add_panel("Request Rate", MetricType.GAUGE, "api.requests_per_second", "Requests per second", "gauge")
    api_dashboard.add_panel("Response Time", MetricType.HISTOGRAM, "api.response_time_ms", "API response time", "line")
    api_dashboard.add_panel("Error Rate", MetricType.GAUGE, "api.error_rate_percent", "Error rate percentage", "gauge")
    api_dashboard.add_panel("Active Connections", MetricType.GAUGE, "api.active_connections", "Active connections", "gauge")

    api_dashboard.add_alert_config(
        AlertConfig(
            name="high_error_rate",
            condition="api.error_rate_percent > 5.0",
            severity=AlertSeverity.ERROR,
            description="High API error rate",
        )
    )
    api_dashboard.add_alert_config(
        AlertConfig(
            name="slow_response_time",
            condition="api.response_time_ms.p95 > 2000",
            severity=AlertSeverity.WARNING,
            description="Slow API response times",
        )
    )

    # AI Dashboard
    ai_dashboard = get_dashboard(
        "ai",
        "AI operations performance and costs",
    )

    ai_dashboard.add_panel("Generation Requests", MetricType.COUNTER, "ai.generation_requests", "AI generation requests", "line")
    ai_dashboard.add_panel("Generation Time", MetricType.HISTOGRAM, "ai.generation_time_ms", "AI generation time", "line")
    ai_dashboard.add_panel("Token Usage", MetricType.COUNTER, "ai.tokens_used", "Tokens consumed", "line")
    ai_dashboard.add_panel("Cost", MetricType.GAUGE, "ai.cost_usd", "AI costs in USD", "gauge")

    ai_dashboard.add_alert_config(
        AlertConfig(
            name="slow_generation",
            condition="ai.generation_time_ms.p95 > 30000",
            severity=AlertSeverity.WARNING,
            description="Slow AI generation times",
        )
    )

    # Retrieval Dashboard
    retrieval_dashboard = get_dashboard(
        "retrieval",
        "Knowledge retrieval performance and quality",
    )

    retrieval_dashboard.add_panel("Retrieval Requests", MetricType.COUNTER, "retrieval.requests", "Retrieval requests", "line")
    retrieval_dashboard.add_panel("Retrieval Time", MetricType.HISTOGRAM, "retrieval.response_time_ms", "Retrieval response time", "line")
    retrieval_dashboard.add_panel("Relevance Score", MetricType.SUMMARY, "retrieval.relevance_score", "Retrieval relevance scores", "line")
    retrieval_dashboard.add_panel("Cache Hit Rate", MetricType.GAUGE, "retrieval.cache_hit_rate_percent", "Cache hit rate", "gauge")

    retrieval_dashboard.add_alert_config(
        AlertConfig(
            name="low_relevance",
            condition="retrieval.relevance_score.avg < 0.5",
            severity=AlertSeverity.WARNING,
            description="Low retrieval relevance scores",
        )
    )

    # GitHub Dashboard
    github_dashboard = get_dashboard(
        "github",
        "GitHub connector performance and health",
    )

    github_dashboard.add_panel("Sync Requests", MetricType.COUNTER, "github.sync_requests", "GitHub sync requests", "line")
    github_dashboard.add_panel("Sync Time", MetricType.HISTOGRAM, "github.sync_time_ms", "GitHub sync time", "line")
    github_dashboard.add_panel("Webhook Processing Time", MetricType.HISTOGRAM, "github.webhook_time_ms", "Webhook processing time", "line")
    github_dashboard.add_panel("Active Connections", MetricType.GAUGE, "github.active_connections", "Active connections", "gauge")

    github_dashboard.add_alert_config(
        AlertConfig(
            name="github_sync_failure",
            condition="github.error_rate_percent > 10.0",
            severity=AlertSeverity.ERROR,
            description="High GitHub error rate",
        )
    )

    # Google Drive Dashboard
    googledrive_dashboard = get_dashboard(
        "googledrive",
        "Google Drive connector performance and health",
    )

    googledrive_dashboard.add_panel("Sync Requests", MetricType.COUNTER, "googledrive.sync_requests", "Google Drive sync requests", "line")
    googledrive_dashboard.add_panel("Sync Time", MetricType.HISTOGRAM, "googledrive.sync_time_ms", "Google Drive sync time", "line")
    googledrive_dashboard.add_panel("Files Processed", MetricType.COUNTER, "googledrive.files_processed", "Files processed", "line")
    googledrive_dashboard.add_panel("Storage Used", MetricType.GAUGE, "googledrive.storage_used_mb", "Storage used in MB", "gauge")

    googledrive_dashboard.add_alert_config(
        AlertConfig(
            name="googledrive_sync_failure",
            condition="googledrive.error_rate_percent > 10.0",
            severity=AlertSeverity.ERROR,
            description="High Google Drive error rate",
        )
    )

    # Workers Dashboard
    workers_dashboard = get_dashboard(
        "workers",
        "Celery worker performance and health",
    )

    workers_dashboard.add_panel("Tasks Processed", MetricType.COUNTER, "workers.tasks_processed", "Tasks processed", "line")
    workers_dashboard.add_panel("Task Duration", MetricType.HISTOGRAM, "workers.task_duration_ms", "Task duration", "line")
    workers_dashboard.add_panel("Active Workers", MetricType.GAUGE, "workers.active_count", "Active worker count", "gauge")
    workers_dashboard.add_panel("Queue Size", MetricType.GAUGE, "workers.queue_size", "Task queue size", "gauge")

    workers_dashboard.add_alert_config(
        AlertConfig(
            name="worker_overload",
            condition="workers.queue_size > 1000",
            severity=AlertSeverity.WARNING,
            description="Worker queue overload",
        )
    )
    workers_dashboard.add_alert_config(
        AlertConfig(
            name="worker_failure",
            condition="workers.error_rate_percent > 5.0",
            severity=AlertSeverity.ERROR,
            description="High worker error rate",
        )
    )

    # Database Dashboard
    database_dashboard = get_dashboard(
        "database",
        "Database performance and health",
    )

    database_dashboard.add_panel("Query Duration", MetricType.HISTOGRAM, "database.query_duration_ms", "Query duration", "line")
    database_dashboard.add_panel("Connections", MetricType.GAUGE, "database.active_connections", "Active connections", "gauge")
    database_dashboard.add_panel("Transaction Rate", MetricType.GAUGE, "database.transactions_per_second", "Transactions per second", "gauge")
    database_dashboard.add_panel("Cache Hit Rate", MetricType.GAUGE, "database.cache_hit_rate_percent", "Cache hit rate", "gauge")

    database_dashboard.add_alert_config(
        AlertConfig(
            name="slow_queries",
            condition="database.query_duration_ms.p95 > 1000",
            severity=AlertSeverity.WARNING,
            description="Slow database queries",
        )
    )
    database_dashboard.add_alert_config(
        AlertConfig(
            name="database_connection_exhaustion",
            condition="database.active_connections > 100",
            severity=AlertSeverity.CRITICAL,
            description="Database connection pool exhaustion",
        )
    )

    logger.info("production_dashboards_initialized", dashboards_count=len(_dashboards))