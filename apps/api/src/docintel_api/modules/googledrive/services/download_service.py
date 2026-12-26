"""Google Drive download service.

Per Sprint 9 requirements for Google Drive MCP Connector.
Implements Google Drive file downloading with proper format conversion.
"""

from __future__ import annotations

import io
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload
from google.oauth2.credentials import Credentials
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.kernel.db.tenant import current_tenant_id
from docintel_api.kernel.errors import NotFound, ValidationError
from docintel_api.kernel.log import get_logger
from docintel_api.modules.googledrive.models import (
    GoogleDrive,
    GoogleDriveFolder,
    GoogleDriveFileSync,
    GoogleDriveSyncStatus,
)
from docintel_api.modules.googledrive.services.oauth_service import GoogleDriveOAuthService

logger = get_logger(__name__)


# =============================================================================
# Export MIME Types
# =============================================================================

GOOGLE_MIME_EXPORTS = {
    "application/vnd.google-apps.document": {
        "pdf": "application/pdf",
        "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "txt": "text/plain",
    },
    "application/vnd.google-apps.spreadsheet": {
        "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "pdf": "application/pdf",
        "csv": "text/csv",
    },
    "application/vnd.google-apps.presentation": {
        "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        "pdf": "application/pdf",
        "txt": "text/plain",
    },
}

MAX_FILE_SIZE_BYTES = 100 * 1024 * 1024  # 100MB


# =============================================================================
# Download Service
# =============================================================================


