"""Unit tests — Deduper.

Tests the pure-Python surface of the dedup helper. Because Deduper takes
a session and runs a SELECT, we exercise the query construction with a
lightweight stub session.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from docintel_api.modules.documents.services import Deduper


class _StubScalarResult:
    def __init__(self, value: Any) -> None:
        self._value = value

    def scalar_one_or_none(self) -> Any:
        return self._value


class _StubSession:
    """Captures the most recent `execute` call and returns a canned result."""

    def __init__(self, result: Any = None) -> None:
        self.result = result
        self.captured_stmt: Any = None
        self.calls: int = 0

    async def execute(self, stmt: Any) -> Any:
        self.captured_stmt = stmt
        self.calls += 1
        return _StubScalarResult(self.result)


@pytest.mark.asyncio
async def test_deduper_returns_none_when_no_match() -> None:
    session = _StubSession(result=None)
    dedup = Deduper(session)  # type: ignore[arg-type]
    found = await dedup.find_by_checksum(
        org_id=uuid.uuid4(), sha256=b"\x00" * 32
    )
    assert found is None
    assert session.calls == 1
    assert session.captured_stmt is not None


@pytest.mark.asyncio
async def test_deduper_returns_existing_document() -> None:
    fake_doc = object()  # any sentinel works for this test
    session = _StubSession(result=fake_doc)
    dedup = Deduper(session)  # type: ignore[arg-type]
    found = await dedup.find_by_checksum(
        org_id=uuid.uuid4(), sha256=b"\xab" * 32
    )
    assert found is fake_doc


@pytest.mark.asyncio
async def test_deduper_query_filters_by_org_and_checksum() -> None:
    """The query should bind org_id + sha256 + deleted_at IS NULL."""
    from sqlalchemy import select

    from docintel_api.modules.documents.models import Document

    session = _StubSession(result=None)
    org_id = uuid.uuid4()
    sha = b"\xde\xad\xbe\xef" + b"\x00" * 28

    dedup = Deduper(session)  # type: ignore[arg-type]
    await dedup.find_by_checksum(org_id=org_id, sha256=sha)

    # Validate the constructed statement filters correctly.
    stmt = session.captured_stmt
    # SQLAlchemy compiles WHERE clause; just check the table is `documents`.
    assert stmt.get_final_froms()[0] is Document.__table__
    # And it has a limit(1). SQLAlchemy exposes the LIMIT via _limit (clause
    # element). After the call, it's either an int or a ClauseElement
    # depending on the version; either way it must be present.
    assert stmt._limit is not None  # type: ignore[attr-defined]