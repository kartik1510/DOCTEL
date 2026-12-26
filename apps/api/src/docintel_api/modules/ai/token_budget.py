"""Token Budget Manager.

Manages token counting, budget allocation, context window management,
and token optimization for AI requests.

Per Sprint 6 requirements.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Optional

logger = logging.getLogger(__name__)


@dataclass
class TokenBudget:
    """Represents a token budget allocation."""

    total_budget: int
    system_prompt_tokens: int
    conversation_history_tokens: int
    retrieved_context_tokens: int
    user_query_tokens: int
    safety_instructions_tokens: int
    citation_instructions_tokens: int
    buffer_tokens: int

    @property
    def used_tokens(self) -> int:
        """Calculate total used tokens."""
        return (
            self.system_prompt_tokens
            + self.conversation_history_tokens
            + self.retrieved_context_tokens
            + self.user_query_tokens
            + self.safety_instructions_tokens
            + self.citation_instructions_tokens
        )

    @property
    def available_tokens(self) -> int:
        """Calculate available tokens for completion."""
        return max(0, self.total_budget - self.used_tokens - self.buffer_tokens)

    @property
    def utilization_ratio(self) -> float:
        """Calculate token utilization ratio."""
        if self.total_budget == 0:
            return 0.0
        return self.used_tokens / self.total_budget


@dataclass
class TokenCountResult:
    """Result of token counting operation."""

    total_tokens: int
    character_count: int
    estimated: bool = False
    model_name: Optional[str] = None


class TokenBudgetManager:
    """Manages token budgets and optimization for AI requests.

    Provides token counting, budget allocation, and context window management
    to ensure efficient use of LLM context windows.
    """

    # Default token counts for common models (approximate)
    DEFAULT_TOKEN_COUNTS = {
        # OpenAI models
        "gpt-4o": 128000,
        "gpt-4o-mini": 128000,
        "gpt-4-turbo": 128000,
        "gpt-4": 8192,
        "gpt-3.5-turbo": 16385,
        # Anthropic models
        "claude-3-5-sonnet-20241022": 200000,
        "claude-3-opus-20240229": 200000,
        "claude-3-sonnet-20240229": 200000,
        "claude-3-haiku-20240307": 200000,
        # Google models
        "gemini-1.5-pro": 1000000,
        "gemini-1.5-flash": 1000000,
        # Default fallback
        "default": 4096,
    }

    # Token estimation ratios (chars per token) for different languages
    CHAR_TO_TOKEN_RATIOS = {
        "english": 4.0,  # ~4 characters per token
        "code": 3.5,     # ~3.5 characters per token for code
        "chinese": 1.5,  # ~1.5 characters per token for Chinese
        "japanese": 2.0, # ~2 characters per token for Japanese
        "arabic": 3.0,   # ~3 characters per token for Arabic
        "default": 4.0,  # Default English approximation
    }

    # Default buffer percentage
    DEFAULT_BUFFER_PERCENTAGE = 0.05  # 5% buffer

    def __init__(self, default_model: str = "gpt-4o-mini"):
        """Initialize the token budget manager.

        Args:
            default_model: Default model name for token budget calculations
        """
        self.default_model = default_model
        self._tokenizer_cache: dict[str, Any] = {}

    def get_model_context_window(self, model_name: Optional[str] = None) -> int:
        """Get the context window size for a given model.

        Args:
            model_name: Model name to get context window for

        Returns:
            Context window size in tokens
        """
        if model_name is None:
            model_name = self.default_model

        # Try exact match first
        if model_name in self.DEFAULT_TOKEN_COUNTS:
            return self.DEFAULT_TOKEN_COUNTS[model_name]

        # Try prefix match for model families
        for known_model, window in self.DEFAULT_TOKEN_COUNTS.items():
            if model_name.startswith(known_model.split("-")[0]):
                return window

        # Fallback to default
        logger.warning(f"Unknown model {model_name}, using default context window")
        return self.DEFAULT_TOKEN_COUNTS["default"]

    def count_tokens(self, text: str, model_name: Optional[str] = None) -> TokenCountResult:
        """Count tokens in a text string.

        Uses character-based estimation if actual tokenizer is not available.

        Args:
            text: Text to count tokens for
            model_name: Model name for tokenizer selection

        Returns:
            TokenCountResult with token count and metadata
        """
        if not text:
            return TokenCountResult(total_tokens=0, character_count=0, estimated=True)

        character_count = len(text)

        # Try to use actual tokenizer if available
        try:
            tokens = self._tokenize_with_model(text, model_name)
            return TokenCountResult(
                total_tokens=len(tokens),
                character_count=character_count,
                estimated=False,
                model_name=model_name,
            )
        except Exception as e:
            logger.debug(f"Could not use tokenizer, falling back to estimation: {e}")
            # Fall back to character-based estimation
            estimated_tokens = self._estimate_tokens_from_chars(text)
            return TokenCountResult(
                total_tokens=estimated_tokens,
                character_count=character_count,
                estimated=True,
                model_name=model_name,
            )

    def _tokenize_with_model(self, text: str, model_name: Optional[str] = None) -> list[str]:
        """Tokenize text using the actual model tokenizer.

        This is a placeholder - actual implementation would use tiktoken or similar.

        Args:
            text: Text to tokenize
            model_name: Model name for tokenizer selection

        Returns:
            List of tokens
        """
        # Placeholder for actual tokenizer implementation
        # In production, this would use:
        # - tiktoken for OpenAI models
        # - anthropic SDK for Claude models
        # - google SDK for Gemini models
        raise NotImplementedError("Actual tokenizer not implemented")

    def _estimate_tokens_from_chars(self, text: str, language: str = "english") -> int:
        """Estimate tokens from character count.

        Args:
            text: Text to estimate tokens for
            language: Language for character-to-token ratio

        Returns:
            Estimated token count
        """
        ratio = self.CHAR_TO_TOKEN_RATIOS.get(language, self.CHAR_TO_TOKEN_RATIOS["default"])
        return max(1, int(len(text) / ratio))

    def allocate_budget(
        self,
        model_name: Optional[str] = None,
        system_prompt: str = "",
        conversation_history: list[dict[str, str]] | None = None,
        retrieved_chunks: list[str] | None = None,
        user_query: str = "",
        safety_instructions: str = "",
        citation_instructions: str = "",
        buffer_percentage: float = DEFAULT_BUFFER_PERCENTAGE,
    ) -> TokenBudget:
        """Allocate token budget for an AI request.

        Args:
            model_name: Model name for context window
            system_prompt: System prompt text
            conversation_history: List of conversation messages
            retrieved_chunks: List of retrieved chunk texts
            user_query: User query text
            safety_instructions: Safety instruction text
            citation_instructions: Citation instruction text
            buffer_percentage: Percentage of context window to reserve as buffer

        Returns:
            TokenBudget with allocated tokens
        """
        total_budget = self.get_model_context_window(model_name)

        # Count tokens for each component
        system_prompt_tokens = self.count_tokens(system_prompt, model_name).total_tokens

        conversation_tokens = 0
        if conversation_history:
            for message in conversation_history:
                content = message.get("content", "")
                conversation_tokens += self.count_tokens(content, model_name).total_tokens

        context_tokens = 0
        if retrieved_chunks:
            for chunk in retrieved_chunks:
                context_tokens += self.count_tokens(chunk, model_name).total_tokens

        query_tokens = self.count_tokens(user_query, model_name).total_tokens
        safety_tokens = self.count_tokens(safety_instructions, model_name).total_tokens
        citation_tokens = self.count_tokens(citation_instructions, model_name).total_tokens

        # Calculate buffer
        buffer_tokens = int(total_budget * buffer_percentage)

        return TokenBudget(
            total_budget=total_budget,
            system_prompt_tokens=system_prompt_tokens,
            conversation_history_tokens=conversation_tokens,
            retrieved_context_tokens=context_tokens,
            user_query_tokens=query_tokens,
            safety_instructions_tokens=safety_tokens,
            citation_instructions_tokens=citation_tokens,
            buffer_tokens=buffer_tokens,
        )

    def optimize_context(
        self,
        chunks: list[dict[str, Any]],
        max_tokens: int,
        model_name: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        """Optimize retrieved chunks to fit within token budget.

        Prioritizes chunks by relevance and removes lower-priority chunks
        to fit within the token limit.

        Args:
            chunks: List of chunks with text and metadata
            max_tokens: Maximum tokens allowed for context
            model_name: Model name for token counting

        Returns:
            Optimized list of chunks
        """
        if not chunks:
            return []

        # Sort chunks by relevance score (descending)
        sorted_chunks = sorted(
            chunks,
            key=lambda x: x.get("relevance_score", 0.0),
            reverse=True,
        )

        optimized_chunks = []
        current_tokens = 0

        for chunk in sorted_chunks:
            chunk_text = chunk.get("text", "")
            chunk_tokens = self.count_tokens(chunk_text, model_name).total_tokens

            if current_tokens + chunk_tokens <= max_tokens:
                optimized_chunks.append(chunk)
                current_tokens += chunk_tokens
            else:
                # Check if we can fit a partial chunk
                remaining_tokens = max_tokens - current_tokens
                if remaining_tokens > 0:
                    # Estimate partial chunk text
                    ratio = remaining_tokens / chunk_tokens
                    partial_length = int(len(chunk_text) * ratio)
                    if partial_length > 50:  # Minimum meaningful length
                        partial_chunk = chunk.copy()
                        partial_chunk["text"] = chunk_text[:partial_length]
                        partial_chunk["is_partial"] = True
                        optimized_chunks.append(partial_chunk)
                break

        # Restore original order if needed
        original_order_indices = {
            chunk["id"]: idx for idx, chunk in enumerate(chunks)
        }
        optimized_chunks.sort(key=lambda x: original_order_indices.get(x["id"], 0))

        return optimized_chunks

    def truncate_conversation_history(
        self,
        messages: list[dict[str, str]],
        max_tokens: int,
        model_name: Optional[str] = None,
        keep_system: bool = True,
    ) -> list[dict[str, str]]:
        """Truncate conversation history to fit within token budget.

        Keeps the most recent messages while respecting the token limit.

        Args:
            messages: List of conversation messages
            max_tokens: Maximum tokens allowed for history
            model_name: Model name for token counting
            keep_system: Whether to keep system messages

        Returns:
            Truncated list of messages
        """
        if not messages:
            return []

        # Separate system messages from regular messages
        system_messages = [
            msg for msg in messages if msg.get("role") == "system"
        ]
        regular_messages = [
            msg for msg in messages if msg.get("role") != "system"
        ]

        # Process regular messages (most recent first)
        regular_messages.reverse()  # Start with most recent
        selected_messages = []
        current_tokens = 0

        for message in regular_messages:
            content = message.get("content", "")
            tokens = self.count_tokens(content, model_name).total_tokens

            if current_tokens + tokens <= max_tokens:
                selected_messages.append(message)
                current_tokens += tokens
            else:
                break

        # Reverse back to original order and add system messages
        selected_messages.reverse()
        if keep_system and system_messages:
            selected_messages = system_messages + selected_messages

        return selected_messages

    def calculate_completion_tokens(
        self,
        prompt_tokens: int,
        model_name: Optional[str] = None,
        target_length: Optional[int] = None,
    ) -> int:
        """Calculate appropriate completion token allocation.

        Args:
            prompt_tokens: Number of tokens in the prompt
            model_name: Model name for context window
            target_length: Target response length in tokens (optional)

        Returns:
            Number of tokens to allocate for completion
        """
        context_window = self.get_model_context_window(model_name)
        available_tokens = context_window - prompt_tokens

        if target_length is not None:
            return min(target_length, available_tokens)

        # Default strategy: allocate 30% of available tokens to completion
        return max(100, int(available_tokens * 0.3))

    def validate_budget(self, budget: TokenBudget) -> tuple[bool, str]:
        """Validate if a token budget is within acceptable limits.

        Args:
            budget: Token budget to validate

        Returns:
            Tuple of (is_valid, error_message)
        """
        if budget.used_tokens > budget.total_budget:
            return False, f"Token budget exceeded: {budget.used_tokens} > {budget.total_budget}"

        if budget.available_tokens < 100:
            return False, f"Insufficient tokens for completion: only {budget.available_tokens} available"

        if budget.utilization_ratio > 0.95:
            return False, f"Token utilization too high: {budget.utilization_ratio:.2%}"

        return True, ""