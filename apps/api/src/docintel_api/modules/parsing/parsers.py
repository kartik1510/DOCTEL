"""Parser abstraction layer — Base parser interface and factory pattern.

Per Sprint 3: Parser abstraction that allows adding new file types without modifying
existing parsers. Each parser returns a common normalized document model.
"""

from __future__ import annotations

import io
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Optional


class ElementType(str, Enum):
    """Types of document elements extracted during parsing."""

    HEADING = "heading"
    PARAGRAPH = "paragraph"
    LIST = "list"
    LIST_ITEM = "list_item"
    TABLE = "table"
    TABLE_ROW = "table_row"
    TABLE_CELL = "table_cell"
    IMAGE = "image"
    CAPTION = "caption"
    FOOTNOTE = "footnote"
    HYPERLINK = "hyperlink"
    PAGE_BREAK = "page_break"


@dataclass
class DocumentElement:
    """A single structural element extracted from a document."""

    element_type: ElementType
    content: str
    metadata: dict[str, Any] = field(default_factory=dict)
    bbox: Optional[dict[str, float]] = None  # Bounding box: {x, y, width, height}
    page_number: Optional[int] = None
    confidence: float = 1.0

    def __post_init__(self) -> None:
        """Validate document element."""
        if not 0 <= self.confidence <= 1:
            raise ValueError(f"Confidence must be between 0 and 1, got {self.confidence}")


@dataclass
class DocumentMetadata:
    """Rich metadata extracted from a document."""

    title: Optional[str] = None
    author: Optional[str] = None
    language: Optional[str] = None
    page_count: Optional[int] = None
    creation_date: Optional[datetime] = None
    modification_date: Optional[datetime] = None
    mime_type: Optional[str] = None
    file_size: Optional[int] = None
    checksum_sha256: Optional[bytes] = None
    keywords: list[str] = field(default_factory=list)
    custom_metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class ParseResult:
    """Result of parsing a document."""

    elements: list[DocumentElement]
    metadata: DocumentMetadata
    parser_name: str
    parser_version: str = "1.0.0"
    parse_time_ms: Optional[int] = None
    ocr_required: bool = False
    ocr_performed: bool = False
    warnings: list[str] = field(default_factory=list)
    raw_text: str = ""

    def get_text_content(self) -> str:
        """Get the full text content from all elements."""
        return "\n".join(el.content for el in self.elements if el.content)

    def get_headings(self) -> list[DocumentElement]:
        """Get all heading elements."""
        return [el for el in self.elements if el.element_type == ElementType.HEADING]

    def get_paragraphs(self) -> list[DocumentElement]:
        """Get all paragraph elements."""
        return [el for el in self.elements if el.element_type == ElementType.PARAGRAPH]

    def get_tables(self) -> list[DocumentElement]:
        """Get all table elements."""
        return [el for el in self.elements if el.element_type == ElementType.TABLE]


class BaseParser(ABC):
    """Abstract base class for document parsers.

    Per Sprint 3: Parser abstraction that allows adding new file types without
    modifying existing parsers.
    """

    @property
    @abstractmethod
    def supported_mime_types(self) -> list[str]:
        """Return list of MIME types this parser can handle."""

    @property
    @abstractmethod
    def supported_extensions(self) -> list[str]:
        """Return list of file extensions this parser can handle."""

    @property
    @abstractmethod
    def parser_name(self) -> str:
        """Return the name of this parser."""

    @abstractmethod
    def can_parse(self, mime_type: str, filename: str) -> bool:
        """Determine if this parser can handle the given file.

        Args:
            mime_type: MIME type of the file
            filename: Filename (used for extension checking)

        Returns:
            True if this parser can handle the file
        """

    @abstractmethod
    def parse(self, file_bytes: bytes, filename: str) -> ParseResult:
        """Parse a document file.

        Args:
            file_bytes: Raw file bytes
            filename: Original filename

        Returns:
            ParseResult with extracted content and metadata

        Raises:
            ValueError: If the file cannot be parsed
            RuntimeError: If parsing fails
        """

    def _calculate_checksum(self, file_bytes: bytes) -> bytes:
        """Calculate SHA256 checksum of file bytes.

        Args:
            file_bytes: Raw file bytes

        Returns:
            SHA256 checksum as bytes
        """
        import hashlib

        return hashlib.sha256(file_bytes).digest()

    def _detect_language(self, text: str) -> Optional[str]:
        """Detect language of text content.

        Args:
            text: Text to analyze

        Returns:
            Language code or None
        """
        try:
            from langdetect import detect

            return detect(text)
        except Exception:
            return None


class ParserFactory:
    """Factory for creating appropriate parser instances.

    Per Sprint 3: Parser abstraction layer that allows adding new file types
    without modifying existing parsers.
    """

    _parsers: dict[str, type[BaseParser]] = {}

    @classmethod
    def register_parser(cls, parser_class: type[BaseParser]) -> None:
        """Register a parser class.

        Args:
            parser_class: Parser class to register
        """
        parser = parser_class()
        for mime_type in parser.supported_mime_types:
            cls._parsers[mime_type] = parser_class
        logger = cls._get_logger()
        logger.info(
            "parser_registered",
            parser_name=parser.parser_name,
            mime_types=parser.supported_mime_types,
        )

    @classmethod
    def get_parser(cls, mime_type: str, filename: str) -> BaseParser:
        """Get appropriate parser for given file.

        Args:
            mime_type: MIME type of the file
            filename: Original filename

        Returns:
            Parser instance

        Raises:
            ValueError: If no suitable parser is found
        """
        # Try MIME type first
        parser_class = cls._parsers.get(mime_type)
        if parser_class:
            return parser_class()

        # Try extension-based fallback
        _, ext = filename.rsplit(".", 1) if "." in filename else (filename, "")
        ext = ext.lower()

        for parser_cls in cls._parsers.values():
            parser = parser_cls()
            if ext in parser.supported_extensions:
                return parser

        raise ValueError(
            f"No parser found for MIME type '{mime_type}' or extension '{ext}'"
        )

    @classmethod
    def can_parse(cls, mime_type: str, filename: str) -> bool:
        """Check if any parser can handle the given file.

        Args:
            mime_type: MIME type of the file
            filename: Original filename

        Returns:
            True if a parser is available
        """
        try:
            cls.get_parser(mime_type, filename)
            return True
        except ValueError:
            return False

    @classmethod
    def get_supported_mime_types(cls) -> list[str]:
        """Get list of all supported MIME types.

        Returns:
            List of supported MIME types
        """
        return list(cls._parsers.keys())

    @classmethod
    def get_supported_extensions(cls) -> list[str]:
        """Get list of all supported file extensions.

        Returns:
            List of supported extensions
        """
        extensions = set()
        for parser_cls in cls._parsers.values():
            parser = parser_cls()
            extensions.update(parser.supported_extensions)
        return sorted(extensions)

    @classmethod
    def _get_logger(cls) -> Any:
        """Get logger instance."""
        from docintel_api.kernel.log import get_logger

        return get_logger(__name__)


def register_parser(parser_class: type[BaseParser]) -> type[BaseParser]:
    """Decorator for registering parser classes.

    Args:
        parser_class: Parser class to register

    Returns:
        The same parser class (for decorator chaining)
    """
    ParserFactory.register_parser(parser_class)
    return parser_class


__all__ = [
    "BaseParser",
    "DocumentElement",
    "DocumentMetadata",
    "ElementType",
    "ParseResult",
    "ParserFactory",
    "register_parser",
]