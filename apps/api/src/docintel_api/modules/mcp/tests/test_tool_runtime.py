"""MCP tool execution runtime tests."""

import pytest
import uuid
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.modules.mcp.models import Tool, ToolExecution
from docintel_api.modules.mcp.services.tool_runtime import ToolExecutionRuntime, ExecutionStatus
from docintel_api.modules.mcp.schemas import ToolExecutionCreate


@pytest.fixture
def db_session():
    """Mock database session."""
    return AsyncMock(spec=AsyncSession)


@pytest.fixture
def tool_runtime(db_session):
    """Tool execution runtime fixture."""
    return ToolExecutionRuntime(db_session)


@pytest.fixture
def sample_org_id():
    """Sample organization ID."""
    return uuid.uuid4()


@pytest.fixture
def sample_user_id():
    """Sample user ID."""
    return uuid.uuid4()


@pytest.fixture
def sample_tool():
    """Sample tool model."""
    tool = MagicMock(spec=Tool)
    tool.id = uuid.uuid4()
    tool.org_id = uuid.uuid4()
    tool.name = "test_tool"
    tool.version = "1.0.0"
    tool.enabled = True
    tool.deleted_at = None
    tool.tool_type = "http"
    tool.endpoint_url = "https://example.com/api"
    tool.auth_type = "none"
    tool.timeout_seconds = 30
    tool.max_retries = 3
    tool.input_schema = {}
    tool.output_schema = {}
    tool.configuration = {}
    return tool


@pytest.fixture
def sample_execution_request():
    """Sample execution request."""
    return ToolExecutionCreate(
        tool_id=uuid.uuid4(),
        input_data={"query": "test"},
        timeout_seconds=30,
        metadata={},
    )


class TestToolExecutionRuntime:
    """Tests for ToolExecutionRuntime."""
    
    @pytest.mark.asyncio
    async def test_execute_tool_success(
        self,
        tool_runtime,
        db_session,
        sample_org_id,
        sample_user_id,
        sample_tool,
        sample_execution_request,
    ):
        """Test successful tool execution."""
        # Mock operations
        mock_idempotency_result = MagicMock()
        mock_idempotency_result.scalar_one_or_none.return_value = None
        
        mock_tool_result = MagicMock()
        mock_tool_result.scalar_one_or_none.return_value = sample_tool
        
        db_session.execute.side_effect = [
            mock_idempotency_result,
            mock_tool_result,
        ]
        
        # Mock HTTP execution
        with patch('httpx.AsyncClient') as mock_client_class:
            mock_response = MagicMock()
            mock_response.json.return_value = {"result": "success"}
            mock_response.raise_for_status.return_value = None
            
            mock_client = AsyncMock()
            mock_client.__aenter__.return_value = mock_client
            mock_client.post.return_value = mock_response
            mock_client_class.return_value = mock_client
            
            # Update tool_id in request to match sample_tool
            sample_execution_request.tool_id = sample_tool.id
            
            # Execute
            result = await tool_runtime.execute_tool(
                sample_org_id,
                sample_user_id,
                sample_execution_request,
            )
            
            # Assert
            assert result.status in [ExecutionStatus.COMPLETED, ExecutionStatus.RUNNING]
            assert result.tool_id == sample_tool.id
    
    @pytest.mark.asyncio
    async def test_execute_tool_not_found(
        self,
        tool_runtime,
        db_session,
        sample_org_id,
        sample_user_id,
        sample_execution_request,
    ):
        """Test tool execution with non-existent tool."""
        # Mock not found
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        db_session.execute.return_value = mock_result
        
        # Execute and assert
        with pytest.raises(ValueError, match="not found"):
            await tool_runtime.execute_tool(
                sample_org_id,
                sample_user_id,
                sample_execution_request,
            )
    
    @pytest.mark.asyncio
    async def test_execute_tool_disabled(
        self,
        tool_runtime,
        db_session,
        sample_org_id,
        sample_user_id,
        sample_tool,
        sample_execution_request,
    ):
        """Test tool execution with disabled tool."""
        sample_tool.enabled = False
        
        # Mock operations
        mock_idempotency_result = MagicMock()
        mock_idempotency_result.scalar_one_or_none.return_value = None
        
        mock_tool_result = MagicMock()
        mock_tool_result.scalar_one_or_none.return_value = sample_tool
        
        db_session.execute.side_effect = [
            mock_idempotency_result,
            mock_tool_result,
        ]
        
        # Update tool_id in request
        sample_execution_request.tool_id = sample_tool.id
        
        # Execute and assert
        with pytest.raises(ValueError, match="disabled"):
            await tool_runtime.execute_tool(
                sample_org_id,
                sample_user_id,
                sample_execution_request,
            )
    
    @pytest.mark.asyncio
    async def test_execute_tool_idempotency(
        self,
        tool_runtime,
        db_session,
        sample_org_id,
        sample_user_id,
        sample_execution_request,
    ):
        """Test tool execution idempotency."""
        idempotency_key = "test-key-123"
        sample_execution_request.idempotency_key = idempotency_key
        
        # Mock existing execution
        mock_execution = MagicMock(spec=ToolExecution)
        mock_execution.id = uuid.uuid4()
        mock_execution.execution_id = "exec-123"
        mock_execution.status = ExecutionStatus.COMPLETED
        
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = mock_execution
        db_session.execute.return_value = mock_result
        
        # Execute
        result = await tool_runtime.execute_tool(
            sample_org_id,
            sample_user_id,
            sample_execution_request,
        )
        
        # Assert - should return existing execution
        assert result.execution_id == mock_execution.execution_id
    
    @pytest.mark.asyncio
    async def test_cancel_execution(
        self,
        tool_runtime,
        db_session,
        sample_org_id,
    ):
        """Test cancelling an execution."""
        execution_id = "exec-123"
        
        # Mock running execution
        mock_execution = MagicMock(spec=ToolExecution)
        mock_execution.id = uuid.uuid4()
        mock_execution.status = ExecutionStatus.RUNNING
        mock_execution.deleted_at = None
        
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = mock_execution
        db_session.execute.return_value = mock_result
        
        # Execute
        result = await tool_runtime.cancel_execution(sample_org_id, execution_id)
        
        # Assert
        assert result is True
        assert mock_execution.status == ExecutionStatus.CANCELLED
        db_session.commit.assert_called_once()
    
    @pytest.mark.asyncio
    async def test_get_execution_status(
        self,
        tool_runtime,
        db_session,
        sample_org_id,
    ):
        """Test getting execution status."""
        execution_id = "exec-123"
        
        # Mock execution
        mock_execution = MagicMock(spec=ToolExecution)
        mock_execution.id = uuid.uuid4()
        mock_execution.execution_id = execution_id
        mock_execution.status = ExecutionStatus.COMPLETED
        
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = mock_execution
        db_session.execute.return_value = mock_result
        
        # Execute
        result = await tool_runtime.get_execution_status(sample_org_id, execution_id)
        
        # Assert
        assert result is not None
        assert result.execution_id == execution_id
        assert result.status == ExecutionStatus.COMPLETED


