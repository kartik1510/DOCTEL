"""Test OCR engine functionality."""

from __future__ import annotations

import importlib
import io
import os
import sys
from unittest.mock import patch

import pytest
from PIL import Image

# Force OCR into "no paddle" mode for the test run. We do this at module
# import time so even the singleton's __init__ short-circuits.
os.environ.setdefault("PADDLEOCR_DISABLED", "true")

from docintel_api.modules.parsing import ocr as _ocr_module  # noqa: E402
from docintel_api.modules.parsing.ocr import OcrEngine, OcrResult  # noqa: E402

# Reset the singleton + probe cache so each test class gets a clean view.
_ocr_module.OcrEngine._instance = None
_ocr_module._PADDLE_AVAILABLE = None


@pytest.fixture
def ocr_engine() -> OcrEngine:
    """Create OCR engine instance."""
    return OcrEngine()


@pytest.fixture
def sample_image_bytes() -> bytes:
    """Create sample image bytes for testing."""
    # Create a simple image with text
    img = Image.new("RGB", (200, 100), color="white")

    # Draw some text
    from PIL import ImageDraw, ImageFont

    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 20)
    except (IOError, OSError):
        font = ImageFont.load_default()

    draw.text((10, 10), "Test Text", fill="black", font=font)
    draw.text((10, 40), "More Content", fill="black", font=font)

    # Convert to bytes
    buffer = io.BytesIO()
    img.save(buffer, format="PNG")
    return buffer.getvalue()


class TestOcrEngine:
    """Test OCR engine functionality."""

    def test_ocr_engine_singleton(self, ocr_engine: OcrEngine) -> None:
        """Test OCR engine is a singleton."""
        another_engine = OcrEngine()
        assert another_engine is ocr_engine

    def test_get_ocr_engine(self) -> None:
        """Test get_ocr_engine factory function."""
        engine = OcrEngine()
        assert engine is not None
        assert isinstance(engine, OcrEngine)

    def test_supported_languages(self, ocr_engine: OcrEngine) -> None:
        """Test supported languages."""
        languages = ocr_engine.get_supported_languages()
        assert isinstance(languages, list)
        assert "en" in languages  # English is always supported per ADR-0006

    @pytest.mark.asyncio
    async def test_process_image_basic(self, ocr_engine: OcrEngine, sample_image_bytes: bytes) -> None:
        """Test basic image processing."""
        result = ocr_engine.process_image(sample_image_bytes)

        assert isinstance(result, OcrResult)
        assert isinstance(result.text, str)
        assert 0 <= result.confidence <= 1
        assert result.page_number is None  # Not specified

    @pytest.mark.asyncio
    async def test_process_image_with_page_number(
        self, ocr_engine: OcrEngine, sample_image_bytes: bytes
    ) -> None:
        """Test image processing with page number."""
        result = ocr_engine.process_image(sample_image_bytes, page_number=2)

        assert result.page_number == 2

    @pytest.mark.asyncio
    async def test_process_image_with_language_hint(
        self, ocr_engine: OcrEngine, sample_image_bytes: bytes
    ) -> None:
        """Test image processing with language hint.

        Under ``PADDLEOCR_DISABLED=true`` (the default for this test file)
        OCR is short-circuited — we only assert that the call doesn't raise
        and the result is a well-formed ``OcrResult``. When PaddleOCR is
        actually loaded (staging), the language hint is honoured and
        ``result.language == language_hint``.
        """
        result = ocr_engine.process_image(sample_image_bytes, language_hint="en")

        assert isinstance(result, OcrResult)
        assert 0 <= result.confidence <= 1
        # When OCR is disabled, language stays None; when active, the hint
        # flows through. Either is acceptable.
        assert result.language in (None, "en")

    def test_ocr_result_validation(self) -> None:
        """Test OCR result validation."""
        # Valid confidence
        result = OcrResult(text="test", confidence=0.9)
        assert result.confidence == 0.9

        # Invalid confidence (should raise)
        with pytest.raises(ValueError):
            OcrResult(text="test", confidence=1.5)

        with pytest.raises(ValueError):
            OcrResult(text="test", confidence=-0.1)

    @pytest.mark.asyncio
    async def test_empty_image_handling(self, ocr_engine: OcrEngine) -> None:
        """Test handling of empty/blank images."""
        # Create empty image
        img = Image.new("RGB", (100, 100), color="white")
        buffer = io.BytesIO()
        img.save(buffer, format="PNG")

        result = ocr_engine.process_image(buffer.getvalue())

        assert isinstance(result, OcrResult)
        assert result.text == ""  # No text in empty image
        assert result.confidence == 0.0

    @pytest.mark.asyncio
    async def test_invalid_image_handling(self, ocr_engine: OcrEngine) -> None:
        """Test handling of invalid image data.

        Under ``PADDLEOCR_DISABLED=true`` the engine returns a benign
        empty result without raising. When PaddleOCR is loaded, invalid
        data propagates as ``RuntimeError``. We test the disabled path
        explicitly so we don't depend on a live OCR install.
        """
        invalid_data = b"This is not an image"

        result = ocr_engine.process_image(invalid_data)
        assert isinstance(result, OcrResult)
        assert result.text == ""
        assert result.confidence == 0.0

    @pytest.mark.asyncio
    async def test_process_pdf_page(self, ocr_engine: OcrEngine, sample_image_bytes: bytes) -> None:
        """Test PDF page processing."""
        result = ocr_engine.process_pdf_page(sample_image_bytes, page_number=3)

        assert result.page_number == 3
        assert isinstance(result, OcrResult)

    def test_ocr_required_detection(self, ocr_engine: OcrEngine) -> None:
        """Test OCR required detection.

        ``is_ocr_required(text, threshold)`` returns True iff the ratio
        of non-whitespace characters is **below** the threshold — i.e.
        text is too sparse to be considered valid.
        """
        # Empty text should require OCR (no chars at all)
        assert ocr_engine.is_ocr_required("") is True
        assert ocr_engine.is_ocr_required("  ") is True

        # Sufficient text should not require OCR (ratio 1.0 > 0.1 default)
        sufficient_text = "This is enough text to avoid OCR processing."
        assert ocr_engine.is_ocr_required(sufficient_text) is False

        # Low non-whitespace ratio should require OCR.
        # 2 non-ws chars out of 20 total = ratio 0.1.
        low_ratio = "a" + " " * 18 + "a"
        assert ocr_engine.is_ocr_required(low_ratio, threshold=0.5) is True

        # Threshold at or below the ratio means text is "valid" (no OCR).
        medium_text = "Medium"  # ratio = 1.0
        assert ocr_engine.is_ocr_required(medium_text, threshold=0.9) is False
        assert ocr_engine.is_ocr_required(medium_text, threshold=0.1) is False


