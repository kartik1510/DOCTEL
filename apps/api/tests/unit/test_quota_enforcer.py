"""Unit tests — QuotaEnforcer (pure logic, no DB).

We exercise the cap math directly without going through the DB session by
verifying the per-org cap + storage cap logic with stubbed counts.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

import pytest

from docintel_api.kernel.errors import ValidationFailed
from docintel_api.modules.ingest.services import QuotaEnforcer


@dataclass
class _StubDoc:
    size_bytes: int | None


class _StubScalars:
    def __init__(self, items: list[Any]) -> None:
        self._items = items

    def all(self) -> list[Any]:
        return self._items


class _StubResult:
    def __init__(self, items: list[Any]) -> None:
        self._items = items

    def scalars(self) -> _StubScalars:
        return _StubScalars(self._items)


class _StubSession:
    def __init__(self, docs: list[Any]) -> None:
        self.docs = docs

    async def execute(self, stmt: Any) -> Any:
        return _StubResult(self.docs)


@pytest.mark.asyncio
async def test_quota_enforcer_under_cap() -> None:
    session = _StubSession([_StubDoc(1024), _StubDoc(2048)])
    enforcer = QuotaEnforcer(session)  # type: ignore[arg-type]
    # Should not raise.
    await enforcer.check(org_id=uuid.uuid4(), incoming_size_bytes=4096)


@pytest.mark.asyncio
async def test_quota_enforcer_blocks_when_active_cap_reached() -> None:
    docs = [_StubDoc(1024) for _ in range(QuotaEnforcer.DEFAULT_ACTIVE_DOC_CAP)]
    session = _StubSession(docs)
    enforcer = QuotaEnforcer(session)  # type: ignore[arg-type]
    with pytest.raises(ValidationFailed):
        await enforcer.check(org_id=uuid.uuid4(), incoming_size_bytes=1)


@pytest.mark.asyncio
async def test_quota_enforcer_blocks_when_storage_cap_exceeded() -> None:
    docs = [_StubDoc(50 * 1024 * 1024 * 1024)]  # 50 GiB used
    session = _StubSession(docs)
    enforcer = QuotaEnforcer(session)  # type: ignore[arg-type]
    with pytest.raises(ValidationFailed):
        await enforcer.check(org_id=uuid.uuid4(), incoming_size_bytes=1024)


@pytest.mark.asyncio
async def test_quota_enforcer_respects_custom_active_cap() -> None:
    docs = [_StubDoc(1), _StubDoc(1), _StubDoc(1)]
    session = _StubSession(docs)
    enforcer = QuotaEnforcer(session)  # type: ignore[arg-type]
    # 3 docs already; custom cap of 2 should block.
    with pytest.raises(ValidationFailed):
        await enforcer.check(
            org_id=uuid.uuid4(), incoming_size_bytes=1, active_doc_cap=2
        )


@pytest.mark.asyncio
async def test_quota_enforcer_respects_custom_storage_cap() -> None:
    docs = [_StubDoc(1000)]
    session = _StubSession(docs)
    enforcer = QuotaEnforcer(session)  # type: ignore[arg-type]
    # 1000 used; incoming 1000; cap 1500 → 2000 > 1500 → reject.
    with pytest.raises(ValidationFailed):
        await enforcer.check(
            org_id=uuid.uuid4(), incoming_size_bytes=1000, storage_cap_bytes=1500
        )