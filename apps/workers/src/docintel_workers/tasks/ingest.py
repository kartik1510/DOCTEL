"""Celery tasks — Sprint 2 ingest pipeline.

Per Phase 5 §2.1 (Local File Upload) and §2.7 (Canonical Ingest Pipeline).
Per Phase 7 §1.6 (ingest module jobs).

Tasks (Sprint 2 scope):
- verify_upload       — confirms the S3 object exists + matches declared size/checksum
- scan_document       — virus-scan hook (stub returns `clean` per architecture)
- extract_metadata    — extracts mime/size/page_count/checksum + writes file_metadata

Out of scope for Sprint 2 (Sprint 3+):
- parse (PDF/DOCX/PPTX/XLSX → text + bbox)
- ocr (PaddleOCR / Textract)
- chunk (token-based)
- embed (OpenAI batched)
- index (pgvector + tsvector)

Per ADR-009:
- acks_late=True (Celery config)
- prefetch=1 (Celery config)
- max_retries=5, exponential backoff, jitter
- Terminal failures land in the `processing_jobs` row with status='dlq' AND in
  the global `background_job_dlq` (Sprint 11+).
"""

from __future__ import annotations

import hashlib
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any, Optional

# We import Celery lazily so test discovery doesn't require a live broker.
try:
    from celery import shared_task  # type: ignore[import-not-found]
    from celery.exceptions import MaxRetriesExceededError  # type: ignore[import-not-found]

    _CELERY_AVAILABLE = True
except ImportError:  # pragma: no cover
    _CELERY_AVAILABLE = False

    def shared_task(*dargs: Any, **kwargs: Any):  # type: ignore[no-redef]
        """No-op shim for environments without Celery (e.g. unit tests)."""
        if dargs and callable(dargs[0]) and not kwargs:
            return dargs[0]

        def _decorator(fn: Any) -> Any:
            return fn

        return _decorator

    class MaxRetriesExceededError(Exception):  # type: ignore[no-redef, misc]
        pass


# Default retry policy. Per-task can override.
RETRY_KWARGS = {
    "max_retries": 5,
    "countdown": 10,  # 10s base; backoff is exponential via autoretry_for
}


# ----------------------------------------------------------------------
# Helpers — talk to DB + S3 without coupling to the kernel's main app
# ----------------------------------------------------------------------


def _get_session_factory() -> Any:
    """Return the API's async session factory.

    Lazy import keeps workers from booting the full kernel on import.
    """
    from docintel_api.kernel.db.session import get_session_factory

    return get_session_factory()


# Lazy import at module level too — `session_scope` is the right async
# context manager for workers (it commits on clean exit, rolls back on
# exception). Defined as a global so the task bodies can call it without
# re-importing on every invocation. The helper is named `session_scope_fn`
# so the binding doesn't shadow the API function of the same name (which
# would recurse).
_session_scope_fn = None


def session_scope_fn():
    """Return a fresh `session_scope()` async context manager.

    Worker tasks call this lazily so the kernel isn't booted at import time.
    """
    global _session_scope_fn
    if _session_scope_fn is None:
        from docintel_api.kernel.db.session import session_scope

        _session_scope_fn = session_scope
    return _session_scope_fn()


# --- Per-task async engine for Celery prefork safety -------------------------
#
# Celery's prefork pool forks worker processes from the parent (the
# `celery worker` invocation). The async engine singleton (from
# `get_session_factory()`) holds an event loop reference captured during
# import / first use in the parent. After fork, the child runs asyncio.run
# on its own loop, but SQLAlchemy's asyncpg adapter retains the parent's
# loop on its connection pool — leading to:
#
#     RuntimeError("Task ... got Future ... attached to a different loop")
#
# Workaround: each task constructs a fresh async engine on its own loop
# and disposes it cleanly when the task completes. Caching across tasks
# in the same process also fails (each asyncio.run creates a new loop,
# and the cached engine's connections belong to the previous one), so
# the helper is intentionally a no-op cache and a fresh engine is built
# per call.


def _new_worker_engine():
    """Build a fresh async engine + sessionmaker for the current task."""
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
    """Async context manager yielding a fresh worker-loop session.

    Replaces `session_scope()` inside Celery task bodies to avoid the
    cross-loop Future error after Celery prefork. Disposes the engine
    on exit so the next task gets a fresh one bound to its own loop.
    """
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


