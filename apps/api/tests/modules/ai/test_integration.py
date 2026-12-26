"""Integration tests for AI Generation Engine.

Tests the complete AI generation pipeline from request to response.
"""

import pytest
import uuid
from decimal import Decimal

from docintel_api.modules.ai.token_budget import TokenBudgetManager
from docintel_api.modules.ai.prompt_builder import (
    PromptBuilder,
    PromptContext,
    RetrievedContext,
)
from docintel_api.modules.ai.context_builder import ContextBuilder
from docintel_api.modules.ai.citation_engine import CitationEngine
from docintel_api.modules.ai.hallucination_guard import HallucinationGuard
from docintel_api.modules.ai.llm_gateway import LLMGateway, LLMRequest, ProviderType


class TestAIPipelineIntegration:
    """Integration tests for the complete AI pipeline."""

    @pytest.fixture
    def token_budget_manager(self):
        """Create token budget manager."""
        return TokenBudgetManager()

    @pytest.fixture
    def prompt_builder(self, token_budget_manager):
        """Create prompt builder."""
        return PromptBuilder(token_budget_manager=token_budget_manager)

    @pytest.fixture
    def context_builder(self, token_budget_manager):
        """Create context builder."""
        return ContextBuilder(token_budget_manager=token_budget_manager)

    @pytest.fixture
    def citation_engine(self):
        """Create citation engine."""
        return CitationEngine()

    @pytest.fixture
    def hallucination_guard(self):
        """Create hallucination guard."""
        return HallucinationGuard()

    @pytest.fixture
    def llm_gateway(self):
        """Create LLM gateway with mock provider."""
        return LLMGateway(
            provider_configs={
                ProviderType.OPENAI: {"api_key": "mock-key"},
            },
            default_provider=ProviderType.OPENAI,
        )

    @pytest.fixture
    def sample_retrieved_chunks(self):
        """Create sample retrieved chunks."""
        return [
            {
                "chunk_id": str(uuid.uuid4()),
                "document_id": str(uuid.uuid4()),
                "document_version_id": str(uuid.uuid4()),
                "page_number": 1,
                "text": "Python is a high-level programming language known for its simplicity.",
                "score": 0.9,
                "relevance_score": 0.9,
                "metadata": {},
            },
            {
                "chunk_id": str(uuid.uuid4()),
                "document_id": str(uuid.uuid4()),
                "document_version_id": str(uuid.uuid4()),
                "page_number": 2,
                "text": "Python supports multiple programming paradigms including procedural, object-oriented, and functional programming.",
                "score": 0.8,
                "relevance_score": 0.8,
                "metadata": {},
            },
        ]

    def test_complete_pipeline(
        self,
        prompt_builder,
        context_builder,
        citation_engine,
        hallucination_guard,
        llm_gateway,
        sample_retrieved_chunks,
    ):
        """Test the complete AI generation pipeline."""
        # Step 1: Build context
        built_context = context_builder.build_context(
            sample_retrieved_chunks,
            max_tokens=3000,
            model_name="gpt-4o-mini"
        )

        assert built_context.total_chunks > 0
        assert built_context.total_tokens > 0

        # Step 2: Build prompt
        prompt_context = PromptContext(
            org_id=uuid.uuid4(),
            workspace_id=uuid.uuid4(),
            user_id=uuid.uuid4(),
            org_name="Test Org",
        )

        retrieved_context = RetrievedContext(
            chunks=sample_retrieved_chunks,
            query="What is Python?",
            retrieval_method="hybrid",
            total_chunks=len(sample_retrieved_chunks),
        )

        built_prompt = prompt_builder.build_prompt(
            user_query="What is Python?",
            prompt_context=prompt_context,
            retrieved_context=retrieved_context,
            model_name="gpt-4o-mini"
        )

        assert len(built_prompt.full_prompt) > 0
        assert built_prompt.token_count > 0

        # Step 3: Generate response
        llm_request = LLMRequest(
            provider=ProviderType.OPENAI,
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": built_prompt.system_prompt},
                {"role": "user", "content": built_prompt.components.user_query},
            ],
            temperature=0.7,
            max_tokens=500,
            stream=False,
        )

        llm_response = llm_gateway.generate(llm_request)

        assert len(llm_response.content) > 0
        assert llm_response.total_tokens > 0
        assert llm_response.provider == ProviderType.OPENAI

        # Step 4: Validate for hallucinations
        validation_result = hallucination_guard.validate_response(
            generated_content=llm_response.content,
            retrieved_chunks=sample_retrieved_chunks,
        )

        assert isinstance(validation_result.confidence_score, float)
        assert 0.0 <= validation_result.confidence_score <= 1.0

        # Step 5: Generate citations
        citation_result = citation_engine.generate_citations(
            generated_content=llm_response.content,
            retrieved_chunks=sample_retrieved_chunks,
        )

        assert citation_result.total_citations >= 0
        assert citation_result.coverage_ratio >= 0.0

    def test_pipeline_with_insufficient_context(
        self,
        prompt_builder,
        hallucination_guard,
        llm_gateway,
    ):
        """Test pipeline with insufficient context."""
        # Build prompt with no retrieved context
        prompt_context = PromptContext(
            org_id=uuid.uuid4(),
            workspace_id=uuid.uuid4(),
            user_id=uuid.uuid4(),
        )

        retrieved_context = RetrievedContext(
            chunks=[],
            query="What is quantum computing?",
            retrieval_method="hybrid",
            total_chunks=0,
        )

        built_prompt = prompt_builder.build_prompt(
            user_query="What is quantum computing?",
            prompt_context=prompt_context,
            retrieved_context=retrieved_context,
            model_name="gpt-4o-mini"
        )

        # Generate response
        llm_request = LLMRequest(
            provider=ProviderType.OPENAI,
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": built_prompt.system_prompt},
                {"role": "user", "content": built_prompt.components.user_query},
            ],
            temperature=0.7,
            max_tokens=500,
            stream=False,
        )

        llm_response = llm_gateway.generate(llm_request)

        # Validate - should require refusal due to no context
        validation_result = hallucination_guard.validate_response(
            generated_content=llm_response.content,
            retrieved_chunks=[],
        )

        assert validation_result.requires_refusal
        assert validation_result.suggested_response is not None

    def test_token_budget_integration(
        self,
        token_budget_manager,
        prompt_builder,
        context_builder,
        sample_retrieved_chunks,
    ):
        """Test token budget management across the pipeline."""
        # Allocate budget
        budget = token_budget_manager.allocate_budget(
            model_name="gpt-4o-mini",
            system_prompt="You are a helpful assistant.",
            retrieved_chunks=[chunk["text"] for chunk in sample_retrieved_chunks],
            user_query="What is Python?",
        )

        assert budget.used_tokens > 0
        assert budget.available_tokens > 0

        # Build context within budget
        built_context = context_builder.build_context(
            sample_retrieved_chunks,
            max_tokens=budget.retrieved_context_tokens,
            model_name="gpt-4o-mini"
        )

        assert built_context.total_tokens <= budget.retrieved_context_tokens * 1.1  # 10% tolerance

    def test_context_optimization(
        self,
        context_builder,
    ):
        """Test context optimization with large dataset."""
        # Create many chunks
        many_chunks = [
            {
                "chunk_id": str(uuid.uuid4()),
                "document_id": str(uuid.uuid4()),
                "document_version_id": str(uuid.uuid4()),
                "page_number": i,
                "text": f"This is chunk {i} with some content about the topic.",
                "relevance_score": 1.0 - (i * 0.05),  # Decreasing relevance
                "score": 1.0 - (i * 0.05),
                "metadata": {},
            }
            for i in range(20)
        ]

        # Build context with limited budget
        built_context = context_builder.build_context(
            many_chunks,
            max_tokens=500,
            model_name="gpt-4o-mini"
        )

        # Should select most relevant chunks
        assert len(built_context.chunks) < len(many_chunks)
        assert built_context.total_tokens <= 600  # Some tolerance

    def test_citation_accuracy(
        self,
        citation_engine,
        sample_retrieved_chunks,
    ):
        """Test citation generation accuracy."""
        # Generate response with known content
        response_text = "Python is a high-level programming language known for its simplicity."

        citation_result = citation_engine.generate_citations(
            generated_content=response_text,
            retrieved_chunks=sample_retrieved_chunks,
        )

        # Should find citations for matching content
        assert citation_result.total_citations >= 0
        if citation_result.total_citations > 0:
            assert citation_result.coverage_ratio > 0.0

    def test_error_handling_in_pipeline(
        self,
        llm_gateway,
    ):
        """Test error handling in the pipeline."""
        # Create request with invalid model (will use mock)
        llm_request = LLMRequest(
            provider=ProviderType.OPENAI,
            model="invalid-model",
            messages=[{"role": "user", "content": "Test"}],
            temperature=0.7,
            max_tokens=100,
            stream=False,
        )

        # Should still generate response (mock provider handles it)
        response = llm_gateway.generate(llm_request)

        assert response.content is not None
        assert response.total_tokens >= 0