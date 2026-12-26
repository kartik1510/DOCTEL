"""Unit tests — MimeValidator (pure logic, no DB).

Per Sprint 2 brief: PDF, DOCX, TXT, Markdown, PPTX, XLSX, Images.
Validate: size, extension, MIME type, checksum.
"""

from __future__ import annotations

import pytest

from docintel_api.kernel.errors import UnsupportedMimeType, UploadTooLarge, ValidationFailed
from docintel_api.modules.ingest.validators import (
    ACCEPTED_EXTENSIONS,
    DEFAULT_MAX_BYTES,
    compute_sha256_hex,
    extension_from_filename,
    object_key_for,
    validate_filename,
    validate_mime_and_size,
    validate_sha256_hex,
)


# ----------------------------------------------------------------------
# Extension + filename
# ----------------------------------------------------------------------


def test_extension_from_filename_lowercases() -> None:
    assert extension_from_filename("Spec.PDF") == "pdf"
    assert extension_from_filename("Quarterly.Report.DOCX") == "docx"


def test_extension_from_filename_no_dot() -> None:
    assert extension_from_filename("README") == ""


def test_extension_from_filename_only_last_segment() -> None:
    assert extension_from_filename("archive.tar.gz") == "gz"
    assert "gz" not in ACCEPTED_EXTENSIONS


def test_validate_filename_accepts_basic() -> None:
    validate_filename("quarterly_report.pdf")
    validate_filename("notes.md")
    validate_filename("file with spaces.docx")


def test_validate_filename_rejects_path_separators() -> None:
    with pytest.raises(ValidationFailed):
        validate_filename("../etc/passwd")
    with pytest.raises(ValidationFailed):
        validate_filename("dir/file.pdf")
    with pytest.raises(ValidationFailed):
        validate_filename("dir\\file.pdf")


# ----------------------------------------------------------------------
# MIME / size validation
# ----------------------------------------------------------------------


def test_validate_pdf() -> None:
    v = validate_mime_and_size(
        filename="spec.pdf", mime_type="application/pdf", size_bytes=1024
    )
    assert v.extension == "pdf"
    assert v.mime_type == "application/pdf"


def test_validate_docx_canonical_mime() -> None:
    validate_mime_and_size(
        filename="report.docx",
        mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        size_bytes=2048,
    )


def test_validate_docx_zip_mime() -> None:
    """Some clients send the underlying ZIP mime for Office docs."""
    validate_mime_and_size(
        filename="report.docx", mime_type="application/zip", size_bytes=2048
    )


def test_validate_pptx() -> None:
    validate_mime_and_size(
        filename="deck.pptx",
        mime_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        size_bytes=4096,
    )


def test_validate_xlsx() -> None:
    validate_mime_and_size(
        filename="sheet.xlsx",
        mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        size_bytes=4096,
    )


def test_validate_text_plain() -> None:
    validate_mime_and_size(filename="notes.txt", mime_type="text/plain", size_bytes=10)


def test_validate_markdown_mime() -> None:
    validate_mime_and_size(
        filename="README.md", mime_type="text/markdown", size_bytes=10
    )


def test_validate_markdown_extension() -> None:
    validate_mime_and_size(
        filename="guide.markdown", mime_type="text/markdown", size_bytes=10
    )


def test_validate_image_png() -> None:
    validate_mime_and_size(filename="logo.png", mime_type="image/png", size_bytes=1024)


def test_validate_image_jpeg() -> None:
    validate_mime_and_size(
        filename="photo.jpg", mime_type="image/jpeg", size_bytes=2048
    )


def test_validate_rejects_unknown_extension() -> None:
    with pytest.raises(UnsupportedMimeType):
        validate_mime_and_size(
            filename="app.exe", mime_type="application/octet-stream", size_bytes=100
        )


def test_validate_rejects_mime_extension_mismatch() -> None:
    """Filename ends in .pdf but mime says it's a PNG."""
    with pytest.raises(UnsupportedMimeType):
        validate_mime_and_size(
            filename="file.pdf", mime_type="image/png", size_bytes=100
        )


def test_validate_rejects_zero_size() -> None:
    with pytest.raises(ValidationFailed):
        validate_mime_and_size(
            filename="empty.pdf", mime_type="application/pdf", size_bytes=0
        )


def test_validate_rejects_oversize() -> None:
    with pytest.raises(UploadTooLarge):
        validate_mime_and_size(
            filename="huge.pdf",
            mime_type="application/pdf",
            size_bytes=DEFAULT_MAX_BYTES + 1,
        )


def test_validate_respects_custom_max() -> None:
    """Custom per-org cap overrides default."""
    with pytest.raises(UploadTooLarge):
        validate_mime_and_size(
            filename="ok.pdf",
            mime_type="application/pdf",
            size_bytes=1000,
            max_bytes=500,
        )
    # 500 fits.
    validate_mime_and_size(
        filename="ok.pdf", mime_type="application/pdf", size_bytes=500, max_bytes=500
    )


# ----------------------------------------------------------------------
# Checksum
# ----------------------------------------------------------------------


def test_validate_sha256_hex_accepts_valid() -> None:
    hex64 = "0" * 64
    raw = validate_sha256_hex(hex64)
    assert raw == b"\x00" * 32


def test_validate_sha256_hex_accepts_uppercase() -> None:
    hex64 = "A" * 64
    raw = validate_sha256_hex(hex64)
    assert len(raw) == 32


def test_validate_sha256_hex_rejects_too_short() -> None:
    with pytest.raises(ValidationFailed):
        validate_sha256_hex("aabb")


def test_validate_sha256_hex_rejects_non_hex() -> None:
    with pytest.raises(ValidationFailed):
        validate_sha256_hex("g" * 64)


def test_compute_sha256_hex() -> None:
    h = compute_sha256_hex(b"hello")
    assert len(h) == 64
    assert h == "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824"


# ----------------------------------------------------------------------
# Object key
# ----------------------------------------------------------------------


def test_object_key_for_format() -> None:
    import uuid

    key = object_key_for(
        org_id=uuid.UUID("00000000-0000-0000-0000-000000000001"),
        document_id=uuid.UUID("00000000-0000-0000-0000-000000000002"),
        version=3,
        filename="spec.pdf",
    )
    assert key == "org/00000000-0000-0000-0000-000000000001/documents/00000000-0000-0000-0000-000000000002/v3/spec.pdf"


def test_object_key_for_sanitises_slashes() -> None:
    import uuid

    key = object_key_for(
        org_id=uuid.UUID(int=0),
        document_id=uuid.UUID(int=0),
        version=1,
        filename="../etc/passwd",
    )
    # We replace `/` and `..` to keep S3 keys safe.
    assert "/" not in key.split("/v1/")[1]  # filename segment has no slashes
    assert ".." not in key.split("/v1/")[1]