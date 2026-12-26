"""Google Drive API routes.

Per Sprint 9 requirements for Google Drive MCP Connector.
Implements REST API endpoints for Google Drive integration.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from fastapi.security import HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.kernel.db.session import get_session as get_db
from docintel_api.kernel.auth import require_authenticated
from docintel_api.kernel.encryption import OAuthStateError
from docintel_api.kernel.errors import Conflict, NotFound, PermissionDenied, ValidationFailed as ValidationError
from docintel_api.modules.googledrive.schemas import (
    GoogleDriveConnectionCreate,
    GoogleDriveConnectionListResponse,
    GoogleDriveConnectionResponse,
    GoogleDriveCreate,
    GoogleDriveDiscoveryListResponse,
    GoogleDriveDiscoveryResponse,
    GoogleDriveFolderCreate,
    GoogleDriveFolderDiscoveryListResponse,
    GoogleDriveFolderDiscoveryResponse,
    GoogleDriveFolderListResponse,
    GoogleDriveFolderResponse,
    GoogleDriveFolderUpdate,
    GoogleDriveListResponse,
    GoogleDriveMetricsListResponse,
    GoogleDriveMetricsResponse,
    GoogleDriveMetricsSummary,
    GoogleDriveOAuthCallbackRequest,
    GoogleDriveOAuthUrlResponse,
    GoogleDriveResponse,
    GoogleDriveUpdate,
    GoogleDriveSyncHistoryListResponse,
    GoogleDriveSyncHistoryResponse,
    GoogleDriveSyncRequest,
    GoogleDriveSyncResponse,
)
from docintel_api.modules.googledrive.services.drive_service import GoogleDriveService
from docintel_api.modules.googledrive.services.folder_service import GoogleDriveFolderService
from docintel_api.modules.googledrive.services.oauth_service import GoogleDriveOAuthService
from docintel_api.modules.googledrive.services.sync_service import GoogleDriveSyncService
from docintel_api.modules.googledrive.services.metrics_service import GoogleDriveMetricsService

router = APIRouter(prefix="/googledrive", tags=["googledrive"])
security = HTTPBearer(auto_error=False)


# =============================================================================
# OAuth Endpoints
# =============================================================================


@router.post("/oauth/url", response_model=GoogleDriveOAuthUrlResponse)
async def get_oauth_url(
    current_org: dict[str, Any] = Depends(require_authenticated),
    db: AsyncSession = Depends(get_db),
) -> GoogleDriveOAuthUrlResponse:
    """Generate Google OAuth authorization URL."""
    try:
        oauth_service = GoogleDriveOAuthService(db)
        org_id = uuid.UUID(current_org["org_id"])
        # Bind the state to the calling user so the callback can prove
        # the principal that started the flow is the one completing it.
        raw_user_id = current_org.get("user_id")
        if not raw_user_id:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Missing user_id in principal; cannot issue OAuth URL",
            )
        user_id = uuid.UUID(raw_user_id)

        result = await oauth_service.generate_oauth_url(org_id, user_id)

        return GoogleDriveOAuthUrlResponse(
            oauth_url=result["oauth_url"],
            state=result["state"],
        )
    except ValidationError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except OAuthStateError as e:
        # Fail-closed: state cannot be persisted — surface 503 so
        # callers know to retry, never silently succeed.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(e),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to generate OAuth URL: {str(e)}",
        )


@router.post("/oauth/callback", response_model=GoogleDriveConnectionResponse)
async def oauth_callback(
    request: GoogleDriveOAuthCallbackRequest,
    current_org: dict[str, Any] = Depends(require_authenticated),
    db: AsyncSession = Depends(get_db),
) -> GoogleDriveConnectionResponse:
    """Handle Google OAuth callback."""
    try:
        oauth_service = GoogleDriveOAuthService(db)
        org_id = uuid.UUID(current_org["org_id"])
        raw_user_id = current_org.get("user_id")
        if not raw_user_id:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Missing user_id in principal; cannot complete OAuth",
            )
        user_id = uuid.UUID(raw_user_id)

        # Exchange code for token — state validation now compares the
        # stored user_id/org_id against the active principal.
        connection = await oauth_service.exchange_code_for_token(
            code=request.code,
            state=request.state,
            org_id=org_id,
            user_id=user_id,
        )

        return GoogleDriveConnectionResponse(
            id=connection.id,
            google_email=connection.google_email,
            google_name=connection.google_name,
            google_picture_url=connection.google_picture_url,
            status=connection.status,
            scopes=connection.scopes,
            last_used_at=connection.last_used_at,
            last_sync_at=connection.last_sync_at,
            created_at=connection.created_at,
            last_error=connection.last_error,
        )
    except ValidationError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except Conflict as e:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(e),
        )
    except OAuthStateError as e:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(e),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to process OAuth callback: {str(e)}",
        )


@router.get("/connections", response_model=GoogleDriveConnectionListResponse)
async def list_connections(
    current_org: dict[str, Any] = Depends(require_authenticated),
    db: AsyncSession = Depends(get_db),
) -> GoogleDriveConnectionListResponse:
    """List all Google Drive connections for organization."""
    try:
        oauth_service = GoogleDriveOAuthService(db)
        org_id = uuid.UUID(current_org["org_id"])
        
        connections = await oauth_service.get_connection_for_org(org_id)
        
        connection_responses = [
            GoogleDriveConnectionResponse(
                id=conn.id,
                google_email=conn.google_email,
                google_name=conn.google_name,
                google_picture_url=conn.google_picture_url,
                status=conn.status,
                scopes=conn.scopes,
                last_used_at=conn.last_used_at,
                last_sync_at=conn.last_sync_at,
                created_at=conn.created_at,
                last_error=conn.last_error,
            )
            for conn in connections
        ]
        
        return GoogleDriveConnectionListResponse(
            connections=connection_responses,
            total=len(connections),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to list connections: {str(e)}",
        )


@router.delete("/connections/{connection_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_connection(
    connection_id: uuid.UUID,
    current_org: dict[str, Any] = Depends(require_authenticated),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Delete a Google Drive connection."""
    try:
        oauth_service = GoogleDriveOAuthService(db)
        await oauth_service.delete_connection(connection_id)
    except NotFound as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to delete connection: {str(e)}",
        )


