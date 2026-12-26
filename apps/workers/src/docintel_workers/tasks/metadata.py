"""Metadata worker — Comprehensive metadata extraction worker task.

Per Sprint 3: Celery worker for rich metadata extraction with retry logic.
Enhances the basic metadata extracted during upload with comprehensive analysis.
"""

from __future__ import annotations

import asyncio
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any, Optional

from sqlalchemy import select

from docintel_api.kernel.db.tenant import TenantContext, tenant_context_async
from docintel_api.kernel.log import get_logger
from docintel_api.modules.documents.models import Document, DocumentVersion
from docintel_api.modules.ingest.models import FileMetadata, ProcessingJob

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
    """Retryable error (network blip, DB deadlock, etc.)."""


class PermanentError(Exception):
    """Non-retryable error (e.g., corrupt data)."""


def _get_session_factory() -> Any:
    """Return the API's async session factory."""
    from docintel_api.kernel.db.session import get_session_factory

    return get_session_factory()


# Per-task async engine — same rationale as ingest.py. Each Celery
# prefork task gets its own engine on the worker's current event loop
# and disposes it on exit to avoid cross-loop Future errors.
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


# Lazy import at module level too — `session_scope` is the right async
# context manager for workers. See ingest.py for the full rationale.
_session_scope_fn = None


