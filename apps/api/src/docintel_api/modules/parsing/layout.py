"""Layout analysis service — Document structure preservation and analysis.

Per Sprint 3: Extract and preserve headings, paragraphs, lists, tables, images,
captions, footnotes, hyperlinks, page boundaries, and reading order for later chunking.
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from typing import Any, Optional

from docintel_api.kernel.log import get_logger
from docintel_api.modules.parsing.parsers import (
    DocumentElement,
    ElementType,
    ParseResult,
)

logger = get_logger(__name__)


@dataclass
class LayoutAnalysis:
    """Result of layout analysis on a document."""

    reading_order: list[str]  # Ordered list of element IDs in reading order
    hierarchy: dict[str, list[str]]  # Parent-child relationships (heading -> content)
    sections: list[dict[str, Any]]  # Document sections by heading
    table_of_contents: list[dict[str, Any]]  # Extracted TOC structure
    reading_flow_score: float  # How well the document follows natural reading flow (0-1)
    structure_preserved: bool  # Whether document structure was successfully preserved


class LayoutAnalyzer:
    """Service for analyzing and preserving document layout structure.

    Ensures that document structure is maintained for accurate chunking
    and retrieval in later sprints.
    """

    def __init__(self) -> None:
        """Initialize layout analyzer."""
        pass

    def analyze(self, parse_result: ParseResult) -> LayoutAnalysis:
        """Perform comprehensive layout analysis on parsed document.

        Args:
            parse_result: Result from document parsing

        Returns:
            LayoutAnalysis with structural information
        """
        # Generate reading order
        reading_order = self._determine_reading_order(parse_result.elements)

        # Build hierarchy
        hierarchy = self._build_hierarchy(parse_result.elements)

        # Extract sections
        sections = self._extract_sections(parse_result.elements, hierarchy)

        # Generate table of contents
        table_of_contents = self._extract_table_of_contents(parse_result.elements)

        # Calculate reading flow score
        reading_flow_score = self._calculate_reading_flow_score(parse_result.elements)

        # Check if structure was preserved
        structure_preserved = self._check_structure_preserved(parse_result.elements)

        analysis = LayoutAnalysis(
            reading_order=reading_order,
            hierarchy=hierarchy,
            sections=sections,
            table_of_contents=table_of_contents,
            reading_flow_score=reading_flow_score,
            structure_preserved=structure_preserved,
        )

        logger.info(
            "layout_analyzed",
            elements_count=len(parse_result.elements),
            sections_count=len(sections),
            reading_flow_score=reading_flow_score,
            structure_preserved=structure_preserved,
        )

        return analysis

    def _determine_reading_order(self, elements: list[DocumentElement]) -> list[str]:
        """Determine natural reading order of elements.

        Args:
            elements: List of document elements

        Returns:
            List of element IDs in reading order
        """
        # Simple approach: elements are already in reading order from parsers
        # More sophisticated analysis could detect columns, sidebars, etc.

        # Filter out structural elements that don't contribute to reading order
        reading_elements = [
            el for el in elements
            if el.element_type not in [ElementType.PAGE_BREAK]
        ]

        # For now, return elements in their current order
        # Future enhancement: detect multi-column layouts and reorder
        return [f"element_{i}" for i, _ in enumerate(reading_elements)]

    def _build_hierarchy(self, elements: list[DocumentElement]) -> dict[str, list[str]]:
        """Build hierarchical structure (headings -> content).

        Args:
            elements: List of document elements

        Returns:
            Dictionary mapping heading IDs to their child elements
        """
        hierarchy: dict[str, list[str]] = {}
        current_heading_id: Optional[str] = None
        current_level = 0

        for i, element in enumerate(elements):
            element_id = f"element_{i}"

            if element.element_type == ElementType.HEADING:
                # New heading starts a new section
                level = element.metadata.get("level", 0)

                # Find parent heading (next lower level)
                parent_id = None
                if level > current_level:
                    parent_id = current_heading_id
                else:
                    # Find a heading at a lower level
                    for j in range(i - 1, -1, -1):
                        prev_el = elements[j]
                        if prev_el.element_type == ElementType.HEADING:
                            prev_level = prev_el.metadata.get("level", 0)
                            if prev_level < level:
                                parent_id = f"element_{j}"
                                break

                hierarchy[element_id] = []
                current_heading_id = element_id
                current_level = level

            elif current_heading_id is not None:
                # Add non-heading elements to current heading's section
                if current_heading_id not in hierarchy:
                    hierarchy[current_heading_id] = []
                hierarchy[current_heading_id].append(element_id)

        return hierarchy

    def _extract_sections(
        self, elements: list[DocumentElement], hierarchy: dict[str, list[str]]
    ) -> list[dict[str, Any]]:
        """Extract document sections based on headings.

        Args:
            elements: List of document elements
            hierarchy: Hierarchy mapping

        Returns:
            List of sections with metadata
        """
        sections: list[dict[str, Any]] = []

        for heading_id, child_ids in hierarchy.items():
            # Find the heading element
            heading_idx = int(heading_id.split("_")[1])
            heading_element = elements[heading_idx]

            if heading_element.element_type != ElementType.HEADING:
                continue

            # Get child elements
            child_elements = []
            for child_id in child_ids:
                child_idx = int(child_id.split("_")[1])
                if child_idx < len(elements):
                    child_elements.append(elements[child_idx])

            # Extract section text
            section_text = "\n".join(el.content for el in child_elements if el.content)

            sections.append({
                "id": heading_id,
                "title": heading_element.content,
                "level": heading_element.metadata.get("level", 0),
                "page_number": heading_element.page_number,
                "element_count": len(child_elements),
                "text_length": len(section_text),
                "child_elements": child_ids,
            })

        # Sort by page number, then by level
        sections.sort(key=lambda s: (s["page_number"] or 0, s["level"]))

        return sections

    def _extract_table_of_contents(self, elements: list[DocumentElement]) -> list[dict[str, Any]]:
        """Extract table of contents from headings.

        Args:
            elements: List of document elements

        Returns:
            List of TOC entries
        """
        toc: list[dict[str, Any]] = []

        for i, element in enumerate(elements):
            if element.element_type == ElementType.HEADING:
                toc.append({
                    "id": f"element_{i}",
                    "title": element.content,
                    "level": element.metadata.get("level", 0),
                    "page_number": element.page_number,
                })

        return toc

    def _calculate_reading_flow_score(self, elements: list[DocumentElement]) -> float:
        """Calculate how well document follows natural reading flow.

        Args:
            elements: List of document elements

        Returns:
            Score between 0 and 1 (higher is better)
        """
        if not elements:
            return 0.0

        # Simple heuristic: check if headings are properly ordered by level
        # and if content follows headings

        score = 1.0
        penalties = 0

        # Check heading level progression (should not jump up more than 1 level)
        last_level = 0
        for element in elements:
            if element.element_type == ElementType.HEADING:
                level = element.metadata.get("level", 0)
                if level > last_level + 1:
                    penalties += 1
                last_level = level

        # Check for empty sections (heading with no content)
        heading_indices = [i for i, el in enumerate(elements) if el.element_type == ElementType.HEADING]
        for i, heading_idx in enumerate(heading_indices):
            next_heading_idx = heading_indices[i + 1] if i < len(heading_indices) - 1 else len(elements)

            # Check if there's content between this heading and the next
            has_content = any(
                el.element_type != ElementType.HEADING and el.content.strip()
                for el in elements[heading_idx + 1:next_heading_idx]
            )

            if not has_content:
                penalties += 1

        # Calculate final score
        if penalties > 0:
            score = max(0.0, 1.0 - (penalties * 0.1))

        return score

    def _check_structure_preserved(self, elements: list[DocumentElement]) -> bool:
        """Check if document structure was successfully preserved.

        Args:
            elements: List of document elements

        Returns:
            True if structure appears preserved
        """
        if not elements:
            return False

        # Check if we have structural elements
        has_headings = any(el.element_type == ElementType.HEADING for el in elements)
        has_paragraphs = any(el.element_type == ElementType.PARAGRAPH for el in elements)

        # At minimum, we should have some content
        has_content = any(el.content.strip() for el in elements)

        return has_content and (has_headings or has_paragraphs)

    def get_reading_chunks(
        self, elements: list[DocumentElement], max_chars: int = 1000
    ) -> list[str]:
        """Get reading chunks that preserve document structure.

        Args:
            elements: List of document elements
            max_chars: Maximum characters per chunk

        Returns:
            List of text chunks
        """
        chunks: list[str] = []
        current_chunk = ""

        for element in elements:
            if not element.content.strip():
                continue

            # Start new chunk on headings
            if element.element_type == ElementType.HEADING and current_chunk:
                chunks.append(current_chunk.strip())
                current_chunk = ""

            # Add element content
            if len(current_chunk) + len(element.content) > max_chars and current_chunk:
                chunks.append(current_chunk.strip())
                current_chunk = element.content
            else:
                current_chunk += "\n" + element.content if current_chunk else element.content

        # Add final chunk
        if current_chunk.strip():
            chunks.append(current_chunk.strip())

        return chunks

    def export_structure_as_json(
        self, analysis: LayoutAnalysis, elements: list[DocumentElement]
    ) -> dict[str, Any]:
        """Export layout structure as JSON-serializable dictionary.

        Args:
            analysis: Layout analysis result
            elements: List of document elements

        Returns:
            JSON-serializable structure dictionary
        """
        structure = {
            "reading_order": analysis.reading_order,
            "hierarchy": analysis.hierarchy,
            "sections": analysis.sections,
            "table_of_contents": analysis.table_of_contents,
            "reading_flow_score": analysis.reading_flow_score,
            "structure_preserved": analysis.structure_preserved,
            "elements": [
                {
                    "id": f"element_{i}",
                    "type": el.element_type.value,
                    "content": el.content[:200] + "..." if len(el.content) > 200 else el.content,
                    "page_number": el.page_number,
                    "metadata": el.metadata,
                }
                for i, el in enumerate(elements)
            ],
        }

        return structure


def get_layout_analyzer() -> LayoutAnalyzer:
    """Get the layout analyzer instance.

    Returns:
        LayoutAnalyzer instance
    """
    return LayoutAnalyzer()


__all__ = ["LayoutAnalysis", "LayoutAnalyzer", "get_layout_analyzer"]