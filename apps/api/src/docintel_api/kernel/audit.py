"""Audit log emitter — append-only, hash-chained.

Per MTS §3.5, Phase 4.12, and Phase 5 §6.

Sprint 1: writes inline to the audit_log table within the same transaction
as the audited operation. Hash chain is computed in-memory before insert.

The emit() function takes an optional AsyncSession; if provided, the row is
queued for insert and flushed at session commit time. If no session is
provided, the event is appended to an in-memory queue (for tests).
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from docintel_api.kernel.db.tenant import current_tenant_id
from docintel_api.kernel.log import get_logger

logger = get_logger(__name__)


ActorType = Literal["user", "system", "service", "api_key"]


@dataclass(frozen=True, slots=True)
class AuditEvent:
    """In-memory representation of an audit event before persist."""

    action: str
    org_id: uuid.UUID
    actor_id: uuid.UUID | None
    actor_type: ActorType
    resource_type: str
    resource_id: uuid.UUID | None
    detail: dict[str, Any]
    ip: str | None
    user_agent: str | None
    request_id: str | None
    trace_id: str | None
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))


# In-memory queue for tests + single-process apps.
_pending: list[AuditEvent] = []


async def emit(
    action: str,
    *,
    resource_type: str = "unknown",
    resource_id: uuid.UUID | None = None,
    detail: dict[str, Any] | None = None,
    actor_id: uuid.UUID | None = None,
    actor_type: ActorType = "user",
    ip: str | None = None,
    user_agent: str | None = None,
    request_id: str | None = None,
    trace_id: str | None = None,
    session: Any = None,
) -> AuditEvent:
    """Emit an audit event.

    Resolves `org_id` from the active TenantContext. If no tenant is set,
    raises — audit always has an org.

    When `session` is provided (an AsyncSession), the event is queued for
    flush within that session's transaction. Otherwise it goes to the
    in-memory `_pending` queue (useful for tests).
    """
    org_id = current_tenant_id()
    if org_id is None:
        if actor_type == "system" and isinstance(detail, dict) and "_system_org_id" in detail:
            org_id = uuid.UUID(detail.pop("_system_org_id"))
        else:
            raise RuntimeError(
                f"audit.emit('{action}'): no TenantContext installed. "
                "Wrap with tenant_context()/tenant_context_async()."
            )

    event = AuditEvent(
        action=action,
        org_id=org_id,
        actor_id=actor_id,
        actor_type=actor_type,
        resource_type=resource_type,
        resource_id=resource_id,
        detail=detail or {},
        ip=ip,
        user_agent=user_agent,
        request_id=request_id,
        trace_id=trace_id,
    )

    _pending.append(event)
    logger.info(
        "audit.emit",
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id else None,
        actor_type=actor_type,
        actor_id=str(actor_id) if actor_id else None,
        org_id=str(org_id),
    )

    if session is not None:
        # Add to session; flushed on session.commit().
        await _write_audit_row(session, event)
    else:
        # No session supplied: persist via a fresh request-scoped session.
        # This is the common case (services, worker tasks) — the previous
        # behavior dropped events on the floor. The DB write is best-effort;
        # if the session factory can't be obtained or the write fails, we
        # log a warning and move on so the calling code is never blocked by
        # audit failures.
        await _persist_event(event)

    return event


async def _persist_event(event: AuditEvent) -> None:
    """Write a single AuditEvent using a fresh session.

    Used when ``emit()`` is called without an explicit session (the common
    case in services and worker tasks). We open a short-lived session,
    write the row + anchor update in one transaction, and commit.
    """
    try:
        from docintel_api.kernel.db.session import get_session_factory

        factory = get_session_factory()
        sessionmaker = factory.async_sessionmaker
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "audit.persist_skipped",
            action=event.action,
            reason="no_session_factory",
            error=str(exc),
        )
        return

    try:
        async with sessionmaker() as session:
            await _write_audit_row(session, event)
            await session.commit()
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "audit.persist_failed",
            action=event.action,
            resource_type=event.resource_type,
            error=str(exc),
        )


async def _write_audit_row(session: Any, event: AuditEvent) -> None:
    """Insert an audit row into the session.

    Computes the row_hash using the latest anchor for this org+month when
    available; otherwise, prev_hash = NULL (genesis row).
    """
    from docintel_api.modules.audit.models import AuditLog, AuditLogAnchor
    from sqlalchemy import select, update

    # Look up the most recent anchor for this org+month.
    period = event.created_at.replace(day=1).date()
    anchor_stmt = select(AuditLogAnchor).where(
        AuditLogAnchor.org_id == event.org_id,
        AuditLogAnchor.period_month >= period,
    ).order_by(AuditLogAnchor.period_month.desc())
    anchor_result = await session.execute(anchor_stmt)
    anchor = anchor_result.scalar_one_or_none()
    prev_hash = anchor.last_row_hash if anchor else None

    content = content_for_hash(event)
    row_hash = hash_row(prev_hash, content)

    # UUIDv7: time-ordered ids so the audit log naturally clusters by
    # insertion time — same id scheme used across every bounded context.
    row = AuditLog(
        id=uuid.uuid7(),
        org_id=event.org_id,
        actor_id=event.actor_id,
        actor_type=event.actor_type,
        action=event.action,
        resource_type=event.resource_type,
        resource_id=event.resource_id,
        ip=event.ip,
        user_agent=event.user_agent,
        request_id=event.request_id,
        trace_id=event.trace_id,
        detail=event.detail,
        prev_hash=prev_hash,
        row_hash=row_hash,
        created_at=event.created_at,
    )
    session.add(row)

    # Update or insert anchor (best-effort within the same transaction).
    if anchor is None:
        new_anchor = AuditLogAnchor(
            id=uuid.uuid7(),
            org_id=event.org_id,
            period_month=period,
            last_row_id=row.id,
            last_row_hash=row_hash,
            row_count=1,
        )
        session.add(new_anchor)
    else:
        await session.execute(
            update(AuditLogAnchor)
            .where(AuditLogAnchor.id == anchor.id)
            .values(
                last_row_id=row.id,
                last_row_hash=row_hash,
                row_count=anchor.row_count + 1,
            )
        )


def drain_pending() -> list[AuditEvent]:
    """Drain pending events (used by writer)."""
    events = list(_pending)
    _pending.clear()
    return events


def hash_row(prev_hash: bytes | None, content: bytes) -> bytes:
    """Compute a row hash for the audit log chain.

    Per Phase 4.12: each row contains `prev_hash` (hash of prior month's
    tip + this row's content) and `row_hash`.
    """
    payload = (prev_hash or b"") + content
    return hashlib.sha256(payload).digest()


def hash_row_hex(prev_hash: bytes | None, content: bytes) -> str:
    """Hex-encoded convenience for API responses."""
    return hash_row(prev_hash, content).hex()


def content_for_hash(event: AuditEvent) -> bytes:
    """Canonical byte representation of an AuditEvent for hashing."""
    payload = {
        "action": event.action,
        "org_id": str(event.org_id),
        "actor_id": str(event.actor_id) if event.actor_id else None,
        "actor_type": event.actor_type,
        "resource_type": event.resource_type,
        "resource_id": str(event.resource_id) if event.resource_id else None,
        "detail": event.detail,
        "created_at": event.created_at.isoformat(),
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")