"""Processing schemas — Request/response schemas for processing APIs.

Per Sprint 3: Schemas for processing status, logs, and management endpoints.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field


class ProcessingJobResponse(BaseModel):
    """Response model for a single processing job."""

    job_id: uuid.UUID = Field(..., description="Processing job ID")
    job_type: str = Field(..., description="Job type (verify, scan, metadata, parse, ocr, etc.)")
    status: str = Field(..., description="Job status (queued, running, succeeded, failed, dlq)")
    attempts: int = Field(..., description="Number of attempts")
    max_attempts: int = Field(..., description="Maximum allowed attempts")
    created_at: Optional[datetime] = Field(None, description="Job creation time")
    started_at: Optional[datetime] = Field(None, description="Job start time")
    finished_at: Optional[datetime] = Field(None, description="Job completion time")
    last_error: Optional[str] = Field(None, description="Last error message if failed")
    duration_seconds: Optional[float] = Field(None, description="Job duration in seconds")


class ProcessingStatusResponse(BaseModel):
    """Response model for document processing status."""

    document_id: uuid.UUID = Field(..., description="Document ID")
    document_status: str = Field(..., description="Document status")
    current_version_id: Optional[uuid.UUID] = Field(None, description="Current document version ID")
    processing_jobs: list[ProcessingJobResponse] = Field(
        default_factory=list,
        description="List of processing jobs"
    )
    pipeline_complete: bool = Field(
        default=False,
        description="Whether the entire pipeline is complete"
    )


class ProcessingLogEntry(BaseModel):
    """Response model for a single processing log entry."""

    job_id: uuid.UUID = Field(..., description="Processing job ID")
    job_type: str = Field(..., description="Job type")
    status: str = Field(..., description="Job status")
    attempts: int = Field(..., description="Number of attempts")
    max_attempts: int = Field(..., description="Maximum allowed attempts")
    created_at: Optional[datetime] = Field(None, description="Job creation time")
    started_at: Optional[datetime] = Field(None, description="Job start time")
    finished_at: Optional[datetime] = Field(None, description="Job completion time")
    duration_seconds: Optional[float] = Field(None, description="Job duration in seconds")
    error: Optional[str] = Field(None, description="Error message if failed")


class ProcessingLogsResponse(BaseModel):
    """Response model for processing logs."""

    document_id: uuid.UUID = Field(..., description="Document ID")
    logs: list[ProcessingLogEntry] = Field(
        default_factory=list,
        description="Processing log entries"
    )


class RetryJobRequest(BaseModel):
    """Request model for retrying a failed processing job."""

    job_id: uuid.UUID = Field(..., description="Processing job ID to retry")


class RetryJobResponse(BaseModel):
    """Response model for job retry."""

    job_id: uuid.UUID = Field(..., description="Processing job ID")
    status: str = Field(..., description="New job status")
    message: str = Field(..., description="Status message")


class CancelProcessingResponse(BaseModel):
    """Response model for canceling document processing."""

    document_id: uuid.UUID = Field(..., description="Document ID")
    cancelled_jobs: int = Field(..., description="Number of jobs cancelled")
    message: str = Field(..., description="Status message")


class ReprocessDocumentRequest(BaseModel):
    """Request model for reprocessing a document."""

    reason: Optional[str] = Field(None, description="Reason for reprocessing")


class ReprocessDocumentResponse(BaseModel):
    """Response model for document reprocessing."""

    document_id: uuid.UUID = Field(..., description="Document ID")
    version_id: uuid.UUID = Field(..., description="New version ID")
    message: str = Field(..., description="Status message")


__all__ = [
    "CancelProcessingResponse",
    "ProcessingJobResponse",
    "ProcessingLogEntry",
    "ProcessingLogsResponse",
    "ProcessingStatusResponse",
    "ReprocessDocumentRequest",
    "ReprocessDocumentResponse",
    "RetryJobRequest",
    "RetryJobResponse",
]