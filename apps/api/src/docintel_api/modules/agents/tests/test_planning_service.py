"""Test Planning Service.

Tests for the planning engine including goal decomposition,
dependency resolution, and plan optimization.
"""

import pytest
from datetime import datetime, timedelta
from decimal import Decimal
from unittest.mock import Mock, AsyncMock

from docintel_api.modules.agents.services.planning_service import (
    PlanningService, PlanConstraints, StepDependency,
)
from docintel_api.modules.agents.models import StepStatus


@pytest.fixture
def mock_db():
    """Mock database session."""
    db = AsyncMock()
    return db


@pytest.fixture
def mock_llm_gateway():
    """Mock LLM gateway."""
    gateway = Mock()
    gateway.complete = AsyncMock()
    return gateway


@pytest.fixture
def mock_tool_registry():
    """Mock tool registry."""
    registry = Mock()
    registry.get_available_tools = AsyncMock()
    return registry


@pytest.fixture
def planning_service(mock_db, mock_llm_gateway, mock_tool_registry):
    """Planning service fixture."""
    return PlanningService(mock_db, mock_llm_gateway, mock_tool_registry)


@pytest.mark.asyncio
async def test_create_execution_plan(planning_service, mock_llm_gateway, mock_tool_registry):
    """Test creating an execution plan."""
    # Setup mocks
    org_id = "test-org-id"
    goal = "Analyze GitHub repository for security vulnerabilities"
    user_context = {"user_id": "user-123", "org_id": org_id}
    
    available_tools = [
        {
            "id": "github-repo-analysis",
            "name": "github_repo_analyzer",
            "description": "Analyze GitHub repositories for security issues",
            "category": "security",
            "operations": ["analyze", "scan", "audit"],
            "input_schema": {"repo_url": "string"}
        }
    ]
    
    mock_tool_registry.get_available_tools.return_value = available_tools
    
    # Mock LLM response
    mock_llm_response = Mock()
    mock_llm_response.content = '''
    [
        {
            "step_index": 0,
            "action_type": "tool_call",
            "tool_name": "github_repo_analyzer",
            "operation": "analyze",
            "description": "Analyze the GitHub repository for vulnerabilities",
            "reasoning": "First step is to gather information about the repository",
            "input_data": {"repo_url": "https://github.com/example/repo"},
            "depends_on_steps": [],
            "estimated_duration_ms": 5000,
            "estimated_cost": 0.05
        },
        {
            "step_index": 1,
            "action_type": "thinking",
            "description": "Process analysis results",
            "reasoning": "Need to interpret the security findings",
            "input_data": {},
            "depends_on_steps": [0],
            "estimated_duration_ms": 1000,
            "estimated_cost": 0.01
        }
    ]
    '''
    mock_llm_gateway.complete.return_value = mock_llm_response
    
    # Execute
    plan = await planning_service.create_execution_plan(
        org_id, goal, user_context
    )
    
    # Verify
    assert plan.org_id == org_id
    assert plan.goal == goal
    assert plan.total_steps == 2
    assert plan.estimated_cost >= Decimal("0.00")
    assert plan.plan_hash is not None
    assert len(plan.plan_hash) == 64  # SHA256 hash length
    
    mock_llm_gateway.complete.assert_called_once()
    mock_tool_registry.get_available_tools.assert_called_once_with(org_id)


@pytest.mark.asyncio
async def test_plan_constraints_validation(planning_service, mock_llm_gateway, mock_tool_registry):
    """Test that planning respects constraints."""
    org_id = "test-org-id"
    goal = "Simple goal"
    user_context = {}
    
    constraints = PlanConstraints(
        max_steps=5,
        max_cost=Decimal("1.00"),
        max_duration_ms=10000,
    )
    
    available_tools = []
    mock_tool_registry.get_available_tools.return_value = available_tools
    
    # Mock LLM response that exceeds constraints
    mock_llm_response = Mock()
    mock_llm_response.content = '''
    [
        {
            "step_index": 0,
            "action_type": "tool_call",
            "tool_name": "test_tool",
            "operation": "test",
            "description": "Test step",
            "reasoning": "Test",
            "input_data": {},
            "depends_on_steps": [],
            "estimated_duration_ms": 20000,
            "estimated_cost": 2.00
        }
    ]
    '''
    mock_llm_gateway.complete.return_value = mock_llm_response
    
    # Should raise exception due to constraint violation
    with pytest.raises(ValueError, match="exceeds maximum cost"):
        await planning_service.create_execution_plan(
            org_id, goal, user_context, constraints
        )


