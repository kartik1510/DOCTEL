"""Test OCR functionality with various image types."""

from __future__ import annotations

import io

import pytest
from PIL import Image

from docintel_api.modules.parsing.ocr import OcrEngine, OcrResult


class TestOcrImageTypes:
    """Test OCR with different image types."""

    @pytest.fixture
    def ocr_engine(self) -> OcrEngine:
        """Create OCR engine instance."""
        return OcrEngine()

    @pytest.fixture
    def text_image(self) -> bytes:
        """Create image with clear text."""
        img = Image.new("RGB", (400, 200), color="white")

        from PIL import ImageDraw, ImageFont

        draw = ImageDraw.Draw(img)
        try:
            font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 24)
        except (IOError, OSError):
            font = ImageFont.load_default()

        draw.text((20, 20), "Hello World", fill="black", font=font)
        draw.text((20, 60), "This is a test", fill="black", font=font)
        draw.text((20, 100), "OCR Processing", fill="black", font=font)

        buffer = io.BytesIO()
        img.save(buffer, format="PNG")
        return buffer.getvalue()

    @pytest.fixture
    def grayscale_image(self) -> bytes:
        """Create grayscale image with text."""
        img = Image.new("L", (400, 200), color=255)

        from PIL import ImageDraw, ImageFont

        draw = ImageDraw.Draw(img)
        try:
            font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 24)
        except (IOError, OSError):
            font = ImageFont.load_default()

        draw.text((20, 50), "Grayscale Text", fill=0, font=font)

        buffer = io.BytesIO()
        img.save(buffer, format="PNG")
        return buffer.getvalue()

    def test_ocr_rgb_image(self, ocr_engine: OcrEngine, text_image: bytes) -> None:
        """Test OCR with RGB image."""
        result = ocr_engine.process_image(text_image)

        assert isinstance(result, OcrResult)
        assert result.text is not None

    def test_ocr_grayscale_image(self, ocr_engine: OcrEngine, grayscale_image: bytes) -> None:
        """Test OCR with grayscale image."""
        result = ocr_engine.process_image(grayscale_image)

        assert isinstance(result, OcrResult)
        assert result.text is not None

    def test_ocr_text_extraction_quality(self, ocr_engine: OcrEngine, text_image: bytes) -> None:
        """Test that OCR extracts text with reasonable quality."""
        result = ocr_engine.process_image(text_image)

        # Should find some text
        assert len(result.text.strip()) > 0

        # Confidence should be reasonable
        assert result.confidence > 0.0

    def test_ocr_with_bounding_boxes(self, ocr_engine: OcrEngine, text_image: bytes) -> None:
        """Test OCR with bounding box extraction."""
        result = ocr_engine.process_image(text_image)

        # If text is found, bounding boxes should be present
        if result.text.strip():
            assert result.bboxes is not None
            assert len(result.bboxes) > 0

            # Check bbox structure
            for bbox_data in result.bboxes:
                assert "text" in bbox_data
                assert "confidence" in bbox_data
                assert "bbox" in bbox_data

    def test_ocr_multi_page_simulation(self, ocr_engine: OcrEngine, text_image: bytes) -> None:
        """Test OCR with multiple pages (simulated)."""
        results = []

        # Simulate 3 pages
        for page_num in range(1, 4):
            result = ocr_engine.process_pdf_page(text_image, page_number)
            results.append(result)
            assert result.page_number == page_num

        assert len(results) == 3


class TestOcrLanguageDetection:
    """Test OCR language detection."""

    @pytest.fixture
    def ocr_engine(self) -> OcrEngine:
        """Create OCR engine instance."""
        return OcrEngine()

    @pytest.fixture
    def english_text_image(self) -> bytes:
        """Create image with English text."""
        img = Image.new("RGB", (400, 100), color="white")

        from PIL import ImageDraw, ImageFont

        draw = ImageDraw.Draw(img)
        try:
            font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 20)
        except (IOError, OSError):
            font = ImageFont.load_default()

        draw.text((20, 40), "This is English text", fill="black", font=font)

        buffer = io.BytesIO()
        img.save(buffer, format="PNG")
        return buffer.getvalue()

    def test_language_hint_english(self, ocr_engine: OcrEngine, english_text_image: bytes) -> None:
        """Test language hint for English."""
        result = ocr_engine.process_image(english_text_image, language_hint="en")

        assert result.language == "en"

    def test_auto_language_detection(self, ocr_engine: OcrEngine, english_text_image: bytes) -> None:
        """Test automatic language detection."""
        result = ocr_engine.process_image(english_text_image)

        # Language detection is best-effort
        if result.text.strip():
            # If text is found, language might be detected
            assert result.language is None or isinstance(result.language, str)


class TestOcrErrorHandling:
    """Test OCR error handling."""

    @pytest.fixture
    def ocr_engine(self) -> OcrEngine:
        """Create OCR engine instance."""
        return OcrEngine()

    def test_invalid_image_format(self, ocr_engine: OcrEngine) -> None:
        """Test OCR with invalid image format."""
        invalid_data = b"This is not an image"

        with pytest.raises(RuntimeError):
            ocr_engine.process_image(invalid_data)

    def test_corrupted_image_data(self, ocr_engine: OcrEngine) -> None:
        """Test OCR with corrupted image data."""
        # Create valid PNG header but invalid body
        corrupted_png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100

        with pytest.raises(RuntimeError):
            ocr_engine.process_image(corrupted_png)

    def test_empty_image(self, ocr_engine: OcrEngine) -> None:
        """Test OCR with empty image data."""
        empty_data = b""

        with pytest.raises(RuntimeError):
            ocr_engine.process_image(empty_data)

    def test_very_small_image(self, ocr_engine: OcrEngine) -> None:
        """Test OCR with very small image."""
        img = Image.new("RGB", (1, 1), color="white")
        buffer = io.BytesIO()
        img.save(buffer, format="PNG")

        result = ocr_engine.process_image(buffer.getvalue())

        # Should handle gracefully
        assert isinstance(result, OcrResult)
        assert result.text == ""


__all__ = ["TestOcrErrorHandling", "TestOcrImageTypes", "TestOcrLanguageDetection"]