"""Role + Permission schemas (Phase 7 §2.3).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field


class RoleCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=64)
    description: Optional[str] = Field(default=None, max_length=1024)
    permissions: List[str] = Field(default_factory=list)


class RoleUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = Field(default=None, min_length=1, max_length=64)
    description: Optional[str] = Field(default=None, max_length=1024)
    permissions: Optional[List[str]] = None


class RoleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    org_id: Optional[uuid.UUID]
    name: str
    is_system: bool
    description: Optional[str]
    permissions: List[str]
    created_at: datetime
    updated_at: datetime


class PermissionCheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: uuid.UUID
    permission: str


class PermissionCheckResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    allowed: bool
    reason: str