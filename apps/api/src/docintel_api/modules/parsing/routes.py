"""Processing routes — APIs for processing status, logs, and management.

Per Sprint 3: Processing-related APIs including status checks, logs, retry,
cancel, and reprocessing functionality.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.kernel.db.session import get_session
from docintel_api.kernel.errors import NotFound, PermissionDenied
from docintel_api.kernel.log import get_logger
from docintel_api.modules.parsing import (
    get_document_normalizer,
    get_layout_analyzer,
    get_metadata_extractor,
    ParserFactory,
)
from docintel_api.modules.parsing.coordinator import get_processing_coordinator
from docintel_api.modules.parsing.schemas import (
    CancelProcessingResponse,
    ProcessingJobResponse,
    ProcessingLogEntry,
    ProcessingLogsResponse,
    ProcessingStatusResponse,
    ReprocessDocumentRequest,
    ReprocessDocumentResponse,
    RetryJobRequest,
    RetryJobResponse,
)
from docintel_api.kernel.security import require

logger = get_logger(__name__)

router = APIRouter(prefix="/v1/processing", tags=["processing"])


# ----------------------------------------------------------------------
# Processing Status
# ----------------------------------------------------------------------


@router.get(
    "/documents/{document_id}/status",
    response_model=ProcessingStatusResponse,
    status_code=status.HTTP_200_OK,
)
async def get_processing_status(
    document_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    _: None = Depends(require("document.status.read")),
) -> ProcessingStatusResponse:
    """Get current processing status for a document.

    Returns detailed information about all processing jobs and their status.
    """
    try:
        coordinator = get_processing_coordinator(session)
        status_info = await coordinator.get_processing_status(document_id)

        # Convert to response model
        response = ProcessingStatusResponse(
            document_id=status_info["document_id"],
            document_status=status_info["document_status"],
            current_version_id=status_info.get("current_version_id"),
            pipeline_complete=status_info["pipeline_complete"],
            processing_jobs=[
                ProcessingJobResponse(**job) for job in status_info["processing_jobs"]
            ],
        )

        return response

    except ValueError as exc:
        raise NotFound(str(exc)) from exc
    except Exception as exc:
        logger.error("get_processing_status_failed", document_id=str(document_id), error=str(exc))
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to get processing status: {exc}",
        ) from exc


@router.get(
    "/documents/{document_id}/logs",
    response_model=ProcessingLogsResponse,
    status_code=status.HTTP_200_OK,
)
async def get_processing_logs(
    document_id: uuid.UUID,
    limit: int = Query(default=50, ge=1, le=500, description="Maximum number of log entries"),
    session: AsyncSession = Depends(get_session),
    _: None = Depends(require("document.status.read")),
) -> ProcessingLogsResponse:
    """Get processing logs for a document.

    Returns chronological log of all processing jobs with timing information.
    """
    try:
        coordinator = get_processing_coordinator(session)
        logs = await coordinator.get_processing_logs(document_id, limit)

        response = ProcessingLogsResponse(
            document_id=document_id,
            logs=[ProcessingLogEntry(**log) for log in logs],
        )

        return response

    except ValueError as exc:
        raise NotFound(str(exc)) from exc
    except Exception as exc:
        logger.error("get_processing_logs_failed", document_id=str(document_id), error=str(exc))
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to get processing logs: {exc}",
        ) from exc


# ----------------------------------------------------------------------
# Processing Management
# ----------------------------------------------------------------------


@router.post(
    "/jobs/{job_id}/retry",
    response_model=RetryJobResponse,
    status_code=status.HTTP_200_OK,
)
async def retry_job(
    job_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    _: None = Depends(require("document.update")),
) -> RetryJobResponse:
    """Retry a failed processing job.

    Allows re-running failed jobs for debugging or recovery.
    """
    try:
        coordinator = get_processing_coordinator(session)
        job = await coordinator.retry_failed_job(job_id)

        return RetryJobResponse(
            job_id=job.id,
            status=job.status,
            message="Job queued for retry",
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        logger.error("retry_job_failed", job_id=str(job_id), error=str(exc))
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to retry job: {exc}",
        ) from exc


@router.post(
    "/documents/{document_id}/cancel",
    response_model=CancelProcessingResponse,
    status_code=status.HTTP_200_OK,
)
async def cancel_processing(
    document_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    _: None = Depends(require("document.update")),
) -> CancelProcessingResponse:
    """Cancel all pending processing for a document.

    Stops all queued jobs and marks document as failed.
    """
    try:
        coordinator = get_processing_coordinator(session)
        result = await coordinator.cancel_processing(document_id)

        return CancelProcessingResponse(
            document_id=result["document_id"],
            cancelled_jobs=result["cancelled_jobs"],
            message=f"Cancelled {result['cancelled_jobs']} queued jobs",
        )

    except ValueError as exc:
        raise NotFound(str(exc)) from exc
    except Exception as exc:
        logger.error("cancel_processing_failed", document_id=str(document_id), error=str(exc))
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to cancel processing: {exc}",
        ) from exc


@router.post(
    "/documents/{document_id}/reprocess",
    response_model=ReprocessDocumentResponse,
    status_code=status.HTTP_200_OK,
)
async def reprocess_document(
    document_id: uuid.UUID,
    request: ReprocessDocumentRequest,
    session: AsyncSession = Depends(get_session),
    principal=Depends(require("document.update")),
) -> ReprocessDocumentResponse:
    """Reprocess a document with the original file.

    Creates a new version and runs the full processing pipeline.
    """
    try:
        from docintel_api.modules.documents.models import Document, DocumentVersion
        from docintel_api.modules.documents.services import DocumentService
        from sqlalchemy import select

        # Get document
        doc = await session.get(Document, document_id)
        if doc is None:
            raise NotFound(f"Document {document_id} not found")
        # Tenant isolation: never let a caller reprocess (and thereby mutate
        # and re-index) a document owned by another organization.
        if doc.org_id != principal.org_id:
            raise NotFound(f"Document {document_id} not found")

        # Get current version
        stmt = select(DocumentVersion).where(
            DocumentVersion.document_id == document_id,
        ).order_by(DocumentVersion.version.desc()).limit(1)

        result = await session.execute(stmt)
        current_version = result.scalar_one_or_none()

        if not current_version:
            raise NotFound(f"No version found for document {document_id}")

        # Create new version (reuse same file)
        doc_svc = DocumentService(session)
        next_n = await doc_svc.next_version_number(document_id)
        new_version = await doc_svc.create_version(
            document_id=document_id,
            object_key=current_version.object_key,
            mime_type=current_version.mime_type,
            size_bytes=current_version.size_bytes,
            checksum_sha256=current_version.checksum_sha256,
        )

        # Enqueue processing pipeline
        coordinator = get_processing_coordinator(session)
        await coordinator.enqueue_parse_pipeline(document_id, new_version.id)

        return ReprocessDocumentResponse(
            document_id=document_id,
            version_id=new_version.id,
            message=f"Document reprocessing started as version {new_version.version}",
        )

    except NotFound:
        raise
    except Exception as exc:
        logger.error("reprocess_document_failed", document_id=str(document_id), error=str(exc))
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to reprocess document: {exc}",
        ) from exc


# ----------------------------------------------------------------------
# Parser Information
# ----------------------------------------------------------------------


@router.get(
    "/parsers/supported-formats",
    status_code=status.HTTP_200_OK,
)
async def get_supported_formats(
    _: None = Depends(require("document.read")),
) -> dict[str, list[str]]:
    """Get list of supported file formats and MIME types.

    Returns information about which file types can be processed.
    """
    return {
        "mime_types": ParserFactory.get_supported_mime_types(),
        "extensions": ParserFactory.get_supported_extensions(),
    }


__all__ = ["router"]