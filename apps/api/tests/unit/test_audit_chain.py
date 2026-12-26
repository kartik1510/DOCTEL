"""Unit tests for the audit hash chain (pure logic, no DB).
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime

from docintel_api.kernel.audit import AuditEvent, content_for_hash, hash_row

# A fixed timestamp for deterministic hashing.
_TS = datetime(2026, 1, 15, 12, 0, 0, tzinfo=UTC)


def _make_event(**overrides) -> AuditEvent:
    base = dict(
        action="document.create",
        org_id=uuid.UUID("00000000-0000-0000-0000-000000000001"),
        actor_id=uuid.UUID("00000000-0000-0000-0000-000000000002"),
        actor_type="user",
        resource_type="document",
        resource_id=uuid.UUID("00000000-0000-0000-0000-000000000003"),
        detail={},
        ip="1.2.3.4",
        user_agent="curl",
        request_id=None,
        trace_id=None,
        created_at=_TS,
    )
    base.update(overrides)
    return AuditEvent(**base)


def test_audit_event_to_hash_is_deterministic() -> None:
    e = _make_event()
    c1 = content_for_hash(e)
    c2 = content_for_hash(e)
    assert c1 == c2


def test_audit_hash_changes_with_prev_hash() -> None:
    e = _make_event()
    c = content_for_hash(e)
    h_genesis = hash_row(None, c)
    h_after = hash_row(b"some-prev-hash", c)
    assert h_genesis != h_after


def test_audit_hash_lengths() -> None:
    e = _make_event()
    c = content_for_hash(e)
    h = hash_row(None, c)
    assert len(h) == 32  # SHA-256 digest is 32 bytes raw.


def test_audit_hash_is_byte_safe_for_unicode_detail() -> None:
    e1 = _make_event(
        action="message.send",
        resource_type="conversation",
        detail={"body": "Hello, 世界! 🌍"},
    )
    e2 = _make_event(
        action="message.send",
        resource_type="conversation",
        detail={"body": "Hello, 世界! 🌍"},
    )
    assert content_for_hash(e1) == content_for_hash(e2)
    assert hash_row(None, content_for_hash(e1)) == hash_row(
        None, content_for_hash(e2)
    )


def test_audit_content_uses_sorted_keys() -> None:
    e = _make_event(detail={"b": 2, "a": 1, "c": 3})
    payload = json.loads(content_for_hash(e).decode("utf-8"))
    # detail preserves insertion order in the input but JSON serialization
    # must be sorted so hashes are deterministic.
    keys = list(payload["detail"].keys())
    assert keys == sorted(keys)


def test_audit_event_emitted_requires_tenant() -> None:
    """emit() raises when no tenant context is set."""
    import asyncio

    from docintel_api.kernel.audit import emit
    from docintel_api.kernel.db.tenant import _tenant_context_var

    _tenant_context_var.set(None)
    try:
        try:
            asyncio.get_event_loop().run_until_complete(
                emit(action="x", resource_type="y")
            )
        except RuntimeError:
            pass  # expected
        else:
            raise AssertionError("Expected RuntimeError when no tenant context")
    finally:
        _tenant_context_var.set(None)


def test_audit_chain_two_rows_deterministic() -> None:
    """Two events at successive timestamps produce distinct chained hashes."""
    e1 = _make_event(action="workspace.create")
    e2 = _make_event(
        action="workspace.update",
        created_at=datetime(2026, 1, 15, 12, 0, 1, tzinfo=UTC),
    )
    c1 = content_for_hash(e1)
    c2 = content_for_hash(e2)
    h1 = hash_row(None, c1)
    h2 = hash_row(h1, c2)
    # Each row's hash is different.
    assert h1 != h2


def test_audit_event_no_actor_yields_null_actor_id_in_hash() -> None:
    """Actor_id=None is represented as null in the canonical form."""
    e = _make_event(actor_id=None)
    payload = json.loads(content_for_hash(e).decode("utf-8"))
    assert payload["actor_id"] is None