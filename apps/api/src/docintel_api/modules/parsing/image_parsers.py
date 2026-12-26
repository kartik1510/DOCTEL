"""Image parsers — PNG, JPEG, TIFF parsers with OCR integration.

Per Sprint 3: Image parsers that extract metadata and perform OCR for
image-based documents. Integrates with PaddleOCR for text extraction.
"""

from __future__ import annotations

import io
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional

from PIL import Image
try:
    from PIL import ImageExif
except ImportError:
    # ImageExif not available in this PIL version
    ImageExif = None
from PIL.TiffImagePlugin import ImageFileDirectory_v2

from docintel_api.kernel.log import get_logger
from docintel_api.modules.parsing.ocr import OcrEngine, OcrResult, get_ocr_engine
from docintel_api.modules.parsing.parsers import (
    BaseParser,
    DocumentElement,
    DocumentMetadata,
    ElementType,
    ParseResult,
    register_parser,
)

logger = get_logger(__name__)


class BaseImageParser(BaseParser):
    """Base class for image parsers with common functionality.

    The OCR engine is **lazy**: it is not constructed at parser
    instantiation time. The first ``parse()`` call resolves the engine
    via :func:`get_ocr_engine`, and if paddle is unavailable on the host
    the engine degrades to an empty-result no-op. This keeps worker /
    API startup free of paddle imports.
    """

    def __init__(self) -> None:
        """Initialize image parser without touching paddle."""
        # Stored as ``None`` and resolved on first use — the OCR engine
        # singleton construction itself is cheap (no paddle import), so
        # the first call to ``_get_ocr_engine`` simply returns it.
        self._ocr_engine: Optional[OcrEngine] = None

    def _get_ocr_engine(self) -> Optional[OcrEngine]:
        """Return the OCR engine, or ``None`` when OCR is disabled/unavailable."""
        if self._ocr_engine is None:
            self._ocr_engine = get_ocr_engine()
        return self._ocr_engine

    def _extract_image_metadata(
        self, image: Image.Image, filename: str, file_bytes: bytes
    ) -> DocumentMetadata:
        """Extract metadata from image file.

        Args:
            image: PIL Image object
            filename: Original filename
            file_bytes: Raw file bytes

        Returns:
            DocumentMetadata with extracted information
        """
        metadata = DocumentMetadata()

        metadata.title = filename
        metadata.mime_type = f"image/{image.format.lower()}" if image.format else None
        metadata.file_size = len(file_bytes)
        metadata.checksum_sha256 = self._calculate_checksum(file_bytes)

        # Image dimensions
        metadata.custom_metadata = {
            "width": image.width,
            "height": image.height,
            "mode": image.mode,
            "format": image.format,
        }

        # Extract EXIF data
        try:
            exif_data = self._extract_exif(image)
            if exif_data:
                metadata.custom_metadata.update(exif_data)

                # Extract common EXIF fields
                if "DateTimeOriginal" in exif_data:
                    try:
                        metadata.creation_date = datetime.strptime(
                            exif_data["DateTimeOriginal"], "%Y:%m:%d %H:%M:%S"
                        )
                    except (ValueError, TypeError):
                        pass

                if "DateTime" in exif_data:
                    try:
                        metadata.modification_date = datetime.strptime(
                            exif_data["DateTime"], "%Y:%m:%d %H:%M:%S"
                        )
                    except (ValueError, TypeError):
                        pass

                if "Artist" in exif_data:
                    metadata.author = exif_data["Artist"]

        except Exception as exc:
            logger.warning("exif_extraction_failed", error=str(exc))

        return metadata

    def _extract_exif(self, image: Image.Image) -> dict[str, Any]:
        """Extract EXIF data from image.

        Args:
            image: PIL Image object

        Returns:
            Dictionary of EXIF data
        """
        exif_data = {}

        try:
            exif = image.getexif()
            if exif:
                for tag_id, value in exif.items():
                    tag_name = None
                    try:
                        tag_name = ImageExif.TAGS.get(tag_id, tag_id)
                        if isinstance(tag_name, str):
                            exif_data[tag_name] = value
                    except Exception:
                        exif_data[str(tag_id)] = value

        except Exception:
            pass

        return exif_data

    def _parse_image_with_ocr(
        self, image_bytes: bytes, filename: str, image: Image.Image
    ) -> ParseResult:
        """Parse image with OCR.

        Args:
            image_bytes: Raw image bytes
            filename: Original filename
            image: PIL Image object

        Returns:
            ParseResult with OCR text and metadata
        """
        start_time = time.time()
        elements: list[DocumentElement] = []
        warnings: list[str] = []

        try:
            # Extract metadata
            metadata = self._extract_image_metadata(image, filename, image_bytes)

            # Add image element
            elements.append(
                DocumentElement(
                    element_type=ElementType.IMAGE,
                    content=f"[Image: {image.width}x{image.height}]",
                    metadata={
                        "width": image.width,
                        "height": image.height,
                        "format": image.format,
                        "mode": image.mode,
                    },
                )
            )

            # Resolve OCR engine lazily — returns None when paddle is not
            # installed or has been disabled via env var. We still produce a
            # valid ParseResult (with empty text + a warning) so the document
            # ingest pipeline keeps flowing.
            ocr_engine = self._get_ocr_engine()
            ocr_performed = False
            ocr_text = ""
            ocr_confidence = 0.0
            ocr_language: Optional[str] = None
            ocr_bboxes: Optional[list[dict[str, Any]]] = None

            if ocr_engine is None or not ocr_engine.is_available():
                warnings.append(
                    "OCR is not available on this host (paddlepaddle/paddleocr "
                    "not installed); image content was extracted as metadata only."
                )
                logger.warning(
                    "ocr_skipped_no_engine",
                    filename=filename,
                )
            else:
                try:
                    ocr_result = ocr_engine.process_image(image_bytes)
                except Exception as exc:
                    # Treat OCR failure as a non-fatal warning — image parsing
                    # itself succeeded (we have dimensions + format), only the
                    # text extraction step failed.
                    logger.error(
                        "image_ocr_runtime_failed",
                        filename=filename,
                        error=str(exc),
                    )
                    warnings.append(f"OCR processing failed: {exc}")
                    ocr_result = OcrResult(
                        text="",
                        confidence=0.0,
                        language=None,
                        bboxes=None,
                        page_number=None,
                    )

                ocr_performed = True
                ocr_text = ocr_result.text
                ocr_confidence = ocr_result.confidence
                ocr_language = ocr_result.language
                ocr_bboxes = ocr_result.bboxes

            # Add OCR text as paragraph if found
            if ocr_text.strip():
                elements.append(
                    DocumentElement(
                        element_type=ElementType.PARAGRAPH,
                        content=ocr_text,
                        confidence=ocr_confidence,
                        metadata={
                            "source": "ocr",
                            "engine": "paddleocr",
                            "language": ocr_language,
                        },
                    )
                )
                metadata.language = ocr_language
            else:
                warnings.append("No text detected in image via OCR")

            parse_time_ms = int((time.time() - start_time) * 1000)
            raw_text = ocr_text

            logger.info(
                "image_parsed",
                filename=filename,
                has_text=bool(ocr_text.strip()),
                confidence=ocr_confidence,
                parse_time_ms=parse_time_ms,
                ocr_performed=ocr_performed,
            )

            return ParseResult(
                elements=elements,
                metadata=metadata,
                parser_name=self.parser_name,
                parse_time_ms=parse_time_ms,
                ocr_required=ocr_performed or ocr_engine is None,
                ocr_performed=ocr_performed,
                warnings=warnings,
                raw_text=raw_text,
            )

        except Exception as exc:
            logger.error("image_ocr_parse_failed", filename=filename, error=str(exc))
            raise RuntimeError(f"Failed to parse image with OCR: {exc}") from exc


