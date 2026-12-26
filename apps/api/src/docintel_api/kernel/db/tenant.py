"""Tenant context — sets the `app.tenant_id` GUC at the connection level.

Per MTS §3.1 and Phase 4.4:
- Every checkout must set the tenant GUC; refused otherwise.
- `TenantContext` is a request-scoped contextvar carrying the active tenant.
- A low-level `set_tenant_guc` issues `SET LOCAL app.tenant_id = '<uuid>'` on
  a single connection, which is enforced by Postgres RLS.
- An SQLAlchemy event listener is registered (at app startup) that
  automatically sets the GUC on connection checkout.
"""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from typing import Any, AsyncIterator, Iterator

from docintel_api.kernel.log import get_logger

logger = get_logger(__name__)


class TenantContext:
    """Lightweight request-scoped tenant carrier.

    Use as a contextvar so async tasks naturally inherit the tenant.
    """

    __slots__ = ("org_id", "user_id", "actor_type", "trace_id", "request_id")

    def __init__(
        self,
        *,
        org_id: uuid.UUID,
        user_id: uuid.UUID | None = None,
        actor_type: str = "user",
        trace_id: str | None = None,
        request_id: str | None = None,
    ) -> None:
        self.org_id = org_id
        self.user_id = user_id
        self.actor_type = actor_type
        self.trace_id = trace_id
        self.request_id = request_id

    def __repr__(self) -> str:
        return f"TenantContext(org_id={self.org_id}, user_id={self.user_id})"


# ContextVar holds the active TenantContext for the current asyncio task.
_tenant_context_var: ContextVar[TenantContext | None] = ContextVar(
    "docintel_tenant_context", default=None
)


def current_tenant_context() -> TenantContext | None:
    """Return the active TenantContext for the current task, or None."""
    return _tenant_context_var.get()


def current_tenant_id() -> uuid.UUID | None:
    """Convenience accessor — returns just the org_id."""
    ctx = _tenant_context_var.get()
    return ctx.org_id if ctx is not None else None


@contextmanager
def tenant_context(ctx: TenantContext) -> Iterator[TenantContext]:
    """Sync context manager — temporarily install a TenantContext.

    Usage:
        with tenant_context(ctx):
            ...  # queries inside this block see the tenant.
    """
    token = _tenant_context_var.set(ctx)
    try:
        yield ctx
    finally:
        _tenant_context_var.reset(token)


@asynccontextmanager
async def tenant_context_async(ctx: TenantContext) -> AsyncIterator[TenantContext]:
    """Async context manager — install TenantContext for the duration of a block."""
    token = _tenant_context_var.set(ctx)
    try:
        yield ctx
    finally:
        _tenant_context_var.reset(token)


def set_tenant(org_id: uuid.UUID, **kwargs: object) -> TenantContext:
    """Install a TenantContext from outside a context manager (rare)."""
    ctx = TenantContext(org_id=org_id, **kwargs)  # type: ignore[arg-type]
    _tenant_context_var.set(ctx)
    return ctx


def unset_tenant() -> None:
    """Remove the current tenant context (rare; tests only)."""
    _tenant_context_var.set(None)


def apply_tenant_to_session_sync(connection: object, org_id: uuid.UUID) -> None:
    """Issue `SET LOCAL app.tenant_id = ...` on a sync DBAPI connection."""
    if not isinstance(org_id, uuid.UUID):
        raise TypeError(f"org_id must be UUID, got {type(org_id).__name__}")
    sql = f"SET LOCAL app.tenant_id = '{org_id}'"
    try:
        connection.execute(__import__("sqlalchemy").text(sql))  # type: ignore[attr-defined]
    except Exception as exc:  # noqa: BLE001
        logger.error(
            "tenant_guc_failed",
            org_id=str(org_id),
            error=str(exc),
            exc_info=True,
        )
        raise


async def apply_tenant_to_session_async(
    connection: object,
    org_id: uuid.UUID,
) -> None:
    """Issue `SET LOCAL app.tenant_id = ...` on an async DBAPI connection."""
    if not isinstance(org_id, uuid.UUID):
        raise TypeError(f"org_id must be UUID, got {type(org_id).__name__}")
    sql = f"SET LOCAL app.tenant_id = '{org_id}'"
    from sqlalchemy import text as _text

    try:
        await connection.execute(_text(sql))
    except Exception as exc:  # noqa: BLE001
        logger.error(
            "tenant_guc_failed",
            org_id=str(org_id),
            error=str(exc),
            exc_info=True,
        )
        raise


_listener_installed = False


def install_tenant_event_listeners(async_engine: object, *, require_tenant: bool = False) -> None:
    """Wire SQLAlchemy events to apply GUC on every connection checkout.

    Per MTS §3.1: if no TenantContext is installed at checkout, the event
    is a no-op (does not raise). Per Sprint 1 design, we *do* raise so that
    a forgotten tenant_context wrap fails loudly.

    Call this once at startup after the SessionFactory is built.
    """
    global _listener_installed
    if _listener_installed:
        return

    from sqlalchemy import event
    from sqlalchemy.engine.interfaces import DBAPIConnection

    @event.listens_for(async_engine.sync_engine, "checkout")  # type: ignore[union-attr]
    def _on_checkout(
        dbapi_connection: DBAPIConnection,
        _connection_record: object,
        _connection_proxy: object,
    ) -> None:
        ctx = _tenant_context_var.get()
        if ctx is None:
            if require_tenant:
                raise RuntimeError(
                    "Refusing DB connection: no TenantContext installed. "
                    "Wrap with tenant_context() / tenant_context_async()."
                )
            return
        cursor = dbapi_connection.cursor()
        try:
            # asyncpg doesn't accept placeholders for SET statements in some
            # versions. Sanitise as a UUID and embed.
            org_id_str = str(ctx.org_id)
            import uuid as _uuid
            try:
                _uuid.UUID(org_id_str)
            except ValueError as exc:
                raise RuntimeError(f"Invalid tenant org_id: {org_id_str!r}") from exc
            cursor.execute(f"SET LOCAL app.tenant_id = '{org_id_str}'")
        finally:
            cursor.close()

    _listener_installed = True
    logger.info("tenant_event_listeners_installed")