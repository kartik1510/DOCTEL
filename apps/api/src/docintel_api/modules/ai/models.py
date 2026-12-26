"""AI Generation Engine models.

Sprint 6: Database models for conversations, messages, AI requests, responses, and citations.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Optional

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Mapped, mapped_column

from docintel_api.kernel.db.base import (
    Base,
    SoftDeleteMixin,
    TimestampMixin,
    UUIDv7PrimaryKeyMixin,
    OrgScopedMixin,
    AuditActorMixin,
)


class Conversation(Base, UUIDv7PrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, OrgScopedMixin):
    """Represents a conversation between a user and the AI system.

    Stores conversation metadata and context for multi-turn interactions.
    Supports session memory and context window management.
    """

    __tablename__ = "conversations"

    # Core identifiers
    user_id: Mapped[uuid.UUID] = mapped_column(
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Conversation metadata
    title: Mapped[Optional[str]] = mapped_column(sa.String(256), nullable=True)
    description: Mapped[Optional[str]] = mapped_column(sa.Text, nullable=True)
    conversation_metadata: Mapped[dict[str, Any]] = mapped_column(
        postgresql.JSONB, nullable=False, server_default="{}"
    )

    # Status and lifecycle
    status: Mapped[str] = mapped_column(
        sa.String(32), nullable=False, server_default="active", index=True
    )

    # Context management
    context_window_size: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default="4096"
    )
    max_messages: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default="20"
    )

    # Metrics
    message_count: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default="0"
    )
    total_tokens_used: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default="0"
    )
    total_cost_usd: Mapped[Decimal] = mapped_column(
        sa.Numeric(10, 6), nullable=False, server_default="0.000000"
    )


class ConversationMessage(Base, UUIDv7PrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, OrgScopedMixin):
    """Represents a message within a conversation.

    Stores user queries and AI responses with full context.
    Includes metadata for retrieval, citations, and performance tracking.
    """

    __tablename__ = "conversation_messages"

    # Core identifiers
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Message content and type
    message_type: Mapped[str] = mapped_column(
        sa.String(32), nullable=False, index=True
    )  # 'user', 'assistant', 'system'
    content: Mapped[str] = mapped_column(sa.Text, nullable=False)
    role: Mapped[str] = mapped_column(
        sa.String(32), nullable=False
    )  # 'user', 'assistant', 'system'

    # Message ordering
    message_order: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, index=True
    )
    parent_message_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("conversation_messages.id", ondelete="SET NULL"),
        nullable=True,
    )

    # AI request/response linkage
    ai_request_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("ai_requests.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # Message metadata
    message_metadata: Mapped[dict[str, Any]] = mapped_column(
        postgresql.JSONB, nullable=False, server_default="{}"
    )


class AIRequest(Base, UUIDv7PrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, OrgScopedMixin, AuditActorMixin):
    """Represents an AI generation request.

    Stores comprehensive information about each AI request including
    prompts, context, configuration, and performance metrics.
    """

    __tablename__ = "ai_requests"

    # Core identifiers
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Request content
    user_query: Mapped[str] = mapped_column(sa.Text, nullable=False)
    system_prompt: Mapped[str] = mapped_column(sa.Text, nullable=False)
    full_prompt: Mapped[str] = mapped_column(sa.Text, nullable=False)

    # Provider and model information
    provider: Mapped[str] = mapped_column(
        sa.String(64), nullable=False, index=True
    )  # 'openai', 'anthropic', 'google', 'ollama', 'openrouter'
    model_name: Mapped[str] = mapped_column(
        sa.String(128), nullable=False, index=True
    )

    # Configuration
    temperature: Mapped[Decimal] = mapped_column(
        sa.Numeric(3, 2), nullable=False, server_default="0.70"
    )
    max_tokens: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default="1024"
    )
    top_p: Mapped[Decimal] = mapped_column(
        sa.Numeric(3, 2), nullable=False, server_default="0.95"
    )

    # Context and retrieval
    context_size: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default="0"
    )
    retrieval_count: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default="0"
    )
    context_tokens: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default="0"
    )

    # Streaming
    is_streaming: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, server_default="false"
    )
    stream_id: Mapped[Optional[str]] = mapped_column(
        sa.String(128), nullable=True
    )

    # Status and lifecycle
    status: Mapped[str] = mapped_column(
        sa.String(32), nullable=False, server_default="pending", index=True
    )
    error_message: Mapped[Optional[str]] = mapped_column(sa.Text, nullable=True)

    # Timing metrics
    total_latency_ms: Mapped[Optional[int]] = mapped_column(sa.Integer, nullable=True)
    prompt_build_time_ms: Mapped[Optional[int]] = mapped_column(sa.Integer, nullable=True)
    retrieval_latency_ms: Mapped[Optional[int]] = mapped_column(sa.Integer, nullable=True)
    llm_latency_ms: Mapped[Optional[int]] = mapped_column(sa.Integer, nullable=True)

    # Request metadata
    request_metadata: Mapped[dict[str, Any]] = mapped_column(
        postgresql.JSONB, nullable=False, server_default="{}"
    )


class AIResponse(Base, UUIDv7PrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, OrgScopedMixin):
    """Represents an AI generation response.

    Stores the generated response along with comprehensive metrics
    including token usage, costs, citations, and quality indicators.
    """

    __tablename__ = "ai_responses"

    # Core identifiers
    ai_request_id: Mapped[uuid.UUID] = mapped_column(
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("ai_requests.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )

    # Response content
    generated_content: Mapped[str] = mapped_column(sa.Text, nullable=False)
    raw_response: Mapped[dict[str, Any]] = mapped_column(
        postgresql.JSONB, nullable=False
    )

    # Token usage
    prompt_tokens: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default="0"
    )
    completion_tokens: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default="0"
    )
    total_tokens: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default="0"
    )

    # Quality and safety
    confidence_score: Mapped[Optional[Decimal]] = mapped_column(
        sa.Numeric(5, 4), nullable=True
    )
    hallucination_detected: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, server_default="false"
    )
    safety_check_passed: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, server_default="true"
    )

    # Citations
    citation_count: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default="0"
    )

    # Cost tracking
    cost_usd: Mapped[Decimal] = mapped_column(
        sa.Numeric(10, 6), nullable=False, server_default="0.000000"
    )

    # Response metadata
    response_metadata: Mapped[dict[str, Any]] = mapped_column(
        postgresql.JSONB, nullable=False, server_default="{}"
    )

    # Finish reason
    finish_reason: Mapped[Optional[str]] = mapped_column(
        sa.String(64), nullable=True
    )  # 'stop', 'length', 'content_filter', 'tool_calls', etc.


class Citation(Base, UUIDv7PrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, OrgScopedMixin):
    """Represents a citation linking AI responses to source documents.

    Stores detailed citation information including source document,
    version, page numbers, chunk IDs, and confidence scores.
    """

    __tablename__ = "citations"

    # Core identifiers
    ai_response_id: Mapped[uuid.UUID] = mapped_column(
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("ai_responses.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Source document information
    document_id: Mapped[uuid.UUID] = mapped_column(
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    document_version_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("document_versions.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Chunk information
    chunk_id: Mapped[uuid.UUID] = mapped_column(
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("document_chunks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Citation details
    page_number: Mapped[Optional[int]] = mapped_column(sa.Integer, nullable=True, index=True)
    citation_text: Mapped[str] = mapped_column(sa.Text, nullable=False)
    citation_order: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, index=True
    )

    # Confidence and relevance
    confidence_score: Mapped[Decimal] = mapped_column(
        sa.Numeric(5, 4), nullable=False, server_default="0.8000"
    )
    relevance_score: Mapped[Optional[Decimal]] = mapped_column(
        sa.Numeric(5, 4), nullable=True
    )

    # Position in response
    start_char_offset: Mapped[Optional[int]] = mapped_column(sa.Integer, nullable=True)
    end_char_offset: Mapped[Optional[int]] = mapped_column(sa.Integer, nullable=True)

    # Citation metadata
    citation_metadata: Mapped[dict[str, Any]] = mapped_column(
        postgresql.JSONB, nullable=False, server_default="{}"
    )


class AIMetric(Base, UUIDv7PrimaryKeyMixin, TimestampMixin, OrgScopedMixin):
    """Represents performance metrics for AI operations.

    Tracks various metrics for monitoring, optimization, and analytics.
    """

    __tablename__ = "ai_metrics"

    # Core identifiers
    ai_request_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("ai_requests.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    ai_response_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("ai_responses.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # Metric information
    metric_type: Mapped[str] = mapped_column(
        sa.String(64), nullable=False, index=True
    )
    metric_value: Mapped[Decimal] = mapped_column(
        sa.Numeric(20, 4), nullable=False
    )
    metric_unit: Mapped[Optional[str]] = mapped_column(sa.String(32), nullable=True)
    metric_dimensions: Mapped[dict[str, Any]] = mapped_column(
        postgresql.JSONB, nullable=False, server_default="{}"
    )

    # Timestamp
    collected_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default="now()", index=True
    )