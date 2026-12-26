"""Tests for tenant context — GUC enforcement."""

from __future__ import annotations

import uuid
from typing import Any

import pytest


def test_current_tenant_id_unset_by_default() -> None:
    """No tenant context installed → current_tenant_id is None."""
    from docintel_api.kernel.db.tenant import (
        _tenant_context_var,
        current_tenant_id,
    )

    # Reset for this test.
    _tenant_context_var.set(None)
    assert current_tenant_id() is None


def test_tenant_context_sync(tenant_id: uuid.UUID, user_id: uuid.UUID) -> None:
    """Sync tenant_context context manager installs tenant."""
    from docintel_api.kernel.db.tenant import (
        TenantContext,
        current_tenant_id,
        tenant_context,
    )

    ctx = TenantContext(org_id=tenant_id, user_id=user_id)
    with tenant_context(ctx):
        assert current_tenant_id() == tenant_id
    # After exit, tenant is reset.
    assert current_tenant_id() is None


@pytest.mark.asyncio
async def test_tenant_context_async(tenant_id: uuid.UUID, user_id: uuid.UUID) -> None:
    """Async tenant_context_async context manager installs tenant."""
    from docintel_api.kernel.db.tenant import (
        TenantContext,
        current_tenant_id,
        tenant_context_async,
    )

    ctx = TenantContext(org_id=tenant_id, user_id=user_id, actor_type="api_key")
    async with tenant_context_async(ctx):
        assert current_tenant_id() == tenant_id


def test_tenant_context_carries_actor_metadata(tenant_id: uuid.UUID) -> None:
    """TenantContext carries user_id, actor_type, trace_id."""
    from docintel_api.kernel.db.tenant import (
        TenantContext,
        current_tenant_context,
        tenant_context,
    )

    ctx = TenantContext(
        org_id=tenant_id,
        actor_type="service",
        trace_id="abc123",
        request_id="req-1",
    )
    with tenant_context(ctx):
        active = current_tenant_context()
        assert active is not None
        assert active.actor_type == "service"
        assert active.trace_id == "abc123"
        assert active.request_id == "req-1"


def test_apply_tenant_rejects_non_uuid() -> None:
    """apply_tenant_to_session_sync refuses non-UUID."""
    from docintel_api.kernel.db.tenant import apply_tenant_to_session_sync

    class FakeConn:
        def execute(self, *args: Any, **kwargs: Any) -> None:  # noqa: D401
            return None

    with pytest.raises(TypeError):
        apply_tenant_to_session_sync(FakeConn(), "not-a-uuid")  # type: ignore[arg-type]


def test_apply_tenant_executes_sql() -> None:
    """apply_tenant_to_session_sync executes SET LOCAL."""
    from docintel_api.kernel.db.tenant import apply_tenant_to_session_sync

    captured: list[str] = []

    class FakeConn:
        def execute(self, sql: object) -> None:
            captured.append(str(sql))

    org_id = uuid.uuid4()
    apply_tenant_to_session_sync(FakeConn(), org_id)  # type: ignore[arg-type]
    assert len(captured) == 1
    assert "SET LOCAL app.tenant_id" in captured[0]
    assert str(org_id) in captured[0]


def test_set_tenant_and_unset(tenant_id: uuid.UUID) -> None:
    """set_tenant installs; unset_tenant removes."""
    from docintel_api.kernel.db.tenant import (
        _tenant_context_var,
        current_tenant_id,
        set_tenant,
        unset_tenant,
    )

    _tenant_context_var.set(None)
    set_tenant(tenant_id)
    assert current_tenant_id() == tenant_id
    unset_tenant()
    assert current_tenant_id() is None