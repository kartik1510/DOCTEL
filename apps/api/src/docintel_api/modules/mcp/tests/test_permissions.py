"""MCP permission service tests."""

import pytest
import uuid
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock

from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.modules.mcp.models import ToolPermission
from docintel_api.modules.mcp.services.permission_service import ToolPermissionService
from docintel_api.modules.mcp.schemas import ToolPermissionCreate, ToolPermissionUpdate


@pytest.fixture
def db_session():
    """Mock database session."""
    return AsyncMock(spec=AsyncSession)


@pytest.fixture
def permission_service(db_session):
    """Permission service fixture."""
    return ToolPermissionService(db_session)


@pytest.fixture
def sample_org_id():
    """Sample organization ID."""
    return uuid.uuid4()


@pytest.fixture
def sample_user_id():
    """Sample user ID."""
    return uuid.uuid4()


@pytest.fixture
def sample_tool_id():
    """Sample tool ID."""
    return uuid.uuid4()


@pytest.fixture
def sample_permission_data():
    """Sample permission creation data."""
    return ToolPermissionCreate(
        tool_id=uuid.uuid4(),
        permission_level="read",
        conditions={},
        metadata={},
    )


class TestToolPermissionService:
    """Tests for ToolPermissionService."""
    
    @pytest.mark.asyncio
    async def test_grant_permission_success(
        self,
        permission_service,
        db_session,
        sample_org_id,
        sample_user_id,
        sample_permission_data,
    ):
        """Test successful permission grant."""
        # Mock not existing
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        db_session.execute.return_value = mock_result
        
        # Execute
        result = await permission_service.grant_permission(
            sample_org_id,
            sample_permission_data,
            sample_user_id,
        )
        
        # Assert
        assert result.permission_level == sample_permission_data.permission_level
        assert result.granted_by == sample_user_id
        db_session.add.assert_called_once()
        db_session.commit.assert_called_once()
    
    @pytest.mark.asyncio
    async def test_grant_permission_duplicate(
        self,
        permission_service,
        db_session,
        sample_org_id,
        sample_user_id,
        sample_permission_data,
    ):
        """Test granting duplicate permission."""
        # Mock existing permission
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = MagicMock()
        db_session.execute.return_value = mock_result
        
        # Execute and assert
        with pytest.raises(ValueError, match="already exists"):
            await permission_service.grant_permission(
                sample_org_id,
                sample_permission_data,
                sample_user_id,
            )
    
    @pytest.mark.asyncio
    async def test_revoke_permission(
        self,
        permission_service,
        db_session,
        sample_org_id,
    ):
        """Test revoking a permission."""
        permission_id = uuid.uuid4()
        
        # Mock permission
        mock_permission = MagicMock()
        mock_permission.deleted_at = None
        
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = mock_permission
        db_session.execute.return_value = mock_result
        
        # Execute
        result = await permission_service.revoke_permission(sample_org_id, permission_id)
        
        # Assert
        assert result is True
        assert mock_permission.deleted_at is not None
        db_session.commit.assert_called_once()
    
    @pytest.mark.asyncio
    async def test_check_permission_granted(
        self,
        permission_service,
        db_session,
        sample_org_id,
        sample_tool_id,
        sample_user_id,
    ):
        """Test checking granted permission."""
        # Mock permission
        mock_permission = MagicMock()
        mock_permission.permission_level = "admin"
        mock_permission.expires_at = None
        
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = mock_permission
        db_session.execute.return_value = mock_result
        
        # Execute
        result = await permission_service.check_permission(
            sample_org_id,
            sample_tool_id,
            sample_user_id,
            required_level="read",
        )
        
        # Assert
        assert result is True
    
    @pytest.mark.asyncio
    async def test_check_permission_denied(
        self,
        permission_service,
        db_session,
        sample_org_id,
        sample_tool_id,
        sample_user_id,
    ):
        """Test checking denied permission."""
        # Mock no permission
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        db_session.execute.return_value = mock_result
        
        # Execute
        result = await permission_service.check_permission(
            sample_org_id,
            sample_tool_id,
            sample_user_id,
            required_level="read",
        )
        
        # Assert
        assert result is False
    
    @pytest.mark.asyncio
    async def test_check_permission_insufficient_level(
        self,
        permission_service,
        db_session,
        sample_org_id,
        sample_tool_id,
        sample_user_id,
    ):
        """Test checking permission with insufficient level."""
        # Mock permission with lower level
        mock_permission = MagicMock()
        mock_permission.permission_level = "read"
        mock_permission.expires_at = None
        
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = mock_permission
        db_session.execute.return_value = mock_result
        
        # Execute
        result = await permission_service.check_permission(
            sample_org_id,
            sample_tool_id,
            sample_user_id,
            required_level="admin",
        )
        
        # Assert
        assert result is False
    
    @pytest.mark.asyncio
    async def test_get_user_permissions(
        self,
        permission_service,
        db_session,
        sample_org_id,
        sample_user_id,
    ):
        """Test getting user permissions."""
        # Mock permissions
        mock_permissions = [
            MagicMock(id=uuid.uuid4(), permission_level="read"),
            MagicMock(id=uuid.uuid4(), permission_level="write"),
        ]
        
        mock_result = MagicMock()
        mock_result.scalars.return_value.all.return_value = mock_permissions
        db_session.execute.return_value = mock_result
        
        # Execute
        result = await permission_service.get_user_permissions(sample_org_id, sample_user_id)
        
        # Assert
        assert len(result) == 2
        assert result[0].permission_level == "read"
    
    @pytest.mark.asyncio
    async def test_cleanup_expired_permissions(
        self,
        permission_service,
        db_session,
        sample_org_id,
    ):
        """Test cleaning up expired permissions."""
        # Mock expired permissions
        mock_permissions = [
            MagicMock(deleted_at=None),
            MagicMock(deleted_at=None),
        ]
        
        mock_result = MagicMock()
        mock_result.scalars.return_value.all.return_value = mock_permissions
        db_session.execute.return_value = mock_result
        
        # Execute
        result = await permission_service.cleanup_expired_permissions(sample_org_id)
        
        # Assert
        assert result == 2
        for mock_permission in mock_permissions:
            assert mock_permission.deleted_at is not None
        db_session.commit.assert_called_once()


class TestPermissionLevelHierarchy:
    """Tests for permission level hierarchy."""
    
    @pytest.mark.parametrize("has_level,required_level,expected", [
        ("none", "none", True),
        ("read", "read", True),
        ("read", "none", True),
        ("write", "read", True),
        ("write", "write", True),
        ("admin", "write", True),
        ("admin", "admin", True),
        ("read", "write", False),
        ("write", "admin", False),
        ("none", "read", False),
    ])
    def test_permission_level_hierarchy(
        self,
        permission_service,
        has_level,
        required_level,
        expected,
    ):
        """Test permission level hierarchy."""
        result = permission_service._check_permission_level(has_level, required_level)
        assert result is expected