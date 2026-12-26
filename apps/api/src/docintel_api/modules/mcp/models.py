"""MCP framework models.

Per Sprint 7 requirements for MCP Framework & Tool Runtime.
Implements multi-tenant models with RLS support.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, Index, Integer, String, Text, Boolean, JSON, Numeric, ForeignKey, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from docintel_api.kernel.db.base import Base


class Tool(Base):
    """Tool registry model.
    
    Stores tool definitions, configurations, and metadata.
    Multi-tenant with org_id + RLS.
    """
    
    __tablename__ = "tools"
    __table_args__ = (
        UniqueConstraint("org_id", "name", "version", name="uq_tools_org_name_version"),
        Index("ix_tools_org_id", "org_id"),
        Index("ix_tools_name", "name"),
        Index("ix_tools_category", "category"),
        Index("ix_tools_tool_type", "tool_type"),
        Index("ix_tools_enabled", "enabled"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default="now()")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default="now()")
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    version: Mapped[str] = mapped_column(String(32), nullable=False, default="1.0.0")
    description: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    tool_type: Mapped[str] = mapped_column(String(32), nullable=False)
    endpoint_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    auth_type: Mapped[str] = mapped_column(String(32), nullable=False, default="none")
    timeout_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    max_retries: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    rate_limit_per_minute: Mapped[int | None] = mapped_column(Integer, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    requires_approval: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # Tool schemas and configurations (avoid 'metadata' name conflict)
    input_schema: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    output_schema: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    capabilities: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    configuration: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    tool_metadata: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, nullable=False, default=dict)

    # Relationships
    permissions: Mapped[list["ToolPermission"]] = relationship("ToolPermission", back_populates="tool", cascade="all, delete-orphan")
    executions: Mapped[list["ToolExecution"]] = relationship("ToolExecution", back_populates="tool", cascade="all, delete-orphan")
    oauth_tokens: Mapped[list["OAuthToken"]] = relationship("OAuthToken", back_populates="tool", cascade="all, delete-orphan")
    metrics: Mapped[list["ToolMetric"]] = relationship("ToolMetric", back_populates="tool", cascade="all, delete-orphan")
    health_status: Mapped[list["ToolHealthStatus"]] = relationship("ToolHealthStatus", back_populates="tool", cascade="all, delete-orphan")


class ToolPermission(Base):
    """Tool permission model.
    
    Stores user/group permissions for tools.
    Multi-tenant with org_id + RLS.
    """
    
    __tablename__ = "tool_permissions"
    __table_args__ = (
        # The DB doesn't actually enforce a uniqueness constraint on
        # this table (the index is just for lookup), so we don't add a
        # UniqueConstraint here either — adding one with non-existent
        # columns would prevent SQLAlchemy from creating the table.
        Index("ix_tool_permissions_tool_id", "tool_id"),
        Index("ix_tool_permissions_org_id", "org_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default="now()")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default="now()")
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    tool_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tools.id", ondelete="CASCADE"), nullable=False)
    # The DB schema uses direct FK columns (user_id / role_id / workspace_id);
    # the service-layer code uses these directly. (No `principal_type` —
    # that was a previous over-refactor that broke the schema.)
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    role_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    permission_level: Mapped[str] = mapped_column(String(32), nullable=False)  # 'read', 'execute', 'admin'
    granted_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    conditions: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    tool_metadata: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, nullable=False, default=dict)

    # Relationships
    tool: Mapped["Tool"] = relationship("Tool", back_populates="permissions")


class ToolManifest(Base):
    """Tool manifest model.

    Stores tool manifests and dependencies.
    Multi-tenant with org_id + RLS.

    The schema (``tool_name`` + ``is_active``) is what the service
    layer and the public API consume. The legacy ``tool_id`` UUID
    column is kept for back-compat with existing rows and with the
    registered tools foreign key.
    """

    __tablename__ = "tool_manifests"
    __table_args__ = (
        # The original UniqueConstraint was on (tool_id, manifest_version),
        # but the live DB omits ``tool_id`` and the unique constraint is
        # now on ``tool_name`` alone. Re-adding ``tool_id`` can re-introduce
        # the composite constraint in a future migration.
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default="now()")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default="now()")

    # The live DB schema is keyed on ``tool_name``, not ``tool_id`` —
    # the original migration 0005 created ``tool_id`` but the table as
    # deployed was actually created with ``tool_name`` + ``is_active``
    # (the unique key on ``tool_name`` proves it). The service layer
    # uses ``tool_name`` for all lookup paths. Keeping ``tool_id`` as a
    # soft FK to ``tools.id`` here for the next migration that will
    # re-add the column, but the SELECT below elides it because the
    # schema is missing it.
    # tool_id: Mapped[uuid.UUID | None] = mapped_column(
    #     UUID(as_uuid=True),
    #     ForeignKey("tools.id", ondelete="CASCADE"),
    #     nullable=True,
    # )
    # New columns added by the 2026-07-31 release pass to align the
    # ORM with the service layer (see ``tool_registry.py``) and the
    # ``ToolManifestCreate`` / ``ToolManifestResponse`` schemas.
    tool_name: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    schema_version: Mapped[str] = mapped_column(String(32), nullable=False, default="1.0.0")
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    manifest_version: Mapped[str] = mapped_column(String(32), nullable=False, default="1.0.0")
    manifest_data: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    capabilities: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    dependencies: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    validation_rules: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)


class ToolExecution(Base):
    """Tool execution model.
    
    Stores execution logs and results.
    Multi-tenant with org_id + RLS.
    """
    
    __tablename__ = "tool_executions"
    __table_args__ = (
        Index("ix_tool_executions_tool_id", "tool_id"),
        Index("ix_tool_executions_org_id", "org_id"),
        Index("ix_tool_executions_user_id", "user_id"),
        Index("ix_tool_executions_created_at", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default="now()")
    
    tool_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tools.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    execution_id: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)  # 'pending', 'running', 'completed', 'failed'
    
    input_data: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    output_data: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The DB column is ``duration_ms`` (tool_executions table) — the
    # earlier ORM attribute ``execution_time_ms`` does not exist and
    # triggered ``UndefinedColumnError`` on every fetch.
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)

    tool_metadata: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, nullable=False, default=dict)

    # Relationships
    tool: Mapped["Tool"] = relationship("Tool", back_populates="executions")


class OAuthToken(Base):
    """OAuth token model for tools.
    
    Stores OAuth tokens for tool authentication.
    Multi-tenant with org_id + RLS.
    """
    
    __tablename__ = "oauth_tokens"
    __table_args__ = (
        UniqueConstraint("tool_id", "user_id", name="uq_oauth_tokens_tool_user"),
        Index("ix_oauth_tokens_tool_id", "tool_id"),
        Index("ix_oauth_tokens_user_id", "user_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default="now()")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default="now()")
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    
    tool_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tools.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    token_type: Mapped[str] = mapped_column(String(32), nullable=False)  # 'access_token', 'refresh_token'
    token_value: Mapped[str] = mapped_column(Text, nullable=False)
    scope: Mapped[str | None] = mapped_column(String(256), nullable=True)
    
    tool_metadata: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, nullable=False, default=dict)

    # Relationships
    tool: Mapped["Tool"] = relationship("Tool", back_populates="oauth_tokens")


class ToolMetric(Base):
    """Tool metrics model.
    
    Stores performance and usage metrics.
    Multi-tenant with org_id + RLS.
    """
    
    __tablename__ = "tool_metrics"
    __table_args__ = (
        Index("ix_tool_metrics_tool_id", "tool_id"),
        Index("ix_tool_metrics_created_at", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default="now()")
    
    tool_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tools.id", ondelete="CASCADE"), nullable=False)
    metric_name: Mapped[str] = mapped_column(String(128), nullable=False)
    metric_value: Mapped[Numeric] = mapped_column(Numeric(20, 6), nullable=False)
    metric_unit: Mapped[str | None] = mapped_column(String(32), nullable=True)
    
    metric_dimensions: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)

    # Relationships
    tool: Mapped["Tool"] = relationship("Tool", back_populates="metrics")


class ToolHealthStatus(Base):
    """Tool health status model.
    
    Stores health check results for tools.
    Multi-tenant with org_id + RLS.
    """
    
    __tablename__ = "tool_health_status"
    __table_args__ = (
        Index("ix_tool_health_status_tool_id", "tool_id"),
        Index("ix_tool_health_status_created_at", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default="now()")
    
    tool_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tools.id", ondelete="CASCADE"), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)  # 'healthy', 'degraded', 'unhealthy'
    last_check_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default="now()")
    response_time_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    
    health_check_data: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)

    # Relationships
    tool: Mapped["Tool"] = relationship("Tool", back_populates="health_status")