def session_scope_fn():
    global _session_scope_fn
    if _session_scope_fn is None:
        from docintel_api.kernel.db.session import session_scope

        _session_scope_fn = session_scope
    return _session_scope_fn()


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
    own event loop without the closure-write trap.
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
    name="docintel_workers.tasks.parsing.extract_rich_metadata",
    autoretry_for=(TransientError,),
    retry_backoff=True,
    retry_backoff_max=300,
    retry_jitter=True,
    acks_late=True,
    **RETRY_KWARGS,
)
def extract_rich_metadata(self: Any, document_id: str, version_id: str) -> dict[str, Any]:
    """Extract rich metadata from parsed document.

    This task:
    1. Retrieves parsed content from previous tasks
    2. Extracts comprehensive metadata
    3. Computes document statistics
    4. Updates document with enriched metadata

    Args:
        document_id: Document UUID as string
        version_id: Document version UUID as string

    Returns:
        Dict with metadata extraction results

    Raises:
        PermanentError: For non-retryable errors (corrupt data)
        TransientError: For retryable errors (DB issues)
    """
    async def _resolve_org_id() -> Optional[uuid.UUID]:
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
            await _mark_job(session, "metadata", document_id, "running")

            try:
                # Get parsed content
                stmt = select(FileMetadata).where(
                    FileMetadata.document_id == doc.id,
                    FileMetadata.version_id == ver.id,
                    FileMetadata.kind == "parsed_content",
                )
                result = await session.execute(stmt)
                parsed_content = result.scalar_one_or_none()

                if not parsed_content:
                    raise PermanentError("Parsed content not found - run parse task first")

                raw_text = parsed_content.value.get("raw_text", "")
                elements = parsed_content.value.get("elements", [])

                # Extract rich metadata using parsing module
                from docintel_api.modules.parsing.parsers import ParseResult, DocumentMetadata
                from docintel_api.modules.parsing.metadata import MetadataExtractor

                # Create a synthetic ParseResult for metadata extraction
                synthetic_result = ParseResult(
                    elements=[],
                    metadata=DocumentMetadata(
                        title=doc.title,
                        # Document has no `author` column; fall back to the
                        # `document_metadata` JSONB or "" if absent.
                        author=(doc.document_metadata or {}).get("author", ""),
                        language=doc.language,
                        page_count=doc.page_count,
                        mime_type=doc.mime_type,
                        file_size=doc.size_bytes,
                        checksum_sha256=doc.checksum_sha256,
                    ),
                    parser_name=ver.parser or "unknown",
                    raw_text=raw_text,
                )

                # Extract and enrich metadata
                metadata_extractor = MetadataExtractor()
                enriched_metadata = metadata_extractor.extract_and_enrich(synthetic_result)

                # Convert to dictionary
                metadata_dict = metadata_extractor.to_metadata_dict(enriched_metadata)

                # Store rich metadata
                rich_metadata = FileMetadata(
                    id=uuid.uuid7(),
                    org_id=doc.org_id,
                    document_id=doc.id,
                    version_id=ver.id,
                    kind="rich_metadata",
                    key=None,
                    value=metadata_dict,
                    source="metadata_worker",
                )
                session.add(rich_metadata)

                # Update document with enriched metadata
                if metadata_dict.get("title") and not doc.title:
                    doc.title = metadata_dict["title"]

                if metadata_dict.get("author") and not getattr(doc, "author", None):
                    # `Document` schema has no `author` column; store in the
                    # `document_metadata` JSONB field instead. (Schema
                    # migration is tracked separately.)
                    doc.document_metadata = {
                        **(doc.document_metadata or {}),
                        "author": metadata_dict["author"],
                    }

                if metadata_dict.get("language") and not doc.language:
                    doc.language = metadata_dict["language"]

                if metadata_dict.get("page_count") and not doc.page_count:
                    doc.page_count = metadata_dict["page_count"]

                # Update document metadata JSONB with custom fields
                if "custom" in metadata_dict:
                    doc.document_metadata.update(metadata_dict["custom"])

                # Store computed statistics
                stats_metadata = FileMetadata(
                    id=uuid.uuid7(),
                    org_id=doc.org_id,
                    document_id=doc.id,
                    version_id=ver.id,
                    kind="statistics",
                    key=None,
                    value={
                        "word_count": metadata_dict.get("word_count", 0),
                        "character_count": metadata_dict.get("character_count", 0),
                        "sentence_count": metadata_dict.get("sentence_count", 0),
                        "paragraph_count": metadata_dict.get("paragraph_count", 0),
                        "reading_time_minutes": metadata_dict.get("reading_time_minutes", 0),
                        "has_tables": metadata_dict.get("has_tables", False),
                        "has_images": metadata_dict.get("has_images", False),
                        "has_headings": metadata_dict.get("has_headings", False),
                    },
                    source="metadata_worker",
                )
                session.add(stats_metadata)

                # Store keywords
                if metadata_dict.get("extracted_keywords"):
                    keywords_metadata = FileMetadata(
                        id=uuid.uuid7(),
                        org_id=doc.org_id,
                        document_id=doc.id,
                        version_id=ver.id,
                        kind="keywords",
                        key=None,
                        value={
                            "keywords": metadata_dict["extracted_keywords"],
                            "source": "auto_extracted",
                        },
                        source="metadata_worker",
                    )
                    session.add(keywords_metadata)

                # Store summary if available
                if metadata_dict.get("content_summary"):
                    summary_metadata = FileMetadata(
                        id=uuid.uuid7(),
                        org_id=doc.org_id,
                        document_id=doc.id,
                        version_id=ver.id,
                        kind="summary",
                        key=None,
                        value={
                            "summary": metadata_dict["content_summary"],
                            "source": "auto_generated",
                        },
                        source="metadata_worker",
                    )
                    session.add(summary_metadata)

                # Mark job as succeeded
                await _mark_job(session, "metadata", document_id, "succeeded")

                await session.commit()

                logger.info(
                    "rich_metadata_extracted",
                    document_id=document_id,
                    version_id=version_id,
                    word_count=metadata_dict.get("word_count", 0),
                    language=metadata_dict.get("language"),
                )

                return {
                    "document_id": document_id,
                    "version_id": version_id,
                    "word_count": metadata_dict.get("word_count", 0),
                    "character_count": metadata_dict.get("character_count", 0),
                    "language": metadata_dict.get("language"),
                    "keywords_count": len(metadata_dict.get("extracted_keywords", [])),
                    "has_summary": bool(metadata_dict.get("content_summary")),
                }

            except PermanentError:
                # Mark job as failed (permanent)
                await _mark_job(session, "metadata", document_id, "failed", error=str(PermanentError))
                await session.commit()
                raise

            except Exception as exc:
                # Mark job as failed (will retry if transient)
                error_msg = str(exc)
                await _mark_job(session, "metadata", document_id, "failed", error=error_msg)
                await session.commit()

                # Determine if error is transient
                if "database" in error_msg.lower() or "db" in error_msg.lower() or "connection" in error_msg.lower():
                    raise TransientError(f"Transient metadata error: {exc}") from exc
                else:
                    raise PermanentError(f"Permanent metadata error: {exc}") from exc

    return asyncio.run(_within_tenant(_run, _resolve_org_id))


def on_failure(self: Any, exc: BaseException, task_id: str, args: tuple, kwargs: dict, einfo: Any) -> None:  # noqa: D401
    """Celery signal — promote terminal failures to DLQ."""
    from docintel_workers.celery_app import dlq_for

    payload = {"args": [str(a) for a in args], "kwargs": {k: str(v) for k, v in kwargs.items()}}
    dlq_for(self.name, payload, str(exc))


__all__ = ["extract_rich_metadata"]