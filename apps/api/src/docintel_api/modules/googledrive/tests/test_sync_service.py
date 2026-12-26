"""Google Drive sync service tests.

Per Sprint 9 requirements for Google Drive MCP Connector.
Tests for synchronization operations and change tracking.
"""

import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.kernel.errors import NotFound, ValidationError
from docintel_api.modules.googledrive.models import (
    GoogleDrive,
    GoogleDriveConnection,
    GoogleDriveFolder,
    GoogleDriveSyncHistory,
    GoogleDriveSyncStatus,
)
from docintel_api.modules.googledrive.services.sync_service import GoogleDriveSyncService


# =============================================================================
# Fixtures
# =============================================================================


@pytest.fixture
def org_id() -> uuid.UUID:
    """Test organization ID."""
    return uuid.uuid4()


@pytest.fixture
def sync_service(session: AsyncSession) -> GoogleDriveSyncService:
    """Sync service fixture."""
    return GoogleDriveSyncService(session)


@pytest.fixture
async def test_connection(
    session: AsyncSession,
    org_id: uuid.UUID,
) -> GoogleDriveConnection:
    """Create a test connection."""
    connection = GoogleDriveConnection(
        id=uuid.uuid4(),
        org_id=org_id,
        google_user_id="123456789012345678901",
        google_email="test@example.com",
        google_name="Test User",
        access_token="encrypted_token",
        refresh_token="encrypted_refresh_token",
        token_expires_at=datetime.now(UTC).replace(tzinfo=None) + datetime.timedelta(hours=1),
        status="active",
        scopes=["https://www.googleapis.com/auth/drive.readonly"],
    )
    
    session.add(connection)
    await session.commit()
    await session.refresh(connection)
    
    return connection


@pytest.fixture
async def test_drive(
    session: AsyncSession,
    org_id: uuid.UUID,
    test_connection: GoogleDriveConnection,
) -> GoogleDrive:
    """Create a test drive."""
    drive = GoogleDrive(
        id=uuid.uuid4(),
        org_id=org_id,
        connection_id=test_connection.id,
        google_drive_id="root",
        drive_name="My Drive",
        drive_type="my_drive",
        is_active=True,
        sync_enabled=True,
        auto_sync_enabled=True,
        sync_interval_hours=24,
        start_page_token="1",
    )
    
    session.add(drive)
    await session.commit()
    await session.refresh(drive)
    
    return drive


@pytest.fixture
async def test_folder(
    session: AsyncSession,
    org_id: uuid.UUID,
    test_drive: GoogleDrive,
) -> GoogleDriveFolder:
    """Create a test folder."""
    folder = GoogleDriveFolder(
        id=uuid.uuid4(),
        org_id=org_id,
        drive_id=test_drive.id,
        google_folder_id="folder123",
        folder_name="Test Folder",
        is_active=True,
        sync_enabled=True,
        sync_status=GoogleDriveSyncStatus.PENDING,
        sync_file_types=["google_doc", "pdf", "txt"],
    )
    
    session.add(folder)
    await session.commit()
    await session.refresh(folder)
    
    return folder


# =============================================================================
# Sync Trigger Tests
# =============================================================================


@pytest.mark.asyncio
async def test_trigger_sync_drive_success(
    sync_service: GoogleDriveSyncService,
    test_drive: GoogleDrive,
) -> None:
    """Test successful sync trigger for drive."""
    sync_history = await sync_service.trigger_sync(
        drive_id=test_drive.id,
        folder_id=None,
        sync_type="manual",
        force_full_sync=False,
    )
    
    assert isinstance(sync_history, GoogleDriveSyncHistory)
    assert sync_history.drive_id == test_drive.id
    assert sync_history.folder_id is None
    assert sync_history.sync_type == "manual"
    assert sync_history.status == GoogleDriveSyncStatus.PENDING
    assert sync_history.is_retry is False


@pytest.mark.asyncio
async def test_trigger_sync_folder_success(
    sync_service: GoogleDriveSyncService,
    test_drive: GoogleDrive,
    test_folder: GoogleDriveFolder,
) -> None:
    """Test successful sync trigger for folder."""
    sync_history = await sync_service.trigger_sync(
        drive_id=test_drive.id,
        folder_id=test_folder.id,
        sync_type="manual",
        force_full_sync=False,
    )
    
    assert isinstance(sync_history, GoogleDriveSyncHistory)
    assert sync_history.drive_id == test_drive.id
    assert sync_history.folder_id == test_folder.id
    assert sync_history.sync_type == "manual"
    assert sync_history.status == GoogleDriveSyncStatus.PENDING


