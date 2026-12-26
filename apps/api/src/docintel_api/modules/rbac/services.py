"""RBAC service — roles, permissions, decisioning.

Implements Phase 7 §2.3 endpoints + MTS §3.4 (decision semantics).
"""

from __future__ import annotations

import uuid
from typing import Iterable

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.kernel.db.tenant import current_tenant_id
from docintel_api.kernel.errors import (
    AlreadyExists,
    Conflict,
    NotFound,
    PermissionDenied,
)
from docintel_api.kernel.log import get_logger
from docintel_api.modules.rbac.models import (
    PolicyDecision,
    ResourceShare,
    Role,
    RolePermission,
)

logger = get_logger(__name__)


class RBACService:
    """CRUD for roles + permissions + decisioning."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ------------------------------------------------------------------
    # Roles
    # ------------------------------------------------------------------

    async def get_or_create_role(
        self,
        *,
        name: str,
        is_system: bool,
        description: str | None = None,
    ) -> Role:
        """Find a role by name (per-org or system-wide).

        If `is_system=True`, looks up a system-wide role (org_id NULL).
        Otherwise, looks up the role in the current tenant.
        """
        org_id = current_tenant_id() if not is_system else None
        stmt = select(Role).where(
            Role.name == name,
            Role.deleted_at.is_(None),
        )
        if is_system:
            stmt = stmt.where(Role.org_id.is_(None))
        else:
            stmt = stmt.where(Role.org_id == org_id)
        result = await self.session.execute(stmt)
        role = result.scalar_one_or_none()
        if role is not None:
            return role
        role = Role(
            id=uuid.uuid7(),
            org_id=org_id,
            name=name,
            is_system=is_system,
            description=description,
        )
        self.session.add(role)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise AlreadyExists(
                f"Role {name!r} already exists",
                detail=f"is_system={is_system}",
            ) from exc
        return role

    async def list_roles(self) -> list[Role]:
        org_id = current_tenant_id()
        stmt = select(Role).where(Role.deleted_at.is_(None))
        if org_id is not None:
            # Per-org + system roles visible in this tenant.
            from sqlalchemy import or_

            stmt = stmt.where(or_(Role.org_id == org_id, Role.org_id.is_(None)))
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def delete_role(self, role_id: uuid.UUID) -> None:
        role = await self.session.get(Role, role_id)
        if role is None or role.deleted_at is not None:
            raise NotFound(f"Role {role_id} not found")
        role.deleted_at = role.updated_at  # soft delete
        # Cascade by clearing permissions.
        await self.session.execute(
            delete(RolePermission).where(RolePermission.role_id == role_id)
        )

    # ------------------------------------------------------------------
    # Permissions
    # ------------------------------------------------------------------

    async def add_permission(self, role: Role, permission: str) -> RolePermission:
        # Check existing.
        stmt = select(RolePermission).where(
            RolePermission.role_id == role.id,
            RolePermission.permission == permission,
        )
        result = await self.session.execute(stmt)
        existing = result.scalar_one_or_none()
        if existing is not None:
            return existing
        # role_permissions.org_id is NOT NULL — for system roles (org_id NULL)
        # we fall back to the current tenant. This is set up to make seed-time
        # role wiring work; per-row denormalization happens later.
        perm_org_id = role.org_id
        if perm_org_id is None:
            from docintel_api.kernel.db.tenant import current_tenant_id

            perm_org_id = current_tenant_id()
        if perm_org_id is None:
            raise RuntimeError(
                "Cannot grant permission to system role outside a tenant context"
            )
        rp = RolePermission(
            id=uuid.uuid7(),
            org_id=perm_org_id,
            role_id=role.id,
            permission=permission,
            effect="allow",
        )
        self.session.add(rp)
        await self.session.flush()
        return rp

    async def remove_permission(self, role_id: uuid.UUID, permission: str) -> None:
        await self.session.execute(
            delete(RolePermission).where(
                RolePermission.role_id == role_id,
                RolePermission.permission == permission,
            )
        )

    # ------------------------------------------------------------------
    # Decisioning
    # ------------------------------------------------------------------

    async def permissions_for_role(self, role_id: uuid.UUID) -> set[str]:
        stmt = select(RolePermission.permission).where(
            RolePermission.role_id == role_id,
            RolePermission.effect == "allow",
        )
        result = await self.session.execute(stmt)
        return {row[0] for row in result.all()}

    async def decide(
        self,
        *,
        user_id: uuid.UUID,
        action: str,
        resource_type: str,
        resource_id: uuid.UUID | None = None,
    ) -> tuple[bool, str]:
        """Decide whether the user is allowed to perform the action.

        Returns (allowed, reason).

        Implementation (Phase 1):
        1. Find user's active memberships in the current tenant.
        2. Look up role permissions.
        3. Check resource_shares (per-resource ACL) when resource_id is provided.
        4. Apply decision precedence: explicit deny > explicit allow > default deny.

        Sprint 1 simplification: role permissions only. Resource ACL and
        ABAC land in Sprint 2+.
        """
        from docintel_api.kernel.db.tenant import current_tenant_id
        from docintel_api.modules.orgs.models import UserMembership

        org_id = current_tenant_id()
        if org_id is None:
            return False, "no_tenant"

        # Active memberships.
        stmt = select(UserMembership).where(
            UserMembership.user_id == user_id,
            UserMembership.org_id == org_id,
            UserMembership.status == "active",
        )
        result = await self.session.execute(stmt)
        memberships = list(result.scalars().all())
        if not memberships:
            await self._record_decision(
                user_id=user_id,
                action=action,
                resource_type=resource_type,
                resource_id=resource_id,
                allowed=False,
                reason="no_membership",
            )
            return False, "no_membership"

        # Aggregate permissions across all memberships.
        all_perms: set[str] = set()
        denied_perms: set[str] = set()
        for m in memberships:
            perms = await self.permissions_for_role(m.role_id)
            for p in perms:
                # Permission rows have effect=allow|deny; we don't model deny
                # at the role level in Sprint 1 (always allow), so just add.
                all_perms.update(perms)

        # Resource-level allow check (if a resource_id is provided and a
        # share exists granting access to this principal).
        if resource_id is not None:
            stmt = select(ResourceShare).where(
                ResourceShare.resource_type == resource_type,
                ResourceShare.resource_id == resource_id,
                ResourceShare.principal_type == "user",
                ResourceShare.principal_id == user_id,
                ResourceShare.effect == "allow",
                ResourceShare.revoked_at.is_(None),
            )
            result = await self.session.execute(stmt)
            shares = list(result.scalars().all())
            # If explicit allow via share exists, grant at least `read`.
            for share in shares:
                all_perms.add(f"{resource_type}.{share.access}")

        allowed = action in all_perms or any(p == "*" for p in all_perms)
        reason = "role_or_share_allow" if allowed else "default_deny"
        await self._record_decision(
            user_id=user_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            allowed=allowed,
            reason=reason,
        )
        return allowed, reason

    async def _record_decision(
        self,
        *,
        user_id: uuid.UUID,
        action: str,
        resource_type: str,
        resource_id: uuid.UUID | None,
        allowed: bool,
        reason: str,
    ) -> None:
        org_id = current_tenant_id()
        if org_id is None:
            return
        decision = PolicyDecision(
            id=uuid.uuid7(),
            org_id=org_id,
            user_id=user_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            decision="allow" if allowed else "deny",
            reason=reason,
        )
        self.session.add(decision)


# Module-level helpers for service-internal usage.

async def permissions_for_role(session: AsyncSession, role_id: uuid.UUID) -> set[str]:
    svc = RBACService(session)
    return await svc.permissions_for_role(role_id)


async def check_permission(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    action: str,
    resource_type: str,
    resource_id: uuid.UUID | None = None,
) -> bool:
    svc = RBACService(session)
    allowed, _ = await svc.decide(
        user_id=user_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
    )
    return allowed


__all__ = [
    "RBACService",
    "check_permission",
    "permissions_for_role",
]