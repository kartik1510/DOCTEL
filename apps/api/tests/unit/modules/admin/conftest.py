"""Admin-specific pytest configuration.

Provides the ``admin_tenant`` fixture so each admin test runs inside a
:class:`TenantContext`. Without it, ``kernel.audit.emit`` raises because
audit events require a tenant id.
"""

from __future__ import annotations

import uuid
from collections.abc import Generator

import pytest


@pytest.fixture
def admin_tenant(sample_org_id: uuid.UUID) -> Generator[None, None, None]:
    """Install a TenantContext for the duration of the test."""
    from docintel_api.kernel.db.tenant import TenantContext, tenant_context

    ctx = TenantContext(
        org_id=sample_org_id,
        user_id=uuid.uuid4(),
        actor_type="user",
    )
    with tenant_context(ctx):
        yield