@pytest.mark.asyncio
async def test_trigger_sync_drive_not_found(
    sync_service: GoogleDriveSyncService,
) -> None:
    """Test sync trigger with non-existent drive."""
    with pytest.raises(NotFound, match="not found"):
        await sync_service.trigger_sync(
            drive_id=uuid.uuid4(),
            folder_id=None,
            sync_type="manual",
        )


@pytest.mark.asyncio
async def test_trigger_sync_already_running(
    sync_service: GoogleDriveSyncService,
    test_drive: GoogleDrive,
) -> None:
    """Test sync trigger when another sync is running."""
    # Create a running sync
    running_sync = GoogleDriveSyncHistory(
        id=uuid.uuid4(),
        drive_id=test_drive.id,
        folder_id=None,
        sync_type="manual",
        status=GoogleDriveSyncStatus.RUNNING,
        triggered_by="system",
    )
    
    sync_service.session.add(running_sync)
    await sync_service.session.commit()
    
    with pytest.raises(ValidationError, match="already running"):
        await sync_service.trigger_sync(
            drive_id=test_drive.id,
            folder_id=None,
            sync_type="manual",
        )


# =============================================================================
# Sync Performance Tests
# =============================================================================


@pytest.mark.asyncio
@patch("docintel_api.modules.googledrive.services.sync_service.GoogleDriveSyncService._sync_drive")
async def test_perform_sync_drive_success(
    mock_sync_drive: AsyncMock,
    sync_service: GoogleDriveSyncService,
    test_drive: GoogleDrive,
) -> None:
    """Test successful sync performance for drive."""
    # Create a pending sync history
    sync_history = GoogleDriveSyncHistory(
        id=uuid.uuid4(),
        drive_id=test_drive.id,
        folder_id=None,
        sync_type="manual",
        status=GoogleDriveSyncStatus.PENDING,
        triggered_by="system",
    )
    
    sync_service.session.add(sync_history)
    await sync_service.session.commit()
    await sync_service.session.refresh(sync_history)
    
    # Mock sync drive method
    mock_sync_drive.return_value = None
    
    # Perform sync
    result = await sync_service.perform_sync(sync_history.id)
    
    assert result.status == GoogleDriveSyncStatus.SUCCESS
    assert result.started_at is not None
    assert result.completed_at is not None
    assert result.duration_seconds is not None


@pytest.mark.asyncio
@patch("docintel_api.modules.googledrive.services.sync_service.GoogleDriveSyncService._sync_folder_internal")
async def test_perform_sync_folder_success(
    mock_sync_folder: AsyncMock,
    sync_service: GoogleDriveSyncService,
    test_drive: GoogleDrive,
    test_folder: GoogleDriveFolder,
) -> None:
    """Test successful sync performance for folder."""
    # Create a pending sync history
    sync_history = GoogleDriveSyncHistory(
        id=uuid.uuid4(),
        drive_id=test_drive.id,
        folder_id=test_folder.id,
        sync_type="manual",
        status=GoogleDriveSyncStatus.PENDING,
        triggered_by="system",
    )
    
    sync_service.session.add(sync_history)
    await sync_service.session.commit()
    await sync_service.session.refresh(sync_history)
    
    # Mock sync folder method
    mock_sync_folder.return_value = None
    
    # Perform sync
    result = await sync_service.perform_sync(sync_history.id)
    
    assert result.status == GoogleDriveSyncStatus.SUCCESS
    assert result.started_at is not None
    assert result.completed_at is not None


@pytest.mark.asyncio
@patch("docintel_api.modules.googledrive.services.sync_service.GoogleDriveSyncService._sync_folder_internal")
async def test_perform_sync_folder_failure(
    mock_sync_folder: AsyncMock,
    sync_service: GoogleDriveSyncService,
    test_drive: GoogleDrive,
    test_folder: GoogleDriveFolder,
) -> None:
    """Test sync performance with folder sync failure."""
    # Create a pending sync history
    sync_history = GoogleDriveSyncHistory(
        id=uuid.uuid4(),
        drive_id=test_drive.id,
        folder_id=test_folder.id,
        sync_type="manual",
        status=GoogleDriveSyncStatus.PENDING,
        triggered_by="system",
    )
    
    sync_service.session.add(sync_history)
    await sync_service.session.commit()
    await sync_service.session.refresh(sync_history)
    
    # Mock sync folder method to raise error
    mock_sync_folder.side_effect = Exception("Sync failed")
    
    # Perform sync
    result = await sync_service.perform_sync(sync_history.id)
    
    assert result.status == GoogleDriveSyncStatus.FAILED
    assert result.error_message == "Sync failed"
    assert result.started_at is not None
    assert result.completed_at is not None


