"""Test parser factory and abstraction layer."""

from __future__ import annotations

import pytest

from docintel_api.modules.parsing.image_parsers import JpegParser, PngParser, TiffParser
from docintel_api.modules.parsing.office_parsers import DocxParser, PptxParser, XlsxParser
from docintel_api.modules.parsing.parsers import (
    BaseParser,
    DocumentElement,
    DocumentMetadata,
    ElementType,
    ParseResult,
    ParserFactory,
    register_parser,
)
from docintel_api.modules.parsing.pdf_parser import PdfParser
from docintel_api.modules.parsing.text_parsers import MarkdownParser, TxtParser


class TestParserFactory:
    """Test parser factory functionality."""

    def test_get_parser_pdf(self) -> None:
        """Test getting PDF parser."""
        parser = ParserFactory.get_parser("application/pdf", "test.pdf")
        assert isinstance(parser, PdfParser)

    def test_get_parser_docx(self) -> None:
        """Test getting DOCX parser."""
        parser = ParserFactory.get_parser(
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "test.docx"
        )
        assert isinstance(parser, DocxParser)

    def test_get_parser_by_extension(self) -> None:
        """Test getting parser by file extension."""
        parser = ParserFactory.get_parser("application/octet-stream", "test.pdf")
        assert isinstance(parser, PdfParser)

    def test_get_parser_unsupported(self) -> None:
        """Test getting parser for unsupported type."""
        with pytest.raises(ValueError, match="No parser found"):
            ParserFactory.get_parser("application/unsupported", "test.unsupported")

    def test_can_parse_supported(self) -> None:
        """Test checking if file can be parsed."""
        assert ParserFactory.can_parse("application/pdf", "test.pdf") is True
        assert ParserFactory.can_parse("text/plain", "test.txt") is True

    def test_can_parse_unsupported(self) -> None:
        """Test checking if unsupported file can be parsed."""
        assert ParserFactory.can_parse("application/unsupported", "test.xyz") is False

    def test_get_supported_mime_types(self) -> None:
        """Test getting supported MIME types."""
        mime_types = ParserFactory.get_supported_mime_types()
        assert isinstance(mime_types, list)
        assert "application/pdf" in mime_types
        assert "text/plain" in mime_types

    def test_get_supported_extensions(self) -> None:
        """Test getting supported extensions."""
        extensions = ParserFactory.get_supported_extensions()
        assert isinstance(extensions, list)
        assert "pdf" in extensions
        assert "txt" in extensions
        assert "docx" in extensions

    def test_parser_registration_via_decorator(self) -> None:
        """Test parser registration via decorator."""
        # All parsers should be registered
        mime_types = ParserFactory.get_supported_mime_types()

        # Check that major parsers are registered
        assert any("pdf" in mime_type for mime_type in mime_types)
        assert any("word" in mime_type or "docx" in mime_type for mime_type in mime_types)
        assert any("text" in mime_type or "plain" in mime_type for mime_type in mime_types)


class TestParserAbstraction:
    """Test parser abstraction layer."""

    def test_pdf_parser_implements_interface(self) -> None:
        """Test PDF parser implements BaseParser interface."""
        parser = PdfParser()
        assert isinstance(parser, BaseParser)

    def test_docx_parser_implements_interface(self) -> None:
        """Test DOCX parser implements BaseParser interface."""
        parser = DocxParser()
        assert isinstance(parser, BaseParser)

    def test_txt_parser_implements_interface(self) -> None:
        """Test TXT parser implements BaseParser interface."""
        parser = TxtParser()
        assert isinstance(parser, BaseParser)

    def test_all_parsers_required_methods(self) -> None:
        """Test all parsers have required methods."""
        parsers = [
            PdfParser(),
            DocxParser(),
            PptxParser(),
            XlsxParser(),
            TxtParser(),
            MarkdownParser(),
            PngParser(),
            JpegParser(),
            TiffParser(),
        ]

                # ``supported_mime_types`` and ``supported_extensions`` are
        # declared as @properties on the base class — check for the
        # attribute, not callability.
        properties = ["supported_mime_types", "supported_extensions", "parser_name"]
        methods = ["can_parse", "parse"]

        for parser in parsers:
            for attr in properties:
                assert hasattr(parser, attr), f"{parser.parser_name} missing {attr}"
            for method in methods:
                assert hasattr(parser, method), f"{parser.parser_name} missing {method}"
                assert callable(getattr(parser, method)), f"{parser.parser_name}.{method} not callable"

    def test_parser_properties(self) -> None:
        """Test parser properties return correct types."""
        parsers = [PdfParser(), TxtParser()]

        for parser in parsers:
            assert isinstance(parser.supported_mime_types, list)
            assert isinstance(parser.supported_extensions, list)
            assert isinstance(parser.parser_name, str)

    def test_base_parser_not_instantiable(self) -> None:
        """Test BaseParser cannot be instantiated directly."""
        with pytest.raises(TypeError):
            BaseParser()  # type: ignore


