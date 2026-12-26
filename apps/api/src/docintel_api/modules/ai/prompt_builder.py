"""Prompt Builder.

Modular prompt construction system for AI requests.

Builds prompts from:
- System prompt
- Organization context
- Workspace context
- User query
- Retrieved chunks
- Conversation history
- Safety instructions
- Citation instructions

Supports prompt versioning.

Per Sprint 6 requirements.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional

from docintel_api.modules.ai.token_budget import TokenBudgetManager

logger = logging.getLogger(__name__)


@dataclass
class PromptContext:
    """Context information for prompt building."""

    org_id: uuid.UUID
    workspace_id: uuid.UUID
    user_id: uuid.UUID
    conversation_id: Optional[uuid.UUID] = None
    org_name: Optional[str] = None
    workspace_name: Optional[str] = None
    user_name: Optional[str] = None
    org_metadata: dict[str, Any] = field(default_factory=dict)
    workspace_metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class RetrievedContext:
    """Retrieved document context for inclusion in prompt."""

    chunks: list[dict[str, Any]] = field(default_factory=list)
    query: str = ""
    retrieval_method: str = ""
    total_chunks: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class ConversationHistory:
    """Conversation history for context."""

    messages: list[dict[str, str]] = field(default_factory=list)
    max_messages: int = 10
    total_tokens: int = 0


@dataclass
class PromptComponents:
    """Individual components of a prompt."""

    system_prompt: str = ""
    org_context: str = ""
    workspace_context: str = ""
    user_context: str = ""
    retrieved_context: str = ""
    conversation_history: str = ""
    user_query: str = ""
    safety_instructions: str = ""
    citation_instructions: str = ""
    additional_instructions: str = ""


@dataclass
class BuiltPrompt:
    """Result of prompt building."""

    full_prompt: str
    system_prompt: str
    components: PromptComponents
    version: str
    built_at: datetime
    token_count: int
    metadata: dict[str, Any]


class PromptBuilder:
    """Builds modular prompts for AI requests.

    Constructs prompts from various components while managing
    token budgets and supporting versioning.
    """

    # Prompt templates
    DEFAULT_SYSTEM_PROMPT = """You are a helpful AI assistant that answers questions based on the provided document context.

Your role is to:
- Answer questions accurately using only the information provided in the context
- Cite your sources properly when referencing specific information
- Acknowledge when you don't have sufficient information to answer
- Be concise and direct in your responses
- Maintain a professional and helpful tone

You should:
- Always ground your answers in the retrieved document content
- Provide specific citations for factual claims
- Indicate when information is not available in the context
- Avoid speculation or assumptions beyond the provided context
"""

    SAFETY_INSTRUCTIONS = """
IMPORTANT SAFETY GUIDELINES:
- Do not generate harmful, illegal, or unethical content
- Do not provide medical, legal, or financial advice
- Do not generate content that promotes discrimination or hate
- Refuse requests that violate these guidelines
- If a request is unsafe, respond with a polite refusal
"""

    CITATION_INSTRUCTIONS = """
CITATION REQUIREMENTS:
- Cite all sources used in your response
- Use the format [Source X] where X is the source number
- Include page numbers when available
- Ensure every factual claim has a corresponding citation
- Do not cite sources that were not actually used
"""

    ORG_CONTEXT_TEMPLATE = """Organization Context:
- Organization: {org_name}
- Organization ID: {org_id}
"""

    WORKSPACE_CONTEXT_TEMPLATE = """Workspace Context:
- Workspace: {workspace_name}
- Workspace ID: {workspace_id}
"""

    USER_CONTEXT_TEMPLATE = """User Context:
- User: {user_name}
- User ID: {user_id}
"""

    RETRIEVED_CONTEXT_TEMPLATE = """Retrieved Context:
{retrieved_chunks}

