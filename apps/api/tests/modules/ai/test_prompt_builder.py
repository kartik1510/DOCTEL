"""Tests for Prompt Builder."""

import pytest
import uuid
from datetime import datetime

from docintel_api.modules.ai.prompt_builder import (
    PromptBuilder,
    PromptContext,
    RetrievedContext,
    ConversationHistory,
    PromptComponents,
    BuiltPrompt,
)


class TestPromptBuilder:
    """Tests for PromptBuilder class."""

    @pytest.fixture
    def prompt_builder(self):
        """Create a prompt builder."""
        return PromptBuilder()

    @pytest.fixture
    def prompt_context(self):
        """Create a prompt context."""
        return PromptContext(
            org_id=uuid.uuid4(),
            workspace_id=uuid.uuid4(),
            user_id=uuid.uuid4(),
            org_name="Test Org",
            workspace_name="Test Workspace",
            user_name="Test User",
        )

    @pytest.fixture
    def retrieved_context(self):
        """Create retrieved context."""
        return RetrievedContext(
            chunks=[
                {
                    "chunk_id": str(uuid.uuid4()),
                    "document_id": str(uuid.uuid4()),
                    "page_number": 1,
                    "text": "AI is artificial intelligence.",
                    "score": 0.9,
                    "relevance_score": 0.9,
                }
            ],
            query="What is AI?",
            retrieval_method="hybrid",
            total_chunks=1,
        )

    @pytest.fixture
    def conversation_history(self):
        """Create conversation history."""
        return ConversationHistory(
            messages=[
                {"role": "user", "content": "Hello"},
                {"role": "assistant", "content": "Hi there!"},
            ],
            max_messages=10,
        )

    def test_build_prompt_basic(self, prompt_builder, prompt_context, retrieved_context):
        """Test basic prompt building."""
        result = prompt_builder.build_prompt(
            user_query="What is AI?",
            prompt_context=prompt_context,
            retrieved_context=retrieved_context,
            model_name="gpt-4o-mini"
        )

        assert isinstance(result, BuiltPrompt)
        assert len(result.full_prompt) > 0
        assert len(result.system_prompt) > 0
        assert result.token_count > 0
        assert result.version == "1.0"

    def test_build_prompt_with_history(self, prompt_builder, prompt_context, retrieved_context, conversation_history):
        """Test prompt building with conversation history."""
        result = prompt_builder.build_prompt(
            user_query="What is AI?",
            prompt_context=prompt_context,
            retrieved_context=retrieved_context,
            conversation_history=conversation_history,
            model_name="gpt-4o-mini"
        )

        assert len(result.full_prompt) > 0
        assert "Hello" in result.full_prompt or "Hi there" in result.full_prompt

    def test_build_components(self, prompt_builder, prompt_context, retrieved_context):
        """Test building individual prompt components."""
        components = prompt_builder._build_components(
            user_query="Test query",
            prompt_context=prompt_context,
            retrieved_context=retrieved_context,
            conversation_history=None,
            system_prompt=None,
            safety_instructions=None,
            citation_instructions=None,
            additional_instructions=None,
        )

        assert isinstance(components, PromptComponents)
        assert len(components.system_prompt) > 0
        assert len(components.user_query) > 0

    def test_combine_components(self, prompt_builder):
        """Test combining prompt components."""
        components = PromptComponents(
            system_prompt="System prompt",
            org_context="Org context",
            workspace_context="Workspace context",
            user_context="User context",
            retrieved_context="Retrieved context",
            conversation_history="History",
            user_query="User query",
            safety_instructions="Safety instructions",
            citation_instructions="Citation instructions",
            additional_instructions="Additional instructions",
        )

        combined = prompt_builder._combine_components(components)

        assert "System prompt" in combined
        assert "User query" in combined
        assert len(combined) > 0

    def test_format_retrieved_chunks(self, prompt_builder, retrieved_context):
        """Test formatting retrieved chunks."""
        formatted = prompt_builder._format_retrieved_chunks(retrieved_context.chunks)

        assert isinstance(formatted, str)
        assert "Source 1" in formatted
        assert "AI is artificial intelligence" in formatted

    def test_format_conversation_history(self, prompt_builder, conversation_history):
        """Test formatting conversation history."""
        formatted = prompt_builder._format_conversation_history(conversation_history.messages)

        assert isinstance(formatted, str)
        assert "User:" in formatted or "user:" in formatted.lower()
        assert "Assistant:" in formatted or "assistant:" in formatted.lower()

    def test_get_model_context_window(self, prompt_builder):
        """Test getting model context window."""
        window = prompt_builder.get_model_context_window("gpt-4o-mini")

        assert window == 128000

    def test_create_system_prompt(self, prompt_builder):
        """Test creating custom system prompt."""
        prompt = prompt_builder.create_system_prompt(
            role_description="You are a helpful assistant",
            capabilities=["Answer questions", "Provide information"],
            constraints=["Be accurate", "Stay on topic"],
            tone="friendly"
        )

        assert "helpful assistant" in prompt
        assert "Answer questions" in prompt
        assert "Be accurate" in prompt
        assert "friendly" in prompt

    def test_store_and_get_prompt_version(self, prompt_builder, prompt_context, retrieved_context):
        """Test storing and retrieving prompt versions."""
        result = prompt_builder.build_prompt(
            user_query="Test query",
            prompt_context=prompt_context,
            retrieved_context=retrieved_context,
            model_name="gpt-4o-mini",
            version="2.0"
        )

        stored = prompt_builder.get_prompt_version("2.0")

        assert stored is not None
        assert stored["prompt"] == result.full_prompt
        assert stored["version"] == "2.0"

    def test_list_prompt_versions(self, prompt_builder, prompt_context, retrieved_context):
        """Test listing prompt versions."""
        prompt_builder.build_prompt(
            user_query="Test query",
            prompt_context=prompt_context,
            retrieved_context=retrieved_context,
            model_name="gpt-4o-mini",
            version="1.0"
        )

        versions = prompt_builder.list_prompt_versions()

        assert "1.0" in versions


