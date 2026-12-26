"""MCP tool registry service tests."""

import pytest
import uuid
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock

from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.modules.mcp.models import Tool
from docintel_api.modules.mcp.services.tool_registry import (
    ToolRegistryService,
    ToolManifestService,
)
from docintel_api.modules.mcp.schemas import (
    ToolCreate,
    ToolUpdate,
    ToolManifestCreate,
)


@pytest.fixture
def db_session():
    """Mock database session."""
    return AsyncMock(spec=AsyncSession)


@pytest.fixture
def tool_registry_service(db_session):
    """Tool registry service fixture."""
    return ToolRegistryService(db_session)


@pytest.fixture
def tool_manifest_service(db_session):
    """Tool manifest service fixture."""
    return ToolManifestService(db_session)


@pytest.fixture
def sample_org_id():
    """Sample organization ID."""
    return uuid.uuid4()


@pytest.fixture
def sample_tool_data():
    """Sample tool creation data."""
    return ToolCreate(
        name="test_tool",
        version="1.0.0",
        description="Test tool for unit testing",
        category="testing",
        tool_type="http",
        endpoint_url="https://example.com/api",
        auth_type="bearer",
        timeout_seconds=30,
        max_retries=3,
    )


class TestToolRegistryService:
    """Tests for ToolRegistryService."""
    
    @pytest.mark.asyncio
    async def test_create_tool_success(
        self,
        tool_registry_service,
        db_session,
        sample_org_id,
        sample_tool_data,
    ):
        """Test successful tool creation."""
        # Mock database operations
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        db_session.execute.return_value = mock_result
        
        mock_tool = MagicMock()
        mock_tool.id = uuid.uuid4()
        mock_tool.org_id = sample_org_id
        mock_tool.name = sample_tool_data.name
        mock_tool.version = sample_tool_data.version
        db_session.add.return_value = None
        db_session.commit.return_value = None
        db_session.refresh.return_value = None
        
        # Execute
        result = await tool_registry_service.create_tool(sample_org_id, sample_tool_data)
        
        # Assert
        assert result.name == sample_tool_data.name
        assert result.version == sample_tool_data.version
        db_session.add.assert_called_once()
        db_session.commit.assert_called_once()
    
    @pytest.mark.asyncio
    async def test_create_tool_duplicate(
        self,
        tool_registry_service,
        db_session,
        sample_org_id,
        sample_tool_data,
    ):
        """Test tool creation with duplicate name/version."""
        # Mock existing tool
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = MagicMock()
        db_session.execute.return_value = mock_result
        
        # Execute and assert
        with pytest.raises(ValueError, match="already exists"):
            await tool_registry_service.create_tool(sample_org_id, sample_tool_data)
    
    @pytest.mark.asyncio
    async def test_get_tool_success(
        self,
        tool_registry_service,
        db_session,
        sample_org_id,
    ):
        """Test successful tool retrieval."""
        tool_id = uuid.uuid4()
        
        # Mock tool
        mock_tool = MagicMock()
        mock_tool.id = tool_id
        mock_tool.org_id = sample_org_id
        mock_tool.name = "test_tool"
        mock_tool.deleted_at = None
        
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = mock_tool
        db_session.execute.return_value = mock_result
        
        # Execute
        result = await tool_registry_service.get_tool(sample_org_id, tool_id)
        
        # Assert
        assert result is not None
        assert result.id == tool_id
        assert result.name == "test_tool"
    
    @pytest.mark.asyncio
    async def test_get_tool_not_found(
        self,
        tool_registry_service,
        db_session,
        sample_org_id,
    ):
        """Test tool retrieval when not found."""
        tool_id = uuid.uuid4()
        
        # Mock not found
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        db_session.execute.return_value = mock_result
        
        # Execute
        result = await tool_registry_service.get_tool(sample_org_id, tool_id)
        
        # Assert
        assert result is None
    
    @pytest.mark.asyncio
    async def test_list_tools(
        self,
        tool_registry_service,
        db_session,
        sample_org_id,
    ):
        """Test listing tools."""
        # Mock tools
        mock_tools = [
            MagicMock(id=uuid.uuid4(), name="tool1", enabled=True),
            MagicMock(id=uuid.uuid4(), name="tool2", enabled=True),
        ]
        
        mock_result = MagicMock()
        mock_result.scalars.return_value.all.return_value = mock_tools
        db_session.execute.return_value = mock_result
        
        # Execute
        result = await tool_registry_service.list_tools(sample_org_id)
        
        # Assert
        assert result.total >= 0
        assert isinstance(result.tools, list)
    
    @pytest.mark.asyncio
    async def test_update_tool(
        self,
        tool_registry_service,
        db_session,
        sample_org_id,
    ):
        """Test updating a tool."""
        tool_id = uuid.uuid4()
        update_data = ToolUpdate(description="Updated description")
        
        # Mock tool
        mock_tool = MagicMock()
        mock_tool.id = tool_id
        mock_tool.org_id = sample_org_id
        mock_tool.deleted_at = None
        
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = mock_tool
        db_session.execute.return_value = mock_result
        
        # Execute
        result = await tool_registry_service.update_tool(sample_org_id, tool_id, update_data)
        
        # Assert
        assert result is not None
        assert result.id == tool_id
        db_session.commit.assert_called_once()
    
    @pytest.mark.asyncio
    async def test_delete_tool(
        self,
        tool_registry_service,
        db_session,
        sample_org_id,
    ):
        """Test soft deleting a tool."""
        tool_id = uuid.uuid4()
        
        # Mock tool
        mock_tool = MagicMock()
        mock_tool.id = tool_id
        mock_tool.org_id = sample_org_id
        mock_tool.deleted_at = None
        
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = mock_tool
        db_session.execute.return_value = mock_result
        
        # Execute
        result = await tool_registry_service.delete_tool(sample_org_id, tool_id)
        
        # Assert
        assert result is True
        assert mock_tool.deleted_at is not None
        assert mock_tool.enabled is False
        db_session.commit.assert_called_once()