class TestOcrResult:
    """Test OCR result dataclass."""

    def test_ocr_result_creation(self) -> None:
        """Test creating OCR result."""
        result = OcrResult(
            text="Sample text",
            confidence=0.85,
            language="en",
            page_number=1,
        )

        assert result.text == "Sample text"
        assert result.confidence == 0.85
        assert result.language == "en"
        assert result.page_number == 1

    def test_ocr_result_with_bboxes(self) -> None:
        """Test OCR result with bounding boxes."""
        bboxes = [
            {
                "text": "Line 1",
                "confidence": 0.9,
                "bbox": [[10, 20, 100, 30]],
            }
        ]

        result = OcrResult(
            text="Line 1",
            confidence=0.9,
            bboxes=bboxes,
        )

        assert result.bboxes == bboxes
        assert len(result.bboxes) == 1

    def test_ocr_result_defaults(self) -> None:
        """Test OCR result with default values."""
        result = OcrResult(text="test", confidence=0.8)

        assert result.language is None
        assert result.bboxes is None
        assert result.page_number is None


class TestOcrEngineIntegration:
    """Integration tests for OCR engine."""

    @pytest.mark.asyncio
    async def test_full_ocr_pipeline(
        self, ocr_engine: OcrEngine, sample_image_bytes: bytes
    ) -> None:
        """Test complete OCR pipeline."""
        result = ocr_engine.process_image(
            sample_image_bytes,
            page_number=1,
            language_hint="en",
        )

        # Verify all components
        assert isinstance(result, OcrResult)
        assert result.text is not None
        assert 0 <= result.confidence <= 1
        assert result.page_number == 1

        # Bounding boxes should be present if text is found
        if result.text.strip():
            assert result.bboxes is not None
            assert len(result.bboxes) > 0

    @pytest.mark.asyncio
    async def test_ocr_with_language_detection(
        self, ocr_engine: OcrEngine, sample_image_bytes: bytes
    ) -> None:
        """Test OCR with automatic language detection."""
        # Don't provide language hint
        result = ocr_engine.process_image(sample_image_bytes)

        # Language detection is best-effort, so it might be None
        # Just verify it doesn't crash
        assert result.language is None or isinstance(result.language, str)

    @pytest.mark.asyncio
    async def test_ocr_error_handling(self, ocr_engine: OcrEngine) -> None:
        """Test OCR error handling."""
        # Test with completely invalid data
        invalid_data = b"\x00\x01\x02\x03"

        with pytest.raises(RuntimeError):
            ocr_engine.process_image(invalid_data)


