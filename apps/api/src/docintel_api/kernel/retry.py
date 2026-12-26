"""Improved retry mechanisms with exponential backoff and jitter.

Per Sprint 11 Phase 3 (Reliability):
- Exponential backoff with jitter
- Configurable retry strategies
- Retry condition evaluation
- Automatic recovery integration
"""

from __future__ import annotations

import random
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any, Callable

from docintel_api.kernel.log import get_logger

logger = get_logger(__name__)


class RetryStrategy(str, Enum):
    """Retry strategy types."""

    EXPONENTIAL_BACKOFF = "exponential_backoff"
    LINEAR_BACKOFF = "linear_backoff"
    FIXED_DELAY = "fixed_delay"
    IMMEDIATE = "immediate"


@dataclass
class RetryConfig:
    """Configuration for retry behavior."""

    max_attempts: int = 3  # Maximum number of retry attempts
    strategy: RetryStrategy = RetryStrategy.EXPONENTIAL_BACKOFF
    base_delay_seconds: float = 1.0  # Base delay for backoff
    max_delay_seconds: float = 60.0  # Maximum delay between retries
    backoff_multiplier: float = 2.0  # Multiplier for exponential backoff
    jitter_enabled: bool = True  # Add randomness to prevent thundering herd
    jitter_amount: float = 0.1  # Amount of jitter (10% of delay)
    retryable_exceptions: tuple[type[Exception], ...] = (Exception,)  # Exceptions to retry
    non_retryable_exceptions: tuple[type[Exception], ...] = ()  # Exceptions to not retry


class RetryError(Exception):
    """Raised when all retry attempts are exhausted."""

    def __init__(
        self,
        message: str,
        attempts: int,
        last_exception: Exception | None = None,
    ) -> None:
        self.attempts = attempts
        self.last_exception = last_exception
        super().__init__(f"{message} (attempts: {attempts})")


def should_retry(
    exception: Exception,
    attempt: int,
    config: RetryConfig,
) -> bool:
    """Determine if an operation should be retried.

    Args:
        exception: The exception that occurred
        attempt: Current attempt number
        config: Retry configuration

    Returns:
        True if should retry, False otherwise
    """
    # Check if we've exceeded max attempts
    if attempt >= config.max_attempts:
        return False

    # Check if exception is non-retryable
    if any(isinstance(exception, exc_type) for exc_type in config.non_retryable_exceptions):
        return False

    # Check if exception is retryable
    if any(isinstance(exception, exc_type) for exc_type in config.retryable_exceptions):
        return True

    # Default to not retrying unknown exceptions
    return False


def calculate_delay(attempt: int, config: RetryConfig) -> float:
    """Calculate delay before next retry attempt.

    Args:
        attempt: Current attempt number
        config: Retry configuration

    Returns:
        Delay in seconds
    """
    match config.strategy:
        case RetryStrategy.IMMEDIATE:
            delay = 0.0
        case RetryStrategy.FIXED_DELAY:
            delay = config.base_delay_seconds
        case RetryStrategy.LINEAR_BACKOFF:
            delay = config.base_delay_seconds * attempt
        case RetryStrategy.EXPONENTIAL_BACKOFF:
            delay = config.base_delay_seconds * (config.backoff_multiplier ** (attempt - 1))
        case _:
            delay = config.base_delay_seconds

    # Cap at maximum delay
    delay = min(delay, config.max_delay_seconds)

    # Add jitter if enabled
    if config.jitter_enabled:
        jitter_amount = delay * config.jitter_amount
        delay += random.uniform(-jitter_amount, jitter_amount)

    # Ensure delay is not negative
    return max(0.0, delay)