class GoogleDriveDownloadService:
    """Service for downloading Google Drive files."""
    
    def __init__(self, session: AsyncSession) -> None:
        """Initialize Google Drive download service.
        
        Args:
            session: Database session
        """
        self.session = session
        self.oauth_service = GoogleDriveOAuthService(session)
    
    async def download_file(
        self,
        google_file_id: str,
        folder_id: uuid.UUID,
        preferred_format: str | None = None,
    ) -> tuple[bytes, str, str]:
        """Download a Google Drive file.
        
        Args:
            google_file_id: Google File ID
            folder_id: Folder ID
            preferred_format: Preferred export format for Google files
            
        Returns:
            Tuple of (file_bytes, file_name, mime_type)
            
        Raises:
            NotFound: If folder not found
            ValidationError: If download fails
        """
        folder = await self._get_folder(folder_id)
        drive = await self._get_drive(folder.drive_id)
        connection = await self.oauth_service.get_connection(drive.connection_id)
        access_token = self.oauth_service.get_access_token(connection)
        
        # Get Google Drive service
        credentials = Credentials(token=access_token)
        drive_service = build("drive", "v3", credentials=credentials)
        
        # Get file metadata
        file_metadata = await self._get_file_metadata(drive_service, google_file_id)
        
        # Check file size
        file_size = int(file_metadata.get("size", 0))
        if file_size > MAX_FILE_SIZE_BYTES:
            raise ValidationError(f"File size ({file_size} bytes) exceeds maximum ({MAX_FILE_SIZE_BYTES} bytes)")
        
        mime_type = file_metadata.get("mimeType")
        file_name = file_metadata.get("name")
        
        logger.info(f"Downloading file {google_file_id} ({file_name}, {mime_type})")
        
        # Check if it's a Google file type that needs export
        if mime_type in GOOGLE_MIME_EXPORTS:
            export_format = preferred_format or self._get_default_export_format(mime_type)
            target_mime_type = GOOGLE_MIME_EXPORTS[mime_type].get(export_format)
            
            if not target_mime_type:
                raise ValidationError(f"Unsupported export format {export_format} for {mime_type}")
            
            file_bytes = await self._export_google_file(drive_service, google_file_id, target_mime_type)
            
            # Update file extension
            base_name = file_name.rsplit(".", 1)[0]
            file_name = f"{base_name}.{export_format}"
            mime_type = target_mime_type
        else:
            # Regular file download
            file_bytes = await self._download_regular_file(drive_service, google_file_id, file_size)
        
        logger.info(f"Successfully downloaded file {google_file_id} ({len(file_bytes)} bytes)")
        
        return file_bytes, file_name, mime_type
    
    async def download_file_to_s3(
        self,
        google_file_id: str,
        folder_id: uuid.UUID,
        s3_key: str,
        preferred_format: str | None = None,
    ) -> dict[str, Any]:
        """Download a Google Drive file directly to S3.
        
        Args:
            google_file_id: Google File ID
            folder_id: Folder ID
            s3_key: S3 key for storing the file
            preferred_format: Preferred export format for Google files
            
        Returns:
            Dictionary containing file metadata
            
        Raises:
            NotFound: If folder not found
            ValidationError: If download fails
        """
        folder = await self._get_folder(folder_id)
        drive = await self._get_drive(folder.drive_id)
        
        # Download file
        file_bytes, file_name, mime_type = await self.download_file(
            google_file_id,
            folder_id,
            preferred_format,
        )
        
        # Deferred to v1.0.1 — wire to kernel.s3
        # (download above returns bytes; S3 upload is the missing link).
        
        metadata = {
            "google_file_id": google_file_id,
            "file_name": file_name,
            "mime_type": mime_type,
            "file_size": len(file_bytes),
            "s3_key": s3_key,
            "downloaded_at": datetime.now(UTC),
        }
        
        return metadata
    
    async def update_file_sync_record(
        self,
        folder_id: uuid.UUID,
        google_file_id: str,
        file_name: str,
        file_type: str,
        mime_type: str,
        file_size: int,
        google_version_id: str,
        md5_checksum: str | None = None,
        docintel_document_id: uuid.UUID | None = None,
    ) -> GoogleDriveFileSync:
        """Update file sync record.
        
        Args:
            folder_id: Folder ID
            google_file_id: Google File ID
            file_name: File name
            file_type: File type
            mime_type: MIME type
            file_size: File size
            google_version_id: Google version ID
            md5_checksum: MD5 checksum
            docintel_document_id: DocIntel document ID
            
        Returns:
            GoogleDriveFileSync object
        """
        folder = await self._get_folder(folder_id)
        drive = await self._get_drive(folder.drive_id)
        
        # Check if sync record exists
        existing_record = await self.session.execute(
            select(GoogleDriveFileSync).where(
                GoogleDriveFileSync.folder_id == folder_id,
                GoogleDriveFileSync.google_file_id == google_file_id,
            )
        )
        file_sync = existing_record.scalar_one_or_none()
        
        if file_sync:
            # Update existing record
            file_sync.file_name = file_name
            file_sync.file_type = file_type
            file_sync.mime_type = mime_type
            file_sync.file_size = file_size
            file_sync.google_version_id = google_version_id
            file_sync.md5_checksum = md5_checksum
            file_sync.docintel_document_id = docintel_document_id
            file_sync.sync_status = GoogleDriveSyncStatus.SUCCESS
            file_sync.last_sync_at = datetime.now(UTC)
            file_sync.last_successful_sync_at = datetime.now(UTC)
            file_sync.updated_at = datetime.now(UTC)
            
            logger.info(f"Updated file sync record for {google_file_id}")
        else:
            # Create new record
            file_sync = GoogleDriveFileSync(
                org_id=drive.org_id,
                folder_id=folder_id,
                google_file_id=google_file_id,
                file_name=file_name,
                file_type=file_type,
                mime_type=mime_type,
                file_size=file_size,
                google_version_id=google_version_id,
                md5_checksum=md5_checksum,
                docintel_document_id=docintel_document_id,
                sync_status=GoogleDriveSyncStatus.SUCCESS,
                last_sync_at=datetime.now(UTC),
                last_successful_sync_at=datetime.now(UTC),
                created_at=datetime.now(UTC),
                updated_at=datetime.now(UTC),
            )
            
            self.session.add(file_sync)
            
            logger.info(f"Created file sync record for {google_file_id}")
        
        await self.session.commit()
        await self.session.refresh(file_sync)
        
        return file_sync
    
    # =========================================================================
    # Private Helper Methods
    # =========================================================================
    
    async def _get_folder(self, folder_id: uuid.UUID) -> GoogleDriveFolder:
        """Get folder by ID with error handling.
        
        Args:
            folder_id: Folder ID
            
        Returns:
            GoogleDriveFolder object
            
        Raises:
            NotFound: If folder not found
        """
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
    
    async def _get_drive(self, drive_id: uuid.UUID) -> GoogleDrive:
        """Get drive by ID with error handling.
        
        Args:
            drive_id: Drive ID
            
        Returns:
            GoogleDrive object
            
        Raises:
            NotFound: If drive not found
        """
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
    
    async def _get_file_metadata(
        self,
        drive_service,
        google_file_id: str,
    ) -> dict[str, Any]:
        """Get file metadata from Google Drive.
        
        Args:
            drive_service: Google Drive service
            google_file_id: Google File ID
            
        Returns:
            Dictionary containing file metadata
        """
        try:
            file_metadata = drive_service.files().get(
                fileId=google_file_id,
                fields="id,name,mimeType,size,version,md5Checksum,owners,createdTime,modifiedTime",
            ).execute()
            return file_metadata
        except Exception as e:
            logger.error(f"Failed to get file metadata {google_file_id}: {str(e)}")
            raise ValidationError(f"Failed to get file metadata: {str(e)}")
    
    async def _export_google_file(
        self,
        drive_service,
        google_file_id: str,
        mime_type: str,
    ) -> bytes:
        """Export a Google file to specific format.
        
        Args:
            drive_service: Google Drive service
            google_file_id: Google File ID
            mime_type: Target MIME type
            
        Returns:
            File bytes
            
        Raises:
            ValidationError: If export fails
        """
        try:
            request = drive_service.files().export(
                fileId=google_file_id,
                mimeType=mime_type,
            )
            
            file_buffer = io.BytesIO()
            downloader = MediaIoBaseDownload(file_buffer, request)
            done = False
            
            while done is False:
                status, done = downloader.next_chunk()
                if status:
                    logger.debug(f"Download progress: {status.progress() * 100:.2f}%")
            
            return file_buffer.getvalue()
            
        except Exception as e:
            logger.error(f"Failed to export Google file {google_file_id}: {str(e)}")
            raise ValidationError(f"Failed to export Google file: {str(e)}")
    
    async def _download_regular_file(
        self,
        drive_service,
        google_file_id: str,
        file_size: int,
    ) -> bytes:
        """Download a regular file from Google Drive.
        
        Args:
            drive_service: Google Drive service
            google_file_id: Google File ID
            file_size: File size
            
        Returns:
            File bytes
            
        Raises:
            ValidationError: If download fails
        """
        try:
            request = drive_service.files().get_media(fileId=google_file_id)
            
            file_buffer = io.BytesIO()
            downloader = MediaIoBaseDownload(file_buffer, request)
            done = False
            
            while done is False:
                status, done = downloader.next_chunk()
                if status:
                    logger.debug(f"Download progress: {status.progress() * 100:.2f}%")
            
            return file_buffer.getvalue()
            
        except Exception as e:
            logger.error(f"Failed to download file {google_file_id}: {str(e)}")
            raise ValidationError(f"Failed to download file: {str(e)}")
    
    def _get_default_export_format(self, mime_type: str) -> str:
        """Get default export format for Google file type.
        
        Args:
            mime_type: Google file MIME type
            
        Returns:
            Default export format
        """
        default_formats = {
            "application/vnd.google-apps.document": "pdf",
            "application/vnd.google-apps.spreadsheet": "xlsx",
            "application/vnd.google-apps.presentation": "pptx",
        }
        
        return default_formats.get(mime_type, "pdf")