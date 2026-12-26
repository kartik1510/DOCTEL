"""Conversation Service.

Implements conversation management including:
- Conversation creation
- Conversation history
- Session memory
- Message persistence
- Conversation metadata
- Context window management

Per Sprint 6 requirements.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import and_, select

from docintel_api.kernel.db.session import session_scope
from docintel_api.modules.ai.models import Conversation, ConversationMessage

logger = logging.getLogger(__name__)


@dataclass
class ConversationSummary:
    """Summary of a conversation."""

    conversation_id: uuid.UUID
    title: Optional[str]
    message_count: int
    total_tokens: int
    total_cost: Decimal
    created_at: datetime
    updated_at: datetime
    status: str


@dataclass
class MessageInfo:
    """Information about a message."""

    message_id: uuid.UUID
    conversation_id: uuid.UUID
    message_type: str
    role: str
    content: str
    message_order: int
    created_at: datetime
    metadata: dict[str, Any]


@dataclass
class ConversationContext:
    """Context for a conversation."""

    conversation_id: uuid.UUID
    org_id: uuid.UUID
    workspace_id: uuid.UUID
    user_id: uuid.UUID
    title: Optional[str]
    message_count: int
    total_tokens_used: int
    context_window_size: int
    max_messages: int
    status: str


class ConversationService:
    """Manages conversations and message persistence.

    Provides session memory and context window management for
    multi-turn AI interactions.
    """

    def __init__(
        self,
        default_context_window_size: int = 4096,
        default_max_messages: int = 20,
    ):
        """Initialize the conversation service.

        Args:
            default_context_window_size: Default context window size in tokens
            default_max_messages: Default maximum messages in history
        """
        self.default_context_window_size = default_context_window_size
        self.default_max_messages = default_max_messages

    async def create_conversation(
        self,
        org_id: uuid.UUID,
        workspace_id: uuid.UUID,
        user_id: uuid.UUID,
        title: Optional[str] = None,
        description: Optional[str] = None,
        metadata: dict[str, Any] | None = None,
        context_window_size: Optional[int] = None,
        max_messages: Optional[int] = None,
    ) -> Conversation:
        """Create a new conversation.

        Args:
            org_id: Organization ID
            workspace_id: Workspace ID
            user_id: User ID
            title: Optional title
            description: Optional description
            metadata: Optional metadata
            context_window_size: Custom context window size
            max_messages: Custom max messages

        Returns:
            Created conversation
        """
        async with session_scope() as session:
            conversation = Conversation(
                org_id=org_id,
                workspace_id=workspace_id,
                user_id=user_id,
                title=title,
                description=description,
                conversation_metadata=metadata or {},
                status="active",
                context_window_size=context_window_size or self.default_context_window_size,
                max_messages=max_messages or self.default_max_messages,
                message_count=0,
                total_tokens_used=0,
                total_cost_usd=Decimal("0.000000"),
            )

            session.add(conversation)
            await session.commit()
            await session.refresh(conversation)

            logger.info(f"Created conversation {conversation.id} for user {user_id}")
            return conversation

    async def get_conversation(
        self,
        conversation_id: uuid.UUID,
        org_id: uuid.UUID,
        user_id: Optional[uuid.UUID] = None,
    ) -> Optional[Conversation]:
        """Get a conversation by ID.

        Args:
            conversation_id: Conversation ID
            org_id: Organization ID for scoping (always required)
            user_id: If supplied, the conversation must also belong to this
                user. **Every request-serving caller must pass this** so a
                user can never read or append to another user's conversation
                in the same org. ``user_id`` is left optional only for trusted
                background workers (e.g. title backfill) that already operate
                under stricter constraints.

        Returns:
            Conversation or None
        """
        async with session_scope() as session:
            conditions = [
                Conversation.id == conversation_id,
                Conversation.org_id == org_id,
                Conversation.deleted_at.is_(None),
            ]
            if user_id is not None:
                conditions.append(Conversation.user_id == user_id)
            result = await session.execute(
                select(Conversation).where(and_(*conditions))
            )
            return result.scalar_one_or_none()

    async def get_conversation_context(
        self,
        conversation_id: uuid.UUID,
        org_id: uuid.UUID,
    ) -> Optional[ConversationContext]:
        """Get conversation context for AI generation.

        Args:
            conversation_id: Conversation ID
            org_id: Organization ID

        Returns:
            Conversation context or None
        """
        conversation = await self.get_conversation(conversation_id, org_id)
        if not conversation:
            return None

        return ConversationContext(
            conversation_id=conversation.id,
            org_id=conversation.org_id,
            workspace_id=conversation.workspace_id,
            user_id=conversation.user_id,
            title=conversation.title,
            message_count=conversation.message_count,
            total_tokens_used=conversation.total_tokens_used,
            context_window_size=conversation.context_window_size,
            max_messages=conversation.max_messages,
            status=conversation.status,
        )

    async def list_conversations(
        self,
        org_id: uuid.UUID,
        user_id: Optional[uuid.UUID] = None,
        workspace_id: Optional[uuid.UUID] = None,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[ConversationSummary]:
        """List conversations with filtering.

        Args:
            org_id: Organization ID
            user_id: Filter by user ID
            workspace_id: Filter by workspace ID
            status: Filter by status
            limit: Maximum results
            offset: Offset for pagination

        Returns:
            List of conversation summaries
        """
        async with session_scope() as session:
            conditions = [
                Conversation.org_id == org_id,
                Conversation.deleted_at.is_(None),
            ]

            if user_id:
                conditions.append(Conversation.user_id == user_id)
            if workspace_id:
                conditions.append(Conversation.workspace_id == workspace_id)
            if status:
                conditions.append(Conversation.status == status)

            result = await session.execute(
                select(Conversation)
                .where(and_(*conditions))
                .order_by(Conversation.updated_at.desc())
                .limit(limit)
                .offset(offset)
            )

            conversations = result.scalars().all()

            return [
                ConversationSummary(
                    conversation_id=conv.id,
                    title=conv.title,
                    message_count=conv.message_count,
                    total_tokens=conv.total_tokens_used,
                    total_cost=conv.total_cost_usd,
                    created_at=conv.created_at,
                    updated_at=conv.updated_at,
                    status=conv.status,
                )
                for conv in conversations
            ]

    async def add_message(
        self,
        conversation_id: uuid.UUID,
        org_id: uuid.UUID,
        user_id: uuid.UUID,
        message_type: str,
        role: str,
        content: str,
        parent_message_id: Optional[uuid.UUID] = None,
        ai_request_id: Optional[uuid.UUID] = None,
        metadata: dict[str, Any] | None = None,
    ) -> ConversationMessage:
        """Add a message to a conversation.

        Args:
            conversation_id: Conversation ID
            org_id: Organization ID
            user_id: User ID
            message_type: Message type ('user', 'assistant', 'system')
            role: Message role
            content: Message content
            parent_message_id: Parent message ID
            ai_request_id: Associated AI request ID
            metadata: Optional metadata

        Returns:
            Created message
        """
        async with session_scope() as session:
            # Look up the conversation in the SAME session we'll mutate.
            # Org AND user scope: a caller must own the conversation before
            # they can append to it, so a user cannot chat-poison a
            # peer's conversation.
            result = await session.execute(
                select(Conversation).where(
                    and_(
                        Conversation.id == conversation_id,
                        Conversation.org_id == org_id,
                        Conversation.user_id == user_id,
                        Conversation.deleted_at.is_(None),
                    )
                )
            )
            conversation = result.scalar_one_or_none()
            if not conversation:
                raise ValueError(f"Conversation {conversation_id} not found")

            message_order = conversation.message_count + 1

            message = ConversationMessage(
                org_id=org_id,
                conversation_id=conversation_id,
                user_id=user_id,
                message_type=message_type,
                role=role,
                content=content,
                message_order=message_order,
                parent_message_id=parent_message_id,
                ai_request_id=ai_request_id,
                message_metadata=metadata or {},
            )

            session.add(message)

            # Update conversation message count
            conversation.message_count = message_order

            # session_scope auto-commits on clean exit.
            await session.flush()
            await session.refresh(message)

            logger.info(f"Added message {message.id} to conversation {conversation_id}")
            return message

    async def get_conversation_messages(
        self,
        conversation_id: uuid.UUID,
        org_id: uuid.UUID,
        limit: Optional[int] = None,
        include_system: bool = False,
        user_id: Optional[uuid.UUID] = None,
    ) -> list[MessageInfo]:
        """Get messages from a conversation.

        Args:
            conversation_id: Conversation ID
            org_id: Organization ID (always required)
            user_id: If supplied, the messages are additionally restricted to
                this user. **Every request-serving caller must pass this**;
                without it any user in the org could read every other user's
                chat content.
            limit: Maximum messages to retrieve
            include_system: Whether to include system messages

        Returns:
            List of messages
        """
        async with session_scope() as session:
            conditions = [
                ConversationMessage.conversation_id == conversation_id,
                ConversationMessage.org_id == org_id,
                ConversationMessage.deleted_at.is_(None),
            ]
            if user_id is not None:
                conditions.append(ConversationMessage.user_id == user_id)

            if not include_system:
                conditions.append(ConversationMessage.message_type != "system")

            query = (
                select(ConversationMessage)
                .where(and_(*conditions))
                .order_by(ConversationMessage.message_order.asc())
            )

            if limit:
                query = query.limit(limit)

            result = await session.execute(query)
            messages = result.scalars().all()

            return [
                MessageInfo(
                    message_id=msg.id,
                    conversation_id=msg.conversation_id,
                    message_type=msg.message_type,
                    role=msg.role,
                    content=msg.content,
                    message_order=msg.message_order,
                    created_at=msg.created_at,
                    metadata=msg.message_metadata,
                )
                for msg in messages
            ]

    async def get_conversation_history_for_llm(
        self,
        conversation_id: uuid.UUID,
        org_id: uuid.UUID,
        max_tokens: int = 4096,
    ) -> list[dict[str, str]]:
        """Get conversation history formatted for LLM consumption.

        Args:
            conversation_id: Conversation ID
            org_id: Organization ID
            max_tokens: Maximum tokens for history

        Returns:
            List of message dictionaries for LLM
        """
        conversation = await self.get_conversation(conversation_id, org_id)
        if not conversation:
            return []

        # Get messages (most recent first for token budgeting)
        messages = await self.get_conversation_messages(
            conversation_id,
            org_id,
            limit=conversation.max_messages,
            include_system=False,
        )

        # Convert to LLM format and reverse to most recent first
        llm_messages = [
            {"role": msg.role, "content": msg.content}
            for msg in reversed(messages)
        ]

        # Simple token budgeting (4 chars per token estimate)
        current_tokens = 0
        selected_messages = []

        for message in llm_messages:
            message_tokens = len(message["content"]) // 4
            if current_tokens + message_tokens <= max_tokens:
                selected_messages.append(message)
                current_tokens += message_tokens
            else:
                break

        # Reverse back to chronological order
        return list(reversed(selected_messages))

    async def update_conversation_metadata(
        self,
        conversation_id: uuid.UUID,
        org_id: uuid.UUID,
        metadata: dict[str, Any],
    ) -> Optional[Conversation]:
        """Update conversation metadata.

        Args:
            conversation_id: Conversation ID
            org_id: Organization ID
            metadata: New metadata (merged with existing)

        Returns:
            Updated conversation or None
        """
        async with session_scope() as session:
            # Load in the SAME session we'll mutate — see
            # ``delete_conversation`` for why.
            result = await session.execute(
                select(Conversation).where(
                    and_(
                        Conversation.id == conversation_id,
                        Conversation.org_id == org_id,
                        Conversation.deleted_at.is_(None),
                    )
                )
            )
            conversation = result.scalar_one_or_none()
            if conversation is None:
                return None

            # Merge metadata
            conversation.conversation_metadata = {
                **conversation.conversation_metadata,
                **metadata,
            }
            # session_scope auto-commits on clean exit.

            logger.info(f"Updated metadata for conversation {conversation_id}")
            return conversation

    async def update_conversation_stats(
        self,
        conversation_id: uuid.UUID,
        org_id: uuid.UUID,
        tokens_used: int,
        cost_usd: Decimal,
    ) -> Optional[Conversation]:
        """Update conversation usage statistics.

        Args:
            conversation_id: Conversation ID
            org_id: Organization ID
            tokens_used: Tokens used in this request
            cost_usd: Cost of this request

        Returns:
            Updated conversation or None
        """
        async with session_scope() as session:
            result = await session.execute(
                select(Conversation).where(
                    and_(
                        Conversation.id == conversation_id,
                        Conversation.org_id == org_id,
                        Conversation.deleted_at.is_(None),
                    )
                )
            )
            conversation = result.scalar_one_or_none()
            if not conversation:
                return None

            conversation.total_tokens_used += tokens_used
            conversation.total_cost_usd += cost_usd

            # session_scope auto-commits on clean exit.
            return conversation

    async def delete_conversation(
        self,
        conversation_id: uuid.UUID,
        org_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> bool:
        """Soft delete a conversation.

        Args:
            conversation_id: Conversation ID
            org_id: Organization ID

        Returns:
            True if deleted, False otherwise
        """
        async with session_scope() as session:
            # Ownership is part of the delete predicate: org membership alone
            # does not permit deleting another user's conversation.
            result = await session.execute(
                select(Conversation).where(
                    and_(
                        Conversation.id == conversation_id,
                        Conversation.org_id == org_id,
                        Conversation.user_id == user_id,
                        Conversation.deleted_at.is_(None),
                    )
                )
            )
            conversation = result.scalar_one_or_none()
            if conversation is None:
                return False

            conversation.deleted_at = datetime.utcnow()
            conversation.status = "deleted"
            # session_scope auto-commits on clean exit.
            logger.info(f"Deleted conversation {conversation_id}")
            return True

    async def generate_conversation_title(
        self,
        conversation_id: uuid.UUID,
        org_id: uuid.UUID,
        first_message: str,
    ) -> str:
        """Generate a title for a conversation based on first message.

        Args:
            conversation_id: Conversation ID
            org_id: Organization ID
            first_message: First user message

        Returns:
            Generated title
        """
        # Simple title generation - take first 50 chars
        title = first_message[:50]
        if len(first_message) > 50:
            title += "..."

        # Remove newlines and extra whitespace
        title = " ".join(title.split())

        # Update conversation with generated title
        await self.update_conversation_metadata(
            conversation_id,
            org_id,
            {"auto_generated_title": True}
        )

        async with session_scope() as session:
            conversation = await self.get_conversation(conversation_id, org_id)
            if conversation:
                conversation.title = title
                await session.commit()

        return title