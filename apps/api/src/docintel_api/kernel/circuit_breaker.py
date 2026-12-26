"""Circuit breaker pattern implementation for external service calls.

Per Sprint 11 Phase 3 (Reliability):
- Circuit breakers for external services
- Automatic recovery after failures
- Health monitoring integration
- Metrics and observability
"""

from __future__ import annotations

import time
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any, TypeVar

from docintel_api.kernel.log import get_logger

logger = get_logger(__name__)

T = TypeVar("T")


class CircuitState(str, Enum):
    """Circuit breaker states."""

    CLOSED = "closed"  # Normal operation, requests allowed
    OPEN = "open"  # Circuit is broken, requests blocked
    HALF_OPEN = "half_open"  # Testing if service has recovered


@dataclass
class CircuitBreakerConfig:
    """Configuration for circuit breaker."""

    failure_threshold: int = 5  # Number of failures before opening
    success_threshold: int = 2  # Number of successes to close from half-open
    timeout_seconds: int = 60  # How long to stay open before trying half-open
    reset_timeout_seconds: int = 300  # How long before attempting to reset from open
    half_open_max_calls: int = 3  # Max calls in half-open state
    half_open_success_required: int = 2  # Successes required in half-open


@dataclass
class CircuitBreakerStats:
    """Statistics for circuit breaker."""

    total_calls: int = 0
    total_successes: int = 0
    total_failures: int = 0
    consecutive_failures: int = 0
    consecutive_successes: int = 0
    last_failure_time: datetime | None = None
    last_success_time: datetime | None = None
    state_changes: list[dict[str, Any]] = field(default_factory=list)

    def failure_rate(self) -> float:
        """Calculate failure rate."""
        if self.total_calls == 0:
            return 0.0
        return self.total_failures / self.total_calls


class CircuitBreakerError(Exception):
    """Raised when circuit breaker prevents an operation."""

    def __init__(self, service_name: str, message: str) -> None:
        self.service_name = service_name
        super().__init__(f"Circuit breaker OPEN for {service_name}: {message}")


