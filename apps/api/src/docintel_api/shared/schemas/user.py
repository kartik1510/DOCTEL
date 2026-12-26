"""User + Membership + Invitation schemas (Phase 7 §2.2-2.3).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: EmailStr
    name: Optional[str]
    avatar_url: Optional[str]
    status: str
    mfa_enabled: bool
    last_login_at: Optional[datetime]
    created_at: datetime
    updated_at: datetime


class UserUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    avatar_url: Optional[str] = Field(default=None, max_length=2048)


class MembershipOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    org_id: uuid.UUID
    role_id: uuid.UUID
    role_name: Optional[str] = None
    workspace_ids: Optional[List[uuid.UUID]]
    status: str
    invited_at: datetime
    accepted_at: Optional[datetime]
    # Enriched fields — populated by OrganizationService.list_members with a
    # JOIN on users / roles so the UI doesn't have to render raw UUIDs.
    email: Optional[str] = None
    name: Optional[str] = None


class MembershipUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role_id: uuid.UUID


class InvitationCreateItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    role_id: uuid.UUID
    workspace_ids: Optional[List[uuid.UUID]] = None


class InvitationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    invitations: List[InvitationCreateItem] = Field(..., min_length=1, max_length=100)


class InvitationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    org_id: uuid.UUID
    email: str
    role_id: uuid.UUID
    workspace_ids: Optional[List[uuid.UUID]]
    invited_by: uuid.UUID
    expires_at: datetime
    accepted_at: Optional[datetime]
    revoked_at: Optional[datetime]
    status: str
    created_at: datetime


class InvitationAccept(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(..., min_length=32, max_length=256)


class InvitationAcceptResponse(BaseModel):
    """Returned by POST /v1/invitations/accept — establishes the session."""

    model_config = ConfigDict(extra="forbid")

    org_id: uuid.UUID
    membership_id: uuid.UUID
    session_id: uuid.UUID
    user_id: uuid.UUID
    access_token: str
    refresh_token: str
    expires_in: int


class InvitationBatchCreated(BaseModel):
    model_config = ConfigDict(extra="forbid")

    batch_id: uuid.UUID
    invitations: List[InvitationOut]


class HardDeleteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirm_token: str = Field(..., min_length=8)


class HardDeleteAccepted(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task_handle: uuid.UUID
    eta_seconds: int