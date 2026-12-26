"""Audit routes — /v1/audit/log, /v1/audit/integrity (Phase 7 §2.13).
"""


import uuid
from datetime import date, datetime
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Query

from docintel_api.kernel.auth import resolve_session_principal
from docintel_api.kernel.errors import (
    NotFound,
    PermissionDenied,
)
from docintel_api.kernel.log import get_logger
from docintel_api.modules.audit.services import AuditService
from docintel_api.shared.schemas.audit import AuditEventOut, AuditIntegrityReport
from docintel_api.shared.schemas.auth import SessionPrincipal

logger = get_logger(__name__)

router = APIRouter(prefix="/v1/audit", tags=["audit"])


async def require_session(
    session_principal: Annotated[SessionPrincipal, Depends(resolve_session_principal)],
) -> SessionPrincipal:
    """Re-export the shared dependency (Bearer header OR HttpOnly cookie)."""
    return session_principal


def require_permission(perms: list[str], perm: str) -> None:
    if perm not in perms:
        raise PermissionDenied(f"Missing permission: {perm}")


@router.get("/log", response_model=list[AuditEventOut])
async def list_audit_events(
    user_id_org_perms: Annotated[SessionPrincipal, Depends(require_session)],
    action: Optional[str] = Query(default=None),
    actor_id: Optional[uuid.UUID] = Query(default=None),
    resource_type: Optional[str] = Query(default=None),
    resource_id: Optional[uuid.UUID] = Query(default=None),
    period_start: Optional[datetime] = Query(default=None),
    period_end: Optional[datetime] = Query(default=None),
    cursor: Optional[uuid.UUID] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[AuditEventOut]:
    user_id = user_id_org_perms.user_id
    org_id = user_id_org_perms.org_id
    perms = user_id_org_perms.permissions
    require_permission(perms, "audit.read")
    async with session_scope() as session:
        svc = AuditService(session)
        events = await svc.list_events(
            org_id=org_id,
            action=action,
            actor_id=actor_id,
            resource_type=resource_type,
            resource_id=resource_id,
            period_start=period_start,
            period_end=period_end,
            cursor=cursor,
            limit=limit,
        )
        await session.commit()
        out: list[AuditEventOut] = []
        for ev in events:
            out.append(
                AuditEventOut(
                    id=ev.id,
                    org_id=ev.org_id,
                    actor_id=ev.actor_id,
                    actor_type=ev.actor_type,
                    api_key_id=ev.api_key_id,
                    action=ev.action,
                    resource_type=ev.resource_type,
                    resource_id=ev.resource_id,
                    ip=ev.ip,
                    user_agent=ev.user_agent,
                    request_id=ev.request_id,
                    trace_id=ev.trace_id,
                    detail=ev.detail or {},
                    row_hash=ev.row_hash.hex(),
                    prev_hash=ev.prev_hash.hex() if ev.prev_hash else None,
                    created_at=ev.created_at,
                )
            )
        return out


@router.get("/integrity", response_model=AuditIntegrityReport)
async def check_integrity(
    user_id_org_perms: Annotated[SessionPrincipal, Depends(require_session)],
    period: date = Query(..., description="YYYY-MM-01"),
) -> AuditIntegrityReport:
    user_id = user_id_org_perms.user_id
    org_id = user_id_org_perms.org_id
    perms = user_id_org_perms.permissions
    require_permission(perms, "audit.read")
    async with session_scope() as session:
        svc = AuditService(session)
        from docintel_api.kernel.db.tenant import current_tenant_id

        oid = current_tenant_id()
        if oid is None:
            raise NotFound("Tenant context required")
        result = await svc.check_integrity(org_id=oid, period_month=period)
        await session.commit()
    return AuditIntegrityReport(
        org_id=oid,
        period=period.isoformat(),
        rows_checked=result["rows_checked"],
        status=result["status"],
        mismatches=result["mismatches"] or None,
    )
