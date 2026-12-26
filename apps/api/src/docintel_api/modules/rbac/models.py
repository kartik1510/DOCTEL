"""RBAC models — Role, RolePermission, ResourceShare, PolicyDecision.

Per Phase 4 §3.2 (authorization).
- Roles can be system-wide (org_id IS NULL) or per-org.
- Permissions are dotted codes (e.g. 'document.read', 'mcp.invoke.email.send').
- ResourceShare entries grant per-resource access (deferred detail — we have the table for Sprint 2+).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from docintel_api.kernel.db.base import (
    Base,
    SoftDeleteMixin,
    TimestampMixin,
    UUIDv7PrimaryKeyMixin,
)


class Role(Base, UUIDv7PrimaryKeyMixin, TimestampMixin, SoftDeleteMixin):
    """A named role. System roles have org_id NULL; org-scoped roles have org_id set.

    Per Phase 4 §3.2.1.
    """

    __tablename__ = "roles"

    org_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    is_system: Mapped[bool] = mapped_column(
        nullable=False, default=False, server_default=text("false")
    )
    description: Mapped[str | None] = mapped_column(String(1024), nullable=True)

    __table_args__ = (
        # For system roles, name is globally unique. For org roles, name is per-org unique.
        Index(
            "ix_roles_org_name",
            "org_id",
            "name",
            unique=True,
        ),
        Index("ix_roles_system", "is_system"),
    )


class RolePermission(Base, UUIDv7PrimaryKeyMixin, TimestampMixin):
    """Permission code granted to a role.

    Per Phase 4 §3.2.2.
    """

    __tablename__ = "role_permissions"

    org_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )  # Permissions are always org-scoped (denormalized for tenant isolation).
    role_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("roles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    permission: Mapped[str] = mapped_column(String(128), nullable=False)
    effect: Mapped[str] = mapped_column(
        String(16), nullable=False, default="allow", server_default=text("'allow'")
    )  # allow | deny

    __table_args__ = (
        UniqueConstraint("role_id", "permission", name="uq_role_permissions_role_perm"),
    )


class ResourceShare(Base, UUIDv7PrimaryKeyMixin, TimestampMixin):
    """Per-resource ACL. Deferred detail; Sprint 1 ships the table only.

    Used in Sprint 2+ for per-document ACLs.
    """

    __tablename__ = "resource_shares"

    org_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    resource_type: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    principal_type: Mapped[str] = mapped_column(String(32), nullable=False)
    principal_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    access: Mapped[str] = mapped_column(String(32), nullable=False)  # read | comment | edit | manage
    effect: Mapped[str] = mapped_column(String(16), nullable=False, default="allow", server_default=text("'allow'"))
    granted_by: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_resource_shares_resource", "org_id", "resource_type", "resource_id"),
        Index(
            "ix_resource_shares_principal",
            "org_id",
            "principal_type",
            "principal_id",
        ),
    )


class PolicyDecision(Base, UUIDv7PrimaryKeyMixin, TimestampMixin):
    """Audit row of every RBAC decision. Useful for debugging + compliance."""

    __tablename__ = "policy_decisions"

    org_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    action: Mapped[str] = mapped_column(String(128), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    decision: Mapped[str] = mapped_column(String(16), nullable=False)  # allow | deny
    reason: Mapped[str | None] = mapped_column(String(512), nullable=True)
    detail: Mapped[dict | None] = mapped_column(
        JSON, nullable=True, default=text("'{}'::json"), server_default=text("'{}'::json")
    )
    trace_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    evaluated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    __table_args__ = (
        Index("ix_policy_decisions_org_evaluated", "org_id", "evaluated_at"),
        Index("ix_policy_decisions_user_action", "user_id", "action"),
    )