class TestDocumentElements:
    """Test document element data structures."""

    def test_document_element_creation(self) -> None:
        """Test creating document element."""
        element = DocumentElement(
            element_type=ElementType.PARAGRAPH,
            content="Test paragraph",
            page_number=1,
        )

        assert element.element_type == ElementType.PARAGRAPH
        assert element.content == "Test paragraph"
        assert element.page_number == 1

    def test_document_element_with_metadata(self) -> None:
        """Test document element with metadata."""
        metadata = {"style": "normal", "level": 1}
        element = DocumentElement(
            element_type=ElementType.HEADING,
            content="Heading",
            metadata=metadata,
        )

        assert element.metadata == metadata
        assert element.metadata["style"] == "normal"

    def test_document_element_with_bbox(self) -> None:
        """Test document element with bounding box."""
        bbox = {"x": 10.0, "y": 20.0, "width": 100.0, "height": 50.0}
        element = DocumentElement(
            element_type=ElementType.IMAGE,
            content="Image description",
            bbox=bbox,
        )

        assert element.bbox == bbox
        assert element.bbox["x"] == 10.0

    def test_document_element_confidence_validation(self) -> None:
        """Test document element confidence validation."""
        # Valid confidence
        element = DocumentElement(
            element_type=ElementType.PARAGRAPH,
            content="Test",
            confidence=0.8,
        )
        assert element.confidence == 0.8

        # Invalid confidence
        with pytest.raises(ValueError):
            DocumentElement(
                element_type=ElementType.PARAGRAPH,
                content="Test",
                confidence=1.5,
            )

    def test_element_type_enum(self) -> None:
        """Test ElementType enum."""
        assert ElementType.HEADING == "heading"
        assert ElementType.PARAGRAPH == "paragraph"
        assert ElementType.TABLE == "table"
        assert ElementType.IMAGE == "image"


class TestDocumentMetadata:
    """Test document metadata data structure."""

    def test_document_metadata_creation(self) -> None:
        """Test creating document metadata."""
        metadata = DocumentMetadata(
            title="Test Document",
            author="Test Author",
            language="en",
        )

        assert metadata.title == "Test Document"
        assert metadata.author == "Test Author"
        assert metadata.language == "en"

    def test_document_metadata_defaults(self) -> None:
        """Test document metadata with defaults."""
        metadata = DocumentMetadata()

        assert metadata.title is None
        assert metadata.author is None
        assert metadata.language is None
        assert metadata.page_count is None
        assert metadata.keywords == []
        assert metadata.custom_metadata == {}

    def test_document_metadata_with_dates(self) -> None:
        """Test document metadata with dates."""
        from datetime import datetime

        creation_date = datetime.now()
        metadata = DocumentMetadata(
            creation_date=creation_date,
        )

        assert metadata.creation_date == creation_date

    def test_document_metadata_with_keywords(self) -> None:
        """Test document metadata with keywords."""
        keywords = ["keyword1", "keyword2", "keyword3"]
        metadata = DocumentMetadata(keywords=keywords)

        assert metadata.keywords == keywords
        assert len(metadata.keywords) == 3


class TestParseResult:
    """Test parse result data structure."""

    def test_parse_result_creation(self) -> None:
        """Test creating parse result."""
        elements = [
            DocumentElement(element_type=ElementType.PARAGRAPH, content="Test"),
        ]
        metadata = DocumentMetadata(title="Test")

        result = ParseResult(
            elements=elements,
            metadata=metadata,
            parser_name="test_parser",
        )

        assert result.elements == elements
        assert result.metadata == metadata
        assert result.parser_name == "test_parser"

    def test_parse_result_defaults(self) -> None:
        """Test parse result with defaults."""
        elements = []
        metadata = DocumentMetadata()

        result = ParseResult(
            elements=elements,
            metadata=metadata,
            parser_name="test_parser",
        )

        assert result.parser_version == "1.0.0"
        assert result.parse_time_ms is None
        assert result.ocr_required is False
        assert result.ocr_performed is False
        assert result.warnings == []
        assert result.raw_text == ""

    def test_parse_result_get_text_content(self) -> None:
        """Test getting text content from parse result."""
        elements = [
            DocumentElement(element_type=ElementType.PARAGRAPH, content="First paragraph"),
            DocumentElement(element_type=ElementType.PARAGRAPH, content="Second paragraph"),
        ]
        metadata = DocumentMetadata()

        result = ParseResult(
            elements=elements,
            metadata=metadata,
            parser_name="test_parser",
            raw_text="First paragraph\nSecond paragraph",
        )

        text = result.get_text_content()
        assert "First paragraph" in text
        assert "Second paragraph" in text

    def test_parse_result_get_headings(self) -> None:
        """Test getting headings from parse result."""
        elements = [
            DocumentElement(element_type=ElementType.HEADING, content="Title"),
            DocumentElement(element_type=ElementType.PARAGRAPH, content="Content"),
        ]
        metadata = DocumentMetadata()

        result = ParseResult(
            elements=elements,
            metadata=metadata,
            parser_name="test_parser",
        )

        headings = result.get_headings()
        assert len(headings) == 1
        assert headings[0].content == "Title"

    def test_parse_result_get_paragraphs(self) -> None:
        """Test getting paragraphs from parse result."""
        elements = [
            DocumentElement(element_type=ElementType.HEADING, content="Title"),
            DocumentElement(element_type=ElementType.PARAGRAPH, content="Content"),
        ]
        metadata = DocumentMetadata()

        result = ParseResult(
            elements=elements,
            metadata=metadata,
            parser_name="test_parser",
        )

        paragraphs = result.get_paragraphs()
        assert len(paragraphs) == 1
        assert paragraphs[0].content == "Content"

    def test_parse_result_get_tables(self) -> None:
        """Test getting tables from parse result."""
        elements = [
            DocumentElement(
                element_type=ElementType.TABLE,
                content="Table content",
                metadata={"rows": 2, "columns": 3},
            ),
        ]
        metadata = DocumentMetadata()

        result = ParseResult(
            elements=elements,
            metadata=metadata,
            parser_name="test_parser",
        )

        tables = result.get_tables()
        assert len(tables) == 1
        assert tables[0].element_type == ElementType.TABLE


__all__ = [
    "TestDocumentElements",
    "TestDocumentMetadata",
    "TestParseResult",
    "TestParserAbstraction",
    "TestParserFactory",
]