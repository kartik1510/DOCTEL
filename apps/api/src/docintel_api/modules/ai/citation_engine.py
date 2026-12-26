"""Citation Engine.

Manages citation generation, tracking, and validation for AI responses.

Every generated response must include citations with source document,
document version, page number, chunk ID, and confidence score.

Per Sprint 6 requirements.
"""

from __future__ import annotations

import logging
import re
import uuid
from dataclasses import dataclass
from typing import Any, Optional

logger = logging.getLogger(__name__)


@dataclass
class SourceReference:
    """Represents a source reference for citation."""

    document_id: uuid.UUID
    document_version_id: Optional[uuid.UUID]
    chunk_id: uuid.UUID
    page_number: Optional[int]
    text: str
    confidence_score: float
    relevance_score: Optional[float]
    metadata: dict[str, Any]


@dataclass
class CitationMatch:
    """Represents a citation match in generated content."""

    source: SourceReference
    start_offset: int
    end_offset: int
    cited_text: str
    confidence: float


@dataclass
class CitationResult:
    """Result of citation generation."""

    citations: list[CitationMatch]
    uncited_claims: list[tuple[int, int, str]]  # (start, end, text)
    total_citations: int
    coverage_ratio: float


class CitationEngine:
    """Generates and validates citations for AI responses.

    Ensures every claim in generated responses is properly cited to
    source documents with accurate metadata.
    """

    # Citation patterns for extracting citations from LLM responses
    CITATION_PATTERNS = [
        r'\[(\d+)\]',  # [1], [2], etc.
        r'\[([A-Za-z]+\d+)\]',  # [Doc1], [Source2], etc.
        r'\((\d+)\)',  # (1), (2), etc.
        r'\[citation:\s*(\d+)\]',  # [citation: 1], etc.
        r'【\s*(?:Source\s*)?\d+\s*】',  # 【Source 1】, 【1】
    ]

    # Confidence thresholds
    MIN_CONFIDENCE_SCORE = 0.5
    HIGH_CONFIDENCE_SCORE = 0.8

    # Text similarity thresholds
    MIN_SIMILARITY_THRESHOLD = 0.3
    HIGH_SIMILARITY_THRESHOLD = 0.7

    def __init__(self, min_confidence: float = MIN_CONFIDENCE_SCORE):
        """Initialize the citation engine.

        Args:
            min_confidence: Minimum confidence score for citations
        """
        self.min_confidence = min_confidence

    def extract_citation_markers(self, text: str) -> list[tuple[int, int, str]]:
        """Extract citation markers from text.

        Args:
            text: Text to extract citations from

        Returns:
            List of tuples (start_offset, end_offset, marker_text)
        """
        markers = []
        for pattern in self.CITATION_PATTERNS:
            for match in re.finditer(pattern, text):
                markers.append((match.start(), match.end(), match.group()))
        return markers

    def generate_citations(
        self,
        generated_content: str,
        retrieved_chunks: list[dict[str, Any]],
        response_metadata: dict[str, Any] | None = None,
    ) -> CitationResult:
        """Generate citations for generated content.

        Analyzes generated content and matches claims to retrieved chunks
        to create accurate citations.

        Args:
            generated_content: AI-generated response text
            retrieved_chunks: Retrieved document chunks
            response_metadata: Additional metadata for citation generation

        Returns:
            CitationResult with citations and uncited claims
        """
        citations = []
        uncited_claims = []

        # Build source references from retrieved chunks
        sources = self._build_source_references(retrieved_chunks)

        # Find citation markers in generated content
        citation_markers = self.extract_citation_markers(generated_content)

        # Match content to sources
        sentence_boundaries = self._find_sentence_boundaries(generated_content)

        for sent_start, sent_end in sentence_boundaries:
            sentence = generated_content[sent_start:sent_end].strip()
            if not sentence:
                continue

            # Find best matching source
            best_match = self._find_best_match(sentence, sources)

            if best_match and best_match.confidence_score >= self.min_confidence:
                citation = CitationMatch(
                    source=best_match,
                    start_offset=sent_start,
                    end_offset=sent_end,
                    cited_text=sentence,
                    confidence=best_match.confidence_score,
                )
                citations.append(citation)
            else:
                uncited_claims.append((sent_start, sent_end, sentence))

        # Calculate coverage
        # ``citations`` may be CitationMatch objects (with ``start_pos`` /
        # ``end_pos``) or the legacy 3-tuple shape. Handle both.
        def _span(c: object) -> int:
            if isinstance(c, tuple) and len(c) >= 2:
                return int(c[1]) - int(c[0])
            return int(getattr(c, "end_offset", 0)) - int(getattr(c, "start_offset", 0))

        cited_length = sum(_span(c) for c in citations)
        total_length = len(generated_content)
        coverage_ratio = cited_length / total_length if total_length > 0 else 0.0

        return CitationResult(
            citations=citations,
            uncited_claims=uncited_claims,
            total_citations=len(citations),
            coverage_ratio=coverage_ratio,
        )

    def _build_source_references(
        self, chunks: list[dict[str, Any]]
    ) -> list[SourceReference]:
        """Build source references from retrieved chunks.

        Args:
            chunks: Retrieved document chunks

        Returns:
            List of source references
        """
        sources = []
        for chunk in chunks:
            source = SourceReference(
                document_id=uuid.UUID(chunk["document_id"]),
                document_version_id=uuid.UUID(chunk["document_version_id"]) if chunk.get("document_version_id") else None,
                chunk_id=uuid.UUID(chunk["chunk_id"]),
                page_number=chunk.get("page_number"),
                text=chunk.get("text", ""),
                confidence_score=chunk.get("score", 0.0),
                relevance_score=chunk.get("relevance_score"),
                metadata=chunk.get("metadata", {}),
            )
            sources.append(source)
        return sources

    def _find_sentence_boundaries(self, text: str) -> list[tuple[int, int]]:
        """Find sentence boundaries in text.

        Args:
            text: Text to analyze

        Returns:
            List of tuples (start_offset, end_offset)
        """
        sentences = []
        sentence_endings = r'(?<=[.!?])\s+'
        current_pos = 0

        for match in re.finditer(sentence_endings, text):
            end_pos = match.end()
            sentences.append((current_pos, end_pos))
            current_pos = end_pos

        # Add final sentence if text doesn't end with punctuation
        if current_pos < len(text):
            sentences.append((current_pos, len(text)))

        return sentences

    def _find_best_match(
        self, text: str, sources: list[SourceReference]
    ) -> Optional[SourceReference]:
        """Find best matching source for given text.

        Args:
            text: Text to find match for
            sources: Available source references

        Returns:
            Best matching source or None
        """
        if not sources:
            return None

        best_source = None
        best_score = 0.0

        for source in sources:
            similarity = self._calculate_similarity(text, source.text)
            combined_score = (similarity + source.confidence_score) / 2

            if combined_score > best_score:
                best_score = combined_score
                best_source = source

        return best_source

    def _calculate_similarity(self, text1: str, text2: str) -> float:
        """Calculate similarity between two texts.

        Uses a simple word overlap approach. In production, this would
        use more sophisticated similarity metrics.

        Args:
            text1: First text
            text2: Second text

        Returns:
            Similarity score between 0 and 1
        """
        words1 = set(text1.lower().split())
        words2 = set(text2.lower().split())

        if not words1 or not words2:
            return 0.0

        intersection = words1.intersection(words2)
        union = words1.union(words2)

        return len(intersection) / len(union) if union else 0.0

    def create_citation_objects(
        self,
        ai_response_id: uuid.UUID,
        citation_result: CitationResult,
        org_id: uuid.UUID,
    ) -> list[dict[str, Any]]:
        """Create citation database objects from citation result.

        Args:
            ai_response_id: ID of the AI response
            citation_result: Citation generation result
            org_id: Organization ID

        Returns:
            List of citation dictionaries
        """
        citations = []

        for idx, match in enumerate(citation_result.citations):
            citation_dict = {
                "ai_response_id": ai_response_id,
                "org_id": org_id,
                "document_id": match.source.document_id,
                "document_version_id": match.source.document_version_id,
                "chunk_id": match.source.chunk_id,
                "page_number": match.source.page_number,
                "citation_text": match.source.text,
                "citation_order": idx + 1,
                "confidence_score": match.source.confidence_score,
                "relevance_score": match.source.relevance_score,
                "start_char_offset": match.start_offset,
                "end_char_offset": match.end_offset,
                "citation_metadata": {
                    "cited_text": match.cited_text,
                    "match_confidence": match.confidence,
                    "source_metadata": match.source.metadata,
                },
            }
            citations.append(citation_dict)

        return citations

    def validate_citations(
        self,
        citations: list[dict[str, Any]],
        generated_content: str,
    ) -> tuple[bool, list[str]]:
        """Validate citations against generated content.

        Args:
            citations: Citations to validate
            generated_content: Generated response text

        Returns:
            Tuple of (is_valid, list_of_issues)
        """
        issues = []

        # Check if citations are within content bounds
        for citation in citations:
            start = citation.get("start_char_offset")
            end = citation.get("end_char_offset")

            if start is not None and end is not None:
                if start < 0 or end > len(generated_content):
                    issues.append(f"Citation {citation.get('id')} has invalid offsets")
                if start >= end:
                    issues.append(f"Citation {citation.get('id')} has invalid offset range")

        # Check confidence scores
        for citation in citations:
            confidence = citation.get("confidence_score", 0.0)
            if confidence < self.min_confidence:
                issues.append(f"Citation {citation.get('id')} has low confidence: {confidence}")

        # Check for duplicate citations
        citation_keys = []
        for citation in citations:
            key = (citation.get("chunk_id"), citation.get("start_char_offset"), citation.get("end_char_offset"))
            if key in citation_keys:
                issues.append(f"Duplicate citation for chunk {citation.get('chunk_id')}")
            citation_keys.append(key)

        # Check citation coverage
        if citations:
            cited_length = sum(
                (c.get("end_char_offset", 0) - c.get("start_char_offset", 0))
                for c in citations
                if c.get("start_char_offset") is not None and c.get("end_char_offset") is not None
            )
            coverage_ratio = cited_length / len(generated_content)
            if coverage_ratio < 0.3:
                issues.append(f"Low citation coverage: {coverage_ratio:.2%}")

        return len(issues) == 0, issues

    def format_citations_for_response(
        self, citations: list[Citation], format_style: str = "markdown"
    ) -> str:
        """Format citations for inclusion in response.

        Args:
            citations: Citations to format
            format_style: Format style ('markdown', 'html', 'text')

        Returns:
            Formatted citation string
        """
        if not citations:
            return ""

        if format_style == "markdown":
            return self._format_markdown_citations(citations)
        elif format_style == "html":
            return self._format_html_citations(citations)
        else:
            return self._format_text_citations(citations)

    def _format_markdown_citations(self, citations: list[dict[str, Any]]) -> str:
        """Format citations in Markdown style.

        Args:
            citations: Citations to format

        Returns:
            Formatted Markdown string
        """
        lines = ["\n\n**Sources:**", ""]
        for idx, citation in enumerate(citations, 1):
            # Support both dict-like citations and objects with attributes.
            def _field(obj, key, default=None):
                if isinstance(obj, dict):
                    return obj.get(key, default)
                return getattr(obj, key, default)

            doc_ref = f"Document {_field(citation, 'document_id')}"
            page_number = _field(citation, 'page_number')
            page_ref = f"Page {page_number}" if page_number else ""
            confidence_ref = f"(Confidence: {_field(citation, 'confidence_score', 0.0):.2f})"

            line = f"{idx}. {doc_ref} {page_ref} {confidence_ref}"
            lines.append(line)

        return "\n".join(lines)

    def _format_html_citations(self, citations: list[dict[str, Any]]) -> str:
        """Format citations in HTML style.

        Args:
            citations: Citations to format

        Returns:
            Formatted HTML string
        """
        html = '<div class="citations"><h4>Sources:</h4><ul>'
        for citation in citations:
            doc_id = citation.get("document_id") if isinstance(citation, dict) else getattr(citation, "document_id", None)
            page_number = citation.get("page_number") if isinstance(citation, dict) else getattr(citation, "page_number", None)
            confidence = citation.get("confidence_score", 0.0) if isinstance(citation, dict) else getattr(citation, "confidence_score", 0.0)
            html += f'<li>Document {doc_id}'
            if page_number:
                html += f', Page {page_number}'
            html += f' (Confidence: {confidence:.2f})</li>'
        html += '</ul></div>'
        return html

    def _format_text_citations(self, citations: list[dict[str, Any]]) -> str:
        """Format citations in plain text style.

        Args:
            citations: Citations to format

        Returns:
            Formatted text string
        """
        lines = ["\nSources:", ""]
        for idx, citation in enumerate(citations, 1):
            doc_id = citation.get("document_id") if isinstance(citation, dict) else getattr(citation, "document_id", None)
            page_number = citation.get("page_number") if isinstance(citation, dict) else getattr(citation, "page_number", None)
            doc_ref = f"Document {doc_id}"
            page_ref = f", Page {page_number}" if page_number else ""
            lines.append(f"{idx}. {doc_ref}{page_ref}")
        return "\n".join(lines)