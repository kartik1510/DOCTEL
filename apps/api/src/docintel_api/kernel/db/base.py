"""SQLAlchemy declarative base + shared mixins for kernel.

Per Phase 4 (Database Architecture):
- `id` is a UUID v7 (time-ordered) for index locality, generated app-side.
- `created_at`, `updated_at` auto-managed.
- `deleted_at` for soft-delete.
- Multi-tenant tables MUST mix in `OrgScopedMixin` to get `org_id`.
- All tables get `__tablename__` automatically pluralized.
- UUID v7 generation in Python — see `generate_uuid_v7()`.
"""

from __future__ import annotations

import re
import time
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CHAR,
    DateTime,
    ForeignKey,
    Index,
    MetaData,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, declared_attr, mapped_column

# Naming convention — explicit, dependency-friendly naming.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Declarative base shared across all models."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map = {
        uuid.UUID: PG_UUID(as_uuid=True),
        dict: JSONB,
    }


def _pluralize(name: str) -> str:
    """Simple snake_case pluralizer: ends with 'y' → 'ies', else 's'."""
    name = name.lower()
    if name.endswith("y") and len(name) > 1 and name[-2] not in "aeiou":
        return name[:-1] + "ies"
    if name.endswith(("s", "x", "z", "ch", "sh")):
        return name + "es"
    return name + "s"


class TimestampMixin:
    """created_at and updated_at columns."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class SoftDeleteMixin:
    """deleted_at column for soft-delete pattern."""

    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
    )


class UUIDv7PrimaryKeyMixin:
    """UUID v7 primary key — generated app-side for time-ordered locality.

    Phase 4 chose UUID v7 over v4 for index performance. We generate the UUID
    in Python (uuid.uuid7() is in stdlib on Python 3.12+; fallback to uuid4 for
    tests with frozen time).
    """

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid7,
    )


class OrgScopedMixin:
    """Multi-tenant scoping. REQUIRED for any table in a multi-tenant schema.

    RLS policy `USING (org_id = current_setting('app.tenant_id')::uuid)` is
    applied via Alembic migration. Do NOT query without going through the
    session_scope() helper, which sets the GUC.
    """

    @declared_attr
    def org_id(cls) -> Mapped[uuid.UUID]:  # noqa: N805
        return mapped_column(
            PG_UUID(as_uuid=True),
            nullable=False,
            index=True,
        )


class AuditActorMixin:
    """created_by and updated_by for audit purposes."""

    @declared_attr
    def created_by(cls) -> Mapped[uuid.UUID | None]:  # noqa: N805
        return mapped_column(
            PG_UUID(as_uuid=True),
            nullable=True,
        )

    @declared_attr
    def updated_by(cls) -> Mapped[uuid.UUID | None]:  # noqa: N805
        return mapped_column(
            PG_UUID(as_uuid=True),
            nullable=True,
        )


class TableNameMixin:
    """Auto-set __tablename__ from class name (snake_case plural).

    Override by setting __tablename__ explicitly.
    """

    @declared_attr.directive
    def __tablename__(cls) -> str:  # noqa: N805, D401
        return _pluralize(re.sub(r"(?<!^)(?=[A-Z])", "_", cls.__name__))