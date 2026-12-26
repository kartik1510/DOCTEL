"""Organization + Workspace + Folder schemas (Phase 7 §2.2-2.3).
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$")


def _validate_slug(v: str) -> str:
    if not SLUG_RE.match(v):
        raise ValueError("slug must be lowercase alnum + dash, 1-64 chars, no leading/trailing dash")
    return v


class OrganizationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=255)
    slug: str = Field(..., min_length=1, max_length=64)
    region: Optional[str] = Field(default=None, max_length=32)

    @field_validator("slug")
    @classmethod
    def _check_slug(cls, v: str) -> str:
        return _validate_slug(v)


class OrganizationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    settings: Optional[dict] = None


class OrganizationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    slug: str
    plan: str
    region: str
    status: str
    settings: dict
    created_at: datetime
    updated_at: datetime


class WorkspaceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=255)
    slug: str = Field(..., min_length=1, max_length=64)
    parent_workspace_id: Optional[uuid.UUID] = None

    @field_validator("slug")
    @classmethod
    def _check_slug(cls, v: str) -> str:
        return _validate_slug(v)


class WorkspaceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    org_id: uuid.UUID
    name: str
    slug: str
    parent_workspace_id: Optional[uuid.UUID]
    settings: dict
    created_at: datetime
    updated_at: datetime


class FolderCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=255)
    parent_folder_id: Optional[uuid.UUID] = None


class FolderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    org_id: uuid.UUID
    workspace_id: uuid.UUID
    parent_folder_id: Optional[uuid.UUID]
    name: str
    path: str
    created_at: datetime
    updated_at: datetime


class WorkspaceTreeNode(BaseModel):
    """Recursive tree of folders in a workspace."""

    model_config = ConfigDict(extra="forbid")

    folder: FolderOut
    children: list["WorkspaceTreeNode"] = Field(default_factory=list)


WorkspaceTreeNode.model_rebuild()