class TestToolManifestService:
    """Tests for ToolManifestService."""
    
    @pytest.mark.asyncio
    async def test_create_manifest(
        self,
        tool_manifest_service,
        db_session,
    ):
        """Test creating a tool manifest."""
        manifest_data = ToolManifestCreate(
            tool_name="test_tool",
            manifest_version="1.0.0",
            schema_version="1.0",
            manifest_data={"name": "test_tool", "version": "1.0.0"},
            capabilities=[{"name": "read"}],
        )
        
        # Mock not existing
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        db_session.execute.return_value = mock_result
        
        # Execute
        result = await tool_manifest_service.create_manifest(manifest_data)
        
        # Assert
        assert result.tool_name == manifest_data.tool_name
        db_session.add.assert_called_once()
        db_session.commit.assert_called_once()
    
    @pytest.mark.asyncio
    async def test_get_manifest(
        self,
        tool_manifest_service,
        db_session,
    ):
        """Test getting a tool manifest."""
        tool_name = "test_tool"
        
        # Mock manifest
        mock_manifest = MagicMock()
        mock_manifest.tool_name = tool_name
        mock_manifest.is_active = True
        
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = mock_manifest
        db_session.execute.return_value = mock_result
        
        # Execute
        result = await tool_manifest_service.get_manifest(tool_name)
        
        # Assert
        assert result is not None
        assert result.tool_name == tool_name
    
    @pytest.mark.asyncio
    async def test_list_manifests(
        self,
        tool_manifest_service,
        db_session,
    ):
        """Test listing tool manifests."""
        # Mock manifests
        mock_manifests = [
            MagicMock(tool_name="tool1", is_active=True),
            MagicMock(tool_name="tool2", is_active=True),
        ]
        
        mock_result = MagicMock()
        mock_result.scalars.return_value.all.return_value = mock_manifests
        db_session.execute.return_value = mock_result
        
        # Execute
        result = await tool_manifest_service.list_manifests()
        
        # Assert
        assert isinstance(result, list)
        assert len(result) == 2