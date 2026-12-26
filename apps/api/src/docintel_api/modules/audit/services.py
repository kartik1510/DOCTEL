"""Audit service — query log + verify integrity (hash chain).
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.kernel.audit import content_for_hash, hash_row
from docintel_api.kernel.errors import NotFound
from docintel_api.kernel.log import get_logger
from docintel_api.modules.audit.models import AuditLog, AuditLogAnchor

logger = get_logger(__name__)


class AuditService:
    """Query audit log + verify hash chain integrity."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_events(
        self,
        *,
        org_id: uuid.UUID,
        action: Optional[str] = None,
        actor_id: Optional[uuid.UUID] = None,
        resource_type: Optional[str] = None,
        resource_id: Optional[uuid.UUID] = None,
        period_start: Optional[datetime] = None,
        period_end: Optional[datetime] = None,
        cursor: Optional[uuid.UUID] = None,
        limit: int = 50,
    ) -> list[AuditLog]:
        """List audit events for `org_id`.

        `org_id` is required and always applied. Without it the arbitrary
        `actor_id` / `resource_id` filters below become a cross-tenant read of
        the entire audit trail — the one table whose integrity the product
        explicitly promises.
        """
        stmt = select(AuditLog).where(AuditLog.org_id == org_id)
        if action:
            stmt = stmt.where(AuditLog.action == action)
        if actor_id:
            stmt = stmt.where(AuditLog.actor_id == actor_id)
        if resource_type:
            stmt = stmt.where(AuditLog.resource_type == resource_type)
        if resource_id:
            stmt = stmt.where(AuditLog.resource_id == resource_id)
        if period_start:
            stmt = stmt.where(AuditLog.created_at >= period_start)
        if period_end:
            stmt = stmt.where(AuditLog.created_at < period_end)
        if cursor:
            stmt = stmt.where(AuditLog.id < cursor)
        stmt = stmt.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(limit)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def check_integrity(
        self,
        *,
        org_id: uuid.UUID,
        period_month: date,
    ) -> dict:
        """Verify hash chain for a single (org, month).

        Returns dict with status, rows_checked, mismatches[].
        """
        start = datetime.combine(period_month, datetime.min.time())
        # Inclusive end-of-month.
        if period_month.month == 12:
            end = datetime(period_month.year + 1, 1, 1)
        else:
            end = datetime(period_month.year, period_month.month + 1, 1)

        stmt = (
            select(AuditLog)
            .where(
                AuditLog.org_id == org_id,
                AuditLog.created_at >= start,
                AuditLog.created_at < end,
            )
            .order_by(AuditLog.created_at.asc(), AuditLog.id.asc())
        )
        result = await self.session.execute(stmt)
        rows = list(result.scalars().all())
        if not rows:
            return {"status": "ok", "rows_checked": 0, "mismatches": []}

        prev_hash: bytes | None = None
        mismatches: list[dict] = []
        for row in rows:
            # Reconstruct content from row.
            event = AuditLog.to_event(row)  # type: ignore[attr-defined]
            content = content_for_hash(event)
            expected_hash = hash_row(prev_hash, content)
            if row.prev_hash != prev_hash:
                mismatches.append(
                    {
                        "row_id": str(row.id),
                        "reason": "prev_hash_mismatch",
                        "expected": prev_hash.hex() if prev_hash else None,
                        "actual": row.prev_hash.hex() if row.prev_hash else None,
                    }
                )
            if row.row_hash != expected_hash:
                mismatches.append(
                    {
                        "row_id": str(row.id),
                        "reason": "row_hash_mismatch",
                        "expected": expected_hash.hex(),
                        "actual": row.row_hash.hex(),
                    }
                )
            prev_hash = row.row_hash

        # Compare final hash against anchor.
        anchor_stmt = select(AuditLogAnchor).where(
            AuditLogAnchor.org_id == org_id,
            AuditLogAnchor.period_month == period_month,
        )
        anchor_result = await self.session.execute(anchor_stmt)
        anchor = anchor_result.scalar_one_or_none()
        if anchor is not None and prev_hash != anchor.last_row_hash:
            mismatches.append(
                {
                    "row_id": str(anchor.last_row_id),
                    "reason": "anchor_mismatch",
                    "expected": anchor.last_row_hash.hex() if anchor.last_row_hash else None,
                    "actual": prev_hash.hex() if prev_hash else None,
                }
            )

        return {
            "status": "ok" if not mismatches else "mismatch",
            "rows_checked": len(rows),
            "mismatches": mismatches,
        }


# Helper for reconstructing the canonical content.
def _row_to_event(row: AuditLog):
    """Convert AuditLog row → AuditEvent for hashing."""
    # Lazy import to avoid circular at module load.
    from docintel_api.kernel.audit import AuditEvent as _Ev

    return _Ev(
        action=row.action,
        org_id=row.org_id,
        actor_id=row.actor_id,
        actor_type=row.actor_type,
        resource_type=row.resource_type,
        resource_id=row.resource_id,
        detail=row.detail or {},
        ip=row.ip,
        user_agent=row.user_agent,
        request_id=row.request_id,
        trace_id=row.trace_id,
        created_at=row.created_at,
    )


# Patch AuditLog with a to_event helper so integrity check can hash.
def _to_event(self):
    return _row_to_event(self)


AuditLog.to_event = _to_event  # type: ignore[attr-defined]


__all__ = ["AuditService"]