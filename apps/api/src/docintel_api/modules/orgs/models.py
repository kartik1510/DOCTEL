"""Orgs models — Organization, Workspace, Folder, UserMembership, UserInvitation.

Per Phase 4 §3.1.1 (organizations), §3.1.2 (workspaces), §3.1.3 (folders),
§3.1.6 (user_memberships), §3.1.7 (user_invitations).
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from docintel_api.kernel.db.base import (
    Base,
    OrgScopedMixin,
    SoftDeleteMixin,
    TimestampMixin,
    UUIDv7PrimaryKeyMixin,
)


class Organization(Base, UUIDv7PrimaryKeyMixin, TimestampMixin, SoftDeleteMixin):
    """Tenant root. No `org_id` column — this IS the org.

    Per Phase 4: the row's `id` IS the tenant id used in RLS GUC.
    """

    __tablename__ = "organizations"

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    slug: Mapped[str] = mapped_column(String(64), nullable=False)
    plan: Mapped[str] = mapped_column(String(32), nullable=False, default="free", server_default=text("'free'"))
    region: Mapped[str] = mapped_column(String(32), nullable=False, default="us-east-1", server_default=text("'us-east-1'"))
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="active", server_default=text("'active'")
    )  # active | suspended | deleted
    encryption_key_ref: Mapped[str | None] = mapped_column(String(512), nullable=True)
    settings: Mapped[dict] = mapped_column(
        JSONB,
        nullable=False,
        default=text("'{}'"),
        server_default=text("'{}'::jsonb"),
    )

    __table_args__ = (
        UniqueConstraint("slug", name="organizations_slug_uniq"),
    )


class Workspace(Base, OrgScopedMixin, UUIDv7PrimaryKeyMixin, TimestampMixin, SoftDeleteMixin):
    """Logical container inside an org (e.g. 'engineering', 'ops')."""

    __tablename__ = "workspaces"

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    slug: Mapped[str] = mapped_column(String(64), nullable=False)
    parent_workspace_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="SET NULL"),
        nullable=True,
    )
    settings: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=text("'{}'"), server_default=text("'{}'::jsonb")
    )

    __table_args__ = (
        UniqueConstraint("org_id", "slug", name="workspaces_org_slug_uniq"),
        Index("ix_workspaces_org_id", "org_id"),
    )


class Folder(Base, OrgScopedMixin, UUIDv7PrimaryKeyMixin, TimestampMixin, SoftDeleteMixin):
    """Hierarchical tree inside a workspace. `path` is ltree-style for fast subtree queries."""

    __tablename__ = "folders"

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    parent_folder_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("folders.id", ondelete="SET NULL"),
        nullable=True,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    # Phase 4 used ltree; we encode path as ltree-style text. We do not enable
    # the ltree extension by default in Sprint 1; queries use LIKE on prefix.
    path: Mapped[str] = mapped_column(String(2048), nullable=False)

    __table_args__ = (
        Index("ix_folders_org_workspace", "org_id", "workspace_id"),
        Index("ix_folders_path", "path"),
    )


class UserMembership(Base, OrgScopedMixin, UUIDv7PrimaryKeyMixin, TimestampMixin):
    """A user's membership in an org with a role.

    Per Phase 4: `workspace_ids` is optional scope restriction.
    """

    __tablename__ = "user_memberships"

    user_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    role_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("roles.id", ondelete="RESTRICT"),
        nullable=False,
    )
    workspace_ids: Mapped[list[uuid.UUID] | None] = mapped_column(
        ARRAY(PG_UUID(as_uuid=True)), nullable=True
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="active", server_default=text("'active'")
    )  # active | suspended
    invited_by: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    invited_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "org_id",
            "user_id",
            name="uq_user_memberships_org_user_active",
        ),
    )


class UserInvitation(Base, OrgScopedMixin, UUIDv7PrimaryKeyMixin, TimestampMixin):
    """Pending invite. Token is hashed at rest.

    Per Phase 4 §3.1.7.
    """

    __tablename__ = "user_invitations"

    email: Mapped[str] = mapped_column(String(320), nullable=False)
    role_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("roles.id", ondelete="RESTRICT"),
        nullable=False,
    )
    workspace_ids: Mapped[list[uuid.UUID] | None] = mapped_column(
        ARRAY(PG_UUID(as_uuid=True)), nullable=True
    )
    token_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    invited_by: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending", server_default=text("'pending'")
    )  # pending | accepted | expired | revoked

    __table_args__ = (
        Index("ix_user_invitations_token_hash", "token_hash", unique=True),
        Index("ix_user_invitations_org_status_expires", "org_id", "status", "expires_at"),
    )