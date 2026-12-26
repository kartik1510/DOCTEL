"""Admin bootstrap — env-var driven first admin + idempotent role seeding.

The /v1/admin/* operator console (Sprint 16) already gates every endpoint
behind ``admin.read`` and the area-specific ``admin.<area>.<verb>`` strings,
but nothing seeds an ``admin`` role or grants those strings anywhere in the
code. Without this module, the admin sidebar link in the SPA never appears
for any user because ``user.permissions.includes("admin.read")`` is always
false.

What this module does on every API startup (idempotently):

1. Reads ``APP_ADMIN_BOOTSTRAP_EMAIL`` (and optional
   ``APP_ADMIN_BOOTSTRAP_PASSWORD``) from the environment.
2. If set and a user with that email exists, does nothing further.
3. If the user does not exist and a password is provided, creates the user
   with the given password (argon2id-hashed via the same path as
   /v1/auth/signup), and provisions a default org + Owner membership — same
   as a normal signup. The password is required to avoid leaving the
   account passwordless (which would later reject /v1/auth/login).
4. For every org the bootstrap user belongs to, ensures an ``admin`` role
   exists with the full set of ``admin.*`` permissions listed below, and
   that the user has an active membership in that role.

If ``APP_ADMIN_BOOTSTRAP_EMAIL`` is unset, this module is a no-op (safe
default — never create an admin unless explicitly asked).

The bootstrap is also self-healing: if you re-run the API after deleting
the admin role or revoking the user's admin membership, the next boot
will re-grant them.
"""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime
from typing import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.kernel.audit import emit as audit_emit
from docintel_api.kernel.db.tenant import (
    TenantContext,
    tenant_context_async,
)
from docintel_api.kernel.errors import AlreadyExists
from docintel_api.kernel.log import get_logger
from docintel_api.modules.identity.models import User, UserIdentity
from docintel_api.modules.identity.services import (
    MIN_PASSWORD_LENGTH,
    UserService,
    hash_password,
)
from docintel_api.modules.orgs.models import Organization, UserMembership
from docintel_api.modules.orgs.services import OrganizationService
from docintel_api.modules.rbac.models import Role, RolePermission
from docintel_api.modules.rbac.services import RBACService

logger = get_logger(__name__)


# ----- The single source of truth for "what can an admin do" ------------
#
# This list MUST stay in sync with the permission strings referenced from
# ``apps/api/src/docintel_api/modules/admin/routes.py``. If you add a new
# admin endpoint that requires ``admin.<x>.<y>``, add it here too, or the
# seeded admin role will not include it.

ADMIN_PERMISSIONS: tuple[str, ...] = (
    "admin.read",
    # Dashboard
    "admin.dashboard.read",
    "admin.dashboard.org",
    # API keys
    "admin.api_keys.create",
    "admin.api_keys.read",
    "admin.api_keys.delete",
    # Feature flags
    "admin.feature_flags.create",
    "admin.feature_flags.read",
    "admin.feature_flags.update",
    # Quotas
    "admin.quotas.create",
    "admin.quotas.read",
    "admin.quotas.update",
    # Analytics + cost
    "admin.analytics.read",
    "admin.analytics.write",
    # Alerts
    "admin.alerts.create",
    "admin.alerts.read",
    "admin.alerts.update",
    # Health
    "admin.health.read",
    # Audit / member management on top of admin (admin grants the role,
    # which requires at least settings.update on the org side)
    "settings.update",
    "audit.read",
    "member.read",
    "member.role.change",
)


def is_admin_bootstrap_configured() -> bool:
    """Return True if the bootstrap env vars are set.

    Used by main.py to decide whether to run the bootstrap on startup.
    """
    return bool(os.getenv("APP_ADMIN_BOOTSTRAP_EMAIL"))


async def ensure_admin_role_for_org(session: AsyncSession, org_id: uuid.UUID) -> Role:
    """Idempotently create the ``admin`` role for an org and grant it the
    full set of ``admin.*`` permissions.

    Returns the existing or newly-created ``Role``.
    """
    async with tenant_context_async(
        TenantContext(org_id=org_id, actor_type="system")
    ):
        rbac = RBACService(session)
        role = await rbac.get_or_create_role(
            name="admin",
            is_system=False,
            description="Operator role for the /v1/admin/* console.",
        )
        # Grant every admin permission, skipping ones already granted.
        existing = await session.execute(
            select(RolePermission.permission).where(
                RolePermission.role_id == role.id,
            )
        )
        already = {row[0] for row in existing.all()}
        for perm in ADMIN_PERMISSIONS:
            if perm in already:
                continue
            try:
                await rbac.add_permission(role, perm)
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "admin_role_perm_grant_failed",
                    permission=perm,
                    error=str(exc),
                )
        await session.flush()
        return role