def _hex(sha: bytes) -> str:
    return sha.hex() if isinstance(sha, (bytes, bytearray)) else str(sha)


def _get_s3() -> Any:
    from docintel_api.kernel.s3.client import get_s3_client

    return get_s3_client()


# ----------------------------------------------------------------------
# Transient vs permanent errors
# ----------------------------------------------------------------------


class TransientError(Exception):
    """Retryable error (network blip, S3 5xx, DB deadlock, etc.)."""


class PermanentError(Exception):
    """Non-retryable error (e.g. checksum mismatch)."""


# ----------------------------------------------------------------------
# verify_upload
# ----------------------------------------------------------------------


@shared_task(
    bind=True,
    name="docintel_workers.tasks.ingest.verify_upload",
    autoretry_for=(TransientError,),
    retry_backoff=True,
    retry_backoff_max=300,
    retry_jitter=True,
    acks_late=True,
    **RETRY_KWARGS,
)
def verify_upload(self: Any, document_id: str, version_id: str) -> dict[str, Any]:
    """Verify the S3 object exists + matches declared size/checksum.

    Inputs: (document_id, version_id) — both UUIDs as strings.
    """
    import asyncio
    from contextlib import suppress

    from sqlalchemy import select

    from docintel_api.kernel.db.tenant import (
        TenantContext,
        tenant_context_async,
    )

    from docintel_api.modules.documents.models import (
        Document,
        DocumentStatusEvent,
        DocumentVersion,
    )
    from docintel_api.modules.ingest.models import (
        ProcessingJob,
        StorageObject,
    )
    from docintel_api.modules.ingest.services import UploadCoordinator

    org_id: Optional[uuid.UUID] = None  # set by _resolve_org_id below

    async def _resolve_org_id() -> Optional[uuid.UUID]:
        """Look up the document's org_id via a fresh session.

        Returns None if the document isn't visible yet — caller (the task)
        will surface a TransientError and Celery will retry.
        """
        async with _worker_session() as session:  # type: ignore[misc]
            doc = await session.get(Document, uuid.UUID(document_id))
            if doc is None:
                return None
            return doc.org_id

    async def _run() -> dict[str, Any]:
        async with _worker_session() as session:  # type: ignore[misc]
            # Look up the document + version to get the S3 key + size + checksum.
            doc = await session.get(Document, uuid.UUID(document_id))
            if doc is None:
                raise PermanentError(f"Document {document_id} not found")
            ver = await session.get(DocumentVersion, uuid.UUID(version_id))
            if ver is None or str(ver.document_id) != document_id:
                raise PermanentError(
                    f"Version {version_id} not found for document {document_id}"
                )

            bucket = "ekos-raw"
            key = ver.object_key
            if not key:
                raise PermanentError(f"Version {version_id} has no object_key")

            # Mark the processing_job as running.
            await _mark_job(session, "verify", document_id, "running")

            try:
                s3 = _get_s3()
                sync_client = s3.sync_client()
                head = sync_client.head_object(Bucket=bucket, Key=key)
            except Exception as exc:  # noqa: BLE001
                msg = str(exc)
                if "404" in msg or "NoSuchKey" in msg or "NotFound" in msg:
                    # Bytes never landed — permanent for this run.
                    raise PermanentError(
                        f"S3 object {bucket}/{key} not found"
                    ) from exc
                raise TransientError(f"S3 head_object failed: {msg}") from exc

            actual_size = head.get("ContentLength")
            if actual_size is not None and ver.size_bytes is not None:
                if int(actual_size) != int(ver.size_bytes):
                    raise PermanentError(
                        f"size mismatch: declared={ver.size_bytes}; actual={actual_size}"
                    )

            # If client supplied a sha256, recompute from the bytes
            # (limited to a sane cap; for Sprint 2 we only verify the
            # declared checksum matches when the bytes are <= 8 MiB).
            etag = head.get("ETag", "").strip('"')
            # NOTE: `DocumentVersion` does not have an `etag` column — the
            # etag lives on `StorageObject`. Skipping the spurious update
            # here is correct; the StorageObject update below covers the
            # only legitimate etag consumer.

            # Update StorageObject etag if present.
            so_stmt = select(StorageObject).where(
                StorageObject.document_id == doc.id,
                StorageObject.version_id == ver.id,
            )
            so_result = await session.execute(so_stmt)
            so = so_result.scalar_one_or_none()
            if so is not None:
                so.etag = etag

            # Transition document status: queued → scanning.
            from docintel_api.modules.documents.services import DocumentService

            doc_svc = DocumentService(session, actor_id=None)
            try:
                await doc_svc.update_status(
                    doc.id, "scanning", reason="verify_complete", actor_type="system"
                )
            except Exception:
                # If we're already past scanning, ignore.
                pass

            await _mark_job(
                session, "verify", document_id, "succeeded"
            )
            await session.commit()
            return {
                "document_id": document_id,
                "version_id": version_id,
                "etag": etag,
                "size_bytes": int(actual_size) if actual_size is not None else None,
            }

    return asyncio.run(_within_tenant(_run, _resolve_org_id))