def retry_with_backoff(
    func: Callable,
    config: RetryConfig | None = None,
    operation_name: str | None = None,
) -> Any:
    """Execute a function with retry logic and backoff.

    Args:
        func: Function to execute
        config: Retry configuration
        operation_name: Name of the operation for logging

    Returns:
        Function result

    Raises:
        RetryError: If all retry attempts are exhausted
        Exception: If non-retryable exception occurs
    """
    config = config or RetryConfig()
    op_name = operation_name or func.__name__

    last_exception: Exception | None = None

    for attempt in range(1, config.max_attempts + 1):
        try:
            result = func()
            if attempt > 1:
                logger.info(
                    "retry_success",
                    operation=op_name,
                    attempt=attempt,
                    total_attempts=config.max_attempts,
                )
            return result

        except Exception as exc:
            last_exception = exc

            # Check if we should retry
            if not should_retry(exc, attempt, config):
                logger.error(
                    "retry_non_retryable",
                    operation=op_name,
                    exception_type=type(exc).__name__,
                    error_message=str(exc),
                )
                raise

            # Calculate delay and log retry
            delay = calculate_delay(attempt, config)
            logger.warning(
                "retry_attempt",
                operation=op_name,
                attempt=attempt,
                total_attempts=config.max_attempts,
                delay_seconds=delay,
                exception_type=type(exc).__name__,
                error_message=str(exc),
            )

            # Wait before retry
            if delay > 0:
                time.sleep(delay)

    # All attempts exhausted
    logger.error(
        "retry_exhausted",
        operation=op_name,
        total_attempts=config.max_attempts,
        final_error_type=type(last_exception).__name__ if last_exception else "unknown",
    )

    raise RetryError(
        f"All {config.max_attempts} retry attempts exhausted for {op_name}",
        attempts=config.max_attempts,
        last_exception=last_exception,
    )


# Decorator for automatic retry
def retry(
    max_attempts: int = 3,
    strategy: RetryStrategy = RetryStrategy.EXPONENTIAL_BACKOFF,
    base_delay_seconds: float = 1.0,
    operation_name: str | None = None,
    retryable_exceptions: tuple[type[Exception], ...] | None = None,
    non_retryable_exceptions: tuple[type[Exception], ...] | None = None,
):
    """Decorator to add retry logic to a function.

    Args:
        max_attempts: Maximum number of retry attempts
        strategy: Retry strategy
        base_delay_seconds: Base delay for backoff
        operation_name: Name of the operation for logging
        retryable_exceptions: Exceptions to retry
        non_retryable_exceptions: Exceptions to not retry

    Returns:
        Decorated function
    """

    def decorator(func: Callable) -> Callable:
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            config = RetryConfig(
                max_attempts=max_attempts,
                strategy=strategy,
                base_delay_seconds=base_delay_seconds,
                retryable_exceptions=retryable_exceptions or (Exception,),
                non_retryable_exceptions=non_retryable_exceptions or (),
            )

            op_name = operation_name or func.__name__

            def operation() -> Any:
                return func(*args, **kwargs)

            return retry_with_backoff(operation, config, op_name)

        return wrapper

    return decorator