# =============================================================================
# Drive Management Endpoints
# =============================================================================


@router.get("/drives/discover", response_model=GoogleDriveDiscoveryListResponse)
async def discover_drives(
    connection_id: uuid.UUID,
    current_org: dict[str, Any] = Depends(require_authenticated),
    db: AsyncSession = Depends(get_db),
) -> GoogleDriveDiscoveryListResponse:
    """Discover available Google Drives (My Drive + Shared Drives)."""
    try:
        drive_service = GoogleDriveService(db)
        
        drives = await drive_service.discover_drives(connection_id)
        
        drive_responses = [
            GoogleDriveDiscoveryResponse(
                google_drive_id=drive["google_drive_id"],
                drive_name=drive["drive_name"],
                drive_type=drive["drive_type"],
                created_by_email=drive.get("created_by_email"),
                created_date=drive.get("created_date"),
                is_connected=False,  # deferred to v1.0.1 — needs ConnectionRepository.find_by_org()
            )
            for drive in drives
        ]
        
        return GoogleDriveDiscoveryListResponse(
            drives=drive_responses,
            total=len(drive_responses),
        )
    except NotFound as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except ValidationError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to discover drives: {str(e)}",
        )


@router.get("/drives", response_model=GoogleDriveListResponse)
async def list_drives(
    connection_id: Optional[uuid.UUID] = None,
    current_org: dict[str, Any] = Depends(require_authenticated),
    db: AsyncSession = Depends(get_db),
) -> GoogleDriveListResponse:
    """List all connected Google Drives.

    ``connection_id`` is optional: when omitted, every drive belonging to the
    caller's org is returned. When provided, the list is scoped to that
    connection. Pass user_id_org via ``current_org`` so the unscoped branch
    is still tenant-isolated.
    """
    try:
        drive_service = GoogleDriveService(db)
        org_id = (
            uuid.UUID(current_org["org_id"])
            if connection_id is None and current_org.get("org_id")
            else None
        )
        drives = await drive_service.list_drives(
            connection_id=connection_id, org_id=org_id
        )
        
        drive_responses = [
            GoogleDriveResponse(
                id=drive.id,
                connection_id=drive.connection_id,
                google_drive_id=drive.google_drive_id,
                drive_name=drive.drive_name,
                drive_type=drive.drive_type,
                is_active=drive.is_active,
                sync_enabled=drive.sync_enabled,
                auto_sync_enabled=drive.auto_sync_enabled,
                sync_interval_hours=drive.sync_interval_hours,
                created_by_email=drive.created_by_email,
                created_date=drive.created_date,
                last_sync_at=drive.last_sync_at,
                last_successful_sync_at=drive.last_successful_sync_at,
                next_sync_at=drive.next_sync_at,
                webhook_enabled=drive.webhook_enabled,
                last_sync_error=drive.last_sync_error,
                last_sync_error_at=drive.last_sync_error_at,
                created_at=drive.created_at,
                updated_at=drive.updated_at,
            )
            for drive in drives
        ]
        
        return GoogleDriveListResponse(
            drives=drive_responses,
            total=len(drive_responses),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to list drives: {str(e)}",
        )


