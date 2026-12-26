"""RBAC routes — role management (Phase 7 §2.3).

Sprint 1: roles are seeded on org creation. Endpoints to list/create/update
roles per org.
"""


import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from docintel_api.kernel.auth import resolve_session_principal
from docintel_api.kernel.db.session import session_scope
from docintel_api.kernel.errors import (
    Conflict,
    NotFound,
    PermissionDenied,
)
from docintel_api.kernel.log import get_logger
from docintel_api.modules.rbac.services import RBACService
from docintel_api.shared.schemas.auth import SessionPrincipal
from docintel_api.shared.schemas.role import (
    PermissionCheckRequest,
    PermissionCheckResponse,
    RoleCreate,
    RoleOut,
    RoleUpdate,
)

logger = get_logger(__name__)

router = APIRouter(prefix="/v1/rbac", tags=["rbac"])


async def require_session(
    session_principal: Annotated[SessionPrincipal, Depends(resolve_session_principal)],
) -> SessionPrincipal:
    """Shared session resolver — accepts Bearer or HttpOnly cookie."""
    return session_principal


def require_permission(perms: list[str], perm: str) -> None:
    if perm not in perms:
        raise PermissionDenied(f"Missing permission: {perm}")


@router.get("/roles", response_model=list[RoleOut])
async def list_roles(
    user_id_org_perms: Annotated[SessionPrincipal, Depends(require_session)],
) -> list[RoleOut]:
    user_id = user_id_org_perms.user_id; org_id = user_id_org_perms.org_id; perms = list(user_id_org_perms.permissions)
    require_permission(perms, "settings.update")
    async with session_scope() as session:
        svc = RBACService(session)
        roles = await svc.list_roles()
        await session.commit()

        out: list[RoleOut] = []
        for role in roles:
            from docintel_api.modules.rbac.services import permissions_for_role

            p = await permissions_for_role(session, role.id)
            out.append(
                RoleOut(
                    id=role.id,
                    org_id=role.org_id,
                    name=role.name,
                    is_system=role.is_system,
                    description=role.description,
                    permissions=sorted(p),
                    created_at=role.created_at,
                    updated_at=role.updated_at,
                )
            )
        return out


@router.post("/roles", response_model=RoleOut, status_code=status.HTTP_201_CREATED)
async def create_role(
    payload: RoleCreate,
    user_id_org_perms: Annotated[SessionPrincipal, Depends(require_session)],
) -> RoleOut:
    user_id = user_id_org_perms.user_id; org_id = user_id_org_perms.org_id; perms = list(user_id_org_perms.permissions)
    require_permission(perms, "settings.update")
    async with session_scope() as session:
        svc = RBACService(session)
        role = await svc.get_or_create_role(
            name=payload.name,
            is_system=False,
            description=payload.description,
        )
        for perm in payload.permissions:
            await svc.add_permission(role, perm)
        await session.commit()
        from docintel_api.modules.rbac.services import permissions_for_role

        p = await permissions_for_role(session, role.id)
        return RoleOut(
            id=role.id,
            org_id=role.org_id,
            name=role.name,
            is_system=role.is_system,
            description=role.description,
            permissions=sorted(p),
            created_at=role.created_at,
            updated_at=role.updated_at,
        )


@router.patch("/roles/{role_id}", response_model=RoleOut)
async def update_role(
    role_id: uuid.UUID,
    payload: RoleUpdate,
    user_id_org_perms: Annotated[SessionPrincipal, Depends(require_session)],
) -> RoleOut:
    user_id = user_id_org_perms.user_id; org_id = user_id_org_perms.org_id; perms = list(user_id_org_perms.permissions)
    require_permission(perms, "settings.update")
    async with session_scope() as session:
        svc = RBACService(session)
        from sqlalchemy import update as _update
        from docintel_api.modules.rbac.models import Role

        values: dict = {}
        if payload.name is not None:
            values["name"] = payload.name
        if payload.description is not None:
            values["description"] = payload.description
        if values:
            await session.execute(
                _update(Role).where(Role.id == role_id).values(**values)
            )
        if payload.permissions is not None:
            from docintel_api.modules.rbac.models import RolePermission

            await session.execute(
                RolePermission.__table__.delete().where(
                    RolePermission.role_id == role_id
                )
            )
            role = await session.get(Role, role_id)
            if role is None:
                raise NotFound(f"Role {role_id} not found")
            for perm in payload.permissions:
                await svc.add_permission(role, perm)
        await session.commit()

        role = await session.get(Role, role_id)
        if role is None:
            raise NotFound(f"Role {role_id} not found")
        from docintel_api.modules.rbac.services import permissions_for_role

        p = await permissions_for_role(session, role.id)
        return RoleOut(
            id=role.id,
            org_id=role.org_id,
            name=role.name,
            is_system=role.is_system,
            description=role.description,
            permissions=sorted(p),
            created_at=role.created_at,
            updated_at=role.updated_at,
        )


@router.delete("/roles/{role_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_role(
    role_id: uuid.UUID,
    user_id_org_perms: Annotated[SessionPrincipal, Depends(require_session)],
):
    user_id = user_id_org_perms.user_id; org_id = user_id_org_perms.org_id; perms = list(user_id_org_perms.permissions)
    require_permission(perms, "settings.update")
    async with session_scope() as session:
        svc = RBACService(session)
        await svc.delete_role(role_id)
        await session.commit()
    return None


@router.post("/permissions/check", response_model=PermissionCheckResponse)
async def check_permission(
    payload: PermissionCheckRequest,
    user_id_org_perms: Annotated[SessionPrincipal, Depends(require_session)],
) -> PermissionCheckResponse:
    user_id = user_id_org_perms.user_id; org_id = user_id_org_perms.org_id; perms = list(user_id_org_perms.permissions)
    async with session_scope() as session:
        svc = RBACService(session)
        allowed, reason = await svc.decide(
            user_id=payload.user_id,
            action=payload.permission,
            resource_type="generic",
        )
        await session.commit()
    return PermissionCheckResponse(allowed=allowed, reason=reason)
