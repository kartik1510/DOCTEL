"""Organization service — CRUD + workspace + folder + membership + invitation.

Implements Phase 7 §2.2-2.3 endpoints. All operations run inside a tenant
context and write audit events.

Per MTS §3.3 + §3.5 — every state-changing operation:
1. Sets the tenant GUC (via TenantContext).
2. Performs the DB write.
3. Emits an audit event with hash-chain continuation.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Optional

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.kernel.audit import emit as audit_emit
from docintel_api.kernel.errors import (
    AlreadyExists,
    Conflict,
    LastOwnerCannotLeave,
    NotFound,
    PermissionDenied,
    Unauthenticated,
)
from docintel_api.kernel.log import get_logger
from docintel_api.modules.audit.models import AuditLog
from docintel_api.modules.orgs.models import (
    Folder,
    Organization,
    UserInvitation,
    UserMembership,
    Workspace,
)
from docintel_api.modules.identity.models import User

logger = get_logger(__name__)

SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$")
INVITATION_TTL = timedelta(days=7)


def validate_slug(value: str) -> str:
    """Validate org/workspace slug."""
    if not SLUG_RE.match(value):
        raise ValueError(f"Invalid slug: {value!r}")
    return value


class OrganizationService:
    """Service for Organization, Workspace, Folder operations."""

    def __init__(self, session: AsyncSession, *, actor_id: Optional[uuid.UUID]) -> None:
        self.session = session
        self.actor_id = actor_id

    # ------------------------------------------------------------------
    # Organizations
    # ------------------------------------------------------------------

    async def create_organization(
        self,
        *,
        name: str,
        slug: str,
        region: str = "us-east-1",
        owner_user_id: Optional[uuid.UUID] = None,
    ) -> Organization:
        """Create an organization.

        Note: organizations itself has no org_id (it IS the org), so this
        operation happens *outside* a tenant context. Caller is responsible
        for installing a TenantContext after creation if it intends to write
        to other tables.

        If `owner_user_id` is provided, the caller must have already
        inserted the user and added them as Owner membership AFTER this call.
        """
        validate_slug(slug)
        org = Organization(
            id=uuid.uuid7(),
            name=name,
            slug=slug,
            region=region,
            plan="free",
            status="active",
            settings={},
        )
        self.session.add(org)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise AlreadyExists(
                f"Organization with slug {slug!r} already exists",
                detail=f"slug={slug}",
            ) from exc

        # Audit is logged at the org level (org_id = new org).
        # We have to install a tenant context temporarily for the audit emit.
        # Pass the request session so the audit row shares the transaction
        # with the org/membership that were just created — the FK to ``users``
        # is satisfied because the user is already in the same transaction.
        from docintel_api.kernel.db.tenant import TenantContext, tenant_context_async

        async with tenant_context_async(
            TenantContext(
                org_id=org.id,
                user_id=owner_user_id,
                actor_type="user" if owner_user_id else "system",
            )
        ):
            await audit_emit(
                action="organization.create",
                actor_id=owner_user_id,
                actor_type="user" if owner_user_id else "system",
                resource_type="organization",
                resource_id=org.id,
                detail={"name": name, "slug": slug, "region": region},
                session=self.session,
            )

        logger.info("organization_created", org_id=str(org.id), slug=slug)
        return org

    async def get_organization(self, org_id: uuid.UUID) -> Organization:
        """Get an organization by id. Respects tenant context (RLS)."""
        org = await self.session.get(Organization, org_id)
        if org is None or org.deleted_at is not None:
            raise NotFound(f"Organization {org_id} not found")
        return org

    async def get_organization_by_slug(self, slug: str) -> Organization:
        """Get an organization by slug. Respects tenant context (RLS)."""
        stmt = select(Organization).where(
            Organization.slug == slug,
            Organization.deleted_at.is_(None),
        )
        result = await self.session.execute(stmt)
        org = result.scalar_one_or_none()
        if org is None:
            raise NotFound(f"Organization with slug {slug!r} not found")
        return org

    async def update_organization(
        self,
        org_id: uuid.UUID,
        *,
        name: Optional[str] = None,
        settings: Optional[dict[str, Any]] = None,
    ) -> Organization:
        """Update an organization's name or settings."""
        values: dict[str, Any] = {}
        if name is not None:
            values["name"] = name
        if settings is not None:
            values["settings"] = settings
        if not values:
            return await self.get_organization(org_id)

        stmt = (
            update(Organization)
            .where(Organization.id == org_id, Organization.deleted_at.is_(None))
            .values(**values)
        )
        result = await self.session.execute(stmt)
        if result.rowcount == 0:
            raise NotFound(f"Organization {org_id} not found")

        await audit_emit(
            action="organization.update",
            actor_id=self.actor_id,
            actor_type="user" if self.actor_id else "system",
            resource_type="organization",
            resource_id=org_id,
            detail={"fields": list(values.keys())},
        )

        return await self.get_organization(org_id)

    async def soft_delete_organization(self, org_id: uuid.UUID) -> None:
        """Soft-delete (set deleted_at). Hard-delete is a separate audited op."""
        org = await self.get_organization(org_id)
        if org.status == "deleted":
            return
        await self.session.execute(
            update(Organization)
            .where(Organization.id == org_id)
            .values(deleted_at=datetime.now(UTC), status="deleted")
        )
        await audit_emit(
            action="organization.soft_delete",
            actor_id=self.actor_id,
            actor_type="user" if self.actor_id else "system",
            resource_type="organization",
            resource_id=org_id,
        )

    async def hard_delete_organization(
        self,
        org_id: uuid.UUID,
        *,
        confirm_token: str,
    ) -> uuid.UUID:
        """Initiate verified hard-delete (Celery canvas in Sprint 11+).

        Sprint 1: enqueues a synthetic task and returns a handle.
        """
        if confirm_token != "CONFIRM-DELETE":
            raise PermissionDenied("Invalid confirm_token; expected 'CONFIRM-DELETE'")
        handle = uuid.uuid4()
        await audit_emit(
            action="organization.hard_delete_requested",
            actor_id=self.actor_id,
            actor_type="user" if self.actor_id else "system",
            resource_type="organization",
            resource_id=org_id,
            detail={"task_handle": str(handle), "confirm_token": confirm_token},
        )
        logger.warning("organization_hard_delete_requested", org_id=str(org_id), handle=str(handle))
        return handle

    async def suspend_organization(self, org_id: uuid.UUID) -> Organization:
        """Suspend an org (e.g. billing failure)."""
        stmt = (
            update(Organization)
            .where(Organization.id == org_id, Organization.deleted_at.is_(None))
            .values(status="suspended")
        )
        result = await self.session.execute(stmt)
        if result.rowcount == 0:
            raise NotFound(f"Organization {org_id} not found")
        await audit_emit(
            action="organization.suspend",
            actor_id=self.actor_id,
            actor_type="user" if self.actor_id else "system",
            resource_type="organization",
            resource_id=org_id,
        )
        return await self.get_organization(org_id)

    async def list_organizations_for_user(self, user_id: uuid.UUID) -> list[Organization]:
        """List orgs a user has an active membership in."""
        stmt = (
            select(Organization)
            .join(UserMembership, UserMembership.org_id == Organization.id)
            .where(
                UserMembership.user_id == user_id,
                UserMembership.status == "active",
                Organization.deleted_at.is_(None),
            )
            .order_by(Organization.created_at.desc())
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    # ------------------------------------------------------------------
    # Workspaces
    # ------------------------------------------------------------------

    async def create_workspace(
        self,
        *,
        name: str,
        slug: str,
        parent_workspace_id: Optional[uuid.UUID] = None,
    ) -> Workspace:
        """Create a workspace in the current tenant."""
        from docintel_api.kernel.db.tenant import current_tenant_id

        org_id = current_tenant_id()
        if org_id is None:
            raise RuntimeError(
                "create_workspace must be called inside a tenant context"
            )
        validate_slug(slug)
        ws = Workspace(
            id=uuid.uuid7(),
            org_id=org_id,
            name=name,
            slug=slug,
            parent_workspace_id=parent_workspace_id,
            settings={},
        )
        self.session.add(ws)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise AlreadyExists(
                f"Workspace with slug {slug!r} already exists in this org",
            ) from exc

        await audit_emit(
            action="workspace.create",
            actor_id=self.actor_id,
            actor_type="user" if self.actor_id else "system",
            resource_type="workspace",
            resource_id=ws.id,
            detail={"name": name, "slug": slug},
        )
        return ws

    async def list_workspaces(self, *, org_id: uuid.UUID) -> list[Workspace]:
        """List the workspaces belonging to `org_id`.

        `org_id` is required: an unscoped variant previously returned every
        workspace in the installation, which both leaked other tenants'
        workspace names and caused the web client (which selects
        ``workspaces[0]``) to silently adopt a foreign workspace as the
        active one.
        """
        stmt = (
            select(Workspace)
            .where(
                Workspace.org_id == org_id,
                Workspace.deleted_at.is_(None),
            )
            .order_by(Workspace.created_at)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def get_default_workspace(self, *, org_id: uuid.UUID) -> Workspace:
        """Return the org's `Default` workspace (slug='default'), or raise.

        Used by callers who need a guaranteed workspace inside the active
        org (upload presign fallback, repair migration, Drive connector).
        Callers that need to *create* one on demand should use
        :meth:`ensure_default_workspace` instead.

        Raises:
            NotFound: if the org has no `Default` workspace.
        """
        stmt = select(Workspace).where(
            Workspace.org_id == org_id,
            Workspace.slug == "default",
            Workspace.deleted_at.is_(None),
        )
        result = await self.session.execute(stmt)
        ws = result.scalar_one_or_none()
        if ws is None:
            raise NotFound(
                f"Default workspace not found for org {org_id} "
                f"(org_id={org_id})"
            )
        return ws

    async def ensure_default_workspace(
        self,
        *,
        org_id: uuid.UUID,
        actor_id: Optional[uuid.UUID] = None,
    ) -> Workspace:
        """Return the org's `Default` workspace, creating it if missing.

        Safe to call from contexts that don't have a TenantContext
        installed (e.g. cross-tenant scripts, the repair migration). The
        caller passes ``org_id`` explicitly. The caller also passes an
        ``actor_id`` for audit attribution; if absent we attribute to
        ``system``.

        Idempotent: if the workspace already exists, it is returned
        untouched.
        """
        stmt = select(Workspace).where(
            Workspace.org_id == org_id,
            Workspace.slug == "default",
            Workspace.deleted_at.is_(None),
        )
        result = await self.session.execute(stmt)
        ws = result.scalar_one_or_none()
        if ws is not None:
            return ws

        # Insert directly — bypass `create_workspace` because that method
        # requires an active TenantContext, which the repair migration
        # intentionally does not install (it operates across orgs).
        ws = Workspace(
            id=uuid.uuid7(),
            org_id=org_id,
            name="Default",
            slug="default",
            settings={},
        )
        self.session.add(ws)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            # A concurrent caller created the same workspace between our
            # SELECT and INSERT; re-fetch.
            result = await self.session.execute(stmt)
            existing = result.scalar_one_or_none()
            if existing is not None:
                return existing
            raise AlreadyExists(
                f"Default workspace already exists in org {org_id}"
            ) from exc

        await audit_emit(
            action="workspace.ensure_default",
            actor_id=actor_id,
            actor_type="user" if actor_id else "system",
            resource_type="workspace",
            resource_id=ws.id,
            detail={"org_id": str(org_id), "auto_created": True},
        )
        logger.info(
            "workspace_default_ensured",
            org_id=str(org_id),
            workspace_id=str(ws.id),
        )
        return ws

    async def assert_workspace_belongs_to_org(
        self,
        *,
        workspace_id: uuid.UUID,
        org_id: uuid.UUID,
    ) -> Workspace:
        """Verify `workspace_id` exists AND belongs to `org_id`. Returns the row.

        This is the runtime guard that defends the
        ``documents.workspace.org_id == documents.org_id`` invariant.
        Without it, callers can submit any `workspaces.id` (the FK only
        validates existence, not cross-table org ownership).

        Raises:
            NotFound: if no such workspace, or it belongs to a different
                org (deliberately not distinguishing to avoid leaking
                cross-tenant existence).

        See also: the DB-level trigger ``trg_documents_workspace_integrity``
        (migration 0020) which backstops this check at the storage layer.
        """
        stmt = select(Workspace).where(
            Workspace.id == workspace_id,
            Workspace.org_id == org_id,
            Workspace.deleted_at.is_(None),
        )
        result = await self.session.execute(stmt)
        ws = result.scalar_one_or_none()
        if ws is None:
            raise NotFound(
                f"Workspace {workspace_id} not found in org {org_id} "
                f"(workspace_id={workspace_id}; org_id={org_id})"
            )
        return ws

    # ------------------------------------------------------------------
    # Folders
    # ------------------------------------------------------------------

    async def create_folder(
        self,
        *,
        workspace_id: uuid.UUID,
        name: str,
        parent_folder_id: Optional[uuid.UUID] = None,
    ) -> Folder:
        """Create a folder. Computes `path` from parent (or empty for root)."""
        from docintel_api.kernel.db.tenant import current_tenant_id

        org_id = current_tenant_id()
        if org_id is None:
            raise RuntimeError(
                "create_folder must be called inside a tenant context"
            )
        parent_path = ""
        if parent_folder_id is not None:
            parent = await self.session.get(Folder, parent_folder_id)
            if parent is None or parent.workspace_id != workspace_id:
                raise NotFound("Parent folder not found in this workspace")
            parent_path = parent.path

        full_path = f"{parent_path}/{name}" if parent_path else f"/{name}"

        folder = Folder(
            id=uuid.uuid7(),
            org_id=org_id,
            workspace_id=workspace_id,
            parent_folder_id=parent_folder_id,
            name=name,
            path=full_path,
        )
        self.session.add(folder)
        await self.session.flush()

        await audit_emit(
            action="folder.create",
            actor_id=self.actor_id,
            actor_type="user" if self.actor_id else "system",
            resource_type="folder",
            resource_id=folder.id,
            detail={"workspace_id": str(workspace_id), "name": name},
        )
        return folder

    async def list_folders(
        self, workspace_id: uuid.UUID, *, org_id: uuid.UUID | None = None
    ) -> list[Folder]:
        """List folders in `workspace_id`.

        When `org_id` is supplied the workspace is first verified to belong to
        that organization, so a caller cannot enumerate the folder tree of an
        arbitrary workspace id.
        """
        if org_id is not None:
            owner = await self.session.execute(
                select(Workspace.id).where(
                    Workspace.id == workspace_id,
                    Workspace.org_id == org_id,
                    Workspace.deleted_at.is_(None),
                )
            )
            if owner.scalar_one_or_none() is None:
                raise NotFound(f"Workspace {workspace_id} not found")
        stmt = (
            select(Folder)
            .where(
                Folder.workspace_id == workspace_id,
                Folder.deleted_at.is_(None),
            )
            .order_by(Folder.path)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    # ------------------------------------------------------------------
    # Membership
    # ------------------------------------------------------------------

    def _resolve_org_id(self, org_id: Optional[uuid.UUID]) -> uuid.UUID:
        """Resolve the org that membership queries must be scoped to.

        Prefers the explicitly supplied ``org_id`` (routes pass the caller's
        session org). Falls back to the ambient tenant context for callers
        that run inside one. Fails closed if neither is available — an
        unscoped membership query leaks every tenant's data.
        """
        if org_id is not None:
            return org_id
        from docintel_api.kernel.db.tenant import current_tenant_id

        ambient = current_tenant_id()
        if ambient is None:
            raise RuntimeError(
                "membership operations require an org_id or a tenant context"
            )
        return ambient

    async def list_members(self, *, org_id: Optional[uuid.UUID] = None) -> list[UserMembership]:
        """List active memberships in the given org.

        Returns UserMembership rows with the ``email``, ``name``, and
        ``role_name`` attributes populated by the JOIN on ``users`` and
        ``roles`` — the UI uses these to render the members table without
        a second round-trip.
        """
        from docintel_api.modules.identity.models import User
        from docintel_api.modules.rbac.models import Role

        scoped_org_id = self._resolve_org_id(org_id)
        stmt = (
            select(UserMembership, User.email, User.name, Role.name)
            .join(User, User.id == UserMembership.user_id)
            .join(Role, Role.id == UserMembership.role_id)
            .where(
                UserMembership.org_id == scoped_org_id,
                UserMembership.status == "active",
            )
            .order_by(UserMembership.invited_at.desc())
        )
        result = await self.session.execute(stmt)
        members: list[UserMembership] = []
        for membership, email, name, role_name in result.all():
            # Attach the enriched fields so MembershipOut.model_validate
            # can read them via from_attributes=True.
            setattr(membership, "email", email)
            setattr(membership, "name", name)
            setattr(membership, "role_name", role_name)
            members.append(membership)
        return members

    async def get_member(
        self, user_id: uuid.UUID, *, org_id: Optional[uuid.UUID] = None
    ) -> UserMembership:
        scoped_org_id = self._resolve_org_id(org_id)
        stmt = select(UserMembership).where(
            UserMembership.org_id == scoped_org_id,
            UserMembership.user_id == user_id,
            UserMembership.status == "active",
        )
        result = await self.session.execute(stmt)
        member = result.scalar_one_or_none()
        if member is None:
            raise NotFound(f"Active membership for user {user_id} not found")
        return member

    async def _count_active_owners(
        self, owner_role_id: uuid.UUID, org_id: uuid.UUID
    ) -> int:
        """Count active Owners **in the given org only**."""
        stmt = select(UserMembership).where(
            UserMembership.org_id == org_id,
            UserMembership.role_id == owner_role_id,
            UserMembership.status == "active",
        )
        result = await self.session.execute(stmt)
        return len(result.scalars().all())

    async def change_role(
        self,
        user_id: uuid.UUID,
        new_role_id: uuid.UUID,
        *,
        org_id: Optional[uuid.UUID] = None,
    ) -> UserMembership:
        """Change a member's role. Rejects if it leaves the org without an Owner."""
        scoped_org_id = self._resolve_org_id(org_id)
        member = await self.get_member(user_id, org_id=scoped_org_id)
        old_role_id = member.role_id

        owner_role = await self._get_role_by_name("owner")
        if owner_role is not None and member.role_id == owner_role.id:
            if await self._count_active_owners(owner_role.id, scoped_org_id) <= 1:
                raise LastOwnerCannotLeave(
                    "Cannot demote the last Owner",
                    detail=f"user_id={user_id}",
                )

        await self.session.execute(
            update(UserMembership)
            .where(UserMembership.id == member.id)
            .values(role_id=new_role_id)
        )
        await audit_emit(
            action="member.role.change",
            actor_id=self.actor_id,
            actor_type="user" if self.actor_id else "system",
            resource_type="membership",
            resource_id=member.id,
            detail={"user_id": str(user_id), "from_role_id": str(old_role_id), "to_role_id": str(new_role_id)},
        )
        return await self.get_member(user_id, org_id=scoped_org_id)

    async def remove_member(
        self, user_id: uuid.UUID, *, org_id: Optional[uuid.UUID] = None
    ) -> None:
        """Soft-remove a member. Rejects if it leaves the org without an Owner."""
        scoped_org_id = self._resolve_org_id(org_id)
        member = await self.get_member(user_id, org_id=scoped_org_id)

        owner_role = await self._get_role_by_name("owner")
        if owner_role is not None and member.role_id == owner_role.id:
            if await self._count_active_owners(owner_role.id, scoped_org_id) <= 1:
                raise LastOwnerCannotLeave(
                    "Cannot remove the last Owner",
                    detail=f"user_id={user_id}",
                )

        await self.session.execute(
            update(UserMembership)
            .where(UserMembership.id == member.id)
            .values(status="suspended")
        )
        await audit_emit(
            action="member.remove",
            actor_id=self.actor_id,
            actor_type="user" if self.actor_id else "system",
            resource_type="membership",
            resource_id=member.id,
            detail={"user_id": str(user_id)},
        )

    async def _get_role_by_name(self, name: str):
        """Find a role by name in the current org."""
        from docintel_api.kernel.db.tenant import current_tenant_id
        from docintel_api.modules.rbac.models import Role

        org_id = current_tenant_id()
        if org_id is None:
            return None
        stmt = select(Role).where(Role.org_id == org_id, Role.name == name, Role.deleted_at.is_(None))
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    # ------------------------------------------------------------------
    # Invitations
    # ------------------------------------------------------------------

    async def create_invitation(
        self,
        *,
        email: str,
        role_id: uuid.UUID,
        invited_by: uuid.UUID,
        org_id: Optional[uuid.UUID] = None,
        workspace_ids: Optional[list[uuid.UUID]] = None,
    ) -> UserInvitation:
        """Create an invitation. Stores hashed token; sends raw token via email."""
        import hashlib
        import secrets

        scoped_org_id = self._resolve_org_id(org_id)
        raw_token = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()

        expires_at = datetime.now(UTC) + INVITATION_TTL
        inv = UserInvitation(
            id=uuid.uuid7(),
            org_id=scoped_org_id,
            email=email.lower(),
            role_id=role_id,
            workspace_ids=workspace_ids,
            token_hash=token_hash,
            invited_by=invited_by,
            expires_at=expires_at,
            status="pending",
        )
        self.session.add(inv)
        await self.session.flush()

        await audit_emit(
            action="invitation.send",
            actor_id=invited_by,
            actor_type="user",
            resource_type="invitation",
            resource_id=inv.id,
            detail={"email_hash": hashlib.sha256(email.encode("utf-8")).hexdigest()},
        )
        # We attach the raw token to the invitation so the caller can return
        # it (or use it to send the email).
        inv._raw_token = raw_token  # type: ignore[attr-defined]
        return inv

    async def list_invitations(
        self, *, status: Optional[str] = "pending", org_id: Optional[uuid.UUID] = None
    ) -> list[UserInvitation]:
        scoped_org_id = self._resolve_org_id(org_id)
        stmt = select(UserInvitation).where(UserInvitation.org_id == scoped_org_id)
        if status:
            stmt = stmt.where(UserInvitation.status == status)
        stmt = stmt.order_by(UserInvitation.created_at.desc())
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def revoke_invitation(self, invitation_id: uuid.UUID) -> None:
        inv = await self.session.get(UserInvitation, invitation_id)
        if inv is None:
            raise NotFound(f"Invitation {invitation_id} not found")
        if inv.status != "pending":
            raise Conflict(f"Invitation is {inv.status}, cannot revoke")
        await self.session.execute(
            update(UserInvitation)
            .where(UserInvitation.id == invitation_id)
            .values(revoked_at=datetime.now(UTC), status="revoked")
        )
        await audit_emit(
            action="invitation.revoke",
            actor_id=self.actor_id,
            actor_type="user" if self.actor_id else "system",
            resource_type="invitation",
            resource_id=invitation_id,
        )

    async def accept_invitation(
        self,
        *,
        raw_token: str,
        accepting_user_id: uuid.UUID,
        accepting_user_email: str,
    ) -> tuple[UserInvitation, "UserMembership"]:
        """Accept an invitation by token. Returns (invitation, new membership).

        Side effect: creates a User row if not present, and a Session.
        Caller is responsible for issuing the session token.
        """
        import hashlib

        token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
        stmt = select(UserInvitation).where(
            UserInvitation.token_hash == token_hash,
            UserInvitation.status == "pending",
        )
        result = await self.session.execute(stmt)
        inv = result.scalar_one_or_none()
        if inv is None:
            raise NotFound("Invitation not found or already used")
        if inv.expires_at < datetime.now(UTC):
            await self.session.execute(
                update(UserInvitation)
                .where(UserInvitation.id == inv.id)
                .values(status="expired")
            )
            raise Conflict("Invitation expired")

        # Ensure user exists.
        existing = await self.session.get(User, accepting_user_id)
        if existing is None:
            existing = User(
                id=accepting_user_id,
                email=accepting_user_email.lower(),
                status="active",
            )
            self.session.add(existing)
            await self.session.flush()

        # Create membership.
        member = UserMembership(
            id=uuid.uuid7(),
            user_id=accepting_user_id,
            role_id=inv.role_id,
            workspace_ids=inv.workspace_ids,
            status="active",
            invited_by=inv.invited_by,
            accepted_at=datetime.now(UTC),
        )
        self.session.add(member)
        await self.session.flush()

        # Mark invitation accepted.
        await self.session.execute(
            update(UserInvitation)
            .where(UserInvitation.id == inv.id)
            .values(accepted_at=datetime.now(UTC), status="accepted")
        )

        await audit_emit(
            action="invitation.accept",
            actor_id=accepting_user_id,
            actor_type="user",
            resource_type="invitation",
            resource_id=inv.id,
            detail={"membership_id": str(member.id)},
        )
        return inv, member


def require_actor(actor_id: Optional[uuid.UUID]) -> uuid.UUID:
    """Helper that enforces a real actor; raises Unauthenticated if missing."""
    if actor_id is None:
        raise Unauthenticated("Missing actor context")
    return actor_id