class TestInputValidation:
    """Tests for input validation."""
    
    @pytest.mark.asyncio
    async def test_validate_required_fields(
        self,
        tool_runtime,
        sample_tool,
    ):
        """Test validation of required input fields."""
        sample_tool.input_schema = {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "limit": {"type": "integer"},
            },
            "required": ["query"],
        }
        
        # Valid input
        valid_input = {"query": "test"}
        # Should not raise
        await tool_runtime._validate_input(sample_tool, valid_input)
        
        # Invalid input
        invalid_input = {"limit": 10}
        with pytest.raises(Exception):  # ValidationError
            await tool_runtime._validate_input(sample_tool, invalid_input)
    
    @pytest.mark.asyncio
    async def test_validate_no_schema(
        self,
        tool_runtime,
        sample_tool,
    ):
        """Test validation when no schema is defined."""
        sample_tool.input_schema = {}
        
        # Should not raise
        await tool_runtime._validate_input(sample_tool, {"any": "data"})


class TestRetryLogic:
    """Tests for retry logic."""
    
    @pytest.mark.asyncio
    async def test_execute_with_retry_success(
        self,
        tool_runtime,
        sample_tool,
    ):
        """Test successful execution after retry."""
        sample_tool.tool_type = "http"
        
        with patch('httpx.AsyncClient') as mock_client_class:
            # First attempt fails, second succeeds
            mock_response_fail = MagicMock()
            mock_response_fail.raise_for_status.side_effect = Exception("Network error")
            
            mock_response_success = MagicMock()
            mock_response_success.json.return_value = {"result": "success"}
            mock_response_success.raise_for_status.return_value = None
            
            mock_client = AsyncMock()
            mock_client.__aenter__.return_value = mock_client
            mock_client.post.side_effect = [
                mock_response_fail,
                mock_response_success,
            ]
            mock_client_class.return_value = mock_client
            
            # Execute
            result = await tool_runtime._execute_with_retry(
                sample_tool,
                {"query": "test"},
                "exec-123",
            )
            
            # Assert - should eventually succeed
            assert result["result"] == "success"
            assert mock_client.post.call_count >= 1
    
    @pytest.mark.asyncio
    async def test_execute_with_retry_exhausted(
        self,
        tool_runtime,
        sample_tool,
    ):
        """Test execution with exhausted retries."""
        sample_tool.tool_type = "http"
        sample_tool.max_retries = 1
        
        with patch('httpx.AsyncClient') as mock_client_class:
            # All attempts fail
            mock_response = MagicMock()
            mock_response.raise_for_status.side_effect = Exception("Network error")
            
            mock_client = AsyncMock()
            mock_client.__aenter__.return_value = mock_client
            mock_client.post.return_value = mock_response
            mock_client_class.return_value = mock_client
            
            # Execute and assert
            with pytest.raises(Exception, match="Network error"):
                await tool_runtime._execute_with_retry(
                    sample_tool,
                    {"query": "test"},
                    "exec-123",
                )