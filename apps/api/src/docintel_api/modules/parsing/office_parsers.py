"""Office document parsers — DOCX, PPTX, XLSX parsers with layout analysis.

Per Sprint 3: Production-quality parsers for Office documents with proper content
extraction, metadata extraction, and structure preservation.
"""

from __future__ import annotations

import io
import time
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional

from docx import Document as DocxDocument
from docx.opc.exceptions import PackageNotFoundError
from openpyxl import Workbook, load_workbook
from openpyxl.utils import get_column_letter
from pptx import Presentation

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
class DocxParser(BaseParser):
    """Microsoft Word (.docx) document parser.

    Extracts headings, paragraphs, lists, tables, images, and metadata.
    Preserves document structure for later chunking.
    """

    @property
    def supported_mime_types(self) -> list[str]:
        """Return supported MIME types."""
        return [
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "application/msword",
        ]

    @property
    def supported_extensions(self) -> list[str]:
        """Return supported file extensions."""
        return ["docx", "doc"]

    @property
    def parser_name(self) -> str:
        """Return parser name."""
        return "docx_parser"

    def can_parse(self, mime_type: str, filename: str) -> bool:
        """Check if this parser can handle the file."""
        if mime_type in self.supported_mime_types:
            return True
        _, ext = filename.rsplit(".", 1) if "." in filename else (filename, "")
        return ext.lower() in self.supported_extensions

    def parse(self, file_bytes: bytes, filename: str) -> ParseResult:
        """Parse a DOCX document.

        Args:
            file_bytes: Raw DOCX file bytes
            filename: Original filename

        Returns:
            ParseResult with extracted content and metadata
        """
        start_time = time.time()
        elements: list[DocumentElement] = []
        warnings: list[str] = []

        try:
            doc_file = io.BytesIO(file_bytes)
            doc = DocxDocument(doc_file)

            # Extract metadata
            metadata = self._extract_metadata(doc, filename, file_bytes)

            # Extract paragraphs and headings
            for para in doc.paragraphs:
                if para.text.strip():
                    element = self._extract_paragraph(para)
                    if element:
                        elements.append(element)

            # Extract tables
            for table_idx, table in enumerate(doc.tables, start=1):
                table_element = self._extract_table(table, table_idx)
                if table_element:
                    elements.append(table_element)

            parse_time_ms = int((time.time() - start_time) * 1000)
            raw_text = "\n".join(el.content for el in elements if el.content)

            logger.info(
                "docx_parsed",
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

        except PackageNotFoundError as exc:
            raise ValueError("Invalid DOCX file") from exc
        except Exception as exc:
            logger.error("docx_parse_failed", filename=filename, error=str(exc))
            raise RuntimeError(f"Failed to parse DOCX: {exc}") from exc

    def _extract_metadata(
        self, doc: DocxDocument, filename: str, file_bytes: bytes
    ) -> DocumentMetadata:
        """Extract metadata from DOCX document.

        Args:
            doc: Document object
            filename: Original filename
            file_bytes: Raw file bytes

        Returns:
            DocumentMetadata with extracted information
        """
        metadata = DocumentMetadata()

        # Core properties
        core_props = doc.core_properties

        metadata.title = core_props.title or filename
        metadata.author = core_props.author
        metadata.mime_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        metadata.file_size = len(file_bytes)
        metadata.checksum_sha256 = self._calculate_checksum(file_bytes)
        metadata.creation_date = core_props.created
        metadata.modification_date = core_props.modified

        # Keywords
        if core_props.keywords:
            metadata.keywords = [k.strip() for k in core_props.keywords.split(",") if k.strip()]

        # Language detection (will be done later on extracted text)
        metadata.language = None

        return metadata

    def _extract_paragraph(self, para) -> Optional[DocumentElement]:
        """Extract paragraph or heading from DOCX paragraph.

        Args:
            para: python-docx paragraph object

        Returns:
            DocumentElement or None
        """
        text = para.text.strip()
        if not text:
            return None

        # Determine if heading based on style
        style_name = para.style.name.lower()
        element_type = ElementType.HEADING if "heading" in style_name else ElementType.PARAGRAPH

        # Extract level from heading style (e.g., "Heading 1" -> level 1)
        level = 0
        if element_type == ElementType.HEADING:
            try:
                level = int(style_name.split()[-1]) if style_name.split()[-1].isdigit() else 0
            except (ValueError, IndexError):
                level = 0

        return DocumentElement(
            element_type=element_type,
            content=text,
            metadata={"style": para.style.name, "level": level} if level > 0 else {},
        )

    def _extract_table(self, table, table_idx: int) -> Optional[DocumentElement]:
        """Extract table from DOCX table.

        Args:
            table: python-docx table object
            table_idx: Table index

        Returns:
            DocumentElement representing the table
        """
        rows = []
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells]
            if any(cells):
                rows.append(cells)

        if not rows:
            return None

        table_text = "\n".join(
            " | ".join(cell for cell in row) for row in rows
        )

        return DocumentElement(
            element_type=ElementType.TABLE,
            content=table_text,
            metadata={
                "rows": len(rows),
                "columns": len(rows[0]) if rows else 0,
                "data": rows,
                "table_index": table_idx,
            },
        )