@router.get("/drives/{drive_id}", response_model=GoogleDriveResponse)
async def get_drive(
    drive_id: uuid.UUID,
    current_org: dict[str, Any] = Depends(require_authenticated),
    db: AsyncSession = Depends(get_db),
) -> GoogleDriveResponse:
    """Get a specific Google Drive."""
    try:
        drive_service = GoogleDriveService(db)
        drive = await drive_service.get_drive(drive_id)
        
        return GoogleDriveResponse(
            id=drive.id,
            connection_id=drive.connection_id,
            google_drive_id=drive.google_drive_id,
            drive_name=drive.drive_name,
            drive_type=drive.drive_type,
            is_active=drive.is_active,
            sync_enabled=drive.sync_enabled,
            auto_sync_enabled=drive.auto_sync_enabled,
            sync_interval_hours=drive.sync_interval_hours,
            created_by_email=drive.created_by_email,
            created_date=drive.created_date,
            last_sync_at=drive.last_sync_at,
            last_successful_sync_at=drive.last_successful_sync_at,
            next_sync_at=drive.next_sync_at,
            webhook_enabled=drive.webhook_enabled,
            last_sync_error=drive.last_sync_error,
            last_sync_error_at=drive.last_sync_error_at,
            created_at=drive.created_at,
            updated_at=drive.updated_at,
        )
    except NotFound as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to get drive: {str(e)}",
        )


@router.post("/drives/connect", response_model=GoogleDriveResponse, status_code=status.HTTP_201_CREATED)
async def connect_drive(
    drive_create: GoogleDriveCreate,
    current_org: dict[str, Any] = Depends(require_authenticated),
    db: AsyncSession = Depends(get_db),
) -> GoogleDriveResponse:
    """Connect a Google Drive for synchronization."""
    try:
        drive_service = GoogleDriveService(db)
        drive = await drive_service.connect_drive(
            connection_id=drive_create.connection_id,
            google_drive_id=drive_create.google_drive_id,
            drive_name=drive_create.drive_name,
            drive_type=drive_create.drive_type,
            sync_enabled=drive_create.sync_enabled,
            auto_sync_enabled=drive_create.auto_sync_enabled,
            sync_interval_hours=drive_create.sync_interval_hours,
            webhook_enabled=drive_create.webhook_enabled,
        )
        
        return GoogleDriveResponse(
            id=drive.id,
            connection_id=drive.connection_id,
            google_drive_id=drive.google_drive_id,
            drive_name=drive.drive_name,
            drive_type=drive.drive_type,
            is_active=drive.is_active,
            sync_enabled=drive.sync_enabled,
            auto_sync_enabled=drive.auto_sync_enabled,
            sync_interval_hours=drive.sync_interval_hours,
            created_by_email=drive.created_by_email,
            created_date=drive.created_date,
            last_sync_at=drive.last_sync_at,
            last_successful_sync_at=drive.last_successful_sync_at,
            next_sync_at=drive.next_sync_at,
            webhook_enabled=drive.webhook_enabled,
            last_sync_error=drive.last_sync_error,
            last_sync_error_at=drive.last_sync_error_at,
            created_at=drive.created_at,
            updated_at=drive.updated_at,
        )
    except NotFound as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except Conflict as e:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(e),
        )
    except ValidationError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to connect drive: {str(e)}",
        )


