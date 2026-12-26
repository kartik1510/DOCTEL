"""OCR Engine — PaddleOCR integration with language detection and confidence scoring.

Per ADR-0006: Tiered OCR pipeline with PaddleOCR as primary engine.
Per Sprint 3: Implement OCR pipeline abstraction, language detection, confidence scores,
page-level OCR, retry handling, and OCR failure reporting.

This module is **deliberately lazy** — it must not import ``paddle`` / ``paddleocr``
at module load time. Loading paddle triggers a native CPU-feature probe that can
SIGILL the interpreter on hosts that lack the ISA the wheel was built against
(e.g. Ubuntu 24.04 + paddlepaddle 2.6.2 — see
``docs/rc1/paddleocr-compatibility-report.md``).

The OCR engine is therefore:

* exported from :mod:`docintel_api.modules.parsing` even when paddle is not
  installed (a stub is provided);
* instantiated lazily on first :py:meth:`OcrEngine.process_image` call;
* safe to import in production code paths that may never invoke OCR.
"""

from __future__ import annotations

import io
import os
import tempfile
from dataclasses import dataclass
from typing import Any, Optional

from PIL import Image

from docintel_api.kernel.log import get_logger

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# Paddle availability probe
# ---------------------------------------------------------------------------
#
# Tri-state cache:
#   * ``None``  → not probed yet
#   * ``True``  → paddle + paddleocr importable; engine is ready to construct
#   * ``False`` → paddle (or paddleocr) is missing or the host is unsupported;
#                 engine will degrade to a no-op OCR result
#
# We never import paddle at module import time. The probe runs on first
# :py:meth:`OcrEngine._ensure_initialized` call and its result is cached for
# the lifetime of the process.
_PADDLE_AVAILABLE: Optional[bool] = None


def _is_disabled_via_env() -> bool:
    """Return True when the host process should never touch paddle.

    Honours the existing :envvar:`PADDLEOCR_DISABLED` knob (used in unit tests)
    as well as the empty-string convention so CI can disable OCR globally.
    """
    flag = os.getenv("PADDLEOCR_DISABLED", "").strip().lower()
    return flag in {"1", "true", "yes", "on"}


def _probe_paddle() -> bool:
    """Import paddle + paddleocr and report whether they initialised.

    Cached on first successful import. Catches only :class:`ImportError` —
    SIGILL from the native probe aborts the process before Python can
    intervene, so by the time we get here we already know we are past the
    probe. The function is intentionally cheap on the cache-hit path.
    """
    global _PADDLE_AVAILABLE  # noqa: PLW0603 — module-level cache
    if _PADDLE_AVAILABLE is not None:
        return _PADDLE_AVAILABLE

    if _is_disabled_via_env():
        logger.info("paddleocr_disabled_via_env")
        _PADDLE_AVAILABLE = False
        return False

    try:
        import paddle  # noqa: F401 — first import triggers native probe
    except ImportError as exc:
        logger.warning("paddle_import_missing", error=str(exc))
        _PADDLE_AVAILABLE = False
        return False

    try:
        from paddleocr import PaddleOCR  # noqa: F401 — only needs to be importable
    except ImportError as exc:
        logger.warning("paddleocr_import_missing", error=str(exc))
        _PADDLE_AVAILABLE = False
        return False

    _PADDLE_AVAILABLE = True
    return True


def reset_paddle_probe_cache() -> None:
    """Reset the cached paddle availability — tests only."""
    global _PADDLE_AVAILABLE  # noqa: PLW0603
    _PADDLE_AVAILABLE = None


@dataclass
class OcrResult:
    """Result of OCR processing on a page or image."""

    text: str
    confidence: float
    language: Optional[str] = None
    bboxes: Optional[list[dict[str, Any]]] = None
    page_number: Optional[int] = None

    def __post_init__(self) -> None:
        """Validate OCR result."""
        if not 0 <= self.confidence <= 1:
            raise ValueError(f"Confidence must be between 0 and 1, got {self.confidence}")


