"""Google Drive OAuth service tests.

Per Sprint 9 requirements for Google Drive MCP Connector.
Tests for OAuth flow, token management, and connection handling.
"""

import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.kernel.errors import Conflict, NotFound, ValidationError
from docintel_api.modules.googledrive.models import (
    GoogleDriveConnection,
    GoogleDriveConnectionStatus,
)
from docintel_api.modules.googledrive.services.oauth_service import GoogleDriveOAuthService


# =============================================================================
# Fixtures
# =============================================================================


@pytest.fixture
def org_id() -> uuid.UUID:
    """Test organization ID."""
    return uuid.uuid4()


@pytest.fixture
def oauth_service(session: AsyncSession) -> GoogleDriveOAuthService:
    """OAuth service fixture."""
    return GoogleDriveOAuthService(session)


@pytest.fixture
def sample_connection_data() -> dict[str, str]:
    """Sample Google OAuth response data."""
    return {
        "access_token": "test_access_token_12345",
        "refresh_token": "test_refresh_token_67890",
        "expires_in": 3600,
        "scope": "https://www.googleapis.com/auth/drive.readonly https://www.googleapis.com/auth/drive.metadata.readonly",
    }


@pytest.fixture
def sample_user_info() -> dict[str, str]:
    """Sample Google user info."""
    return {
        "id": "123456789012345678901",
        "email": "test@example.com",
        "name": "Test User",
        "picture": "https://example.com/photo.jpg",
    }


# =============================================================================
# OAuth URL Generation Tests
# =============================================================================


@pytest.mark.asyncio
async def test_generate_oauth_url_success(
    oauth_service: GoogleDriveOAuthService,
    org_id: uuid.UUID,
) -> None:
    """Test successful OAuth URL generation."""
    # Force credentials on the service instance — real Google client_id
    # is only available in production / staging environments. Without
    # this override the test would 400 instead of validating the URL
    # shape.
    oauth_service.client_id = "test-client-id.apps.googleusercontent.com"
    oauth_service.client_secret = "test-client-secret"

    result = await oauth_service.generate_oauth_url(org_id)

    assert "oauth_url" in result
    assert "state" in result
    assert "https://accounts.google.com/o/oauth2/v2/auth" in result["oauth_url"]
    assert result["state"]  # State should not be empty
    assert "drive.readonly" in result["oauth_url"]
    assert "openid" in result["oauth_url"]
    assert "userinfo.email" in result["oauth_url"]
    assert "userinfo.profile" in result["oauth_url"]
    assert "access_type=offline" in result["oauth_url"]
    assert "prompt=consent" in result["oauth_url"]


@pytest.mark.asyncio
async def test_generate_oauth_url_missing_credentials(
    oauth_service: GoogleDriveOAuthService,
    org_id: uuid.UUID,
) -> None:
    """Without configured client_id/secret the service raises ValidationError.

    Mirrors the production fail-fast behaviour — we don't want to
    silently produce OAuth URLs that 401 the moment Google sees them.
    """
    oauth_service.client_id = ""
    oauth_service.client_secret = ""
    with pytest.raises(ValidationError, match="not configured"):
        await oauth_service.generate_oauth_url(org_id)