@router.patch("/drives/{drive_id}", response_model=GoogleDriveResponse)
async def update_drive(
    drive_id: uuid.UUID,
    drive_update: GoogleDriveUpdate,
    current_org: dict[str, Any] = Depends(require_authenticated),
    db: AsyncSession = Depends(get_db),
) -> GoogleDriveResponse:
    """Update Google Drive configuration."""
    try:
        drive_service = GoogleDriveService(db)
        drive = await drive_service.update_drive(
            drive_id=drive_id,
            is_active=drive_update.is_active,
            sync_enabled=drive_update.sync_enabled,
            auto_sync_enabled=drive_update.auto_sync_enabled,
            sync_interval_hours=drive_update.sync_interval_hours,
            webhook_enabled=drive_update.webhook_enabled,
        )
        
        return GoogleDriveResponse(
            id=drive.id,
            connection_id=drive.connection_id,
            google_drive_id=drive.google_drive_id,
            drive_name=drive.drive_name,
            drive_type=drive.drive_type,
            is_active=drive.is_active,
            sync_enabled=drive.sync_enabled,
            auto_sync_enabled=drive.auto_sync_enabled,
            sync_interval_hours=drive.sync_interval_hours,
            created_by_email=drive.created_by_email,
            created_date=drive.created_date,
            last_sync_at=drive.last_sync_at,
            last_successful_sync_at=drive.last_successful_sync_at,
            next_sync_at=drive.next_sync_at,
            webhook_enabled=drive.webhook_enabled,
            last_sync_error=drive.last_sync_error,
            last_sync_error_at=drive.last_sync_error_at,
            created_at=drive.created_at,
            updated_at=drive.updated_at,
        )
    except NotFound as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to update drive: {str(e)}",
        )


