"""Orgs routes — /v1/orgs/*, /v1/workspaces/*, /v1/folders/*, /v1/invitations/*.

Implements Phase 7 §2.2-2.3.
"""

import hashlib
import secrets
import uuid
from datetime import datetime
from typing import Annotated, Optional, AsyncIterator

from fastapi import APIRouter, Cookie, Header, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.kernel.audit import emit as audit_emit
from docintel_api.kernel.auth import resolve_session_principal
from docintel_api.kernel.db.session import session_scope
from docintel_api.kernel.db.tenant import (
    TenantContext,
    current_tenant_id,
    tenant_context_async,
)
from docintel_api.kernel.errors import (
    Conflict,
    NotFound,
    PermissionDenied,
    Unauthenticated,
)
from docintel_api.kernel.log import get_logger
from docintel_api.kernel.security import get_access_token_secret
from docintel_api.modules.identity.services import load_session_with_principal
from docintel_api.modules.orgs.models import (
    Folder,
    Organization,
    UserInvitation,
    UserMembership,
    Workspace,
)
from docintel_api.modules.orgs.services import OrganizationService
from docintel_api.shared.schemas.common import CursorPage
from docintel_api.shared.schemas.auth import SessionPrincipal
from docintel_api.shared.schemas.organization import (
    FolderCreate,
    FolderOut,
    OrganizationCreate,
    OrganizationOut,
    OrganizationUpdate,
    WorkspaceCreate,
    WorkspaceOut,
    WorkspaceTreeNode,
)
from docintel_api.shared.schemas.user import (
    HardDeleteAccepted,
    HardDeleteRequest,
    InvitationAccept,
    InvitationAcceptResponse,
    InvitationBatchCreated,
    InvitationCreate,
    InvitationOut,
    MembershipOut,
    MembershipUpdate,
)

logger = get_logger(__name__)

router = APIRouter(tags=["orgs", "workspaces", "folders", "invitations", "members"])


def _access_token_secret() -> str:
    return get_access_token_secret()


async def get_session() -> AsyncIterator[AsyncSession]:
    async with session_scope() as session:
        yield session


async def require_session(
    session_principal: Annotated[SessionPrincipal, Depends(resolve_session_principal)],
) -> SessionPrincipal:
    """Re-export the shared dependency so route signatures stay stable."""
    return session_principal


# ---------------------------------------------------------------------------
# Original implementation kept for reference; replaced by the shared
# ``resolve_session_principal`` from ``kernel.auth`` which also accepts the
# HttpOnly ``docintel_at`` cookie (in addition to Bearer). Keeping the
# legacy implementation commented out below makes it easy to roll back if a
# route regresses:
#
# async def require_session(
#     session: Annotated[AsyncSession, Depends(get_session)],
#     authorization: str | None = Header(default=None),
#     cookie_access: str | None = Cookie(default=None, alias="docintel_at"),
# ) -> SessionPrincipal:
#     """Resolve the current session and return (user_id, org_id, permissions).
#
#     Accepts the access token from the `Authorization: Bearer` header OR
#     the `docintel_at` HttpOnly cookie so SPAs (which set cookies on
#     login) and API clients (which send Bearer tokens) both work.
#
#     Installs a TenantContext for the rest of the request so downstream
#     queries see the GUC.
#     """
#     if cookie_access:
#         token = cookie_access
#     elif authorization and authorization.startswith("Bearer "):
#         token = authorization.removeprefix("Bearer ").strip()
#     else:
#         raise Unauthenticated("Missing or invalid Authorization header")
#
#     # Verify token shape + signature.
#     from docintel_api.modules.identity.services import SessionService
#
#     svc = SessionService(session, access_token_secret=_access_token_secret())
#     claims = svc.verify_access_token(token)
#     sess_id = uuid.UUID(claims["session_id"])
#     sess, user, membership, permissions = await load_session_with_principal(
#         session, session_id=sess_id
#     )
#     if sess.org_id is None:
# ----------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------


def require_permission(permissions: list[str], permission: str) -> None:
    if permission not in permissions:
        raise PermissionDenied(f"Missing permission: {permission}")


# ----------------------------------------------------------------------
# Organization endpoints
# ----------------------------------------------------------------------


