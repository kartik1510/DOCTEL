"""Audit models — AuditLog (hash-chained), AuditLogAnchor.

Per Phase 4 §3.12 (audit).
- audit_log is append-only, partitioned monthly by created_at, hash-chained.
- audit_log_anchors stores the per-month chain tip for tamper detection.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CHAR,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    text,
)
from sqlalchemy.dialects.postgresql import INET, JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from docintel_api.kernel.db.base import (
    Base,
    TimestampMixin,
    UUIDv7PrimaryKeyMixin,
)


class AuditLog(Base, UUIDv7PrimaryKeyMixin, TimestampMixin):
    """Append-only audit row. Inserted once; never updated or deleted.

    Per Phase 4 §3.12.1: partitioned monthly by created_at.
    Note: actual partitioning is applied via raw SQL in the migration; this
    ORM model is the canonical table shape.
    """

    __tablename__ = "audit_log"

    org_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    actor_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="user", server_default=text("'user'")
    )  # user | system | service | api_key
    api_key_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    action: Mapped[str] = mapped_column(String(128), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    ip: Mapped[str | None] = mapped_column(INET, nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(512), nullable=True)
    request_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    trace_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    detail: Mapped[dict | None] = mapped_column(
        JSONB, nullable=True, default=text("'{}'"), server_default=text("'{}'::jsonb")
    )
    prev_hash: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    row_hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)

    __table_args__ = (
        Index("ix_audit_log_org_created", "org_id", "created_at"),
        Index("ix_audit_log_org_action_created", "org_id", "action", "created_at"),
        Index("ix_audit_log_org_actor_created", "org_id", "actor_id", "created_at"),
        Index("ix_audit_log_org_resource", "org_id", "resource_type", "resource_id"),
    )


class AuditLogAnchor(Base, UUIDv7PrimaryKeyMixin, TimestampMixin):
    """Per-org, per-month chain tip. Used for tamper detection.

    Per Phase 4 §3.12.2.
    """

    __tablename__ = "audit_log_anchors"

    org_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )
    period_month: Mapped[date] = mapped_column(Date, nullable=False)
    last_row_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    last_row_hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    row_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))

    __table_args__ = (
        Index("uq_audit_log_anchors_org_period", "org_id", "period_month", unique=True),
    )