@router.delete("/drives/{drive_id}", status_code=status.HTTP_204_NO_CONTENT)
async def disconnect_drive(
    drive_id: uuid.UUID,
    current_org: dict[str, Any] = Depends(require_authenticated),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Disconnect a Google Drive."""
    try:
        drive_service = GoogleDriveService(db)
        await drive_service.disconnect_drive(drive_id)
    except NotFound as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to disconnect drive: {str(e)}",
        )


# =============================================================================
# Folder Management Endpoints
# =============================================================================


@router.get("/folders/discover", response_model=GoogleDriveFolderDiscoveryListResponse)
async def discover_folders(
    drive_id: uuid.UUID,
    parent_folder_id: str | None = None,
    current_org: dict[str, Any] = Depends(require_authenticated),
    db: AsyncSession = Depends(get_db),
) -> GoogleDriveFolderDiscoveryListResponse:
    """Discover folders in a Google Drive."""
    try:
        folder_service = GoogleDriveFolderService(db)
        
        folders = await folder_service.discover_folders(
            drive_id=drive_id,
            parent_folder_id=parent_folder_id,
        )
        
        folder_responses = [
            GoogleDriveFolderDiscoveryResponse(
                google_folder_id=folder["google_folder_id"],
                folder_name=folder["folder_name"],
                folder_path=folder.get("folder_path"),
                created_by_email=folder.get("created_by_email"),
                created_date=folder.get("created_date"),
                modified_date=folder.get("modified_date"),
                file_count=folder.get("file_count", 0),
                is_synced=False,  # deferred to v1.0.1 — needs folder sync lookup
            )
            for folder in folders
        ]
        
        return GoogleDriveFolderDiscoveryListResponse(
            folders=folder_responses,
            total=len(folder_responses),
        )
    except NotFound as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except ValidationError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to discover folders: {str(e)}",
        )


@router.get("/folders", response_model=GoogleDriveFolderListResponse)
async def list_folders(
    drive_id: uuid.UUID | None = None,
    current_org: dict[str, Any] = Depends(require_authenticated),
    db: AsyncSession = Depends(get_db),
) -> GoogleDriveFolderListResponse:
    """List all synced folders in a Google Drive (or the caller's org)."""
    try:
        folder_service = GoogleDriveFolderService(db)
        org_id = (
            uuid.UUID(current_org["org_id"])
            if drive_id is None and current_org.get("org_id")
            else None
        )
        folders = await folder_service.list_folders(drive_id, org_id=org_id)
        
        folder_responses = [
            GoogleDriveFolderResponse(
                id=folder.id,
                drive_id=folder.drive_id,
                google_folder_id=folder.google_folder_id,
                folder_name=folder.folder_name,
                folder_path=folder.folder_path,
                is_active=folder.is_active,
                sync_enabled=folder.sync_enabled,
                sync_status=folder.sync_status,
                total_files=folder.total_files,
                synced_files=folder.synced_files,
                failed_files=folder.failed_files,
                last_sync_at=folder.last_sync_at,
                last_successful_sync_at=folder.last_successful_sync_at,
                sync_file_types=folder.sync_file_types,
                created_by_email=folder.created_by_email,
                created_date=folder.created_date,
                modified_date=folder.modified_date,
                last_sync_error=folder.last_sync_error,
                last_sync_error_at=folder.last_sync_error_at,
                created_at=folder.created_at,
                updated_at=folder.updated_at,
            )
            for folder in folders
        ]
        
        return GoogleDriveFolderListResponse(
            folders=folder_responses,
            total=len(folder_responses),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to list folders: {str(e)}",
        )


@router.get("/folders/{folder_id}", response_model=GoogleDriveFolderResponse)
async def get_folder(
    folder_id: uuid.UUID,
    current_org: dict[str, Any] = Depends(require_authenticated),
    db: AsyncSession = Depends(get_db),
) -> GoogleDriveFolderResponse:
    """Get a specific synced folder."""
    try:
        folder_service = GoogleDriveFolderService(db)
        folder = await folder_service.get_folder(folder_id)
        
        return GoogleDriveFolderResponse(
            id=folder.id,
            drive_id=folder.drive_id,
            google_folder_id=folder.google_folder_id,
            folder_name=folder.folder_name,
            folder_path=folder.folder_path,
            is_active=folder.is_active,
            sync_enabled=folder.sync_enabled,
            sync_status=folder.sync_status,
            total_files=folder.total_files,
            synced_files=folder.synced_files,
            failed_files=folder.failed_files,
            last_sync_at=folder.last_sync_at,
            last_successful_sync_at=folder.last_successful_sync_at,
            sync_file_types=folder.sync_file_types,
            created_by_email=folder.created_by_email,
            created_date=folder.created_date,
            modified_date=folder.modified_date,
            last_sync_error=folder.last_sync_error,
            last_sync_error_at=folder.last_sync_error_at,
            created_at=folder.created_at,
            updated_at=folder.updated_at,
        )
    except NotFound as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to get folder: {str(e)}",
        )


@router.post("/folders", response_model=GoogleDriveFolderResponse, status_code=status.HTTP_201_CREATED)
async def add_folder(
    folder_create: GoogleDriveFolderCreate,
    current_org: dict[str, Any] = Depends(require_authenticated),
    db: AsyncSession = Depends(get_db),
) -> GoogleDriveFolderResponse:
    """Add a folder for synchronization."""
    try:
        folder_service = GoogleDriveFolderService(db)
        folder = await folder_service.add_folder(
            drive_id=folder_create.drive_id,
            google_folder_id=folder_create.google_folder_id,
            folder_name=folder_create.folder_name,
            folder_path=folder_create.folder_path,
            sync_enabled=folder_create.sync_enabled,
            sync_file_types=folder_create.sync_file_types,
        )
        
        return GoogleDriveFolderResponse(
            id=folder.id,
            drive_id=folder.drive_id,
            google_folder_id=folder.google_folder_id,
            folder_name=folder.folder_name,
            folder_path=folder.folder_path,
            is_active=folder.is_active,
            sync_enabled=folder.sync_enabled,
            sync_status=folder.sync_status,
            total_files=folder.total_files,
            synced_files=folder.synced_files,
            failed_files=folder.failed_files,
            last_sync_at=folder.last_sync_at,
            last_successful_sync_at=folder.last_successful_sync_at,
            sync_file_types=folder.sync_file_types,
            created_by_email=folder.created_by_email,
            created_date=folder.created_date,
            modified_date=folder.modified_date,
            last_sync_error=folder.last_sync_error,
            last_sync_error_at=folder.last_sync_error_at,
            created_at=folder.created_at,
            updated_at=folder.updated_at,
        )
    except NotFound as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except Conflict as e:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(e),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to add folder: {str(e)}",
        )


