"""Google Drive integration tests.

Per Sprint 9 requirements for Google Drive MCP Connector.
End-to-end integration tests for Google Drive operations.
"""

import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.modules.googledrive.models import (
    GoogleDrive,
    GoogleDriveConnection,
    GoogleDriveFolder,
    GoogleDriveSyncHistory,
    GoogleDriveSyncStatus,
)


# =============================================================================
# OAuth Integration Tests
# =============================================================================


@pytest.mark.asyncio
async def test_oauth_flow_end_to_end(
    client: AsyncClient,
    headers: dict[str, str],
    org_id: uuid.UUID,
) -> None:
    """Test complete OAuth flow from URL generation to connection."""
    # Generate OAuth URL
    oauth_response = await client.post(
        f"/googledrive/oauth/url?org_id={org_id}",
        headers=headers,
    )
    
    assert oauth_response.status_code == 200
    oauth_data = oauth_response.json()
    assert "oauth_url" in oauth_data
    assert "state" in oauth_data
    
    # Mock OAuth callback
    with patch("httpx.AsyncClient.post") as mock_post, \
         patch("docintel_api.modules.googledrive.services.oauth_service.GoogleDriveOAuthService._get_user_info") as mock_user_info:
        
        # Mock token response
        mock_response = MagicMock()
        mock_response.json.return_value = {
            "access_token": "test_access_token",
            "refresh_token": "test_refresh_token",
            "expires_in": 3600,
        }
        mock_response.raise_for_status = MagicMock()
        mock_post.return_value.__aenter__.return_value = mock_response
        
        # Mock user info
        mock_user_info.return_value = {
            "id": "123456789012345678901",
            "email": "test@example.com",
            "name": "Test User",
            "picture": "https://example.com/photo.jpg",
        }
        
        # Process OAuth callback
        callback_response = await client.post(
            "/googledrive/oauth/callback",
            json={
                "code": "test_auth_code",
                "state": oauth_data["state"],
            },
            headers=headers,
        )
        
        assert callback_response.status_code == 200
        connection_data = callback_response.json()
        assert connection_data["google_email"] == "test@example.com"
        assert connection_data["status"] == "active"


# =============================================================================
# Drive Integration Tests
# =============================================================================


@pytest.mark.asyncio
async def test_drive_connection_flow(
    client: AsyncClient,
    headers: dict[str, str],
    test_connection: GoogleDriveConnection,
) -> None:
    """Test complete drive connection flow."""
    # Discover drives
    with patch("googleapiclient.discovery.build"):
        discover_response = await client.get(
            f"/googledrive/drives/discover?connection_id={test_connection.id}",
            headers=headers,
        )
        
        assert discover_response.status_code == 200
        drives_data = discover_response.json()
        assert "drives" in drives_data
        assert isinstance(drives_data["drives"], list)
        
        if drives_data["drives"]:
            # Connect first drive
            drive_data = drives_data["drives"][0]
            
            connect_response = await client.post(
                "/googledrive/drives/connect",
                json={
                    "connection_id": str(test_connection.id),
                    "google_drive_id": drive_data["google_drive_id"],
                    "drive_name": drive_data["drive_name"],
                    "drive_type": drive_data["drive_type"],
                },
                headers=headers,
            )
            
            assert connect_response.status_code == 201
            connected_drive = connect_response.json()
            assert connected_drive["google_drive_id"] == drive_data["google_drive_id"]
            assert connected_drive["sync_enabled"] is True


@pytest.mark.asyncio
async def test_drive_management(
    client: AsyncClient,
    headers: dict[str, str],
    test_drive: GoogleDrive,
) -> None:
    """Test drive management operations."""
    # List drives
    list_response = await client.get(
        f"/googledrive/drives?connection_id={test_drive.connection_id}",
        headers=headers,
    )
    
    assert list_response.status_code == 200
    drives_data = list_response.json()
    assert len(drives_data["drives"]) >= 1
    
    # Get specific drive
    get_response = await client.get(
        f"/googledrive/drives/{test_drive.id}",
        headers=headers,
    )
    
    assert get_response.status_code == 200
    drive_data = get_response.json()
    assert drive_data["id"] == str(test_drive.id)
    assert drive_data["google_drive_id"] == test_drive.google_drive_id
    
    # Update drive
    update_response = await client.patch(
        f"/googledrive/drives/{test_drive.id}",
        json={"status": "inactive"},
        headers=headers,
    )
    
    assert update_response.status_code == 200
    updated_drive = update_response.json()
    assert updated_drive["is_active"] is False