# =============================================================================
# Token Exchange Tests
# =============================================================================


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
@patch("docintel_api.modules.googledrive.services.oauth_service.GoogleDriveOAuthService._get_user_info")
async def test_exchange_code_for_token_success(
    mock_get_user_info: AsyncMock,
    mock_httpx_post: AsyncMock,
    oauth_service: GoogleDriveOAuthService,
    org_id: uuid.UUID,
    sample_connection_data: dict[str, str],
    sample_user_info: dict[str, str],
) -> None:
    """Test successful code to token exchange."""
    # Mock HTTP response
    mock_response = MagicMock()
    mock_response.json.return_value = sample_connection_data
    mock_response.raise_for_status = MagicMock()
    mock_httpx_post.return_value.__aenter__.return_value = mock_response
    
    # Mock user info
    mock_get_user_info.return_value = sample_user_info
    
    # Perform exchange
    connection = await oauth_service.exchange_code_for_token(
        code="test_auth_code",
        state="test_state",
        org_id=org_id,
    )
    
    # Verify connection was created
    assert isinstance(connection, GoogleDriveConnection)
    assert connection.org_id == org_id
    assert connection.google_email == sample_user_info["email"]
    assert connection.google_name == sample_user_info["name"]
    assert connection.status == GoogleDriveConnectionStatus.ACTIVE
    assert "drive.readonly" in connection.scopes
    
    # Verify token storage
    assert connection.access_token  # Should be encrypted
    assert connection.refresh_token  # Should be encrypted
    assert connection.token_expires_at > datetime.now(UTC)


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_exchange_code_for_token_invalid_code(
    mock_httpx_post: AsyncMock,
    oauth_service: GoogleDriveOAuthService,
    org_id: uuid.UUID,
) -> None:
    """Test token exchange with invalid code."""
    # Mock HTTP error
    mock_httpx_post.side_effect = Exception("Invalid code")
    
    with pytest.raises(ValidationError, match="Failed to exchange code"):
        await oauth_service.exchange_code_for_token(
            code="invalid_code",
            state="test_state",
            org_id=org_id,
        )


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
@patch("docintel_api.modules.googledrive.services.oauth_service.GoogleDriveOAuthService._get_user_info")
async def test_exchange_code_for_token_missing_tokens(
    mock_get_user_info: AsyncMock,
    mock_httpx_post: AsyncMock,
    oauth_service: GoogleDriveOAuthService,
    org_id: uuid.UUID,
    sample_user_info: dict[str, str],
) -> None:
    """Test token exchange with missing tokens in response."""
    # Mock HTTP response with missing tokens
    mock_response = MagicMock()
    mock_response.json.return_value = {
        "access_token": None,  # Missing
        "refresh_token": "test_refresh_token",
    }
    mock_response.raise_for_status = MagicMock()
    mock_httpx_post.return_value.__aenter__.return_value = mock_response
    
    # Mock user info
    mock_get_user_info.return_value = sample_user_info
    
    with pytest.raises(ValidationError, match="Invalid token response"):
        await oauth_service.exchange_code_for_token(
            code="test_auth_code",
            state="test_state",
            org_id=org_id,
        )


# =============================================================================
# Token Refresh Tests
# =============================================================================


@pytest.mark.asyncio
async def test_refresh_access_token_success(
    oauth_service: GoogleDriveOAuthService,
    session: AsyncSession,
    org_id: uuid.UUID,
) -> None:
    """Test successful access token refresh."""
    # Create a test connection with expired token
    connection = GoogleDriveConnection(
        id=uuid.uuid4(),
        org_id=org_id,
        google_user_id="123456789012345678901",
        google_email="test@example.com",
        google_name="Test User",
        access_token="encrypted_expired_token",
        refresh_token="encrypted_refresh_token",
        token_expires_at=datetime.now(UTC) - timedelta(hours=1),  # Expired
        status=GoogleDriveConnectionStatus.ACTIVE,
        scopes=["https://www.googleapis.com/auth/drive.readonly"],
    )
    
    session.add(connection)
    await session.commit()
    await session.refresh(connection)
    
    with patch("httpx.AsyncClient.post") as mock_post:
        # Mock HTTP response
        mock_response = MagicMock()
        mock_response.json.return_value = {
            "access_token": "new_access_token_12345",
            "expires_in": 3600,
        }
        mock_response.raise_for_status = MagicMock()
        mock_post.return_value.__aenter__.return_value = mock_response
        
        # Refresh token
        updated_connection = await oauth_service.refresh_access_token(connection.id)
        
        # Verify token was refreshed
        assert updated_connection.status == GoogleDriveConnectionStatus.ACTIVE
        assert updated_connection.token_expires_at > datetime.now(UTC)
        assert updated_connection.last_error is None