class CircuitBreaker:
    """Circuit breaker implementation with state management."""

    def __init__(self, service_name: str, config: CircuitBreakerConfig | None = None) -> None:
        """Initialize circuit breaker.

        Args:
            service_name: Name of the service being protected
            config: Circuit breaker configuration
        """
        self._service_name = service_name
        self._config = config or CircuitBreakerConfig()
        self._state = CircuitState.CLOSED
        self._last_state_change = datetime.now(timezone.utc)
        self._stats = CircuitBreakerStats()
        self._lock = threading.RLock()
        self._half_open_calls = 0
        self._half_open_successes = 0

        logger.info(
            "circuit_breaker_initialized",
            service=service_name,
            failure_threshold=self._config.failure_threshold,
            timeout_seconds=self._config.timeout_seconds,
        )

    @property
    def state(self) -> CircuitState:
        """Get current circuit state."""
        with self._lock:
            return self._state

    @property
    def stats(self) -> CircuitBreakerStats:
        """Get circuit breaker statistics."""
        with self._lock:
            return self._stats

    def call(self, func: Callable[..., T], *args: Any, **kwargs: Any) -> T:
        """Execute a function with circuit breaker protection.

        Args:
            func: Function to execute
            *args: Function arguments
            **kwargs: Function keyword arguments

        Returns:
            Function result

        Raises:
            CircuitBreakerError: If circuit is open
            Exception: If function raises an exception
        """
        self._check_state()

        try:
            result = func(*args, **kwargs)
            self._record_success()
            return result
        except Exception:
            self._record_failure()
            raise

    def _check_state(self) -> None:
        """Check and update circuit state based on conditions."""
        with self._lock:
            now = datetime.now(timezone.utc)
            time_since_change = (now - self._last_state_change).total_seconds()

            if self._state == CircuitState.OPEN:
                # Check if we should try half-open
                if time_since_change >= self._config.timeout_seconds:
                    self._transition_to(CircuitState.HALF_OPEN)
                    logger.info(
                        "circuit_breaker_half_open",
                        service=self._service_name,
                        open_duration=time_since_change,
                    )
            elif self._state == CircuitState.HALF_OPEN:
                # Check if half-open has timed out
                if time_since_change >= self._config.reset_timeout_seconds:
                    self._transition_to(CircuitState.OPEN)
                    logger.warning(
                        "circuit_breaker_half_open_timeout",
                        service=self._service_name,
                        timeout_duration=time_since_change,
                    )

            # Check if we should allow the call
            if self._state == CircuitState.OPEN:
                raise CircuitBreakerError(
                    self._service_name,
                    f"Circuit has been open for {time_since_change:.1f} seconds",
                )

            # In half-open state, limit number of calls
            if self._state == CircuitState.HALF_OPEN:
                if self._half_open_calls >= self._config.half_open_max_calls:
                    raise CircuitBreakerError(
                        self._service_name,
                        f"Half-open call limit ({self._config.half_open_max_calls}) reached",
                    )

    def _record_success(self) -> None:
        """Record a successful operation."""
        with self._lock:
            self._stats.total_calls += 1
            self._stats.total_successes += 1
            self._stats.consecutive_successes += 1
            self._stats.consecutive_failures = 0
            self._stats.last_success_time = datetime.now(timezone.utc)

            if self._state == CircuitState.HALF_OPEN:
                self._half_open_calls += 1
                self._half_open_successes += 1

                # Check if we should close the circuit
                if self._half_open_successes >= self._config.half_open_success_required:
                    self._transition_to(CircuitState.CLOSED)
                    logger.info(
                        "circuit_breaker_closed",
                        service=self._service_name,
                        half_open_successes=self._half_open_successes,
                    )

    def _record_failure(self) -> None:
        """Record a failed operation."""
        with self._lock:
            self._stats.total_calls += 1
            self._stats.total_failures += 1
            self._stats.consecutive_failures += 1
            self._stats.consecutive_successes = 0
            self._stats.last_failure_time = datetime.now(timezone.utc)

            if self._state == CircuitState.CLOSED:
                # Check if we should open the circuit
                if self._stats.consecutive_failures >= self._config.failure_threshold:
                    self._transition_to(CircuitState.OPEN)
                    logger.warning(
                        "circuit_breaker_opened",
                        service=self._service_name,
                        failures=self._stats.consecutive_failures,
                        threshold=self._config.failure_threshold,
                    )
            elif self._state == CircuitState.HALF_OPEN:
                # Any failure in half-open should open the circuit
                self._transition_to(CircuitState.OPEN)
                logger.warning(
                    "circuit_breaker_reopened",
                    service=self._service_name,
                    reason="failure_in_half_open",
                )

    def _transition_to(self, new_state: CircuitState) -> None:
        """Transition to a new circuit state."""
        old_state = self._state
        self._state = new_state
        self._last_state_change = datetime.now(timezone.utc)

        # Reset counters on state change
        if new_state == CircuitState.CLOSED:
            self._stats.consecutive_failures = 0
            self._half_open_calls = 0
            self._half_open_successes = 0
        elif new_state == CircuitState.OPEN:
            pass
        elif new_state == CircuitState.HALF_OPEN:
            self._half_open_calls = 0
            self._half_open_successes = 0

        # Record state change
        self._stats.state_changes.append(
            {
                "from_state": old_state.value,
                "to_state": new_state.value,
                "timestamp": self._last_state_change.isoformat(),
            }
        )

        logger.info(
            "circuit_breaker_state_changed",
            service=self._service_name,
            from_state=old_state.value,
            to_state=new_state.value,
        )

    def reset(self) -> None:
        """Reset the circuit breaker to closed state."""
        with self._lock:
            self._transition_to(CircuitState.CLOSED)
            self._stats = CircuitBreakerStats()
            logger.info("circuit_breaker_reset", service=self._service_name)

    def get_status(self) -> dict[str, Any]:
        """Get current circuit breaker status."""
        with self._lock:
            return {
                "service": self._service_name,
                "state": self._state.value,
                "stats": {
                    "total_calls": self._stats.total_calls,
                    "total_successes": self._stats.total_successes,
                    "total_failures": self._stats.total_failures,
                    "consecutive_failures": self._stats.consecutive_failures,
                    "failure_rate": self._stats.failure_rate(),
                    "last_failure_time": self._stats.last_failure_time.isoformat() if self._stats.last_failure_time else None,
                    "last_success_time": self._stats.last_success_time.isoformat() if self._stats.last_success_time else None,
                },
                "config": {
                    "failure_threshold": self._config.failure_threshold,
                    "success_threshold": self._config.success_threshold,
                    "timeout_seconds": self._config.timeout_seconds,
                    "reset_timeout_seconds": self._config.reset_timeout_seconds,
                },
                "half_open": {
                    "calls": self._half_open_calls,
                    "successes": self._half_open_successes,
                },
                "last_state_change": self._last_state_change.isoformat(),
            }


# Global circuit breaker registry
_circuit_breakers: dict[str, CircuitBreaker] = {}
_circuit_breakers_lock = threading.RLock()


def get_circuit_breaker(service_name: str, config: CircuitBreakerConfig | None = None) -> CircuitBreaker:
    """Get or create a circuit breaker for a service.

    Args:
        service_name: Name of the service
        config: Optional circuit breaker configuration

    Returns:
        Circuit breaker instance
    """
    with _circuit_breakers_lock:
        if service_name not in _circuit_breakers:
            _circuit_breakers[service_name] = CircuitBreaker(service_name, config)
        return _circuit_breakers[service_name]


def reset_circuit_breaker(service_name: str) -> None:
    """Reset a specific circuit breaker.

    Args:
        service_name: Name of the service to reset
    """
    with _circuit_breakers_lock:
        if service_name in _circuit_breakers:
            _circuit_breakers[service_name].reset()


def get_all_circuit_breaker_status() -> dict[str, dict[str, Any]]:
    """Get status of all circuit breakers.

    Returns:
        Dictionary of circuit breaker statuses
    """
    with _circuit_breakers_lock:
        return {name: cb.get_status() for name, cb in _circuit_breakers.items()}


def reset_all_circuit_breakers() -> None:
    """Reset all circuit breakers."""
    with _circuit_breakers_lock:
        for cb in _circuit_breakers.values():
            cb.reset()


# Decorator for automatic circuit breaker protection
def with_circuit_breaker(
    service_name: str | None = None,
    config: CircuitBreakerConfig | None = None,
):
    """Decorator to add circuit breaker protection to a function.

    Args:
        service_name: Name of the service (defaults to function name)
        config: Circuit breaker configuration

    Returns:
        Decorated function
    """

    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        actual_service_name = service_name or func.__name__

        def wrapper(*args: Any, **kwargs: Any) -> T:
            circuit_breaker = get_circuit_breaker(actual_service_name, config)
            return circuit_breaker.call(func, *args, **kwargs)

        return wrapper

    return decorator