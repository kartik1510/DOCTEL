"""Text and Markdown parsers — Plain text and Markdown document parsers.

Per Sprint 3: Simple parsers for plain text and Markdown files with basic
structure detection and metadata extraction.
"""

from __future__ import annotations

import io
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional
import re

from docintel_api.kernel.log import get_logger
from docintel_api.modules.parsing.parsers import (
    BaseParser,
    DocumentElement,
    DocumentMetadata,
    ElementType,
    ParseResult,
    register_parser,
)

logger = get_logger(__name__)


@register_parser
class TxtParser(BaseParser):
    """Plain text document parser.

    Extracts text content with basic paragraph detection.
    Preserves simple structure.
    """

    @property
    def supported_mime_types(self) -> list[str]:
        """Return supported MIME types."""
        return [
            "text/plain",
            "text/text",
        ]

    @property
    def supported_extensions(self) -> list[str]:
        """Return supported file extensions."""
        return ["txt", "text"]

    @property
    def parser_name(self) -> str:
        """Return parser name."""
        return "txt_parser"

    def can_parse(self, mime_type: str, filename: str) -> bool:
        """Check if this parser can handle the file."""
        if mime_type in self.supported_mime_types:
            return True
        _, ext = filename.rsplit(".", 1) if "." in filename else (filename, "")
        return ext.lower() in self.supported_extensions

    def parse(self, file_bytes: bytes, filename: str) -> ParseResult:
        """Parse a plain text document.

        Args:
            file_bytes: Raw text file bytes
            filename: Original filename

        Returns:
            ParseResult with extracted content and metadata
        """
        start_time = time.time()
        elements: list[DocumentElement] = []
        warnings: list[str] = []

        try:
            # Try to decode with UTF-8, fallback to latin-1
            try:
                text = file_bytes.decode("utf-8")
            except UnicodeDecodeError:
                text = file_bytes.decode("latin-1")

            # Extract metadata
            metadata = self._extract_metadata(filename, file_bytes, text)

            # Extract paragraphs (split by double newlines)
            paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
            for para in paragraphs:
                elements.append(
                    DocumentElement(
                        element_type=ElementType.PARAGRAPH,
                        content=para,
                    )
                )

            # If no paragraphs found, treat entire text as single paragraph
            if not elements and text.strip():
                elements.append(
                    DocumentElement(
                        element_type=ElementType.PARAGRAPH,
                        content=text.strip(),
                    )
                )

            parse_time_ms = int((time.time() - start_time) * 1000)
            raw_text = text.strip()

            logger.info(
                "txt_parsed",
                filename=filename,
                paragraphs=len(elements),
                parse_time_ms=parse_time_ms,
            )

            return ParseResult(
                elements=elements,
                metadata=metadata,
                parser_name=self.parser_name,
                parse_time_ms=parse_time_ms,
                warnings=warnings,
                raw_text=raw_text,
            )

        except Exception as exc:
            logger.error("txt_parse_failed", filename=filename, error=str(exc))
            raise RuntimeError(f"Failed to parse text file: {exc}") from exc

    def _extract_metadata(
        self, filename: str, file_bytes: bytes, text: str
    ) -> DocumentMetadata:
        """Extract metadata from text file.

        Args:
            filename: Original filename
            file_bytes: Raw file bytes
            text: Decoded text content

        Returns:
            DocumentMetadata with extracted information
        """
        metadata = DocumentMetadata()

        metadata.title = filename
        metadata.mime_type = "text/plain"
        metadata.file_size = len(file_bytes)
        metadata.checksum_sha256 = self._calculate_checksum(file_bytes)
        metadata.language = self._detect_language(text)

        return metadata


