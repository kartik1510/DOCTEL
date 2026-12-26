"""AI generation engine schema (Sprint 6).

Creates:
- conversations
- conversation_messages
- ai_requests
- ai_responses
- citations
- ai_metrics
- All RLS policies for the multi-tenant tables above.
- Indexes for performance and queries.

Per Sprint 6 requirements for AI Generation Engine.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0004_ai_generation_engine"
down_revision: Union[str, None] = "0003_knowledge_indexing"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Multi-tenant tables (have org_id + RLS).
_RLS_TABLES = (
    "conversations",
    "conversation_messages",
    "ai_requests",
    "ai_responses",
    "citations",
    "ai_metrics",
)


def upgrade() -> None:
    # ----------------------------------------------------------------------
    # conversations
    # ----------------------------------------------------------------------
    op.create_table(
        "conversations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("title", sa.String(256), nullable=True),
        sa.Column("description", sa.Text, nullable=True),
        sa.Column("conversation_metadata", postgresql.JSONB, nullable=False, server_default=sa.text("'{}'")),
        sa.Column("status", sa.String(32), nullable=False, server_default="active"),
        sa.Column("context_window_size", sa.Integer, nullable=False, server_default="4096"),
        sa.Column("max_messages", sa.Integer, nullable=False, server_default="20"),
        sa.Column("message_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("total_tokens_used", sa.Integer, nullable=False, server_default="0"),
        sa.Column("total_cost_usd", sa.Numeric(10, 6), nullable=False, server_default="0.000000"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.Index("ix_conversations_org_id", "org_id"),
        sa.Index("ix_conversations_user_id", "user_id"),
        sa.Index("ix_conversations_workspace_id", "workspace_id"),
        sa.Index("ix_conversations_status", "status"),
    )

    # ----------------------------------------------------------------------
    # ai_requests
    # (Created BEFORE conversation_messages because conversation_messages
    #  has a foreign key to ai_requests.)
    # ----------------------------------------------------------------------
    op.create_table(
        "ai_requests",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("updated_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("conversation_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_query", sa.Text, nullable=False),
        sa.Column("system_prompt", sa.Text, nullable=False),
        sa.Column("full_prompt", sa.Text, nullable=False),
        sa.Column("provider", sa.String(64), nullable=False),
        sa.Column("model_name", sa.String(128), nullable=False),
        sa.Column("temperature", sa.Numeric(3, 2), nullable=False, server_default="0.70"),
        sa.Column("max_tokens", sa.Integer, nullable=False, server_default="1024"),
        sa.Column("top_p", sa.Numeric(3, 2), nullable=False, server_default="0.95"),
        sa.Column("context_size", sa.Integer, nullable=False, server_default="0"),
        sa.Column("retrieval_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("context_tokens", sa.Integer, nullable=False, server_default="0"),
        sa.Column("is_streaming", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("stream_id", sa.String(128), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("error_message", sa.Text, nullable=True),
        sa.Column("total_latency_ms", sa.Integer, nullable=True),
        sa.Column("prompt_build_time_ms", sa.Integer, nullable=True),
        sa.Column("retrieval_latency_ms", sa.Integer, nullable=True),
        sa.Column("llm_latency_ms", sa.Integer, nullable=True),
        sa.Column("request_metadata", postgresql.JSONB, nullable=False, server_default=sa.text("'{}'")),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"], ondelete="SET NULL"),
        sa.Index("ix_ai_requests_org_id", "org_id"),
        sa.Index("ix_ai_requests_conversation_id", "conversation_id"),
        sa.Index("ix_ai_requests_user_id", "user_id"),
        sa.Index("ix_ai_requests_workspace_id", "workspace_id"),
        sa.Index("ix_ai_requests_provider", "provider"),
        sa.Index("ix_ai_requests_model_name", "model_name"),
        sa.Index("ix_ai_requests_status", "status"),
    )

    # ----------------------------------------------------------------------
    # conversation_messages (FK -> ai_requests)
    # ----------------------------------------------------------------------
    op.create_table(
        "conversation_messages",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("conversation_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("message_type", sa.String(32), nullable=False),
        sa.Column("content", sa.Text, nullable=False),
        sa.Column("role", sa.String(32), nullable=False),
        sa.Column("message_order", sa.Integer, nullable=False),
        sa.Column("parent_message_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("ai_request_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("message_metadata", postgresql.JSONB, nullable=False, server_default=sa.text("'{}'")),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["parent_message_id"], ["conversation_messages.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["ai_request_id"], ["ai_requests.id"], ondelete="SET NULL"),
        sa.Index("ix_conversation_messages_org_id", "org_id"),
        sa.Index("ix_conversation_messages_conversation_id", "conversation_id"),
        sa.Index("ix_conversation_messages_user_id", "user_id"),
        sa.Index("ix_conversation_messages_message_type", "message_type"),
        sa.Index("ix_conversation_messages_message_order", "message_order"),
        sa.Index("ix_conversation_messages_ai_request_id", "ai_request_id"),
    )

    # ----------------------------------------------------------------------
    # ai_responses
    # ----------------------------------------------------------------------
    op.create_table(
        "ai_responses",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ai_request_id", postgresql.UUID(as_uuid=True), nullable=False, unique=True),
        sa.Column("generated_content", sa.Text, nullable=False),
        sa.Column("raw_response", postgresql.JSONB, nullable=False),
        sa.Column("prompt_tokens", sa.Integer, nullable=False, server_default="0"),
        sa.Column("completion_tokens", sa.Integer, nullable=False, server_default="0"),
        sa.Column("total_tokens", sa.Integer, nullable=False, server_default="0"),
        sa.Column("confidence_score", sa.Numeric(5, 4), nullable=True),
        sa.Column("hallucination_detected", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("safety_check_passed", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("citation_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("cost_usd", sa.Numeric(10, 6), nullable=False, server_default="0.000000"),
        sa.Column("response_metadata", postgresql.JSONB, nullable=False, server_default=sa.text("'{}'")),
        sa.Column("finish_reason", sa.String(64), nullable=True),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["ai_request_id"], ["ai_requests.id"], ondelete="CASCADE"),
        sa.Index("ix_ai_responses_org_id", "org_id"),
        sa.Index("ix_ai_responses_ai_request_id", "ai_request_id"),
    )

    # ----------------------------------------------------------------------
    # citations
    # ----------------------------------------------------------------------
    op.create_table(
        "citations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ai_response_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("document_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("document_version_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("chunk_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("page_number", sa.Integer, nullable=True),
        sa.Column("citation_text", sa.Text, nullable=False),
        sa.Column("citation_order", sa.Integer, nullable=False),
        sa.Column("confidence_score", sa.Numeric(5, 4), nullable=False, server_default="0.8000"),
        sa.Column("relevance_score", sa.Numeric(5, 4), nullable=True),
        sa.Column("start_char_offset", sa.Integer, nullable=True),
        sa.Column("end_char_offset", sa.Integer, nullable=True),
        sa.Column("citation_metadata", postgresql.JSONB, nullable=False, server_default=sa.text("'{}'")),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["ai_response_id"], ["ai_responses.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["document_version_id"], ["document_versions.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["chunk_id"], ["document_chunks.id"], ondelete="CASCADE"),
        sa.Index("ix_citations_org_id", "org_id"),
        sa.Index("ix_citations_ai_response_id", "ai_response_id"),
        sa.Index("ix_citations_document_id", "document_id"),
        sa.Index("ix_citations_chunk_id", "chunk_id"),
        sa.Index("ix_citations_page_number", "page_number"),
        sa.Index("ix_citations_citation_order", "citation_order"),
    )

    # ----------------------------------------------------------------------
    # ai_metrics
    # ----------------------------------------------------------------------
    op.create_table(
        "ai_metrics",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("ai_request_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("ai_response_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("metric_type", sa.String(64), nullable=False),
        sa.Column("metric_value", sa.Numeric(20, 4), nullable=False),
        sa.Column("metric_unit", sa.String(32), nullable=True),
        sa.Column("metric_dimensions", postgresql.JSONB, nullable=False, server_default=sa.text("'{}'")),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["ai_request_id"], ["ai_requests.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["ai_response_id"], ["ai_responses.id"], ondelete="SET NULL"),
        sa.Index("ix_ai_metrics_org_id", "org_id"),
        sa.Index("ix_ai_metrics_ai_request_id", "ai_request_id"),
        sa.Index("ix_ai_metrics_ai_response_id", "ai_response_id"),
        sa.Index("ix_ai_metrics_metric_type", "metric_type"),
        sa.Index("ix_ai_metrics_collected_at", "collected_at"),
    )

    # ----------------------------------------------------------------------
    # RLS Policies for multi-tenant tables
    # ----------------------------------------------------------------------
    for table_name in _RLS_TABLES:
        # Enable RLS
        op.execute(f"ALTER TABLE {table_name} ENABLE ROW LEVEL SECURITY")

        # Create policy: users can access rows from their org
        op.execute(f"""
            CREATE POLICY {table_name}_org_isolation ON {table_name}
            USING (org_id = current_setting('app.tenant_id')::uuid)
        """)

        # Create policy: service role can bypass
        op.execute(f"""
            CREATE POLICY {table_name}_service_bypass ON {table_name}
            TO service_role
            USING (true)
        """)

    # ----------------------------------------------------------------------
    # Performance indexes
    # ----------------------------------------------------------------------
    # Conversation lookups by user/workspace
    op.create_index(
        "idx_conversations_user_workspace",
        "conversations",
        ["user_id", "workspace_id"]
    )

    # Message conversation ordering
    op.create_index(
        "idx_conversation_messages_conversation_order",
        "conversation_messages",
        ["conversation_id", "message_order"]
    )

    # AI request lookups by conversation
    op.create_index(
        "idx_ai_requests_conversation_created",
        "ai_requests",
        ["conversation_id", "created_at"]
    )

    # Citation lookups by document
    op.create_index(
        "idx_citations_document_response",
        "citations",
        ["document_id", "ai_response_id"]
    )


def downgrade() -> None:
    # ----------------------------------------------------------------------
    # Drop performance indexes
    # ----------------------------------------------------------------------
    op.drop_index("idx_citations_document_response", "citations")
    op.drop_index("idx_ai_requests_conversation_created", "ai_requests")
    op.drop_index("idx_conversation_messages_conversation_order", "conversation_messages")
    op.drop_index("idx_conversations_user_workspace", "conversations")

    # ----------------------------------------------------------------------
    # Drop RLS policies
    # ----------------------------------------------------------------------
    for table_name in reversed(_RLS_TABLES):
        op.execute(f"DROP POLICY IF EXISTS {table_name}_org_isolation ON {table_name}")
        op.execute(f"DROP POLICY IF EXISTS {table_name}_service_bypass ON {table_name}")
        op.execute(f"ALTER TABLE {table_name} DISABLE ROW LEVEL SECURITY")

    # ----------------------------------------------------------------------
    # Drop tables
    # ----------------------------------------------------------------------
    op.drop_table("ai_metrics")
    op.drop_table("citations")
    op.drop_table("ai_responses")
    op.drop_table("ai_requests")
    op.drop_table("conversation_messages")
    op.drop_table("conversations")