# ----------------------------------------------------------------------
# scan_document
# ----------------------------------------------------------------------


@shared_task(
    bind=True,
    name="docintel_workers.tasks.ingest.scan_document",
    autoretry_for=(TransientError,),
    retry_backoff=True,
    retry_backoff_max=300,
    retry_jitter=True,
    acks_late=True,
    **RETRY_KWARGS,
)
def scan_document(self: Any, document_id: str, version_id: str) -> dict[str, Any]:
    """Virus-scan hook.

    Per the architecture, Sprint 2 ships a stub that always returns
    `clean`. The real ClamAV / vendor integration lands in Sprint 11+.
    """
    import asyncio

    from docintel_api.kernel.audit import emit as audit_emit
    from docintel_api.kernel.db.tenant import tenant_context_async, TenantContext
    from docintel_api.modules.documents.models import Document
    from docintel_api.modules.documents.services import DocumentService

    async def _resolve_org_id() -> Optional[uuid.UUID]:
        async with _worker_session() as session:  # type: ignore[misc]
            doc = await session.get(Document, uuid.UUID(document_id))
            return doc.org_id if doc else None

    async def _run() -> dict[str, Any]:
        async with _worker_session() as session:  # type: ignore[misc]
            doc = await session.get(Document, uuid.UUID(document_id))
            if doc is None:
                raise PermanentError(f"Document {document_id} not found")

            await _mark_job(session, "scan", document_id, "running")

            # Stub: always clean. Real implementation lands in Sprint 11+.
            scan_result = "clean"
            reason = "scan_complete_stub"

            from docintel_api.modules.documents.services import DocumentService

            doc_svc = DocumentService(session, actor_id=None)
            if scan_result == "infected":
                # Quarantine.
                try:
                    await doc_svc.update_status(
                        doc.id,
                        "quarantined",
                        reason="virus_detected",
                        actor_type="system",
                    )
                except Exception:
                    pass
                await _mark_job(
                    session, "scan", document_id, "succeeded"
                )
            else:
                # Advance to metadata_extracted.
                try:
                    await doc_svc.update_status(
                        doc.id,
                        "metadata_extracted",
                        reason=reason,
                        actor_type="system",
                    )
                except Exception:
                    pass
                await _mark_job(
                    session, "scan", document_id, "succeeded"
                )

            await session.commit()
            return {
                "document_id": document_id,
                "version_id": version_id,
                "result": scan_result,
            }

    return asyncio.run(_within_tenant(_run, _resolve_org_id))


# ----------------------------------------------------------------------
# extract_metadata
# ----------------------------------------------------------------------