@register_parser
class PptxParser(BaseParser):
    """Microsoft PowerPoint (.pptx) document parser.

    Extracts slide titles, content, images, and metadata.
    Preserves slide structure.
    """

    @property
    def supported_mime_types(self) -> list[str]:
        """Return supported MIME types."""
        return [
            "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            "application/vnd.ms-powerpoint",
        ]

    @property
    def supported_extensions(self) -> list[str]:
        """Return supported file extensions."""
        return ["pptx", "ppt"]

    @property
    def parser_name(self) -> str:
        """Return parser name."""
        return "pptx_parser"

    def can_parse(self, mime_type: str, filename: str) -> bool:
        """Check if this parser can handle the file."""
        if mime_type in self.supported_mime_types:
            return True
        _, ext = filename.rsplit(".", 1) if "." in filename else (filename, "")
        return ext.lower() in self.supported_extensions

    def parse(self, file_bytes: bytes, filename: str) -> ParseResult:
        """Parse a PPTX document.

        Args:
            file_bytes: Raw PPTX file bytes
            filename: Original filename

        Returns:
            ParseResult with extracted content and metadata
        """
        start_time = time.time()
        elements: list[DocumentElement] = []
        warnings: list[str] = []

        try:
            ppt_file = io.BytesIO(file_bytes)
            prs = Presentation(ppt_file)

            # Extract metadata
            metadata = self._extract_metadata(prs, filename, file_bytes)

            # Process each slide
            for slide_num, slide in enumerate(prs.slides, start=1):
                slide_elements = self._extract_slide_elements(slide, slide_num)
                elements.extend(slide_elements)

            parse_time_ms = int((time.time() - start_time) * 1000)
            raw_text = "\n".join(el.content for el in elements if el.content)

            logger.info(
                "pptx_parsed",
                filename=filename,
                slides=metadata.page_count,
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
            logger.error("pptx_parse_failed", filename=filename, error=str(exc))
            raise RuntimeError(f"Failed to parse PPTX: {exc}") from exc

    def _extract_metadata(
        self, prs: Presentation, filename: str, file_bytes: bytes
    ) -> DocumentMetadata:
        """Extract metadata from PPTX presentation.

        Args:
            prs: Presentation object
            filename: Original filename
            file_bytes: Raw file bytes

        Returns:
            DocumentMetadata with extracted information
        """
        metadata = DocumentMetadata()

        # Core properties
        core_props = prs.core_properties

        metadata.title = core_props.title or filename
        metadata.author = core_props.author
        metadata.mime_type = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
        metadata.file_size = len(file_bytes)
        metadata.checksum_sha256 = self._calculate_checksum(file_bytes)
        metadata.page_count = len(prs.slides)  # Number of slides
        metadata.creation_date = core_props.created
        metadata.modification_date = core_props.modified

        # Keywords
        if core_props.keywords:
            metadata.keywords = [k.strip() for k in core_props.keywords.split(",") if k.strip()]

        return metadata

    def _extract_slide_elements(
        self, slide, slide_num: int
    ) -> list[DocumentElement]:
        """Extract elements from a slide.

        Args:
            slide: python-pptx slide object
            slide_num: Slide number (1-indexed)

        Returns:
            List of document elements
        """
        elements: list[DocumentElement] = []

        # Extract text from shapes
        for shape in slide.shapes:
            if not shape.has_text_frame:
                continue

            text_frame = shape.text_frame
            text = text_frame.text.strip()

            if not text:
                continue

            # Check if this is a title (first shape usually)
            element_type = ElementType.HEADING if shape == slide.shapes[0] else ElementType.PARAGRAPH

            elements.append(
                DocumentElement(
                    element_type=element_type,
                    content=text,
                    page_number=slide_num,
                    metadata={"slide_number": slide_num, "shape_type": shape.shape_type},
                )
            )

        # Extract tables
        for shape in slide.shapes:
            if not shape.has_table:
                continue

            table_element = self._extract_pptx_table(shape.table, slide_num)
            if table_element:
                elements.append(table_element)

        return elements

    def _extract_pptx_table(self, table, slide_num: int) -> Optional[DocumentElement]:
        """Extract table from PPTX slide.

        Args:
            table: python-pptx table object
            slide_num: Slide number

        Returns:
            DocumentElement representing the table
        """
        rows = []
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells]
            if any(cells):
                rows.append(cells)

        if not rows:
            return None

        table_text = "\n".join(
            " | ".join(cell for cell in row) for row in rows
        )

        return DocumentElement(
            element_type=ElementType.TABLE,
            content=table_text,
            page_number=slide_num,
            metadata={
                "rows": len(rows),
                "columns": len(rows[0]) if rows else 0,
                "data": rows,
                "slide_number": slide_num,
            },
        )


