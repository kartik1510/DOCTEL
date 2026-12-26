"""MCP framework schemas.

Per Sprint 7 requirements for MCP Framework & Tool Runtime.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, ConfigDict


# ============================================================================
# Tool Registry Schemas
# ============================================================================

class ToolBase(BaseModel):
    """Base tool schema."""
    
    name: str = Field(..., min_length=1, max_length=128, description="Unique tool name")
    version: str = Field(default="1.0.0", max_length=32, description="Tool version")
    description: str = Field(..., min_length=1, description="Tool description")
    category: str = Field(..., min_length=1, max_length=64, description="Tool category")
    tool_type: str = Field(..., min_length=1, max_length=32, description="Tool type")
    endpoint_url: str | None = Field(None, max_length=512, description="Tool endpoint URL")
    auth_type: str = Field(default="none", max_length=32, description="Authentication type")
    timeout_seconds: int = Field(default=30, ge=1, le=300, description="Timeout in seconds")
    max_retries: int = Field(default=3, ge=0, le=10, description="Maximum retry attempts")
    rate_limit_per_minute: int | None = Field(None, ge=1, description="Rate limit per minute")
    enabled: bool = Field(default=True, description="Whether tool is enabled")
    requires_approval: bool = Field(default=False, description="Whether tool requires approval")
    input_schema: dict[str, Any] = Field(default_factory=dict, description="Input validation schema")
    output_schema: dict[str, Any] = Field(default_factory=dict, description="Output validation schema")
    capabilities: list[dict[str, Any]] = Field(default_factory=list, description="Tool capabilities")
    configuration: dict[str, Any] = Field(default_factory=dict, description="Tool configuration")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Additional metadata")


class ToolCreate(ToolBase):
    """Schema for creating a new tool."""
    pass


class ToolUpdate(BaseModel):
    """Schema for updating an existing tool."""
    
    version: str | None = Field(None, max_length=32)
    description: str | None = Field(None, min_length=1)
    category: str | None = Field(None, min_length=1, max_length=64)
    endpoint_url: str | None = Field(None, max_length=512)
    auth_type: str | None = Field(None, max_length=32)
    timeout_seconds: int | None = Field(None, ge=1, le=300)
    max_retries: int | None = Field(None, ge=0, le=10)
    rate_limit_per_minute: int | None = Field(None, ge=1)
    enabled: bool | None = None
    requires_approval: bool | None = None
    input_schema: dict[str, Any] | None = None
    output_schema: dict[str, Any] | None = None
    capabilities: list[dict[str, Any]] | None = None
    configuration: dict[str, Any] | None = None
    metadata: dict[str, Any] | None = None


class ToolResponse(ToolBase):
    """Schema for tool response."""
    
    model_config = ConfigDict(from_attributes=True)
    
    id: uuid.UUID
    org_id: uuid.UUID
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None


class ToolListResponse(BaseModel):
    """Schema for tool list response."""
    
    tools: list[ToolResponse]
    total: int
    page: int
    page_size: int


# ============================================================================
# Tool Permission Schemas
# ============================================================================

class ToolPermissionBase(BaseModel):
    """Base tool permission schema."""
    
    tool_id: uuid.UUID = Field(..., description="Tool ID")
    workspace_id: uuid.UUID | None = Field(None, description="Workspace ID (null = org-wide)")
    role_id: uuid.UUID | None = Field(None, description="Role ID")
    user_id: uuid.UUID | None = Field(None, description="User ID")
    permission_level: str = Field(..., min_length=1, max_length=32, description="Permission level")
    expires_at: datetime | None = Field(None, description="Permission expiration time")
    conditions: dict[str, Any] = Field(default_factory=dict, description="Permission conditions")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Additional metadata")


class ToolPermissionCreate(ToolPermissionBase):
    """Schema for creating a tool permission."""
    pass


class ToolPermissionUpdate(BaseModel):
    """Schema for updating a tool permission."""
    
    permission_level: str | None = Field(None, min_length=1, max_length=32)
    expires_at: datetime | None = None
    conditions: dict[str, Any] | None = None
    metadata: dict[str, Any] | None = None


class ToolPermissionResponse(ToolPermissionBase):
    """Schema for tool permission response."""
    
    model_config = ConfigDict(from_attributes=True)
    
    id: uuid.UUID
    org_id: uuid.UUID
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None
    granted_by: uuid.UUID


# ============================================================================
# Tool Execution Schemas
# ============================================================================

class ToolExecutionBase(BaseModel):
    """Base tool execution schema."""
    
    tool_id: uuid.UUID = Field(..., description="Tool ID to execute")
    workspace_id: uuid.UUID | None = Field(None, description="Workspace ID")
    timeout_seconds: int = Field(default=30, ge=1, le=300, description="Execution timeout")
    idempotency_key: str | None = Field(None, max_length=128, description="Idempotency key for deduplication")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Execution metadata")


class ToolExecutionCreate(ToolExecutionBase):
    """Schema for creating a tool execution request."""
    
    input_data: dict[str, Any] = Field(..., description="Tool input data")


class ToolExecutionResponse(BaseModel):
    """Schema for tool execution response."""
    
    model_config = ConfigDict(from_attributes=True)
    
    id: uuid.UUID
    org_id: uuid.UUID
    execution_id: str
    status: str
    input_data: dict[str, Any]
    output_data: dict[str, Any] | None
    error_message: str | None
    error_code: str | None
    started_at: datetime | None
    completed_at: datetime | None
    duration_ms: int | None
    retry_count: int
    created_at: datetime


class ToolExecutionListResponse(BaseModel):
    """Schema for tool execution list response."""
    
    executions: list[ToolExecutionResponse]
    total: int
    page: int
    page_size: int


# ============================================================================
# OAuth Token Schemas
# ============================================================================

class OAuthTokenBase(BaseModel):
    """Base OAuth token schema."""
    
    tool_id: uuid.UUID = Field(..., description="Tool ID")
    workspace_id: uuid.UUID | None = Field(None, description="Workspace ID")
    provider: str = Field(..., min_length=1, max_length=64, description="OAuth provider")
    access_token: str = Field(..., min_length=1, description="OAuth access token")
    refresh_token: str | None = Field(None, description="OAuth refresh token")
    token_type: str = Field(default="Bearer", max_length=32, description="Token type")
    scope: str | None = Field(None, description="Token scope")
    expires_at: datetime | None = Field(None, description="Access token expiration")
    refresh_expires_at: datetime | None = Field(None, description="Refresh token expiration")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Additional metadata")


class OAuthTokenCreate(OAuthTokenBase):
    """Schema for creating an OAuth token."""
    pass


class OAuthTokenUpdate(BaseModel):
    """Schema for updating an OAuth token."""
    
    access_token: str | None = Field(None, min_length=1)
    refresh_token: str | None = None
    scope: str | None = None
    expires_at: datetime | None = None
    refresh_expires_at: datetime | None = None
    status: str | None = Field(None, max_length=32)
    metadata: dict[str, Any] | None = None


class OAuthTokenResponse(OAuthTokenBase):
    """Schema for OAuth token response."""
    
    model_config = ConfigDict(from_attributes=True)
    
    id: uuid.UUID
    org_id: uuid.UUID
    user_id: uuid.UUID
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None
    is_encrypted: bool
    status: str
    last_used_at: datetime | None


# ============================================================================
# Tool Metrics Schemas
# ============================================================================

class ToolMetricBase(BaseModel):
    """Base tool metric schema."""
    
    tool_id: uuid.UUID | None = Field(None, description="Tool ID (null = system-wide)")
    metric_type: str = Field(..., min_length=1, max_length=64, description="Metric type")
    metric_value: float = Field(..., description="Metric value")
    metric_unit: str | None = Field(None, max_length=32, description="Metric unit")
    metric_dimensions: dict[str, Any] = Field(default_factory=dict, description="Metric dimensions")
    workspace_id: uuid.UUID | None = Field(None, description="Workspace ID")


class ToolMetricCreate(ToolMetricBase):
    """Schema for creating a tool metric."""
    pass


class ToolMetricResponse(ToolMetricBase):
    """Schema for tool metric response."""
    
    model_config = ConfigDict(from_attributes=True)
    
    id: uuid.UUID
    org_id: uuid.UUID
    created_at: datetime
    collected_at: datetime


class ToolMetricsAggregation(BaseModel):
    """Schema for aggregated tool metrics."""
    
    tool_id: uuid.UUID
    metric_type: str
    count: int
    sum_value: float
    avg_value: float
    min_value: float
    max_value: float
    time_range: dict[str, datetime]


# ============================================================================
# Tool Health Status Schemas
# ============================================================================

class ToolHealthStatusResponse(BaseModel):
    """Schema for tool health status response."""
    
    model_config = ConfigDict(from_attributes=True)
    
    id: uuid.UUID
    tool_id: uuid.UUID
    health_status: str
    last_check_at: datetime | None
    uptime_percentage: float | None
    avg_response_time_ms: int | None
    success_rate: float | None
    error_count_last_hour: int
    last_error_message: str | None
    consecutive_failures: int
    is_healthy: bool
    health_check_data: dict[str, Any]
    created_at: datetime
    updated_at: datetime


# ============================================================================
# Tool Manifest Schemas
# ============================================================================

class ToolManifestBase(BaseModel):
    """Base tool manifest schema."""
    
    tool_name: str = Field(..., min_length=1, max_length=128, description="Tool name")
    manifest_version: str = Field(..., max_length=32, description="Manifest version")
    schema_version: str = Field(..., max_length=32, description="Schema version")
    manifest_data: dict[str, Any] = Field(..., description="Manifest data")
    capabilities: list[dict[str, Any]] = Field(default_factory=list, description="Tool capabilities")
    dependencies: list[dict[str, Any]] = Field(default_factory=list, description="Tool dependencies")
    validation_rules: dict[str, Any] = Field(default_factory=dict, description="Validation rules")
    published_at: datetime | None = Field(None, description="Publish time")
    is_active: bool = Field(default=True, description="Whether manifest is active")


class ToolManifestCreate(ToolManifestBase):
    """Schema for creating a tool manifest."""
    pass


class ToolManifestResponse(ToolManifestBase):
    """Schema for tool manifest response."""
    
    model_config = ConfigDict(from_attributes=True)
    
    id: uuid.UUID
    created_at: datetime
    updated_at: datetime


# ============================================================================
# MCP Protocol Schemas
# ============================================================================

class MCPToolSchema(BaseModel):
    """MCP tool schema for protocol."""
    
    name: str = Field(..., description="Tool name")
    description: str = Field(..., description="Tool description")
    input_schema: dict[str, Any] = Field(default_factory=dict, description="Input JSON schema")


class MCPToolListResponse(BaseModel):
    """MCP tool list response."""
    
    tools: list[MCPToolSchema]


class MCPToolCallRequest(BaseModel):
    """MCP tool call request."""
    
    name: str = Field(..., description="Tool name")
    arguments: dict[str, Any] = Field(default_factory=dict, description="Tool arguments")
    idempotency_key: str | None = Field(None, description="Idempotency key")


class MCPToolCallResponse(BaseModel):
    """MCP tool call response."""
    
    content: list[dict[str, Any]] = Field(default_factory=list, description="Tool response content")
    is_error: bool = Field(default=False, description="Whether call resulted in error")


class MCPResourceSchema(BaseModel):
    """MCP resource schema."""
    
    uri: str = Field(..., description="Resource URI")
    name: str = Field(..., description="Resource name")
    description: str | None = Field(None, description="Resource description")
    mime_type: str | None = Field(None, description="Resource MIME type")


class MCPResourceListResponse(BaseModel):
    """MCP resource list response."""
    
    resources: list[MCPResourceSchema]


class MCPPromptSchema(BaseModel):
    """MCP prompt schema."""
    
    name: str = Field(..., description="Prompt name")
    description: str | None = Field(None, description="Prompt description")
    arguments: list[dict[str, Any]] = Field(default_factory=list, description="Prompt arguments")


class MCPPromptListResponse(BaseModel):
    """MCP prompt list response."""
    
    prompts: list[MCPPromptSchema]