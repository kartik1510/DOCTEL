"""OCR worker — OCR processing worker task.

Per Sprint 3: Celery worker for OCR processing with retry logic and confidence tracking.
Implements the OCR stage of the processing pipeline.
"""

from __future__ import annotations

import asyncio
import io
import uuid
from datetime import UTC, datetime
from typing import Any, Optional

from sqlalchemy import select

from docintel_api.kernel.db.tenant import TenantContext, tenant_context_async
from docintel_api.kernel.log import get_logger
from docintel_api.kernel.s3.client import get_s3_client
from docintel_api.modules.documents.models import Document, DocumentVersion
from docintel_api.modules.ingest.models import ProcessingJob
from docintel_api.modules.parsing.ocr import OcrEngine, get_ocr_engine

# We import Celery lazily so test discovery doesn't require a live broker.
try:
    from celery import shared_task  # type: ignore[import-not-found]
    from celery.exceptions import MaxRetriesExceededError  # type: ignore[import-not-found]

    _CELERY_AVAILABLE = True
except ImportError:  # pragma: no cover
    _CELERY_AVAILABLE = False

    def shared_task(*dargs: Any, **kwargs: Any):  # type: ignore[no-redef]
        """No-op shim for environments without Celery."""
        if dargs and callable(dargs[0]) and not kwargs:
            return dargs[0]

        def _decorator(fn: Any) -> Any:
            return fn

        return _decorator

    class MaxRetriesExceededError(Exception):  # type: ignore[no-redef, misc]
        pass


logger = get_logger(__name__)

RETRY_KWARGS = {
    "max_retries": 5,
    "countdown": 10,
}


class TransientError(Exception):
    """Retryable error (network blip, S3 5xx, DB deadlock, etc.)."""


class PermanentError(Exception):
    """Non-retryable error (e.g., corrupt file)."""


def _get_session_factory() -> Any:
    """Return the API's async session factory."""
    from docintel_api.kernel.db.session import get_session_factory

    return get_session_factory()


# Lazy import at module level too — `session_scope` is the right async
# context manager for workers (commits on clean exit, rolls back on
# exception). Defined as a global so task bodies can call it without
# re-importing on every invocation. The helper is named `session_scope_fn`
# to avoid shadowing the imported `session_scope` symbol (which would
# recurse).
_session_scope_fn = None


def session_scope_fn():
    """Return a fresh `session_scope()` async context manager."""
    global _session_scope_fn
    if _session_scope_fn is None:
        from docintel_api.kernel.db.session import session_scope

        _session_scope_fn = session_scope
    return _session_scope_fn()


def _get_s3() -> Any:
    """Get S3 client."""
    from docintel_api.kernel.s3.client import get_s3_client

    return get_s3_client()


async def _mark_job(
    session: Any,
    job_type: str,
    document_id: str,
    status: str,
    error: Optional[str] = None,
) -> None:
    """Update the most recent processing_jobs row for this (type, document)."""
    from datetime import datetime

    from sqlalchemy import select

    from docintel_api.modules.ingest.models import ProcessingJob

    stmt = (
        select(ProcessingJob)
        .where(
            ProcessingJob.document_id == uuid.UUID(document_id),
            ProcessingJob.job_type == job_type,
        )
        .order_by(ProcessingJob.created_at.desc())
        .limit(1)
    )
    result = await session.execute(stmt)
    job = result.scalar_one_or_none()
    if job is None:
        return

    now = datetime.now(UTC)
    job.status = status
    if status == "running" and job.started_at is None:
        job.started_at = now
    if status in {"succeeded", "failed", "dlq"}:
        job.finished_at = now
    if status == "running":
        job.attempts = (job.attempts or 0) + 1
    if error is not None:
        job.last_error = error
    await session.flush()


