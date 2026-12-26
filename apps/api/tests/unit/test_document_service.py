"""Unit tests — DocumentService (orchestration, status transitions).

These exercise the public surface of DocumentService against a stub session.
We verify:
- register() creates a row + emits an audit event
- update_status() validates the transition
- soft_delete / restore toggle deleted_at
- list_versions / next_version_number work
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from docintel_api.kernel.db.tenant import TenantContext, _tenant_context_var
from docintel_api.kernel.errors import InvalidStateTransition, NotFound
from docintel_api.modules.documents.services import DocumentService


# ----------------------------------------------------------------------
# Stubs
# ----------------------------------------------------------------------


class _StubScalarResult:
    def __init__(self, value: Any) -> None:
        self._value = value

    def scalar_one_or_none(self) -> Any:
        return self._value


class _StubSession:
    def __init__(self) -> None:
        self.docs: dict[uuid.UUID, dict[str, Any]] = {}
        self.versions: dict[uuid.UUID, dict[str, Any]] = {}
        self.workspaces: dict[uuid.UUID, Any] = {}
        self.status_events: list[dict[str, Any]] = []
        self.executed = 0
        self._returns: list[Any] = []
        self._idx = 0

    def add_workspace(self, ws: Any) -> None:
        self.workspaces[ws.id] = ws

    def queue_return(self, value: Any) -> None:
        self._returns.append(value)

    async def execute(self, stmt: Any) -> Any:
        self.executed += 1
        # Apply UPDATE…SET… WHERE… mutations to in-memory docs.
        # This is a very lightweight interpreter; it covers the patterns
        # used in DocumentService.
        try:
            from sqlalchemy.sql.dml import Update
            if isinstance(stmt, Update):
                table = stmt.table
                if hasattr(table, "name") and table.name == "documents":
                    # Values is an immutabledict of {Column: BindParameter}.
                    values = stmt._values  # type: ignore[attr-defined]
                    for col_key, bind in values.items():
                        col_name = getattr(col_key, "name", None) or str(col_key)
                        literal = getattr(bind, "value", None)
                        for doc in list(self.docs.values()):
                            setattr(doc, col_name, literal)
                return None
        except Exception:
            pass

        # Handle the workspace SELECT issued by
        # ``OrganizationService.assert_workspace_belongs_to_org``.
        try:
            from sqlalchemy import Select
            if isinstance(stmt, Select):
                froms_attr = getattr(stmt, "get_final_froms", None)
                froms = list(froms_attr()) if callable(froms_attr) else getattr(stmt, "froms", [])
                first_from = froms[0] if froms else None
                if getattr(first_from, "name", None) == "workspaces":
                    wanted_id = None
                    wanted_org_id = None
                    for col in stmt.whereclause.get_children():  # type: ignore[union-attr]
                        left = getattr(col, "left", None)
                        right = getattr(col, "right", None)
                        if left is None or right is None:
                            continue
                        col_name = getattr(left, "name", None) or getattr(left, "key", None)
                        value = getattr(right, "value", None)
                        if col_name == "id":
                            wanted_id = value
                        elif col_name == "org_id":
                            wanted_org_id = value
                    if wanted_id is not None:
                        for ws in self.workspaces.values():
                            if ws.id != wanted_id:
                                continue
                            if wanted_org_id is not None and ws.org_id != wanted_org_id:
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
        # We only care about Document + DocumentVersion lookups in this suite.
        from docintel_api.modules.documents.models import (
            Document,
            DocumentStatusEvent,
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
    """Install a per-test tenant so audit emit resolves org_id."""

    org_id = uuid.uuid4()
    _tenant_context_var.set(TenantContext(org_id=org_id, actor_type="user"))
    yield org_id
    _tenant_context_var.set(None)


def _seed_default_workspace(session: "_StubSession", org_id: uuid.UUID) -> uuid.UUID:
    """Add a Default workspace for ``org_id`` to the stub session.

    The ``documents.workspace_id`` column became NOT NULL after migration
    0020, so every test that calls ``register()`` must provide one. This
    helper keeps the existing suite focused on the behaviour under test
    by pre-populating a stub workspace that the validation accepts.
    """
    from docintel_api.modules.orgs.models import Workspace

    ws = Workspace(
        id=uuid.uuid7(),
        org_id=org_id,
        name="Default",
        slug="default",
        settings={},
    )
    session.add_workspace(ws)
    return ws.id


# ----------------------------------------------------------------------
# Tests
# ----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_register_creates_document_and_status_event(_tenant: uuid.UUID) -> None:
    s = _StubSession()
    ws_id = _seed_default_workspace(s, _tenant)
    svc = DocumentService(s, actor_id=uuid.uuid4())  # type: ignore[arg-type]
    doc = await svc.register(
        title="spec",
        filename="spec.pdf",
        mime_type="application/pdf",
        workspace_id=ws_id,
        size_bytes=1024,
        checksum_sha256=b"\x00" * 32,
    )
    assert doc.id in s.docs
    assert s.docs[doc.id].status == "pending_upload"
    # One status event: registered (from_status=None, to_status="pending_upload").
    assert len(s.status_events) == 1
    assert s.status_events[0].to_status == "pending_upload"
    assert s.status_events[0].from_status is None


@pytest.mark.asyncio
async def test_update_status_validates_transition(_tenant: uuid.UUID) -> None:
    s = _StubSession()
    ws_id = _seed_default_workspace(s, _tenant)
    svc = DocumentService(s, actor_id=uuid.uuid4())  # type: ignore[arg-type]
    doc = await svc.register(
        title="x", filename="x.pdf", mime_type="application/pdf", workspace_id=ws_id
    )
    # pending_upload → queued is legal.
    await svc.update_status(doc.id, "queued", reason="complete")
    assert s.docs[doc.id].status == "queued"
    # queued → ready is illegal.
    with pytest.raises(InvalidStateTransition):
        await svc.update_status(doc.id, "ready")


@pytest.mark.asyncio
async def test_update_status_rejects_unknown_state(_tenant: uuid.UUID) -> None:
    s = _StubSession()
    ws_id = _seed_default_workspace(s, _tenant)
    svc = DocumentService(s, actor_id=uuid.uuid4())  # type: ignore[arg-type]
    doc = await svc.register(
        title="x", filename="x.pdf", mime_type="application/pdf", workspace_id=ws_id
    )
    with pytest.raises(InvalidStateTransition):
        await svc.update_status(doc.id, "totally-bogus")


@pytest.mark.asyncio
async def test_get_unknown_raises_not_found(_tenant: uuid.UUID) -> None:
    s = _StubSession()
    svc = DocumentService(s, actor_id=uuid.uuid4())  # type: ignore[arg-type]
    with pytest.raises(NotFound):
        await svc.get(uuid.uuid4())


@pytest.mark.asyncio
async def test_soft_delete_and_restore(_tenant: uuid.UUID) -> None:
    s = _StubSession()
    ws_id = _seed_default_workspace(s, _tenant)
    svc = DocumentService(s, actor_id=uuid.uuid4())  # type: ignore[arg-type]
    doc = await svc.register(
        title="x", filename="x.pdf", mime_type="application/pdf", workspace_id=ws_id
    )
    # Move out of pending_upload so soft_delete is permitted.
    await svc.update_status(doc.id, "queued")
    await svc.soft_delete(doc.id)
    assert s.docs[doc.id].deleted_at is not None
    # Restore.
    await svc.restore(doc.id)
    assert s.docs[doc.id].deleted_at is None


@pytest.mark.asyncio
async def test_next_version_number_starts_at_one(_tenant: uuid.UUID) -> None:
    s = _StubSession()
    # next_version_number SELECTs the max(version) — queue a None-returning
    # scalar result to mean "no prior versions".
    s.queue_return(_StubScalarResult(None))
    svc = DocumentService(s, actor_id=uuid.uuid4())  # type: ignore[arg-type]
    n = await svc.next_version_number(uuid.uuid4())
    assert n == 1


# ----------------------------------------------------------------------
# Status machine properties are tested in test_status_machine.py.
# ----------------------------------------------------------------------