@pytest.mark.asyncio
async def test_refresh_access_token_not_found(
    oauth_service: GoogleDriveOAuthService,
) -> None:
    """Test token refresh with non-existent connection."""
    with pytest.raises(NotFound, match="not found"):
        await oauth_service.refresh_access_token(uuid.uuid4())


@pytest.mark.asyncio
async def test_refresh_access_token_failed(
    oauth_service: GoogleDriveOAuthService,
    session: AsyncSession,
    org_id: uuid.UUID,
) -> None:
    """Test token refresh with API failure."""
    # Create a test connection
    connection = GoogleDriveConnection(
        id=uuid.uuid4(),
        org_id=org_id,
        google_user_id="123456789012345678901",
        google_email="test@example.com",
        google_name="Test User",
        access_token="encrypted_expired_token",
        refresh_token="encrypted_refresh_token",
        token_expires_at=datetime.now(UTC) - timedelta(hours=1),
        status=GoogleDriveConnectionStatus.ACTIVE,
        scopes=["https://www.googleapis.com/auth/drive.readonly"],
    )
    
    session.add(connection)
    await session.commit()
    await session.refresh(connection)
    
    with patch("httpx.AsyncClient.post") as mock_post:
        # Mock HTTP error
        mock_post.side_effect = Exception("API Error")
        
        with pytest.raises(ValidationError, match="Failed to refresh token"):
            await oauth_service.refresh_access_token(connection.id)


# =============================================================================
# Connection Management Tests
# =============================================================================


@pytest.mark.asyncio
async def test_get_connection_success(
    oauth_service: GoogleDriveOAuthService,
    session: AsyncSession,
    org_id: uuid.UUID,
) -> None:
    """Test successful connection retrieval."""
    # Create a test connection
    connection = GoogleDriveConnection(
        id=uuid.uuid4(),
        org_id=org_id,
        google_user_id="123456789012345678901",
        google_email="test@example.com",
        google_name="Test User",
        access_token="encrypted_token",
        refresh_token="encrypted_refresh_token",
        token_expires_at=datetime.now(UTC) + timedelta(hours=1),
        status=GoogleDriveConnectionStatus.ACTIVE,
        scopes=["https://www.googleapis.com/auth/drive.readonly"],
    )
    
    session.add(connection)
    await session.commit()
    await session.refresh(connection)
    
    # Get connection
    retrieved_connection = await oauth_service.get_connection(connection.id)
    
    assert retrieved_connection.id == connection.id
    assert retrieved_connection.google_email == connection.google_email


@pytest.mark.asyncio
async def test_get_connection_not_found(
    oauth_service: GoogleDriveOAuthService,
) -> None:
    """Test connection retrieval with non-existent connection."""
    with pytest.raises(NotFound, match="not found"):
        await oauth_service.get_connection(uuid.uuid4())


@pytest.mark.asyncio
async def test_get_connections_for_org(
    oauth_service: GoogleDriveOAuthService,
    session: AsyncSession,
    org_id: uuid.UUID,
) -> None:
    """Test getting connections for an organization."""
    # Create test connections
    connection1 = GoogleDriveConnection(
        id=uuid.uuid4(),
        org_id=org_id,
        google_user_id="123456789012345678901",
        google_email="test1@example.com",
        google_name="Test User 1",
        access_token="encrypted_token1",
        refresh_token="encrypted_refresh_token1",
        token_expires_at=datetime.now(UTC) + timedelta(hours=1),
        status=GoogleDriveConnectionStatus.ACTIVE,
        scopes=["https://www.googleapis.com/auth/drive.readonly"],
    )
    
    connection2 = GoogleDriveConnection(
        id=uuid.uuid4(),
        org_id=org_id,
        google_user_id="123456789012345678902",
        google_email="test2@example.com",
        google_name="Test User 2",
        access_token="encrypted_token2",
        refresh_token="encrypted_refresh_token2",
        token_expires_at=datetime.now(UTC) + timedelta(hours=1),
        status=GoogleDriveConnectionStatus.ACTIVE,
        scopes=["https://www.googleapis.com/auth/drive.readonly"],
    )
    
    session.add(connection1)
    session.add(connection2)
    await session.commit()
    
    # Get connections for org
    connections = await oauth_service.get_connection_for_org(org_id)
    
    assert len(connections) == 2
    assert all(conn.org_id == org_id for conn in connections)


