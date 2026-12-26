"""Identity models — User, UserIdentity, Session.

Per Phase 4 §3.1.4 (users), §3.1.5 (user_identities), §3.1.8 (sessions).
Users are global; they join to orgs via user_memberships (orgs/models.py).
"""

from __future__ import annotations

import uuid

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import INET, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from docintel_api.kernel.db.base import (
    Base,
    OrgScopedMixin,
    SoftDeleteMixin,
    TimestampMixin,
    UUIDv7PrimaryKeyMixin,
)


class User(Base, UUIDv7PrimaryKeyMixin, TimestampMixin, SoftDeleteMixin):
    """Global user record. No `org_id` — users are cross-org identities.

    Per Phase 4: email is unique global. auth0_external_id is the IdP-issued
    stable id (sub claim).
    """

    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(320), nullable=False, unique=True)
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    avatar_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active", server_default=text("'active'"))
    mfa_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    auth0_external_id: Mapped[str | None] = mapped_column(String(255), nullable=True, unique=True)
    last_login_at: Mapped[DateTime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # ----- Sprint 11+: real password auth -----------------------------------
    # Argon2id hash of the user's password. Nullable so OAuth-only users
    # (no password) can still exist. Never logged, never returned by API.
    password_hash: Mapped[str | None] = mapped_column(String(512), nullable=True)
    # Counter of consecutive failed login attempts; reset on success.
    # Used in combination with `locked_until` to enforce account lockout.
    failed_login_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    # While non-null and in the future, login attempts for this email are
    # refused. Set by `UserService.register_failed_login`.
    locked_until: Mapped[DateTime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_users_status", "status"),
        Index("ix_users_email_lower", "email"),
    )


class UserIdentity(Base, UUIDv7PrimaryKeyMixin, TimestampMixin):
    """One row per (provider, external_id) — links a User to a federated identity.

    A user may have multiple identities (GitHub + Google).
    """

    __tablename__ = "user_identities"

    user_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    external_id: Mapped[str] = mapped_column(String(255), nullable=False)
    email_at_link: Mapped[str | None] = mapped_column(String(320), nullable=True)

    __table_args__ = (
        UniqueConstraint("provider", "external_id", name="user_identities_provider_external_uniq"),
    )


class Session(Base, UUIDv7PrimaryKeyMixin, TimestampMixin):
    """Active session row. Mirrors Redis session cache for durability.

    `org_id` is the "active org" at session start. Switch-org is a separate
    operation that creates a new session.
    """

    __tablename__ = "sessions"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    org_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=True,
    )  # nullable; sessions predate org join.
    device_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(512), nullable=True)
    ip: Mapped[str | None] = mapped_column(INET, nullable=True)
    issued_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    expires_at: Mapped[DateTime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[DateTime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[DateTime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_sessions_user_active", "user_id", "revoked_at", "expires_at"),
        Index("ix_sessions_expires_at", "expires_at"),
    )