"""Test parsing module initialization and exports."""

from __future__ import annotations

import pytest


class TestParsingModuleExports:
    """Test that parsing module exports all expected components."""

    def test_ocr_module_exports(self) -> None:
        """Test OCR module exports."""
        from docintel_api.modules.parsing import OcrEngine, OcrResult

        assert OcrEngine is not None
        assert OcrResult is not None

    def test_parser_module_exports(self) -> None:
        """Test parser module exports."""
        from docintel_api.modules.parsing import (
            BaseParser,
            ParseResult,
            ParserFactory,
        )

        assert BaseParser is not None
        assert ParseResult is not None
        assert ParserFactory is not None

    def test_metadata_module_exports(self) -> None:
        """Test metadata module exports."""
        from docintel_api.modules.parsing import MetadataExtractor

        assert MetadataExtractor is not None

    def test_layout_module_exports(self) -> None:
        """Test layout module exports."""
        from docintel_api.modules.parsing import LayoutAnalyzer

        assert LayoutAnalyzer is not None

    def test_normalizer_module_exports(self) -> None:
        """Test normalizer module exports."""
        from docintel_api.modules.parsing import DocumentNormalizer

        assert DocumentNormalizer is not None

    def test_coordinator_module_exports(self) -> None:
        """Test coordinator module exports."""
        from docintel_api.modules.parsing import ProcessingCoordinator

        assert ProcessingCoordinator is not None

    def test_all_parsers_importable(self) -> None:
        """Test all parsers can be imported."""
        from docintel_api.modules.parsing.image_parsers import JpegParser, PngParser, TiffParser
        from docintel_api.modules.parsing.office_parsers import DocxParser, PptxParser, XlsxParser
        from docintel_api.modules.parsing.pdf_parser import PdfParser
        from docintel_api.modules.parsing.text_parsers import MarkdownParser, TxtParser

        assert PdfParser is not None
        assert DocxParser is not None
        assert PptxParser is not None
        assert XlsxParser is not None
        assert TxtParser is not None
        assert MarkdownParser is not None
        assert PngParser is not None
        assert JpegParser is not None
        assert TiffParser is not None


class TestParsingModuleIntegration:
    """Integration tests for parsing module."""

    def test_full_parsing_pipeline_available(self) -> None:
        """Test that full parsing pipeline components are available."""
        from docintel_api.modules.parsing import (
            DocumentNormalizer,
            LayoutAnalyzer,
            MetadataExtractor,
            ParserFactory,
        )

        # Factory should work
        assert ParserFactory is not None

        # All pipeline components should be importable
        assert MetadataExtractor is not None
        assert LayoutAnalyzer is not None
        assert DocumentNormalizer is not None

    def test_factory_functions(self) -> None:
        """Test that factory functions work."""
        from docintel_api.modules.parsing import (
            get_document_normalizer,
            get_layout_analyzer,
            get_metadata_extractor,
            get_ocr_engine,
        )

        # Factory functions should work
        ocr_engine = get_ocr_engine()
        assert ocr_engine is not None

        metadata_extractor = get_metadata_extractor()
        assert metadata_extractor is not None

        layout_analyzer = get_layout_analyzer()
        assert layout_analyzer is not None

        normalizer = get_document_normalizer()
        assert normalizer is not None

    def test_supported_formats_consistent(self) -> None:
        """Test that supported formats are consistent across parsers."""
        from docintel_api.modules.parsing.parsers import ParserFactory

        mime_types = ParserFactory.get_supported_mime_types()
        extensions = ParserFactory.get_supported_extensions()

        # Should have non-empty lists
        assert len(mime_types) > 0
        assert len(extensions) > 0

        # Major formats should be present
        assert any("pdf" in mime_type for mime_type in mime_types)
        assert "pdf" in extensions

        assert any("text" in mime_type or "plain" in mime_type for mime_type in mime_types)
        assert "txt" in extensions


__all__ = ["TestParsingModuleExports", "TestParsingModuleIntegration"]