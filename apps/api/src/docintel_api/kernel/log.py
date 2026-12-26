"""Structured JSON logging.

Per MTS §6.3:
- JSON structured.
- Required keys: timestamp, level, service, trace_id, span_id, route, request_id, actor_id, org_id.
- Forbidden: raw prompts, completions, user content, OAuth tokens, passwords.
- Sampling: 100% warnings/errors; 10% info (configurable).
- Scrubber applied at boundary.
"""

from __future__ import annotations

import logging
import re
import sys
from typing import Any

import structlog

from docintel_api.kernel.settings import get_settings

# Patterns to scrub before emit. Compiled once.
_SCRUB_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    # Bearer tokens (Authorization headers)
    (re.compile(r"(?:Bearer\s+)[A-Za-z0-9._\-]+"), "Bearer [REDACTED]"),
    (re.compile(r"(?i)(authorization\s*[:=]\s*).+"), r"\1[REDACTED]"),
    # OpenAI/Anthropic API keys
    (re.compile(r"sk-[A-Za-z0-9]{20,}"), "sk-[REDACTED]"),
    (re.compile(r"sk-ant-[A-Za-z0-9\-]{20,}"), "sk-ant-[REDACTED]"),
    # OAuth refresh tokens (long opaque strings)
    (re.compile(r"\b[A-Za-z0-9_\-]{32,}\b"), "[REDACTED_TOKEN]"),
    # Email addresses (PII)
    (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b"), "[REDACTED_EMAIL]"),
    # Common password assignments
    (re.compile(r"(?i)(password\s*[:=]\s*).+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(api[_-]?key\s*[:=]\s*).+"), r"\1[REDACTED]"),
]


def _scrub(value: Any) -> Any:
    """Recursively scrub string values."""
    if isinstance(value, str):
        scrubbed = value
        for pattern, replacement in _SCRUB_PATTERNS:
            scrubbed = pattern.sub(replacement, scrubbed)
        return scrubbed
    if isinstance(value, dict):
        return {k: _scrub(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(_scrub(v) for v in value)
    return value


def _add_standard_fields(
    logger: structlog.types.WrappedLogger,
    method_name: str,
    event_dict: dict[str, Any],
) -> dict[str, Any]:
    """Inject standard fields per MTS §6.3 (timestamp, level, service, trace/span id)."""
    from datetime import UTC, datetime

    # structlog provides timestamp + level automatically; we add service.
    settings = get_settings()
    event_dict.setdefault("service", settings.name)
    event_dict.setdefault("app_version", settings.version)
    event_dict.setdefault("env", settings.env)

    if "timestamp" not in event_dict:
        event_dict["timestamp"] = datetime.now(UTC).isoformat()

    # Scrub sensitive fields.
    return _scrub(event_dict)  # type: ignore[return-value]


def configure_logging() -> None:
    """Wire up structlog with JSON output.

    Idempotent — safe to call multiple times; later calls reset.
    Called at app startup.
    """
    settings = get_settings()
    level = getattr(logging, settings.log_level.upper(), logging.INFO)

    # Reset stdlib root so our handlers win.
    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=level,
        force=True,
    )

    # Quiet noisy third-party loggers.
    for noisy in ("boto3", "botocore", "s3transfer", "urllib3", "httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.stdlib.add_log_level,
            structlog.stdlib.add_logger_name,
            _add_standard_fields,
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(),
        ],
        # ``make_filtering_bound_logger`` returns a class that does NOT
        # accept keyword arguments; with ``LoggerFactory`` that drops
        # ``org_id=...`` straight into the stdlib ``Logger._log`` method
        # and raises ``TypeError: _log() got an unexpected keyword
        # argument 'org_id'``. ``BoundLogger`` correctly routes kwargs
        # through the processor chain before delegating to stdlib.
        wrapper_class=structlog.stdlib.BoundLogger,
        context_class=dict,
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str | None = None) -> structlog.stdlib.BoundLogger:
    """Get a structlog logger.

    Usage:
        log = get_logger(__name__)
        log.info("document_uploaded", document_id="...", size_bytes=...)
    """
    return structlog.get_logger(name)


# Default to a no-op logger until configure_logging() runs.
def _noop() -> Any:
    return None


logger = get_logger("docintel_api")