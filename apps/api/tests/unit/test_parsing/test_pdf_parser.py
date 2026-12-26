"""Test PDF parser functionality."""

from __future__ import annotations

import io

import pytest

from docintel_api.modules.parsing.pdf_parser import PdfParser, PdfParserConfig
from docintel_api.modules.parsing.parsers import ElementType


@pytest.fixture
def pdf_parser() -> PdfParser:
    """Create PDF parser instance."""
    return PdfParser()


@pytest.fixture
def sample_pdf_bytes() -> bytes:
    """Create sample PDF bytes for testing."""
    try:
        from reportlab.pdfgen import canvas
        from reportlab.lib.pagesizes import letter

        buffer = io.BytesIO()
        p = canvas.Canvas(buffer, pagesize=letter)

        # Add some text
        p.drawString(100, 750, "Test Document Title")
        p.drawString(100, 730, "Author: Test Author")
        p.drawString(100, 700, "This is a test paragraph.")

        # Add a second page
        p.showPage()
        p.drawString(100, 750, "Second Page")
        p.drawString(100, 730, "More content here.")

        p.save()

        return buffer.getvalue()
    except ImportError:
        # If reportlab is not available, return minimal PDF
        return b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj 2 0 obj<</Type/Pages/Count 1/Kids[3 0 R]>>endobj 3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<<>>>>endobj\nxref\n0 4\n0000000000 65535 f\n0000000009 00000 n\n0000000058 00000 n\n0000000115 00000 n\ntrailer<</Size 4/Root 1 0 R>>\nstartxref\n179\n%%EOF"


class TestPdfParser:
    """Test PDF parser functionality."""

    def test_supported_mime_types(self, pdf_parser: PdfParser) -> None:
        """Test parser reports correct MIME types."""
        assert "application/pdf" in pdf_parser.supported_mime_types

    def test_supported_extensions(self, pdf_parser: PdfParser) -> None:
        """Test parser reports correct file extensions."""
        assert "pdf" in pdf_parser.supported_extensions

    def test_parser_name(self, pdf_parser: PdfParser) -> None:
        """Test parser name is correct."""
        assert pdf_parser.parser_name == "pdf_parser"

    def test_can_parse_pdf_mime_type(self, pdf_parser: PdfParser) -> None:
        """Test parser can handle PDF MIME type."""
        assert pdf_parser.can_parse("application/pdf", "test.pdf")

    def test_can_parse_pdf_extension(self, pdf_parser: PdfParser) -> None:
        """Test parser can handle PDF file extension."""
        assert pdf_parser.can_parse("application/octet-stream", "test.pdf")

    def test_cannot_parse_other_types(self, pdf_parser: PdfParser) -> None:
        """Test parser rejects non-PDF files."""
        assert not pdf_parser.can_parse("text/plain", "test.txt")
        assert not pdf_parser.can_parse("image/jpeg", "test.jpg")

    @pytest.mark.asyncio
    async def test_parse_pdf_document(self, pdf_parser: PdfParser, sample_pdf_bytes: bytes) -> None:
        """Test parsing a PDF document."""
        result = pdf_parser.parse(sample_pdf_bytes, "test.pdf")

        assert result.parser_name == "pdf_parser"
        assert result.metadata is not None
        assert result.metadata.mime_type == "application/pdf"
        assert result.metadata.file_size == len(sample_pdf_bytes)
        assert len(result.elements) > 0
        assert result.raw_text is not None

    @pytest.mark.asyncio
    async def test_pdf_metadata_extraction(self, pdf_parser: PdfParser, sample_pdf_bytes: bytes) -> None:
        """Test metadata extraction from PDF."""
        result = pdf_parser.parse(sample_pdf_bytes, "test.pdf")

        assert result.metadata.title is not None
        assert result.metadata.file_size is not None
        assert result.metadata.checksum_sha256 is not None
        assert result.page_count is not None and result.page_count > 0

    @pytest.mark.asyncio
    async def test_pdf_element_extraction(self, pdf_parser: PdfParser, sample_pdf_bytes: bytes) -> None:
        """Test element extraction from PDF."""
        result = pdf_parser.parse(sample_pdf_bytes, "test.pdf")

        # Check that we have elements
        assert len(result.elements) > 0

        # Check that elements have required fields
        for element in result.elements:
            assert element.element_type in ElementType
            assert element.content is not None
            assert 0 <= element.confidence <= 1

    def test_pdf_parser_config_defaults(self) -> None:
        """Test PDF parser configuration defaults."""
        config = PdfParserConfig()
        assert config.extract_images is True
        assert config.extract_tables is True
        assert config.ocr_threshold == 0.1
        assert config.preserve_layout is True
        assert config.extract_metadata is True

    def test_pdf_parser_config_custom(self) -> None:
        """Test PDF parser with custom configuration."""
        config = PdfParserConfig(
            extract_images=False,
            extract_tables=False,
            ocr_threshold=0.2,
        )
        parser = PdfParser(config)

        assert parser.config.extract_images is False
        assert parser.config.extract_tables is False
        assert parser.config.ocr_threshold == 0.2

    @pytest.mark.asyncio
    async def test_pdf_ocr_required_detection(self, pdf_parser: PdfParser) -> None:
        """Test OCR required detection."""
        # Test with empty text (should require OCR)
        assert pdf_parser._ocr_engine.is_ocr_required("", threshold=0.1) is True

        # Test with minimal text (should require OCR)
        assert pdf_parser._ocr_engine.is_ocr_required("  ", threshold=0.1) is True

        # Test with sufficient text (should not require OCR)
        sufficient_text = "This is a test paragraph with enough content to avoid OCR processing."
        assert pdf_parser._ocr_engine.is_ocr_required(sufficient_text, threshold=0.1) is False

    @pytest.mark.asyncio
    async def test_pdf_checksum_calculation(self, pdf_parser: PdfParser) -> None:
        """Test checksum calculation."""
        test_bytes = b"test content"
        checksum = pdf_parser._calculate_checksum(test_bytes)

        assert checksum is not None
        assert len(checksum) == 32  # SHA256 produces 32 bytes

    def test_invalid_pdf_handling(self, pdf_parser: PdfParser) -> None:
        """Test handling of invalid PDF files."""
        invalid_pdf = b"This is not a PDF file"

        with pytest.raises(RuntimeError):
            pdf_parser.parse(invalid_pdf, "invalid.pdf")