# =============================================================================
# Folder Integration Tests
# =============================================================================


@pytest.mark.asyncio
async def test_folder_discovery_and_sync(
    client: AsyncClient,
    headers: dict[str, str],
    test_drive: GoogleDrive,
) -> None:
    """Test complete folder discovery and sync flow."""
    # Discover folders
    with patch("googleapiclient.discovery.build"):
        discover_response = await client.get(
            f"/googledrive/folders/discover?drive_id={test_drive.id}",
            headers=headers,
        )
        
        assert discover_response.status_code == 200
        folders_data = discover_response.json()
        assert "folders" in folders_data
        assert isinstance(folders_data["folders"], list)
        
        if folders_data["folders"]:
            # Add first folder for sync
            folder_data = folders_data["folders"][0]
            
            add_response = await client.post(
                "/googledrive/folders",
                json={
                    "drive_id": str(test_drive.id),
                    "google_folder_id": folder_data["google_folder_id"],
                    "folder_name": folder_data["folder_name"],
                    "folder_path": folder_data.get("folder_path"),
                },
                headers=headers,
            )
            
            assert add_response.status_code == 201
            added_folder = add_response.json()
            assert added_folder["google_folder_id"] == folder_data["google_folder_id"]
            assert added_folder["sync_enabled"] is True


@pytest.mark.asyncio
async def test_folder_operations(
    client: AsyncClient,
    headers: dict[str, str],
    test_folder: GoogleDriveFolder,
) -> None:
    """Test folder management operations."""
    # List folders
    list_response = await client.get(
        f"/googledrive/folders?drive_id={test_folder.drive_id}",
        headers=headers,
    )
    
    assert list_response.status_code == 200
    folders_data = list_response.json()
    assert len(folders_data["folders"]) >= 1
    
    # Get specific folder
    get_response = await client.get(
        f"/googledrive/folders/{test_folder.id}",
        headers=headers,
    )
    
    assert get_response.status_code == 200
    folder_data = get_response.json()
    assert folder_data["id"] == str(test_folder.id)
    assert folder_data["google_folder_id"] == test_folder.google_folder_id
    
    # Update folder
    update_response = await client.patch(
        f"/googledrive/folders/{test_folder.id}",
        json={"sync_file_types": ["pdf", "docx"]},
        headers=headers,
    )
    
    assert update_response.status_code == 200
    updated_folder = update_response.json()
    assert "pdf" in updated_folder["sync_file_types"]


# =============================================================================
# Sync Integration Tests
# =============================================================================


@pytest.mark.asyncio
async def test_sync_operations(
    client: AsyncClient,
    headers: dict[str, str],
    test_drive: GoogleDrive,
    test_folder: GoogleDriveFolder,
) -> None:
    """Test sync operations."""
    # Trigger folder sync
    sync_response = await client.post(
        "/googledrive/sync",
        json={
            "drive_id": str(test_drive.id),
            "folder_id": str(test_folder.id),
            "sync_type": "manual",
        },
        headers=headers,
    )
    
    assert sync_response.status_code == 202
    sync_data = sync_response.json()
    assert "sync_id" in sync_data
    assert sync_data["sync_type"] == "manual"
    
    sync_id = sync_data["sync_id"]
    
    # Get sync status
    status_response = await client.get(
        f"/googledrive/sync/status/{sync_id}",
        headers=headers,
    )
    
    assert status_response.status_code == 200
    status_data = status_response.json()
    assert status_data["sync_id"] == sync_id
    assert status_data["folder_id"] == str(test_folder.id)
    
    # Get sync history
    history_response = await client.get(
        f"/googledrive/sync/history?drive_id={test_drive.id}&folder_id={test_folder.id}",
        headers=headers,
    )
    
    assert history_response.status_code == 200
    history_data = history_response.json()
    assert len(history_data["sync_history"]) >= 1


# =============================================================================
# Error Handling Tests
# =============================================================================


