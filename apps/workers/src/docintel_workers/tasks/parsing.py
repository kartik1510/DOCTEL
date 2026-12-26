"""Parser worker — Document parsing worker task.

Per Sprint 3: Celery worker for document parsing with retry logic and error handling.
Implements the parse stage of the processing pipeline.
"""

from __future__ import annotations

import asyncio
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

from docintel_api.kernel.db.tenant import TenantContext, tenant_context_async
from docintel_api.kernel.log import get_logger
from docintel_api.kernel.s3.client import get_s3_client
from docintel_api.modules.documents.models import Document, DocumentVersion
from docintel_api.modules.documents.services import DocumentService
from docintel_api.modules.ingest.models import ProcessingJob
from docintel_api.modules.parsing import ParserFactory
from docintel_api.modules.parsing.normalizer import (
    DocumentNormalizer,
    NormalizationResult,
)
from sqlalchemy import select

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
    "countdown": 10,  # 10s base; backoff is exponential
}


class TransientError(Exception):
    """Retryable error (network blip, S3 5xx, DB deadlock, etc.)."""


class PermanentError(Exception):
    """Non-retryable error (e.g., unsupported file type)."""


def _get_session_factory() -> Any:
    """Return the API's async session factory."""
    from docintel_api.kernel.db.session import get_session_factory

    return get_session_factory()


# Per-task async engine — see ingest.py for the full rationale. Same
# pattern: each Celery prefork task gets its own engine+sessionmaker on
# the worker's current event loop and disposes it on exit.
_worker_engine = None


def _new_worker_engine():
    from docintel_api.kernel.db.session import (
        create_async_engine_from_settings,
    )
    from docintel_api.kernel.settings import get_settings
    from sqlalchemy.ext.asyncio import async_sessionmaker

    s = get_settings()
    engine = create_async_engine_from_settings(s)
    return engine, async_sessionmaker(
        bind=engine, expire_on_commit=False, autoflush=False
    )


@asynccontextmanager
async def _worker_session():
    engine, sessionmaker = _new_worker_engine()
    async with sessionmaker() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()
            await engine.dispose()


def _get_s3() -> Any:
    """Get S3 client."""

    return get_s3_client()