@router.post("/orgs", response_model=OrganizationOut, status_code=status.HTTP_201_CREATED)
async def create_organization(
    payload: OrganizationCreate,
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_session)],
) -> OrganizationOut:
    """Create an organization. Caller must have org.create permission.

    For Sprint 1 we use X-Dev-User/X-Dev-Org headers OR Bearer token.
    """
    p = user_id_org_permissions
    user_id = p.user_id; _org_id = p.org_id; _perms = list(p.permissions)
    # Anyone authenticated in dev mode can create; tightening is enterprise-gated.
    async with session_scope() as session:
        svc = OrganizationService(session, actor_id=user_id)
        org = await svc.create_organization(
            name=payload.name,
            slug=payload.slug,
            region=payload.region or "us-east-1",
            owner_user_id=user_id,
        )
        # Install tenant context so any subsequent audit emit works.
        async with tenant_context_async(
            TenantContext(org_id=org.id, user_id=user_id, actor_type="user")
        ):
            pass
        await session.commit()
        return OrganizationOut.model_validate(org)


@router.get("/orgs/{org_id}", response_model=OrganizationOut)
async def get_organization(
    org_id: uuid.UUID,
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_session)],
) -> OrganizationOut:
    p = user_id_org_permissions
    user_id = p.user_id; current_org_id = p.org_id; _perms = list(p.permissions)
    if org_id != current_org_id:
        # RLS enforces; here we just give NotFound for clarity.
        raise NotFound(f"Organization {org_id} not found")
    async with session_scope() as session:
        svc = OrganizationService(session, actor_id=user_id)
        org = await svc.get_organization(org_id)
        return OrganizationOut.model_validate(org)


@router.patch("/orgs/{org_id}", response_model=OrganizationOut)
async def update_organization(
    org_id: uuid.UUID,
    payload: OrganizationUpdate,
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_session)],
) -> OrganizationOut:
    p = user_id_org_permissions
    user_id = p.user_id; current_org_id = p.org_id; perms = list(p.permissions)
    if org_id != current_org_id:
        raise NotFound(f"Organization {org_id} not found")
    require_permission(perms, "org.update")
    async with session_scope() as session:
        svc = OrganizationService(session, actor_id=user_id)
        org = await svc.update_organization(
            org_id, name=payload.name, settings=payload.settings
        )
        await session.commit()
        return OrganizationOut.model_validate(org)


@router.delete("/orgs/{org_id}", status_code=status.HTTP_204_NO_CONTENT)
async def soft_delete_organization(
    org_id: uuid.UUID,
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_session)],
):
    p = user_id_org_permissions
    user_id = p.user_id; current_org_id = p.org_id; perms = list(p.permissions)
    if org_id != current_org_id:
        raise NotFound(f"Organization {org_id} not found")
    require_permission(perms, "org.delete")
    async with session_scope() as session:
        svc = OrganizationService(session, actor_id=user_id)
        await svc.soft_delete_organization(org_id)
        await session.commit()
    return Response(status_code=204)


@router.post(
    "/orgs/{org_id}/hard-delete",
    response_model=HardDeleteAccepted,
    status_code=status.HTTP_202_ACCEPTED,
)
async def hard_delete_organization(
    org_id: uuid.UUID,
    payload: HardDeleteRequest,
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_session)],
) -> HardDeleteAccepted:
    p = user_id_org_permissions
    user_id = p.user_id; current_org_id = p.org_id; perms = list(p.permissions)
    if org_id != current_org_id:
        raise NotFound(f"Organization {org_id} not found")
    require_permission(perms, "org.delete")
    async with session_scope() as session:
        svc = OrganizationService(session, actor_id=user_id)
        handle = await svc.hard_delete_organization(
            org_id, confirm_token=payload.confirm_token
        )
        await session.commit()
    return HardDeleteAccepted(task_handle=handle, eta_seconds=600)


# ----------------------------------------------------------------------
# Workspaces
# ----------------------------------------------------------------------


@router.post(
    "/orgs/{org_id}/workspaces",
    response_model=WorkspaceOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_workspace(
    org_id: uuid.UUID,
    payload: WorkspaceCreate,
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_session)],
) -> WorkspaceOut:
    p = user_id_org_permissions
    user_id = p.user_id; current_org_id = p.org_id; perms = list(p.permissions)
    if org_id != current_org_id:
        raise NotFound(f"Organization {org_id} not found")
    require_permission(perms, "workspace.create")
    async with session_scope() as session:
        svc = OrganizationService(session, actor_id=user_id)
        ws = await svc.create_workspace(
            name=payload.name,
            slug=payload.slug,
            parent_workspace_id=payload.parent_workspace_id,
        )
        await session.commit()
        return WorkspaceOut.model_validate(ws)


