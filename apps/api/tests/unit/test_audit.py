"""Tests for audit emitter — context propagation + idempotency."""

from __future__ import annotations

import json
import uuid
from typing import Any

import pytest


def test_audit_emit_requires_tenant() -> None:
    """emit() raises when no TenantContext is installed."""
    from docintel_api.kernel.audit import emit
    from docintel_api.kernel.db.tenant import _tenant_context_var

    _tenant_context_var.set(None)
    with pytest.raises(RuntimeError):
        # In test env without tenant context, should refuse.
        import asyncio

        asyncio.get_event_loop().run_until_complete(
            emit(action="document.create", resource_type="document")
        )


def test_audit_hash_chain() -> None:
    """Row hash is deterministic given content + prev_hash."""
    from docintel_api.kernel.audit import AuditEvent, content_for_hash, hash_row

    org = uuid.uuid4()
    e = AuditEvent(
        action="x",
        org_id=org,
        actor_id=None,
        actor_type="system",
        resource_type="y",
        resource_id=None,
        detail={},
        ip=None,
        user_agent=None,
        request_id=None,
        trace_id=None,
        created_at=__import__("datetime").datetime(2026, 1, 1, tzinfo=__import__("datetime").UTC),
    )
    content = content_for_hash(e)
    h1 = hash_row(None, content)
    h2 = hash_row(b"prev", content)
    assert h1 != h2
    # h1, h2 are bytes (SHA-256 digest = 32 bytes); the hex length is 64.
    assert len(h1) == 32
    assert len(h2) == 32


def test_audit_event_payload_is_json_serializable() -> None:
    """AuditEvent fields can roundtrip through JSON."""
    from docintel_api.kernel.audit import AuditEvent

    e = AuditEvent(
        action="document.create",
        org_id=uuid.uuid4(),
        actor_id=uuid.uuid4(),
        actor_type="user",
        resource_type="document",
        resource_id=uuid.uuid4(),
        detail={"title": "x"},
        ip="1.2.3.4",
        user_agent="curl/7.0",
        request_id="req-1",
        trace_id="trace-1",
    )
    import dataclasses

    raw = json.dumps(dataclasses.asdict(e), default=str)
    parsed = json.loads(raw)
    assert parsed["action"] == "document.create"
    assert parsed["actor_type"] == "user"


def test_drain_pending() -> None:
    """drain_pending returns and clears the queue."""
    from docintel_api.kernel.audit import _pending, drain_pending

    _pending.clear()
    items = drain_pending()
    assert items == []
    assert _pending == []


def test_audit_extra_field_is_optional() -> None:
    """AuditEvent doesn't require extra metadata."""
    from docintel_api.kernel.audit import AuditEvent

    e = AuditEvent(
        action="x",
        org_id=uuid.uuid4(),
        actor_id=None,
        actor_type="system",
        resource_type="y",
        resource_id=None,
        detail={},
        ip=None,
        user_agent=None,
        request_id=None,
        trace_id=None,
    )
    assert e.detail == {}