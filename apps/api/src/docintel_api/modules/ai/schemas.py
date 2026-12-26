"""AI Generation Engine Schemas.

Pydantic models for AI-related data structures.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Optional

from pydantic import BaseModel, Field


# Request Schemas
class ChatCompletionRequest(BaseModel):
    """Request for chat completion.

    ``org_id`` and ``user_id`` are accepted for backward compatibility
    but are always overridden by the authenticated Principal — clients
    MUST NOT rely on the body for tenant/actor identity. The server
    resolves these from the Bearer token via
    :class:`PrincipalResolverMiddleware`.
    """

    query: str = Field(..., min_length=1, max_length=10000, description="User query")
    conversation_id: Optional[uuid.UUID] = Field(None, description="Existing conversation ID")
    # org_id / user_id are deprecated: derived from Principal.
    org_id: Optional[uuid.UUID] = Field(
        None, description="(DEPRECATED) Organization ID — derived from Principal"
    )
    workspace_id: uuid.UUID = Field(..., description="Workspace ID")
    user_id: Optional[uuid.UUID] = Field(
        None, description="(DEPRECATED) User ID — derived from Principal"
    )
    provider: str = Field("openai", description="LLM provider")
    model: str = Field("gpt-4o-mini", description="Model name")
    temperature: float = Field(0.7, ge=0.0, le=2.0, description="Temperature")
    max_tokens: int = Field(1024, ge=1, le=32768, description="Max tokens")
    stream: bool = Field(False, description="Stream response")
    retrieve_context: bool = Field(True, description="Retrieve context")


class ConversationCreateRequest(BaseModel):
    """Request to create a conversation.

    ``org_id`` and ``user_id`` are derived from the authenticated
    Principal — clients MUST NOT supply them.
    """

    workspace_id: uuid.UUID = Field(..., description="Workspace ID")
    title: Optional[str] = Field(None, max_length=256, description="Conversation title")
    description: Optional[str] = Field(None, description="Conversation description")
    context_window_size: Optional[int] = Field(None, ge=1024, description="Context window size")
    max_messages: Optional[int] = Field(None, ge=1, le=100, description="Max messages")


class ConversationUpdateRequest(BaseModel):
    """Request to update a conversation."""

    title: Optional[str] = Field(None, max_length=256, description="Conversation title")
    description: Optional[str] = Field(None, description="Conversation description")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Additional metadata")


# Response Schemas
class ChatCompletionResponse(BaseModel):
    """Response from chat completion."""

    conversation_id: uuid.UUID
    message_id: uuid.UUID
    content: str
    citations: list[dict[str, Any]]
    model: str
    provider: str
    tokens_used: dict[str, int]
    cost_usd: Decimal
    metadata: dict[str, Any]


class ConversationResponse(BaseModel):
    """Conversation details."""

    conversation_id: uuid.UUID
    org_id: uuid.UUID
    workspace_id: uuid.UUID
    user_id: uuid.UUID
    title: Optional[str]
    description: Optional[str]
    status: str
    message_count: int
    total_tokens_used: int
    total_cost_usd: Decimal
    context_window_size: int
    max_messages: int
    created_at: datetime
    updated_at: datetime
    metadata: dict[str, Any]


class MessageResponse(BaseModel):
    """Message details."""

    message_id: uuid.UUID
    conversation_id: uuid.UUID
    role: str
    content: str
    created_at: datetime
    message_order: int
    metadata: dict[str, Any]


class CitationResponse(BaseModel):
    """Citation details."""

    citation_id: uuid.UUID
    ai_response_id: uuid.UUID
    document_id: uuid.UUID
    document_version_id: Optional[uuid.UUID]
    chunk_id: uuid.UUID
    page_number: Optional[int]
    citation_text: str
    citation_order: int
    confidence_score: Decimal
    relevance_score: Optional[Decimal]
    metadata: dict[str, Any]


# Internal Schemas
class PromptMetadata(BaseModel):
    """Metadata for prompt building."""

    version: str
    built_at: datetime
    token_count: int
    components: dict[str, int]
    context: dict[str, str]


class ContextMetadata(BaseModel):
    """Metadata for context building."""

    original_chunk_count: int
    processed_chunk_count: int
    final_chunk_count: int
    deduplication_count: int
    compression_ratio: float
    total_tokens: int
    unique_documents: int
    pages_covered: int


class ValidationMetadata(BaseModel):
    """Metadata for response validation."""

    is_safe: bool
    confidence_score: float
    evidence_coverage: float
    issues: list[str]
    warnings: list[str]
    requires_refusal: bool


class LLMUsageMetadata(BaseModel):
    """Metadata for LLM usage."""

    provider: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    latency_ms: int
    cost_usd: Decimal
    finish_reason: Optional[str]


# Stream Schemas
class StreamEvent(BaseModel):
    """Server-Sent Event for streaming."""

    event_type: str
    data: dict[str, Any]
    timestamp: datetime


class StreamChunk(BaseModel):
    """Chunk of streamed content."""

    content: str
    delta: str
    is_final: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict)


# Error Schemas
class ErrorResponse(BaseModel):
    """Error response."""

    error: str
    error_code: str
    detail: Optional[str] = None
    timestamp: datetime


class ValidationErrorResponse(BaseModel):
    """Validation error response."""

    error: str = "Validation failed"
    errors: list[dict[str, Any]]
    timestamp: datetime


# Statistics Schemas
class ConversationStatistics(BaseModel):
    """Conversation usage statistics."""

    total_conversations: int
    active_conversations: int
    total_messages: int
    total_tokens_used: int
    total_cost_usd: Decimal
    avg_messages_per_conversation: float
    avg_tokens_per_message: float


class UsageStatistics(BaseModel):
    """Usage statistics for a time period."""

    period_start: datetime
    period_end: datetime
    total_requests: int
    total_tokens: int
    total_cost_usd: Decimal
    avg_latency_ms: float
    by_provider: dict[str, dict[str, Any]]
    by_model: dict[str, dict[str, Any]]