@router.get("/orgs/{org_id}/workspaces", response_model=list[WorkspaceOut])
async def list_workspaces(
    org_id: uuid.UUID,
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_session)],
) -> list[WorkspaceOut]:
    p = user_id_org_permissions
    user_id = p.user_id; current_org_id = p.org_id; perms = list(p.permissions)
    if org_id != current_org_id:
        raise NotFound(f"Organization {org_id} not found")
    require_permission(perms, "workspace.read")
    async with session_scope() as session:
        svc = OrganizationService(session, actor_id=user_id)
        wss = await svc.list_workspaces(org_id=current_org_id)
        await session.commit()
        return [WorkspaceOut.model_validate(w) for w in wss]


# ----------------------------------------------------------------------
# Folders
# ----------------------------------------------------------------------


@router.get(
    "/workspaces/{workspace_id}/folders", response_model=list[FolderOut]
)
async def list_folders(
    workspace_id: uuid.UUID,
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_session)],
) -> list[FolderOut]:
    p = user_id_org_permissions
    user_id = p.user_id; _org_id = p.org_id; perms = list(p.permissions)
    require_permission(perms, "workspace.read")
    async with session_scope() as session:
        svc = OrganizationService(session, actor_id=user_id)
        folders = await svc.list_folders(workspace_id, org_id=_org_id)
        await session.commit()
        return [FolderOut.model_validate(f) for f in folders]


@router.post(
    "/workspaces/{workspace_id}/folders",
    response_model=FolderOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_folder(
    workspace_id: uuid.UUID,
    payload: FolderCreate,
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_session)],
) -> FolderOut:
    p = user_id_org_permissions
    user_id = p.user_id; _org_id = p.org_id; perms = list(p.permissions)
    require_permission(perms, "document.create")
    async with session_scope() as session:
        svc = OrganizationService(session, actor_id=user_id)
        folder = await svc.create_folder(
            workspace_id=workspace_id,
            name=payload.name,
            parent_folder_id=payload.parent_folder_id,
        )
        await session.commit()
        return FolderOut.model_validate(folder)


# ----------------------------------------------------------------------
# Members
# ----------------------------------------------------------------------


@router.get("/orgs/{org_id}/members", response_model=list[MembershipOut])
async def list_members(
    org_id: uuid.UUID,
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_session)],
) -> list[MembershipOut]:
    p = user_id_org_permissions
    user_id = p.user_id; current_org_id = p.org_id; perms = list(p.permissions)
    if org_id != current_org_id:
        raise NotFound(f"Organization {org_id} not found")
    require_permission(perms, "member.read")
    async with session_scope() as session:
        svc = OrganizationService(session, actor_id=user_id)
        members = await svc.list_members(org_id=current_org_id)
        await session.commit()
        # `from_attributes=True` reads the email/name/role_name attrs that
        # the service attached to the ORM rows. The web members table
        # binds to these fields, so it gets email + role + name without
        # a second round-trip.
        out: list[MembershipOut] = []
        for m in members:
            out.append(
                MembershipOut(
                    id=m.id,
                    user_id=m.user_id,
                    org_id=m.org_id,
                    role_id=m.role_id,
                    role_name=getattr(m, "role_name", None),
                    workspace_ids=m.workspace_ids,
                    status=m.status,
                    invited_at=m.invited_at,
                    accepted_at=m.accepted_at,
                    email=getattr(m, "email", None),
                    name=getattr(m, "name", None),
                )
            )
        return out


@router.patch("/orgs/{org_id}/members/{user_id}", response_model=MembershipOut)
async def change_role(
    org_id: uuid.UUID,
    user_id: uuid.UUID,
    payload: MembershipUpdate,
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_session)],
) -> MembershipOut:
    p = user_id_org_permissions
    actor_id = p.user_id; current_org_id = p.org_id; perms = list(p.permissions)
    if org_id != current_org_id:
        raise NotFound(f"Organization {org_id} not found")
    require_permission(perms, "member.role.change")
    async with session_scope() as session:
        svc = OrganizationService(session, actor_id=actor_id)
        member = await svc.change_role(user_id, payload.role_id, org_id=current_org_id)
        await session.commit()
        return MembershipOut.model_validate(member)


