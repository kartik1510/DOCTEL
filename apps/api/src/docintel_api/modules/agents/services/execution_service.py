"""Execution Service.

Per Sprint 13 requirements for Task Execution Engine.
Handles task execution, MCP tool integration, retry logic, and failure recovery.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Optional, List, Dict
from enum import Enum

from sqlalchemy import select, and_, or_
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.modules.agents.models import (
    AgentTask, ExecutionPlan, PlanStep, ToolExecution, 
    TaskStatus, StepStatus,
)
from docintel_api.modules.agents.services.planning_service import PlanningService
from docintel_api.modules.mcp.services.tool_runtime import ToolExecutionRuntime

logger = logging.getLogger(__name__)


class ExecutionStrategy(str, Enum):
    """Execution strategy for plans."""
    SEQUENTIAL = "sequential"
    PARALLEL = "parallel"
    HYBRID = "hybrid"


class RetryStrategy(str, Enum):
    """Retry strategy for failed steps."""
    NONE = "none"
    LINEAR = "linear"
    EXPONENTIAL_BACKOFF = "exponential_backoff"
    IMMEDIATE = "immediate"


class ExecutionService:
    """Service for executing agent tasks with proper orchestration."""
    
    def __init__(
        self,
        db: AsyncSession,
        planning_service: PlanningService,
        tool_runtime: ToolExecutionRuntime,
    ) -> None:
        """Initialize execution service."""
        self.db = db
        self.planning_service = planning_service
        self.tool_runtime = tool_runtime
    
    async def execute_task(
        self,
        task_id: str,
        org_id: Optional[str] = None,

        execution_strategy: ExecutionStrategy = ExecutionStrategy.HYBRID,
        retry_strategy: RetryStrategy = RetryStrategy.EXPONENTIAL_BACKOFF,
    ) -> AgentTask:
        """Execute an agent task with multi-step plan.
        
        Args:
            task_id: Task ID to execute
            execution_strategy: How to execute plan steps
            retry_strategy: How to handle failed steps
            
        Returns:
            Updated task with execution results
        """
        logger.info(f"Starting execution for task {task_id}")
        
        # Get task
        task = await self._get_task(task_id, org_id=org_id)
        if not task:
            raise ValueError(f"Task {task_id} not found")
        
        # Update task status
        task.status = TaskStatus.EXECUTING
        task.started_at = datetime.utcnow()
        await self.db.commit()
        
        try:
            # Get execution plan
            execution_plan = await self.planning_service.get_execution_plan(
                task.execution_plan_id, str(task.org_id)
            )
            if not execution_plan:
                raise ValueError(f"Execution plan {task.execution_plan_id} not found")
            
            # Validate plan executability
            is_valid, errors = await self.planning_service.validate_plan_executability(
                task.execution_plan_id, str(task.org_id)
            )
            if not is_valid:
                raise ValueError(f"Plan validation failed: {errors}")
            
            # Execute plan based on strategy
            if execution_strategy == ExecutionStrategy.SEQUENTIAL:
                await self._execute_sequential(task, execution_plan, retry_strategy)
            elif execution_strategy == ExecutionStrategy.PARALLEL:
                await self._execute_parallel(task, execution_plan, retry_strategy)
            else:  # HYBRID
                await self._execute_hybrid(task, execution_plan, retry_strategy)
            
            # Update task status to completed
            task.status = TaskStatus.COMPLETED
            task.completed_at = datetime.utcnow()
            task.result = "Task completed successfully"
            
            # Calculate final metrics
            await self._calculate_task_metrics(task)
            
            await self.db.commit()
            await self.db.refresh(task)
            
            logger.info(f"Task {task_id} completed successfully")
            return task
            
        except Exception as e:
            logger.error(f"Task {task_id} failed: {e}")
            
            task.status = TaskStatus.FAILED
            task.error = str(e)
            task.completed_at = datetime.utcnow()
            
            await self.db.commit()
            await self.db.refresh(task)
            
            raise
    
    async def _execute_sequential(
        self,
        task: AgentTask,
        execution_plan: ExecutionPlan,
        retry_strategy: RetryStrategy,
    ) -> None:
        """Execute plan steps sequentially."""
        steps = await self.planning_service.get_plan_steps(
            execution_plan.id, str(task.org_id)
        )
        
        for step in sorted(steps, key=lambda s: s.step_index):
            await self._execute_step(task, step, retry_strategy)
            task.current_step_index += 1
            task.steps_completed += 1
    
    async def _execute_parallel(
        self,
        task: AgentTask,
        execution_plan: ExecutionPlan,
        retry_strategy: RetryStrategy,
    ) -> None:
        """Execute plan steps in parallel where possible."""
        while True:
            # Get next ready steps
            ready_steps = await self.planning_service.get_next_ready_steps(
                execution_plan.id, str(task.org_id)
            )
            
            if not ready_steps:
                break  # No more steps to execute
            
            # Execute ready steps in parallel
            execution_tasks = [
                self._execute_step(task, step, retry_strategy)
                for step in ready_steps
            ]
            
            await asyncio.gather(*execution_tasks)
            
            # Update task metrics
            task.current_step_index += len(ready_steps)
            task.steps_completed += len(ready_steps)
            
            await self.db.commit()
    
    async def _execute_hybrid(
        self,
        task: AgentTask,
        execution_plan: ExecutionPlan,
        retry_strategy: RetryStrategy,
    ) -> None:
        """Execute plan with hybrid strategy (sequential with parallel opportunities)."""
        while True:
            # Get next ready steps
            ready_steps = await self.planning_service.get_next_ready_steps(
                execution_plan.id, str(task.org_id)
            )
            
            if not ready_steps:
                break  # No more steps to execute
            
            # Determine execution based on step types
            write_steps = [s for s in ready_steps if self._is_write_operation(s)]
            read_steps = [s for s in ready_steps if not self._is_write_operation(s)]
            
            # Execute read steps in parallel, write steps sequentially
            if read_steps:
                read_tasks = [
                    self._execute_step(task, step, retry_strategy)
                    for step in read_steps
                ]
                await asyncio.gather(*read_tasks)
                task.current_step_index += len(read_steps)
                task.steps_completed += len(read_steps)
            
            if write_steps:
                for step in write_steps:
                    await self._execute_step(task, step, retry_strategy)
                    task.current_step_index += 1
                    task.steps_completed += 1
            
            await self.db.commit()
    
    async def _execute_step(
        self,
        task: AgentTask,
        step: PlanStep,
        retry_strategy: RetryStrategy,
    ) -> PlanStep:
        """Execute a single plan step with retry logic."""
        max_retries = 3
        retry_count = 0
        last_error = None
        
        while retry_count <= max_retries:
            try:
                # Update step status to running
                step = await self.planning_service.update_step_status(
                    step.id, StepStatus.RUNNING, org_id=str(task.org_id)
                )
                
                # Execute step based on action type
                if step.action_type == "tool_call":
                    result = await self._execute_tool_call(task, step)
                elif step.action_type == "thinking":
                    result = {"status": "completed", "reasoning": step.reasoning}
                else:
                    raise ValueError(f"Unknown action type: {step.action_type}")
                
                # Update step status to completed
                step = await self.planning_service.update_step_status(
                    step.id,
                    StepStatus.COMPLETED,
                    output_data=result,
                    org_id=str(task.org_id),
                )
                
                # Update step metrics
                step.retry_count = retry_count
                step.retry_strategy = retry_strategy.value
                await self.db.commit()
                
                return step
                
            except Exception as e:
                last_error = e
                retry_count += 1
                step.retry_count = retry_count
                
                logger.warning(
                    f"Step {step.step_index} failed (attempt {retry_count}/{max_retries}): {e}"
                )
                
                if retry_count > max_retries:
                    # Max retries exceeded
                    await self.planning_service.update_step_status(step.id, StepStatus.FAILED, error=str(e), org_id=str(task.org_id))
                    await self.db.commit()
                    raise
                
                # Apply retry strategy
                if retry_strategy == RetryStrategy.LINEAR:
                    await asyncio.sleep(retry_count * 2)  # 2s, 4s, 6s
                elif retry_strategy == RetryStrategy.EXPONENTIAL_BACKOFF:
                    await asyncio.sleep(2 ** retry_count)  # 2s, 4s, 8s
                elif retry_strategy == RetryStrategy.IMMEDIATE:
                    pass  # No delay
    
        # Should not reach here, but handle it
        await self.planning_service.update_step_status(step.id, StepStatus.FAILED, error=str(last_error), org_id=str(task.org_id))
        await self.db.commit()
        raise last_error
    
    async def _execute_tool_call(
        self,
        task: AgentTask,
        step: PlanStep,
    ) -> Dict[str, Any]:
        """Execute a tool call using MCP runtime."""
        # Check if tool execution requires approval
        approval_required = self._requires_approval(step)
        
        if approval_required:
            # Check if approval has been granted
            approval = await self._check_approval(task.id, step)
            if not approval or approval.status != "approved":
                raise ValueError(f"Tool execution requires approval for step {step.step_index}")
        
        # Execute tool
        try:
            result = await self.tool_runtime.execute_tool(
                tool_id=step.tool_id,
                operation=step.operation,
                input_data=step.input_data,
                timeout_seconds=300,  # Default timeout
                user_id=str(task.user_id),
                org_id=str(task.org_id),
            )
            
            # Create tool execution record
            tool_execution = ToolExecution(
                task_id=task.id,
                step_id=step.id,
                tool_id=step.tool_id,
                tool_name=step.tool_name,
                tool_category=step.extra_metadata.get('tool_category', 'unknown'),
                operation=step.operation,
                status="completed",
                requires_approval=approval_required,
                input_data=step.input_data,
                output_data=result,
                duration_ms=0,  # Will be calculated by tool_runtime
                cost=Decimal("0.00"),  # Will be calculated by tool_runtime
                retry_count=step.retry_count,
            )
            self.db.add(tool_execution)
            
            return result
            
        except Exception as e:
            # Create failed tool execution record
            tool_execution = ToolExecution(
                task_id=task.id,
                step_id=step.id,
                tool_id=step.tool_id,
                tool_name=step.tool_name,
                tool_category=step.extra_metadata.get('tool_category', 'unknown'),
                operation=step.operation,
                status="failed",
                requires_approval=approval_required,
                input_data=step.input_data,
                error=str(e),
                retry_count=step.retry_count,
            )
            self.db.add(tool_execution)
            
            raise
    
    def _requires_approval(self, step: PlanStep) -> bool:
        """Check if a step requires approval."""
        if step.action_type != "tool_call":
            return False
        
        # Check tool category and operation
        tool_category = step.extra_metadata.get('tool_category', '')
        operation = step.operation or ''
        
        # Write operations require approval
        write_keywords = ['create', 'update', 'delete', 'write', 'modify', 'execute']
        if any(keyword in operation.lower() for keyword in write_keywords):
            return True
        
        # Administrative tools require approval
        admin_categories = ['admin', 'system', 'config']
        if any(category in tool_category.lower() for category in admin_categories):
            return True
        
        return False
    
    async def _check_approval(
        self,
        task_id: str,
        step: PlanStep,
    ) -> Optional[Any]:
        """Check if approval has been granted for a step."""
        # This would check the approval_requests table
        # For now, implement a basic check
        return None
    
    def _is_write_operation(self, step: PlanStep) -> bool:
        """Check if a step performs a write operation."""
        if step.action_type != "tool_call":
            return False
        
        operation = step.operation or ''
        write_keywords = ['create', 'update', 'delete', 'write', 'modify', 'execute']
        return any(keyword in operation.lower() for keyword in write_keywords)
    
    async def _calculate_task_metrics(self, task: AgentTask) -> None:
        """Calculate final task metrics."""
        # Get all tool executions for this task
        result = await self.db.execute(
            select(ToolExecution).where(ToolExecution.task_id == task.id)
        )
        executions = result.scalars().all()
        
        # Calculate total cost
        total_cost = sum(exec.cost for exec in executions)
        task.total_cost = total_cost
        
        # Calculate total duration
        total_duration = sum(exec.duration_ms for exec in executions)
        task.total_duration_ms = total_duration
    
    async def _get_task(
        self, task_id: str, *, org_id: Optional[str] = None
    ) -> Optional[AgentTask]:
        """Get task by ID.

        ``org_id``, when supplied, scopes the lookup to a single organization
        so an AgentTask belonging to one tenant cannot be read, mutated, or
        cancelled by a user in another. Worker-only callers (no org context)
        may pass ``None``.
        """
        stmt = select(AgentTask).where(AgentTask.id == task_id)
        if org_id is not None:
            stmt = stmt.where(AgentTask.org_id == uuid.UUID(org_id))
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()
    
    async def cancel_task(
        self,
        task_id: str,
        org_id: Optional[str] = None,

        reason: Optional[str] = None,
    ) -> AgentTask:
        """Cancel an executing task."""
        logger.info(f"Cancelling task {task_id}")
        
        task = await self._get_task(task_id, org_id=org_id)
        if not task:
            raise ValueError(f"Task {task_id} not found")
        
        if task.status not in [TaskStatus.PENDING, TaskStatus.EXECUTING]:
            raise ValueError(f"Cannot cancel task in status: {task.status}")
        
        # Update task status
        task.status = TaskStatus.CANCELLED
        task.error = reason or "Task cancelled by user"
        task.completed_at = datetime.utcnow()
        
        # Cancel running steps
        if task.execution_plan_id:
            steps = await self.planning_service.get_plan_steps(
                task.execution_plan_id, str(task.org_id)
            )
            
            for step in steps:
                if step.status == StepStatus.RUNNING:
                    await self.planning_service.update_step_status(
                        step.id, StepStatus.CANCELLED, org_id=str(task.org_id)
                    )
        
        # Cancel running tool executions
        result = await self.db.execute(
            select(ToolExecution).where(
                and_(
                    ToolExecution.task_id == task_id,
                    ToolExecution.status == "running"
                )
            )
        )
        running_executions = result.scalars().all()
        
        for execution in running_executions:
            try:
                # Cancel the tool execution
                await self.tool_runtime.cancel_execution(execution.id)
                
                # Update execution record
                execution.status = "cancelled"
                execution.cancelled_at = datetime.utcnow()
                execution.error = "Task cancelled"
                
            except Exception as e:
                logger.error(f"Failed to cancel execution {execution.id}: {e}")
        
        await self.db.commit()
        await self.db.refresh(task)
        
        logger.info(f"Task {task_id} cancelled successfully")
        return task
    
    async def retry_task(
        self,
        task_id: str,
        org_id: Optional[str] = None,

        retry_from_step: Optional[int] = None,
    ) -> AgentTask:
        """Retry a failed task from a specific step."""
        logger.info(f"Retrying task {task_id} from step {retry_from_step}")
        
        task = await self._get_task(task_id, org_id=org_id)
        if not task:
            raise ValueError(f"Task {task_id} not found")
        
        if task.status != TaskStatus.FAILED:
            raise ValueError(f"Can only retry failed tasks, current status: {task.status}")
        
        # Reset task status
        task.status = TaskStatus.PENDING
        task.error = None
        task.started_at = None
        task.completed_at = None
        
        # Reset steps if retry_from_step is specified
        if retry_from_step is not None and task.execution_plan_id:
            steps = await self.planning_service.get_plan_steps(
                task.execution_plan_id, str(task.org_id)
            )
            
            for step in steps:
                if step.step_index >= retry_from_step:
                    await self.planning_service.update_step_status(
                        step.id, StepStatus.PENDING,
                        output_data=None,
                        error=None,
                        org_id=str(task.org_id),
                    )
        
        await self.db.commit()
        await self.db.refresh(task)
        
        logger.info(f"Task {task_id} ready for retry")
        return task
    
    async def get_task_status(
        self,
        task_id: str,
        org_id: Optional[str] = None,

        include_steps: bool = False,
        include_executions: bool = False,
    ) -> Dict[str, Any]:
        """Get detailed task status."""
        task = await self._get_task(task_id, org_id=org_id)
        if not task:
            raise ValueError(f"Task {task_id} not found")
        
        status = {
            "task_id": str(task.id),
            "status": task.status,
            "current_step": task.current_step_index,
            "total_steps": task.steps_total,
            "completed_steps": task.steps_completed,
            "total_cost": str(task.total_cost),
            "total_duration_ms": task.total_duration_ms,
            "created_at": task.created_at.isoformat(),
            "started_at": task.started_at.isoformat() if task.started_at else None,
            "completed_at": task.completed_at.isoformat() if task.completed_at else None,
            "error": task.error,
            "result": task.result,
        }
        
        if include_steps and task.execution_plan_id:
            steps = await self.planning_service.get_plan_steps(
                task.execution_plan_id, str(task.org_id)
            )
            status["steps"] = [
                {
                    "step_index": step.step_index,
                    "status": step.status,
                    "description": step.description,
                    "started_at": step.started_at.isoformat() if step.started_at else None,
                    "completed_at": step.completed_at.isoformat() if step.completed_at else None,
                    "duration_ms": step.duration_ms,
                    "error": step.error,
                }
                for step in steps
            ]
        
        if include_executions:
            result = await self.db.execute(
                select(ToolExecution).where(ToolExecution.task_id == task_id)
            )
            executions = result.scalars().all()
            status["executions"] = [
                {
                    "tool_name": exec.tool_name,
                    "operation": exec.operation,
                    "status": exec.status,
                    "duration_ms": exec.duration_ms,
                    "cost": str(exec.cost),
                    "error": exec.error,
                }
                for exec in executions
            ]
        
        return status