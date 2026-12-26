"""Regression tests for the cross-tenant data leaks discovered in 2026-07-28.

Each test exercises the service-layer guard that was missing at the time of
the audit. They use lightweight stub sessions so the tests run without a
database and exist as a hard reminder not to reintroduce the same anti-pattern.
"""
from __future__ import annotations

import inspect
import uuid
from typing import Any

import pytest

from docintel_api.modules.documents.services import DocumentService
from docintel_api.modules.audit.services import AuditService
from docintel_api.modules.orgs.services import OrganizationService
from docintel_api.modules.knowledge.chunking import Chunk


# ---------------------------------------------------------------------------
# Signature-level tripwires
# ---------------------------------------------------------------------------


def test_document_service_list_requires_org_id_at_construction() -> None:
    """DocumentService was extended to take org_id at construction. Without
    it list() must still be callable (for trusted workers), but every other
    surface that reaches a Document is wired with org_id via the API routes.
    The actual safety property is enforced inside list()/get(), verified
    by test_get_raises_when_org_mismatches below."""
    sig = inspect.signature(DocumentService.__init__)
    assert "org_id" in sig.parameters


def test_audit_list_events_requires_org_id() -> None:
    sig = inspect.signature(AuditService.list_events)
    p = sig.parameters["org_id"]
    assert p.default is inspect.Parameter.empty, \
        "list_events org_id must be required (no default)"


def test_org_list_workspaces_requires_org_id() -> None:
    sig = inspect.signature(OrganizationService.list_workspaces)
    p = sig.parameters["org_id"]
    assert p.default is inspect.Parameter.empty, \
        "list_workspaces org_id must be required (no default)"


# ---------------------------------------------------------------------------
# Behavioral tests: foreign org is invisible
# ---------------------------------------------------------------------------


class _StubSession:
    """Mimics the bits of an AsyncSession used by the methods under test."""

    def __init__(self, doc: Any | None = None) -> None:
        self._doc = doc
        self.executed_stmts: list[Any] = []

    async def get(self, _model: Any, _id: Any) -> Any:
        return self._doc

    async def execute(self, stmt: Any) -> Any:
        self.executed_stmts.append(stmt)
        # Return an object with .scalar_one_or_none() and .scalars() chain
        class _R:
            def scalar_one_or_none(inner):
                return None
            def scalars(inner):
                class _S:
                    def all(inner_inner):
                        return []
                return _S()
        return _R()

    async def commit(self) -> None:
        return None

    async def flush(self) -> None:
        return None

    async def refresh(self, _o: Any) -> None:
        return None


@pytest.mark.asyncio
async def test_document_get_raises_when_org_mismatches() -> None:
    """A document belonging to a different org must raise NotFound rather
    than be returned to the caller."""
    from docintel_api.kernel.errors import NotFound

    doc_id = uuid.uuid4()
    foreign_doc = type(
        "Doc", (), {
            "id": doc_id,
            "org_id": uuid.uuid4(),  # different from svc.org_id
            "deleted_at": None,
        },
    )()
    s = _StubSession(doc=foreign_doc)
    svc = DocumentService(s, org_id=uuid.uuid4())  # type: ignore[arg-type]
    with pytest.raises(NotFound):
        await svc.get(doc_id)


@pytest.mark.asyncio
async def test_document_list_with_org_id_applies_filter() -> None:
    """A DocumentService constructed with org_id must add an org_id WHERE
    clause to the SELECT it builds."""
    from sqlalchemy.dialects import postgresql
    s = _StubSession()
    svc = DocumentService(s, org_id=uuid.uuid4())  # type: ignore[arg-type]
    await svc.list(limit=5)
    assert s.executed_stmts, "DocumentService.list never executed a SELECT"
    compiled = str(s.executed_stmts[0].compile(dialect=postgresql.dialect()))
    assert "org_id" in compiled, \
        f"DocumentService.list(limit=5) did not include an org_id filter; saw: {compiled}"


# ---------------------------------------------------------------------------
# Chunking tripwire: PDF page fix relies on every Chunk having page_number
# ---------------------------------------------------------------------------


def test_chunk_carries_page_number() -> None:
    """The PDF page-preservation fix relies on every Chunk having a
    page_number attribute. This test is a tripwire so a future refactor
    can't silently drop it."""
    c = Chunk(
        chunk_id=str(uuid.uuid4()),
        document_id=str(uuid.uuid4()),
        version_id=str(uuid.uuid4()),
        parent_chunk_id=None,
        content="hello",
        chunk_type="recursive",
        chunk_order=0,
        character_offset=0,
        character_end=5,
        checksum_sha256=b"x" * 32,
        page_number=7,
        section=None,
        heading_path=None,
        token_count=1,
        overlap_tokens=0,
        metadata={},
    )
    assert c.page_number == 7


# ---------------------------------------------------------------------------
# Conversation service signature checks (user_id scoping)
# ---------------------------------------------------------------------------


def test_conversation_service_get_supports_user_id() -> None:
    from docintel_api.modules.ai.conversation_service import ConversationService
    sig = inspect.signature(ConversationService.get_conversation)
    assert "user_id" in sig.parameters


def test_conversation_service_get_messages_supports_user_id() -> None:
    from docintel_api.modules.ai.conversation_service import ConversationService
    sig = inspect.signature(ConversationService.get_conversation_messages)
    assert "user_id" in sig.parameters


def test_conversation_service_add_message_user_scopes() -> None:
    """add_message's internal Conversation lookup must include user_id.
    Verify the SQL fragment by reading the source."""
    from docintel_api.modules.ai import conversation_service
    src = inspect.getsource(conversation_service.ConversationService.add_message)
    assert "Conversation.user_id == user_id" in src, \
        "add_message does not user-scope the Conversation lookup"
    assert "Conversation.user_id" in src
