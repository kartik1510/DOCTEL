"""Google Drive service.

Per Sprint 9 requirements for Google Drive MCP Connector.
Implements Google Drive discovery and management.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any, Optional

import httpx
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
    GoogleDriveType,
)
from docintel_api.modules.googledrive.services.oauth_service import GoogleDriveOAuthService

logger = get_logger(__name__)


# =============================================================================
# Drive Service
# =============================================================================


class GoogleDriveService:
    """Service for Google Drive operations."""
    
    def __init__(self, session: AsyncSession) -> None:
        """Initialize Google Drive service.
        
        Args:
            session: Database session
        """
        self.session = session
        self.oauth_service = GoogleDriveOAuthService(session)
    
    async def discover_drives(self, connection_id: uuid.UUID) -> list[dict[str, Any]]:
        """Discover available Google Drives (My Drive + Shared Drives).
        
        Args:
            connection_id: Connection ID
            
        Returns:
            List of drive information dictionaries
            
        Raises:
            NotFound: If connection not found
            ValidationError: If API call fails
        """
        connection = await self.oauth_service.get_connection(connection_id)
        access_token = self.oauth_service.get_access_token(connection)
        
        # Get Google Drive service
        credentials = Credentials(token=access_token)
        drive_service = build("drive", "v3", credentials=credentials)
        
        drives = []
        
        # Get My Drive
        drives.append({
            "google_drive_id": "root",
            "drive_name": "My Drive",
            "drive_type": GoogleDriveType.MY_DRIVE,
            "created_by_email": connection.google_email,
            "created_date": None,
        })
        
        # Get Shared Drives (if accessible)
        try:
            results = drive_service.drives().list(fields="drives(id,name,createdTime,createdBy)").execute()
            shared_drives = results.get("drives", [])
            
            for shared_drive in shared_drives:
                drives.append({
                    "google_drive_id": shared_drive.get("id"),
                    "drive_name": shared_drive.get("name"),
                    "drive_type": GoogleDriveType.SHARED_DRIVE,
                    "created_by_email": shared_drive.get("createdBy", {}).get("emailAddress"),
                    "created_date": self._parse_google_date(shared_drive.get("createdTime")),
                })
        except Exception as e:
            logger.warning(f"Failed to get Shared Drives: {str(e)}")
            # Not all users have access to Shared Drives, so this is not a critical error
        
        logger.info(f"Discovered {len(drives)} drives for connection {connection_id}")
        
        return drives
    
    async def connect_drive(
        self,
        connection_id: uuid.UUID,
        google_drive_id: str,
        drive_name: str,
        drive_type: str,
        sync_enabled: bool = True,
        auto_sync_enabled: bool = True,
        sync_interval_hours: int = 24,
        webhook_enabled: bool = True,
    ) -> GoogleDrive:
        """Connect a Google Drive for synchronization.
        
        Args:
            connection_id: Connection ID
            google_drive_id: Google Drive ID
            drive_name: Drive name
            drive_type: Drive type (my_drive or shared_drive)
            sync_enabled: Enable sync
            auto_sync_enabled: Enable auto sync
            sync_interval_hours: Sync interval in hours
            webhook_enabled: Enable webhook
            
        Returns:
            GoogleDrive object
            
        Raises:
            NotFound: If connection not found
            Conflict: If drive already connected
            ValidationError: If drive type is invalid
        """
        connection = await self.oauth_service.get_connection(connection_id)
        
        # Validate drive type
        if drive_type not in [GoogleDriveType.MY_DRIVE, GoogleDriveType.SHARED_DRIVE]:
            raise ValidationError(f"Invalid drive type: {drive_type}")
        
        # Check if drive already connected
        existing_drive = await self.session.execute(
            select(GoogleDrive).where(
                GoogleDrive.connection_id == connection_id,
                GoogleDrive.google_drive_id == google_drive_id,
            )
        )
        if existing_drive.scalar_one_or_none():
            raise Conflict(f"Drive {google_drive_id} already connected")
        
        # Get start page token for change tracking
        start_page_token = None
        try:
            access_token = self.oauth_service.get_access_token(connection)
            credentials = Credentials(token=access_token)
            drive_service = build("drive", "v3", credentials=credentials)
            
            response = drive_service.changes().getStartPageToken().execute()
            start_page_token = response.get("startPageToken")
        except Exception as e:
            logger.warning(f"Failed to get start page token: {str(e)}")
        
        # Create drive record
        drive = GoogleDrive(
            org_id=connection.org_id,
            connection_id=connection_id,
            google_drive_id=google_drive_id,
            drive_name=drive_name,
            drive_type=drive_type,
            is_active=True,
            sync_enabled=sync_enabled,
            auto_sync_enabled=auto_sync_enabled,
            sync_interval_hours=sync_interval_hours,
            webhook_enabled=webhook_enabled,
            start_page_token=start_page_token,
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )
        
        self.session.add(drive)
        await self.session.commit()
        await self.session.refresh(drive)
        
        # Emit audit event. actor_id is derived from the active
        # TenantContext (auth middleware sets it per-request).
        await audit_emit(
            "googledrive.drive.connected",
            actor_type="user",
            resource_type="googledrive_drive",
            resource_id=drive.id,
            detail={
                "google_drive_id": google_drive_id,
                "drive_name": drive_name,
                "drive_type": drive_type,
            },
            session=self.session,
        )

        logger.info(f"Connected Google Drive {google_drive_id} ({drive_name})")

        return drive
    
    async def get_drive(self, drive_id: uuid.UUID) -> GoogleDrive:
        """Get drive by ID.
        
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
    
    async def list_drives(
        self,
        connection_id: Optional[uuid.UUID] = None,
        *,
        org_id: Optional[uuid.UUID] = None,
    ) -> list[GoogleDrive]:
        """List drives for a connection, or for the whole org when no connection is given.

        Args:
            connection_id: When provided, limit to this connection.
            org_id: Required when ``connection_id`` is None so the query is
                scoped to the caller's organization. Fails closed if omitted.
        """
        if connection_id is None and org_id is None:
            raise ValueError("list_drives requires either connection_id or org_id")
        stmt = select(GoogleDrive)
        if connection_id is not None:
            stmt = stmt.where(GoogleDrive.connection_id == connection_id)
        else:
            # Join via connection to enforce org scoping.
            from docintel_api.modules.googledrive.models import GoogleDriveConnection
            stmt = stmt.join(
                GoogleDriveConnection,
                GoogleDriveConnection.id == GoogleDrive.connection_id,
            ).where(GoogleDriveConnection.org_id == org_id)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())
    
    async def update_drive(
        self,
        drive_id: uuid.UUID,
        is_active: bool | None = None,
        sync_enabled: bool | None = None,
        auto_sync_enabled: bool | None = None,
        sync_interval_hours: int | None = None,
        webhook_enabled: bool | None = None,
    ) -> GoogleDrive:
        """Update drive configuration.
        
        Args:
            drive_id: Drive ID
            is_active: Is drive active
            sync_enabled: Is sync enabled
            auto_sync_enabled: Is auto sync enabled
            sync_interval_hours: Sync interval in hours
            webhook_enabled: Is webhook enabled
            
        Returns:
            Updated GoogleDrive object
            
        Raises:
            NotFound: If drive not found
        """
        drive = await self.get_drive(drive_id)
        
        if is_active is not None:
            drive.is_active = is_active
        if sync_enabled is not None:
            drive.sync_enabled = sync_enabled
        if auto_sync_enabled is not None:
            drive.auto_sync_enabled = auto_sync_enabled
        if sync_interval_hours is not None:
            drive.sync_interval_hours = sync_interval_hours
        if webhook_enabled is not None:
            drive.webhook_enabled = webhook_enabled
        
        drive.updated_at = datetime.now(UTC)
        
        await self.session.commit()
        await self.session.refresh(drive)
        
        logger.info(f"Updated Google Drive {drive_id}")
        
        return drive
    
    async def disconnect_drive(self, drive_id: uuid.UUID) -> None:
        """Disconnect a Google Drive.
        
        Args:
            drive_id: Drive ID
            
        Raises:
            NotFound: If drive not found
        """
        drive = await self.get_drive(drive_id)
        
        await self.session.delete(drive)
        await self.session.commit()
        
        logger.info(f"Disconnected Google Drive {drive_id}")
    
    # =========================================================================
    # Private Helper Methods
    # =========================================================================
    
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