class AutomaticRecoveryManager:
    """Manages automatic recovery of failed operations."""

    def __init__(self) -> None:
        """Initialize automatic recovery manager."""
        self._failed_operations: list[dict[str, Any]] = []
        self._recovery_config: dict[str, RetryConfig] = {}
        self._max_recovered_operations = 100

    def register_failed_operation(
        self,
        operation_id: str,
        operation_type: str,
        func: Callable,
        args: tuple = (),
        kwargs: dict | None = None,
        error: Exception | None = None,
        config: RetryConfig | None = None,
    ) -> None:
        """Register a failed operation for automatic recovery.

        Args:
            operation_id: Unique identifier for the operation
            operation_type: Type of operation
            func: Function to retry
            args: Function arguments
            kwargs: Function keyword arguments
            error: Error that occurred
            config: Retry configuration for recovery
        """
        operation = {
            "operation_id": operation_id,
            "operation_type": operation_type,
            "func": func,
            "args": args,
            "kwargs": kwargs or {},
            "error": error,
            "config": config or RetryConfig(),
            "failed_at": datetime.now(timezone.utc).isoformat(),
            "recovery_attempts": 0,
            "max_recovery_attempts": 3,
        }

        self._failed_operations.append(operation)
        self._recovery_config[operation_id] = operation["config"]

        logger.info(
            "failed_operation_registered",
            operation_id=operation_id,
            operation_type=operation_type,
            error_type=type(error).__name__ if error else "unknown",
        )

        # Check if we have too many failed operations
        if len(self._failed_operations) > self._max_recovered_operations:
            self._cleanup_old_operations()

    def attempt_recovery(self, operation_id: str) -> bool:
        """Attempt to recover a failed operation.

        Args:
            operation_id: Operation identifier

        Returns:
            True if recovery was successful, False otherwise
        """
        # Find the operation
        operation = None
        for op in self._failed_operations:
            if op["operation_id"] == operation_id:
                operation = op
                break

        if not operation:
            logger.warning("recovery_operation_not_found", operation_id=operation_id)
            return False

        # Check if we've exceeded max recovery attempts
        if operation["recovery_attempts"] >= operation["max_recovery_attempts"]:
            logger.warning(
                "recovery_attempts_exceeded",
                operation_id=operation_id,
                attempts=operation["recovery_attempts"],
            )
            return False

        # Increment recovery attempts
        operation["recovery_attempts"] += 1

        try:
            # Attempt the operation
            result = retry_with_backoff(
                lambda: operation["func"](*operation["args"], **operation["kwargs"]),
                operation["config"],
                f"recovery_{operation['operation_type']}",
            )

            # Recovery successful, remove from failed operations
            self._failed_operations.remove(operation)
            del self._recovery_config[operation_id]

            logger.info(
                "recovery_successful",
                operation_id=operation_id,
                recovery_attempts=operation["recovery_attempts"],
            )

            return True

        except Exception as exc:
            logger.warning(
                "recovery_failed",
                operation_id=operation_id,
                recovery_attempts=operation["recovery_attempts"],
                error_type=type(exc).__name__,
                error_message=str(exc),
            )
            return False

    def attempt_all_recoveries(self) -> dict[str, Any]:
        """Attempt recovery for all failed operations.

        Returns:
            Summary of recovery attempts
        """
        successful = 0
        failed = 0
        skipped = 0

        operation_ids = [op["operation_id"] for op in self._failed_operations]

        for operation_id in operation_ids:
            try:
                if self.attempt_recovery(operation_id):
                    successful += 1
                else:
                    failed += 1
            except Exception as exc:
                logger.error("recovery_attempt_error", operation_id=operation_id, error=str(exc))
                failed += 1

        return {
            "total_operations": len(operation_ids),
            "successful_recoveries": successful,
            "failed_recoveries": failed,
            "skipped_operations": skipped,
        }

    def get_recovery_status(self) -> dict[str, Any]:
        """Get status of automatic recovery.

        Returns:
            Recovery status summary
        """
        operation_types: dict[str, int] = {}
        for op in self._failed_operations:
            op_type = op["operation_type"]
            operation_types[op_type] = operation_types.get(op_type, 0) + 1

        return {
            "failed_operations_count": len(self._failed_operations),
            "operation_types": operation_types,
            "max_recoverable": self._max_recovered_operations,
            "oldest_operation": self._failed_operations[0]["failed_at"] if self._failed_operations else None,
            "total_recovery_attempts": sum(op["recovery_attempts"] for op in self._failed_operations),
        }

    def _cleanup_old_operations(self) -> None:
        """Remove old failed operations when limit is exceeded."""
        # Remove oldest operations beyond the limit
        excess = len(self._failed_operations) - self._max_recovered_operations
        if excess > 0:
            removed_operations = self._failed_operations[:excess]
            self._failed_operations = self._failed_operations[excess:]

            for operation in removed_operations:
                operation_id = operation["operation_id"]
                if operation_id in self._recovery_config:
                    del self._recovery_config[operation_id]

            logger.info(
                "failed_operations_cleaned",
                removed_count=excess,
                remaining_count=len(self._failed_operations),
            )


# Global automatic recovery manager instance
_recovery_manager: AutomaticRecoveryManager | None = None


def get_recovery_manager() -> AutomaticRecoveryManager:
    """Get the global automatic recovery manager instance."""
    global _recovery_manager
    if _recovery_manager is None:
        _recovery_manager = AutomaticRecoveryManager()
    return _recovery_manager


def reset_recovery_manager() -> None:
    """Reset the global automatic recovery manager (mainly for testing)."""
    global _recovery_manager
    _recovery_manager = None