class TestPromptContext:
    """Tests for PromptContext dataclass."""

    def test_prompt_context_creation(self):
        """Test creating a prompt context."""
        context = PromptContext(
            org_id=uuid.uuid4(),
            workspace_id=uuid.uuid4(),
            user_id=uuid.uuid4(),
            org_name="Test Org",
            workspace_name="Test Workspace",
            user_name="Test User",
        )

        assert context.org_name == "Test Org"
        assert context.workspace_name == "Test Workspace"
        assert context.user_name == "Test User"


class TestRetrievedContext:
    """Tests for RetrievedContext dataclass."""

    def test_retrieved_context_creation(self):
        """Test creating a retrieved context."""
        context = RetrievedContext(
            chunks=[],
            query="Test query",
            retrieval_method="hybrid",
            total_chunks=0,
        )

        assert context.query == "Test query"
        assert context.retrieval_method == "hybrid"
        assert context.total_chunks == 0


class TestConversationHistory:
    """Tests for ConversationHistory dataclass."""

    def test_conversation_history_creation(self):
        """Test creating conversation history."""
        history = ConversationHistory(
            messages=[
                {"role": "user", "content": "Hello"},
                {"role": "assistant", "content": "Hi"},
            ],
            max_messages=10,
        )

        assert len(history.messages) == 2
        assert history.max_messages == 10


class TestBuiltPrompt:
    """Tests for BuiltPrompt dataclass."""

    def test_built_prompt_creation(self):
        """Test creating a built prompt."""
        prompt = BuiltPrompt(
            full_prompt="Full prompt text",
            system_prompt="System prompt",
            components=PromptComponents(),
            version="1.0",
            built_at=datetime.utcnow(),
            token_count=100,
            metadata={},
        )

        assert prompt.full_prompt == "Full prompt text"
        assert prompt.version == "1.0"
        assert prompt.token_count == 100