@router.patch("/folders/{folder_id}", response_model=GoogleDriveFolderResponse)
async def update_folder(
    folder_id: uuid.UUID,
    folder_update: GoogleDriveFolderUpdate,
    current_org: dict[str, Any] = Depends(require_authenticated),
    db: AsyncSession = Depends(get_db),
) -> GoogleDriveFolderResponse:
    """Update folder configuration."""
    try:
        folder_service = GoogleDriveFolderService(db)
        folder = await folder_service.update_folder(
            folder_id=folder_id,
            is_active=folder_update.is_active,
            sync_enabled=folder_update.sync_enabled,
            sync_file_types=folder_update.sync_file_types,
        )
        
        return GoogleDriveFolderResponse(
            id=folder.id,
            drive_id=folder.drive_id,
            google_folder_id=folder.google_folder_id,
            folder_name=folder.folder_name,
            folder_path=folder.folder_path,
            is_active=folder.is_active,
            sync_enabled=folder.sync_enabled,
            sync_status=folder.sync_status,
            total_files=folder.total_files,
            synced_files=folder.synced_files,
            failed_files=folder.failed_files,
            last_sync_at=folder.last_sync_at,
            last_successful_sync_at=folder.last_successful_sync_at,
            sync_file_types=folder.sync_file_types,
            created_by_email=folder.created_by_email,
            created_date=folder.created_date,
            modified_date=folder.modified_date,
            last_sync_error=folder.last_sync_error,
            last_sync_error_at=folder.last_sync_error_at,
            created_at=folder.created_at,
            updated_at=folder.updated_at,
        )
    except NotFound as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to update folder: {str(e)}",
        )