Total chunks retrieved: {total_chunks}
Retrieval method: {retrieval_method}
"""

    CONVERSATION_HISTORY_TEMPLATE = """Conversation History:
{conversation_messages}
"""

    def __init__(
        self,
        token_budget_manager: Optional[TokenBudgetManager] = None,
        default_system_prompt: Optional[str] = None,
    ):
        """Initialize the prompt builder.

        Args:
            token_budget_manager: Token budget manager for optimization
            default_system_prompt: Default system prompt template
        """
        self.token_budget_manager = token_budget_manager or TokenBudgetManager()
        self.default_system_prompt = default_system_prompt or self.DEFAULT_SYSTEM_PROMPT
        self.prompt_versions: dict[str, dict[str, Any]] = {}

    def build_prompt(
        self,
        user_query: str,
        prompt_context: PromptContext,
        retrieved_context: RetrievedContext,
        conversation_history: Optional[ConversationHistory] = None,
        system_prompt: Optional[str] = None,
        safety_instructions: Optional[str] = None,
        citation_instructions: Optional[str] = None,
        additional_instructions: Optional[str] = None,
        model_name: Optional[str] = None,
        version: str = "1.0",
    ) -> BuiltPrompt:
        """Build a complete prompt for AI generation.

        Args:
            user_query: User's query/question
            prompt_context: Context about org, workspace, user
            retrieved_context: Retrieved document chunks
            conversation_history: Previous conversation messages
            system_prompt: Custom system prompt (overrides default)
            safety_instructions: Custom safety instructions
            citation_instructions: Custom citation instructions
            additional_instructions: Additional custom instructions
            model_name: Model name for token budgeting
            version: Prompt version identifier

        Returns:
            BuiltPrompt with full prompt and metadata
        """
        # Build individual components
        components = self._build_components(
            user_query=user_query,
            prompt_context=prompt_context,
            retrieved_context=retrieved_context,
            conversation_history=conversation_history,
            system_prompt=system_prompt,
            safety_instructions=safety_instructions,
            citation_instructions=citation_instructions,
            additional_instructions=additional_instructions,
        )

        # Combine components into full prompt
        full_prompt = self._combine_components(components)

        # Optimize if needed
        optimized_prompt = self._optimize_prompt(
            full_prompt,
            components,
            model_name=model_name,
        )

        # Count tokens
        token_count = self.token_budget_manager.count_tokens(
            optimized_prompt, model_name
        ).total_tokens

        built_prompt = BuiltPrompt(
            full_prompt=optimized_prompt,
            system_prompt=components.system_prompt,
            components=components,
            version=version,
            built_at=datetime.utcnow(),
            token_count=token_count,
            metadata={
                "org_id": str(prompt_context.org_id),
                "workspace_id": str(prompt_context.workspace_id),
                "user_id": str(prompt_context.user_id),
                "retrieved_chunks": len(retrieved_context.chunks),
                "conversation_messages": len(conversation_history.messages) if conversation_history else 0,
            },
        )

        # Store prompt version
        self._store_prompt_version(version, built_prompt)

        return built_prompt

    def _build_components(
        self,
        user_query: str,
        prompt_context: PromptContext,
        retrieved_context: RetrievedContext,
        conversation_history: Optional[ConversationHistory],
        system_prompt: Optional[str],
        safety_instructions: Optional[str],
        citation_instructions: Optional[str],
        additional_instructions: Optional[str],
    ) -> PromptComponents:
        """Build individual prompt components.

        Args:
            user_query: User's query
            prompt_context: Context information
            retrieved_context: Retrieved documents
            conversation_history: Conversation history
            system_prompt: Custom system prompt
            safety_instructions: Custom safety instructions
            citation_instructions: Custom citation instructions
            additional_instructions: Additional instructions

        Returns:
            PromptComponents with all individual parts
        """
        components = PromptComponents()

        # System prompt
        components.system_prompt = system_prompt or self.default_system_prompt

        # Organization context
        components.org_context = self.ORG_CONTEXT_TEMPLATE.format(
            org_name=prompt_context.org_name or "Unknown",
            org_id=str(prompt_context.org_id),
        )

        # Workspace context
        components.workspace_context = self.WORKSPACE_CONTEXT_TEMPLATE.format(
            workspace_name=prompt_context.workspace_name or "Unknown",
            workspace_id=str(prompt_context.workspace_id),
        )

        # User context
        components.user_context = self.USER_CONTEXT_TEMPLATE.format(
            user_name=prompt_context.user_name or "Unknown",
            user_id=str(prompt_context.user_id),
        )

        # Retrieved context
        if retrieved_context.chunks:
            chunks_text = self._format_retrieved_chunks(retrieved_context.chunks)
            components.retrieved_context = self.RETRIEVED_CONTEXT_TEMPLATE.format(
                retrieved_chunks=chunks_text,
                total_chunks=retrieved_context.total_chunks,
                retrieval_method=retrieved_context.retrieval_method,
            )

        # Conversation history
        if conversation_history and conversation_history.messages:
            history_text = self._format_conversation_history(
                conversation_history.messages
            )
            components.conversation_history = self.CONVERSATION_HISTORY_TEMPLATE.format(
                conversation_messages=history_text
            )

        # User query
        components.user_query = f"User Query: {user_query}"

        # Instructions
        components.safety_instructions = safety_instructions or self.SAFETY_INSTRUCTIONS
        components.citation_instructions = citation_instructions or self.CITATION_INSTRUCTIONS
        components.additional_instructions = additional_instructions or ""

        return components

    def _format_retrieved_chunks(self, chunks: list[dict[str, Any]]) -> str:
        """Format retrieved chunks for inclusion in prompt.

        Args:
            chunks: Retrieved document chunks

        Returns:
            Formatted chunks text
        """
        formatted_chunks = []
        for idx, chunk in enumerate(chunks, 1):
            chunk_text = chunk.get("text", "")
            doc_id = chunk.get("document_id", "")
            page_num = chunk.get("page_number")
            score = chunk.get("score", 0.0)

            chunk_header = f"[Source {idx}]"
            chunk_meta = []
            if doc_id:
                chunk_meta.append(f"Document: {doc_id}")
            if page_num:
                chunk_meta.append(f"Page: {page_num}")
            if score:
                chunk_meta.append(f"Relevance: {score:.2f}")

            meta_text = f" ({', '.join(chunk_meta)})" if chunk_meta else ""
            formatted_chunks.append(f"{chunk_header}{meta_text}\n{chunk_text}")

        return "\n\n".join(formatted_chunks)

    def _format_conversation_history(self, messages: list[dict[str, str]]) -> str:
        """Format conversation history for inclusion in prompt.

        Args:
            messages: Conversation messages

        Returns:
            Formatted conversation history
        """
        formatted_messages = []
        for message in messages:
            role = message.get("role", "user")
            content = message.get("content", "")
            formatted_messages.append(f"{role.capitalize()}: {content}")

        return "\n".join(formatted_messages)

    def _combine_components(self, components: PromptComponents) -> str:
        """Combine all components into a full prompt.

        Args:
            components: Individual prompt components

        Returns:
            Combined full prompt
        """
        parts = []

        # System prompt always first
        parts.append(components.system_prompt)

        # Context information
        if components.org_context:
            parts.append(components.org_context)
        if components.workspace_context:
            parts.append(components.workspace_context)
        if components.user_context:
            parts.append(components.user_context)

        # Instructions
        if components.safety_instructions:
            parts.append(components.safety_instructions)
        if components.citation_instructions:
            parts.append(components.citation_instructions)
        if components.additional_instructions:
            parts.append(components.additional_instructions)

        # Conversation history
        if components.conversation_history:
            parts.append(components.conversation_history)

        # Retrieved context
        if components.retrieved_context:
            parts.append(components.retrieved_context)

        # User query
        parts.append(components.user_query)

        return "\n\n".join(parts)

    def _optimize_prompt(
        self,
        prompt: str,
        components: PromptComponents,
        model_name: Optional[str] = None,
    ) -> str:
        """Optimize prompt to fit within token budget.

        Args:
            prompt: Full prompt to optimize
            components: Individual components
            model_name: Model name for token budgeting

        Returns:
            Optimized prompt
        """
        context_window = self.token_budget_manager.get_model_context_window(model_name)
        token_count = self.token_budget_manager.count_tokens(prompt, model_name).total_tokens

        if token_count <= context_window * 0.9:  # Leave 10% buffer
            return prompt

        # Need to optimize - start by reducing conversation history
        logger.info(f"Prompt optimization needed: {token_count} tokens > {context_window}")

        # Try reducing conversation history first
        if components.conversation_history:
            # Implement truncation logic here
            pass

        # Try reducing retrieved context
        if components.retrieved_context:
            # Implement context reduction logic here
            pass

        return prompt

    def _store_prompt_version(self, version: str, built_prompt: BuiltPrompt) -> None:
        """Store prompt version for tracking.

        Args:
            version: Version identifier
            built_prompt: Built prompt to store
        """
        self.prompt_versions[version] = {
            "version": version,
            "prompt": built_prompt.full_prompt,
            "system_prompt": built_prompt.system_prompt,
            "built_at": built_prompt.built_at,
            "token_count": built_prompt.token_count,
            "metadata": built_prompt.metadata,
        }

    def get_prompt_version(self, version: str) -> Optional[dict[str, Any]]:
        """Retrieve a stored prompt version.

        Args:
            version: Version identifier

        Returns:
            Stored prompt version or None
        """
        return self.prompt_versions.get(version)

    def get_model_context_window(self, model_name: str) -> int:
        """Return the context window size (in tokens) for a model.

        Used by the token-budget planner to reserve a portion of the
        window for the response. Values mirror the LLMGateway defaults
        and are kept in sync with the provider registry.
        """
        windows = {
            "claude-opus-4": 200_000,
            "claude-sonnet-4": 200_000,
            "claude-haiku-4": 200_000,
            "gpt-4o": 128_000,
            "gpt-4o-mini": 128_000,
            "gpt-4-turbo": 128_000,
            "gpt-4": 8_192,
            "gpt-3.5-turbo": 16_385,
            "command-r-plus": 128_000,
        }
        return windows.get(model_name, 128_000)

    def list_prompt_versions(self) -> list[str]:
        """List all stored prompt versions.

        Returns:
            List of version identifiers
        """
        return list(self.prompt_versions.keys())

    def create_system_prompt(
        self,
        role_description: str,
        capabilities: list[str],
        constraints: list[str],
        tone: str = "professional",
    ) -> str:
        """Create a custom system prompt.

        Args:
            role_description: Description of AI's role
            capabilities: List of AI capabilities
            constraints: List of constraints/limitations
            tone: Desired tone for responses

        Returns:
            Custom system prompt
        """
        prompt = f"""You are {role_description}.

Your capabilities include:
{chr(10).join(f'- {cap}' for cap in capabilities)}

You should:
{chr(10).join(f'- {constraint}' for constraint in constraints)}

Tone: {tone}
"""
        return prompt