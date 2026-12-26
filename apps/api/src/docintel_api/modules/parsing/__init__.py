"""Parsing module — Document parsing, OCR, layout analysis, and normalization.

Per Sprint 3: Transform uploaded files into normalized internal document representation.

Modules implemented:
- parsers     — Parser abstraction layer and file-type-specific parsers
- pdf_parser  — PDF document parser
- office_parsers — DOCX, PPTX, XLSX parsers
- text_parsers — TXT and Markdown parsers
- image_parsers — PNG, JPEG, TIFF parsers with OCR
- ocr         — OCR pipeline with PaddleOCR integration
- layout      — Layout analysis and structure preservation
- metadata    — Rich metadata extraction
- normalizer  — Document normalization to internal format
- coordinator — Processing pipeline orchestration
- routes      — Processing status and management APIs
- schemas     — Request/response schemas

The OCR sub-module's :mod:`paddleocr` / :mod:`paddle` imports are wrapped in
``try/except ImportError`` so that this package remains importable when
paddle is not installed. The exported names (OcrEngine, OcrResult,
get_ocr_engine) become harmless stubs in that case and the OCR-using
parsers (image, pdf) detect ``None`` at call time and degrade gracefully.
"""

from __future__ import annotations

from docintel_api.modules.parsing.coordinator import (
    ProcessingCoordinator,
    get_processing_coordinator,
)
from docintel_api.modules.parsing.image_parsers import JpegParser, PngParser, TiffParser
from docintel_api.modules.parsing.layout import (
    LayoutAnalysis,
    LayoutAnalyzer,
    get_layout_analyzer,
)
from docintel_api.modules.parsing.metadata import (
    EnrichedMetadata,
    MetadataExtractor,
    get_metadata_extractor,
)
from docintel_api.modules.parsing.normalizer import (
    DocumentNormalizer,
    NormalizationResult,
    NormalizedDocument,
    get_document_normalizer,
)

# OCR is optional — paddle may not be installed in lean environments.
# ``_OCR_IMPORT_ERROR`` is exposed for callers that want to log why OCR
# is unavailable (e.g. health-check endpoints, integration tests).
_OCR_IMPORT_ERROR: Exception | None = None
try:
    from docintel_api.modules.parsing.ocr import (  # noqa: E402
        OcrEngine,
        OcrResult,
        get_ocr_engine,
    )
except ImportError as _exc:  # pragma: no cover — paddle missing
    _OCR_IMPORT_ERROR = _exc
    OcrEngine = None  # type: ignore[assignment,misc]
    OcrResult = None  # type: ignore[assignment,misc]

    def get_ocr_engine() -> None:  # type: ignore[no-redef]
        """Stub factory — returns ``None`` when paddle is unavailable."""
        return None

from docintel_api.modules.parsing.office_parsers import DocxParser, PptxParser, XlsxParser
from docintel_api.modules.parsing.pdf_parser import PdfParser, PdfParserConfig
from docintel_api.modules.parsing.parsers import (
    BaseParser,
    DocumentElement,
    DocumentMetadata,
    ElementType,
    ParseResult,
    ParserFactory,
    register_parser,
)
from docintel_api.modules.parsing.routes import router as processing_router
from docintel_api.modules.parsing.text_parsers import MarkdownParser, TxtParser

__all__ = [
    "BaseParser",
    "DocumentElement",
    "DocumentMetadata",
    "ElementType",
    "ParseResult",
    "ParserFactory",
    "register_parser",
    "OcrEngine",
    "OcrResult",
    "get_ocr_engine",
    "PdfParser",
    "PdfParserConfig",
    "DocxParser",
    "PptxParser",
    "XlsxParser",
    "TxtParser",
    "MarkdownParser",
    "PngParser",
    "JpegParser",
    "TiffParser",
    "MetadataExtractor",
    "EnrichedMetadata",
    "get_metadata_extractor",
    "LayoutAnalysis",
    "LayoutAnalyzer",
    "get_layout_analyzer",
    "DocumentNormalizer",
    "NormalizedDocument",
    "NormalizationResult",
    "get_document_normalizer",
    "ProcessingCoordinator",
    "get_processing_coordinator",
    "processing_router",
    "_OCR_IMPORT_ERROR",
]