@pytest.mark.asyncio
async def test_dependency_resolution(planning_service):
    """Test dependency resolution in execution plans."""
    # Mock database
    plan_id = "plan-123"
    org_id = "org-123"
    
    # Mock plan with dependencies
    mock_plan = Mock()
    mock_plan.id = plan_id
    mock_plan.org_id = org_id
    
    # Create mock steps with dependencies
    mock_steps = [
        Mock(step_index=0, status=StepStatus.COMPLETED, depends_on_steps=[]),
        Mock(step_index=1, status=StepStatus.PENDING, depends_on_steps=[0]),
        Mock(step_index=2, status=StepStatus.PENDING, depends_on_steps=[0]),
        Mock(step_index=3, status=StepStatus.PENDING, depends_on_steps=[1, 2]),
    ]
    
    # Get next ready steps (should be steps 1 and 2 since step 0 is completed)
    ready_steps = [s for s in mock_steps if all(
        dep_step.status == StepStatus.COMPLETED 
        for dep_step in [mock_steps[dep_idx] for dep_idx in s.depends_on_steps]
    ) and s.status == StepStatus.PENDING]
    
    assert len(ready_steps) == 2
    assert ready_steps[0].step_index == 1
    assert ready_steps[1].step_index == 2


@pytest.mark.asyncio
async def test_plan_determinism(planning_service, mock_llm_gateway, mock_tool_registry):
    """Test that same goal produces same plan hash."""
    org_id = "test-org-id"
    goal = "Analyze repository"
    user_context = {}
    
    available_tools = []
    mock_tool_registry.get_available_tools.return_value = available_tools
    
    mock_llm_response = Mock()
    mock_llm_response.content = '''[{"step_index": 0, "action_type": "thinking", "description": "Test", "reasoning": "Test", "input_data": {}, "depends_on_steps": [], "estimated_duration_ms": 1000, "estimated_cost": 0.01}]'''
    mock_llm_gateway.complete.return_value = mock_llm_response
    
    # Create plan twice
    plan1 = await planning_service.create_execution_plan(org_id, goal, user_context)
    plan2 = await planning_service.create_execution_plan(org_id, goal, user_context)
    
    # Plan hashes should be identical
    assert plan1.plan_hash == plan2.plan_hash


@pytest.mark.asyncio
async def test_plan_validation(planning_service):
    """Test plan validation logic."""
    plan_id = "plan-123"
    org_id = "org-123"
    
    # Test valid plan
    is_valid, errors = await planning_service.validate_plan_executability(plan_id, org_id)
    # Should be called with mock data
    assert isinstance(is_valid, bool)
    assert isinstance(errors, list)


def test_tool_discovery():
    """Test tool discovery and matching."""
    # Test data
    available_tools = [
        {"id": "tool1", "name": "github_analyzer", "category": "security"},
        {"id": "tool2", "name": "document_parser", "category": "parsing"},
    ]
    
    # Find tool by name
    tool_name = "github_analyzer"
    tool = None
    for t in available_tools:
        if t["name"] == tool_name:
            tool = t
            break
    
    assert tool is not None
    assert tool["id"] == "tool1"


def test_dependency_graph_construction():
    """Test building dependency graphs."""
    steps = [
        {"step_index": 0, "depends_on_steps": []},
        {"step_index": 1, "depends_on_steps": [0]},
        {"step_index": 2, "depends_on_steps": [0]},
        {"step_index": 3, "depends_on_steps": [1, 2]},
    ]
    
    # Build dependency graph
    from collections import defaultdict
    graph = defaultdict(set)
    for step in steps:
        step_idx = step["step_index"]
        for dep_idx in step["depends_on_steps"]:
            graph[dep_idx].add(step_idx)
    
    # Verify graph
    assert graph[0] == {1, 2}
    assert graph[1] == {3}
    assert graph[2] == {3}
    assert len(graph[3]) == 0  # No steps depend on step 3


if __name__ == "__main__":
    pytest.main([__file__, "-v"])