"""Pure-Python validators + helpers for the ingest module.

These are intentionally side-effect-free so they're easy to unit-test and can
be reused from both the API route and the Celery workers.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Optional

from docintel_api.kernel.errors import (
    UnsupportedMimeType,
    UploadTooLarge,
    ValidationFailed,
)

# ----------------------------------------------------------------------
# MIME allow-list — Sprint 2 scope (per brief):
#   PDF, DOCX, TXT, Markdown, PPTX, XLSX, Images (store only).
#
# We accept both the canonical mime + the OS-reported mime when they
# disagree (e.g. `application/zip` vs `application/vnd.openxmlformats-...`).
# ----------------------------------------------------------------------

EXTENSION_TO_MIMES: dict[str, frozenset[str]] = {
    "pdf": frozenset({"application/pdf"}),
    "docx": frozenset(
        {
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "application/zip",  # DOCX is a ZIP container; some clients send this.
        }
    ),
    "txt": frozenset({"text/plain"}),
    "md": frozenset({"text/markdown", "text/x-markdown", "text/plain"}),
    "markdown": frozenset({"text/markdown", "text/x-markdown", "text/plain"}),
    "pptx": frozenset(
        {
            "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            "application/zip",
        }
    ),
    "xlsx": frozenset(
        {
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "application/zip",
        }
    ),
    # Images — stored only; OCR is out of scope.
    "png": frozenset({"image/png"}),
    "jpg": frozenset({"image/jpeg"}),
    "jpeg": frozenset({"image/jpeg"}),
    "gif": frozenset({"image/gif"}),
    "webp": frozenset({"image/webp"}),
    "svg": frozenset({"image/svg+xml"}),
}

ACCEPTED_EXTENSIONS = frozenset(EXTENSION_TO_MIMES.keys())

# Build the inverse mapping: mime -> set of accepted extensions.
MIME_TO_EXTENSIONS: dict[str, frozenset[str]] = {}
for ext, mimes in EXTENSION_TO_MIMES.items():
    for m in mimes:
        existing = MIME_TO_EXTENSIONS.get(m)
        MIME_TO_EXTENSIONS[m] = (
            (existing | {ext}) if existing is not None else frozenset({ext})
        )

# ----------------------------------------------------------------------
# Size cap (per the brief: ≤ 250 MB default; we let per-org cap override).
# ----------------------------------------------------------------------

DEFAULT_MAX_BYTES = 250 * 1024 * 1024  # 250 MiB

# Filename sanity (basic; full sanitisation lands in Sprint 11+).
_FILENAME_RE = re.compile(r"^[A-Za-z0-9._\- ()]{1,255}$")

_SHA256_HEX_RE = re.compile(r"^[0-9a-fA-F]{64}$")


@dataclass(frozen=True, slots=True)
class MimeVerdict:
    """Outcome of `validate_mime_and_size`."""

    extension: str
    mime_type: str


def validate_filename(filename: str) -> str:
    """Sanity-check a filename. Raises `ValidationFailed` on illegal chars."""
    if not filename or not _FILENAME_RE.match(filename):
        raise ValidationFailed(
            f"filename contains illegal characters or is empty (filename={filename!r})"
        )
    return filename


def extension_from_filename(filename: str) -> str:
    """Return the lowercased extension (without the dot), or '' if none."""
    if "." not in filename:
        return ""
    ext = filename.rsplit(".", 1)[-1].lower()
    # Reject sneaky 'tar.gz' style double extensions — only the final segment matters.
    return ext


def validate_mime_and_size(
    *,
    filename: str,
    mime_type: str,
    size_bytes: int,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> MimeVerdict:
    """Validate (extension, mime) match and enforce size cap.

    Raises:
      `UnsupportedMimeType` (415) when the extension/mime pair is rejected.
      `UploadTooLarge` (413) when the size exceeds the cap.
      `ValidationFailed` (400) for malformed inputs.
    """
    if size_bytes <= 0:
        raise ValidationFailed(
            f"size_bytes must be positive (size_bytes={size_bytes})"
        )
    if size_bytes > max_bytes:
        raise UploadTooLarge(
            f"size_bytes ({size_bytes}) exceeds limit ({max_bytes}) "
            f"(size_bytes={size_bytes}; max={max_bytes})"
        )

    validate_filename(filename)
    ext = extension_from_filename(filename)
    if ext not in ACCEPTED_EXTENSIONS:
        raise UnsupportedMimeType(
            f"Unsupported file extension: {ext!r} "
            f"(filename={filename!r}; extension={ext!r})"
        )

    accepted_mimes = EXTENSION_TO_MIMES[ext]
    if mime_type.lower() not in {m.lower() for m in accepted_mimes}:
        raise UnsupportedMimeType(
            f"MIME {mime_type!r} does not match extension {ext!r} "
            f"(filename={filename!r}; mime={mime_type!r})"
        )

    return MimeVerdict(extension=ext, mime_type=mime_type.lower())


def validate_sha256_hex(sha256_hex: str) -> bytes:
    """Parse a hex SHA-256 string into raw 32 bytes.

    Raises `ValidationFailed` when the input is malformed.
    """
    if not _SHA256_HEX_RE.match(sha256_hex):
        raise ValidationFailed(
            f"checksum_sha256 must be a 64-char hex string "
            f"(len={len(sha256_hex) if sha256_hex else 0})"
        )
    return bytes.fromhex(sha256_hex.lower())


def compute_sha256_hex(blob: bytes) -> str:
    """SHA-256 hex digest. Convenience for workers + tests."""
    return hashlib.sha256(blob).hexdigest()


def object_key_for(
    *,
    org_id: uuid_lib_uuid,
    document_id: uuid_lib_uuid,
    version: int,
    filename: str,
) -> str:
    """Build the canonical S3 key for a version's bytes.

    Layout: `org/{org_id}/documents/{doc_id}/v{n}/{filename}`.

    The filename is sanitised to drop path separators; callers should
    additionally call `validate_filename()` before this.
    """
    safe = filename.replace("/", "_").replace("\\", "_").replace("..", "_")
    return f"org/{org_id}/documents/{document_id}/v{version}/{safe}"


# Late import to keep this module dependency-free at import time.
import uuid as uuid_lib_uuid  # noqa: E402

__all__ = [
    "ACCEPTED_EXTENSIONS",
    "DEFAULT_MAX_BYTES",
    "EXTENSION_TO_MIMES",
    "MIME_TO_EXTENSIONS",
    "MimeVerdict",
    "compute_sha256_hex",
    "extension_from_filename",
    "object_key_for",
    "validate_filename",
    "validate_mime_and_size",
    "validate_sha256_hex",
]