@register_parser
class MarkdownParser(BaseParser):
    """Markdown document parser.

    Extracts headings, paragraphs, lists, code blocks, and links.
    Preserves Markdown structure for better chunking.
    """

    @property
    def supported_mime_types(self) -> list[str]:
        """Return supported MIME types."""
        return [
            "text/markdown",
            "text/x-markdown",
        ]

    @property
    def supported_extensions(self) -> list[str]:
        """Return supported file extensions."""
        return ["md", "markdown", "mkd"]

    @property
    def parser_name(self) -> str:
        """Return parser name."""
        return "md_parser"

    def can_parse(self, mime_type: str, filename: str) -> bool:
        """Check if this parser can handle the file."""
        if mime_type in self.supported_mime_types:
            return True
        _, ext = filename.rsplit(".", 1) if "." in filename else (filename, "")
        return ext.lower() in self.supported_extensions

    def parse(self, file_bytes: bytes, filename: str) -> ParseResult:
        """Parse a Markdown document.

        Args:
            file_bytes: Raw Markdown file bytes
            filename: Original filename

        Returns:
            ParseResult with extracted content and metadata
        """
        start_time = time.time()
        elements: list[DocumentElement] = []
        warnings: list[str] = []

        try:
            # Try to decode with UTF-8, fallback to latin-1
            try:
                text = file_bytes.decode("utf-8")
            except UnicodeDecodeError:
                text = file_bytes.decode("latin-1")

            # Extract metadata
            metadata = self._extract_metadata(filename, file_bytes, text)

            # Parse Markdown structure
            elements = self._parse_markdown(text)

            parse_time_ms = int((time.time() - start_time) * 1000)
            raw_text = text.strip()

            logger.info(
                "markdown_parsed",
                filename=filename,
                elements=len(elements),
                parse_time_ms=parse_time_ms,
            )

            return ParseResult(
                elements=elements,
                metadata=metadata,
                parser_name=self.parser_name,
                parse_time_ms=parse_time_ms,
                warnings=warnings,
                raw_text=raw_text,
            )

        except Exception as exc:
            logger.error("markdown_parse_failed", filename=filename, error=str(exc))
            raise RuntimeError(f"Failed to parse Markdown file: {exc}") from exc

    def _extract_metadata(
        self, filename: str, file_bytes: bytes, text: str
    ) -> DocumentMetadata:
        """Extract metadata from Markdown file.

        Args:
            filename: Original filename
            file_bytes: Raw file bytes
            text: Decoded text content

        Returns:
            DocumentMetadata with extracted information
        """
        metadata = DocumentMetadata()

        metadata.title = filename
        metadata.mime_type = "text/markdown"
        metadata.file_size = len(file_bytes)
        metadata.checksum_sha256 = self._calculate_checksum(file_bytes)
        metadata.language = self._detect_language(text)

        # Extract title from first heading
        first_heading = re.match(r"^#\s+(.+)$", text, re.MULTILINE)
        if first_heading:
            metadata.title = first_heading.group(1).strip()

        # Extract front matter metadata (YAML)
        front_matter = re.match(r"^---\n(.*?)\n---", text, re.DOTALL)
        if front_matter:
            import yaml

            try:
                fm_data = yaml.safe_load(front_matter.group(1))
                if isinstance(fm_data, dict):
                    if "title" in fm_data:
                        metadata.title = fm_data["title"]
                    if "author" in fm_data:
                        metadata.author = fm_data["author"]
                    if "keywords" in fm_data:
                        metadata.keywords = fm_data["keywords"]
            except Exception:
                pass

        return metadata

    def _parse_markdown(self, text: str) -> list[DocumentElement]:
        """Parse Markdown text into structured elements.

        Args:
            text: Markdown text

        Returns:
            List of document elements
        """
        elements: list[DocumentElement] = []
        lines = text.split("\n")
        i = 0

        while i < len(lines):
            line = lines[i]

            # Headings
            heading_match = re.match(r"^(#{1,6})\s+(.+)$", line)
            if heading_match:
                level = len(heading_match.group(1))
                content = heading_match.group(2).strip()
                elements.append(
                    DocumentElement(
                        element_type=ElementType.HEADING,
                        content=content,
                        metadata={"level": level},
                    )
                )
                i += 1
                continue

            # Code blocks
            if line.strip().startswith("```"):
                code_lines = []
                i += 1
                while i < len(lines) and not lines[i].strip().startswith("```"):
                    code_lines.append(lines[i])
                    i += 1
                code_content = "\n".join(code_lines).strip()
                if code_content:
                    elements.append(
                        DocumentElement(
                            element_type=ElementType.PARAGRAPH,
                            content=f"```\n{code_content}\n```",
                            metadata={"code_block": True},
                        )
                    )
                i += 1
                continue

            # Lists
            if re.match(r"^\s*[-*+]\s+", line) or re.match(r"^\s*\d+\.\s+", line):
                list_items = []
                while i < len(lines) and (
                    re.match(r"^\s*[-*+]\s+", lines[i]) or re.match(r"^\s*\d+\.\s+", lines[i])
                ):
                    item_text = re.sub(r"^\s*[-*+]\d+\.\s+", "", lines[i]).strip()
                    list_items.append(item_text)
                    i += 1

                if list_items:
                    # Create list container
                    elements.append(
                        DocumentElement(
                            element_type=ElementType.LIST,
                            content="",
                            metadata={"items": list_items},
                        )
                    )

                    # Add individual list items
                    for item_text in list_items:
                        elements.append(
                            DocumentElement(
                                element_type=ElementType.LIST_ITEM,
                                content=item_text,
                                metadata={"list_index": list_items.index(item_text)},
                            )
                        )
                continue

            # Links
            link_match = re.search(r"\[([^\]]+)\]\(([^)]+)\)", line)
            if link_match:
                link_text = link_match.group(1)
                link_url = link_match.group(2)
                elements.append(
                    DocumentElement(
                        element_type=ElementType.HYPERLINK,
                        content=link_text,
                        metadata={"url": link_url},
                    )
                )
                i += 1
                continue

            # Regular paragraphs
            if line.strip():
                # Collect consecutive non-empty lines as paragraph
                paragraph_lines = [line.strip()]
                i += 1
                while i < len(lines) and lines[i].strip() and not self._is_special_line(lines[i]):
                    paragraph_lines.append(lines[i].strip())
                    i += 1

                paragraph = " ".join(paragraph_lines)
                if paragraph:
                    elements.append(
                        DocumentElement(
                            element_type=ElementType.PARAGRAPH,
                            content=paragraph,
                        )
                    )
                continue

            i += 1

        return elements

    def _is_special_line(self, line: str) -> bool:
        """Check if line is a special Markdown line (heading, list, etc.).

        Args:
            line: Line to check

        Returns:
            True if line is special
        """
        return bool(
            re.match(r"^#{1,6}\s+", line)
            or re.match(r"^\s*[-*+]\s+", line)
            or re.match(r"^\s*\d+\.\s+", line)
            or line.strip().startswith("```")
            or re.search(r"\[([^\]]+)\]\(([^)]+)\)", line)
        )


__all__ = ["MarkdownParser", "TxtParser"]