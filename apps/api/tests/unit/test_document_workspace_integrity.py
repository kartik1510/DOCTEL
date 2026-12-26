"""Tenant-integrity tests for DocumentService.

These tests pin the ``documents.workspace.org_id == documents.org_id``
invariant that protects every Document from being silently attached to
a workspace owned by another organization. They are intentionally
isolated from the rest of the document-service suite so that adding a
new creation path forces a corresponding test here.

Behaviour under test:
* ``DocumentService.register(workspace_id=None)`` raises
  ``WorkspaceRequired`` unless the caller opts into the org-Default
  fallback (``allow_default_workspace_fallback=True``).
* ``DocumentService.register(workspace_id=<cross-org>)`` raises
  ``WorkspaceOwnershipViolation`` (which wraps ``NotFound`` so the
  message does not leak existence of the foreign workspace).
* ``DocumentService.update(workspace_id=<cross-org>)`` raises
  ``WorkspaceOwnershipViolation`` when a PATCH tries to move a
  document into a foreign workspace.
* When the caller sets ``allow_default_workspace_fallback=True`` and
  supplies ``workspace_id=None``, ``register`` resolves the org's
  Default workspace (creating one if missing) and uses that.
* ``DocumentService.register`` with a workspace_id that exists in the
  same org succeeds.

The fixtures use the same lightweight ``_StubSession`` pattern as
``test_document_service.py`` but extended to handle the workspace
SELECT issued by ``OrganizationService.assert_workspace_belongs_to_org``.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from docintel_api.kernel.db.tenant import TenantContext, _tenant_context_var
from docintel_api.kernel.errors import WorkspaceOwnershipViolation, WorkspaceRequired
from docintel_api.modules.documents.services import DocumentService
from docintel_api.modules.orgs.models import Workspace


# ----------------------------------------------------------------------
# Stubs
# ----------------------------------------------------------------------


class _StubScalarResult:
    def __init__(self, value: Any) -> None:
        self._value = value

    def scalar_one_or_none(self) -> Any:
        return self._value


class _StubSession:
    """In-memory session that knows about Documents, Versions, and Workspaces."""

    def __init__(self) -> None:
        self.docs: dict[uuid.UUID, Any] = {}
        self.versions: dict[uuid.UUID, Any] = {}
        self.workspaces: dict[uuid.UUID, Any] = {}
        self.status_events: list[Any] = []
        self.executed = 0
        self._returns: list[Any] = []
        self._idx = 0

    def add_workspace(self, ws: Workspace) -> None:
        self.workspaces[ws.id] = ws

    def queue_return(self, value: Any) -> None:
        self._returns.append(value)

    async def execute(self, stmt: Any) -> Any:
        self.executed += 1

        # Apply UPDATE…SET… WHERE… mutations to in-memory docs (mirrors the
        # behaviour in test_document_service.py).
        try:
            from sqlalchemy.sql.dml import Update

            if isinstance(stmt, Update):
                table = stmt.table
                if getattr(table, "name", None) == "documents":
                    values = stmt._values  # type: ignore[attr-defined]
                    for col_key, bind in values.items():
                        col_name = getattr(col_key, "name", None) or str(col_key)
                        literal = getattr(bind, "value", None)
                        for doc in list(self.docs.values()):
                            setattr(doc, col_name, literal)
                return None
        except Exception:
            pass

        # Handle the workspace SELECT emitted by
        # ``OrganizationService.assert_workspace_belongs_to_org`` and
        # ``OrganizationService.ensure_default_workspace``. We inspect
        # the WHERE clause's compiled parameters to look up the correct
        # workspace (filtering on `id`/`org_id`/`slug`).
        try:
            from sqlalchemy import Select

            if isinstance(stmt, Select):
                # `froms` was renamed to `get_final_froms()` in SQLAlchemy
                # 1.4.23. Fall back gracefully so the stub works on both
                # versions without raising the deprecation warning.
                froms_attr = getattr(stmt, "get_final_froms", None)
                froms = list(froms_attr()) if callable(froms_attr) else getattr(stmt, "froms", [])
                table = froms[0] if froms else None
                if getattr(table, "name", None) == "workspaces":
                    wanted_id: uuid.UUID | None = None
                    wanted_org_id: uuid.UUID | None = None
                    wanted_slug: str | None = None
                    for col in stmt.whereclause.get_children():  # type: ignore[union-attr]
                        left = getattr(col, "left", None)
                        right = getattr(col, "right", None)
                        if left is None or right is None:
                            continue
                        col_name = getattr(left, "name", None) or getattr(
                            left, "key", None
                        )
                        value = getattr(right, "value", None)
                        if col_name == "id":
                            wanted_id = value
                        elif col_name == "org_id":
                            wanted_org_id = value
                        elif col_name == "slug":
                            wanted_slug = value
                    for ws in self.workspaces.values():
                        if wanted_id is not None and ws.id != wanted_id:
                            continue
                        if (
                            wanted_org_id is not None
                            and ws.org_id != wanted_org_id
                        ):
                            continue
                        if wanted_slug is not None and ws.slug != wanted_slug:
                            continue
                        return _StubScalarResult(ws)
                    return _StubScalarResult(None)
        except Exception:
            pass

        if self._idx < len(self._returns):
            v = self._returns[self._idx]
            self._idx += 1
            return v
        return _StubScalarResult(None)

    async def flush(self) -> None:
        return None

    async def get(self, model: Any, pk: Any) -> Any:
        from docintel_api.modules.documents.models import (
            Document,
            DocumentVersion,
        )

        if model is Document:
            return self.docs.get(pk)
        if model is DocumentVersion:
            return self.versions.get(pk)
        return None

    def add(self, obj: Any) -> None:
        from docintel_api.modules.documents.models import (
            Document,
            DocumentStatusEvent,
            DocumentVersion,
        )

        if isinstance(obj, Document):
            self.docs[obj.id] = obj
        elif isinstance(obj, DocumentVersion):
            self.versions[obj.id] = obj
        elif isinstance(obj, DocumentStatusEvent):
            self.status_events.append(obj)


@pytest.fixture(autouse=True)
def _tenant() -> Any:
    """Install a per-test tenant; default to a fresh org_id per test."""

    org_id = uuid.uuid4()
    _tenant_context_var.set(TenantContext(org_id=org_id, actor_type="user"))
    yield org_id
    _tenant_context_var.set(None)


def _make_workspace(*, org_id: uuid.UUID, slug: str = "default") -> Workspace:
    return Workspace(
        id=uuid.uuid7(),
        org_id=org_id,
        name="Default",
        slug=slug,
        settings={},
    )


# ----------------------------------------------------------------------
# Tests
# ----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_register_without_workspace_raises_workspace_required(
    _tenant: uuid.UUID,
) -> None:
    """No workspace_id and no fallback flag → WorkspaceRequired."""
    s = _StubSession()
    svc = DocumentService(s, actor_id=uuid.uuid4())  # type: ignore[arg-type]

    with pytest.raises(WorkspaceRequired):
        await svc.register(
            title="x",
            filename="x.pdf",
            mime_type="application/pdf",
            workspace_id=None,
        )


@pytest.mark.asyncio
async def test_register_with_cross_org_workspace_raises_ownership_violation(
    _tenant: uuid.UUID,
) -> None:
    """A workspace owned by another org must NOT be accepted.

    The cross-org workspace exists (FK would pass) but the runtime check
    raises WorkspaceOwnershipViolation.
    """
    s = _StubSession()

    # Foreign workspace belongs to a different org.
    foreign_org = uuid.uuid4()
    foreign_ws = _make_workspace(org_id=foreign_org)
    s.add_workspace(foreign_ws)

    svc = DocumentService(s, actor_id=uuid.uuid4())  # type: ignore[arg-type]

    with pytest.raises(WorkspaceOwnershipViolation):
        await svc.register(
            title="x",
            filename="x.pdf",
            mime_type="application/pdf",
            workspace_id=foreign_ws.id,
        )


@pytest.mark.asyncio
async def test_register_with_own_org_workspace_succeeds(_tenant: uuid.UUID) -> None:
    """A workspace that belongs to the current tenant is accepted."""
    s = _StubSession()
    own_ws = _make_workspace(org_id=_tenant)
    s.add_workspace(own_ws)

    svc = DocumentService(s, actor_id=uuid.uuid4())  # type: ignore[arg-type]
    doc = await svc.register(
        title="x",
        filename="x.pdf",
        mime_type="application/pdf",
        workspace_id=own_ws.id,
    )
    assert doc.workspace_id == own_ws.id
    assert doc.org_id == _tenant


@pytest.mark.asyncio
async def test_register_with_default_fallback_resolves_default_workspace(
    _tenant: uuid.UUID,
) -> None:
    """allow_default_workspace_fallback=True resolves to org's Default workspace.

    Used by the public upload presign path so legacy clients that did
    not pass workspace_id still get a valid workspace rather than a
    422. The helper ensures the Default workspace exists (creating it if
    missing).
    """
    s = _StubSession()
    # Pre-existing Default workspace for this org.
    default_ws = _make_workspace(org_id=_tenant)
    s.add_workspace(default_ws)

    svc = DocumentService(s, actor_id=uuid.uuid4())  # type: ignore[arg-type]
    doc = await svc.register(
        title="x",
        filename="x.pdf",
        mime_type="application/pdf",
        workspace_id=None,
        allow_default_workspace_fallback=True,
    )
    assert doc.workspace_id == default_ws.id


@pytest.mark.asyncio
async def test_update_with_cross_org_workspace_raises_ownership_violation(
    _tenant: uuid.UUID,
) -> None:
    """PATCH cannot move a document into a foreign workspace."""
    s = _StubSession()
    own_ws = _make_workspace(org_id=_tenant)
    s.add_workspace(own_ws)

    foreign_org = uuid.uuid4()
    foreign_ws = _make_workspace(org_id=foreign_org)
    s.add_workspace(foreign_ws)

    svc = DocumentService(s, actor_id=uuid.uuid4())  # type: ignore[arg-type]

    doc = await svc.register(
        title="x",
        filename="x.pdf",
        mime_type="application/pdf",
        workspace_id=own_ws.id,
    )

    with pytest.raises(WorkspaceOwnershipViolation):
        await svc.update(doc.id, workspace_id=foreign_ws.id)


@pytest.mark.asyncio
async def test_update_with_own_org_workspace_succeeds(_tenant: uuid.UUID) -> None:
    """PATCH moving a document to a different workspace in the same org works."""
    s = _StubSession()
    ws_a = _make_workspace(org_id=_tenant, slug="ws-a")
    ws_b = _make_workspace(org_id=_tenant, slug="ws-b")
    s.add_workspace(ws_a)
    s.add_workspace(ws_b)

    svc = DocumentService(s, actor_id=uuid.uuid4())  # type: ignore[arg-type]
    doc = await svc.register(
        title="x",
        filename="x.pdf",
        mime_type="application/pdf",
        workspace_id=ws_a.id,
    )

    updated = await svc.update(doc.id, workspace_id=ws_b.id)
    assert updated.workspace_id == ws_b.id


@pytest.mark.asyncio
async def test_register_rejects_missing_workspace_id_even_with_fallback_off(
    _tenant: uuid.UUID,
) -> None:
    """Without the fallback flag, None is rejected before any lookup."""
    s = _StubSession()
    svc = DocumentService(s, actor_id=uuid.uuid4())  # type: ignore[arg-type]

    with pytest.raises(WorkspaceRequired):
        await svc.register(
            title="x",
            filename="x.pdf",
            mime_type="application/pdf",
            workspace_id=None,
            allow_default_workspace_fallback=False,
        )
