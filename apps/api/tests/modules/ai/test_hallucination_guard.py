"""Tests for Hallucination Guard."""

import pytest
import uuid

from docintel_api.modules.ai.hallucination_guard import (
    HallucinationGuard,
    ValidationResult,
    ClaimAnalysis,
)


class TestHallucinationGuard:
    """Tests for HallucinationGuard class."""

    @pytest.fixture
    def hallucination_guard(self):
        """Create a hallucination guard."""
        return HallucinationGuard(
            min_evidence_threshold=0.3,
            high_confidence_threshold=0.8
        )

    @pytest.fixture
    def sample_chunks(self):
        """Create sample chunks for testing."""
        return [
            {
                "chunk_id": str(uuid.uuid4()),
                "document_id": str(uuid.uuid4()),
                "text": "Python is a high-level programming language.",
                "score": 0.9,
                "relevance_score": 0.9,
                "metadata": {},
            },
            {
                "chunk_id": str(uuid.uuid4()),
                "document_id": str(uuid.uuid4()),
                "text": "JavaScript is used for web development.",
                "score": 0.8,
                "relevance_score": 0.8,
                "metadata": {},
            },
        ]

    def test_validate_response_no_retrieval(self, hallucination_guard):
        """Test validation with no retrieved chunks."""
        generated_content = "This is a response."
        retrieved_chunks = []

        result = hallucination_guard.validate_response(generated_content, retrieved_chunks)

        assert isinstance(result, ValidationResult)
        assert result.requires_refusal
        assert not result.is_safe
        assert result.suggested_response is not None

    def test_validate_response_with_evidence(self, hallucination_guard, sample_chunks):
        """Test validation with supporting evidence."""
        generated_content = "Python is a high-level programming language."
        retrieved_chunks = sample_chunks

        result = hallucination_guard.validate_response(generated_content, retrieved_chunks)

        assert isinstance(result, ValidationResult)
        assert result.evidence_coverage >= 0.0

    def test_detect_speculative_language(self, hallucination_guard):
        """Test detection of speculative language."""
        speculative_text = "It might be possible that AI could solve this problem."
        non_speculative_text = "AI solves this problem."

        speculative = hallucination_guard._detect_speculative_language(speculative_text)
        non_speculative = hallucination_guard._detect_speculative_language(non_speculative_text)

        assert speculative is not None
        assert non_speculative is None

    def test_split_into_sentences(self, hallucination_guard):
        """Test splitting text into sentences."""
        text = "First sentence. Second sentence! Third sentence?"

        sentences = hallucination_guard._split_into_sentences(text)

        assert len(sentences) == 3
        assert all(isinstance(sentence, str) for sentence in sentences)

    def test_is_general_statement(self, hallucination_guard):
        """Test identification of general statements."""
        general = "I understand your question about AI."
        specific = "AI was founded in 1956 at Dartmouth Conference."

        assert hallucination_guard._is_general_statement(general)
        assert not hallucination_guard._is_general_statement(specific)

    def test_calculate_evidence_coverage(self, hallucination_guard):
        """Test evidence coverage calculation."""
        analyses = [
            ClaimAnalysis("Claim 1", 0, 10, True, 0.9, [], None),
            ClaimAnalysis("Claim 2", 11, 20, True, 0.8, [], None),
            ClaimAnalysis("Claim 3", 21, 30, False, 0.0, [], "unsupported"),
        ]

        coverage = hallucination_guard._calculate_evidence_coverage(analyses)

        assert coverage == 2.0 / 3.0  # 2 out of 3 claims supported

    def test_generate_refusal(self, hallucination_guard):
        """Test refusal generation."""
        refusal = hallucination_guard._generate_refusal(
            "insufficient_evidence",
            "Original content here."
        )

        assert isinstance(refusal, str)
        assert len(refusal) > 0

    def test_enhance_response_with_caveats(self, hallucination_guard):
        """Test response enhancement with caveats."""
        content = "This is a response."
        validation_result = ValidationResult(
            is_safe=False,
            confidence_score=0.5,
            issues=["Low evidence"],
            warnings=["Speculative language"],
            suggested_response=None,
            evidence_coverage=0.3,
            requires_refusal=False
        )

        enhanced = hallucination_guard.enhance_response_with_caveats(
            content, validation_result
        )

        assert content in enhanced
        assert "Note:" in enhanced or len(enhanced) > len(content)

    def test_validate_retrieval_empty(self, hallucination_guard):
        """Test retrieval validation with empty chunks."""
        result = hallucination_guard._validate_retrieval([], {})

        assert not result["is_valid"]
        assert "no_retrieval" in result["refusal_type"]

    def test_validate_retrieval_insufficient(self, hallucination_guard):
        """Test retrieval validation with insufficient chunks."""
        single_chunk = [{"chunk_id": str(uuid.uuid4()), "score": 0.9, "text": "Content"}]

        # Set minimum retrieval count to 2 for this test
        original_min = hallucination_guard.MIN_RETRIEVAL_COUNT
        hallucination_guard.MIN_RETRIEVAL_COUNT = 2

        result = hallucination_guard._validate_retrieval(single_chunk, {})

        hallucination_guard.MIN_RETRIEVAL_COUNT = original_min  # Restore

        assert not result["is_valid"]
        assert "insufficient" in result["refusal_type"]

    def test_calculate_confidence_score(self, hallucination_guard):
        """Test confidence score calculation."""
        score = hallucination_guard._calculate_confidence_score(
            evidence_coverage=0.8,
            unsupported_count=1,
            total_claims=5
        )

        assert 0.0 <= score <= 1.0
        assert score < 0.8  # Should be reduced by unsupported claims


class TestValidationResult:
    """Tests for ValidationResult dataclass."""

    def test_validation_result_creation(self):
        """Test creating a validation result."""
        result = ValidationResult(
            is_safe=True,
            confidence_score=0.9,
            issues=[],
            warnings=[],
            suggested_response=None,
            evidence_coverage=0.8,
            requires_refusal=False
        )

        assert result.is_safe
        assert result.confidence_score == 0.9
        assert not result.requires_refusal


class TestClaimAnalysis:
    """Tests for ClaimAnalysis dataclass."""

    def test_claim_analysis_creation(self):
        """Test creating a claim analysis."""
        analysis = ClaimAnalysis(
            claim="Test claim",
            start_offset=0,
            end_offset=10,
            is_supported=True,
            confidence=0.9,
            supporting_chunks=[uuid.uuid4()],
            issue_type=None
        )

        assert analysis.claim == "Test claim"
        assert analysis.is_supported
        assert analysis.confidence == 0.9