class OcrEngine:
    """PaddleOCR-based OCR engine with language detection and confidence scoring.

    Per ADR-0006: Self-hosted PaddleOCR for English in v1, with pluggable engine port
    for future multilingual support.

    The engine is **lazy**: ``__init__`` does NOT touch paddle. The first OCR
    call probes paddle availability; if paddle is missing or :envvar:`PADDLEOCR_DISABLED`
    is set, the engine logs a warning and returns a benign empty :class:`OcrResult`
    for every subsequent call. Code that imports :class:`OcrEngine` therefore
    never crashes a process that doesn't need OCR.
    """

    _instance: Optional["OcrEngine"] = None
    _paddleocr: Optional[Any] = None
    _disabled: bool = False  # True once we know OCR can't run on this host

    def __new__(cls) -> "OcrEngine":
        """Singleton pattern to avoid loading PaddleOCR models multiple times."""
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self) -> None:
        """Initialise the engine without touching paddle.

        The first OCR call will lazily probe paddle and either populate
        ``self._paddleocr`` (success) or flip ``self._disabled = True``
        (graceful degradation).
        """
        # Intentionally a no-op. All paddle interaction is deferred to
        # ``_ensure_initialized`` which is called from the public
        # ``process_image`` / ``process_pdf_page`` entry points.
        return

    # ------------------------------------------------------------------
    # Public helpers
    # ------------------------------------------------------------------

    def is_available(self) -> bool:
        """Return True if paddle is importable on this host.

        Performs the cached probe without raising. Safe to call from
        health checks and startup probes.
        """
        return _probe_paddle() and not self._disabled

    def is_disabled(self) -> bool:
        """Return True when OCR will short-circuit (env var or missing deps)."""
        return self._disabled or _is_disabled_via_env()

    # ------------------------------------------------------------------
    # Lazy engine construction
    # ------------------------------------------------------------------

    def _ensure_initialized(self) -> bool:
        """Materialise ``self._paddleocr`` on first use; degrade gracefully.

        Returns:
            True if the engine is ready to run OCR. False if OCR will be a
            no-op for the rest of the process lifetime.
        """
        if self._disabled:
            return False
        if self._paddleocr is not None:
            return True

        if not _probe_paddle():
            self._disabled = True
            logger.warning(
                "ocr_engine_degraded",
                reason="paddle_unavailable",
                detail=(
                    "PaddleOCR is not installed or could not initialise on this "
                    "host. OCR will return empty results. Enable with "
                    "`make install-ocr` (local) or by rebuilding the image."
                ),
            )
            return False

        try:
            self._paddleocr = self._construct_paddleocr()
        except Exception as exc:  # pragma: no cover — depends on host env
            # PaddleOCR 3.x changed its constructor signature relative to 2.x;
            # we try a sequence of progressively narrower kwargs so the same
            # code path works on both majors.
            self._disabled = True
            logger.error(
                "paddleocr_init_failed",
                error=str(exc),
                hint=(
                    "PaddleOCR 3.x dropped the `use_angle_cls` kwarg; if you "
                    "downgraded to 2.x, ensure `use_angle_cls` is acceptable."
                ),
            )
            return False

        logger.info("paddleocr_initialized", language="en")
        return True

    def _construct_paddleocr(self) -> Any:
        """Build a PaddleOCR instance using the widest-acceptable kwargs set.

        Tries modern 3.x kwargs first (``use_doc_orientation_classify`` is the
        replacement for ``use_angle_cls``), then falls back to the legacy 2.x
        kwargs, then to no kwargs at all. The first call that succeeds wins.
        """
        from paddleocr import PaddleOCR

        last_exc: Exception | None = None
        for kwargs in (
            # PaddleOCR 3.x — orientation classifier replaced angle classifier.
            {"use_doc_orientation_classify": True, "lang": "en"},
            # PaddleOCR 2.7+ — original ``use_angle_cls`` kwarg.
            {"use_angle_cls": True, "lang": "en"},
            # Plain language kwarg, no orientation / angle flags.
            {"lang": "en"},
            # No kwargs at all (let the engine pick defaults).
            {},
        ):
            try:
                return PaddleOCR(**kwargs)
            except TypeError as exc:
                last_exc = exc
                continue
        raise last_exc or RuntimeError("no compatible PaddleOCR signature found")

    @staticmethod
    def _normalize_ocr_output(
        raw: Any,
    ) -> list[tuple[list[list[float]], str, float]]:
        """Normalise PaddleOCR ``ocr`` / ``predict`` output.

        Two shapes are accepted:

        1. Legacy ``ocr`` API: ``[[[bbox, (text, conf)], ...]]`` where each
           line carries a 4-point polygon bbox and a ``(text, confidence)``
           tuple.
        2. Modern ``predict`` API: each result is a dict-like object with
           keys ``rec_texts``, ``rec_scores``, ``rec_boxes`` (the latter is
           either a 4-point polygon list or a flat 8-tuple of
           ``[x1, y1, x2, y2, x3, y3, x4, y4]``).

        Returns a flat list of ``(bbox, text, confidence)`` tuples ready
        for downstream consumers.
        """
        normalised: list[tuple[list[list[float]], str, float]] = []

        # Unwrap ``[result]`` envelopes.
        if isinstance(raw, list) and len(raw) == 1 and not isinstance(raw[0], list):
            raw = raw[0]

        # Modern ``predict`` API: ``[ {"rec_texts": [...], "rec_scores": [...],
        # "rec_boxes": [...]}, ... ]``
        if isinstance(raw, list) and raw and isinstance(raw[0], dict):
            for page in raw:
                texts = page.get("rec_texts") or []
                scores = page.get("rec_scores") or []
                boxes = page.get("rec_boxes") or page.get("dt_polys") or []
                for text, score, bbox in zip(texts, scores, boxes):
                    if isinstance(bbox, (list, tuple)) and bbox and isinstance(bbox[0], (int, float)):
                        # Flat 8-tuple → 4-point polygon
                        bbox_poly = [
                            [float(bbox[i]), float(bbox[i + 1])]
                            for i in range(0, len(bbox), 2)
                        ]
                    else:
                        bbox_poly = [
                            [float(p[0]), float(p[1])] for p in bbox
                        ]
                    normalised.append((bbox_poly, str(text), float(score)))
            return normalised

        # Legacy ``ocr`` API: ``[[[bbox, (text, conf)], ...]]``
        for line in raw or []:
            if not line or len(line) < 2:
                continue
            bbox, payload = line[0], line[1]
            if isinstance(payload, (list, tuple)) and len(payload) >= 2:
                text, conf = payload[0], payload[1]
            else:
                text, conf = payload, 0.0
            bbox_poly = [[float(p[0]), float(p[1])] for p in bbox]
            normalised.append((bbox_poly, str(text), float(conf)))
        return normalised

    # ------------------------------------------------------------------
    # OCR entry points
    # ------------------------------------------------------------------

    def _empty_result(self, page_number: Optional[int] = None) -> OcrResult:
        """Return a benign empty OCR result.

        Used both for the ``PADDLEOCR_DISABLED`` test path and for the
        graceful-degradation path when paddle can't be loaded.
        """
        return OcrResult(
            text="",
            confidence=0.0,
            language=None,
            bboxes=None,
            page_number=page_number,
        )

    def process_image(
        self,
        image_bytes: bytes,
        page_number: Optional[int] = None,
        language_hint: Optional[str] = None,
    ) -> OcrResult:
        """Process an image with OCR.

        Args:
            image_bytes: Raw image bytes
            page_number: Optional page number for multi-page documents
            language_hint: Optional language hint for better accuracy

        Returns:
            OcrResult with extracted text, confidence, and metadata

        Behavior:
            Returns an empty :class:`OcrResult` (no exception) when OCR is
            disabled via the :envvar:`PADDLEOCR_DISABLED` env var or when
            paddle is unavailable on the host.
        """
        if self.is_disabled() or not self._ensure_initialized():
            logger.debug("ocr_skipped_disabled", page_number=page_number)
            return self._empty_result(page_number=page_number)

        try:
            image = Image.open(io.BytesIO(image_bytes))

            # Convert to RGB if necessary
            if image.mode != "RGB":
                image = image.convert("RGB")

            # Save to temporary file for PaddleOCR
            with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
                image.save(tmp, format="PNG")
                tmp_path = tmp.name

            try:
                # Run PaddleOCR — use the modern ``predict`` API when
                # available, falling back to the legacy ``ocr`` method for
                # paddleocr <= 2.6. The ``cls=True`` keyword was removed in
                # 2.7; orientation is configured at engine construction.
                ocr_result = None
                if hasattr(self._paddleocr, "predict"):
                    ocr_result = self._paddleocr.predict(tmp_path)
                elif hasattr(self._paddleocr, "ocr"):
                    try:
                        ocr_result = self._paddleocr.ocr(tmp_path, cls=True)
                    except TypeError:
                        ocr_result = self._paddleocr.ocr(tmp_path)

                if not ocr_result:
                    logger.warning("ocr_no_text_detected", page_number=page_number)
                    return OcrResult(
                        text="",
                        confidence=0.0,
                        language=language_hint,
                        page_number=page_number,
                    )

                # Normalise legacy ``[[[bbox, (text, conf)], ...]]`` shape and
                # modern ``predict`` output (each line is a dict with
                # rec_texts / rec_scores / rec_boxes keys) into a uniform
                # list of ``(bbox, text, conf)`` tuples.
                lines = self._normalize_ocr_output(ocr_result)
                if not lines:
                    logger.warning("ocr_no_text_detected", page_number=page_number)
                    return OcrResult(
                        text="",
                        confidence=0.0,
                        language=language_hint,
                        page_number=page_number,
                    )

                # Extract text and calculate average confidence
                text_parts = []
                confidences = []
                bboxes = []

                for line in lines:
                    bbox, text, conf = line
                    text_parts.append(text)
                    confidences.append(conf)
                    bboxes.append(
                        {
                            "text": text,
                            "confidence": float(conf),
                            "bbox": [[float(p[0]), float(p[1])] for p in bbox],
                        }
                    )

                full_text = "\n".join(text_parts)
                avg_confidence = sum(confidences) / len(confidences) if confidences else 0.0

                # Detect language if not provided
                detected_language = language_hint
                if not detected_language and full_text.strip():
                    detected_language = self._detect_language(full_text)

                logger.info(
                    "ocr_processed",
                    page_number=page_number,
                    text_length=len(full_text),
                    confidence=avg_confidence,
                    language=detected_language,
                )

                return OcrResult(
                    text=full_text,
                    confidence=avg_confidence,
                    language=detected_language,
                    bboxes=bboxes,
                    page_number=page_number,
                )

            finally:
                # Cleanup temporary file
                import os as _os

                try:
                    _os.unlink(tmp_path)
                except Exception:
                    pass

        except Exception as exc:
            logger.error(
                "ocr_processing_failed",
                error=str(exc),
                page_number=page_number,
            )
            raise RuntimeError(f"OCR processing failed: {exc}") from exc

    def process_pdf_page(
        self,
        page_bytes: bytes,
        page_number: int,
        language_hint: Optional[str] = None,
    ) -> OcrResult:
        """Process a single PDF page with OCR.

        Args:
            page_bytes: Raw page image bytes
            page_number: Page number (1-indexed)
            language_hint: Optional language hint

        Returns:
            OcrResult for the page
        """
        return self.process_image(page_bytes, page_number, language_hint)

    def _detect_language(self, text: str) -> Optional[str]:
        """Detect language of extracted text.

        Args:
            text: Text to analyze

        Returns:
            Language code (e.g., 'en', 'es', 'fr') or None
        """
        try:
            from langdetect import detect

            detected = detect(text)
            logger.debug("language_detected", language=detected, text_sample=text[:100])
            return detected
        except Exception as exc:
            logger.warning("language_detection_failed", error=str(exc))
            return None

    def is_ocr_required(self, text_content: Optional[str], threshold: float = 0.1) -> bool:
        """Determine if OCR is required based on existing text content.

        Args:
            text_content: Existing text content from native parsing
            threshold: Minimum ratio of non-whitespace characters to consider text valid

        Returns:
            True if OCR is required, False otherwise
        """
        if not text_content:
            return True

        # Calculate ratio of non-whitespace characters
        non_ws = sum(1 for c in text_content if not c.isspace())
        total = len(text_content)

        if total == 0:
            return True

        ratio = non_ws / total
        return ratio < threshold

    def get_supported_languages(self) -> list[str]:
        """Get list of supported language codes.

        Returns:
            List of language codes supported by the OCR engine
        """
        return ["en"]  # Sprint 3: English only per ADR-0006


def get_ocr_engine() -> OcrEngine:
    """Get the singleton OCR engine instance.

    Returns:
        OcrEngine instance
    """
    return OcrEngine()


__all__ = [
    "OcrEngine",
    "OcrResult",
    "get_ocr_engine",
    "reset_paddle_probe_cache",
    "_probe_paddle",
]