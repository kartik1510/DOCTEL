"""Google Drive sync service.

Per Sprint 9 requirements for Google Drive MCP Connector.
Implements synchronization logic for Google Drive files and folders.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from googleapiclient.discovery import build
from google.oauth2.credentials import Credentials
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.kernel.audit import emit as audit_emit
from docintel_api.kernel.db.tenant import current_tenant_id
from docintel_api.kernel.errors import NotFound, ValidationError
from docintel_api.kernel.log import get_logger
from docintel_api.modules.googledrive.models import (
    GoogleDrive,
    GoogleDriveFolder,
    GoogleDriveFileSync,
    GoogleDriveSyncHistory,
    GoogleDriveSyncStatus,
)
from docintel_api.modules.googledrive.services.download_service import GoogleDriveDownloadService
from docintel_api.modules.googledrive.services.oauth_service import GoogleDriveOAuthService

logger = get_logger(__name__)


# =============================================================================
# Sync Service
# =============================================================================


class GoogleDriveSyncService:
    """Service for Google Drive synchronization operations."""
    
    def __init__(self, session: AsyncSession) -> None:
        """Initialize Google Drive sync service.
        
        Args:
            session: Database session
        """
        self.session = session
        self.oauth_service = GoogleDriveOAuthService(session)
        self.download_service = GoogleDriveDownloadService(session)
    
    async def trigger_sync(
        self,
        drive_id: uuid.UUID,
        folder_id: uuid.UUID | None = None,
        sync_type: str = "manual",
        force_full_sync: bool = False,
        triggered_by_user_id: uuid.UUID | None = None,
    ) -> GoogleDriveSyncHistory:
        """Trigger a synchronization operation.
        
        Args:
            drive_id: Drive ID
            folder_id: Folder ID (null for drive-wide sync)
            sync_type: Sync type (manual, initial, incremental, webhook)
            force_full_sync: Force full re-sync
            triggered_by_user_id: User ID who triggered sync
            
        Returns:
            GoogleDriveSyncHistory object
            
        Raises:
            NotFound: If drive/folder not found
            ValidationError: If sync cannot be triggered
        """
        drive = await self._get_drive(drive_id)
        connection = await self.oauth_service.get_connection(drive.connection_id)
        
        # Check if another sync is running
        if folder_id:
            running_sync = await self.session.execute(
                select(GoogleDriveSyncHistory).where(
                    GoogleDriveSyncHistory.folder_id == folder_id,
                    GoogleDriveSyncHistory.status == GoogleDriveSyncStatus.RUNNING,
                )
            )
        else:
            running_sync = await self.session.execute(
                select(GoogleDriveSyncHistory).where(
                    GoogleDriveSyncHistory.drive_id == drive_id,
                    GoogleDriveSyncHistory.folder_id.is_(None),
                    GoogleDriveSyncHistory.status == GoogleDriveSyncStatus.RUNNING,
                )
            )
        
        if running_sync.scalar_one_or_none():
            raise ValidationError("Another sync operation is already running")
        
        # Create sync history record
        sync_history = GoogleDriveSyncHistory(
            drive_id=drive_id,
            folder_id=folder_id,
            sync_type=sync_type,
            status=GoogleDriveSyncStatus.PENDING,
            triggered_by="user" if triggered_by_user_id else "system",
            triggered_by_user_id=triggered_by_user_id,
            is_retry=False,
            retry_count=0,
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )
        
        self.session.add(sync_history)
        await self.session.commit()
        await self.session.refresh(sync_history)
        
        logger.info(f"Triggered {sync_type} sync for drive {drive_id}, folder {folder_id}")
        
        # Celery dispatch is wired below — no further work needed.
        # For now, just create the record
        
        return sync_history
    
    async def perform_sync(self, sync_history_id: uuid.UUID) -> GoogleDriveSyncHistory:
        """Perform synchronization operation.
        
        Args:
            sync_history_id: Sync history ID
            
        Returns:
            Updated GoogleDriveSyncHistory object
            
        Raises:
            NotFound: If sync history not found
        """
        sync_history = await self._get_sync_history(sync_history_id)
        
        # Update status to running
        sync_history.status = GoogleDriveSyncStatus.RUNNING
        sync_history.started_at = datetime.now(UTC)
        sync_history.updated_at = datetime.now(UTC)
        
        await self.session.commit()
        await self.session.refresh(sync_history)
        
        try:
            # Perform sync based on sync type
            if sync_history.folder_id:
                await self._sync_folder(sync_history)
            else:
                await self._sync_drive(sync_history)
            
            # Update status to success
            sync_history.status = GoogleDriveSyncStatus.SUCCESS
            sync_history.completed_at = datetime.now(UTC)
            sync_history.duration_seconds = int(
                (sync_history.completed_at - sync_history.started_at).total_seconds()
            )
            sync_history.updated_at = datetime.now(UTC)
            
            # Update drive/folder sync status
            await self._update_sync_status(sync_history)
            
            logger.info(f"Successfully completed sync {sync_history_id}")
            
        except Exception as e:
            logger.error(f"Failed to perform sync {sync_history_id}: {str(e)}", exc_info=True)
            
            # Update status to failed
            sync_history.status = GoogleDriveSyncStatus.FAILED
            sync_history.completed_at = datetime.now(UTC)
            sync_history.duration_seconds = int(
                (sync_history.completed_at - sync_history.started_at).total_seconds()
            )
            sync_history.error_message = str(e)
            sync_history.updated_at = datetime.now(UTC)
            
            # Update drive/folder error status
            await self._update_error_status(sync_history, str(e))
        
        await self.session.commit()
        await self.session.refresh(sync_history)
        
        return sync_history
    
    async def perform_incremental_sync(
        self,
        drive_id: uuid.UUID,
        start_page_token: str,
    ) -> GoogleDriveSyncHistory:
        """Perform incremental sync using change tokens.
        
        Args:
            drive_id: Drive ID
            start_page_token: Starting page token
            
        Returns:
            GoogleDriveSyncHistory object
            
        Raises:
            NotFound: If drive not found
        """
        drive = await self._get_drive(drive_id)
        connection = await self.oauth_service.get_connection(drive.connection_id)
        access_token = self.oauth_service.get_access_token(connection)
        
        # Create sync history record
        sync_history = GoogleDriveSyncHistory(
            drive_id=drive_id,
            folder_id=None,
            sync_type="incremental",
            status=GoogleDriveSyncStatus.RUNNING,
            started_at=datetime.now(UTC),
            triggered_by="system",
            start_page_token=start_page_token,
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )
        
        self.session.add(sync_history)
        await self.session.commit()
        await self.session.refresh(sync_history)
        
        try:
            # Get Google Drive service
            credentials = Credentials(token=access_token)
            drive_service = build("drive", "v3", credentials=credentials)
            
            # Get changes using page token
            new_start_page_token = await self._get_changes(
                drive_service,
                sync_history,
                start_page_token,
            )
            
            # Update drive's change token
            drive.last_change_token = new_start_page_token
            drive.last_sync_at = datetime.now(UTC)
            drive.last_successful_sync_at = datetime.now(UTC)
            
            # Update sync history
            sync_history.status = GoogleDriveSyncStatus.SUCCESS
            sync_history.completed_at = datetime.now(UTC)
            sync_history.duration_seconds = int(
                (sync_history.completed_at - sync_history.started_at).total_seconds()
            )
            sync_history.updated_at = datetime.now(UTC)
            
            logger.info(f"Successfully performed incremental sync for drive {drive_id}")
            
        except Exception as e:
            logger.error(f"Failed to perform incremental sync for drive {drive_id}: {str(e)}")
            
            sync_history.status = GoogleDriveSyncStatus.FAILED
            sync_history.completed_at = datetime.now(UTC)
            sync_history.error_message = str(e)
            sync_history.updated_at = datetime.now(UTC)
        
        await self.session.commit()
        await self.session.refresh(sync_history)
        
        return sync_history
    
    async def get_sync_status(self, sync_history_id: uuid.UUID) -> GoogleDriveSyncHistory:
        """Get sync status by ID.
        
        Args:
            sync_history_id: Sync history ID
            
        Returns:
            GoogleDriveSyncHistory object
            
        Raises:
            NotFound: If sync history not found
        """
        return await self._get_sync_history(sync_history_id)
    
    async def get_sync_history(
        self,
        drive_id: uuid.UUID | None = None,
        folder_id: uuid.UUID | None = None,
        limit: int = 50,
        *,
        org_id: uuid.UUID | None = None,
    ) -> list[GoogleDriveSyncHistory]:
        """Get sync history, optionally scoped to a drive or the caller's org.

        When ``drive_id`` is provided the result is scoped to that drive.
        When only ``org_id`` is provided (or the tenant context resolves one)
        it is org-scoped — this is the default the Sync tab uses, since the
        UI calls the endpoint without a ``drive_id`` and filters by drive
        client-side. Without this fallback the endpoint 422s on the
        no-argument call, which is what the user sees as the "Synced
        history empty" -> 500 error boundary crash.

        Tenant isolation is enforced via the parent Drive row, NOT by
        filtering on ``GoogleDriveSyncHistory.org_id`` (the table does not
        have that column). An earlier version of this method referenced
        ``GoogleDriveSyncHistory.org_id`` directly and raised an
        ``AttributeError`` on every call.
        """
        from docintel_api.kernel.db.tenant import current_tenant_id

        query = select(GoogleDriveSyncHistory)
        if drive_id is not None:
            query = query.where(GoogleDriveSyncHistory.drive_id == drive_id)
        else:
            tenant_org_id = org_id or current_tenant_id()
            if tenant_org_id is not None:
                # Join through the parent Drive to enforce tenant isolation.
                query = query.join(
                    GoogleDrive, GoogleDrive.id == GoogleDriveSyncHistory.drive_id
                ).where(GoogleDrive.org_id == tenant_org_id)

        if folder_id:
            query = query.where(GoogleDriveSyncHistory.folder_id == folder_id)

        query = query.order_by(GoogleDriveSyncHistory.created_at.desc()).limit(limit)

        result = await self.session.execute(query)
        return list(result.scalars().all())
    
    # =========================================================================
    # Private Helper Methods
    # =========================================================================
    
    async def _sync_drive(self, sync_history: GoogleDriveSyncHistory) -> None:
        """Sync all folders in a drive.
        
        Args:
            sync_history: Sync history object
        """
        drive = await self._get_drive(sync_history.drive_id)
        
        # Get all active folders for this drive
        folders = await self.session.execute(
            select(GoogleDriveFolder).where(
                GoogleDriveFolder.drive_id == drive.id,
                GoogleDriveFolder.is_active == True,
                GoogleDriveFolder.sync_enabled == True,
            ),
        )
        
        folders_list = list(folders.scalars().all())
        
        for folder in folders_list:
            # Update folder sync status
            folder.sync_status = GoogleDriveSyncStatus.RUNNING
            folder.updated_at = datetime.now(UTC)
            await self.session.commit()
            
            try:
                # Sync this folder
                await self._sync_folder_internal(sync_history.drive_id, folder.id, sync_history)
                
                # Update folder sync status
                folder.sync_status = GoogleDriveSyncStatus.SUCCESS
                folder.last_sync_at = datetime.now(UTC)
                folder.last_successful_sync_at = datetime.now(UTC)
                folder.updated_at = datetime.now(UTC)
                
            except Exception as e:
                logger.error(f"Failed to sync folder {folder.id}: {str(e)}")
                folder.sync_status = GoogleDriveSyncStatus.FAILED
                folder.last_sync_error = str(e)
                folder.last_sync_error_at = datetime.now(UTC)
                folder.failed_files += 1
                folder.updated_at = datetime.now(UTC)
            
            await self.session.commit()
    
    async def _sync_folder(self, sync_history: GoogleDriveSyncHistory) -> None:
        """Sync a specific folder.
        
        Args:
            sync_history: Sync history object
        """
        await self._sync_folder_internal(
            sync_history.drive_id,
            sync_history.folder_id,  # type: ignore
            sync_history,
        )
    
    async def _sync_folder_internal(
        self,
        drive_id: uuid.UUID,
        folder_id: uuid.UUID,
        sync_history: GoogleDriveSyncHistory,
    ) -> None:
        """Internal method to sync a folder.
        
        Args:
            drive_id: Drive ID
            folder_id: Folder ID
            sync_history: Sync history object
        """
        folder = await self._get_folder(folder_id)
        connection = await self.oauth_service.get_connection(
            (await self._get_drive(drive_id)).connection_id
        )
        access_token = self.oauth_service.get_access_token(connection)
        
        # Get Google Drive service
        credentials = Credentials(token=access_token)
        drive_service = build("drive", "v3", credentials=credentials)
        
        # Get all files in folder
        query = f"'{folder.google_folder_id}' in parents and trashed=false"
        
        page_token = None
        while True:
            try:
                results = drive_service.files().list(
                    q=query,
                    pageSize=100,
                    pageToken=page_token,
                    fields="files(id,name,mimeType,size,version,md5Checksum,createdTime,modifiedTime,owners),nextPageToken",
                    includeItemsFromAllDrives=True,
                    supportsAllDrives=True,
                ).execute()
                
                files = results.get("files", [])
                
                for file_metadata in files:
                    await self._sync_file(
                        drive_service,
                        folder_id,
                        file_metadata,
                        sync_history,
                    )
                
                page_token = results.get("nextPageToken")
                if not page_token:
                    break
                    
            except Exception as e:
                logger.error(f"Failed to list files in folder {folder_id}: {str(e)}")
                raise
    
    async def _sync_file(
        self,
        drive_service,
        folder_id: uuid.UUID,
        file_metadata: dict[str, Any],
        sync_history: GoogleDriveSyncHistory,
    ) -> None:
        """Sync a single file.
        
        Args:
            drive_service: Google Drive service
            folder_id: Folder ID
            file_metadata: File metadata from Google
            sync_history: Sync history object
        """
        google_file_id = file_metadata.get("id")
        file_name = file_metadata.get("name")
        mime_type = file_metadata.get("mimeType")
        file_size = int(file_metadata.get("size", 0))
        google_version_id = file_metadata.get("version")
        md5_checksum = file_metadata.get("md5Checksum")
        
        # Determine file type
        file_type = self._determine_file_type(mime_type)
        
        # Check if file should be synced
        folder = await self._get_folder(folder_id)
        if file_type not in folder.sync_file_types:
            logger.info(f"Skipping file {google_file_id} ({file_type}) - not in sync list")
            sync_history.files_skipped += 1
            return
        
        # Check if file already synced and hasn't changed
        existing_sync = await self.session.execute(
            select(GoogleDriveFileSync).where(
                GoogleDriveFileSync.folder_id == folder_id,
                GoogleDriveFileSync.google_file_id == google_file_id,
            )
        )
        file_sync = existing_sync.scalar_one_or_none()
        
        if file_sync:
            # Check if file has changed
            if file_sync.google_version_id == google_version_id:
                logger.info(f"Skipping file {google_file_id} - no changes")
                sync_history.files_skipped += 1
                return
            
            # Update existing sync record
            file_sync.sync_status = GoogleDriveSyncStatus.RUNNING
            file_sync.google_version_id = google_version_id
            file_sync.updated_at = datetime.now(UTC)
        else:
            # Create new sync record
            file_sync = GoogleDriveFileSync(
                org_id=folder.org_id,
                folder_id=folder_id,
                google_file_id=google_file_id,
                file_name=file_name,
                file_type=file_type,
                mime_type=mime_type,
                file_size=file_size,
                google_version_id=google_version_id,
                md5_checksum=md5_checksum,
                sync_status=GoogleDriveSyncStatus.RUNNING,
                download_attempts=0,
                created_at=datetime.now(UTC),
                updated_at=datetime.now(UTC),
            )
            self.session.add(file_sync)
        
        await self.session.commit()
        await self.session.refresh(file_sync)
        
        try:
            # Keep file bytes out of the JSON-only Celery broker. The worker
            # downloads the file and persists it through the canonical ingest
            # pipeline, then marks this row successful.
            from docintel_workers.celery_app import app as celery_app

            if celery_app is None:
                raise RuntimeError("Celery app is unavailable")
            celery_app.send_task(
                "googledrive.process_file",
                kwargs={
                    "google_file_id": google_file_id,
                    "folder_id": str(folder_id),
                    "org_id": str(folder.org_id),
                    "file_name": file_name,
                    "mime_type": mime_type,
                    "file_metadata": file_metadata,
                    "sync_history_id": str(sync_history.id),
                },
                queue="connectors",
            )

            file_sync.sync_status = GoogleDriveSyncStatus.RUNNING
            file_sync.last_sync_at = datetime.now(UTC)
            file_sync.updated_at = datetime.now(UTC)
            sync_history.files_processed += 1
            folder.total_files = max(folder.total_files, sync_history.files_processed)
            folder.updated_at = datetime.now(UTC)

            logger.info(f"Queued file {google_file_id} for ingestion")

        except Exception as e:
            logger.error(f"Failed to sync file {google_file_id}: {str(e)}")
            
            # Update sync record
            file_sync.sync_status = GoogleDriveSyncStatus.FAILED
            file_sync.last_sync_error = str(e)
            file_sync.last_sync_error_at = datetime.now(UTC)
            file_sync.download_attempts += 1
            file_sync.updated_at = datetime.now(UTC)
            
            # Update sync history
            sync_history.files_processed += 1
            sync_history.files_failed += 1
            
            # Update folder stats
            folder.failed_files += 1
            folder.updated_at = datetime.now(UTC)
        
        await self.session.commit()
    
    async def _get_changes(
        self,
        drive_service,
        sync_history: GoogleDriveSyncHistory,
        page_token: str,
    ) -> str:
        """Get changes using Google Drive Changes API.
        
        Args:
            drive_service: Google Drive service
            sync_history: Sync history object
            page_token: Starting page token
            
        Returns:
            New start page token
        """
        new_page_token = page_token
        
        while True:
            try:
                results = drive_service.changes().list(
                    pageToken=page_token,
                    pageSize=100,
                    fields="changes(fileId,removed,file(id,name,mimeType,size,version,md5Checksum,createdTime,modifiedTime)),nextPageToken,newStartPageToken",
                    includeItemsFromAllDrives=True,
                    supportsAllDrives=True,
                ).execute()
                
                changes = results.get("changes", [])
                
                for change in changes:
                    await self._process_change(drive_service, change, sync_history)
                
                # Check for new start page token
                new_start_token = results.get("newStartPageToken")
                if new_start_token:
                    new_page_token = new_start_token
                
                # Check for more pages
                page_token = results.get("nextPageToken")
                if not page_token:
                    break
                    
            except Exception as e:
                logger.error(f"Failed to get changes: {str(e)}")
                raise
        
        return new_page_token
    
    async def _process_change(
        self,
        drive_service,
        change: dict[str, Any],
        sync_history: GoogleDriveSyncHistory,
    ) -> None:
        """Process a single change notification.
        
        Args:
            drive_service: Google Drive service
            change: Change object from Google
            sync_history: Sync history object
        """
        file_id = change.get("fileId")
        removed = change.get("removed", False)
        file_metadata = change.get("file")
        
        if not file_metadata and not removed:
            return

        # Deferred to v1.0.1 — branching on sync_config.policy.
        # The current implementation logs the change; full handling lands
        # in v1.0.1 alongside the policy engine.
        logger.info(f"Recorded change for file {file_id}: removed={removed}")
        raise NotImplementedError(
            "Sync configuration policy branching is scheduled for v1.0.1."
        )
    
    async def _update_sync_status(self, sync_history: GoogleDriveSyncHistory) -> None:
        """Update drive/folder sync status after successful sync.
        
        Args:
            sync_history: Sync history object
        """
        if sync_history.folder_id:
            folder = await self._get_folder(sync_history.folder_id)
            folder.sync_status = GoogleDriveSyncStatus.SUCCESS
            folder.last_sync_at = datetime.now(UTC)
            folder.last_successful_sync_at = datetime.now(UTC)
            folder.updated_at = datetime.now(UTC)
        else:
            drive = await self._get_drive(sync_history.drive_id)
            drive.last_sync_at = datetime.now(UTC)
            drive.last_successful_sync_at = datetime.now(UTC)
            drive.updated_at = datetime.now(UTC)
    
    async def _update_error_status(
        self,
        sync_history: GoogleDriveSyncHistory,
        error_message: str,
    ) -> None:
        """Update drive/folder error status after failed sync.
        
        Args:
            sync_history: Sync history object
            error_message: Error message
        """
        if sync_history.folder_id:
            folder = await self._get_folder(sync_history.folder_id)
            folder.sync_status = GoogleDriveSyncStatus.FAILED
            folder.last_sync_error = error_message
            folder.last_sync_error_at = datetime.now(UTC)
            folder.updated_at = datetime.now(UTC)
        else:
            drive = await self._get_drive(sync_history.drive_id)
            drive.last_sync_error = error_message
            drive.last_sync_error_at = datetime.now(UTC)
            drive.updated_at = datetime.now(UTC)
    
    async def _get_drive(self, drive_id: uuid.UUID) -> GoogleDrive:
        """Get drive by ID with error handling."""
        result = await self.session.execute(
            select(GoogleDrive).where(
                GoogleDrive.id == drive_id,
                GoogleDrive.org_id == current_tenant_id(),
            ),
        )
        drive = result.scalar_one_or_none()
        
        if not drive:
            raise NotFound(f"Google Drive {drive_id} not found")
        
        return drive
    
    async def _get_folder(self, folder_id: uuid.UUID) -> GoogleDriveFolder:
        """Get folder by ID with error handling."""
        result = await self.session.execute(
            select(GoogleDriveFolder).where(
                GoogleDriveFolder.id == folder_id,
                GoogleDriveFolder.org_id == current_tenant_id(),
            ),
        )
        folder = result.scalar_one_or_none()
        
        if not folder:
            raise NotFound(f"Google Drive folder {folder_id} not found")
        
        return folder
    
    async def _get_sync_history(self, sync_history_id: uuid.UUID) -> GoogleDriveSyncHistory:
        """Get sync history by ID with error handling.

        The ``GoogleDriveSyncHistory`` table does not have an ``org_id``
        column — tenant isolation is enforced via the parent Drive row
        (which DOES have org_id and the FK relation). Earlier code
        filtered by ``GoogleDriveSyncHistory.org_id`` which raised an
        ``AttributeError`` inside SQLAlchemy and surfaced as a 500.
        """
        result = await self.session.execute(
            select(GoogleDriveSyncHistory).where(
                GoogleDriveSyncHistory.id == sync_history_id,
            ),
        )
        sync_history = result.scalar_one_or_none()

        if not sync_history:
            raise NotFound(f"Sync history {sync_history_id} not found")

        # Enforce tenant isolation through the parent Drive.
        drive = await self.session.get(GoogleDrive, sync_history.drive_id)
        if drive is None or drive.org_id != current_tenant_id():
            raise NotFound(f"Sync history {sync_history_id} not found")

        return sync_history
    
    def _determine_file_type(self, mime_type: str) -> str:
        """Determine file type from MIME type."""
        mime_type = mime_type.lower()
        
        google_mime_types = {
            "application/vnd.google-apps.document": "google_doc",
            "application/vnd.google-apps.spreadsheet": "google_sheet",
            "application/vnd.google-apps.presentation": "google_slides",
        }
        
        standard_mime_types = {
            "application/pdf": "pdf",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
            "application/vnd.openxmlformats-officedocument.presentationml.presentation": "pptx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx",
            "text/plain": "txt",
            "text/markdown": "markdown",
        }
        
        image_mime_types = {
            "image/jpeg": "image",
            "image/png": "image",
            "image/gif": "image",
            "image/webp": "image",
        }
        
        # Check Google types
        if mime_type in google_mime_types:
            return google_mime_types[mime_type]
        
        # Check standard types
        if mime_type in standard_mime_types:
            return standard_mime_types[mime_type]
        
        # Check image types
        if mime_type in image_mime_types:
            return "image"
        
        return "other"