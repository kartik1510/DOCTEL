"""Session + Auth schemas (Phase 7 §2.1).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class OAuthStartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    redirect_uri: str = Field(..., min_length=1, max_length=2048)
    scopes: Optional[List[str]] = None


class OAuthStartResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    authorization_url: str
    state: str


class OAuthCallbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(..., min_length=1)
    state: str = Field(..., min_length=1)


class OAuthCallbackResponse(BaseModel):
    """Returned on successful OAuth callback — establishes the session."""

    model_config = ConfigDict(extra="forbid")

    session_id: uuid.UUID
    access_token: str
    refresh_token: str
    expires_in: int
    user_id: uuid.UUID
    org_id: uuid.UUID


class RefreshTokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    refresh_token: str = Field(..., min_length=1)


class RefreshTokenResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    access_token: str
    refresh_token: str
    expires_in: int


class SessionOut(BaseModel):
    """Returned by GET /v1/auth/session — current principal info."""

    model_config = ConfigDict(extra="forbid")

    session_id: uuid.UUID
    user_id: uuid.UUID
    org_id: uuid.UUID
    expires_at: datetime
    permissions: List[str]
    # Identity fields — the UI renders these instead of raw UUIDs.
    email: Optional[EmailStr] = None
    name: Optional[str] = None
    avatar_url: Optional[str] = None
    membership_id: Optional[uuid.UUID] = None