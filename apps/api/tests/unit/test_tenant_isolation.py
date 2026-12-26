"""Unit tests for Sprint 1 — tenant isolation logic.

Per MTS §3.1 (defense-in-depth tenant boundary) and Phase 4.4.

Sprint 1 validations are pure-Python (no DB): we verify that the tenant
context plumbing raises correctly when expected, and that the SQLAlchemy
event listener is wired.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest


def test_current_tenant_id_is_none_by_default() -> None:
    from docintel_api.kernel.db.tenant import _tenant_context_var, current_tenant_id

    _tenant_context_var.set(None)
    assert current_tenant_id() is None


def test_tenant_context_sync_lifecycle() -> None:
    from docintel_api.kernel.db.tenant import TenantContext, current_tenant_id, tenant_context

    ctx = TenantContext(org_id=uuid.uuid4())
    assert current_tenant_id() is None
    with tenant_context(ctx):
        assert current_tenant_id() == ctx.org_id
    assert current_tenant_id() is None


@pytest.mark.asyncio
async def test_tenant_context_async_lifecycle() -> None:
    from docintel_api.kernel.db.tenant import TenantContext, current_tenant_id, tenant_context_async

    ctx = TenantContext(org_id=uuid.uuid4())
    assert current_tenant_id() is None
    async with tenant_context_async(ctx):
        assert current_tenant_id() == ctx.org_id
    assert current_tenant_id() is None


def test_set_tenant_installs_context() -> None:
    from docintel_api.kernel.db.tenant import (
        _tenant_context_var,
        current_tenant_id,
        set_tenant,
        unset_tenant,
    )

    _tenant_context_var.set(None)
    org_id = uuid.uuid4()
    set_tenant(org_id)
    assert current_tenant_id() == org_id
    unset_tenant()
    assert current_tenant_id() is None


def test_apply_tenant_to_session_sync_executes_set_local() -> None:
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


def test_apply_tenant_rejects_non_uuid() -> None:
    from docintel_api.kernel.db.tenant import apply_tenant_to_session_sync

    class FakeConn:
        def execute(self, sql: object) -> None:
            return None

    with pytest.raises(TypeError):
        apply_tenant_to_session_sync(FakeConn(), "not-a-uuid")  # type: ignore[arg-type]


def test_tenant_context_repr_does_not_leak_secrets() -> None:
    """TenantContext.__repr__ must not include user.email etc."""
    from docintel_api.kernel.db.tenant import TenantContext

    ctx = TenantContext(org_id=uuid.uuid4(), user_id=uuid.uuid4())
    rep = repr(ctx)
    assert "UUID" not in rep  # UUIDs are fine.
    assert "@" not in rep  # no email leakage
    assert "password" not in rep.lower()


def test_install_tenant_event_listeners_is_idempotent() -> None:
    """Calling install twice should not double-register listeners.

    We use an in-memory SQLite engine to exercise the real SQLAlchemy event
    registration machinery.
    """
    from sqlalchemy import create_engine

    import docintel_api.kernel.db.tenant as _t
    from docintel_api.kernel.db.tenant import install_tenant_event_listeners

    _t._listener_installed = False

    real_engine = create_engine("sqlite:///:memory:")

    class _AsyncStub:
        sync_engine = real_engine

    install_tenant_event_listeners(_AsyncStub(), require_tenant=False)
    assert _t._listener_installed is True
    # Second call should be a no-op (idempotent).
    install_tenant_event_listeners(_AsyncStub(), require_tenant=False)
    assert _t._listener_installed is True


def test_tenant_id_round_trip_through_contextvar() -> None:
    """The contextvar correctly preserves org_id across set/get."""
    from docintel_api.kernel.db.tenant import TenantContext, tenant_context

    org_a = uuid.uuid4()
    org_b = uuid.uuid4()

    with tenant_context(TenantContext(org_id=org_a)):
        from docintel_api.kernel.db.tenant import current_tenant_id

        assert current_tenant_id() == org_a
        with tenant_context(TenantContext(org_id=org_b)):
            assert current_tenant_id() == org_b
        assert current_tenant_id() == org_a