@register_parser
class PngParser(BaseImageParser):
    """PNG image parser with OCR support."""

    @property
    def supported_mime_types(self) -> list[str]:
        """Return supported MIME types."""
        return [
            "image/png",
            "image/x-png",
        ]

    @property
    def supported_extensions(self) -> list[str]:
        """Return supported file extensions."""
        return ["png"]

    @property
    def parser_name(self) -> str:
        """Return parser name."""
        return "png_parser"

    def can_parse(self, mime_type: str, filename: str) -> bool:
        """Check if this parser can handle the file."""
        if mime_type in self.supported_mime_types:
            return True
        _, ext = filename.rsplit(".", 1) if "." in filename else (filename, "")
        return ext.lower() in self.supported_extensions

    def parse(self, file_bytes: bytes, filename: str) -> ParseResult:
        """Parse a PNG image with OCR.

        Args:
            file_bytes: Raw PNG file bytes
            filename: Original filename

        Returns:
            ParseResult with OCR text and metadata
        """
        try:
            image = Image.open(io.BytesIO(file_bytes))

            if image.format != "PNG":
                raise ValueError("Not a PNG file")

            return self._parse_image_with_ocr(file_bytes, filename, image)

        except Exception as exc:
            logger.error("png_parse_failed", filename=filename, error=str(exc))
            raise RuntimeError(f"Failed to parse PNG: {exc}") from exc


@register_parser
class JpegParser(BaseImageParser):
    """JPEG image parser with OCR support."""

    @property
    def supported_mime_types(self) -> list[str]:
        """Return supported MIME types."""
        return [
            "image/jpeg",
            "image/jpg",
            "image/pjpeg",
        ]

    @property
    def supported_extensions(self) -> list[str]:
        """Return supported file extensions."""
        return ["jpg", "jpeg", "jpe"]

    @property
    def parser_name(self) -> str:
        """Return parser name."""
        return "jpeg_parser"

    def can_parse(self, mime_type: str, filename: str) -> bool:
        """Check if this parser can handle the file."""
        if mime_type in self.supported_mime_types:
            return True
        _, ext = filename.rsplit(".", 1) if "." in filename else (filename, "")
        return ext.lower() in self.supported_extensions

    def parse(self, file_bytes: bytes, filename: str) -> ParseResult:
        """Parse a JPEG image with OCR.

        Args:
            file_bytes: Raw JPEG file bytes
            filename: Original filename

        Returns:
            ParseResult with OCR text and metadata
        """
        try:
            image = Image.open(io.BytesIO(file_bytes))

            if image.format not in ("JPEG", "JPG"):
                raise ValueError("Not a JPEG file")

            return self._parse_image_with_ocr(file_bytes, filename, image)

        except Exception as exc:
            logger.error("jpeg_parse_failed", filename=filename, error=str(exc))
            raise RuntimeError(f"Failed to parse JPEG: {exc}") from exc


