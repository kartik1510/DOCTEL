"""Agent API Routes.

Per Sprint 13 requirements for API Implementation.
Implements all API endpoints for agent tasks, approvals, history, and metrics.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Optional, List

from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.core.database import get_db
from docintel_api.core.security import get_current_user
from docintel_api.modules.rbac.services import rbac
from docintel_api.modules.agents.models import (
    AgentTask as AgentTaskModel, ExecutionPlan, PlanStep, ToolExecution,
    ApprovalRequest as ApprovalRequestModel, AgentPolicy, AgentMetrics,
    TaskStatus, ApprovalStatus, PlanConstraints,
)
from docintel_api.modules.agents.schemas import (
    AgentTaskCreate, AgentTaskUpdate, AgentTaskResponse,
    ExecutionPlanCreate, ExecutionPlanResponse, PlanStepResponse,
    ToolExecutionCreate, ToolExecutionResponse,
    ApprovalRequestCreate, ApprovalRequestResponse, ApprovalDecision,
    AgentMemoryCreate, AgentMemoryResponse, MemoryQuery,
    AgentPolicyCreate, AgentPolicyUpdate, AgentPolicyResponse,
    AgentMetricsCreate, AgentMetricsResponse,
    AgentTaskQuery, ExecutionHistoryQuery, ApprovalQuery,
    MetricsQuery, CostSummaryResponse, PerformanceMetricsResponse,
    PaginatedResponse, ExecutionHistoryResponse, ReplayRequest, ReplayResponse,
)
from docintel_api.modules.agents.services import (
    AgentService, PlanningService, ExecutionService, MemoryService,
    ApprovalService, PolicyService, MetricsService, ExecutionStrategy,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/agents", tags=["agents"])


# Dependency injection for services
async def get_agent_service(
    db: AsyncSession = Depends(get_db),
) -> AgentService:
    """Get agent service instance."""
    # In a real implementation, these would be properly initialized
    # For now, we'll create a simplified version
    planning_service = PlanningService(db, None, None)  # LLM gateway and tool registry would be injected
    execution_service = ExecutionService(db, planning_service, None)  # Tool runtime would be injected
    memory_service = MemoryService(db)
    approval_service = ApprovalService(db)
    policy_service = PolicyService(db)
    metrics_service = MetricsService(db)
    
    return AgentService(db, planning_service, execution_service, memory_service, policy_service)


async def get_memory_service(
    db: AsyncSession = Depends(get_db),
) -> MemoryService:
    """Get memory service instance."""
    return MemoryService(db)


async def get_approval_service(
    db: AsyncSession = Depends(get_db),
) -> ApprovalService:
    """Get approval service instance."""
    return ApprovalService(db)


async def get_policy_service(
    db: AsyncSession = Depends(get_db),
) -> PolicyService:
    """Get policy service instance."""
    return PolicyService(db)


async def get_metrics_service(
    db: AsyncSession = Depends(get_db),
) -> MetricsService:
    """Get metrics service instance."""
    return MetricsService(db)


# Agent Task Endpoints
@router.post("/tasks", response_model=AgentTaskResponse, status_code=status.HTTP_201_CREATED)
async def create_agent_task(
    task_data: AgentTaskCreate,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    agent_service: AgentService = Depends(get_agent_service),
) -> AgentTaskResponse:
    """Create a new agent task."""
    logger.info(f"Creating agent task: {task_data.title}")
    
    # Check permissions
    if not await rbac.require(current_user, "agent:task:create"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User does not have permission to create agent tasks"
        )
    
    try:
        task = await agent_service.create_task(
            task_data,
            str(current_user["org_id"]),
            str(current_user["user_id"]),
        )
        return AgentTaskResponse.model_validate(task)
    except Exception as e:
        logger.error(f"Failed to create task: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )


@router.get("/tasks/{task_id}", response_model=AgentTaskResponse)
async def get_agent_task(
    task_id: uuid.UUID,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    agent_service: AgentService = Depends(get_agent_service),
) -> AgentTaskResponse:
    """Get agent task by ID."""
    task = await agent_service.get_task(str(task_id), str(current_user["org_id"]))
    if not task:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Task not found"
        )
    
    return AgentTaskResponse.model_validate(task)


@router.get("/tasks", response_model=PaginatedResponse[AgentTaskResponse])
async def list_agent_tasks(
    status: Optional[TaskStatus] = None,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    agent_service: AgentService = Depends(get_agent_service),
) -> PaginatedResponse[AgentTaskResponse]:
    """List agent tasks."""
    tasks = await agent_service.list_tasks(
        str(current_user["org_id"]),
        status=status,
        limit=limit,
        offset=offset,
    )
    
    return PaginatedResponse(
        items=[AgentTaskResponse.model_validate(task) for task in tasks],
        total=len(tasks),
        limit=limit,
        offset=offset,
    )


@router.patch("/tasks/{task_id}", response_model=AgentTaskResponse)
async def update_agent_task(
    task_id: uuid.UUID,
    task_data: AgentTaskUpdate,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    agent_service: AgentService = Depends(get_agent_service),
) -> AgentTaskResponse:
    """Update agent task."""
    task = await agent_service.update_task(str(task_id), task_data, str(current_user["org_id"]))
    if not task:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Task not found"
        )
    
    return AgentTaskResponse.model_validate(task)


@router.delete("/tasks/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_agent_task(
    task_id: uuid.UUID,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    agent_service: AgentService = Depends(get_agent_service),
) -> None:
    """Delete agent task."""
    success = await agent_service.delete_task(str(task_id), str(current_user["org_id"]))
    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Task not found"
        )


@router.post("/tasks/{task_id}/execute", response_model=AgentTaskResponse)
async def execute_agent_task(
    task_id: uuid.UUID,
    execution_strategy: ExecutionStrategy = ExecutionStrategy.HYBRID,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    agent_service: AgentService = Depends(get_agent_service),
) -> AgentTaskResponse:
    """Execute an agent task."""
    logger.info(f"Executing task {task_id}")
    
    # Check permissions
    if not await rbac.require(current_user, "agent:task:execute"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User does not have permission to execute agent tasks"
        )
    
    try:
        task = await agent_service.execute_task(
            str(task_id),
            str(current_user["org_id"]),
            execution_strategy,
        )
        return AgentTaskResponse.model_validate(task)
    except Exception as e:
        logger.error(f"Failed to execute task: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )


@router.post("/tasks/{task_id}/cancel", response_model=AgentTaskResponse)
async def cancel_agent_task(
    task_id: uuid.UUID,
    reason: Optional[str] = None,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    agent_service: AgentService = Depends(get_agent_service),
) -> AgentTaskResponse:
    """Cancel a running agent task."""
    logger.info(f"Cancelling task {task_id}")
    
    try:
        task = await agent_service.cancel_task(
            str(task_id),
            str(current_user["org_id"]),
            reason,
        )
        return AgentTaskResponse.model_validate(task)
    except Exception as e:
        logger.error(f"Failed to cancel task: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )


@router.post("/tasks/{task_id}/retry", response_model=AgentTaskResponse)
async def retry_agent_task(
    task_id: uuid.UUID,
    retry_from_step: Optional[int] = None,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    agent_service: AgentService = Depends(get_agent_service),
) -> AgentTaskResponse:
    """Retry a failed agent task."""
    logger.info(f"Retrying task {task_id}")
    
    try:
        task = await agent_service.retry_task(
            str(task_id),
            str(current_user["org_id"]),
            retry_from_step,
        )
        return AgentTaskResponse.model_validate(task)
    except Exception as e:
        logger.error(f"Failed to retry task: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )


@router.get("/tasks/{task_id}/status")
async def get_task_status(
    task_id: uuid.UUID,
    include_details: bool = False,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    agent_service: AgentService = Depends(get_agent_service),
) -> dict[str, Any]:
    """Get detailed task status."""
    status_data = await agent_service.get_task_status(
        str(task_id),
        str(current_user["org_id"]),
        include_details,
    )
    return status_data


@router.get("/tasks/{task_id}/history", response_model=ExecutionHistoryResponse)
async def get_execution_history(
    task_id: uuid.UUID,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    agent_service: AgentService = Depends(get_agent_service),
) -> ExecutionHistoryResponse:
    """Get complete execution history for a task."""
    history = await agent_service.get_execution_history(
        str(task_id),
        str(current_user["org_id"]),
    )
    return ExecutionHistoryResponse(**history)


@router.get("/tasks/{task_id}/cost-breakdown")
async def get_task_cost_breakdown(
    task_id: uuid.UUID,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    agent_service: AgentService = Depends(get_agent_service),
) -> dict[str, Any]:
    """Get cost breakdown for a task."""
    breakdown = await agent_service.get_task_cost_breakdown(
        str(task_id),
        str(current_user["org_id"]),
    )
    return breakdown


# Memory Endpoints
@router.post("/tasks/{task_id}/memory", response_model=AgentMemoryResponse, status_code=status.HTTP_201_CREATED)
async def create_memory_entry(
    task_id: uuid.UUID,
    memory_data: AgentMemoryCreate,
    current_user: dict = Depends(get_current_user),
    memory_service: MemoryService = Depends(get_memory_service),
) -> AgentMemoryResponse:
    """Create a memory entry for a task."""
    logger.debug(f"Creating memory entry for task {task_id}")
    
    try:
        memory = await memory_service.create_memory(
            memory_data,
            str(current_user["org_id"]),
        )
        return AgentMemoryResponse.model_validate(memory)
    except Exception as e:
        logger.error(f"Failed to create memory entry: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )


@router.get("/tasks/{task_id}/memory", response_model=PaginatedResponse[AgentMemoryResponse])
async def get_task_memory(
    task_id: uuid.UUID,
    memory_type: Optional[str] = None,
    min_importance: Optional[float] = None,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    current_user: dict = Depends(get_current_user),
    memory_service: MemoryService = Depends(get_memory_service),
) -> PaginatedResponse[AgentMemoryResponse]:
    """Get memory entries for a task."""
    query = MemoryQuery(
        task_id=task_id,
        memory_type=memory_type,
        min_importance=min_importance,
        limit=limit,
        offset=offset,
    )
    
    memories = await memory_service.query_memory(query, str(current_user["org_id"]))
    
    return PaginatedResponse(
        items=[AgentMemoryResponse.model_validate(mem) for mem in memories],
        total=len(memories),
        limit=limit,
        offset=offset,
    )


@router.get("/memory/{memory_id}", response_model=AgentMemoryResponse)
async def get_memory_entry(
    memory_id: uuid.UUID,
    current_user: dict = Depends(get_current_user),
    memory_service: MemoryService = Depends(get_memory_service),
) -> AgentMemoryResponse:
    """Get memory entry by ID."""
    memory = await memory_service.get_memory(str(memory_id), str(current_user["org_id"]))
    if not memory:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Memory entry not found"
        )
    
    return AgentMemoryResponse.model_validate(memory)


@router.get("/tasks/{task_id}/memory/summary")
async def get_memory_summary(
    task_id: uuid.UUID,
    current_user: dict = Depends(get_current_user),
    memory_service: MemoryService = Depends(get_memory_service),
) -> dict[str, Any]:
    """Get memory summary for a task."""
    summary = await memory_service.summarize_memory(str(task_id), str(current_user["org_id"]))
    return summary


# Approval Endpoints
@router.post("/approvals", response_model=ApprovalRequestResponse, status_code=status.HTTP_201_CREATED)
async def create_approval_request(
    approval_data: ApprovalRequestCreate,
    current_user: dict = Depends(get_current_user),
    approval_service: ApprovalService = Depends(get_approval_service),
) -> ApprovalRequestResponse:
    """Create a new approval request."""
    logger.info(f"Creating approval request: {approval_data.title}")
    
    try:
        approval = await approval_service.create_approval_request(
            approval_data,
            str(current_user["org_id"]),
            str(current_user["user_id"]),
        )
        return ApprovalRequestResponse.model_validate(approval)
    except Exception as e:
        logger.error(f"Failed to create approval request: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )


@router.get("/approvals/{approval_id}", response_model=ApprovalRequestResponse)
async def get_approval_request(
    approval_id: uuid.UUID,
    current_user: dict = Depends(get_current_user),
    approval_service: ApprovalService = Depends(get_approval_service),
) -> ApprovalRequestResponse:
    """Get approval request by ID."""
    approval = await approval_service.get_approval(str(approval_id), str(current_user["org_id"]))
    if not approval:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Approval request not found"
        )
    
    return ApprovalRequestResponse.model_validate(approval)


@router.get("/approvals", response_model=PaginatedResponse[ApprovalRequestResponse])
async def list_approval_requests(
    status: Optional[ApprovalStatus] = None,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    current_user: dict = Depends(get_current_user),
    approval_service: ApprovalService = Depends(get_approval_service),
) -> PaginatedResponse[ApprovalRequestResponse]:
    """List approval requests."""
    if status:
        approvals = await approval_service.get_user_approvals(
            str(current_user["org_id"]),
            str(current_user["user_id"]),
            status,
            limit,
        )
    else:
        approvals = await approval_service.get_pending_approvals(
            str(current_user["org_id"]),
            limit,
        )
    
    return PaginatedResponse(
        items=[ApprovalRequestResponse.model_validate(approval) for approval in approvals],
        total=len(approvals),
        limit=limit,
        offset=offset,
    )


@router.post("/approvals/{approval_id}/decide", response_model=ApprovalRequestResponse)
async def make_approval_decision(
    approval_id: uuid.UUID,
    decision: ApprovalDecision,
    current_user: dict = Depends(get_current_user),
    approval_service: ApprovalService = Depends(get_approval_service),
) -> ApprovalRequestResponse:
    """Make a decision on an approval request."""
    logger.info(f"Making decision on approval {approval_id}: {decision.decision}")
    
    # Check permissions
    if not await rbac.require(current_user, "agent:approval:decide"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User does not have permission to make approval decisions"
        )
    
    try:
        approval = await approval_service.make_approval_decision(
            str(approval_id),
            decision,
            str(current_user["org_id"]),
            str(current_user["user_id"]),
        )
        return ApprovalRequestResponse.model_validate(approval)
    except Exception as e:
        logger.error(f"Failed to make approval decision: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )


@router.post("/approvals/{approval_id}/cancel", response_model=ApprovalRequestResponse)
async def cancel_approval_request(
    approval_id: uuid.UUID,
    current_user: dict = Depends(get_current_user),
    approval_service: ApprovalService = Depends(get_approval_service),
) -> ApprovalRequestResponse:
    """Cancel an approval request."""
    try:
        approval = await approval_service.cancel_approval(
            str(approval_id),
            str(current_user["org_id"]),
        )
        return ApprovalRequestResponse.model_validate(approval)
    except Exception as e:
        logger.error(f"Failed to cancel approval request: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )


@router.get("/tasks/{task_id}/approvals")
async def get_task_approvals(
    task_id: uuid.UUID,
    current_user: dict = Depends(get_current_user),
    approval_service: ApprovalService = Depends(get_approval_service),
) -> list[dict[str, Any]]:
    """Get all approvals for a task."""
    approvals = await approval_service.get_task_approvals(str(task_id), str(current_user["org_id"]))
    return [
        {
            "id": str(approval.id),
            "title": approval.title,
            "description": approval.description,
            "status": approval.status,
            "created_at": approval.created_at.isoformat(),
        }
        for approval in approvals
    ]


# Metrics Endpoints
@router.get("/metrics/summary")
async def get_metrics_summary(
    days: int = Query(30, ge=1, le=365),
    current_user: dict = Depends(get_current_user),
    metrics_service: MetricsService = Depends(get_metrics_service),
) -> dict[str, Any]:
    """Get comprehensive metrics summary."""
    summary = await metrics_service.get_metrics_summary(
        str(current_user["org_id"]),
        days,
    )
    return summary


@router.get("/tasks/{task_id}/metrics")
async def get_task_metrics(
    task_id: uuid.UUID,
    current_user: dict = Depends(get_current_user),
    metrics_service: MetricsService = Depends(get_metrics_service),
) -> dict[str, Any]:
    """Get metrics for a specific task."""
    metrics = await metrics_service.collect_task_metrics(str(task_id), str(current_user["org_id"]))
    return metrics


@router.get("/metrics/cost-forecast")
async def get_cost_forecast(
    forecast_days: int = Query(30, ge=1, le=365),
    current_user: dict = Depends(get_current_user),
    metrics_service: MetricsService = Depends(get_metrics_service),
) -> dict[str, Any]:
    """Get cost forecast."""
    forecast = await metrics_service.get_cost_forecast(
        str(current_user["org_id"]),
        forecast_days,
    )
    return forecast


# Performance & Health Endpoints
@router.get("/health")
async def health_check() -> dict[str, str]:
    """Health check endpoint for agent module."""
    return {
        "status": "healthy",
        "module": "agents",
        "version": "1.0.0",
    }


@router.get("/stats")
async def get_module_stats(
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Get module statistics."""
    # Get task counts
    from sqlalchemy import func, select
    
    result = await db.execute(
        select(func.count(AgentTaskModel.id)).where(
            AgentTaskModel.org_id == current_user["org_id"]
        )
    )
    total_tasks = result.scalar() or 0
    
    result = await db.execute(
        select(func.count(AgentTaskModel.id)).where(
            and_(
                AgentTaskModel.org_id == current_user["org_id"],
                AgentTaskModel.status == TaskStatus.COMPLETED
            )
        )
    )
    completed_tasks = result.scalar() or 0
    
    return {
        "total_tasks": total_tasks,
        "completed_tasks": completed_tasks,
        "completion_rate": round(completed_tasks / total_tasks * 100, 2) if total_tasks > 0 else 0,
    }