@pytest.mark.asyncio
async def test_delete_connection_success(
    oauth_service: GoogleDriveOAuthService,
    session: AsyncSession,
    org_id: uuid.UUID,
) -> None:
    """Test successful connection deletion."""
    # Create a test connection
    connection = GoogleDriveConnection(
        id=uuid.uuid4(),
        org_id=org_id,
        google_user_id="123456789012345678901",
        google_email="test@example.com",
        google_name="Test User",
        access_token="encrypted_token",
        refresh_token="encrypted_refresh_token",
        token_expires_at=datetime.now(UTC) + timedelta(hours=1),
        status=GoogleDriveConnectionStatus.ACTIVE,
        scopes=["https://www.googleapis.com/auth/drive.readonly"],
    )
    
    session.add(connection)
    await session.commit()
    await session.refresh(connection)
    
    # Delete connection
    await oauth_service.delete_connection(connection.id)
    
    # Verify deletion
    with pytest.raises(NotFound, match="not found"):
        await oauth_service.get_connection(connection.id)


@pytest.mark.asyncio
async def test_delete_connection_not_found(
    oauth_service: GoogleDriveOAuthService,
) -> None:
    """Test connection deletion with non-existent connection."""
    with pytest.raises(NotFound, match="not found"):
        await oauth_service.delete_connection(uuid.uuid4())


# =============================================================================
# Token Access Tests
# =============================================================================


@pytest.mark.asyncio
async def test_get_access_token_success(
    oauth_service: GoogleDriveOAuthService,
    session: AsyncSession,
    org_id: uuid.UUID,
) -> None:
    """Test successful access token retrieval."""
    # Create a test connection with valid token
    connection = GoogleDriveConnection(
        id=uuid.uuid4(),
        org_id=org_id,
        google_user_id="123456789012345678901",
        google_email="test@example.com",
        google_name="Test User",
        access_token="encrypted_valid_token",
        refresh_token="encrypted_refresh_token",
        token_expires_at=datetime.now(UTC) + timedelta(hours=1),
        status=GoogleDriveConnectionStatus.ACTIVE,
        scopes=["https://www.googleapis.com/auth/drive.readonly"],
    )
    
    session.add(connection)
    await session.commit()
    await session.refresh(connection)
    
    # Get access token
    token = oauth_service.get_access_token(connection)
    
    assert token == "encrypted_valid_token"  # Should be decrypted


@pytest.mark.asyncio
async def test_get_access_token_expired(
    oauth_service: GoogleDriveOAuthService,
    session: AsyncSession,
    org_id: uuid.UUID,
) -> None:
    """Test access token retrieval with expired token."""
    # Create a test connection with expired token
    connection = GoogleDriveConnection(
        id=uuid.uuid4(),
        org_id=org_id,
        google_user_id="123456789012345678901",
        google_email="test@example.com",
        google_name="Test User",
        access_token="encrypted_expired_token",
        refresh_token="encrypted_refresh_token",
        token_expires_at=datetime.now(UTC) - timedelta(hours=1),
        status=GoogleDriveConnectionStatus.ACTIVE,
        scopes=["https://www.googleapis.com/auth/drive.readonly"],
    )
    
    session.add(connection)
    await session.commit()
    await session.refresh(connection)
    
    with pytest.raises(ValidationError, match="expired"):
        oauth_service.get_access_token(connection)