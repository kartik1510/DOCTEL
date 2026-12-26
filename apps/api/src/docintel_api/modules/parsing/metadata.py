"""Metadata extraction service — Rich metadata extraction from parsed documents.

Per Sprint 3: Extract comprehensive metadata including title, author, language,
page count, creation/modification dates, MIME type, file size, checksum, and keywords.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional

from docintel_api.kernel.log import get_logger
from docintel_api.modules.parsing.parsers import DocumentMetadata, ParseResult

logger = get_logger(__name__)


@dataclass
class EnrichedMetadata:
    """Enriched metadata with additional computed fields."""

    base: DocumentMetadata
    word_count: int = 0
    character_count: int = 0
    sentence_count: int = 0
    paragraph_count: int = 0
    has_tables: bool = False
    has_images: bool = False
    has_headings: bool = False
    reading_time_minutes: float = 0.0
    extracted_keywords: list[str] = field(default_factory=list)
    content_summary: Optional[str] = None


class MetadataExtractor:
    """Service for extracting and enriching document metadata.

    Combines parser-extracted metadata with computed statistics and
    advanced analysis.
    """

    def __init__(self) -> None:
        """Initialize metadata extractor."""
        pass

    def extract_and_enrich(self, parse_result: ParseResult) -> EnrichedMetadata:
        """Extract and enrich metadata from parse result.

        Args:
            parse_result: Result from document parsing

        Returns:
            EnrichedMetadata with base and computed metadata
        """
        base_metadata = parse_result.metadata

        # Compute statistics
        text = parse_result.get_text_content()
        word_count = self._count_words(text)
        character_count = len(text)
        sentence_count = self._count_sentences(text)
        paragraph_count = len(parse_result.get_paragraphs())

        # Check for specific content types
        has_tables = bool(parse_result.get_tables())
        has_images = any(
            el.element_type.value in ["image", "table"] for el in parse_result.elements
        )
        has_headings = bool(parse_result.get_headings())

        # Calculate reading time (average 200 words per minute)
        reading_time_minutes = word_count / 200.0 if word_count > 0 else 0.0

        # Extract keywords if not present
        extracted_keywords = base_metadata.keywords or self._extract_keywords(text)

        # Generate content summary
        content_summary = self._generate_summary(text)

        enriched = EnrichedMetadata(
            base=base_metadata,
            word_count=word_count,
            character_count=character_count,
            sentence_count=sentence_count,
            paragraph_count=paragraph_count,
            has_tables=has_tables,
            has_images=has_images,
            has_headings=has_headings,
            reading_time_minutes=reading_time_minutes,
            extracted_keywords=extracted_keywords,
            content_summary=content_summary,
        )

        logger.info(
            "metadata_enriched",
            word_count=word_count,
            has_tables=has_tables,
            has_images=has_images,
            language=base_metadata.language,
        )

        return enriched

    def to_metadata_dict(self, enriched: EnrichedMetadata) -> dict[str, Any]:
        """Convert enriched metadata to dictionary format.

        Args:
            enriched: Enriched metadata object

        Returns:
            Dictionary suitable for JSON serialization
        """
        base = enriched.base

        metadata_dict = {
            # Basic metadata
            "title": base.title,
            "author": base.author,
            "language": base.language,
            "page_count": base.page_count,
            "creation_date": base.creation_date.isoformat() if base.creation_date else None,
            "modification_date": base.modification_date.isoformat() if base.modification_date else None,
            "mime_type": base.mime_type,
            "file_size": base.file_size,
            "checksum": base.checksum_sha256.hex() if base.checksum_sha256 else None,
            "keywords": base.keywords,
            # Computed statistics
            "word_count": enriched.word_count,
            "character_count": enriched.character_count,
            "sentence_count": enriched.sentence_count,
            "paragraph_count": enriched.paragraph_count,
            "has_tables": enriched.has_tables,
            "has_images": enriched.has_images,
            "has_headings": enriched.has_headings,
            "reading_time_minutes": round(enriched.reading_time_minutes, 2),
            "extracted_keywords": enriched.extracted_keywords,
            "content_summary": enriched.content_summary,
            # Custom metadata from parsers
            "custom": base.custom_metadata,
        }

        return metadata_dict

    def _count_words(self, text: str) -> int:
        """Count words in text.

        Args:
            text: Text to analyze

        Returns:
            Word count
        """
        if not text.strip():
            return 0

        # Split by whitespace and filter empty strings
        words = [word for word in text.split() if word.strip()]
        return len(words)

    def _count_sentences(self, text: str) -> int:
        """Count sentences in text.

        Args:
            text: Text to analyze

        Returns:
            Sentence count
        """
        if not text.strip():
            return 0

        # Simple sentence detection by periods, exclamation marks, and question marks
        # followed by whitespace or end of string
        sentence_pattern = r'[.!?]+(?:\s|$)'
        sentences = re.findall(sentence_pattern, text)

        # Filter out abbreviations (common patterns)
        abbreviations = {"Mr.", "Mrs.", "Ms.", "Dr.", "Prof.", "Sr.", "Jr.", "vs.", "etc.", "i.e.", "e.g."}
        filtered_sentences = [
            s for s in sentences if not any(abbrev in text for abbrev in abbreviations)
        ]

        return max(1, len(filtered_sentences)) if filtered_sentences else 0

    def _extract_keywords(self, text: str, max_keywords: int = 10) -> list[str]:
        """Extract keywords from text using simple frequency analysis.

        Args:
            text: Text to analyze
            max_keywords: Maximum number of keywords to return

        Returns:
            List of keywords
        """
        if not text.strip():
            return []

        # Simple keyword extraction: find frequent meaningful words
        # Remove common stop words and very short words
        stop_words = {
            "the", "a", "an", "and", "or", "but", "in", "on", "at", "to", "for", "of",
            "with", "by", "from", "as", "is", "was", "are", "were", "been", "be",
            "have", "has", "had", "do", "does", "did", "will", "would", "should",
            "can", "could", "may", "might", "must", "shall", "this", "that", "these",
            "those", "i", "you", "he", "she", "it", "we", "they", "what", "which",
            "who", "when", "where", "why", "how", "all", "each", "every", "both",
            "few", "more", "most", "other", "some", "such", "no", "nor", "not",
            "only", "own", "same", "so", "than", "too", "very", "just", "also",
        }

        # Tokenize and normalize
        words = re.findall(r'\b[a-zA-Z]{3,}\b', text.lower())
        meaningful_words = [w for w in words if w not in stop_words]

        if not meaningful_words:
            return []

        # Count word frequencies
        word_freq = {}
        for word in meaningful_words:
            word_freq[word] = word_freq.get(word, 0) + 1

        # Sort by frequency and return top keywords
        sorted_words = sorted(word_freq.items(), key=lambda x: x[1], reverse=True)
        keywords = [word for word, _ in sorted_words[:max_keywords]]

        return keywords

    def _generate_summary(self, text: str, max_sentences: int = 3) -> Optional[str]:
        """Generate a summary of the text.

        Args:
            text: Text to summarize
            max_sentences: Maximum number of sentences in summary

        Returns:
            Summary text or None
        """
        if not text.strip():
            return None

        # Simple extractive summary: take first few sentences
        sentences = re.split(r'[.!?]+(?:\s|$)', text)
        sentences = [s.strip() for s in sentences if s.strip()]

        if not sentences:
            return None

        summary_sentences = sentences[:max_sentences]
        summary = '. '.join(summary_sentences) + ('.' if len(summary_sentences) > 0 else '')

        # Limit summary length
        if len(summary) > 500:
            summary = summary[:500].rsplit(' ', 1)[0] + '...'

        return summary

    def validate_checksum(self, file_bytes: bytes, expected_checksum: bytes) -> bool:
        """Validate file checksum.

        Args:
            file_bytes: Raw file bytes
            expected_checksum: Expected SHA256 checksum

        Returns:
            True if checksums match
        """
        actual_checksum = hashlib.sha256(file_bytes).digest()
        return actual_checksum == expected_checksum

    def detect_language_from_content(self, text: str) -> Optional[str]:
        """Detect language from text content.

        Args:
            text: Text to analyze

        Returns:
            Language code or None
        """
        try:
            from langdetect import detect

            return detect(text)
        except Exception as exc:
            logger.warning("language_detection_failed", error=str(exc))
            return None


def get_metadata_extractor() -> MetadataExtractor:
    """Get the metadata extractor instance.

    Returns:
        MetadataExtractor instance
    """
    return MetadataExtractor()


__all__ = ["EnrichedMetadata", "MetadataExtractor", "get_metadata_extractor"]