async def _mark_job(
    session: Any,
    job_type: str,
    document_id: str,
    status: str,
    error: str | None = None,
) -> None:
    """Update the most recent processing_jobs row for this (type, document)."""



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
    org_id_or_resolver: Any | uuid.UUID | None,
) -> Any:
    """Run an async coroutine factory within a TenantContext (RLS guard).

    `org_id_or_resolver` may be a UUID or an async no-arg callable that
    returns the UUID. Callers should pass a resolver so the DB lookup
    happens inside the worker's own event loop without closure-write
    issues (Python's local-variable rules silently shadow outer
    assignments in nested functions).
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
    name="docintel_workers.tasks.parsing.parse_document",
    autoretry_for=(TransientError,),
    retry_backoff=True,
    retry_backoff_max=300,
    retry_jitter=True,
    acks_late=True,
    **RETRY_KWARGS,
)
def parse_document(self: Any, document_id: str, version_id: str) -> dict[str, Any]:
    """Parse document content and extract structured information.

    This task:
    1. Downloads the file from S3
    2. Selects appropriate parser based on MIME type
    3. Parses the document content
    4. Normalizes the result
    5. Updates document metadata

    Args:
        document_id: Document UUID as string
        version_id: Document version UUID as string

    Returns:
        Dict with parsing results

    Raises:
        PermanentError: For non-retryable errors (unsupported file type)
        TransientError: For retryable errors (network issues, temporary failures)
    """
    async def _resolve_org_id() -> uuid.UUID | None:
        async with _worker_session() as session:  # type: ignore[misc]
            doc = await session.get(Document, uuid.UUID(document_id))
            return doc.org_id if doc else None

    async def _run() -> dict[str, Any]:
        async with _worker_session() as session:  # type: ignore[misc]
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
            await _mark_job(session, "parse", document_id, "running")

            try:
                # Download file from S3
                s3 = _get_s3()
                sync_client = s3.sync_client()

                bucket = "ekos-raw"
                key = ver.object_key
                if not key:
                    raise PermanentError(f"Version {version_id} has no object_key")

                logger.info(
                    "parse_document_downloading",
                    document_id=document_id,
                    version_id=version_id,
                    bucket=bucket,
                    key=key,
                )

                response = sync_client.get_object(Bucket=bucket, Key=key)
                file_bytes = response["Body"].read()

                # Select parser
                mime_type = ver.mime_type or doc.mime_type
                filename = doc.filename or f"document.{version_id}"

                try:
                    parser = ParserFactory.get_parser(mime_type, filename)
                except ValueError as exc:
                    raise PermanentError(f"No parser available for {mime_type}: {exc}") from exc

                logger.info(
                    "parse_document_parser_selected",
                    document_id=document_id,
                    parser=parser.parser_name,
                    mime_type=mime_type,
                )

                # Parse document
                parse_result = parser.parse(file_bytes, filename)

                logger.info(
                    "parse_document_parsed",
                    document_id=document_id,
                    elements_count=len(parse_result.elements),
                    ocr_required=parse_result.ocr_required,
                    ocr_performed=parse_result.ocr_performed,
                )

                # Normalize document
                normalizer = DocumentNormalizer()
                normalization_result: NormalizationResult = normalizer.normalize(
                    parse_result,
                    doc.id,
                    ver.id,
                )

                if not normalization_result.success:
                    raise PermanentError(
                        f"Document normalization failed: {normalization_result.error_message}"
                    )

                normalized_doc = normalization_result.normalized_document

                # Update document metadata
                doc.title = normalized_doc.metadata.get("title") or doc.title
                if getattr(doc, "author", None) is None or normalized_doc.metadata.get("author"):
                    # `Document` doesn't have an `author` column per the
                    # current schema; fall back to `document_metadata` JSONB
                    # if the parser surfaced authorship.
                    auth = normalized_doc.metadata.get("author")
                    if auth:
                        doc.document_metadata = {
                            **(doc.document_metadata or {}),
                            "author": auth,
                        }
                doc.language = normalized_doc.metadata.get("language") or doc.language
                doc.page_count = normalized_doc.metadata.get("page_count") or doc.page_count
                doc.mime_type = normalized_doc.metadata.get("mime_type") or doc.mime_type
                doc.size_bytes = normalized_doc.metadata.get("file_size") or doc.size_bytes

                # Update version metadata
                ver.parser = normalized_doc.parser_info.get("name")
                ver.parser_version = normalized_doc.parser_info.get("version")
                ver.page_count = normalized_doc.metadata.get("page_count") or ver.page_count

                ocr_required = bool(
                    normalized_doc.parser_info.get("ocr_required")
                )
                ocr_performed = bool(
                    normalized_doc.parser_info.get("ocr_performed")
                )
                if ocr_required and not ocr_performed:
                    doc.error_reason = (
                        "OCR is required but unavailable. Install the worker OCR "
                        "extra and reprocess this document."
                    )

                # Store normalized document in file_metadata
                from docintel_api.modules.ingest.models import FileMetadata

                # Store parsed content
                content_metadata = FileMetadata(
                    id=uuid.uuid7(),
                    org_id=doc.org_id,
                    document_id=doc.id,
                    version_id=ver.id,
                    kind="parsed_content",
                    key=None,
                    value={
                        "elements": normalized_doc.elements,
                        "raw_text": normalized_doc.raw_text,
                        "element_count": len(normalized_doc.elements),
                        "ocr_required": bool(
                            normalized_doc.parser_info.get("ocr_required")
                        ),
                        "ocr_performed": bool(
                            normalized_doc.parser_info.get("ocr_performed")
                        ),
                    },
                    source="parser",
                )
                session.add(content_metadata)

                # Store layout structure
                layout_metadata = FileMetadata(
                    id=uuid.uuid7(),
                    org_id=doc.org_id,
                    document_id=doc.id,
                    version_id=ver.id,
                    kind="layout_structure",
                    key=None,
                    value=normalized_doc.layout_structure,
                    source="parser",
                )
                session.add(layout_metadata)

                # Store enriched metadata
                enriched_metadata = FileMetadata(
                    id=uuid.uuid7(),
                    org_id=doc.org_id,
                    document_id=doc.id,
                    version_id=ver.id,
                    kind="enriched_metadata",
                    key=None,
                    value=normalized_doc.enriched_metadata,
                    source="parser",
                )
                session.add(enriched_metadata)

                # Store quality metrics
                quality_metadata = FileMetadata(
                    id=uuid.uuid7(),
                    org_id=doc.org_id,
                    document_id=doc.id,
                    version_id=ver.id,
                    kind="quality_metrics",
                    key=None,
                    value={
                        "quality_score": normalized_doc.quality_score,
                        "parser_info": normalized_doc.parser_info,
                        "warnings": normalized_doc.processing_warnings,
                    },
                    source="parser",
                )
                session.add(quality_metadata)

                doc_svc = DocumentService(session, actor_id=None)
                if ocr_required and not ocr_performed:
                    try:
                        if doc.status != "failed":
                            await doc_svc.update_status(
                                doc.id,
                                "failed",
                                reason="ocr_required_unavailable",
                                actor_type="system",
                            )
                    except Exception as exc:
                        logger.warning(
                            "ocr_required_status_transition_failed",
                            document_id=document_id,
                            error=str(exc),
                        )
                    await _mark_job(
                        session,
                        "parse",
                        document_id,
                        "failed",
                        error=doc.error_reason,
                    )
                    await session.commit()
                    return {
                        "document_id": document_id,
                        "version_id": version_id,
                        "parser": normalized_doc.parser_info.get("name"),
                        "quality_score": normalized_doc.quality_score,
                        "element_count": len(normalized_doc.elements),
                        "ocr_required": True,
                        "ocr_performed": False,
                        "status": "failed",
                    }

                # Update document status if quality is acceptable. The
                # state machine requires a progressive walk:
                #   queued → scanning → metadata_extracted → ready
                # attempt each step in order; tolerate idempotent
                # transitions where the state machine rejects (e.g. we
                # land on ``ready`` after the parse and the follow-on
                # ``index_document`` task is the one that finalises).
                for next_status, reason in (
                    ("scanning", "parse_started"),
                    ("metadata_extracted", "parse_metadata_extracted"),
                    (
                        "ready"
                        if normalizer.is_quality_acceptable(normalized_doc.quality_score)
                        else "ready",
                        "parse_complete"
                        if normalizer.is_quality_acceptable(normalized_doc.quality_score)
                        else "parse_complete_low_quality",
                    ),
                ):
                    try:
                        await doc_svc.update_status(
                            doc.id,
                            next_status,
                            reason=reason,
                            actor_type="system",
                        )
                        await session.commit()
                    except Exception as exc:
                        logger.info(
                            "parse_status_transition_skipped",
                            document_id=document_id,
                            from_status=doc.status,
                            to_status=next_status,
                            error=str(exc),
                        )

                # Mark job as succeeded
                await _mark_job(session, "parse", document_id, "succeeded")

                await session.commit()

                # Parsing is the durable handoff to knowledge indexing. Queue
                # the idempotent index task only after parsed_content commits,
                # so both local uploads and connector documents produce chunks
                # and non-zero embeddings without racing the parser transaction.
                try:
                    from docintel_workers.celery_app import app as celery_app

                    if celery_app is None:
                        raise RuntimeError("Celery app is unavailable")
                    celery_app.send_task(
                        "knowledge.index_document",
                        args=[document_id, version_id],
                        queue="knowledge",
                    )
                except Exception as exc:
                    logger.warning(
                        "knowledge_index_dispatch_failed",
                        document_id=document_id,
                        version_id=version_id,
                        error=str(exc),
                    )

                logger.info(
                    "parse_document_complete",
                    document_id=document_id,
                    version_id=version_id,
                    quality_score=normalized_doc.quality_score,
                )

                return {
                    "document_id": document_id,
                    "version_id": version_id,
                    "parser": normalized_doc.parser_info.get("name"),
                    "quality_score": normalized_doc.quality_score,
                    "element_count": len(normalized_doc.elements),
                    "ocr_performed": normalized_doc.parser_info.get("ocr_performed"),
                }

            except PermanentError:
                # Mark job as failed (permanent)
                await _mark_job(session, "parse", document_id, "failed", error=str(PermanentError))
                await session.commit()
                raise

            except Exception as exc:
                # Mark job as failed (will retry if transient)
                error_msg = str(exc)
                await _mark_job(session, "parse", document_id, "failed", error=error_msg)
                await session.commit()

                # Determine if error is transient
                if "S3" in error_msg or "network" in error_msg.lower() or "timeout" in error_msg.lower():
                    raise TransientError(f"Transient parsing error: {exc}") from exc
                raise PermanentError(f"Permanent parsing error: {exc}") from exc

    return asyncio.run(_within_tenant(_run, _resolve_org_id))


def on_failure(self: Any, exc: BaseException, task_id: str, args: tuple, kwargs: dict, einfo: Any) -> None:
    """Celery signal — promote terminal failures to DLQ."""
    from docintel_workers.celery_app import dlq_for

    payload = {"args": [str(a) for a in args], "kwargs": {k: str(v) for k, v in kwargs.items()}}
    dlq_for(self.name, payload, str(exc))


__all__ = ["parse_document"]
