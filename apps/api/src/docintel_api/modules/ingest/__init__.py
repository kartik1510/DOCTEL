"""Ingest module — bounded context (Phase 7 §1.6).

Models registered on import so Base.metadata sees them.
"""

from docintel_api.modules.ingest.models import (
    PROCESSING_JOB_STATUSES,
    PROCESSING_JOB_TYPES,
    FileMetadata,
    ProcessingJob,
    StorageObject,
    UPLOAD_STATUSES,
    Upload,
)

__all__ = [
    "FileMetadata",
    "PROCESSING_JOB_STATUSES",
    "PROCESSING_JOB_TYPES",
    "ProcessingJob",
    "StorageObject",
    "UPLOAD_STATUSES",
    "Upload",
]


def register_routes(app) -> None:
    """Called from main.py at startup."""
    from docintel_api.modules.ingest.routes import router

    app.include_router(router)