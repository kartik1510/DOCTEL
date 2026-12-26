"""Celery tasks — Google Drive integration (Sprint 9).

Per Sprint 9 requirements for Google Drive MCP Connector.
Implements background workers for Google Drive synchronization and file processing.

Tasks:
- sync_drive          — Synchronize all folders in a Google Drive
- sync_folder         — Synchronize a specific folder
- download_file       — Download a file from Google Drive
- process_file        — Process downloaded file through existing pipeline
- retry_failed_sync   — Retry failed synchronization operations
- cleanup_old_metrics — Clean up old metrics records
- renew_webhooks      — Renew expiring webhooks

Per ADR-009:
- acks_late=True (Celery config)
- max_retries=5, exponential backoff, jitter
- Terminal failures land in DLQ
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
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

from docintel_api.kernel.log import get_logger

logger = get_logger(__name__)

from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

# ==============================================================================
# Google Drive Sync Tasks
# ==============================================================================


@shared_task(
    name="googledrive.sync_drive",
    acks_late=True,
    max_retries=5,
)
def sync_drive(
    sync_history_id: uuid.UUID,
) -> dict[str, Any]:
    """Synchronize all folders in a Google Drive.
    
    This task performs a full synchronization of a Google Drive,
    processing all active folders with sync enabled.
    
    Args:
        sync_history_id: Sync history record ID
        
    Returns:
        Dictionary containing sync results
        
    Raises:
        Exception: If sync fails after retries
    """
    # Import here to avoid circular imports and database connection issues
    import asyncio
    from docintel_api.modules.googledrive.services.sync_service import GoogleDriveSyncService
    
    if not _CELERY_AVAILABLE:
        return {"status": "skipped", "reason": "celery_not_available"}
    
    try:
        # This function runs in a Celery worker, so we need to create
        # an async context for database operations
        from docintel_api.kernel.db import get_async_session
        
        async def perform_sync():
            async with get_async_session() as session:
                sync_service = GoogleDriveSyncService(session)
                sync_history = await sync_service.perform_sync(sync_history_id)
                
                return {
                    "status": sync_history.status,
                    "sync_history_id": str(sync_history.id),
                    "drive_id": str(sync_history.drive_id),
                    "folder_id": str(sync_history.folder_id) if sync_history.folder_id else None,
                    "sync_type": sync_history.sync_type,
                    "files_processed": sync_history.files_processed,
                    "files_succeeded": sync_history.files_succeeded,
                    "files_failed": sync_history.files_failed,
                    "files_skipped": sync_history.files_skipped,
                    "duration_seconds": sync_history.duration_seconds,
                    "error_message": sync_history.error_message,
                }
        
        # Run the async function
        return asyncio.run(perform_sync())
        
    except Exception as e:
        return {
            "status": "failed",
            "sync_history_id": str(sync_history_id),
            "error": str(e),
        }


@shared_task(
    name="googledrive.sync_folder",
    acks_late=True,
    max_retries=5,
)
def sync_folder(
    drive_id: uuid.UUID,
    folder_id: uuid.UUID,
    sync_type: str = "manual",
    triggered_by_user_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    """Synchronize a specific folder.
    
    This task performs synchronization of a specific Google Drive folder,
    processing all files within the folder according to sync configuration.
    
    Args:
        drive_id: Drive ID
        folder_id: Folder ID
        sync_type: Sync type (manual, initial, incremental, webhook)
        triggered_by_user_id: User ID who triggered the sync
        
    Returns:
        Dictionary containing sync results
        
    Raises:
        Exception: If sync fails after retries
    """
    import asyncio
    from docintel_api.modules.googledrive.services.sync_service import GoogleDriveSyncService
    
    if not _CELERY_AVAILABLE:
        return {"status": "skipped", "reason": "celery_not_available"}
    
    try:
        async def perform_sync():
            from docintel_api.kernel.db import get_async_session
            async with get_async_session() as session:
                sync_service = GoogleDriveSyncService(session)
                
                # Trigger sync
                sync_history = await sync_service.trigger_sync(
                    drive_id=drive_id,
                    folder_id=folder_id,
                    sync_type=sync_type,
                    triggered_by_user_id=triggered_by_user_id,
                )
                
                # Perform sync
                result = await sync_service.perform_sync(sync_history.id)
                
                return {
                    "status": result.status,
                    "sync_history_id": str(result.id),
                    "drive_id": str(result.drive_id),
                    "folder_id": str(result.folder_id),
                    "sync_type": result.sync_type,
                    "files_processed": result.files_processed,
                    "files_succeeded": result.files_succeeded,
                    "files_failed": result.files_failed,
                    "files_skipped": result.files_skipped,
                    "duration_seconds": result.duration_seconds,
                    "error_message": result.error_message,
                }
        
        return asyncio.run(perform_sync())
        
    except Exception as e:
        return {
            "status": "failed",
            "drive_id": str(drive_id),
            "folder_id": str(folder_id),
            "error": str(e),
        }


@shared_task(
    name="googledrive.download_file",
    acks_late=True,
    max_retries=3,
)
def download_file(
    google_file_id: str,
    folder_id: uuid.UUID,
    preferred_format: str | None = None,
) -> dict[str, Any]:
    """Download a file from Google Drive.
    
    This task downloads a file from Google Drive, handling format conversion
    for Google file types (Docs, Sheets, Slides).
    
    Args:
        google_file_id: Google File ID
        folder_id: Folder ID
        preferred_format: Preferred export format for Google files
        
    Returns:
        Dictionary containing download results
        
    Raises:
        Exception: If download fails after retries
    """
    import asyncio
    from docintel_api.modules.googledrive.services.download_service import GoogleDriveDownloadService
    
    if not _CELERY_AVAILABLE:
        return {"status": "skipped", "reason": "celery_not_available"}
    
    try:
        async def perform_download():
            from docintel_api.kernel.db import get_async_session
            async with get_async_session() as session:
                download_service = GoogleDriveDownloadService(session)
                
                file_bytes, file_name, mime_type = await download_service.download_file(
                    google_file_id=google_file_id,
                    folder_id=folder_id,
                    preferred_format=preferred_format,
                )
                
                return {
                    "status": "success",
                    "google_file_id": google_file_id,
                    "folder_id": str(folder_id),
                    "file_name": file_name,
                    "mime_type": mime_type,
                    "file_size": len(file_bytes),
                    "downloaded_at": datetime.now(UTC).isoformat(),
                }
        
        return asyncio.run(perform_download())
        
    except Exception as e:
        return {
            "status": "failed",
            "google_file_id": google_file_id,
            "folder_id": str(folder_id),
            "error": str(e),
        }


@shared_task(
    name="googledrive.process_file",
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_backoff_max=300,
    retry_jitter=True,
    acks_late=True,
    max_retries=3,
)
def process_file(
    self: Any,
    google_file_id: str,
    folder_id: str,
    org_id: str,
    file_name: str | None = None,
    mime_type: str | None = None,
    file_metadata: dict[str, Any] | None = None,
    sync_history_id: str | None = None,
) -> dict[str, Any]:
    """Download and enqueue one Drive file through the canonical pipeline.

    Raw bytes stay out of the Celery message. The worker downloads the file,
    writes it to S3, creates the document/version/storage rows, and dispatches
    parsing. Parsing then queues the idempotent knowledge-index task.
    """
    import asyncio
    import hashlib

    from sqlalchemy import select

    from docintel_api.kernel.db import get_async_session
    from docintel_api.kernel.db.tenant import TenantContext, tenant_context_async
    from docintel_api.kernel.s3.client import get_s3_client
    from docintel_api.kernel.settings import get_settings
    from docintel_api.modules.documents.models import Document
    from docintel_api.modules.documents.services import DocumentService
    from docintel_api.modules.googledrive.models import (
        GoogleDrive,
        GoogleDriveFileSync,
        GoogleDriveFolder,
        GoogleDriveSyncStatus,
    )
    from docintel_api.modules.googledrive.services.download_service import (
        GoogleDriveDownloadService,
    )
    from docintel_api.modules.ingest.models import StorageObject
    from docintel_api.modules.ingest.validators import object_key_for

    folder_uuid = uuid.UUID(str(folder_id))
    org_uuid = uuid.UUID(str(org_id))

    async def _run() -> dict[str, Any]:
        async with tenant_context_async(
            TenantContext(org_id=org_uuid, actor_type="system")
        ):
            async with get_async_session() as session:
                folder = await session.get(GoogleDriveFolder, folder_uuid)
                if folder is None or folder.org_id != org_uuid:
                    raise ValueError(f"Drive folder {folder_id} not found")
                drive = await session.get(GoogleDrive, folder.drive_id)
                if drive is None or drive.org_id != org_uuid:
                    raise ValueError(f"Drive {folder.drive_id} not found")

                downloaded, downloaded_name, downloaded_mime = (
                    await GoogleDriveDownloadService(session).download_file(
                        google_file_id=google_file_id,
                        folder_id=folder_uuid,
                    )
                )
                resolved_name = downloaded_name or file_name or google_file_id
                resolved_mime = downloaded_mime or mime_type or "application/octet-stream"
                sha256 = hashlib.sha256(downloaded).digest()

                existing_result = await session.execute(
                    select(Document).where(
                        Document.org_id == org_uuid,
                        Document.source_type == "drive",
                        Document.external_id == google_file_id,
                        Document.deleted_at.is_(None),
                    ).limit(1)
                )
                document = existing_result.scalar_one_or_none()
                document_service = DocumentService(session, actor_id=None)
                if document is None:
                    # Drive-ingested documents used to be registered with
                    # ``workspace_id=None``, which violated the
                    # document.workspace.org_id invariant. Resolve the
                    # org's `Default` workspace so the integrity trigger
                    # accepts the insert.
                    from docintel_api.modules.orgs.services import (
                        OrganizationService,
                    )

                    org_svc = OrganizationService(session, actor_id=None)
                    default_ws = await org_svc.ensure_default_workspace(
                        org_id=org_uuid, actor_id=None
                    )
                    document = await document_service.register(
                        source_type="drive",
                        source_id=drive.id,
                        external_id=google_file_id,
                        external_url=f"https://drive.google.com/open?id={google_file_id}",
                        title=resolved_name,
                        filename=resolved_name,
                        mime_type=resolved_mime,
                        workspace_id=default_ws.id,
                        folder_id=None,
                        size_bytes=len(downloaded),
                        checksum_sha256=sha256,
                        status="pending_upload",
                        metadata={
                            "google_file_id": google_file_id,
                            "google_drive_id": drive.google_drive_id,
                            "google_folder_id": folder.google_folder_id,
                            **(file_metadata or {}),
                        },
                    )

                version_number = await document_service.next_version_number(document.id)
                object_key = object_key_for(
                    org_id=org_uuid,
                    document_id=document.id,
                    version=version_number,
                    filename=resolved_name,
                )
                get_s3_client().sync_client().put_object(
                    Bucket=get_settings().s3_bucket_raw,
                    Key=object_key,
                    Body=downloaded,
                    ContentType=resolved_mime,
                )
                version = await document_service.create_version(
                    document_id=document.id,
                    object_key=object_key,
                    mime_type=resolved_mime,
                    size_bytes=len(downloaded),
                    checksum_sha256=sha256,
                )
                session.add(
                    StorageObject(
                        id=uuid.uuid7(),
                        org_id=org_uuid,
                        document_id=document.id,
                        version_id=version.id,
                        bucket=get_settings().s3_bucket_raw,
                        key=object_key,
                        size_bytes=len(downloaded),
                        sha256=sha256,
                        etag=None,
                    )
                )
                if document.status == "pending_upload":
                    await document_service.update_status(
                        document.id,
                        "queued",
                        reason="googledrive.upload_complete",
                        actor_type="system",
                    )
                await session.commit()

                from docintel_workers.celery_app import app as celery_app

                if celery_app is None:
                    raise RuntimeError("Celery app is unavailable")
                celery_app.send_task(
                    "docintel_workers.tasks.ingest.verify_upload",
                    args=[str(document.id), str(version.id)],
                    queue="ingest",
                )
                celery_app.send_task(
                    "docintel_workers.tasks.parsing.parse_document",
                    args=[str(document.id), str(version.id)],
                    queue="default",
                    countdown=2,
                )

                sync_result = await session.execute(
                    select(GoogleDriveFileSync).where(
                        GoogleDriveFileSync.google_file_id == google_file_id,
                        GoogleDriveFileSync.folder_id == folder_uuid,
                    ).limit(1)
                )
                file_sync = sync_result.scalar_one_or_none()
                if file_sync is not None:
                    now = datetime.now(UTC)
                    file_sync.sync_status = GoogleDriveSyncStatus.SUCCESS
                    file_sync.docintel_document_id = document.id
                    file_sync.file_name = resolved_name
                    file_sync.mime_type = resolved_mime
                    file_sync.file_size = len(downloaded)
                    file_sync.downloaded_at = now
                    file_sync.last_sync_at = now
                    file_sync.last_successful_sync_at = now
                    file_sync.last_sync_error = None
                    file_sync.last_sync_error_at = None
                await session.commit()

                return {
                    "status": "queued",
                    "document_id": str(document.id),
                    "version_id": str(version.id),
                    "object_key": object_key,
                    "size_bytes": len(downloaded),
                }

    try:
        return asyncio.run(_run())
    except Exception as exc:
        logger.error(
            "googledrive_process_file_failed",
            google_file_id=google_file_id,
            folder_id=str(folder_id),
            error=str(exc),
            exc_info=True,
        )

        async def _mark_failed() -> None:
            async with tenant_context_async(
                TenantContext(org_id=org_uuid, actor_type="system")
            ):
                async with get_async_session() as session:
                    result = await session.execute(
                        select(GoogleDriveFileSync).where(
                            GoogleDriveFileSync.google_file_id == google_file_id,
                            GoogleDriveFileSync.folder_id == folder_uuid,
                        ).limit(1)
                    )
                    row = result.scalar_one_or_none()
                    if row is not None:
                        row.sync_status = GoogleDriveSyncStatus.FAILED
                        row.last_sync_error = str(exc)[:500]
                        row.last_sync_error_at = datetime.now(UTC)
                    await session.commit()

        try:
            asyncio.run(_mark_failed())
        except Exception:  # noqa: BLE001
            logger.error("failed_to_mark_gdrive_failure", exc_info=True)
        raise


@shared_task(
    name="googledrive.incremental_sync",
    acks_late=True,
    max_retries=5,
)
def incremental_sync(
    drive_id: uuid.UUID,
    start_page_token: str,
) -> dict[str, Any]:
    """Perform incremental sync using Google Drive change tokens.
    
    This task uses the Google Drive Changes API to detect and process
    only changed files since the last sync.
    
    Args:
        drive_id: Drive ID
        start_page_token: Starting page token for changes
        
    Returns:
        Dictionary containing sync results
        
    Raises:
        Exception: If sync fails after retries
    """
    import asyncio
    from docintel_api.modules.googledrive.services.sync_service import GoogleDriveSyncService
    
    if not _CELERY_AVAILABLE:
        return {"status": "skipped", "reason": "celery_not_available"}
    
    try:
        async def perform_sync():
            from docintel_api.kernel.db import get_async_session
            async with get_async_session() as session:
                sync_service = GoogleDriveSyncService(session)
                sync_history = await sync_service.perform_incremental_sync(
                    drive_id=drive_id,
                    start_page_token=start_page_token,
                )
                
                return {
                    "status": sync_history.status,
                    "sync_history_id": str(sync_history.id),
                    "drive_id": str(sync_history.drive_id),
                    "sync_type": "incremental",
                    "files_processed": sync_history.files_processed,
                    "files_succeeded": sync_history.files_succeeded,
                    "files_failed": sync_history.files_failed,
                    "files_skipped": sync_history.files_skipped,
                    "duration_seconds": sync_history.duration_seconds,
                    "error_message": sync_history.error_message,
                }
        
        return asyncio.run(perform_sync())
        
    except Exception as e:
        return {
            "status": "failed",
            "drive_id": str(drive_id),
            "error": str(e),
        }


# ==============================================================================
# Retry and Cleanup Tasks
# ==============================================================================


@shared_task(
    name="googledrive.retry_failed_sync",
    acks_late=True,
    max_retries=3,
)
def retry_failed_sync(
    sync_history_id: uuid.UUID,
) -> dict[str, Any]:
    """Retry failed synchronization operation.
    
    This task retries a failed sync operation with exponential backoff.
    
    Args:
        sync_history_id: Sync history record ID
        
    Returns:
        Dictionary containing retry results
        
    Raises:
        Exception: If retry fails after max retries
    """
    import asyncio
    from docintel_api.modules.googledrive.services.sync_service import GoogleDriveSyncService
    
    if not _CELERY_AVAILABLE:
        return {"status": "skipped", "reason": "celery_not_available"}
    
    try:
        async def perform_retry():
            from docintel_api.kernel.db import get_async_session
            async with get_async_session() as session:
                sync_service = GoogleDriveSyncService(session)
                
                # Get the sync history
                sync_history = await sync_service.get_sync_status(sync_history_id)
                
                # Only retry if it failed
                if sync_history.status != "failed":
                    return {
                        "status": "skipped",
                        "sync_history_id": str(sync_history_id),
                        "reason": "sync_not_failed",
                    }
                
                # Perform the sync again
                result = await sync_service.perform_sync(sync_history_id)
                
                return {
                    "status": result.status,
                    "sync_history_id": str(sync_history_id),
                    "retry_count": result.retry_count,
                    "is_retry": result.is_retry,
                }
        
        return asyncio.run(perform_retry())
        
    except Exception as e:
        return {
            "status": "failed",
            "sync_history_id": str(sync_history_id),
            "error": str(e),
        }


@shared_task(
    name="googledrive.cleanup_old_metrics",
    acks_late=True,
)
def cleanup_old_metrics(
    days_to_keep: int = 90,
) -> dict[str, Any]:
    """Clean up old metrics records.
    
    This task removes metrics records older than the specified retention period.
    
    Args:
        days_to_keep: Number of days to retain metrics
        
    Returns:
        Dictionary containing cleanup results
    """
    import asyncio
    
    if not _CELERY_AVAILABLE:
        return {"status": "skipped", "reason": "celery_not_available"}
    
    try:
        async def perform_cleanup():
            from docintel_api.kernel.db import get_async_session
            from docintel_api.modules.googledrive.models import GoogleDriveMetrics
            from sqlalchemy import delete
            from datetime import timedelta
            
            async with get_async_session() as session:
                cutoff_date = datetime.now(UTC) - timedelta(days=days_to_keep)
                
                # Delete old metrics
                delete_stmt = delete(GoogleDriveMetrics).where(
                    GoogleDriveMetrics.metric_date < cutoff_date
                )
                
                result = await session.execute(delete_stmt)
                deleted_count = result.rowcount
                
                await session.commit()
                
                return {
                    "status": "success",
                    "deleted_count": deleted_count,
                    "cutoff_date": cutoff_date.isoformat(),
                    "days_kept": days_to_keep,
                }
        
        return asyncio.run(perform_cleanup())
        
    except Exception as e:
        return {
            "status": "failed",
            "error": str(e),
        }


@shared_task(
    name="googledrive.renew_webhooks",
    acks_late=True,
)
def renew_webhooks() -> dict[str, Any]:
    """Renew expiring webhooks.
    
    This task checks for expiring webhooks and renews them automatically.
    
    Returns:
        Dictionary containing renewal results
    """
    import asyncio
    from docintel_api.modules.googledrive.services.webhook_service import GoogleDriveWebhookService
    
    if not _CELERY_AVAILABLE:
        return {"status": "skipped", "reason": "celery_not_available"}
    
    try:
        async def perform_renewal():
            from docintel_api.kernel.db import get_async_session
            async with get_async_session() as session:
                webhook_service = GoogleDriveWebhookService(session)
                
                # Get expiring webhooks
                expiring_webhook_ids = await webhook_service.check_webhook_expiration()
                
                renewed_count = 0
                failed_count = 0
                
                for webhook_id in expiring_webhook_ids:
                    try:
                        await webhook_service.renew_webhook(webhook_id)
                        renewed_count += 1
                    except Exception as e:
                        failed_count += 1
                
                return {
                    "status": "success",
                    "expiring_count": len(expiring_webhook_ids),
                    "renewed_count": renewed_count,
                    "failed_count": failed_count,
                }
        
        return asyncio.run(perform_renewal())
        
    except Exception as e:
        return {
            "status": "failed",
            "error": str(e),
        }


@shared_task(
    name="googledrive.process_webhook_notification",
    acks_late=True,
    max_retries=3,
)
def process_webhook_notification(
    headers: dict[str, str],
    body: dict[str, Any],
) -> dict[str, Any]:
    """Process webhook notification from Google Drive.
    
    This task processes incoming webhook notifications and triggers
    appropriate synchronization actions.
    
    Args:
        headers: Request headers
        body: Request body
        
    Returns:
        Dictionary containing processing results
        
    Raises:
        Exception: If processing fails after retries
    """
    import asyncio
    from docintel_api.modules.googledrive.services.webhook_service import GoogleDriveWebhookService
    
    if not _CELERY_AVAILABLE:
        return {"status": "skipped", "reason": "celery_not_available"}
    
    try:
        async def perform_processing():
            from docintel_api.kernel.db import get_async_session
            async with get_async_session() as session:
                webhook_service = GoogleDriveWebhookService(session)
                
                result = await webhook_service.process_webhook_notification(
                    headers=headers,
                    body=body,
                )
                
                return result
        
        return asyncio.run(perform_processing())
        
    except Exception as e:
        return {
            "status": "failed",
            "error": str(e),
        }


# ==============================================================================
# Scheduling Tasks
# ==============================================================================


@shared_task(
    name="googledrive.scheduled_sync",
    acks_late=True,
)
def scheduled_sync() -> dict[str, Any]:
    """Perform scheduled synchronization for all active drives.
    
    This task runs periodically to perform scheduled syncs for drives
    with auto_sync_enabled=True.
    
    Returns:
        Dictionary containing sync results
    """
    import asyncio
    
    if not _CELERY_AVAILABLE:
        return {"status": "skipped", "reason": "celery_not_available"}
    
    try:
        async def perform_scheduled_syncs():
            from docintel_api.kernel.db import get_async_session
            from docintel_api.modules.googledrive.models import GoogleDrive
            from sqlalchemy import select
            
            async with get_async_session() as session:
                # Find drives that need sync
                now = datetime.now(UTC)
                
                result = await session.execute(
                    select(GoogleDrive).where(
                        GoogleDrive.is_active == True,
                        GoogleDrive.sync_enabled == True,
                        GoogleDrive.auto_sync_enabled == True,
                        GoogleDrive.next_sync_at <= now,
                    )
                )
                
                drives_needing_sync = list(result.scalars().all())
                
                sync_results = []
                
                for drive in drives_needing_sync:
                    try:
                        # Trigger sync for this drive
                        sync_drive_task = sync_drive.delay(drive.id)
                        sync_results.append({
                            "drive_id": str(drive.id),
                            "task_id": sync_drive_task.id,
                            "status": "queued",
                        })
                        
                        # Update next sync time
                        from datetime import timedelta
                        drive.next_sync_at = now + timedelta(hours=drive.sync_interval_hours)
                        await session.commit()
                        
                    except Exception as e:
                        sync_results.append({
                            "drive_id": str(drive.id),
                            "error": str(e),
                            "status": "failed",
                        })
                
                return {
                    "status": "success",
                    "drives_queued": len(drives_needing_sync),
                    "sync_results": sync_results,
                }
        
        return asyncio.run(perform_scheduled_syncs())
        
    except Exception as e:
        return {
            "status": "failed",
            "error": str(e),
        }


# ==============================================================================
# Utility Functions
# ==============================================================================


def get_sync_progress(sync_history_id: uuid.UUID) -> dict[str, Any]:
    """Get progress information for a sync operation.
    
    Args:
        sync_history_id: Sync history record ID
        
    Returns:
        Dictionary containing progress information
    """
    import asyncio
    
    if not _CELERY_AVAILABLE:
        return {"status": "skipped", "reason": "celery_not_available"}
    
    try:
        async def get_progress():
            from docintel_api.kernel.db import get_async_session
            from docintel_api.modules.googledrive.models import GoogleDriveSyncHistory
            from sqlalchemy import select
            
            async with get_async_session() as session:
                result = await session.execute(
                    select(GoogleDriveSyncHistory).where(
                        GoogleDriveSyncHistory.id == sync_history_id,
                    )
                )
                
                sync_history = result.scalar_one_or_none()
                
                if not sync_history:
                    return {"status": "not_found"}
                
                total_files = sync_history.files_processed
                succeeded_files = sync_history.files_succeeded
                failed_files = sync_history.files_failed
                skipped_files = sync_history.files_skipped
                
                progress_percentage = 0
                if total_files > 0:
                    progress_percentage = int((succeeded_files / total_files) * 100)
                
                return {
                    "status": sync_history.status,
                    "sync_history_id": str(sync_history.id),
                    "drive_id": str(sync_history.drive_id),
                    "folder_id": str(sync_history.folder_id) if sync_history.folder_id else None,
                    "sync_type": sync_history.sync_type,
                    "started_at": sync_history.started_at.isoformat() if sync_history.started_at else None,
                    "completed_at": sync_history.completed_at.isoformat() if sync_history.completed_at else None,
                    "duration_seconds": sync_history.duration_seconds,
                    "total_files": total_files,
                    "succeeded_files": succeeded_files,
                    "failed_files": failed_files,
                    "skipped_files": skipped_files,
                    "progress_percentage": progress_percentage,
                    "error_message": sync_history.error_message,
                }
        
        return asyncio.run(get_progress())
        
    except Exception as e:
        return {
            "status": "failed",
            "error": str(e),
        }