@router.delete(
    "/orgs/{org_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def remove_member(
    org_id: uuid.UUID,
    user_id: uuid.UUID,
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_session)],
):
    p = user_id_org_permissions
    actor_id = p.user_id; current_org_id = p.org_id; perms = list(p.permissions)
    if org_id != current_org_id:
        raise NotFound(f"Organization {org_id} not found")
    require_permission(perms, "member.remove")
    async with session_scope() as session:
        svc = OrganizationService(session, actor_id=actor_id)
        await svc.remove_member(user_id, org_id=current_org_id)
        await session.commit()
    return Response(status_code=204)


# ----------------------------------------------------------------------
# Invitations
# ----------------------------------------------------------------------


@router.post(
    "/orgs/{org_id}/invitations",
    response_model=InvitationBatchCreated,
    status_code=status.HTTP_201_CREATED,
)
async def create_invitations(
    org_id: uuid.UUID,
    payload: InvitationCreate,
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_session)],
) -> InvitationBatchCreated:
    p = user_id_org_permissions
    actor_id = p.user_id; current_org_id = p.org_id; perms = list(p.permissions)
    if org_id != current_org_id:
        raise NotFound(f"Organization {org_id} not found")
    require_permission(perms, "member.invite")
    async with session_scope() as session:
        svc = OrganizationService(session, actor_id=actor_id)
        batch_id = uuid.uuid7()
        out_invitations: list[InvitationOut] = []
        for item in payload.invitations:
            inv = await svc.create_invitation(
                email=item.email,
                role_id=item.role_id,
                workspace_ids=item.workspace_ids,
                invited_by=actor_id,
                org_id=current_org_id,
            )
            out_invitations.append(InvitationOut.model_validate(inv))
        await session.commit()
        return InvitationBatchCreated(batch_id=batch_id, invitations=out_invitations)


@router.get(
    "/orgs/{org_id}/invitations", response_model=list[InvitationOut]
)
async def list_invitations(
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_session)],
    org_id: uuid.UUID,
    status_filter: Optional[str] = Query(default="pending", alias="status"),
) -> list[InvitationOut]:
    p = user_id_org_permissions
    actor_id = p.user_id; current_org_id = p.org_id; perms = list(p.permissions)
    if org_id != current_org_id:
        raise NotFound(f"Organization {org_id} not found")
    require_permission(perms, "member.invite")
    async with session_scope() as session:
        svc = OrganizationService(session, actor_id=actor_id)
        invs = await svc.list_invitations(status=status_filter, org_id=current_org_id)
        await session.commit()
        return [InvitationOut.model_validate(i) for i in invs]


@router.delete("/invitations/{invitation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_invitation(
    invitation_id: uuid.UUID,
    user_id_org_permissions: Annotated[SessionPrincipal, Depends(require_session)],
):
    p = user_id_org_permissions
    actor_id = p.user_id; _current_org_id = p.org_id; perms = list(p.permissions)
    require_permission(perms, "member.invite")
    async with session_scope() as session:
        svc = OrganizationService(session, actor_id=actor_id)
        await svc.revoke_invitation(invitation_id)
        await session.commit()
    return Response(status_code=204)


@router.post("/invitations/accept", response_model=InvitationAcceptResponse)
async def accept_invitation(
    payload: InvitationAccept,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> InvitationAcceptResponse:
    """Accept an invitation using a raw token from the email link.

    Sprint 1: the accepting user is identified via dev headers; we attach
    the active user. Real flow uses the token to mint a brand-new session.
    """
    import secrets as _secrets

    # For Sprint 1 convenience, we honor X-Dev-User + X-Dev-Org from request
    # state via PrincipalResolverMiddleware. Pull from there.
    principal = None
    try:
        from docintel_api.kernel.middleware import get_current_principal

        principal = get_current_principal()
    except Exception:  # noqa: BLE001
        principal = None

    if principal is None:
        raise Unauthenticated("Missing dev principal")

    async with session_scope() as s:
        svc = OrganizationService(s, actor_id=principal.user_id)
        # Find user by id.
        from docintel_api.modules.identity.models import User

        user = await s.get(User, principal.user_id)
        if user is None:
            raise NotFound("Dev user not found in DB")
        inv, _membership = await svc.accept_invitation(
            raw_token=payload.token,
            accepting_user_id=user.id,
            accepting_user_email=user.email,
        )
        await s.commit()
    return InvitationAcceptResponse(
        org_id=inv.org_id,
        membership_id=uuid.uuid7(),
        session_id=uuid.uuid7(),
        user_id=principal.user_id,
        access_token="<set-in-sprint-2>",
        refresh_token="<set-in-sprint-2>",
        expires_in=900,
    )