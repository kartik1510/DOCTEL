"""Document normalizer service — Normalize parsed content to internal document representation.

Per Sprint 3: Transform parsed documents into a normalized internal representation that
later sprints can chunk, embed, index, and retrieve.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Optional

from docintel_api.kernel.log import get_logger
from docintel_api.modules.parsing.layout import LayoutAnalysis, get_layout_analyzer
from docintel_api.modules.parsing.metadata import (
    EnrichedMetadata,
    get_metadata_extractor,
)
from docintel_api.modules.parsing.parsers import (
    DocumentElement,
    ElementType,
    ParseResult,
)

logger = get_logger(__name__)


@dataclass
class NormalizedDocument:
    """Normalized internal document representation.

    This is the canonical format that all subsequent processing (chunking,
    embedding, indexing) works with.
    """

    document_id: uuid.UUID
    version_id: uuid.UUID

    # Content structure
    elements: list[dict[str, Any]]
    raw_text: str

    # Metadata
    metadata: dict[str, Any]
    enriched_metadata: dict[str, Any]

    # Layout structure
    layout_structure: dict[str, Any]

    # Processing info
    parser_info: dict[str, Any]
    processing_timestamp: datetime

    # Quality metrics
    quality_score: float
    processing_warnings: list[str]

    def to_dict(self) -> dict[str, Any]:
        """Convert normalized document to dictionary.

        Returns:
            JSON-serializable dictionary
        """
        return {
            "document_id": str(self.document_id),
            "version_id": str(self.version_id),
            "elements": self.elements,
            "raw_text": self.raw_text,
            "metadata": self.metadata,
            "enriched_metadata": self.enriched_metadata,
            "layout_structure": self.layout_structure,
            "parser_info": self.parser_info,
            "processing_timestamp": self.processing_timestamp.isoformat(),
            "quality_score": self.quality_score,
            "processing_warnings": self.processing_warnings,
        }

    def to_json(self) -> str:
        """Convert normalized document to JSON string.

        Returns:
            JSON string representation
        """
        return json.dumps(self.to_dict(), default=str, ensure_ascii=False)


@dataclass
class NormalizationResult:
    """Result of document normalization."""

    normalized_document: NormalizedDocument
    success: bool
    error_message: Optional[str] = None


class DocumentNormalizer:
    """Service for normalizing parsed documents into internal representation.

    Ensures consistent document format across all file types and provides
    quality metrics for processing decisions.
    """

    def __init__(self) -> None:
        """Initialize document normalizer."""
        self._metadata_extractor = get_metadata_extractor()
        self._layout_analyzer = get_layout_analyzer()

    def normalize(
        self,
        parse_result: ParseResult,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
    ) -> NormalizationResult:
        """Normalize parsed document into internal representation.

        Args:
            parse_result: Result from document parsing
            document_id: Document UUID
            version_id: Document version UUID

        Returns:
            NormalizationResult with normalized document
        """
        try:
            # Extract and enrich metadata
            enriched_metadata = self._metadata_extractor.extract_and_enrich(parse_result)
            metadata_dict = self._metadata_extractor.to_metadata_dict(enriched_metadata)

            # Perform layout analysis
            layout_analysis = self._layout_analyzer.analyze(parse_result)
            layout_structure = self._layout_analyzer.export_structure_as_json(
                layout_analysis, parse_result.elements
            )

            # Normalize elements to standard format
            normalized_elements = self._normalize_elements(parse_result.elements)

            # Calculate quality score
            quality_score = self._calculate_quality_score(
                parse_result, enriched_metadata, layout_analysis
            )

            # Build parser info
            parser_info = {
                "name": parse_result.parser_name,
                "version": parse_result.parser_version,
                "parse_time_ms": parse_result.parse_time_ms,
                "ocr_required": parse_result.ocr_required,
                "ocr_performed": parse_result.ocr_performed,
            }

            # Create normalized document
            normalized_document = NormalizedDocument(
                document_id=document_id,
                version_id=version_id,
                elements=normalized_elements,
                raw_text=parse_result.raw_text,
                metadata=metadata_dict,
                enriched_metadata=self._enriched_metadata_to_dict(enriched_metadata),
                layout_structure=layout_structure,
                parser_info=parser_info,
                processing_timestamp=datetime.now(UTC),
                quality_score=quality_score,
                processing_warnings=parse_result.warnings,
            )

            logger.info(
                "document_normalized",
                document_id=str(document_id),
                version_id=str(version_id),
                quality_score=quality_score,
                element_count=len(normalized_elements),
            )

            return NormalizationResult(
                normalized_document=normalized_document,
                success=True,
            )

        except Exception as exc:
            logger.error(
                "document_normalization_failed",
                document_id=str(document_id),
                error=str(exc),
            )
            return NormalizationResult(
                normalized_document=None,  # type: ignore
                success=False,
                error_message=str(exc),
            )

    def _normalize_elements(self, elements: list[DocumentElement]) -> list[dict[str, Any]]:
        """Normalize document elements to standard format.

        Args:
            elements: List of document elements

        Returns:
            List of normalized element dictionaries
        """
        normalized = []

        for i, element in enumerate(elements):
            normalized_element = {
                "id": f"el_{i}",
                "type": element.element_type.value,
                "content": element.content,
                "page_number": element.page_number,
                "confidence": element.confidence,
                "bbox": element.bbox,
                "metadata": element.metadata,
            }

            # Add computed fields
            normalized_element["content_length"] = len(element.content)
            normalized_element["word_count"] = len(element.content.split())

            normalized.append(normalized_element)

        return normalized

    def _enriched_metadata_to_dict(self, enriched: EnrichedMetadata) -> dict[str, Any]:
        """Convert enriched metadata to dictionary.

        Args:
            enriched: Enriched metadata object

        Returns:
            Dictionary representation
        """
        base = enriched.base

        return {
            "word_count": enriched.word_count,
            "character_count": enriched.character_count,
            "sentence_count": enriched.sentence_count,
            "paragraph_count": enriched.paragraph_count,
            "has_tables": enriched.has_tables,
            "has_images": enriched.has_images,
            "has_headings": enriched.has_headings,
            "reading_time_minutes": enriched.reading_time_minutes,
            "extracted_keywords": enriched.extracted_keywords,
            "content_summary": enriched.content_summary,
            "base": {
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
                "custom_metadata": base.custom_metadata,
            },
        }

    def _calculate_quality_score(
        self,
        parse_result: ParseResult,
        enriched_metadata: EnrichedMetadata,
        layout_analysis: LayoutAnalysis,
    ) -> float:
        """Calculate overall document quality score.

        Args:
            parse_result: Result from document parsing
            enriched_metadata: Enriched metadata
            layout_analysis: Layout analysis result

        Returns:
            Quality score between 0 and 1
        """
        score = 1.0
        factors = []

        # Content quality factors
        if enriched_metadata.word_count == 0:
            score -= 0.3
            factors.append("no_content")

        if enriched_metadata.word_count < 10:
            score -= 0.1
            factors.append("minimal_content")

        # OCR quality factors
        if parse_result.ocr_required:
            if not parse_result.ocr_performed:
                score -= 0.2
                factors.append("ocr_required_but_not_performed")
            else:
                # Check OCR confidence from elements
                ocr_elements = [
                    el for el in parse_result.elements
                    if el.metadata.get("source") == "ocr"
                ]
                if ocr_elements:
                    avg_confidence = sum(el.confidence for el in ocr_elements) / len(ocr_elements)
                    if avg_confidence < 0.7:
                        score -= 0.1
                        factors.append("low_ocr_confidence")

        # Layout quality factors
        if not layout_analysis.structure_preserved:
            score -= 0.1
            factors.append("structure_not_preserved")

        if layout_analysis.reading_flow_score < 0.7:
            score -= 0.05
            factors.append("poor_reading_flow")

        # Warning factors
        if parse_result.warnings:
            score -= min(0.1, len(parse_result.warnings) * 0.02)
            factors.append(f"warnings_{len(parse_result.warnings)}")

        # Metadata quality factors
        if not enriched_metadata.base.title:
            score -= 0.05
            factors.append("no_title")

        if not enriched_metadata.base.language:
            score -= 0.05
            factors.append("no_language")

        # Ensure score is within bounds
        score = max(0.0, min(1.0, score))

        logger.debug(
            "quality_score_calculated",
            score=score,
            factors=factors,
        )

        return score

    def is_quality_acceptable(self, quality_score: float, threshold: float = 0.6) -> bool:
        """Check if document quality is acceptable.

        Args:
            quality_score: Quality score (0-1)
            threshold: Minimum acceptable threshold

        Returns:
            True if quality is acceptable
        """
        return quality_score >= threshold

    def extract_chunks_for_indexing(
        self, normalized_document: NormalizedDocument, chunk_size: int = 500
    ) -> list[dict[str, Any]]:
        """Extract text chunks suitable for indexing.

        Args:
            normalized_document: Normalized document
            chunk_size: Maximum characters per chunk

        Returns:
            List of text chunks with metadata
        """
        chunks = []
        current_chunk = ""
        current_metadata = {"page_number": None, "element_type": None}

        for element in normalized_document.elements:
            element_type = element["type"]
            content = element["content"]
            page_number = element.get("page_number")

            # Start new chunk on headings
            if element_type == ElementType.HEADING.value and current_chunk:
                chunks.append({
                    "content": current_chunk.strip(),
                    "metadata": current_metadata.copy(),
                })
                current_chunk = ""
                current_metadata = {"page_number": page_number, "element_type": element_type}

            # Add element to current chunk
            if len(current_chunk) + len(content) > chunk_size and current_chunk:
                chunks.append({
                    "content": current_chunk.strip(),
                    "metadata": current_metadata.copy(),
                })
                current_chunk = content
                current_metadata = {"page_number": page_number, "element_type": element_type}
            else:
                current_chunk += "\n" + content if current_chunk else content
                current_metadata["page_number"] = page_number or current_metadata["page_number"]
                current_metadata["element_type"] = element_type

        # Add final chunk
        if current_chunk.strip():
            chunks.append({
                "content": current_chunk.strip(),
                "metadata": current_metadata,
            })

        return chunks


def get_document_normalizer() -> DocumentNormalizer:
    """Get the document normalizer instance.

    Returns:
        DocumentNormalizer instance
    """
    return DocumentNormalizer()


__all__ = [
    "DocumentNormalizer",
    "NormalizationResult",
    "NormalizedDocument",
    "get_document_normalizer",
]