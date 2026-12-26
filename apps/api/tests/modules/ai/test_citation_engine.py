"""Tests for Citation Engine."""

import pytest
import uuid

from docintel_api.modules.ai.citation_engine import (
    CitationEngine,
    SourceReference,
    CitationMatch,
    CitationResult,
)


class TestCitationEngine:
    """Tests for CitationEngine class."""

    @pytest.fixture
    def citation_engine(self):
        """Create a citation engine."""
        return CitationEngine(min_confidence=0.6)

    @pytest.fixture
    def sample_chunks(self):
        """Create sample chunks for testing."""
        return [
            {
                "chunk_id": str(uuid.uuid4()),
                "document_id": str(uuid.uuid4()),
                "document_version_id": str(uuid.uuid4()),
                "page_number": 1,
                "text": "AI stands for Artificial Intelligence, which is a branch of computer science.",
                "score": 0.9,
                "relevance_score": 0.9,
                "metadata": {},
            },
            {
                "chunk_id": str(uuid.uuid4()),
                "document_id": str(uuid.uuid4()),
                "document_version_id": None,
                "page_number": 2,
                "text": "Machine learning is a subset of AI that enables systems to learn from data.",
                "score": 0.8,
                "relevance_score": 0.8,
                "metadata": {},
            },
        ]

    def test_extract_citation_markers(self, citation_engine):
        """Test extraction of citation markers."""
        text = "According to [1], AI is important. Also see [2] and (3)."

        markers = citation_engine.extract_citation_markers(text)

        assert len(markers) == 3
        assert "[1]" in [marker[2] for marker in markers]
        assert "[2]" in [marker[2] for marker in markers]
        assert "(3)" in [marker[2] for marker in markers]

    def test_generate_citations_no_match(self, citation_engine):
        """Test citation generation with no matches."""
        generated_content = "This is completely unrelated content."
        retrieved_chunks = []

        result = citation_engine.generate_citations(generated_content, retrieved_chunks)

        assert isinstance(result, CitationResult)
        assert result.total_citations == 0
        assert result.coverage_ratio == 0.0

    def test_generate_citations_with_matches(self, citation_engine, sample_chunks):
        """Test citation generation with matching content."""
        generated_content = "AI stands for Artificial Intelligence, which is a branch of computer science."

        result = citation_engine.generate_citations(generated_content, sample_chunks)

        assert isinstance(result, CitationResult)
        assert result.total_citations >= 0
        assert result.coverage_ratio >= 0.0

    def test_build_source_references(self, citation_engine, sample_chunks):
        """Test building source references."""
        sources = citation_engine._build_source_references(sample_chunks)

        assert len(sources) == len(sample_chunks)
        assert all(isinstance(source, SourceReference) for source in sources)
        assert all(source.confidence_score >= 0.0 for source in sources)

    def test_find_sentence_boundaries(self, citation_engine):
        """Test finding sentence boundaries."""
        text = "First sentence. Second sentence! Third sentence?"

        boundaries = citation_engine._find_sentence_boundaries(text)

        assert len(boundaries) == 3
        assert all(isinstance(boundary, tuple) and len(boundary) == 2 for boundary in boundaries)

    def test_calculate_similarity(self, citation_engine):
        """Test similarity calculation."""
        text1 = "AI is artificial intelligence"
        text2 = "AI stands for artificial intelligence"
        text3 = "The weather is nice today"

        similarity_12 = citation_engine._calculate_similarity(text1, text2)
        similarity_13 = citation_engine._calculate_similarity(text1, text3)

        assert similarity_12 > similarity_13
        assert 0.0 <= similarity_12 <= 1.0
        assert 0.0 <= similarity_13 <= 1.0

    def test_format_citations_markdown(self, citation_engine):
        """Test formatting citations in Markdown."""
        # Mock citation objects
        mock_citations = [
            type('MockCitation', (), {
                'document_id': uuid.uuid4(),
                'page_number': 1,
                'confidence_score': 0.9,
            })(),
            type('MockCitation', (), {
                'document_id': uuid.uuid4(),
                'page_number': 2,
                'confidence_score': 0.8,
            })(),
        ]

        formatted = citation_engine.format_citations_for_response(mock_citations, "markdown")

        assert "**Sources:**" in formatted
        assert "1." in formatted
        assert "2." in formatted
        assert "Page" in formatted

    def test_format_citations_html(self, citation_engine):
        """Test formatting citations in HTML."""
        mock_citations = [
            type('MockCitation', (), {
                'document_id': uuid.uuid4(),
                'page_number': 1,
                'confidence_score': 0.9,
            })(),
        ]

        formatted = citation_engine.format_citations_for_response(mock_citations, "html")

        assert "<div class=\"citations\">" in formatted
        assert "<h4>Sources:</h4>" in formatted
        assert "<ul>" in formatted
        assert "</ul>" in formatted

    def test_format_citations_text(self, citation_engine):
        """Test formatting citations in plain text."""
        mock_citations = [
            type('MockCitation', (), {
                'document_id': uuid.uuid4(),
                'page_number': 1,
                'confidence_score': 0.9,
            })(),
        ]

        formatted = citation_engine.format_citations_for_response(mock_citations, "text")

        assert "Sources:" in formatted
        assert "1." in formatted


class TestSourceReference:
    """Tests for SourceReference dataclass."""

    def test_source_reference_creation(self):
        """Test creating a source reference."""
        ref = SourceReference(
            document_id=uuid.uuid4(),
            document_version_id=uuid.uuid4(),
            chunk_id=uuid.uuid4(),
            page_number=1,
            text="Sample text",
            confidence_score=0.9,
            relevance_score=0.8,
            metadata={}
        )

        assert ref.confidence_score == 0.9
        assert ref.page_number == 1


class TestCitationMatch:
    """Tests for CitationMatch dataclass."""

    def test_citation_match_creation(self):
        """Test creating a citation match."""
        source = SourceReference(
            document_id=uuid.uuid4(),
            document_version_id=None,
            chunk_id=uuid.uuid4(),
            page_number=1,
            text="Sample text",
            confidence_score=0.9,
            relevance_score=None,
            metadata={}
        )

        match = CitationMatch(
            source=source,
            start_offset=0,
            end_offset=10,
            cited_text="Sample text",
            confidence=0.9
        )

        assert match.confidence == 0.9
        assert match.start_offset == 0
        assert match.end_offset == 10


class TestCitationResult:
    """Tests for CitationResult dataclass."""

    def test_citation_result_creation(self):
        """Test creating a citation result."""
        result = CitationResult(
            citations=[],
            uncited_claims=[],
            total_citations=0,
            coverage_ratio=0.0
        )

        assert result.total_citations == 0
        assert result.coverage_ratio == 0.0
        assert len(result.citations) == 0