async def ensure_admin_membership(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    org_id: uuid.UUID,
    actor_id: uuid.UUID | None = None,
) -> bool:
    """Ensure the user has an active ``admin`` membership in ``org_id``.

    The ``user_memberships`` table has a UNIQUE(org_id, user_id) constraint
    with no status filter, so the same user cannot have an active + an
    inactive row for the same org at the same time. To "switch" roles
    we update the existing row in place: pick the active row if one
    exists, otherwise the most-recent inactive one, and point its
    ``role_id`` at the admin role.

    Returns True if the role pointer was changed; False if the user was
    already an active admin.
    """
    async with tenant_context_async(
        TenantContext(org_id=org_id, user_id=user_id, actor_type="system")
    ):
        role = await ensure_admin_role_for_org(session, org_id)

        stmt = select(UserMembership).where(
            UserMembership.user_id == user_id,
            UserMembership.org_id == org_id,
        )
        result = await session.execute(stmt)
        existing = list(result.scalars().all())

        # Already an active admin? Nothing to do.
        for m in existing:
            if m.status == "active" and m.role_id == role.id:
                return False

        # Pick the row to mutate:
        # - if any active row exists, mutate that one in place (set role to admin)
        # - else mutate the most-recently-updated inactive row (revive it as admin)
        target: UserMembership | None = None
        for m in existing:
            if m.status == "active":
                target = m
                break
        if target is None and existing:
            target = max(existing, key=lambda m: m.updated_at or m.created_at)

        now = datetime.now(UTC)
        previous_active_role_ids = [str(m.role_id) for m in existing if m.status == "active"]

        if target is None:
            # No row exists at all (shouldn't happen — caller guarantees a
            # membership exists). Create one fresh.
            new_membership = UserMembership(
                id=uuid.uuid7(),
                org_id=org_id,
                user_id=user_id,
                role_id=role.id,
                status="active",
                invited_by=actor_id,
                accepted_at=now,
            )
            session.add(new_membership)
            await session.flush()
            target = new_membership
        else:
            # Mutate in place.
            target.role_id = role.id
            target.status = "active"
            target.updated_at = now
            if target.accepted_at is None:
                target.accepted_at = now
            if actor_id is not None and target.invited_by is None:
                target.invited_by = actor_id
            await session.flush()

        await audit_emit(
            action="admin.role.grant",
            actor_id=actor_id,
            actor_type="system" if actor_id is None else "user",
            resource_type="membership",
            resource_id=target.id,
            detail={
                "user_id": str(user_id),
                "org_id": str(org_id),
                "role_id": str(role.id),
                "role_name": "admin",
                "previous_active_role_ids": previous_active_role_ids,
            },
        )
        return True


async def _get_or_create_owner_role(session: AsyncSession, org_id: uuid.UUID) -> Role:
    """Ensure the per-org ``owner`` role exists (used as a fallback)."""
    async with tenant_context_async(
        TenantContext(org_id=org_id, actor_type="system")
    ):
        rbac = RBACService(session)
        owner = await rbac.get_or_create_role(
            name="owner",
            is_system=False,
            description="Org owner (created by admin bootstrap fallback).",
        )
        await session.flush()
        return owner