async def _within_tenant(
    coro_factory: Any,
    org_id_or_resolver: "Any | Optional[uuid.UUID]",
) -> Any:
    """Run an async coroutine factory within a TenantContext (RLS guard).

    Accepts a UUID or a no-arg callable that returns the UUID. Callers
    should pass a resolver so the DB lookup happens inside the worker's
    own event loop without the closure-write trap that broke the older
    `org_id: Optional = None` / `_within_tenant(_run, org_id)` pattern.
    """
    org_id = (
        await org_id_or_resolver()
        if callable(org_id_or_resolver)
        else org_id_or_resolver
    )
    if org_id is None:
        raise TransientError("org_id not resolved; will retry")

    async with tenant_context_async(TenantContext(org_id=org_id, actor_type="system")):
        return await coro_factory()


@shared_task(
    bind=True,
    name="docintel_workers.tasks.parsing.perform_ocr",
    autoretry_for=(TransientError,),
    retry_backoff=True,
    retry_backoff_max=300,
    retry_jitter=True,
    acks_late=True,
    **RETRY_KWARGS,
)
def perform_ocr(self: Any, document_id: str, version_id: str) -> dict[str, Any]:
    """Perform OCR on document pages that require it.

    This task:
    1. Checks if OCR is required (based on parse results)
    2. Downloads pages/images from S3
    3. Performs OCR using PaddleOCR
    4. Stores OCR results with confidence scores
    5. Updates document with OCR metadata

    Args:
        document_id: Document UUID as string
        version_id: Document version UUID as string

    Returns:
        Dict with OCR results

    Raises:
        PermanentError: For non-retryable errors (corrupt file, unsupported format)
        TransientError: For retryable errors (network issues, temporary failures)
    """
    async def _resolve_org_id() -> Optional[uuid.UUID]:
        async with session_scope_fn() as session:  # type: ignore[misc]
            doc = await session.get(Document, uuid.UUID(document_id))
            return doc.org_id if doc else None

    async def _run() -> dict[str, Any]:
        async with session_scope_fn() as session:  # type: ignore[misc]
            # Look up document and version
            doc = await session.get(Document, uuid.UUID(document_id))
            if doc is None:
                raise PermanentError(f"Document {document_id} not found")

            ver = await session.get(DocumentVersion, uuid.UUID(version_id))
            if ver is None or str(ver.document_id) != document_id:
                raise PermanentError(
                    f"Version {version_id} not found for document {document_id}"
                )

            # Mark job as running
            await _mark_job(session, "ocr", document_id, "running")

            try:
                # Check if OCR is required
                from docintel_api.modules.ingest.models import FileMetadata

                stmt = select(FileMetadata).where(
                    FileMetadata.document_id == doc.id,
                    FileMetadata.version_id == ver.id,
                    FileMetadata.kind == "parsed_content",
                )
                result = await session.execute(stmt)
                parsed_content = result.scalar_one_or_none()

                if not parsed_content:
                    raise PermanentError("Parsed content not found - run parse task first")

                ocr_required = parsed_content.value.get("ocr_required", False)

                if not ocr_required:
                    logger.info(
                        "ocr_not_required",
                        document_id=document_id,
                        version_id=version_id,
                    )

                    await _mark_job(session, "ocr", document_id, "succeeded")
                    await session.commit()

                    return {
                        "document_id": document_id,
                        "version_id": version_id,
                        "ocr_required": False,
                        "ocr_performed": False,
                    }

                # Download file from S3
                s3 = _get_s3()
                sync_client = s3.sync_client()

                bucket = "ekos-raw"
                key = ver.object_key
                if not key:
                    raise PermanentError(f"Version {version_id} has no object_key")

                logger.info(
                    "ocr_downloading",
                    document_id=document_id,
                    version_id=version_id,
                    bucket=bucket,
                    key=key,
                )

                response = sync_client.get_object(Bucket=bucket, Key=key)
                file_bytes = response["Body"].read()

                # Perform OCR — the engine is lazy and gracefully degrades
                # to a no-op when paddle is not installed on the host, so
                # a missing OCR dep never crashes the worker task.
                ocr_engine = get_ocr_engine()
                language_hint = doc.language or None

                # Determine if we need page-level OCR (PDF) or image OCR
                mime_type = ver.mime_type or doc.mime_type

                if ocr_engine is None or not ocr_engine.is_available():
                    logger.warning(
                        "ocr_engine_unavailable_skipping_task",
                        document_id=document_id,
                        mime_type=mime_type,
                    )
                    await _mark_job(session, "ocr", document_id, "succeeded")
                    await session.commit()
                    return {
                        "document_id": document_id,
                        "version_id": version_id,
                        "ocr_required": True,
                        "ocr_performed": False,
                        "skipped": "ocr_engine_unavailable",
                        "hint": (
                            "PaddleOCR is not installed in this worker. "
                            "Rebuild the image with `make install-ocr` or "
                            "install paddle extras locally."
                        ),
                    }

                if mime_type == "application/pdf":
                    # For PDF, we'll use the parser's OCR integration
                    # This is already handled in the parse task
                    logger.info(
                        "ocr_handled_by_parser",
                        document_id=document_id,
                        mime_type=mime_type,
                    )

                    await _mark_job(session, "ocr", document_id, "succeeded")
                    await session.commit()

                    return {
                        "document_id": document_id,
                        "version_id": version_id,
                        "ocr_required": True,
                        "ocr_performed": True,  # Handled by parser
                        "method": "parser_integrated",
                    }

                else:
                    # For images, perform direct OCR
                    try:
                        ocr_result = ocr_engine.process_image(file_bytes, language_hint=language_hint)

                        logger.info(
                            "ocr_completed",
                            document_id=document_id,
                            version_id=version_id,
                            confidence=ocr_result.confidence,
                            language=ocr_result.language,
                            text_length=len(ocr_result.text),
                        )

                        # Store OCR results
                        ocr_metadata = FileMetadata(
                            id=uuid.uuid7(),
                            org_id=doc.org_id,
                            document_id=doc.id,
                            version_id=ver.id,
                            kind="ocr_result",
                            key=None,
                            value={
                                "text": ocr_result.text,
                                "confidence": ocr_result.confidence,
                                "language": ocr_result.language,
                                "bboxes": ocr_result.bboxes,
                                "engine": "paddleocr",
                            },
                            source="ocr_worker",
                        )
                        session.add(ocr_metadata)

                        # Update document with OCR metadata
                        if ocr_result.language:
                            doc.language = ocr_result.language

                        # Update version with OCR engine info
                        ver.ocr_engine = "paddleocr"

                        # Mark job as succeeded
                        await _mark_job(session, "ocr", document_id, "succeeded")

                        await session.commit()

                        return {
                            "document_id": document_id,
                            "version_id": version_id,
                            "ocr_required": True,
                            "ocr_performed": True,
                            "confidence": ocr_result.confidence,
                            "language": ocr_result.language,
                            "text_length": len(ocr_result.text),
                        }

                    except Exception as exc:
                        logger.error(
                            "ocr_processing_failed",
                            document_id=document_id,
                            error=str(exc),
                        )
                        raise PermanentError(f"OCR processing failed: {exc}") from exc

            except PermanentError:
                # Mark job as failed (permanent)
                await _mark_job(session, "ocr", document_id, "failed", error=str(PermanentError))
                await session.commit()
                raise

            except Exception as exc:
                # Mark job as failed (will retry if transient)
                error_msg = str(exc)
                await _mark_job(session, "ocr", document_id, "failed", error=error_msg)
                await session.commit()

                # Determine if error is transient
                if "S3" in error_msg or "network" in error_msg.lower() or "timeout" in error_msg.lower():
                    raise TransientError(f"Transient OCR error: {exc}") from exc
                else:
                    raise PermanentError(f"Permanent OCR error: {exc}") from exc

    return asyncio.run(_within_tenant(_run, _resolve_org_id))


def on_failure(self: Any, exc: BaseException, task_id: str, args: tuple, kwargs: dict, einfo: Any) -> None:  # noqa: D401
    """Celery signal — promote terminal failures to DLQ."""
    from docintel_workers.celery_app import dlq_for

    payload = {"args": [str(a) for a in args], "kwargs": {k: str(v) for k, v in kwargs.items()}}
    dlq_for(self.name, payload, str(exc))


__all__ = ["perform_ocr"]