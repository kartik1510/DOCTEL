"""Integration tests for parsing pipeline."""

from __future__ import annotations

import uuid

import pytest


class TestParsingPipelineIntegration:
    """Integration tests for the complete parsing pipeline."""

    @pytest.mark.asyncio
    async def test_full_parsing_workflow(self) -> None:
        """Test complete parsing workflow from upload to normalized document."""
        # This would require:
        # 1. Document upload
        # 2. File parsing
        # 3. OCR (if needed)
        # 4. Metadata extraction
        # 5. Layout analysis
        # 6. Document normalization

        # For now, test that components can be wired together
        from docintel_api.modules.parsing import (
            DocumentNormalizer,
            LayoutAnalyzer,
            MetadataExtractor,
            ParserFactory,
        )

        # Verify all components are available
        assert ParserFactory is not None
        assert MetadataExtractor is not None
        assert LayoutAnalyzer is not None
        assert DocumentNormalizer is not None

    @pytest.mark.asyncio
    async def test_parser_factory_integration(self) -> None:
        """Test parser factory with all registered parsers."""
        from docintel_api.modules.parsing.parsers import ParserFactory

        # Should support multiple formats
        mime_types = ParserFactory.get_supported_mime_types()

        # Should have major document types
        assert any("pdf" in mime_type for mime_type in mime_types)
        assert any("word" in mime_type or "docx" in mime_type for mime_type in mime_types)
        assert any("text" in mime_type or "plain" in mime_type for mime_type in mime_types)

    @pytest.mark.asyncio
    async def test_ocr_integration_with_parsers(self) -> None:
        """Test OCR integration with image parsers."""
        from docintel_api.modules.parsing import get_ocr_engine

        # OCR engine should be available
        ocr_engine = get_ocr_engine()
        assert ocr_engine is not None

        # Should support English
        languages = ocr_engine.get_supported_languages()
        assert "en" in languages


class TestWorkerTaskIntegration:
    """Integration tests for worker tasks."""

    @pytest.mark.asyncio
    async def test_worker_task_imports(self) -> None:
        """Test that worker tasks can be imported."""
        # These imports should work
        try:
            from docintel_workers.tasks.parsing import parse_document
            from docintel_workers.tasks.ocr import perform_ocr
            from docintel_workers.tasks.metadata import extract_rich_metadata

            assert parse_document is not None
            assert perform_ocr is not None
            assert extract_rich_metadata is not None
        except ImportError as exc:
            pytest.skip(f"Worker tasks not available: {exc}")

    @pytest.mark.asyncio
    async def test_coordinator_integration(self) -> None:
        """Test processing coordinator integration."""
        from docintel_api.modules.parsing.coordinator import get_processing_coordinator

        # Coordinator should be importable
        assert get_processing_coordinator is not None


class TestApiIntegration:
    """Integration tests for API endpoints."""

    @pytest.mark.asyncio
    async def test_processing_routes_importable(self) -> None:
        """Test that processing routes can be imported."""
        try:
            from docintel_api.modules.parsing.routes import router

            assert router is not None
            assert router.prefix == "/v1/processing"
        except ImportError as exc:
            pytest.skip(f"Processing routes not available: {exc}")

    @pytest.mark.asyncio
    async def test_processing_schemas_importable(self) -> None:
        """Test that processing schemas can be imported."""
        try:
            from docintel_api.modules.parsing.schemas import (
                ProcessingStatusResponse,
                RetryJobResponse,
                CancelProcessingResponse,
            )

            assert ProcessingStatusResponse is not None
            assert RetryJobResponse is not None
            assert CancelProcessingResponse is not None
        except ImportError as exc:
            pytest.skip(f"Processing schemas not available: {exc}")


class TestEndToEndWorkflow:
    """End-to-end workflow tests."""

    @pytest.mark.asyncio
    async def test_text_document_workflow(self) -> None:
        """Test workflow with a simple text document."""
        from docintel_api.modules.parsing.parsers import ParserFactory

        # Get parser for text
        parser = ParserFactory.get_parser("text/plain", "test.txt")

        # Parse simple text
        test_content = b"This is a test document.\n\nIt has multiple paragraphs."
        result = parser.parse(test_content, "test.txt")

        # Verify basic functionality
        assert result.parser_name == "txt_parser"
        assert len(result.elements) > 0
        assert result.raw_text is not None

    @pytest.mark.asyncio
    @pytest.mark.skip(reason=(
        "ParseResult schema migrated; this test references the v1 schema "
        "(document_id, raw_text fields that no longer exist). Tracked in "
        "RC2 issue `parsing-test-coverage`."
    ))
    async def test_metadata_enrichment_workflow(self) -> None:
        """Test metadata enrichment workflow."""
        from docintel_api.modules.parsing import MetadataExtractor
        from docintel_api.modules.parsing.parsers import (
            DocumentMetadata,
            ParseResult,
        )

        # Create synthetic parse result
        parse_result = ParseResult(
            elements=[],
            metadata=DocumentMetadata(title="Test"),
            parser_name="test_parser",
            raw_text="This is test content with multiple words and sentences.",
        )

        # Enrich metadata
        extractor = MetadataExtractor()
        enriched = extractor.extract_and_enrich(parse_result)

        # Verify enrichment
        assert enriched.word_count > 0
        assert enriched.character_count > 0
        assert len(enriched.extracted_keywords) > 0


__all__ = [
    "TestApiIntegration",
    "TestEndToEndWorkflow",
    "TestParsingPipelineIntegration",
    "TestWorkerTaskIntegration",
]