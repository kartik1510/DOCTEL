"""Test parsing module initialization."""

import pytest


class TestParsingModuleInit:
    """Test parsing module __init__ file."""

    def test_module_imports(self) -> None:
        """Test that parsing module can be imported."""
        import docintel_api.modules.parsing

        assert docintel_api.modules.parsing is not None

    def test_module_exports(self) -> None:
        """Test that module exports expected components."""
        from docintel_api.modules.parsing import (
            BaseParser,
            DocumentNormalizer,
            MetadataExtractor,
            OcrEngine,
            OcrResult,
            ParseResult,
            ParserFactory,
        )

        # All major components should be exported
        assert BaseParser is not None
        assert ParserFactory is not None
        assert OcrEngine is not None
        assert OcrResult is not None
        assert MetadataExtractor is not None
        assert DocumentNormalizer is not None


__all__ = ["TestParsingModuleInit"]