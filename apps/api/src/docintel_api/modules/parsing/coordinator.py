"""Processing coordinator — Orchestration service for document processing pipeline.

Per Sprint 3: Service to coordinate the entire processing pipeline from upload
to processing-complete state. Manages workflow, retries, and status transitions.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from docintel_api.kernel.db.tenant import current_tenant_id
from docintel_api.kernel.log import get_logger
from docintel_api.modules.documents.models import Document, DocumentVersion
from docintel_api.modules.documents.services import DocumentService
from docintel_api.modules.ingest.models import ProcessingJob

logger = get_logger(__name__)


class ProcessingCoordinator:
    """Service for coordinating document processing pipeline.

    Manages the workflow from upload completion to processing-complete state,
    handling retries, failures, and status transitions.
    """

    def __init__(self, session: Any, *, actor_id: uuid.UUID | None = None) -> None:
        """Initialize processing coordinator.

        Args:
            session: Database session
            actor_id: Optional actor ID for audit logging
        """
        self.session = session
        self.actor_id = actor_id

    async def enqueue_parse_pipeline(
        self, document_id: uuid.UUID, version_id: uuid.UUID
    ) -> list[ProcessingJob]:
        """Enqueue parse → OCR → rich_metadata pipeline after Sprint 2 pipeline completes.

        Args:
            document_id: Document UUID
            version_id: Document version UUID

        Returns:
            List of created processing jobs
        """
        org_id = current_tenant_id()
        if org_id is None:
            raise ValueError("Tenant context required for processing")

        jobs: list[ProcessingJob] = []

        # Create parse job
        parse_job = ProcessingJob(
            id=uuid.uuid7(),
            org_id=org_id,
            document_id=document_id,
            version_id=version_id,
            job_type="parse",
            status="queued",
            attempts=0,
            max_attempts=5,
        )
        jobs.append(parse_job)

        # Create OCR job (will run after parse)
        ocr_job = ProcessingJob(
            id=uuid.uuid7(),
            org_id=org_id,
            document_id=document_id,
            version_id=version_id,
            job_type="ocr",
            status="queued",
            attempts=0,
            max_attempts=5,
        )
        jobs.append(ocr_job)

        # Create rich_metadata job (will run after OCR)
        metadata_job = ProcessingJob(
            id=uuid.uuid7(),
            org_id=org_id,
            document_id=document_id,
            version_id=version_id,
            job_type="metadata",
            status="queued",
            attempts=0,
            max_attempts=5,
        )
        jobs.append(metadata_job)

        # Add all jobs to session
        for job in jobs:
            self.session.add(job)

        await self.session.flush()

        # Dispatch to Celery
        await self._dispatch_parse_pipeline(document_id, version_id)

        logger.info(
            "parse_pipeline_enqueued",
            document_id=str(document_id),
            version_id=str(version_id),
            jobs_count=len(jobs),
        )

        return jobs

    async def _dispatch_parse_pipeline(
        self, document_id: uuid.UUID, version_id: uuid.UUID
    ) -> None:
        """Dispatch the ordered parse → OCR → metadata pipeline to Celery."""
        try:
            from celery import chain
            from docintel_workers.celery_app import app as celery_app

            if celery_app is None:
                raise RuntimeError("Celery app is unavailable")

            chain(
                celery_app.signature(
                    "docintel_workers.tasks.parsing.parse_document",
                    args=[str(document_id), str(version_id)],
                    queue="default",
                    immutable=True,
                ),
                celery_app.signature(
                    "docintel_workers.tasks.parsing.perform_ocr",
                    args=[str(document_id), str(version_id)],
                    queue="default",
                    immutable=True,
                ),
                celery_app.signature(
                    "docintel_workers.tasks.parsing.extract_rich_metadata",
                    args=[str(document_id), str(version_id)],
                    queue="default",
                    immutable=True,
                ),
            ).apply_async()

        except Exception as exc:
            logger.error(
                "celery_dispatch_failed",
                document_id=str(document_id),
                error=str(exc),
            )
            raise RuntimeError(
                f"Failed to dispatch parse pipeline for {document_id}"
            ) from exc

    async def get_processing_status(
        self, document_id: uuid.UUID
    ) -> dict[str, Any]:
        """Get current processing status for a document.

        Args:
            document_id: Document UUID

        Returns:
            Dictionary with processing status information
        """
        org_id = current_tenant_id()
        if org_id is None:
            raise ValueError("Tenant context required")

        # Get document
        doc = await self.session.get(Document, document_id)
        if doc is None:
            raise ValueError(f"Document {document_id} not found")

        # Get processing jobs
        stmt = select(ProcessingJob).where(
            ProcessingJob.document_id == document_id,
            ProcessingJob.org_id == org_id,
        ).order_by(ProcessingJob.created_at.desc())

        result = await self.session.execute(stmt)
        jobs = list(result.scalars().all())

        # Get latest version
        stmt = select(DocumentVersion).where(
            DocumentVersion.document_id == document_id,
        ).order_by(DocumentVersion.version.desc()).limit(1)

        result = await self.session.execute(stmt)
        latest_version = result.scalar_one_or_none()

        # Build status response
        status_info = {
            "document_id": str(document_id),
            "document_status": doc.status,
            "current_version_id": str(latest_version.id) if latest_version else None,
            "processing_jobs": [],
            "pipeline_complete": doc.status == "ready",
        }

        for job in jobs:
            job_info = {
                "job_id": str(job.id),
                "job_type": job.job_type,
                "status": job.status,
                "attempts": job.attempts,
                "max_attempts": job.max_attempts,
                "created_at": job.created_at.isoformat() if job.created_at else None,
                "started_at": job.started_at.isoformat() if job.started_at else None,
                "finished_at": job.finished_at.isoformat() if job.finished_at else None,
                "last_error": job.last_error,
            }
            status_info["processing_jobs"].append(job_info)

        return status_info

    async def retry_failed_job(self, job_id: uuid.UUID) -> ProcessingJob:
        """Retry a failed processing job.

        Args:
            job_id: Processing job UUID

        Returns:
            Updated processing job

        Raises:
            ValueError: If job not found or cannot be retried
        """
        org_id = current_tenant_id()
        if org_id is None:
            raise ValueError("Tenant context required")

        job = await self.session.get(ProcessingJob, job_id)
        if job is None:
            raise ValueError(f"Processing job {job_id} not found")

        if job.org_id != org_id:
            raise ValueError(f"Processing job {job_id} not found in current tenant")

        if job.status not in {"failed", "dlq"}:
            raise ValueError(f"Cannot retry job with status {job.status}")

        if job.attempts >= job.max_attempts:
            raise ValueError(f"Job {job_id} has exceeded max attempts")

        # Reset job status
        job.status = "queued"
        job.started_at = None
        job.finished_at = None
        job.last_error = None

        await self.session.flush()

        # Re-dispatch to Celery
        await self._dispatch_single_job(job)

        logger.info(
            "job_retried",
            job_id=str(job_id),
            job_type=job.job_type,
            document_id=str(job.document_id),
        )

        return job

    async def _dispatch_single_job(self, job: ProcessingJob) -> None:
        """Dispatch a single job to Celery.

        Args:
            job: Processing job to dispatch
        """
        task_names = {
            "parse": "docintel_workers.tasks.parsing.parse_document",
            "ocr": "docintel_workers.tasks.parsing.perform_ocr",
            "metadata": "docintel_workers.tasks.parsing.extract_rich_metadata",
        }
        task_name = task_names.get(job.job_type)
        if task_name is None:
            raise ValueError(f"Unknown processing job type: {job.job_type}")

        try:
            from docintel_workers.celery_app import app as celery_app

            if celery_app is None:
                raise RuntimeError("Celery app is unavailable")
            celery_app.send_task(
                task_name,
                args=[str(job.document_id), str(job.version_id)],
                queue="default",
            )

        except Exception as exc:
            logger.error(
                "job_dispatch_failed",
                job_id=str(job.id),
                error=str(exc),
            )
            job.status = "failed"
            job.last_error = f"Dispatch failed: {exc}"
            job.finished_at = datetime.now(UTC)
            await self.session.flush()
            raise RuntimeError(f"Failed to dispatch job {job.id}") from exc

    async def cancel_processing(self, document_id: uuid.UUID) -> dict[str, Any]:
        """Cancel all pending processing for a document.

        Args:
            document_id: Document UUID

        Returns:
            Dictionary with cancellation results
        """
        org_id = current_tenant_id()
        if org_id is None:
            raise ValueError("Tenant context required")

        # Get queued jobs
        stmt = select(ProcessingJob).where(
            ProcessingJob.document_id == document_id,
            ProcessingJob.org_id == org_id,
            ProcessingJob.status == "queued",
        )

        result = await self.session.execute(stmt)
        queued_jobs = list(result.scalars().all())

        # Mark as failed (cancelled)
        cancelled_count = 0
        for job in queued_jobs:
            job.status = "failed"
            job.last_error = "Processing cancelled by user"
            job.finished_at = datetime.now(UTC)
            cancelled_count += 1

        await self.session.flush()

        # Update document status
        doc_svc = DocumentService(self.session, actor_id=self.actor_id)
        await doc_svc.update_status(
            document_id,
            "failed",
            reason="processing_cancelled",
            actor_type="user",
        )

        logger.info(
            "processing_cancelled",
            document_id=str(document_id),
            cancelled_jobs=cancelled_count,
        )

        return {
            "document_id": str(document_id),
            "cancelled_jobs": cancelled_count,
        }

    async def get_processing_logs(
        self, document_id: uuid.UUID, limit: int = 50
    ) -> list[dict[str, Any]]:
        """Get processing logs for a document.

        Args:
            document_id: Document UUID
            limit: Maximum number of log entries

        Returns:
            List of processing log entries
        """
        org_id = current_tenant_id()
        if org_id is None:
            raise ValueError("Tenant context required")

        # Get processing jobs ordered by creation time
        stmt = select(ProcessingJob).where(
            ProcessingJob.document_id == document_id,
            ProcessingJob.org_id == org_id,
        ).order_by(ProcessingJob.created_at.desc()).limit(limit)

        result = await self.session.execute(stmt)
        jobs = list(result.scalars().all())

        logs = []
        for job in jobs:
            log_entry = {
                "job_id": str(job.id),
                "job_type": job.job_type,
                "status": job.status,
                "attempts": job.attempts,
                "max_attempts": job.max_attempts,
                "created_at": job.created_at.isoformat() if job.created_at else None,
                "started_at": job.started_at.isoformat() if job.started_at else None,
                "finished_at": job.finished_at.isoformat() if job.finished_at else None,
                "duration_seconds": None,
                "error": job.last_error,
            }

            # Calculate duration
            if job.started_at and job.finished_at:
                duration = (job.finished_at - job.started_at).total_seconds()
                log_entry["duration_seconds"] = duration

            logs.append(log_entry)

        return logs


def get_processing_coordinator(session: Any, *, actor_id: uuid.UUID | None = None) -> ProcessingCoordinator:
    """Get processing coordinator instance.

    Args:
        session: Database session
        actor_id: Optional actor ID for audit logging

    Returns:
        ProcessingCoordinator instance
    """
    return ProcessingCoordinator(session, actor_id=actor_id)


__all__ = ["ProcessingCoordinator", "get_processing_coordinator"]