@pytest.mark.asyncio
async def test_oauth_callback_invalid_state(
    client: AsyncClient,
    headers: dict[str, str],
) -> None:
    """Test OAuth callback with invalid state."""
    with pytest.raises(Exception):
        await client.post(
            "/googledrive/oauth/callback",
            json={
                "code": "test_auth_code",
                "state": "invalid_state",
            },
            headers=headers,
        )


@pytest.mark.asyncio
async def test_drive_not_found(
    client: AsyncClient,
    headers: dict[str, str],
) -> None:
    """Test accessing non-existent drive."""
    response = await client.get(
        f"/googledrive/drives/{uuid.uuid4()}",
        headers=headers,
    )
    
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_folder_not_found(
    client: AsyncClient,
    headers: dict[str, str],
) -> None:
    """Test accessing non-existent folder."""
    response = await client.get(
        f"/googledrive/folders/{uuid.uuid4()}",
        headers=headers,
    )
    
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_sync_history_not_found(
    client: AsyncClient,
    headers: dict[str, str],
) -> None:
    """Test accessing non-existent sync history."""
    response = await client.get(
        f"/googledrive/sync/status/{uuid.uuid4()}",
        headers=headers,
    )
    
    assert response.status_code == 404


# =============================================================================
# Permission Tests
# =============================================================================


@pytest.mark.asyncio
async def test_cross_org_access_denied(
    client: AsyncClient,
    headers: dict[str, str],
    test_drive: GoogleDrive,
    other_org_id: uuid.UUID,
) -> None:
    """Test cross-organization access is denied."""
    # Try to access drive with different org headers
    other_headers = {**headers, "X-Org-ID": str(other_org_id)}
    
    response = await client.get(
        f"/googledrive/drives/{test_drive.id}",
        headers=other_headers,
    )
    
    # Should be denied due to RLS
    assert response.status_code in [403, 404]


# =============================================================================
# Webhook Integration Tests
# =============================================================================


@pytest.mark.asyncio
async def test_webhook_notification(
    client: AsyncClient,
    test_drive: GoogleDrive,
) -> None:
    """Test webhook notification processing."""
    # Mock webhook notification
    headers = {
        "X-Goog-Channel-ID": "test_channel_123",
        "X-Goog-Message-Number": "1",
        "X-Goog-Resource-State": "exists",
        "X-Goog-Resource-ID": "resource_123",
    }
    
    # This would normally trigger sync operations
    # For testing, we just verify the endpoint accepts the request
    response = await client.post(
        "/googledrive/webhook/notification",
        headers=headers,
    )
    
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_webhook_health_check(
    client: AsyncClient,
) -> None:
    """Test webhook health check endpoint."""
    response = await client.get("/googledrive/webhook/health")
    
    assert response.status_code == 200
    health_data = response.json()
    assert health_data["status"] == "healthy"


# =============================================================================
# Metrics Integration Tests
# =============================================================================


@pytest.mark.asyncio
async def test_metrics_summary(
    client: AsyncClient,
    headers: dict[str, str],
) -> None:
    """Test metrics summary endpoint."""
    response = await client.get(
        "/googledrive/metrics/summary",
        headers=headers,
    )
    
    assert response.status_code == 200
    metrics_data = response.json()
    
    # Verify expected metric fields
    expected_fields = [
        "total_connections", "active_connections",
        "total_drives", "active_drives",
        "syncs_completed_24h", "files_indexed_24h",
    ]
    
    for field in expected_fields:
        assert field in metrics_data
        assert isinstance(metrics_data[field], (int, float))


@pytest.mark.asyncio
async def test_metrics_list(
    client: AsyncClient,
    headers: dict[str, str],
) -> None:
    """Test metrics list endpoint."""
    from datetime import timedelta
    
    start_date = (datetime.now(UTC) - timedelta(days=7)).isoformat()
    end_date = datetime.now(UTC).isoformat()
    
    response = await client.get(
        f"/googledrive/metrics?start_date={start_date}&end_date={end_date}&limit=10",
        headers=headers,
    )
    
    assert response.status_code == 200
    metrics_data = response.json()
    assert "metrics" in metrics_data
    assert "total" in metrics_data
    assert isinstance(metrics_data["metrics"], list)