class TestPdfParserIntegration:
    """Integration tests for PDF parser."""

    @pytest.mark.asyncio
    async def test_full_pdf_pipeline(self, pdf_parser: PdfParser, sample_pdf_bytes: bytes) -> None:
        """Test complete PDF parsing pipeline."""
        result = pdf_parser.parse(sample_pdf_bytes, "test.pdf")

        # Verify all components
        assert result.parser_name == "pdf_parser"
        assert result.metadata is not None
        assert result.metadata.page_count is not None
        assert result.metadata.file_size == len(sample_pdf_bytes)
        assert result.metadata.checksum_sha256 is not None

        # Verify elements
        assert len(result.elements) > 0
        assert result.raw_text is not None
        assert len(result.raw_text) > 0

        # Verify no critical warnings
        # (OCR warnings are acceptable for scanned documents)
        critical_warnings = [
            w for w in result.warnings
            if "critical" in w.lower() or "failed" in w.lower()
        ]
        assert len(critical_warnings) == 0

    @pytest.mark.asyncio
    async def test_pdf_language_detection(self, pdf_parser: PdfParser, sample_pdf_bytes: bytes) -> None:
        """Test language detection from PDF content."""
        result = pdf_parser.parse(sample_pdf_bytes, "test.pdf")

        # Language detection may or may not succeed depending on content
        # This test mainly ensures it doesn't crash
        assert result.metadata is not None

    @pytest.mark.asyncio
    async def test_pdf_quality_metrics(self, pdf_parser: PdfParser, sample_pdf_bytes: bytes) -> None:
        """Test that PDF parsing produces quality metrics."""
        result = pdf_parser.parse(sample_pdf_bytes, "test.pdf")

        # Parse time should be recorded
        assert result.parse_time_ms is not None
        assert result.parse_time_ms >= 0

        # OCR status should be tracked
        assert isinstance(result.ocr_required, bool)
        assert isinstance(result.ocr_performed, bool)


__all__ = ["TestPdfParser", "TestPdfParserIntegration"]