@router.delete("/folders/{folder_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_folder(
    folder_id: uuid.UUID,
    current_org: dict[str, Any] = Depends(require_authenticated),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Remove a folder from synchronization."""
    try:
        folder_service = GoogleDriveFolderService(db)
        await folder_service.remove_folder(folder_id)
    except NotFound as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to remove folder: {str(e)}",
        )


# =============================================================================
# Sync Management Endpoints
# =============================================================================


@router.post("/sync", response_model=GoogleDriveSyncResponse, status_code=status.HTTP_202_ACCEPTED)
async def trigger_sync(
    sync_request: GoogleDriveSyncRequest,
    current_org: dict[str, Any] = Depends(require_authenticated),
    db: AsyncSession = Depends(get_db),
) -> GoogleDriveSyncResponse:
    """Trigger a synchronization operation."""
    try:
        sync_service = GoogleDriveSyncService(db)
        
        # Get current user ID from request (simplified)
        current_user_id = current_org.get("user_id")  # type: ignore
        
        sync_history = await sync_service.trigger_sync(
            drive_id=sync_request.drive_id,
            folder_id=sync_request.folder_id,
            sync_type=sync_request.sync_type,
            force_full_sync=sync_request.force_full_sync,
            triggered_by_user_id=uuid.UUID(current_user_id) if current_user_id else None,
        )
        
        return GoogleDriveSyncResponse(
            sync_id=sync_history.id,
            drive_id=sync_history.drive_id,
            folder_id=sync_history.folder_id,
            sync_type=sync_history.sync_type,
            status=sync_history.status,
            started_at=sync_history.started_at,
            completed_at=sync_history.completed_at,
            duration_seconds=sync_history.duration_seconds,
            files_processed=sync_history.files_processed,
            files_succeeded=sync_history.files_succeeded,
            files_failed=sync_history.files_failed,
            files_skipped=sync_history.files_skipped,
            content_stats=sync_history.content_stats,
            triggered_by=sync_history.triggered_by,
            webhook_event_id=sync_history.webhook_event_id,
            error_message=sync_history.error_message,
            error_details=sync_history.error_details,
        )
    except NotFound as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except ValidationError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to trigger sync: {str(e)}",
        )


@router.get("/sync/status/{sync_history_id}", response_model=GoogleDriveSyncResponse)
async def get_sync_status(
    sync_history_id: uuid.UUID,
    current_org: dict[str, Any] = Depends(require_authenticated),
    db: AsyncSession = Depends(get_db),
) -> GoogleDriveSyncResponse:
    """Get sync operation status."""
    try:
        sync_service = GoogleDriveSyncService(db)
        sync_history = await sync_service.get_sync_status(sync_history_id)
        
        return GoogleDriveSyncResponse(
            sync_id=sync_history.id,
            drive_id=sync_history.drive_id,
            folder_id=sync_history.folder_id,
            sync_type=sync_history.sync_type,
            status=sync_history.status,
            started_at=sync_history.started_at,
            completed_at=sync_history.completed_at,
            duration_seconds=sync_history.duration_seconds,
            files_processed=sync_history.files_processed,
            files_succeeded=sync_history.files_succeeded,
            files_failed=sync_history.files_failed,
            files_skipped=sync_history.files_skipped,
            content_stats=sync_history.content_stats,
            triggered_by=sync_history.triggered_by,
            webhook_event_id=sync_history.webhook_event_id,
            error_message=sync_history.error_message,
            error_details=sync_history.error_details,
        )
    except NotFound as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to get sync status: {str(e)}",
        )


@router.get("/sync/history", response_model=GoogleDriveSyncHistoryListResponse)
async def get_sync_history(
    drive_id: uuid.UUID | None = None,
    folder_id: uuid.UUID | None = None,
    limit: int = 50,
    current_org: dict[str, Any] = Depends(require_authenticated),
    db: AsyncSession = Depends(get_db),
) -> GoogleDriveSyncHistoryListResponse:
    """Get sync history for a drive, folder, or the caller's org."""
    try:
        sync_service = GoogleDriveSyncService(db)
        org_id = (
            uuid.UUID(current_org["org_id"])
            if drive_id is None and current_org.get("org_id")
            else None
        )

        sync_history_list = await sync_service.get_sync_history(
            drive_id=drive_id,
            folder_id=folder_id,
            limit=limit,
            org_id=org_id,
        )
        
        sync_history_responses = [
            GoogleDriveSyncHistoryResponse(
                id=sync.id,
                drive_id=sync.drive_id,
                folder_id=sync.folder_id,
                sync_type=sync.sync_type,
                status=sync.status,
                started_at=sync.started_at,
                completed_at=sync.completed_at,
                duration_seconds=sync.duration_seconds,
                files_processed=sync.files_processed,
                files_succeeded=sync.files_succeeded,
                files_failed=sync.files_failed,
                files_skipped=sync.files_skipped,
                content_stats=sync.content_stats,
                triggered_by=sync.triggered_by,
                triggered_by_user_id=sync.triggered_by_user_id,
                webhook_event_id=sync.webhook_event_id,
                error_message=sync.error_message,
                error_details=sync.error_details,
                retry_count=sync.retry_count,
                is_retry=sync.is_retry,
                created_at=sync.created_at,
                updated_at=sync.updated_at,
            )
            for sync in sync_history_list
        ]
        
        return GoogleDriveSyncHistoryListResponse(
            sync_history=sync_history_responses,
            total=len(sync_history_responses),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to get sync history: {str(e)}",
        )


# =============================================================================
# Metrics Endpoints
# =============================================================================


@router.get("/metrics/summary", response_model=GoogleDriveMetricsSummary)
async def get_metrics_summary(
    current_org: dict[str, Any] = Depends(require_authenticated),
    db: AsyncSession = Depends(get_db),
) -> GoogleDriveMetricsSummary:
    """Return the rolling 24-hour Google Drive metrics summary."""
    try:
        org_id = uuid.UUID(current_org["org_id"])
        summary = await GoogleDriveMetricsService(db).get_metrics_summary(org_id)
        return GoogleDriveMetricsSummary(**summary)
    except (ValueError, KeyError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid organization identity",
        ) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to get metrics summary: {exc}",
        ) from exc


