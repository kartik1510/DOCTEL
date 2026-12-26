"""Connector health monitoring and status tracking.

Per Sprint 11 Phase 3 (Reliability):
- Connector health monitoring
- Automatic health checks
- Status tracking and reporting
- Alert threshold management
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any

from docintel_api.kernel.log import get_logger

logger = get_logger(__name__)


class ConnectorStatus(str, Enum):
    """Connector health status."""

    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNHEALTHY = "unhealthy"
    UNKNOWN = "unknown"


class ConnectorType(str, Enum):
    """Connector types."""

    GITHUB = "github"
    GOOGLE_DRIVE = "google_drive"
    SLACK = "slack"
    JIRA = "jira"
    CONFLUENCE = "confluence"
    ONEDRIVE = "onedrive"


@dataclass
class HealthCheckConfig:
    """Configuration for health checks."""

    check_interval_seconds: int = 60  # How often to run health checks
    timeout_seconds: int = 10  # Timeout for health check operations
    failure_threshold: int = 3  # Consecutive failures before marking unhealthy
    recovery_threshold: int = 2  # Consecutive successes before marking healthy
    alert_threshold_percent: float = 0.8  # Alert if success rate falls below this


@dataclass
class HealthCheckResult:
    """Result of a health check."""

    status: ConnectorStatus
    timestamp: datetime
    error_message: str | None = None
    response_time_ms: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    consecutive_failures: int = 0
    consecutive_successes: int = 0
    success_rate: float = 1.0


class ConnectorHealthMonitor:
    """Monitors health status of connectors."""

    def __init__(
        self,
        connector_type: ConnectorType,
        connector_id: str,
        config: HealthCheckConfig | None = None,
    ) -> None:
        """Initialize connector health monitor.

        Args:
            connector_type: Type of connector
            connector_id: Unique identifier for the connector instance
            config: Health check configuration
        """
        self._connector_type = connector_type
        self._connector_id = connector_id
        self._config = config or HealthCheckConfig()

        self._current_status = ConnectorStatus.UNKNOWN
        self._last_result: HealthCheckResult | None = None
        self._health_history: list[HealthCheckResult] = []
        self._lock = threading.RLock()

        logger.info(
            "connector_health_monitor_initialized",
            connector_type=connector_type.value,
            connector_id=connector_id,
            check_interval=self._config.check_interval_seconds,
        )

    @property
    def status(self) -> ConnectorStatus:
        """Get current connector status."""
        with self._lock:
            return self._current_status

    @property
    def last_result(self) -> HealthCheckResult | None:
        """Get last health check result."""
        with self._lock:
            return self._last_result

    def record_health_check(
        self,
        is_healthy: bool,
        error_message: str | None = None,
        response_time_ms: float | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> HealthCheckResult:
        """Record a health check result.

        Args:
            is_healthy: Whether the health check passed
            error_message: Error message if unhealthy
            response_time_ms: Response time in milliseconds
            metadata: Additional health check metadata

        Returns:
            Health check result
        """
        with self._lock:
            timestamp = datetime.now(timezone.utc)

            # Determine consecutive failures/successes
            if self._last_result:
                if is_healthy:
                    consecutive_successes = self._last_result.consecutive_successes + 1
                    consecutive_failures = 0
                else:
                    consecutive_failures = self._last_result.consecutive_failures + 1
                    consecutive_successes = 0
            else:
                consecutive_successes = 1 if is_healthy else 0
                consecutive_failures = 0 if is_healthy else 1

            # Calculate success rate based on recent history
            recent_checks = self._get_recent_checks(20)  # Last 20 checks
            success_count = sum(1 for check in recent_checks if check.status in [ConnectorStatus.HEALTHY, ConnectorStatus.DEGRADED])
            success_rate = success_count / len(recent_checks) if recent_checks else 0.0

            # Determine overall status
            if not is_healthy:
                new_status = ConnectorStatus.UNHEALTHY if consecutive_failures >= self._config.failure_threshold else ConnectorStatus.DEGRADED
            else:
                if consecutive_successes >= self._config.recovery_threshold:
                    new_status = ConnectorStatus.HEALTHY
                elif success_rate < self._config.alert_threshold_percent:
                    new_status = ConnectorStatus.DEGRADED
                else:
                    new_status = ConnectorStatus.HEALTHY

            result = HealthCheckResult(
                status=new_status,
                timestamp=timestamp,
                error_message=error_message,
                response_time_ms=response_time_ms,
                metadata=metadata or {},
                consecutive_failures=consecutive_failures,
                consecutive_successes=consecutive_successes,
                success_rate=success_rate,
            )

            self._last_result = result
            self._current_status = new_status
            self._health_history.append(result)

            # Keep only recent history (last 100 checks)
            if len(self._health_history) > 100:
                self._health_history = self._health_history[-100:]

            # Log significant status changes
            if result.status != self._current_status:
                logger.info(
                    "connector_status_changed",
                    connector_type=self._connector_type.value,
                    connector_id=self._connector_id,
                    old_status=self._current_status.value,
                    new_status=result.status.value,
                    consecutive_failures=consecutive_failures,
                )

            return result

    def _get_recent_checks(self, count: int) -> list[HealthCheckResult]:
        """Get recent health check results.

        Args:
            count: Number of recent checks to return

        Returns:
            List of recent health check results
        """
        return self._health_history[-count:] if self._health_history else []

    def get_health_summary(self) -> dict[str, Any]:
        """Get summary of connector health.

        Returns:
            Health summary dictionary
        """
        with self._lock:
            recent_checks = self._get_recent_checks(20)

            if not recent_checks:
                return {
                    "connector_type": self._connector_type.value,
                    "connector_id": self._connector_id,
                    "status": self._current_status.value,
                    "last_check": None,
                    "check_count": 0,
                    "success_rate": 0.0,
                    "avg_response_time_ms": None,
                    "consecutive_failures": 0,
                    "requires_attention": False,
                }

            # Calculate statistics
            success_count = sum(1 for check in recent_checks if check.status in [ConnectorStatus.HEALTHY, ConnectorStatus.DEGRADED])
            response_times = [check.response_time_ms for check in recent_checks if check.response_time_ms is not None]

            return {
                "connector_type": self._connector_type.value,
                "connector_id": self._connector_id,
                "status": self._current_status.value,
                "last_check": self._last_result.timestamp.isoformat() if self._last_result else None,
                "check_count": len(recent_checks),
                "success_rate": success_count / len(recent_checks),
                "avg_response_time_ms": sum(response_times) / len(response_times) if response_times else None,
                "consecutive_failures": self._last_result.consecutive_failures if self._last_result else 0,
                "requires_attention": self._current_status in [ConnectorStatus.UNHEALTHY, ConnectorStatus.DEGRADED],
                "error_message": self._last_result.error_message if self._last_result else None,
            }


# Global connector health monitor registry
_connector_monitors: dict[str, ConnectorHealthMonitor] = {}
_connector_monitors_lock = threading.RLock()


def get_connector_monitor(
    connector_type: ConnectorType,
    connector_id: str,
    config: HealthCheckConfig | None = None,
) -> ConnectorHealthMonitor:
    """Get or create a connector health monitor.

    Args:
        connector_type: Type of connector
        connector_id: Unique identifier for the connector
        config: Optional health check configuration

    Returns:
        Connector health monitor instance
    """
    monitor_key = f"{connector_type.value}:{connector_id}"

    with _connector_monitors_lock:
        if monitor_key not in _connector_monitors:
            _connector_monitors[monitor_key] = ConnectorHealthMonitor(connector_type, connector_id, config)
        return _connector_monitors[monitor_key]


def get_all_connector_health() -> dict[str, dict[str, Any]]:
    """Get health status of all monitored connectors.

    Returns:
        Dictionary of connector health summaries
    """
    with _connector_monitors_lock:
        return {key: monitor.get_health_summary() for key, monitor in _connector_monitors.items()}


def get_unhealthy_connectors() -> list[dict[str, Any]]:
    """Get list of unhealthy connectors.

    Returns:
        List of unhealthy connector summaries
    """
    with _connector_monitors_lock:
        return [
            monitor.get_health_summary()
            for monitor in _connector_monitors.values()
            if monitor.status in [ConnectorStatus.UNHEALTHY, ConnectorStatus.DEGRADED]
        ]


def get_connectors_requiring_attention() -> list[dict[str, Any]]:
    """Get list of connectors that require attention.

    Returns:
        List of connector summaries that need attention
    """
    all_health = get_all_connector_health()
    return [health for health in all_health.values() if health.get("requires_attention", False)]


class DeadLetterQueueMonitor:
    """Monitors dead-letter queue for failed operations."""

    def __init__(self) -> None:
        """Initialize DLQ monitor."""
        self._dlq_items: list[dict[str, Any]] = []
        self._alert_threshold = 10  # Alert if more than 10 items in DLQ
        self._lock = threading.RLock()

    def add_dlq_item(
        self,
        operation_type: str,
        error_message: str,
        payload: dict[str, Any] | None = None,
        retry_count: int = 0,
    ) -> None:
        """Add an item to the dead-letter queue.

        Args:
            operation_type: Type of operation that failed
            error_message: Error message
            payload: Original payload
            retry_count: Number of retry attempts
        """
        with self._lock:
            item = {
                "operation_type": operation_type,
                "error_message": error_message,
                "payload": payload,
                "retry_count": retry_count,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
            self._dlq_items.append(item)

            logger.warning(
                "dlq_item_added",
                operation_type=operation_type,
                error_message=error_message,
                dlq_size=len(self._dlq_items),
            )

            # Check if we should alert
            if len(self._dlq_items) >= self._alert_threshold:
                self._send_alert()

    def get_dlq_status(self) -> dict[str, Any]:
        """Get dead-letter queue status.

        Returns:
            DLQ status summary
        """
        with self._lock:
            # Group by operation type
            operation_counts: dict[str, int] = {}
            for item in self._dlq_items:
                op_type = item["operation_type"]
                operation_counts[op_type] = operation_counts.get(op_type, 0) + 1

            # Calculate average retry count
            retry_counts = [item["retry_count"] for item in self._dlq_items]
            avg_retry_count = sum(retry_counts) / len(retry_counts) if retry_counts else 0

            return {
                "dlq_size": len(self._dlq_items),
                "alert_threshold": self._alert_threshold,
                "requires_attention": len(self._dlq_items) >= self._alert_threshold,
                "operation_counts": operation_counts,
                "average_retry_count": avg_retry_count,
                "oldest_item": self._dlq_items[0]["timestamp"] if self._dlq_items else None,
                "recent_items": self._dlq_items[-10:] if self._dlq_items else [],
            }

    def clear_dlq(self) -> int:
        """Clear the dead-letter queue.

        Returns:
            Number of items cleared
        """
        with self._lock:
            count = len(self._dlq_items)
            self._dlq_items.clear()
            logger.info("dlq_cleared", items_cleared=count)
            return count

    def _send_alert(self) -> None:
        """Send alert for DLQ issues."""
        status = self.get_dlq_status()
        logger.error(
            "dlq_alert",
            dlq_size=status["dlq_size"],
            alert_threshold=status["alert_threshold"],
            operation_counts=status["operation_counts"],
        )


# Global DLQ monitor instance
_dlq_monitor: DeadLetterQueueMonitor | None = None


def get_dlq_monitor() -> DeadLetterQueueMonitor:
    """Get the global DLQ monitor instance."""
    global _dlq_monitor
    if _dlq_monitor is None:
        _dlq_monitor = DeadLetterQueueMonitor()
    return _dlq_monitor


def reset_dlq_monitor() -> None:
    """Reset the global DLQ monitor (mainly for testing)."""
    global _dlq_monitor
    _dlq_monitor = None