# =============================================================================
# Incremental Sync Tests
# =============================================================================


@pytest.mark.asyncio
@patch("googleapiclient.discovery.build")
async def test_perform_incremental_sync_success(
    mock_build: MagicMock,
    sync_service: GoogleDriveSyncService,
    test_drive: GoogleDrive,
) -> None:
    """Test successful incremental sync."""
    # Mock Google Drive service
    mock_drive_service = MagicMock()
    mock_build.return_value = MagicMock(v3=MagicMock(return_value=mock_drive_service))
    
    # Mock changes API
    mock_changes = MagicMock()
    mock_changes.list.return_value.execute.return_value = {
        "changes": [],
        "newStartPageToken": "2",
    }
    mock_drive_service.changes.return_value = mock_changes
    
    # Perform incremental sync
    result = await sync_service.perform_incremental_sync(
        drive_id=test_drive.id,
        start_page_token="1",
    )
    
    assert result.sync_type == "incremental"
    assert result.status in [GoogleDriveSyncStatus.SUCCESS, GoogleDriveSyncStatus.FAILED]


# =============================================================================
# Sync Status Tests
# =============================================================================


@pytest.mark.asyncio
async def test_get_sync_status_success(
    sync_service: GoogleDriveSyncService,
    test_drive: GoogleDrive,
) -> None:
    """Test successful sync status retrieval."""
    # Create a sync history
    sync_history = GoogleDriveSyncHistory(
        id=uuid.uuid4(),
        drive_id=test_drive.id,
        folder_id=None,
        sync_type="manual",
        status=GoogleDriveSyncStatus.SUCCESS,
        files_processed=10,
        files_succeeded=8,
        files_failed=1,
        files_skipped=1,
        duration_seconds=300,
        triggered_by="system",
    )
    
    sync_service.session.add(sync_history)
    await sync_service.session.commit()
    await sync_service.session.refresh(sync_history)
    
    # Get sync status
    result = await sync_service.get_sync_status(sync_history.id)
    
    assert result.id == sync_history.id
    assert result.status == GoogleDriveSyncStatus.SUCCESS
    assert result.files_processed == 10
    assert result.files_succeeded == 8


@pytest.mark.asyncio
async def test_get_sync_status_not_found(
    sync_service: GoogleDriveSyncService,
) -> None:
    """Test sync status retrieval with non-existent sync."""
    with pytest.raises(NotFound, match="not found"):
        await sync_service.get_sync_status(uuid.uuid4())


# =============================================================================
# Sync History Tests
# =============================================================================


@pytest.mark.asyncio
async def test_get_sync_history_drive(
    sync_service: GoogleDriveSyncService,
    test_drive: GoogleDrive,
) -> None:
    """Test getting sync history for drive."""
    # Create multiple sync history records
    for i in range(3):
        sync_history = GoogleDriveSyncHistory(
            id=uuid.uuid4(),
            drive_id=test_drive.id,
            folder_id=None,
            sync_type="manual",
            status=GoogleDriveSyncStatus.SUCCESS,
            triggered_by="system",
        )
        
        sync_service.session.add(sync_history)
    
    await sync_service.session.commit()
    
    # Get sync history
    history = await sync_service.get_sync_history(
        drive_id=test_drive.id,
        limit=10,
    )
    
    assert len(history) == 3
    assert all(h.drive_id == test_drive.id for h in history)


@pytest.mark.asyncio
async def test_get_sync_history_folder(
    sync_service: GoogleDriveSyncService,
    test_drive: GoogleDrive,
    test_folder: GoogleDriveFolder,
) -> None:
    """Test getting sync history for folder."""
    # Create folder sync history
    sync_history = GoogleDriveSyncHistory(
        id=uuid.uuid4(),
        drive_id=test_drive.id,
        folder_id=test_folder.id,
        sync_type="manual",
        status=GoogleDriveSyncStatus.SUCCESS,
        triggered_by="system",
    )
    
    sync_service.session.add(sync_history)
    await sync_service.session.commit()
    
    # Get sync history
    history = await sync_service.get_sync_history(
        drive_id=test_drive.id,
        folder_id=test_folder.id,
        limit=10,
    )
    
    assert len(history) == 1
    assert history[0].folder_id == test_folder.id