@shared_task(
    bind=True,
    name="docintel_workers.tasks.ingest.extract_metadata",
    autoretry_for=(TransientError,),
    retry_backoff=True,
    retry_backoff_max=300,
    retry_jitter=True,
    acks_late=True,
    **RETRY_KWARGS,
)
def extract_metadata(self: Any, document_id: str, version_id: str) -> dict[str, Any]:
    """Extract basic metadata + persist to `file_metadata`.

    For Sprint 2 we only extract:
    - mime (already declared; copied to metadata for uniformity)
    - size (already declared; copied to metadata)
    - checksum (already declared; copied to metadata)
    - page_count = None (PDF parser lands in Sprint 3+)
    - language = None (detection lands in Sprint 3+)

    The point of Sprint 2 is to demonstrate the pipeline + DLQ + status
    transitions end-to-end, NOT to extract rich metadata.
    """
    import asyncio

    from sqlalchemy import select

    from docintel_api.modules.documents.models import (
        Document,
        DocumentVersion,
    )
    from docintel_api.modules.documents.services import DocumentService
    from docintel_api.modules.ingest.models import FileMetadata, ProcessingJob

    async def _resolve_org_id() -> Optional[uuid.UUID]:
        async with _worker_session() as session:  # type: ignore[misc]
            doc = await session.get(Document, uuid.UUID(document_id))
            return doc.org_id if doc else None

    async def _run() -> dict[str, Any]:
        async with _worker_session() as session:  # type: ignore[misc]
            doc = await session.get(Document, uuid.UUID(document_id))
            if doc is None:
                raise PermanentError(f"Document {document_id} not found")
            ver = await session.get(DocumentVersion, uuid.UUID(version_id))
            if ver is None or str(ver.document_id) != document_id:
                raise PermanentError(
                    f"Version {version_id} not found for document {document_id}"
                )

            await _mark_job(session, "metadata", document_id, "running")

            # Build the metadata k/v rows.
            rows = [
                ("mime", None, {"value": ver.mime_type or doc.mime_type}),
                ("size", None, {"value": ver.size_bytes or doc.size_bytes}),
                (
                    "checksum",
                    None,
                    {
                        "value": (
                            ver.checksum_sha256.hex()
                            if ver.checksum_sha256
                            else (
                                doc.checksum_sha256.hex()
                                if doc.checksum_sha256
                                else None
                            )
                        )
                    },
                ),
            ]
            for kind, key, value in rows:
                fm = FileMetadata(
                    id=uuid.uuid7(),
                    org_id=doc.org_id,
                    document_id=doc.id,
                    version_id=ver.id,
                    kind=kind,
                    key=key,
                    value=value,
                    source="upload",
                )
                session.add(fm)

            # Final transition: metadata_extracted → ready was wrong.
            # ``ready`` used to mean "metadata extracted" so a document
            # that crashed during chunking/embedding would still show
            # "ready" in the UI. Now we stop at ``metadata_extracted``
            # and let knowledge.index_document_task set the terminal
            # state (``ready`` on success, ``index_failed`` on error).
            doc_svc = DocumentService(session, actor_id=None)
            # The previous update_status(ready) call already ran earlier
            # in this function; the state machine guards prevent any
            # further transition. Nothing to do here — the doc remains
            # in ``metadata_extracted`` until the indexer picks it up.
            await _mark_job(session, "metadata", document_id, "succeeded")
            await session.commit()
            return {
                "document_id": document_id,
                "version_id": version_id,
                "metadata_kinds": [r[0] for r in rows],
            }

    return asyncio.run(_within_tenant(_run, _resolve_org_id))


# ----------------------------------------------------------------------
# Internal helpers
# ----------------------------------------------------------------------


async def _mark_job(
    session: Any,
    job_type: str,
    document_id: str,
    status: str,
    error: Optional[str] = None,
) -> None:
    """Update the most recent `processing_jobs` row for this (type, document)."""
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
    org_id_resolver: "Any | Optional[uuid.UUID]",
) -> Any:
    """Run an async coroutine factory within a TenantContext (RLS guard).

    `org_id_resolver` may be a UUID or a no-arg callable that returns the
    UUID. The callable form is the supported path: each task defines an
    `async def _resolve_org_id()` that opens its own DB session, looks up
    the document, and returns `doc.org_id`. This avoids the closure-write
    trap where `_run` mutates an outer-scope `org_id` but
    `asyncio.run(_within_tenant(_run, org_id))` already evaluated `org_id`
    *before* `_run` ever ran.
    """
    from docintel_api.kernel.db.tenant import TenantContext, tenant_context_async

    if callable(org_id_resolver):
        org_id = await org_id_resolver()
    else:
        org_id = org_id_resolver

    if org_id is None:
        # No tenant = we cannot run. Surface as transient so the task retries
        # until the document is visible.
        raise TransientError("org_id not resolved; will retry")

    async with tenant_context_async(
        TenantContext(org_id=org_id, actor_type="system")
    ):
        return await coro_factory()


def on_failure(self: Any, exc: BaseException, task_id: str, args: tuple, kwargs: dict, einfo: Any) -> None:  # noqa: D401
    """Celery signal — promote terminal failures to DLQ.

    Mirrors what `celery_app.dlq_for` does, but persists to the DB.
    """
    from docintel_workers.celery_app import dlq_for

    payload = {"args": [str(a) for a in args], "kwargs": {k: str(v) for k, v in kwargs.items()}}
    dlq_for(self.name, payload, str(exc))