@register_parser
class XlsxParser(BaseParser):
    """Microsoft Excel (.xlsx) document parser.

    Extracts worksheet data, formulas (as values), and metadata.
    Preserves spreadsheet structure.
    """

    @property
    def supported_mime_types(self) -> list[str]:
        """Return supported MIME types."""
        return [
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "application/vnd.ms-excel",
        ]

    @property
    def supported_extensions(self) -> list[str]:
        """Return supported file extensions."""
        return ["xlsx", "xls"]

    @property
    def parser_name(self) -> str:
        """Return parser name."""
        return "xlsx_parser"

    def can_parse(self, mime_type: str, filename: str) -> bool:
        """Check if this parser can handle the file."""
        if mime_type in self.supported_mime_types:
            return True
        _, ext = filename.rsplit(".", 1) if "." in filename else (filename, "")
        return ext.lower() in self.supported_extensions

    def parse(self, file_bytes: bytes, filename: str) -> ParseResult:
        """Parse an XLSX document.

        Args:
            file_bytes: Raw XLSX file bytes
            filename: Original filename

        Returns:
            ParseResult with extracted content and metadata
        """
        start_time = time.time()
        elements: list[DocumentElement] = []
        warnings: list[str] = []

        try:
            excel_file = io.BytesIO(file_bytes)
            workbook = load_workbook(excel_file, data_only=True, read_only=True)

            # Extract metadata
            metadata = self._extract_metadata(workbook, filename, file_bytes)

            # Process each worksheet
            for sheet_name in workbook.sheetnames:
                sheet = workbook[sheet_name]
                sheet_elements = self._extract_sheet_elements(sheet, sheet_name)
                elements.extend(sheet_elements)

            parse_time_ms = int((time.time() - start_time) * 1000)
            raw_text = "\n".join(el.content for el in elements if el.content)

            logger.info(
                "xlsx_parsed",
                filename=filename,
                worksheets=len(workbook.sheetnames),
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
            logger.error("xlsx_parse_failed", filename=filename, error=str(exc))
            raise RuntimeError(f"Failed to parse XLSX: {exc}") from exc

    def _extract_metadata(
        self, workbook: Workbook, filename: str, file_bytes: bytes
    ) -> DocumentMetadata:
        """Extract metadata from XLSX workbook.

        Args:
            workbook: Workbook object
            filename: Original filename
            file_bytes: Raw file bytes

        Returns:
            DocumentMetadata with extracted information
        """
        metadata = DocumentMetadata()

        # Core properties
        props = workbook.properties

        metadata.title = props.title or filename
        metadata.author = props.creator
        metadata.mime_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        metadata.file_size = len(file_bytes)
        metadata.checksum_sha256 = self._calculate_checksum(file_bytes)
        metadata.page_count = len(workbook.sheetnames)  # Number of worksheets
        metadata.creation_date = props.created
        metadata.modification_date = props.modified

        # Keywords
        if props.keywords:
            metadata.keywords = [k.strip() for k in props.keywords.split(",") if k.strip()]

        return metadata

    def _extract_sheet_elements(self, sheet, sheet_name: str) -> list[DocumentElement]:
        """Extract elements from a worksheet.

        Args:
            sheet: openpyxl worksheet object
            sheet_name: Worksheet name

        Returns:
            List of document elements
        """
        elements: list[DocumentElement] = []

        # Add sheet title as heading
        elements.append(
            DocumentElement(
                element_type=ElementType.HEADING,
                content=f"Worksheet: {sheet_name}",
                metadata={"sheet_name": sheet_name, "level": 1},
            )
        )

        # Extract data as table
        rows = []
        for row in sheet.iter_rows(values_only=True):
            cells = [str(cell) if cell is not None else "" for cell in row]
            if any(cell.strip() for cell in cells):
                rows.append(cells)

        if rows:
            table_text = "\n".join(
                " | ".join(cell for cell in row) for row in rows
            )

            elements.append(
                DocumentElement(
                    element_type=ElementType.TABLE,
                    content=table_text,
                    metadata={
                        "rows": len(rows),
                        "columns": len(rows[0]) if rows else 0,
                        "data": rows,
                        "sheet_name": sheet_name,
                    },
                )
            )

        return elements


__all__ = ["DocxParser", "PptxParser", "XlsxParser"]