@router.get("/metrics", response_model=GoogleDriveMetricsListResponse)
async def get_metrics(
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    limit: int = 50,
    current_org: dict[str, Any] = Depends(require_authenticated),
    db: AsyncSession = Depends(get_db),
) -> GoogleDriveMetricsListResponse:
    """Return persisted Google Drive metric snapshots for the organization."""
    if limit < 1 or limit > 500:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="limit must be between 1 and 500",
        )
    try:
        org_id = uuid.UUID(current_org["org_id"])
        metrics = await GoogleDriveMetricsService(db).get_metrics(
            org_id=org_id,
            start_date=start_date,
            end_date=end_date,
            limit=limit,
        )
        return GoogleDriveMetricsListResponse(
            metrics=[GoogleDriveMetricsResponse.model_validate(metric, from_attributes=True) for metric in metrics],
            total=len(metrics),
        )
    except (ValueError, KeyError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid organization identity",
        ) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to get metrics: {exc}",
        ) from exc


# =============================================================================
# Webhook endpoint
# =============================================================================


@router.post("/webhook/notification", status_code=status.HTTP_200_OK)
async def handle_webhook_notification(
    request: Request,
    x_goog_channel_id: str = Header(..., alias="X-Goog-Channel-ID"),
    x_goog_message_number: str = Header(..., alias="X-Goog-Message-Number"),
    x_goog_resource_state: str = Header(..., alias="X-Goog-Resource-State"),
    x_goog_resource_id: str = Header(..., alias="X-Goog-Resource-ID"),
    x_goog_channel_token: str | None = Header(None, alias="X-Goog-Channel-Token"),
    x_goog_channel_expiration: str | None = Header(None, alias="X-Goog-Channel-Expiration"),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    """Handle Google Drive push notification.

    Validates the channel token (when provided) and dispatches the
    notification to :class:`GoogleDriveWebhookService` for sync handling.
    """
    try:
        headers = {
            "X-Goog-Channel-ID": x_goog_channel_id,
            "X-Goog-Message-Number": x_goog_message_number,
            "X-Goog-Resource-State": x_goog_resource_state,
            "X-Goog-Resource-ID": x_goog_resource_id,
            "X-Goog-Channel-Token": x_goog_channel_token,
            "X-Goog-Channel-Expiration": x_goog_channel_expiration,
        }
        from docintel_api.modules.googledrive.services.webhook_service import GoogleDriveWebhookService

        service = GoogleDriveWebhookService(db)
        await service.handle_notification(
            channel_id=x_goog_channel_id,
            resource_id=x_goog_resource_id,
            resource_state=x_goog_resource_state,
            message_number=x_goog_message_number,
            headers=headers,
        )
        return {"status": "ok"}
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"webhook processing failed: {exc}",
        ) from exc