"""Tests for the structured logger — scrubber, JSON output."""

from __future__ import annotations

import io
import json
import logging
from typing import Any


def test_logger_emits_json() -> None:
    """Logger emits JSON with required fields."""
    from docintel_api.kernel.log import configure_logging, get_logger

    configure_logging()
    logger = get_logger("test")

    # Capture by overriding the root handler.
    buffer = io.StringIO()
    handler = logging.StreamHandler(buffer)
    handler.setFormatter(logging.Formatter("%(message)s"))
    root = logging.getLogger()
    root.handlers = [handler]

    logger.info("test_event", key="value")
    handler.flush()

    raw = buffer.getvalue().strip()
    assert raw
    parsed = json.loads(raw)
    assert parsed["event"] == "test_event"
    assert parsed["key"] == "value"
    assert parsed["service"] == "docintel-api"
    assert "timestamp" in parsed


def test_logger_scrubs_bearer_token() -> None:
    """Bearer tokens are scrubbed from log output."""
    from docintel_api.kernel.log import _scrub

    raw = "Authorization: Bearer abc123def456ghi789"
    cleaned = _scrub(raw)
    assert "abc123def456ghi789" not in cleaned
    assert "[REDACTED]" in cleaned


def test_logger_scrubs_openai_key() -> None:
    """OpenAI keys (sk-...) are scrubbed."""
    from docintel_api.kernel.log import _scrub

    raw = "key=sk-proj-abcdefghijklmnopqrstuvwxyz"
    cleaned = _scrub(raw)
    assert "sk-proj-abc" not in cleaned


def test_logger_scrubs_email() -> None:
    """Emails are scrubbed from logs (PII)."""
    from docintel_api.kernel.log import _scrub

    raw = "user alice@example.com tried to log in"
    cleaned = _scrub(raw)
    assert "alice@example.com" not in cleaned
    assert "[REDACTED_EMAIL]" in cleaned


def test_logger_scrubs_dict_recursively() -> None:
    """Scrubber applies recursively to nested dicts."""
    from docintel_api.kernel.log import _scrub

    d = {"user": "alice@example.com", "nested": {"token": "Bearer abc123def456ghi789jkl"}}
    cleaned = _scrub(d)
    assert "alice@example.com" not in str(cleaned)
    assert "abc123def456" not in str(cleaned)


def test_logger_scrubs_list() -> None:
    """Scrubber applies to list elements."""
    from docintel_api.kernel.log import _scrub

    items = ["alice@example.com", "bob@example.org"]
    cleaned = _scrub(items)
    assert "@example.com" not in str(cleaned)
    assert "@example.org" not in str(cleaned)