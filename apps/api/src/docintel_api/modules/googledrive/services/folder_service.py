"""Google Drive folder service.

Per Sprint 9 requirements for Google Drive MCP Connector.
Implements Google Drive folder discovery and management.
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
    GoogleDriveConnection,
    GoogleDriveFolder,
    GoogleDriveSyncStatus,
)
from docintel_api.modules.googledrive.services.drive_service import GoogleDriveService
from docintel_api.modules.googledrive.services.oauth_service import GoogleDriveOAuthService

logger = get_logger(__name__)


# =============================================================================
# Folder Service
# =============================================================================


class GoogleDriveFolderService:
    """Service for Google Drive folder operations."""
    
    def __init__(self, session: AsyncSession) -> None:
        """Initialize Google Drive folder service.
        
        Args:
            session: Database session
        """
        self.session = session
        self.oauth_service = GoogleDriveOAuthService(session)
        self.drive_service = GoogleDriveService(session)
    
    async def discover_folders(
        self,
        drive_id: uuid.UUID,
        parent_folder_id: str | None = None,
        page_size: int = 100,
    ) -> list[dict[str, Any]]:
        """Discover folders in a Google Drive.
        
        Args:
            drive_id: Drive ID
            parent_folder_id: Parent folder ID (null for root)
            page_size: Number of items per page
            
        Returns:
            List of folder information dictionaries
            
        Raises:
            NotFound: If drive not found
            ValidationError: If API call fails
        """
        drive = await self.drive_service.get_drive(drive_id)
        connection = await self.oauth_service.get_connection(drive.connection_id)
        access_token = self.oauth_service.get_access_token(connection)
        
        # Get Google Drive service
        credentials = Credentials(token=access_token)
        drive_service = build("drive", "v3", credentials=credentials)
        
        # Build query for folders
        query = "mimeType='application/vnd.google-apps.folder' and trashed=false"
        
        if parent_folder_id:
            query += f" and '{parent_folder_id}' in parents"
        else:
            # For root, get all folders (excluding system folders)
            query += " and 'root' in parents"
        
        folders = []
        page_token = None
        
        while True:
            try:
                # Search for folders
                results = drive_service.files().list(
                    q=query,
                    pageSize=page_size,
                    pageToken=page_token,
                    fields="files(id,name,parents,createdTime,modifiedTime,owners,size),nextPageToken",
                    includeItemsFromAllDrives=True,
                    supportsAllDrives=True,
                ).execute()
                
                items = results.get("files", [])
                
                for item in items:
                    folders.append({
                        "google_folder_id": item.get("id"),
                        "folder_name": item.get("name"),
                        "folder_path": None,  # deferred to v1.0.1 — needs full path build
                        "created_by_email": item.get("owners", [{}])[0].get("emailAddress"),
                        "created_date": self._parse_google_date(item.get("createdTime")),
                        "modified_date": self._parse_google_date(item.get("modifiedTime")),
                        "file_count": 0,  # deferred to v1.0.1 — needs file count query
                    })
                
                # Check for more pages
                page_token = results.get("nextPageToken")
                if not page_token:
                    break
                    
            except Exception as e:
                logger.error(f"Failed to discover folders in drive {drive_id}: {str(e)}")
                raise ValidationError(f"Failed to discover folders: {str(e)}")
        
        logger.info(f"Discovered {len(folders)} folders in drive {drive_id}")
        
        return folders
    
    async def get_folder_contents(
        self,
        google_folder_id: str,
        drive_id: uuid.UUID,
        page_size: int = 100,
    ) -> dict[str, Any]:
        """Get contents of a specific folder.
        
        Args:
            google_folder_id: Google Folder ID
            drive_id: Drive ID
            page_size: Number of items per page
            
        Returns:
            Dictionary containing folders and files
            
        Raises:
            NotFound: If drive not found
            ValidationError: If API call fails
        """
        drive = await self.drive_service.get_drive(drive_id)
        connection = await self.oauth_service.get_connection(drive.connection_id)
        access_token = self.oauth_service.get_access_token(connection)
        
        # Get Google Drive service
        credentials = Credentials(token=access_token)
        drive_service = build("drive", "v3", credentials=credentials)
        
        # Get folder metadata
        folder_metadata = drive_service.files().get(
            fileId=google_folder_id,
            fields="id,name,parents,createdTime,modifiedTime,owners,size",
        ).execute()
        
        # Build query for contents (folders and files)
        query = f"'{google_folder_id}' in parents and trashed=false"
        
        folders = []
        files = []
        page_token = None
        
        while True:
            try:
                results = drive_service.files().list(
                    q=query,
                    pageSize=page_size,
                    pageToken=page_token,
                    fields="files(id,name,mimeType,size,createdTime,modifiedTime,owners,md5Checksum,version),nextPageToken",
                    includeItemsFromAllDrives=True,
                    supportsAllDrives=True,
                ).execute()
                
                items = results.get("files", [])
                
                for item in items:
                    mime_type = item.get("mimeType")
                    
                    if mime_type == "application/vnd.google-apps.folder":
                        folders.append({
                            "id": item.get("id"),
                            "name": item.get("name"),
                            "mime_type": mime_type,
                            "size": int(item.get("size", 0)),
                            "created_time": self._parse_google_date(item.get("createdTime")),
                            "modified_time": self._parse_google_date(item.get("modifiedTime")),
                            "owner_email": item.get("owners", [{}])[0].get("emailAddress"),
                        })
                    else:
                        files.append({
                            "id": item.get("id"),
                            "name": item.get("name"),
                            "mime_type": mime_type,
                            "file_type": self._determine_file_type(mime_type),
                            "size": int(item.get("size", 0)),
                            "created_time": self._parse_google_date(item.get("createdTime")),
                            "modified_time": self._parse_google_date(item.get("modifiedTime")),
                            "owner_email": item.get("owners", [{}])[0].get("emailAddress"),
                            "md5_checksum": item.get("md5Checksum"),
                            "version": item.get("version"),
                        })
                
                page_token = results.get("nextPageToken")
                if not page_token:
                    break
                    
            except Exception as e:
                logger.error(f"Failed to get folder contents {google_folder_id}: {str(e)}")
                raise ValidationError(f"Failed to get folder contents: {str(e)}")
        
        return {
            "folder": {
                "id": folder_metadata.get("id"),
                "name": folder_metadata.get("name"),
                "created_time": self._parse_google_date(folder_metadata.get("createdTime")),
                "modified_time": self._parse_google_date(folder_metadata.get("modifiedTime")),
                "owner_email": folder_metadata.get("owners", [{}])[0].get("emailAddress"),
            },
            "folders": folders,
            "files": files,
        }
    
    async def add_folder(
        self,
        drive_id: uuid.UUID,
        google_folder_id: str,
        folder_name: str,
        folder_path: str | None = None,
        sync_enabled: bool = True,
        sync_file_types: list[str] | None = None,
    ) -> GoogleDriveFolder:
        """Add a folder for synchronization.
        
        Args:
            drive_id: Drive ID
            google_folder_id: Google Folder ID
            folder_name: Folder name
            folder_path: Folder path
            sync_enabled: Enable sync
            sync_file_types: File types to sync
            
        Returns:
            GoogleDriveFolder object
            
        Raises:
            NotFound: If drive not found
            Conflict: If folder already synced
        """
        drive = await self.drive_service.get_drive(drive_id)
        
        # Check if folder already synced
        existing_folder = await self.session.execute(
            select(GoogleDriveFolder).where(
                GoogleDriveFolder.drive_id == drive_id,
                GoogleDriveFolder.google_folder_id == google_folder_id,
            )
        )
        if existing_folder.scalar_one_or_none():
            raise Conflict(f"Folder {google_folder_id} already synced")
        
        # Get folder metadata from Google
        folder_metadata = await self._get_folder_metadata(drive_id, google_folder_id)
        
        # Create folder record
        if not sync_file_types:
            sync_file_types = [
                "google_doc", "google_sheet", "google_slides",
                "pdf", "docx", "pptx", "xlsx", "txt", "markdown"
            ]
        
        folder = GoogleDriveFolder(
            org_id=drive.org_id,
            drive_id=drive_id,
            google_folder_id=google_folder_id,
            folder_name=folder_name,
            folder_path=folder_path,
            is_active=True,
            sync_enabled=sync_enabled,
            sync_status=GoogleDriveSyncStatus.PENDING,
            sync_file_types=sync_file_types,
            created_by_email=folder_metadata.get("created_by_email"),
            created_date=folder_metadata.get("created_date"),
            modified_date=folder_metadata.get("modified_date"),
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )
        
        self.session.add(folder)
        await self.session.commit()
        await self.session.refresh(folder)
        
        # Emit audit event. ``actor_id`` is sourced from the active
        # TenantContext (set by the auth middleware) so we don't have to
        # thread a user_id argument through every service.
        await audit_emit(
            "googledrive.folder.added",
            actor_type="user",
            resource_type="googledrive_folder",
            resource_id=folder.id,
            detail={
                "google_folder_id": google_folder_id,
                "folder_name": folder_name,
                "drive_id": str(drive_id),
            },
            session=self.session,
        )

        logger.info(f"Added Google Drive folder {google_folder_id} ({folder_name})")

        return folder
    
    async def get_folder(self, folder_id: uuid.UUID) -> GoogleDriveFolder:
        """Get folder by ID.
        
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
    
    async def list_folders(
        self,
        drive_id: uuid.UUID | None = None,
        *,
        org_id: uuid.UUID | None = None,
    ) -> list[GoogleDriveFolder]:
        """List folders, optionally scoped to a drive or to the caller's org.

        When ``drive_id`` is provided the result is scoped to that drive.
        When ``org_id`` is provided (and not ``drive_id``), folders are
        returned across every drive in the org. The original Sprint 4
        signature required a drive_id; the frontend's Sync tab now calls
        this endpoint without a drive_id, so the org-scoped fallback is
        the de-facto default for the UI.
        """
        from docintel_api.kernel.db.tenant import current_tenant_id

        stmt = select(GoogleDriveFolder).where(
            GoogleDriveFolder.is_active == True,
        )
        if drive_id is not None:
            stmt = stmt.where(GoogleDriveFolder.drive_id == drive_id)
        else:
            tenant_org_id = org_id or current_tenant_id()
            if tenant_org_id is not None:
                stmt = stmt.where(GoogleDriveFolder.org_id == tenant_org_id)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())
    
    async def update_folder(
        self,
        folder_id: uuid.UUID,
        is_active: bool | None = None,
        sync_enabled: bool | None = None,
        sync_file_types: list[str] | None = None,
    ) -> GoogleDriveFolder:
        """Update folder configuration.
        
        Args:
            folder_id: Folder ID
            is_active: Is folder active
            sync_enabled: Is sync enabled
            sync_file_types: File types to sync
            
        Returns:
            Updated GoogleDriveFolder object
            
        Raises:
            NotFound: If folder not found
        """
        folder = await self.get_folder(folder_id)
        
        if is_active is not None:
            folder.is_active = is_active
        if sync_enabled is not None:
            folder.sync_enabled = sync_enabled
        if sync_file_types is not None:
            folder.sync_file_types = sync_file_types
        
        folder.updated_at = datetime.now(UTC)
        
        await self.session.commit()
        await self.session.refresh(folder)
        
        logger.info(f"Updated Google Drive folder {folder_id}")
        
        return folder
    
    async def remove_folder(self, folder_id: uuid.UUID) -> None:
        """Remove a folder from synchronization.
        
        Args:
            folder_id: Folder ID
            
        Raises:
            NotFound: If folder not found
        """
        folder = await self.get_folder(folder_id)
        
        await self.session.delete(folder)
        await self.session.commit()
        
        logger.info(f"Removed Google Drive folder {folder_id}")
    
    # =========================================================================
    # Private Helper Methods
    # =========================================================================
    
    async def _get_folder_metadata(
        self,
        drive_id: uuid.UUID,
        google_folder_id: str,
    ) -> dict[str, Any]:
        """Get folder metadata from Google Drive.
        
        Args:
            drive_id: Drive ID
            google_folder_id: Google Folder ID
            
        Returns:
            Dictionary containing folder metadata
        """
        drive = await self.drive_service.get_drive(drive_id)
        connection = await self.oauth_service.get_connection(drive.connection_id)
        access_token = self.oauth_service.get_access_token(connection)
        
        # Get Google Drive service
        credentials = Credentials(token=access_token)
        drive_service = build("drive", "v3", credentials=credentials)
        
        # Get folder metadata
        try:
            folder_metadata = drive_service.files().get(
                fileId=google_folder_id,
                fields="id,name,createdTime,modifiedTime,owners",
            ).execute()
            
            return {
                "google_folder_id": folder_metadata.get("id"),
                "folder_name": folder_metadata.get("name"),
                "created_by_email": folder_metadata.get("owners", [{}])[0].get("emailAddress"),
                "created_date": self._parse_google_date(folder_metadata.get("createdTime")),
                "modified_date": self._parse_google_date(folder_metadata.get("modifiedTime")),
            }
        except Exception as e:
            logger.error(f"Failed to get folder metadata {google_folder_id}: {str(e)}")
            raise ValidationError(f"Failed to get folder metadata: {str(e)}")
    
    def _parse_google_date(self, date_string: str | None) -> datetime | None:
        """Parse Google API date string.
        
        Args:
            date_string: Google API date string
            
        Returns:
            datetime object or None
        """
        if not date_string:
            return None
        
        try:
            return datetime.fromisoformat(date_string.replace("Z", "+00:00"))
        except (ValueError, AttributeError):
            return None
    
    def _determine_file_type(self, mime_type: str) -> str:
        """Determine file type from MIME type.
        
        Args:
            mime_type: MIME type
            
        Returns:
            File type string
        """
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
        
        # Default to "other"
        return "other"