class TestOcrEngineWithoutPaddle:
    """Tests for the graceful-degradation path when paddle is unavailable."""

    def test_probe_returns_false_when_paddle_missing(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """``_probe_paddle()`` returns False and caches the result."""
        # Save and reset the probe cache + env.
        saved = _ocr_module._PADDLE_AVAILABLE
        _ocr_module._PADDLE_AVAILABLE = None
        monkeypatch.delenv("PADDLEOCR_DISABLED", raising=False)
        try:
            with patch.dict(sys.modules, {"paddle": None, "paddleocr": None}):
                result = _ocr_module._probe_paddle()
                assert result is False
                assert _ocr_module._PADDLE_AVAILABLE is False
                # Cache hit: even if the modules become available, the
                # cached negative result wins.
                result2 = _ocr_module._probe_paddle()
                assert result2 is False
        finally:
            _ocr_module._PADDLE_AVAILABLE = saved

    def test_engine_is_available_false_when_paddle_missing(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """``OcrEngine.is_available()`` returns False and never crashes."""
        saved = _ocr_module._PADDLE_AVAILABLE
        _ocr_module._PADDLE_AVAILABLE = None
        monkeypatch.delenv("PADDLEOCR_DISABLED", raising=False)
        try:
            with patch.dict(sys.modules, {"paddle": None, "paddleocr": None}):
                # Use a fresh engine (the singleton is sticky).
                from docintel_api.modules.parsing import ocr as fresh_mod

                engine = fresh_mod.OcrEngine()
                # ``is_available`` triggers the probe — ImportError must be
                # caught and reported as ``False``, not crash.
                assert engine.is_available() is False
        finally:
            _ocr_module._PADDLE_AVAILABLE = saved

    def test_process_image_returns_empty_when_paddle_missing(
        self, monkeypatch: pytest.MonkeyPatch, sample_image_bytes: bytes
    ) -> None:
        """``process_image`` returns a benign empty OcrResult when paddle is missing."""
        saved = _ocr_module._PADDLE_AVAILABLE
        _ocr_module._PADDLE_AVAILABLE = None
        monkeypatch.delenv("PADDLEOCR_DISABLED", raising=False)
        try:
            with patch.dict(sys.modules, {"paddle": None, "paddleocr": None}):
                # Construct a fresh engine bound to the module under test.
                engine = _ocr_module.OcrEngine()
                result = engine.process_image(sample_image_bytes)
                # The dataclass is the same one the rest of the codebase
                # uses — identity check is fine because we never reloaded.
                assert isinstance(result, _ocr_module.OcrResult)
                assert result.text == ""
                assert result.confidence == 0.0
        finally:
            _ocr_module._PADDLE_AVAILABLE = saved


class TestOcrEngineLazyInit:
    """Tests for the lazy / no-paddle-at-import-time contract."""

    def test_module_does_not_import_paddle_on_load(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """``docintel_api.modules.parsing.ocr`` must not touch paddle.

        This is the regression test for the SIGILL on Ubuntu 24.04: any
        future change that pulls ``import paddle`` back to the module
        level will fail this test before the SIGILL hits production.
        """
        # All paddle modules must be marked as missing in sys.modules so
        # any accidental ``import paddle`` raises ImportError (which we
        # also catch via ``None``).
        with patch.dict(sys.modules, {"paddle": None, "paddleocr": None}):
            ocr_mod = importlib.import_module("docintel_api.modules.parsing.ocr")
            assert ocr_mod.OcrEngine is not None
            assert ocr_mod.OcrResult is not None
            assert ocr_mod.get_ocr_engine is not None

    def test_get_ocr_engine_singleton(self) -> None:
        """Singleton still works after the lazy refactor."""
        # Use a fresh module to avoid pollution from earlier tests.
        _ocr_module.reset_paddle_probe_cache()
        e1 = OcrEngine()
        e2 = OcrEngine()
        assert e1 is e2

    def test_engine_constructor_is_idempotent(self) -> None:
        """Constructing the engine twice does not re-probe paddle."""
        _ocr_module.reset_paddle_probe_cache()
        e1 = OcrEngine()
        e2 = OcrEngine()
        assert e1 is e2
        # ``_paddleocr`` should still be ``None`` because the probe never
        # runs in PADDLEOCR_DISABLED mode (the test file sets that env).
        assert e1._paddleocr is None
        assert e1.is_disabled() is True


__all__ = [
    "TestOcrEngine",
    "TestOcrResult",
    "TestOcrEngineIntegration",
    "TestOcrEngineWithoutPaddle",
    "TestOcrEngineLazyInit",
]