"""Agent Service.

Per Sprint 13 requirements for Agent Runtime.
Main orchestration service for agent tasks, coordinating planning,
execution, memory, and approval workflows.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Optional, List, Dict

from sqlalchemy import select, and_, or_
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.modules.agents.models import (
    AgentTask, ExecutionPlan, AgentTask as AgentTaskModel, TaskStatus,
)
from docintel_api.modules.agents.schemas import (
    AgentTaskCreate, AgentTaskUpdate, AgentTaskResponse,
    ExecutionPlanCreate,
)
from docintel_api.modules.agents.services.planning_service import PlanningService, PlanConstraints
from docintel_api.modules.agents.services.execution_service import (
    ExecutionService, ExecutionStrategy,
)
from docintel_api.modules.agents.services.memory_service import MemoryService
from docintel_api.modules.agents.services.policy_service import PolicyService

logger = logging.getLogger(__name__)


class AgentService:
    """Main service for agent task orchestration."""
    
    def __init__(
        self,
        db: AsyncSession,
        planning_service: PlanningService,
        execution_service: ExecutionService,
        memory_service: MemoryService,
        policy_service: PolicyService,
    ) -> None:
        """Initialize agent service."""
        self.db = db
        self.planning_service = planning_service
        self.execution_service = execution_service
        self.memory_service = memory_service
        self.policy_service = policy_service
    
    async def create_task(
        self,
        task_data: AgentTaskCreate,
        org_id: str,
        user_id: str,
        auto_plan: bool = True,
        constraints: Optional[PlanConstraints] = None,
    ) -> AgentTask:
        """Create a new agent task.
        
        Args:
            task_data: Task creation data
            org_id: Organization ID
            user_id: User ID creating the task
            auto_plan: Automatically create execution plan
            constraints: Optional planning constraints
            
        Returns:
            Created task
        """
        logger.info(f"Creating agent task: {task_data.title}")
        
        # Check policy compliance
        policy_check = await self.policy_service.check_task_creation(
            org_id, user_id, task_data
        )
        if not policy_check["allowed"]:
            raise PermissionError(
                f"Task creation not allowed by policy: {policy_check['reason']}"
            )
        
        # Create task record
        task = AgentTaskModel(
            org_id=org_id,
            user_id=user_id,
            title=task_data.title,
            description=task_data.description,
            goal=task_data.goal,
            status=TaskStatus.PENDING,
            extra_metadata=task_data.metadata or {},
        )
        
        self.db.add(task)
        await self.db.flush()
        
        # Add initial memory
        await self.memory_service.add_task_context(
            str(task.id),
            "initial_request",
            {
                "title": task_data.title,
                "goal": task_data.goal,
                "description": task_data.description,
            },
            org_id,
            importance=0.9,
        )
        
        # Create execution plan if requested
        if auto_plan:
            try:
                user_context = {
                    "user_id": user_id,
                    "org_id": org_id,
                    "task_id": str(task.id),
                }
                
                execution_plan = await self.planning_service.create_execution_plan(
                    org_id, task_data.goal, user_context, constraints
                )
                
                task.execution_plan_id = execution_plan.id
                task.status = TaskStatus.PLANNING
                task.steps_total = execution_plan.total_steps
                
                logger.info(f"Created execution plan {execution_plan.id} for task {task.id}")
                
            except Exception as e:
                logger.error(f"Failed to create execution plan: {e}")
                task.status = TaskStatus.FAILED
                task.error = f"Failed to create execution plan: {str(e)}"
        
        await self.db.commit()
        await self.db.refresh(task)
        
        logger.info(f"Created agent task {task.id}")
        return task
    
    async def get_task(
        self,
        task_id: str,
        org_id: str,
    ) -> Optional[AgentTask]:
        """Get task by ID."""
        result = await self.db.execute(
            select(AgentTaskModel).where(
                and_(
                    AgentTaskModel.id == task_id,
                    AgentTaskModel.org_id == org_id,
                )
            )
        )
        return result.scalar_one_or_none()
    
    async def update_task(
        self,
        task_id: str,
        task_data: AgentTaskUpdate,
        org_id: str,
    ) -> Optional[AgentTask]:
        """Update task."""
        task = await self.get_task(task_id, org_id)
        if not task:
            return None
        
        # Update fields
        if task_data.status is not None:
            task.status = task_data.status
        if task_data.result is not None:
            task.result = task_data.result
        if task_data.error is not None:
            task.error = task_data.error
        if task_data.metadata is not None:
            task.extra_metadata.update(task_data.metadata)
        
        await self.db.commit()
        await self.db.refresh(task)
        
        return task
    
    async def delete_task(
        self,
        task_id: str,
        org_id: str,
    ) -> bool:
        """Delete task and all related data."""
        task = await self.get_task(task_id, org_id)
        if not task:
            return False
        
        # Check if task is running
        if task.status in [TaskStatus.EXECUTING, TaskStatus.PLANNING]:
            raise PermissionError("Cannot delete running task")
        
        await self.db.delete(task)
        await self.db.commit()
        
        logger.info(f"Deleted task {task_id}")
        return True
    
    async def execute_task(
        self,
        task_id: str,
        org_id: str,
        execution_strategy: ExecutionStrategy = ExecutionStrategy.HYBRID,
    ) -> AgentTask:
        """Execute an agent task.
        
        Args:
            task_id: Task ID to execute
            org_id: Organization ID
            execution_strategy: Execution strategy to use
            
        Returns:
            Updated task with execution results
        """
        logger.info(f"Executing task {task_id}")
        
        # Get task
        task = await self.get_task(task_id, org_id)
        if not task:
            raise ValueError(f"Task {task_id} not found")
        
        # Check execution permissions
        permission_check = await self.policy_service.check_task_execution(
            org_id, str(task.user_id), task
        )
        if not permission_check["allowed"]:
            raise PermissionError(
                f"Task execution not allowed: {permission_check['reason']}"
            )
        
        # Check if execution plan exists
        if not task.execution_plan_id:
            raise ValueError("Task has no execution plan")
        
        # Execute task
        task = await self.execution_service.execute_task(
            str(task.id), str(task.org_id), execution_strategy
        )
        
        # Add completion to memory
        if task.status == TaskStatus.COMPLETED:
            await self.memory_service.add_reasoning_step(
                str(task.id),
                f"Task completed successfully. Result: {task.result}",
                -1,  # Final reasoning step
                org_id,
                importance=1.0,
            )
        elif task.status == TaskStatus.FAILED:
            await self.memory_service.add_reasoning_step(
                str(task.id),
                f"Task failed. Error: {task.error}",
                -1,
                org_id,
                importance=1.0,
            )
        
        return task
    
    async def cancel_task(
        self,
        task_id: str,
        org_id: str,
        reason: Optional[str] = None,
    ) -> AgentTask:
        """Cancel a running task."""
        logger.info(f"Cancelling task {task_id}")
        
        # Get task
        task = await self.get_task(task_id, org_id)
        if not task:
            raise ValueError(f"Task {task_id} not found")
        
        # Check cancellation permissions
        permission_check = await self.policy_service.check_task_cancellation(
            org_id, str(task.user_id), task
        )
        if not permission_check["allowed"]:
            raise PermissionError(
                f"Task cancellation not allowed: {permission_check['reason']}"
            )
        
        # Cancel task
        task = await self.execution_service.cancel_task(str(task.id), str(task.org_id), reason)
        
        return task
    
    async def retry_task(
        self,
        task_id: str,
        org_id: str,
        retry_from_step: Optional[int] = None,
    ) -> AgentTask:
        """Retry a failed task."""
        logger.info(f"Retrying task {task_id}")
        
        # Get task
        task = await self.get_task(task_id, org_id)
        if not task:
            raise ValueError(f"Task {task_id} not found")
        
        # Retry task
        task = await self.execution_service.retry_task(str(task.id), str(task.org_id), retry_from_step)
        
        return task
    
    async def get_task_status(
        self,
        task_id: str,
        org_id: str,
        include_details: bool = False,
    ) -> Dict[str, Any]:
        """Get task status."""
        task = await self.get_task(task_id, org_id)
        if not task:
            raise ValueError(f"Task {task_id} not found")
        
        status = await self.execution_service.get_task_status(
            str(task.id), str(task.org_id), include_steps=include_details, include_executions=include_details
        )
        
        # Add additional information
        status["title"] = task.title
        status["description"] = task.description
        status["goal"] = task.goal
        
        # Add memory summary if requested
        if include_details:
            status["memory_summary"] = await self.memory_service.summarize_memory(
                str(task.id), org_id
            )
        
        return status
    
    async def list_tasks(
        self,
        org_id: str,
        user_id: Optional[str] = None,
        status: Optional[TaskStatus] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> List[AgentTask]:
        """List tasks with optional filters."""
        filters = [AgentTaskModel.org_id == org_id]
        
        if user_id:
            filters.append(AgentTaskModel.user_id == user_id)
        
        if status:
            filters.append(AgentTaskModel.status == status)
        
        result = await self.db.execute(
            select(AgentTaskModel)
            .where(and_(*filters))
            .order_by(AgentTaskModel.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        
        return result.scalars().all()
    
    async def get_task_cost_breakdown(
        self,
        task_id: str,
        org_id: str,
    ) -> Dict[str, Any]:
        """Get cost breakdown for a task."""
        from docintel_api.modules.agents.models import ToolExecution
        
        task = await self.get_task(task_id, org_id)
        if not task:
            raise ValueError(f"Task {task_id} not found")
        
        # Get all tool executions
        result = await self.db.execute(
            select(ToolExecution).where(ToolExecution.task_id == task_id)
        )
        executions = result.scalars().all()
        
        # Calculate cost breakdown
        cost_by_tool = {}
        total_cost = Decimal("0.00")
        
        for execution in executions:
            tool_key = f"{execution.tool_name}.{execution.operation}"
            cost_by_tool[tool_key] = cost_by_tool.get(tool_key, Decimal("0.00")) + execution.cost
            total_cost += execution.cost
        
        return {
            "task_id": task_id,
            "total_cost": str(total_cost),
            "cost_by_tool": {k: str(v) for k, v in cost_by_tool.items()},
            "total_executions": len(executions),
            "successful_executions": len([e for e in executions if e.status == "completed"]),
            "failed_executions": len([e for e in executions if e.status == "failed"]),
        }
    
    async def get_execution_history(
        self,
        task_id: str,
        org_id: str,
    ) -> Dict[str, Any]:
        """Get complete execution history for a task."""
        task = await self.get_task(task_id, org_id)
        if not task:
            raise ValueError(f"Task {task_id} not found")
        
        # Get execution plan
        execution_plan = None
        if task.execution_plan_id:
            execution_plan = await self.planning_service.get_execution_plan(
                task.execution_plan_id, org_id
            )
        
        # Get plan steps
        steps = []
        if execution_plan:
            steps = await self.planning_service.get_plan_steps(
                execution_plan.id, org_id
            )
        
        # Get tool executions
        from docintel_api.modules.agents.models import ToolExecution
        
        result = await self.db.execute(
            select(ToolExecution).where(ToolExecution.task_id == task_id)
        )
        executions = result.scalars().all()
        
        # Get approvals
        from docintel_api.modules.agents.models import ApprovalRequest
        
        result = await self.db.execute(
            select(ApprovalRequest).where(ApprovalRequest.task_id == task_id)
        )
        approvals = result.scalars().all()
        
        return {
            "task": {
                "id": str(task.id),
                "title": task.title,
                "goal": task.goal,
                "status": task.status,
                "created_at": task.created_at.isoformat(),
                "started_at": task.started_at.isoformat() if task.started_at else None,
                "completed_at": task.completed_at.isoformat() if task.completed_at else None,
                "total_cost": str(task.total_cost),
                "total_duration_ms": task.total_duration_ms,
            },
            "execution_plan": {
                "id": str(execution_plan.id) if execution_plan else None,
                "goal": execution_plan.goal if execution_plan else None,
                "total_steps": execution_plan.total_steps if execution_plan else 0,
                "plan_hash": execution_plan.plan_hash if execution_plan else None,
            } if execution_plan else None,
            "steps": [
                {
                    "step_index": step.step_index,
                    "status": step.status,
                    "action_type": step.action_type,
                    "tool_name": step.tool_name,
                    "operation": step.operation,
                    "description": step.description,
                    "started_at": step.started_at.isoformat() if step.started_at else None,
                    "completed_at": step.completed_at.isoformat() if step.completed_at else None,
                    "duration_ms": step.duration_ms,
                    "cost": str(step.cost),
                    "error": step.error,
                }
                for step in steps
            ],
            "executions": [
                {
                    "id": str(exec.id),
                    "tool_name": exec.tool_name,
                    "operation": exec.operation,
                    "status": exec.status,
                    "duration_ms": exec.duration_ms,
                    "cost": str(exec.cost),
                    "error": exec.error,
                }
                for exec in executions
            ],
            "approvals": [
                {
                    "id": str(approval.id),
                    "title": approval.title,
                    "status": approval.status,
                    "risk_level": approval.risk_level,
                    "created_at": approval.created_at.isoformat(),
                    "decided_at": approval.decided_at.isoformat() if approval.decided_at else None,
                }
                for approval in approvals
            ],
        }
    
    async def create_task_with_conversation(
        self,
        conversation: List[Dict[str, str]],
        goal: str,
        org_id: str,
        user_id: str,
        title: Optional[str] = None,
    ) -> AgentTask:
        """Create a task from conversation context.
        
        Args:
            conversation: List of conversation messages
            goal: Extracted goal from conversation
            org_id: Organization ID
            user_id: User ID
            title: Optional title
            
        Returns:
            Created task
        """
        if not title:
            title = f"Task from conversation - {datetime.utcnow().strftime('%Y-%m-%d %H:%M')}"
        
        task_data = AgentTaskCreate(
            title=title,
            description=f"Task created from conversation with {len(conversation)} messages",
            goal=goal,
        )
        
        task = await self.create_task(task_data, org_id, user_id)
        
        # Add conversation to memory
        for i, message in enumerate(conversation):
            await self.memory_service.add_conversation_message(
                str(task.id),
                message.get("role", "user"),
                message.get("content", ""),
                org_id,
                importance=0.5 + (i / len(conversation)) * 0.3,  # Later messages more important
            )
        
        return task