async def run_admin_bootstrap(session: AsyncSession) -> dict[str, object]:
    """Run the admin bootstrap if the env vars are set.

    Returns a summary dict (safe to log, no secrets).
    Returns ``{"configured": False}`` when the env vars are unset.
    """
    email = os.getenv("APP_ADMIN_BOOTSTRAP_EMAIL")
    if not email:
        return {"configured": False}

    email = email.lower().strip()
    password = os.getenv("APP_ADMIN_BOOTSTRAP_PASSWORD")

    summary: dict[str, object] = {
        "configured": True,
        "email": email,
        "password_set": bool(password),
        "user_created": False,
        "orgs_ensured": 0,
        "memberships_granted": 0,
    }

    # ----- 1. Find or create the user -------------------------------------
    user_service = UserService(session)
    user = await user_service.find_user_by_email(email)

    if user is None:
        if not password:
            logger.warning(
                "admin_bootstrap_skipped_no_password",
                email=email,
                reason="user does not exist and APP_ADMIN_BOOTSTRAP_PASSWORD is unset; refusing to create a passwordless admin",
            )
            summary["skipped_reason"] = "no_password_for_new_user"
            return summary

        if len(password) < MIN_PASSWORD_LENGTH:
            logger.warning(
                "admin_bootstrap_password_too_short",
                email=email,
                min_length=MIN_PASSWORD_LENGTH,
            )
            summary["skipped_reason"] = "password_too_short"
            return summary

        # Create the user with no org yet — we will provision an org for
        # them next, then attach the admin role.
        user, _identity = await user_service.upsert_user(
            email=email,
            name=os.getenv("APP_ADMIN_BOOTSTRAP_NAME") or email.split("@")[0],
            provider="password",
        )
        user.password_hash = hash_password(password)
        await session.flush()
        summary["user_created"] = True
        logger.info("admin_bootstrap_user_created", user_id=str(user.id), email=email)
    else:
        # Self-heal: if the user exists from a prior failed bootstrap
        # attempt that never committed a password hash, set it now.
        if not user.password_hash:
            if not password:
                logger.warning(
                    "admin_bootstrap_password_missing_for_existing_user",
                    email=email,
                    reason="user exists but password_hash is NULL and APP_ADMIN_BOOTSTRAP_PASSWORD is unset",
                )
                summary["skipped_reason"] = "no_password_for_existing_user"
                return summary
            user.password_hash = hash_password(password)
            await session.flush()
            logger.info(
                "admin_bootstrap_password_patched",
                user_id=str(user.id),
                email=email,
            )

    # ----- 2. Ensure the user has at least one org with an Owner
    #         membership. If they don't, create a default org.
    stmt = select(UserMembership).where(
        UserMembership.user_id == user.id,
        UserMembership.status == "active",
    )
    result = await session.execute(stmt)
    memberships = list(result.scalars().all())

    if not memberships:
        # Create a default org for this user. We bypass the tenant context
        # for org creation itself.
        org_service = OrganizationService(session, actor_id=user.id)
        org_name = os.getenv("APP_ADMIN_BOOTSTRAP_ORG_NAME") or (
            (os.getenv("APP_ADMIN_BOOTSTRAP_NAME") or email.split("@")[0]) + "'s Org"
        )
        org = await org_service.create_organization(
            name=org_name,
            slug=_slugify_org(email),
            owner_user_id=user.id,
        )
        # Install the owner role + perms + workspace + membership in this
        # same transaction, same as signup_or_login does.
        async with tenant_context_async(
            TenantContext(org_id=org.id, user_id=user.id, actor_type="user")
        ):
            rbac = RBACService(session)
            owner_role = await rbac.get_or_create_role(
                name="owner",
                is_system=False,
                description="Org owner (seeded by admin bootstrap).",
            )
            for perm in (
                "org.read", "org.update", "org.delete",
                "workspace.create", "workspace.read", "workspace.update", "workspace.delete",
                "document.read", "document.create", "document.update", "document.delete",
                "document.version.create", "document.status.read",
                "chat.create", "chat.read", "chat.update", "chat.delete",
                "mcp.connect", "mcp.disconnect", "mcp.read",
                "member.invite", "member.read", "member.role.change",
                "settings.update", "audit.read",
            ):
                try:
                    await rbac.add_permission(owner_role, perm)
                except AlreadyExists:
                    pass
            workspace = await org_service.create_workspace(name="Default", slug="default")
            owner_membership = UserMembership(
                id=uuid.uuid7(),
                org_id=org.id,
                user_id=user.id,
                role_id=owner_role.id,
                status="active",
                invited_by=None,
                accepted_at=datetime.now(UTC),
            )
            session.add(owner_membership)
            await session.flush()
            summary["orgs_ensured"] = int(summary["orgs_ensured"]) + 1

    # ----- 3. Grant the admin role in every org the user belongs to ------
    stmt = select(UserMembership.org_id).where(
        UserMembership.user_id == user.id,
        UserMembership.status == "active",
        UserMembership.org_id.is_not(None),
    ).distinct()
    result = await session.execute(stmt)
    org_ids = [row[0] for row in result.all() if row[0] is not None]

    for org_id in org_ids:
        granted = await ensure_admin_membership(
            session,
            user_id=user.id,
            org_id=org_id,
            actor_id=None,  # system-initiated
        )
        if granted:
            summary["memberships_granted"] = int(summary["memberships_granted"]) + 1

    logger.info(
        "admin_bootstrap_done",
        user_id=str(user.id),
        orgs=len(org_ids),
        memberships_granted=summary["memberships_granted"],
    )
    return summary


def _slugify_org(seed: str) -> str:
    import re as _re
    import secrets as _secrets

    base = seed.split("@")[0].lower()
    base = _re.sub(r"[^a-z0-9]+", "-", base).strip("-")
    if not base:
        base = "org"
    suffix = _secrets.token_hex(3)
    return f"{base}-{suffix}"[:64]


__all__ = [
    "ADMIN_PERMISSIONS",
    "ensure_admin_membership",
    "ensure_admin_role_for_org",
    "is_admin_bootstrap_configured",
    "run_admin_bootstrap",
]
