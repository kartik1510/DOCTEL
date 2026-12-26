"""Tests for Token Budget Manager."""

import pytest
from decimal import Decimal

from docintel_api.modules.ai.token_budget import (
    TokenBudgetManager,
    TokenBudget,
    TokenCountResult,
)


class TestTokenBudgetManager:
    """Tests for TokenBudgetManager class."""

    @pytest.fixture
    def budget_manager(self):
        """Create a token budget manager."""
        return TokenBudgetManager()

    def test_get_model_context_window(self, budget_manager):
        """Test getting context window for known models."""
        assert budget_manager.get_model_context_window("gpt-4o") == 128000
        assert budget_manager.get_model_context_window("gpt-3.5-turbo") == 16385
        assert budget_manager.get_model_context_window("claude-3-opus-20240229") == 200000

    def test_get_model_context_window_unknown(self, budget_manager):
        """Test getting context window for unknown model."""
        window = budget_manager.get_model_context_window("unknown-model")
        assert window == 4096  # Default

    def test_count_tokens_simple(self, budget_manager):
        """Test token counting for simple text."""
        text = "Hello, world!"
        result = budget_manager.count_tokens(text)

        assert isinstance(result, TokenCountResult)
        assert result.total_tokens > 0
        assert result.character_count == len(text)
        assert result.estimated  # Using estimation

    def test_count_tokens_empty(self, budget_manager):
        """Test token counting for empty text."""
        result = budget_manager.count_tokens("")

        assert result.total_tokens == 0
        assert result.character_count == 0

    def test_allocate_budget(self, budget_manager):
        """Test budget allocation."""
        budget = budget_manager.allocate_budget(
            model_name="gpt-4o-mini",
            system_prompt="You are a helpful assistant.",
            retrieved_chunks=["Chunk 1", "Chunk 2"],
            user_query="What is AI?",
        )

        assert isinstance(budget, TokenBudget)
        assert budget.system_prompt_tokens > 0
        assert budget.user_query_tokens > 0
        assert budget.retrieved_context_tokens > 0
        assert budget.total_budget == 128000

    def test_budget_utilization(self, budget_manager):
        """Test budget utilization calculation."""
        budget = budget_manager.allocate_budget(
            model_name="gpt-4o-mini",
            system_prompt="System prompt",
            user_query="Query",
        )

        assert 0.0 <= budget.utilization_ratio <= 1.0
        assert budget.available_tokens >= 0

    def test_optimize_context(self, budget_manager):
        """Test context optimization."""
        chunks = [
            {"id": "1", "text": "This is chunk one with some content.", "relevance_score": 0.9},
            {"id": "2", "text": "This is chunk two with more content.", "relevance_score": 0.7},
            {"id": "3", "text": "This is chunk three with even more content.", "relevance_score": 0.5},
        ]

        optimized = budget_manager.optimize_context(chunks, max_tokens=50, model_name="gpt-4o-mini")

        assert len(optimized) <= len(chunks)
        assert len(optimized) > 0  # At least one chunk should fit

    def test_truncate_conversation_history(self, budget_manager):
        """Test conversation history truncation."""
        messages = [
            {"role": "user", "content": f"Message {i}"} for i in range(10)
        ]

        truncated = budget_manager.truncate_conversation_history(
            messages, max_tokens=100, model_name="gpt-4o-mini"
        )

        assert len(truncated) <= len(messages)
        assert len(truncated) > 0

    def test_calculate_completion_tokens(self, budget_manager):
        """Test completion token calculation."""
        completion_tokens = budget_manager.calculate_completion_tokens(
            prompt_tokens=2000, model_name="gpt-4o-mini"
        )

        assert completion_tokens > 0
        assert completion_tokens < 128000  # Less than context window

    def test_validate_budget_valid(self, budget_manager):
        """Test validation of valid budget."""
        budget = budget_manager.allocate_budget(
            model_name="gpt-4o-mini",
            system_prompt="System",
            user_query="Query",
        )

        is_valid, error = budget_manager.validate_budget(budget)

        assert is_valid
        assert error == ""

    def test_validate_budget_exceeded(self, budget_manager):
        """Test validation of exceeded budget."""
        budget = TokenBudget(
            total_budget=1000,
            system_prompt_tokens=500,
            conversation_history_tokens=300,
            retrieved_context_tokens=200,
            user_query_tokens=100,
            safety_instructions_tokens=50,
            citation_instructions_tokens=50,
            buffer_tokens=0,
        )

        is_valid, error = budget_manager.validate_budget(budget)

        assert not is_valid
        assert "exceeded" in error.lower()

    def test_validate_budget_insufficient_completion(self, budget_manager):
        """Test validation with insufficient completion tokens."""
        budget = TokenBudget(
            total_budget=1000,
            system_prompt_tokens=900,
            conversation_history_tokens=0,
            retrieved_context_tokens=0,
            user_query_tokens=50,
            safety_instructions_tokens=0,
            citation_instructions_tokens=0,
            buffer_tokens=0,
        )

        is_valid, error = budget_manager.validate_budget(budget)

        assert not is_valid
        assert "insufficient" in error.lower()


class TestTokenBudget:
    """Tests for TokenBudget dataclass."""

    def test_used_tokens_calculation(self):
        """Test used tokens calculation."""
        budget = TokenBudget(
            total_budget=1000,
            system_prompt_tokens=100,
            conversation_history_tokens=200,
            retrieved_context_tokens=300,
            user_query_tokens=50,
            safety_instructions_tokens=0,
            citation_instructions_tokens=0,
            buffer_tokens=50,
        )

        assert budget.used_tokens == 650

    def test_available_tokens_calculation(self):
        """Test available tokens calculation."""
        budget = TokenBudget(
            total_budget=1000,
            system_prompt_tokens=100,
            conversation_history_tokens=200,
            retrieved_context_tokens=300,
            user_query_tokens=50,
            safety_instructions_tokens=0,
            citation_instructions_tokens=0,
            buffer_tokens=50,
        )

        assert budget.available_tokens == 300  # 1000 - 650 - 50 buffer

    def test_utilization_ratio_calculation(self):
        """Test utilization ratio calculation."""
        budget = TokenBudget(
            total_budget=1000,
            system_prompt_tokens=400,
            conversation_history_tokens=100,
            retrieved_context_tokens=0,
            user_query_tokens=0,
            safety_instructions_tokens=0,
            citation_instructions_tokens=0,
            buffer_tokens=0,
        )

        assert budget.utilization_ratio == 0.5


class TestTokenCountResult:
    """Tests for TokenCountResult dataclass."""

    def test_token_count_result_creation(self):
        """Test creating a token count result."""
        result = TokenCountResult(
            total_tokens=100,
            character_count=400,
            estimated=True,
            model_name="gpt-4o-mini"
        )

        assert result.total_tokens == 100
        assert result.character_count == 400
        assert result.estimated
        assert result.model_name == "gpt-4o-mini"