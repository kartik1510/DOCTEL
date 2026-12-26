"""PDF parser — Production-quality PDF parsing with layout analysis.

Per Sprint 3: PDF parser with layout analysis, text extraction, and metadata extraction.
Uses pdfplumber for native digital PDFs, integrates with OCR for scanned documents.
"""

from __future__ import annotations

import io
import time
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import pdfplumber

from docintel_api.kernel.log import get_logger
from docintel_api.modules.parsing.ocr import OcrEngine, get_ocr_engine
from docintel_api.modules.parsing.parsers import (
    BaseParser,
    DocumentElement,
    DocumentMetadata,
    ElementType,
    ParseResult,
    register_parser,
)

logger = get_logger(__name__)


@dataclass
class PdfParserConfig:
    """Configuration for PDF parsing."""

    extract_images: bool = True
    extract_tables: bool = True
    ocr_threshold: float = 0.1  # Minimum text ratio to avoid OCR
    preserve_layout: bool = True
    extract_metadata: bool = True


@register_parser
class PdfParser(BaseParser):
    """Production-quality PDF parser with layout analysis.

    Uses pdfplumber for native digital PDFs and integrates with OCR for
    scanned documents. Extracts headings, paragraphs, tables, images,
    and preserves document structure.

    The OCR engine is **lazy**: the parser constructs without touching
    paddle, and pages that need OCR fall back to a warning + text-only
    result when paddle is unavailable on the host.
    """

    def __init__(self, config: PdfParserConfig | None = None) -> None:
        """Initialize PDF parser without touching paddle.

        Args:
            config: Optional parser configuration
        """
        self.config = config or PdfParserConfig()
        # Lazily resolved on first use — see ``_get_ocr_engine``.
        self._ocr_engine: OcrEngine | None = None

    def _get_ocr_engine(self) -> OcrEngine | None:
        """Return the OCR engine, or ``None`` when OCR is disabled/unavailable."""
        if self._ocr_engine is None:
            self._ocr_engine = get_ocr_engine()
        return self._ocr_engine

    @property
    def supported_mime_types(self) -> list[str]:
        """Return supported MIME types."""
        return [
            "application/pdf",
        ]

    @property
    def supported_extensions(self) -> list[str]:
        """Return supported file extensions."""
        return ["pdf"]

    @property
    def parser_name(self) -> str:
        """Return parser name."""
        return "pdf_parser"

    def can_parse(self, mime_type: str, filename: str) -> bool:
        """Check if this parser can handle the file.

        Args:
            mime_type: MIME type of the file
            filename: Original filename

        Returns:
            True if this parser can handle the file
        """
        if mime_type in self.supported_mime_types:
            return True
        _, ext = filename.rsplit(".", 1) if "." in filename else (filename, "")
        return ext.lower() in self.supported_extensions

    def parse(self, file_bytes: bytes, filename: str) -> ParseResult:
        """Parse a PDF document.

        Args:
            file_bytes: Raw PDF file bytes
            filename: Original filename

        Returns:
            ParseResult with extracted content and metadata
        """
        start_time = time.time()
        elements: list[DocumentElement] = []
        warnings: list[str] = []

        try:
            pdf_file = io.BytesIO(file_bytes)

            # Resolve OCR engine lazily. ``None`` means "OCR unavailable
            # on this host" — we still parse the PDF with pdfplumber, just
            # without the OCR fallback for scanned pages.
            ocr_engine = self._get_ocr_engine()
            ocr_engine_available = ocr_engine is not None and ocr_engine.is_available()
            if not ocr_engine_available:
                logger.info(
                    "pdf_ocr_engine_unavailable",
                    filename=filename,
                    note=(
                        "paddlepaddle/paddleocr not installed or disabled; "
                        "scanned-PDF pages will be skipped."
                    ),
                )

            with pdfplumber.open(pdf_file) as pdf:
                # Extract metadata
                metadata = self._extract_metadata(pdf, filename, file_bytes)

                # Process each page
                ocr_required = False
                ocr_performed = False

                for page_num, page in enumerate(pdf.pages, start=1):
                    try:
                        # Extract text and check if OCR is needed
                        text = page.extract_text() or ""
                        ocr_needed_for_page = ocr_engine.is_ocr_required(
                            text, self.config.ocr_threshold
                        ) if ocr_engine is not None else not text.strip()

                        if ocr_needed_for_page:
                            ocr_required = True
                            logger.info(
                                "pdf_ocr_required",
                                page=page_num,
                                text_length=len(text),
                                engine_available=ocr_engine_available,
                            )

                        # Extract elements from page
                        page_elements = self._extract_page_elements(
                            page, page_num, ocr_needed_for_page and ocr_engine_available
                        )

                        if ocr_needed_for_page and ocr_engine_available:
                            # Perform OCR on page
                            try:
                                # Convert page to image for OCR
                                page_image = page.to_image()
                                img_bytes = io.BytesIO()
                                page_image.save(img_bytes, format="PNG")
                                img_bytes.seek(0)

                                ocr_result = ocr_engine.process_pdf_page(
                                    img_bytes.read(), page_num, metadata.language
                                )

                                if ocr_result.text.strip():
                                    # Add OCR text as paragraph
                                    ocr_element = DocumentElement(
                                        element_type=ElementType.PARAGRAPH,
                                        content=ocr_result.text,
                                        page_number=page_num,
                                        confidence=ocr_result.confidence,
                                        metadata={"source": "ocr", "engine": "paddleocr"},
                                    )
                                    page_elements.append(ocr_element)
                                    ocr_performed = True
                                    metadata.language = ocr_result.language
                            except Exception as exc:
                                warning = f"OCR failed for page {page_num}: {exc}"
                                warnings.append(warning)
                                logger.warning("pdf_ocr_failed", page=page_num, error=str(exc))
                        elif ocr_needed_for_page and not ocr_engine_available:
                            # Page would normally need OCR but the engine
                            # isn't available — surface as a single warning
                            # for the whole document rather than per-page.
                            pass

                        elements.extend(page_elements)

                    except Exception as exc:
                        warning = f"Failed to process page {page_num}: {exc}"
                        warnings.append(warning)
                        logger.warning("pdf_page_failed", page=page_num, error=str(exc))

            if not ocr_engine_available:
                warnings.append(
                    "OCR engine unavailable on this host — pages with no "
                    "extractable text were returned without OCR."
                )

            # Preserve page boundaries regardless of whether OCR is installed.
            # Chunking and citations rely on these markers for page attribution.
            for i in range(2, len(pdf.pages) + 1):
                elements.append(
                    DocumentElement(
                        element_type=ElementType.PAGE_BREAK,
                        content="",
                        page_number=i,
                    )
                )

            parse_time_ms = int((time.time() - start_time) * 1000)

            # Extract raw text
            raw_text = "\n".join(el.content for el in elements if el.content)

            logger.info(
                "pdf_parsed",
                filename=filename,
                pages=metadata.page_count,
                elements=len(elements),
                parse_time_ms=parse_time_ms,
                ocr_required=ocr_required,
                ocr_performed=ocr_performed,
            )

            return ParseResult(
                elements=elements,
                metadata=metadata,
                parser_name=self.parser_name,
                parse_time_ms=parse_time_ms,
                ocr_required=ocr_required,
                ocr_performed=ocr_performed,
                warnings=warnings,
                raw_text=raw_text,
            )

        except Exception as exc:
            logger.error("pdf_parse_failed", filename=filename, error=str(exc))
            raise RuntimeError(f"Failed to parse PDF: {exc}") from exc

    def _extract_metadata(
        self, pdf: pdfplumber.PDF, filename: str, file_bytes: bytes
    ) -> DocumentMetadata:
        """Extract metadata from PDF.

        Args:
            pdf: PDF document object
            filename: Original filename
            file_bytes: Raw file bytes

        Returns:
            DocumentMetadata with extracted information
        """
        metadata = DocumentMetadata()

        if not self.config.extract_metadata:
            return metadata

        # Basic metadata from PDF info
        pdf_info = pdf.metadata or {}

        # The PDF /Title field is famously unreliable: many real-world PDFs
        # (Word, ReportLab, scanned-then-OCRed) ship with placeholder values
        # like "untitled", "Microsoft Word - Document", a single character,
        # or the filename itself. We treat any of those as "missing" and
        # fall back to the filename so the user can still identify the
        # document in search results and citations.
        raw_title = (pdf_info.get("Title") or "").strip()
        if not _is_garbage_title(raw_title):
            metadata.title = raw_title
        else:
            metadata.title = filename
        metadata.author = pdf_info.get("Author")
        metadata.mime_type = "application/pdf"
        metadata.file_size = len(file_bytes)
        metadata.checksum_sha256 = self._calculate_checksum(file_bytes)
        metadata.page_count = len(pdf.pages)

        # Parse dates
        if pdf_info.get("CreationDate"):
            try:
                # PDF dates are in format: D:YYYYMMDDHHmmSS
                creation_date_str = pdf_info["CreationDate"]
                if creation_date_str.startswith("D:"):
                    creation_date_str = creation_date_str[2:]
                if len(creation_date_str) >= 14:
                    metadata.creation_date = datetime.strptime(
                        creation_date_str[:14], "%Y%m%d%H%M%S"
                    )
            except Exception:
                pass

        if pdf_info.get("ModDate"):
            try:
                mod_date_str = pdf_info["ModDate"]
                if mod_date_str.startswith("D:"):
                    mod_date_str = mod_date_str[2:]
                if len(mod_date_str) >= 14:
                    metadata.modification_date = datetime.strptime(
                        mod_date_str[:14], "%Y%m%d%H%M%S"
                    )
            except Exception:
                pass

        # Extract keywords
        keywords = pdf_info.get("Keywords")
        if keywords:
            metadata.keywords = [k.strip() for k in keywords.split(",") if k.strip()]

        return metadata

    def _extract_page_elements(
        self, page: pdfplumber.Page, page_num: int, ocr_needed: bool
    ) -> list[DocumentElement]:
        """Extract structural elements from a PDF page.

        Args:
            page: PDF page object
            page_num: Page number (1-indexed)
            ocr_needed: Whether OCR is needed for this page

        Returns:
            List of document elements
        """
        elements: list[DocumentElement] = []

        if ocr_needed:
            # Skip native extraction if OCR is needed
            return elements

        # Extract text
        text = page.extract_text() or ""
        if text.strip():
            # Simple heuristic: split by double newlines for paragraphs
            paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
            for para in paragraphs:
                elements.append(
                    DocumentElement(
                        element_type=ElementType.PARAGRAPH,
                        content=para,
                        page_number=page_num,
                    )
                )

        # Extract tables
        if self.config.extract_tables:
            try:
                tables = page.extract_tables()
                if tables:
                    for table in tables:
                        table_element = self._extract_table(table, page_num)
                        if table_element:
                            elements.append(table_element)
            except Exception as exc:
                logger.warning("pdf_table_extraction_failed", page=page_num, error=str(exc))

        # Extract images
        if self.config.extract_images:
            try:
                images = page.images
                if images:
                    for img in images:
                        image_element = self._extract_image(img, page_num)
                        if image_element:
                            elements.append(image_element)
            except Exception as exc:
                logger.warning("pdf_image_extraction_failed", page=page_num, error=str(exc))

        return elements

    def _extract_table(
        self, table_data: list[list[Any]], page_num: int
    ) -> DocumentElement | None:
        """Extract table element from PDF table data.

        Args:
            table_data: Raw table data from pdfplumber
            page_num: Page number

        Returns:
            DocumentElement representing the table
        """
        if not table_data or not any(row for row in table_data):
            return None

        # Convert table to structured format
        rows = []
        for row in table_data:
            if row:
                cells = [str(cell) if cell is not None else "" for cell in row]
                rows.append(cells)

        if not rows:
            return None

        # Create table representation
        table_text = "\n".join(
            " | ".join(cell for cell in row) for row in rows
        )

        return DocumentElement(
            element_type=ElementType.TABLE,
            content=table_text,
            page_number=page_num,
            metadata={
                "rows": len(rows),
                "columns": len(rows[0]) if rows else 0,
                "data": rows,
            },
        )

    def _extract_image(self, image_data: dict[str, Any], page_num: int) -> DocumentElement | None:
        """Extract image element from PDF image data.

        Args:
            image_data: Image data from pdfplumber
            page_num: Page number

        Returns:
            DocumentElement representing the image
        """
        if not image_data:
            return None

        bbox = image_data.get("bbox")
        if bbox:
            x0, top, x1, bottom = bbox
            bbox_dict = {
                "x": float(x0),
                "y": float(top),
                "width": float(x1 - x0),
                "height": float(bottom - top),
            }
        else:
            bbox_dict = None

        return DocumentElement(
            element_type=ElementType.IMAGE,
            content=f"[Image: {image_data.get('width', 0)}x{image_data.get('height', 0)}]",
            page_number=page_num,
            bbox=bbox_dict,
            metadata={
                "width": image_data.get("width"),
                "height": image_data.get("height"),
            },
        )


__all__ = ["PdfParser", "PdfParserConfig"]
def _is_garbage_title(raw: str) -> bool:
    """Treat obviously junk PDF /Title values as missing."""
    if not raw:
        return True
    if len(raw) < 3:
        return True
    lowered = raw.strip().lower()
    if lowered in {"untitled", "untitled document", "document", "doc", "new doc",
                   "new document", "title", "no title", "n/a", "none", "null",
                   "scan", "scanned", "scan001", "image"}:
        return True
    # Office placeholder pattern: "Microsoft Word - foo.docx"
    if re.match(r"^microsoft (word|excel|powerpoint) - .+\.(docx|xlsx|pptx)$", lowered):
        return True
    if re.match(r"^untitled(\s*\d+)?$", lowered):
        return True
    return False
