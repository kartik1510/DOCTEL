"""Database kernel — SQLAlchemy session, tenant GUC, RLS enforcement.

Per MTS §3.1 and Phase 4.4:
- All multi-tenant tables have `org_id` and RLS policies.
- Every connection sets `app.tenant_id` from JWT.
- Pool refuses to return a connection if GUC cannot be set.
"""

from docintel_api.kernel.db.base import Base
from docintel_api.kernel.db.session import (
    SessionFactory,
    create_async_engine_from_settings,
    create_sync_engine_from_settings,
    get_session,
    get_async_session,
    reset_session_factory,
    session_scope,
)
from docintel_api.kernel.db.tenant import (
    TenantContext,
    current_tenant_id,
    set_tenant,
    unset_tenant,
)

__all__ = [
    "Base",
    "SessionFactory",
    "create_async_engine_from_settings",
    "create_sync_engine_from_settings",
    "get_session",
    "get_async_session",
    "reset_session_factory",
    "session_scope",
    "TenantContext",
    "current_tenant_id",
    "set_tenant",
    "unset_tenant",
]