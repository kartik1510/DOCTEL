"""Tests for OCR-required detection in the PDF parser.

When OCR is unavailable and a PDF page contains no extractable text, the
parser must flag the document as `ocr_required=True` and emit page-break
markers regardless of OCR availability. When OCR is available, the
parser must not fall back to skipping the page silently.
"""
from __future__ import annotations

import io
from types import SimpleNamespace
from typing import Any, List

import pytest

from docintel_api.modules.parsing.pdf_parser import PdfParser, PdfParserConfig


class _FakeOcrEngine:
    """Mimics the engine interface. ``is_ocr_required`` returns True for
    short text so the parser classifies the page as OCR-required."""

    def __init__(self, available: bool) -> None:
        self._available = available

    def is_available(self) -> bool:
        return self._available

    def is_ocr_required(self, text: str, threshold: float = 0.1) -> bool:
        return len(text.strip()) < 200

    def process_pdf_page(
        self, _image_bytes: bytes, page_num: int, _language: str | None
    ) -> Any:
        return SimpleNamespace(
            text=f"OCR-text-{page_num}",
            confidence=0.95,
            language="en",
        )


class _FakePage:
    def __init__(self, text: str) -> None:
        self._text = text

    def extract_text(self) -> str:
        return self._text

    def to_image(self) -> Any:
        class _Image:
            def save(self, buf: io.BytesIO, format: str) -> None:
                buf.write(b"\x89PNG")
        return _Image()


class _FakePdf:
    def __init__(self, pages: List[str]) -> None:
        self.pages = [_FakePage(p) for p in pages]
        self.metadata = {}

    def __iter__(self):  # pragma: no cover - debug helper
        return iter(self.pages)

    def __enter__(self) -> "_FakePdf":
        return self

    def __exit__(self, *_exc: object) -> None:
        return None


def _install_fake_pdf(monkeypatch: pytest.MonkeyPatch, pages: List[str]) -> None:
    class _FakePdfPlumber:
        @staticmethod
        def open(_file: io.BytesIO) -> Any:
            return _FakePdf(pages)

    monkeypatch.setattr("docintel_api.modules.parsing.pdf_parser.pdfplumber", _FakePdfPlumber)


def test_ocr_required_is_set_when_text_is_empty_and_ocr_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_fake_pdf(monkeypatch, ["", ""])
    parser = PdfParser(PdfParserConfig(ocr_threshold=0.1))
    monkeypatch.setattr(parser, "_get_ocr_engine", lambda: _FakeOcrEngine(available=False))

    result = parser.parse(b"fake", "scanned.pdf")
    assert result.ocr_required is True
    assert result.ocr_performed is False
    page_breaks = [el for el in result.elements if el.element_type == "page_break"]
    assert len(page_breaks) >= 1


def test_ocr_required_is_set_when_text_is_empty_and_ocr_available(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_fake_pdf(monkeypatch, ["", ""])
    parser = PdfParser(PdfParserConfig(ocr_threshold=0.1))
    monkeypatch.setattr(parser, "_get_ocr_engine", lambda: _FakeOcrEngine(available=True))

    result = parser.parse(b"fake", "scanned.pdf")
    assert result.ocr_required is True
    assert result.ocr_performed is True
    assert any("OCR-text-1" in (el.content or "") for el in result.elements)