@register_parser
class TiffParser(BaseImageParser):
    """TIFF image parser with OCR support."""

    @property
    def supported_mime_types(self) -> list[str]:
        """Return supported MIME types."""
        return [
            "image/tiff",
            "image/tif",
        ]

    @property
    def supported_extensions(self) -> list[str]:
        """Return supported file extensions."""
        return ["tiff", "tif"]

    @property
    def parser_name(self) -> str:
        """Return parser name."""
        return "tiff_parser"

    def can_parse(self, mime_type: str, filename: str) -> bool:
        """Check if this parser can handle the file."""
        if mime_type in self.supported_mime_types:
            return True
        _, ext = filename.rsplit(".", 1) if "." in filename else (filename, "")
        return ext.lower() in self.supported_extensions

    def parse(self, file_bytes: bytes, filename: str) -> ParseResult:
        """Parse a TIFF image with OCR.

        Args:
            file_bytes: Raw TIFF file bytes
            filename: Original filename

        Returns:
            ParseResult with OCR text and metadata
        """
        start_time = time.time()
        elements: list[DocumentElement] = []
        warnings: list[str] = []

        try:
            # Open TIFF and handle multi-page images
            with Image.open(io.BytesIO(file_bytes)) as image:
                if image.format not in ("TIFF", "TIF"):
                    raise ValueError("Not a TIFF file")

                # Extract metadata from first page
                metadata = self._extract_image_metadata(image, filename, file_bytes)

                # Check if multi-page TIFF
                try:
                    page_count = image.n_frames
                except (AttributeError, NotImplementedError):
                    page_count = 1

                metadata.page_count = page_count
                metadata.custom_metadata["frames"] = page_count

                # Process each page
                raw_text_parts = []

                for page_num in range(page_count):
                    if page_num > 0:
                        image.seek(page_num)

                    # Add image element for each page
                    elements.append(
                        DocumentElement(
                            element_type=ElementType.IMAGE,
                            content=f"[Page {page_num + 1}: {image.width}x{image.height}]",
                            page_number=page_num + 1,
                            metadata={
                                "width": image.width,
                                "height": image.height,
                                "format": image.format,
                                "mode": image.mode,
                                "page_number": page_num + 1,
                            },
                        )
                    )

                    # Perform OCR on this page
                    try:
                        # Convert page to bytes for OCR
                        page_bytes = io.BytesIO()
                        image.save(page_bytes, format="PNG")
                        page_bytes.seek(0)

                        ocr_result = self._ocr_engine.process_pdf_page(
                            page_bytes.read(), page_num + 1
                        )

                        if ocr_result.text.strip():
                            elements.append(
                                DocumentElement(
                                    element_type=ElementType.PARAGRAPH,
                                    content=ocr_result.text,
                                    page_number=page_num + 1,
                                    confidence=ocr_result.confidence,
                                    metadata={
                                        "source": "ocr",
                                        "engine": "paddleocr",
                                        "language": ocr_result.language,
                                    },
                                )
                            )
                            raw_text_parts.append(ocr_result.text)

                            if page_num == 0 and ocr_result.language:
                                metadata.language = ocr_result.language

                    except Exception as exc:
                        warning = f"OCR failed for page {page_num + 1}: {exc}"
                        warnings.append(warning)
                        logger.warning("tiff_page_ocr_failed", page=page_num + 1, error=str(exc))

                if not raw_text_parts:
                    warnings.append("No text detected in TIFF via OCR")

            parse_time_ms = int((time.time() - start_time) * 1000)
            raw_text = "\n\n".join(raw_text_parts)

            logger.info(
                "tiff_parsed_with_ocr",
                filename=filename,
                pages=page_count,
                has_text=bool(raw_text.strip()),
                parse_time_ms=parse_time_ms,
            )

            return ParseResult(
                elements=elements,
                metadata=metadata,
                parser_name=self.parser_name,
                parse_time_ms=parse_time_ms,
                ocr_required=True,
                ocr_performed=True,
                warnings=warnings,
                raw_text=raw_text,
            )

        except Exception as exc:
            logger.error("tiff_parse_failed", filename=filename, error=str(exc))
            raise RuntimeError(f"Failed to parse TIFF: {exc}") from exc


__all__ = ["JpegParser", "PngParser", "TiffParser"]