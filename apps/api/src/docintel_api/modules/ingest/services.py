"""Ingest services — UploadCoordinator, QuotaEnforcer, IdempotencyGuard.

Per Phase 7 §1.6 (ingest module public interface):
- ingest.start_local_upload
- ingest.complete_upload
- ingest.retry  (deferred to workers; surface method here)
- ingest.cancel (Sprint 2: same as soft-delete on the document)
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.kernel.audit import emit as audit_emit
from docintel_api.kernel.db.tenant import current_tenant_id
from docintel_api.kernel.errors import (
    Conflict,
    NotFound,
    PermissionDenied,
    ValidationFailed,
)
from docintel_api.kernel.log import get_logger
from docintel_api.kernel.s3.client import get_s3_client
from docintel_api.modules.documents.services import Deduper, DocumentService
from docintel_api.modules.ingest.models import (
    PROCESSING_JOB_TYPES,
    ProcessingJob,
    StorageObject,
    Upload,
)
from docintel_api.modules.ingest.validators import (
    DEFAULT_MAX_BYTES,
    MimeVerdict,
    object_key_for,
    validate_mime_and_size,
    validate_sha256_hex,
)

logger = get_logger(__name__)


PRESIGN_TTL_SECONDS = 900  # 15 min (matches S3Client default)


# ----------------------------------------------------------------------
# QuotaEnforcer
# ----------------------------------------------------------------------


class QuotaEnforcer:
    """Enforces per-tenant soft quotas on active documents.

    Sprint 2: counts active (non-deleted, non-quarantined) documents.
    The hard cap lives in tenant settings once Sprint 11+ adds billing;
    for now we use the DEFAULT_MAX_BYTES as a per-org count cap × 10 GiB
    of total storage (best-effort).
    """

    DEFAULT_ACTIVE_DOC_CAP = 10_000  # soft cap; org-level override later
    DEFAULT_STORAGE_CAP = 50 * 1024 * 1024 * 1024  # 50 GiB

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def check(
        self,
        *,
        org_id: uuid.UUID,
        incoming_size_bytes: int,
        active_doc_cap: int | None = None,
        storage_cap_bytes: int | None = None,
    ) -> None:
        from docintel_api.modules.documents.models import Document

        active_cap = active_doc_cap or self.DEFAULT_ACTIVE_DOC_CAP
        storage_cap = storage_cap_bytes or self.DEFAULT_STORAGE_CAP

        # Count active documents.
        count_stmt = select(Document).where(
            Document.org_id == org_id,
            Document.deleted_at.is_(None),
        )
        result = await self.session.execute(count_stmt)
        active = list(result.scalars().all())
        if len(active) >= active_cap:
            raise ValidationFailed(
                f"Per-org active document cap ({active_cap}) reached "
                f"(active={len(active)}; cap={active_cap})"
            )

        # Sum the bytes.
        total = sum((d.size_bytes or 0) for d in active)
        if total + incoming_size_bytes > storage_cap:
            raise ValidationFailed(
                "Per-org storage cap would be exceeded "
                f"(current={total}; incoming={incoming_size_bytes}; "
                f"cap={storage_cap})"
            )


# ----------------------------------------------------------------------
# IdempotencyGuard
# ----------------------------------------------------------------------


class IdempotencyGuard:
    """Deduplicate presign + complete calls by (org_id, idempotency_key).

    Uses the kernel Redis idempotency module for the in-flight claim,
    plus the `uploads` table UNIQUE index for the durable record.
    """

    IN_FLIGHT_TTL_SECONDS = 60 * 60  # 1 hour

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def lookup_existing(
        self, *, org_id: uuid.UUID, idempotency_key: str
    ) -> Upload | None:
        """Return the in-flight upload row for this key (if any)."""
        stmt = select(Upload).where(
            Upload.org_id == org_id,
            Upload.idempotency_key == idempotency_key,
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def reserve(
        self, *, org_id: uuid.UUID, idempotency_key: str
    ) -> bool:
        """Reserve the key in Redis (best-effort)."""
        try:
            from docintel_api.kernel.redis.client import get_redis_client

            client = get_redis_client().async_client()
            ok = await client.set(
                f"upload-idem:{org_id}:{idempotency_key}",
                "1",
                ex=self.IN_FLIGHT_TTL_SECONDS,
                nx=True,
            )
            return bool(ok)
        except Exception as exc:
            # Redis is best-effort here; the DB unique index is the source of truth.
            logger.warning("upload_idem_redis_failed", error=str(exc))
            return True


# ----------------------------------------------------------------------
# UploadCoordinator
# ----------------------------------------------------------------------


class UploadCoordinator:
    """Orchestrates the presign → upload → complete lifecycle.

    Per Phase 7 §1.6 (ingest.start_local_upload + ingest.complete_upload).
    """

    def __init__(
        self,
        session: AsyncSession,
        *,
        actor_id: uuid.UUID | None = None,
    ) -> None:
        self.session = session
        self.actor_id = actor_id

    # ------------------------------------------------------------------
    # presign
    # ------------------------------------------------------------------

    async def start_local_upload(
        self,
        *,
        filename: str,
        size_bytes: int,
        mime_type: str,
        workspace_id: uuid.UUID | None = None,
        folder_id: uuid.UUID | None = None,
        checksum_sha256: str | None = None,
        idempotency_key: str | None = None,
        max_bytes: int = DEFAULT_MAX_BYTES,
    ) -> dict[str, Any]:
        """Reserve a new upload slot and return a presigned PUT URL.

        Returns a dict shaped to `UploadPresignResponse`:
            document_id, upload_id, upload_url, object_key, bucket, expires_at
        """
        org_id = current_tenant_id()
        if org_id is None:
            raise PermissionDenied("ingest requires a tenant context")

        # 1. Validate size, mime, extension.
        verdict: MimeVerdict = validate_mime_and_size(
            filename=filename,
            mime_type=mime_type,
            size_bytes=size_bytes,
            max_bytes=max_bytes,
        )

        # 2. Validate checksum hex (if provided).
        sha_bytes: bytes | None = None
        if checksum_sha256:
            sha_bytes = validate_sha256_hex(checksum_sha256)

        # 3. Idempotency: if the key was already used, return the in-flight row.
        if idempotency_key:
            guard = IdempotencyGuard(self.session)
            existing = await guard.lookup_existing(
                org_id=org_id, idempotency_key=idempotency_key
            )
            if existing is not None:
                return await self._build_presign_response(existing)
            await guard.reserve(org_id=org_id, idempotency_key=idempotency_key)

        # 4. Quota.
        await QuotaEnforcer(self.session).check(
            org_id=org_id, incoming_size_bytes=size_bytes
        )

        # 5. Dedup: if a checksum already exists, return the existing
        #    document + a new-version presign URL (per workflow §2.1 step 8).
        if sha_bytes is not None:
            existing_doc = await Deduper(self.session).find_by_checksum(
                org_id=org_id, sha256=sha_bytes
            )
            if existing_doc is not None:
                logger.info(
                    "upload_dedup",
                    document_id=str(existing_doc.id),
                    sha256=sha_bytes.hex(),
                )
                # Re-use: bump a new version on the existing doc.
                doc_svc = DocumentService(self.session, actor_id=self.actor_id)
                next_n = await doc_svc.next_version_number(existing_doc.id)
                obj_key = object_key_for(
                    org_id=org_id,
                    document_id=existing_doc.id,
                    version=next_n,
                    filename=filename,
                )
                upload = Upload(
                    id=uuid.uuid7(),
                    org_id=org_id,
                    document_id=existing_doc.id,
                    filename=filename,
                    declared_size_bytes=size_bytes,
                    declared_mime_type=verdict.mime_type,
                    idempotency_key=idempotency_key,
                    s3_bucket="ekos-raw",
                    s3_key=obj_key,
                    status="presigned",
                    expires_at=datetime.now(UTC) + timedelta(seconds=PRESIGN_TTL_SECONDS),
                    declared_checksum_sha256=sha_bytes,
                    created_by=self.actor_id,
                )
                self.session.add(upload)
                try:
                    await self.session.flush()
                except IntegrityError as exc:
                    raise Conflict(
                        f"Upload idempotency_key collision "
                        f"(idempotency_key={idempotency_key})"
                    ) from exc
                await audit_emit(
                    action="upload.dedup_presign",
                    actor_id=self.actor_id,
                    actor_type="user" if self.actor_id else "system",
                    resource_type="upload",
                    resource_id=upload.id,
                    detail={"document_id": str(existing_doc.id)},
                )
                return await self._build_presign_response(upload)

        # 6. Cold path: register a fresh document + upload row.
        #
        # The presign endpoint is the only public caller that may supply
        # ``workspace_id=None``: in that case we fall back to the
        # caller's org `Default` workspace so legacy clients and the
        # Drive connector continue to work. Internal callers MUST pass a
        # concrete ``workspace_id`` so missing values surface as a clear
        # ``WorkspaceRequired`` rather than silently picking one.
        doc_svc = DocumentService(self.session, actor_id=self.actor_id)
        doc = await doc_svc.register(
            source_type="local",
            title=filename,
            filename=filename,
            mime_type=verdict.mime_type,
            workspace_id=workspace_id,
            folder_id=folder_id,
            size_bytes=size_bytes,
            checksum_sha256=sha_bytes,
            status="pending_upload",
            allow_default_workspace_fallback=True,
        )
        obj_key = object_key_for(
            org_id=org_id,
            document_id=doc.id,
            version=1,
            filename=filename,
        )
        upload = Upload(
            id=uuid.uuid7(),
            org_id=org_id,
            document_id=doc.id,
            filename=filename,
            declared_size_bytes=size_bytes,
            declared_mime_type=verdict.mime_type,
            idempotency_key=idempotency_key,
            s3_bucket="ekos-raw",
            s3_key=obj_key,
            status="presigned",
            expires_at=datetime.now(UTC) + timedelta(seconds=PRESIGN_TTL_SECONDS),
            declared_checksum_sha256=sha_bytes,
            created_by=self.actor_id,
        )
        self.session.add(upload)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise Conflict(
                f"Upload idempotency_key collision "
                f"(idempotency_key={idempotency_key})"
            ) from exc
        await audit_emit(
            action="upload.presign",
            actor_id=self.actor_id,
            actor_type="user" if self.actor_id else "system",
            resource_type="upload",
            resource_id=upload.id,
            detail={
                "document_id": str(doc.id),
                "size_bytes": size_bytes,
                "mime_type": verdict.mime_type,
            },
        )
        return await self._build_presign_response(upload)

    async def _build_presign_response(self, upload: Upload) -> dict[str, Any]:
        s3 = get_s3_client()
        try:
            url = s3.presign_put(upload.s3_bucket, upload.s3_key, ttl_seconds=PRESIGN_TTL_SECONDS)
        except Exception as exc:
            logger.warning("s3_presign_failed", error=str(exc))
            url = ""
        return {
            "document_id": upload.document_id,
            "upload_id": upload.id,
            "upload_url": url,
            "object_key": upload.s3_key,
            "bucket": upload.s3_bucket,
            "expires_at": upload.expires_at,
        }

    # ------------------------------------------------------------------
    # complete
    # ------------------------------------------------------------------

    async def complete_upload(
        self,
        *,
        document_id: uuid.UUID,
        upload_id: uuid.UUID | None = None,
        s3_etag: str | None = None,
        sha256: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Confirm the upload completed; create a version + enqueue pipeline.

        Idempotent on `idempotency_key`. Returns the response shape:
            document_id, status, version_id, object_key
        """
        org_id = current_tenant_id()
        if org_id is None:
            raise PermissionDenied("complete requires a tenant context")

        # Correlate completion with the exact presign whenever the client
        # supplies ``upload_id``. The fallback remains compatible with older
        # clients but only considers active uploads.
        conditions = [
            Upload.org_id == org_id,
            Upload.document_id == document_id,
            Upload.status.in_(("presigned", "uploading")),
        ]
        if upload_id is not None:
            conditions.append(Upload.id == upload_id)
        stmt = (
            select(Upload)
            .where(*conditions)
            .order_by(Upload.created_at.desc())
            .limit(1)
        )
        result = await self.session.execute(stmt)
        upload = result.scalar_one_or_none()
        if upload is None:
            raise NotFound(f"No upload found for document {document_id}")
        if upload.status not in {"presigned", "uploading"}:
            raise Conflict(
                f"Upload is {upload.status!r}; cannot complete "
                f"(status={upload.status})"
            )

        sha_bytes: bytes | None = None
        if sha256:
            sha_bytes = validate_sha256_hex(sha256)

        # Update upload row.
        await self.session.execute(
            Upload.__table__.update()
            .where(Upload.id == upload.id)
            .values(
                status="completed",
                s3_etag=s3_etag,
                completed_at=datetime.now(UTC),
            )
        )

        # Create the version row.
        doc_svc = DocumentService(self.session, actor_id=self.actor_id)
        next_n = await doc_svc.next_version_number(document_id)
        version = await doc_svc.create_version(
            document_id=document_id,
            object_key=upload.s3_key,
            mime_type=upload.declared_mime_type,
            size_bytes=upload.declared_size_bytes,
            checksum_sha256=sha_bytes or upload.declared_checksum_sha256,
        )

        # Record the storage object.
        storage = StorageObject(
            id=uuid.uuid7(),
            org_id=org_id,
            document_id=document_id,
            version_id=version.id,
            bucket=upload.s3_bucket,
            key=upload.s3_key,
            size_bytes=upload.declared_size_bytes,
            sha256=sha_bytes or upload.declared_checksum_sha256,
            etag=s3_etag,
        )
        self.session.add(storage)

        # Transition document: pending_upload → queued, then enqueue pipeline.
        from docintel_api.modules.documents.models import Document

        doc_row = await self.session.get(Document, document_id)
        if doc_row is not None and doc_row.status == "pending_upload":
            await doc_svc.update_status(
                document_id, "queued", reason="upload_completed"
            )

        # Enqueue the verify → scan → metadata pipeline.
        await self._enqueue_pipeline(document_id, version.id)

        # Enqueue the parse → OCR → rich_metadata pipeline (Sprint 3)
        await self._enqueue_parse_pipeline(document_id, version.id)

        await audit_emit(
            action="upload.complete",
            actor_id=self.actor_id,
            actor_type="user" if self.actor_id else "system",
            resource_type="upload",
            resource_id=upload.id,
            detail={
                "document_id": str(document_id),
                "version_id": str(version.id),
                "etag": s3_etag,
            },
        )

        return {
            "document_id": document_id,
            "status": "queued",
            "version_id": version.id,
            "object_key": upload.s3_key,
        }

    async def _enqueue_pipeline(
        self, document_id: uuid.UUID, version_id: uuid.UUID
    ) -> list[ProcessingJob]:
        """Insert processing_jobs rows for verify → scan → metadata.

        Sprint 2: rows are inserted as 'queued'. The Celery beat dispatcher
        (Sprint 11+) will pick them up; for Sprint 2 we dispatch synchronously
        from inside the API request via a best-effort enqueue (best-effort
        keeps the route fast even when the broker is unreachable).
        """
        org_id = current_tenant_id()
        assert org_id is not None  # checked by callers

        jobs: list[ProcessingJob] = []
        for jt in ("verify", "scan", "metadata"):
            assert jt in PROCESSING_JOB_TYPES
            job = ProcessingJob(
                id=uuid.uuid7(),
                org_id=org_id,
                document_id=document_id,
                version_id=version_id,
                job_type=jt,
                status="queued",
                attempts=0,
                max_attempts=5,
            )
            self.session.add(job)
            jobs.append(job)
        await self.session.flush()

        # Dispatch failures are persisted on every job and returned to the
        # caller. There is no background dispatcher for these rows, so silently
        # swallowing a broker outage would leave documents queued forever.
        try:
            self._dispatch_to_celery(document_id, version_id)
        except Exception as exc:
            for job in jobs:
                job.status = "failed"
                job.last_error = f"Dispatch failed: {exc}"
                job.finished_at = datetime.now(UTC)
            await self.session.flush()
            logger.error(
                "celery_dispatch_failed",
                document_id=str(document_id),
                error=str(exc),
            )
            raise RuntimeError(
                f"Failed to dispatch ingestion pipeline for {document_id}"
            ) from exc
        return jobs

    async def _enqueue_parse_pipeline(
        self, document_id: uuid.UUID, version_id: uuid.UUID
    ) -> list[ProcessingJob]:
        """Insert processing_jobs rows for parse → OCR → rich_metadata (Sprint 3).

        This pipeline runs after the Sprint 2 pipeline completes.
        """
        from docintel_api.modules.parsing.coordinator import get_processing_coordinator

        coordinator = get_processing_coordinator(self.session, actor_id=self.actor_id)
        return await coordinator.enqueue_parse_pipeline(document_id, version_id)

    def _dispatch_to_celery(
        self, document_id: uuid.UUID, version_id: uuid.UUID
    ) -> None:
        """Send tasks to the broker. Lazy import keeps tests fast.

        Sprint 2 worker tasks live in `docintel_workers.tasks.ingest`.
        """
        from celery import chain
        from docintel_workers.celery_app import app as celery_app

        if celery_app is None:
            raise RuntimeError("Celery app is unavailable")

        chain(
            celery_app.signature(
                "docintel_workers.tasks.ingest.verify_upload",
                args=[str(document_id), str(version_id)],
                queue="ingest",
                immutable=True,
            ),
            celery_app.signature(
                "docintel_workers.tasks.ingest.scan_document",
                args=[str(document_id), str(version_id)],
                queue="ingest",
                immutable=True,
            ),
            celery_app.signature(
                "docintel_workers.tasks.ingest.extract_metadata",
                args=[str(document_id), str(version_id)],
                queue="ingest",
                immutable=True,
            ),
        ).apply_async()

    # ------------------------------------------------------------------
    # cancel (alias for soft-delete on the document)
    # ------------------------------------------------------------------

    async def cancel(self, document_id: uuid.UUID) -> None:
        """Cancel an in-flight upload by soft-deleting its document.

        Idempotent — repeated calls succeed.
        """
        doc_svc = DocumentService(self.session, actor_id=self.actor_id)
        await doc_svc.soft_delete(document_id)
        await audit_emit(
            action="upload.cancel",
            actor_id=self.actor_id,
            actor_type="user" if self.actor_id else "system",
            resource_type="document",
            resource_id=document_id,
        )


__all__ = [
    "PRESIGN_TTL_SECONDS",
    "IdempotencyGuard",
    "QuotaEnforcer",
    "UploadCoordinator",
]
