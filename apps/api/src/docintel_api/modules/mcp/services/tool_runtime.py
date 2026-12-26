"""MCP tool execution runtime.

Per Sprint 7 requirements for MCP Framework & Tool Runtime.
Handles tool invocation, validation, timeout, retry, and cancellation.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timedelta
from typing import Any, Callable
from enum import Enum

import httpx
from pydantic import ValidationError
from sqlalchemy import select, and_
from sqlalchemy.ext.asyncio import AsyncSession
from tenacity import (
    retry,
    stop_after_attempt,
    wait_exponential,
    retry_if_exception_type,
)

from docintel_api.modules.mcp.models import Tool, ToolExecution, ToolMetric
from docintel_api.modules.mcp.schemas import (
    ToolExecutionCreate,
    ToolExecutionResponse,
    ToolMetricCreate,
)


class ExecutionStatus(str, Enum):
    """Tool execution status."""
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"


class ToolExecutionRuntime:
    """Tool execution runtime with validation, timeout, retry, and cancellation."""
    
    def __init__(self, db: AsyncSession) -> None:
        """Initialize tool execution runtime."""
        self.db = db
        self._active_executions: dict[str, asyncio.Task] = {}
        self._cancellation_tokens: dict[str, asyncio.Event] = {}
    
    async def execute_tool(
        self,
        org_id: uuid.UUID,
        user_id: uuid.UUID,
        execution_request: ToolExecutionCreate,
    ) -> ToolExecutionResponse:
        """Execute a tool with full runtime support.
        
        Args:
            org_id: Organization ID
            user_id: User ID executing the tool
            execution_request: Tool execution request
            
        Returns:
            Tool execution response
        """
        # Check idempotency
        if execution_request.idempotency_key:
            existing = await self._get_existing_execution(
                org_id, execution_request.idempotency_key
            )
            if existing:
                return ToolExecutionResponse.model_validate(existing)
        
        # Get tool
        tool = await self._get_tool(org_id, execution_request.tool_id)
        if not tool:
            raise ValueError(f"Tool {execution_request.tool_id} not found")
        
        # Validate tool is enabled
        if not tool.enabled:
            raise ValueError(f"Tool {tool.name} is disabled")
        
        # Validate input
        await self._validate_input(tool, execution_request.input_data)
        
        # Create execution record
        execution_id = str(uuid.uuid4())
        execution = ToolExecution(
            org_id=org_id,
            tool_id=execution_request.tool_id,
            user_id=user_id,
            workspace_id=execution_request.workspace_id,
            execution_id=execution_id,
            status=ExecutionStatus.PENDING,
            input_data=execution_request.input_data,
            timeout_seconds=execution_request.timeout_seconds,
            idempotency_key=execution_request.idempotency_key,
            metadata=execution_request.metadata,
        )
        
        self.db.add(execution)
        await self.db.commit()
        await self.db.refresh(execution)
        
        # Execute tool asynchronously
        task = asyncio.create_task(
            self._execute_with_runtime(
                execution_id, tool, execution_request.input_data
            )
        )
        self._active_executions[execution_id] = task
        
        try:
            # Wait for execution to complete or timeout
            result = await asyncio.wait_for(
                task,
                timeout=execution_request.timeout_seconds + 5,  # Buffer
            )
            return ToolExecutionResponse.model_validate(result)
        except asyncio.TimeoutError:
            await self._cancel_execution(execution_id)
            execution.status = ExecutionStatus.TIMEOUT
            execution.error_message = f"Execution timed out after {execution_request.timeout_seconds}s"
            execution.completed_at = datetime.utcnow()
            execution.duration_ms = int(
                (execution.completed_at - execution.started_at).total_seconds() * 1000
            ) if execution.started_at else None
            await self.db.commit()
            await self.db.refresh(execution)
            return ToolExecutionResponse.model_validate(execution)
    
    async def cancel_execution(
        self,
        org_id: uuid.UUID,
        execution_id: str,
    ) -> bool:
        """Cancel a running tool execution.
        
        Args:
            org_id: Organization ID
            execution_id: Execution ID
            
        Returns:
            True if cancelled, False if not found or already completed
        """
        # Get execution
        execution = await self._get_execution_by_id(org_id, execution_id)
        if not execution:
            return False
        
        # Check if can be cancelled
        if execution.status not in [ExecutionStatus.PENDING, ExecutionStatus.RUNNING]:
            return False
        
        # Cancel execution
        await self._cancel_execution(execution_id)
        execution.status = ExecutionStatus.CANCELLED
        execution.completed_at = datetime.utcnow()
        execution.duration_ms = int(
            (execution.completed_at - execution.started_at).total_seconds() * 1000
        ) if execution.started_at else None
        
        await self.db.commit()
        
        return True
    
    async def get_execution_status(
        self,
        org_id: uuid.UUID,
        execution_id: str,
    ) -> ToolExecutionResponse | None:
        """Get execution status.
        
        Args:
            org_id: Organization ID
            execution_id: Execution ID
            
        Returns:
            Execution response or None if not found
        """
        execution = await self._get_execution_by_id(org_id, execution_id)
        if not execution:
            return None
        
        return ToolExecutionResponse.model_validate(execution)
    
    async def _execute_with_runtime(
        self,
        execution_id: str,
        tool: Tool,
        input_data: dict[str, Any],
    ) -> ToolExecution:
        """Execute tool with runtime support.
        
        Args:
            execution_id: Execution ID
            tool: Tool model
            input_data: Input data
            
        Returns:
            Updated execution model
        """
        # Get execution
        execution = await self.db.execute(
            select(ToolExecution).where(ToolExecution.execution_id == execution_id)
        )
        execution = execution.scalar_one_or_none()
        
        if not execution:
            raise ValueError(f"Execution {execution_id} not found")
        
        # Check for cancellation
        if execution_id in self._cancellation_tokens:
            if self._cancellation_tokens[execution_id].is_set():
                execution.status = ExecutionStatus.CANCELLED
                execution.completed_at = datetime.utcnow()
                await self.db.commit()
                return execution
        
        # Update status to running
        execution.status = ExecutionStatus.RUNNING
        execution.started_at = datetime.utcnow()
        await self.db.commit()
        
        try:
            # Execute with retry logic
            output_data = await self._execute_with_retry(
                tool, input_data, execution_id
            )
            
            # Validate output
            await self._validate_output(tool, output_data)
            
            # Update execution
            execution.status = ExecutionStatus.COMPLETED
            execution.output_data = output_data
            execution.completed_at = datetime.utcnow()
            execution.duration_ms = int(
                (execution.completed_at - execution.started_at).total_seconds() * 1000
            )
            
            # Record metrics
            await self._record_metrics(
                execution.org_id,
                tool.id,
                "execution_duration_ms",
                execution.duration_ms,
                "milliseconds",
            )
            await self._record_metrics(
                execution.org_id,
                tool.id,
                "execution_success",
                1,
                "count",
            )
            
            await self.db.commit()
            await self.db.refresh(execution)
            
            return execution
            
        except Exception as e:
            # Handle error
            execution.status = ExecutionStatus.FAILED
            execution.error_message = str(e)
            execution.error_code = type(e).__name__
            execution.completed_at = datetime.utcnow()
            execution.duration_ms = int(
                (execution.completed_at - execution.started_at).total_seconds() * 1000
            ) if execution.started_at else None
            
            # Record error metrics
            await self._record_metrics(
                execution.org_id,
                tool.id,
                "execution_failure",
                1,
                "count",
            )
            
            await self.db.commit()
            await self.db.refresh(execution)
            
            raise
    
    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=10),
        retry=retry_if_exception_type((httpx.HTTPError, asyncio.TimeoutError)),
    )
    async def _execute_with_retry(
        self,
        tool: Tool,
        input_data: dict[str, Any],
        execution_id: str,
    ) -> dict[str, Any]:
        """Execute tool with retry logic.
        
        Args:
            tool: Tool model
            input_data: Input data
            execution_id: Execution ID
            
        Returns:
            Tool output data
            
        Raises:
            Exception: If execution fails after retries
        """
        # Check for cancellation
        if execution_id in self._cancellation_tokens:
            if self._cancellation_tokens[execution_id].is_set():
                raise asyncio.CancelledError("Execution cancelled")
        
        # Execute based on tool type
        if tool.tool_type == "http":
            return await self._execute_http_tool(tool, input_data)
        elif tool.tool_type == "internal":
            return await self._execute_internal_tool(tool, input_data)
        else:
            raise ValueError(f"Unsupported tool type: {tool.tool_type}")
    
    async def _execute_http_tool(
        self,
        tool: Tool,
        input_data: dict[str, Any],
    ) -> dict[str, Any]:
        """Execute HTTP tool.
        
        Args:
            tool: Tool model
            input_data: Input data
            
        Returns:
            Tool output data
        """
        if not tool.endpoint_url:
            raise ValueError("HTTP tool requires endpoint_url")
        
        # Build request
        headers = {
            "Content-Type": "application/json",
            "User-Agent": "DocIntel-MCP-Runtime/1.0",
        }
        
        # Add auth if configured
        if tool.auth_type == "bearer" and "bearer_token" in tool.configuration:
            headers["Authorization"] = f"Bearer {tool.configuration['bearer_token']}"
        elif tool.auth_type == "api_key" and "api_key" in tool.configuration:
            headers["X-API-Key"] = tool.configuration["api_key"]
        
        # Execute HTTP request with timeout
        timeout = httpx.Timeout(tool.timeout_seconds)
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(
                tool.endpoint_url,
                json=input_data,
                headers=headers,
            )
            response.raise_for_status()
            
            return response.json()
    
    async def _execute_internal_tool(
        self,
        tool: Tool,
        input_data: dict[str, Any],
    ) -> dict[str, Any]:
        """Execute internal tool.
        
        Args:
            tool: Tool model
            input_data: Input data
            
        Returns:
            Tool output data
        """
        # For now, return a stub response
        # Future sprints will implement actual internal tools
        return {
            "result": "internal_tool_execution",
            "tool_name": tool.name,
            "input": input_data,
            "timestamp": datetime.utcnow().isoformat(),
        }
    
    async def _validate_input(
        self,
        tool: Tool,
        input_data: dict[str, Any],
    ) -> None:
        """Validate tool input against schema.
        
        Args:
            tool: Tool model
            input_data: Input data
            
        Raises:
            ValidationError: If input is invalid
        """
        if not tool.input_schema:
            return
        
        try:
            # Use jsonschema for validation if available
            # For now, just check required fields
            required_fields = tool.input_schema.get("required", [])
            for field in required_fields:
                if field not in input_data:
                    raise ValidationError(f"Missing required field: {field}")
                    
        except ValidationError as e:
            raise ValidationError(f"Input validation failed: {e}")
    
    async def _validate_output(
        self,
        tool: Tool,
        output_data: dict[str, Any],
    ) -> None:
        """Validate tool output against schema.
        
        Args:
            tool: Tool model
            output_data: Output data
            
        Raises:
            ValidationError: If output is invalid
        """
        if not tool.output_schema:
            return
        
        try:
            # Use jsonschema for validation if available
            # For now, just check required fields
            required_fields = tool.output_schema.get("required", [])
            for field in required_fields:
                if field not in output_data:
                    raise ValidationError(f"Missing required field in output: {field}")
                    
        except ValidationError as e:
            raise ValidationError(f"Output validation failed: {e}")
    
    async def _cancel_execution(
        self,
        execution_id: str,
    ) -> None:
        """Cancel an execution.
        
        Args:
            execution_id: Execution ID
        """
        # Set cancellation token
        if execution_id in self._cancellation_tokens:
            self._cancellation_tokens[execution_id].set()
        
        # Cancel task
        if execution_id in self._active_executions:
            self._active_executions[execution_id].cancel()
            del self._active_executions[execution_id]
    
    async def _record_metrics(
        self,
        org_id: uuid.UUID,
        tool_id: uuid.UUID,
        metric_type: str,
        metric_value: float,
        metric_unit: str = "count",
    ) -> None:
        """Record tool execution metrics.
        
        Args:
            org_id: Organization ID
            tool_id: Tool ID
            metric_type: Metric type
            metric_value: Metric value
            metric_unit: Metric unit
        """
        metric = ToolMetric(
            org_id=org_id,
            tool_id=tool_id,
            metric_type=metric_type,
            metric_value=metric_value,
            metric_unit=metric_unit,
            collected_at=datetime.utcnow(),
        )
        
        self.db.add(metric)
        await self.db.commit()
    
    async def _get_tool(
        self,
        org_id: uuid.UUID,
        tool_id: uuid.UUID,
    ) -> Tool | None:
        """Get tool by ID.
        
        Args:
            org_id: Organization ID
            tool_id: Tool ID
            
        Returns:
            Tool model or None
        """
        result = await self.db.execute(
            select(Tool).where(
                and_(
                    Tool.id == tool_id,
                    Tool.org_id == org_id,
                    Tool.deleted_at.is_(None),
                )
            )
        )
        return result.scalar_one_or_none()
    
    async def _get_execution_by_id(
        self,
        org_id: uuid.UUID,
        execution_id: str,
    ) -> ToolExecution | None:
        """Get execution by ID.
        
        Args:
            org_id: Organization ID
            execution_id: Execution ID
            
        Returns:
            Execution model or None
        """
        result = await self.db.execute(
            select(ToolExecution).where(
                and_(
                    ToolExecution.execution_id == execution_id,
                    ToolExecution.org_id == org_id,
                )
            )
        )
        return result.scalar_one_or_none()
    
    async def _get_existing_execution(
        self,
        org_id: uuid.UUID,
        idempotency_key: str,
    ) -> ToolExecution | None:
        """Get existing execution by idempotency key.
        
        Args:
            org_id: Organization ID
            idempotency_key: Idempotency key
            
        Returns:
            Execution model or None
        """
        # Look for executions in the last 24 hours
        cutoff = datetime.utcnow() - timedelta(hours=24)
        
        result = await self.db.execute(
            select(ToolExecution).where(
                and_(
                    ToolExecution.org_id == org_id,
                    ToolExecution.idempotency_key == idempotency_key,
                    ToolExecution.created_at >= cutoff,
                )
            )
        )
        return result.scalar_one_or_none()