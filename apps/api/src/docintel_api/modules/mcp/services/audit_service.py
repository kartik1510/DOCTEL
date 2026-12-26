"""MCP audit and monitoring service.

Per Sprint 7 requirements for MCP Framework & Tool Runtime.
Handles audit logging and performance metrics collection.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select, and_, func, desc
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.modules.mcp.models import (
    ToolExecution,
    ToolMetric,
    ToolHealthStatus,
)
from docintel_api.modules.mcp.schemas import (
    ToolExecutionResponse,
    ToolMetricResponse,
    ToolMetricsAggregation,
    ToolHealthStatusResponse,
)


class AuditService:
    """Service for tool execution audit logging."""
    
    def __init__(self, db: AsyncSession) -> None:
        """Initialize audit service."""
        self.db = db
    
    async def log_execution(
        self,
        execution_data: dict[str, Any],
    ) -> ToolExecutionResponse:
        """Log a tool execution.
        
        Args:
            execution_data: Execution data
            
        Returns:
            Created execution response
        """
        # Create execution record
        execution = ToolExecution(**execution_data)
        
        self.db.add(execution)
        await self.db.commit()
        await self.db.refresh(execution)
        
        return ToolExecutionResponse.model_validate(execution)
    
    async def get_execution(
        self,
        org_id: uuid.UUID,
        execution_id: str,
    ) -> ToolExecutionResponse | None:
        """Get execution by ID.
        
        Args:
            org_id: Organization ID
            execution_id: Execution ID
            
        Returns:
            Execution response or None if not found
        """
        result = await self.db.execute(
            select(ToolExecution).where(
                and_(
                    ToolExecution.execution_id == execution_id,
                    ToolExecution.org_id == org_id,
                )
            )
        )
        execution = result.scalar_one_or_none()
        
        if not execution:
            return None
        
        return ToolExecutionResponse.model_validate(execution)
    
    async def list_executions(
        self,
        org_id: uuid.UUID,
        tool_id: uuid.UUID | None = None,
        user_id: uuid.UUID | None = None,
        workspace_id: uuid.UUID | None = None,
        status: str | None = None,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> tuple[list[ToolExecutionResponse], int]:
        """List executions with filtering.
        
        Args:
            org_id: Organization ID
            tool_id: Filter by tool ID
            user_id: Filter by user ID
            workspace_id: Filter by workspace ID
            status: Filter by status
            start_time: Filter by start time
            end_time: Filter by end time
            page: Page number
            page_size: Items per page
            
        Returns:
            Tuple of (executions, total count)
        """
        # Build query
        query = select(ToolExecution).where(
            ToolExecution.org_id == org_id
        )
        
        # Apply filters
        if tool_id:
            query = query.where(ToolExecution.tool_id == tool_id)
        if user_id:
            query = query.where(ToolExecution.user_id == user_id)
        if workspace_id:
            query = query.where(ToolExecution.workspace_id == workspace_id)
        if status:
            query = query.where(ToolExecution.status == status)
        if start_time:
            query = query.where(ToolExecution.created_at >= start_time)
        if end_time:
            query = query.where(ToolExecution.created_at <= end_time)
        
        # Get total count
        count_query = select(func.count(ToolExecution.id)).where(query.whereclause)
        total_result = await self.db.execute(count_query)
        total = total_result.scalar() or 0
        
        # Apply pagination
        offset = (page - 1) * page_size
        query = query.order_by(desc(ToolExecution.created_at)).offset(offset).limit(page_size)
        
        # Execute query
        result = await self.db.execute(query)
        executions = result.scalars().all()
        
        return (
            [ToolExecutionResponse.model_validate(e) for e in executions],
            total,
        )
    
    async def get_execution_statistics(
        self,
        org_id: uuid.UUID,
        tool_id: uuid.UUID | None = None,
        time_range: timedelta = timedelta(hours=24),
    ) -> dict[str, Any]:
        """Get execution statistics.
        
        Args:
            org_id: Organization ID
            tool_id: Filter by tool ID
            time_range: Time range for statistics
            
        Returns:
            Statistics dictionary
        """
        # Calculate time range
        start_time = datetime.utcnow() - time_range
        
        # Build query
        query = select(ToolExecution).where(
            and_(
                ToolExecution.org_id == org_id,
                ToolExecution.created_at >= start_time,
            )
        )
        
        if tool_id:
            query = query.where(ToolExecution.tool_id == tool_id)
        
        # Execute query
        result = await self.db.execute(query)
        executions = result.scalars().all()
        
        # Calculate statistics
        total = len(executions)
        if total == 0:
            return {
                "total": 0,
                "by_status": {},
                "avg_duration_ms": 0,
                "success_rate": 0,
                "error_rate": 0,
            }
        
        # Count by status
        by_status: dict[str, int] = {}
        total_duration = 0
        completed_count = 0
        
        for execution in executions:
            status = execution.status
            by_status[status] = by_status.get(status, 0) + 1
            
            if execution.duration_ms:
                total_duration += execution.duration_ms
                completed_count += 1
        
        # Calculate averages
        avg_duration = total_duration / completed_count if completed_count > 0 else 0
        success_count = by_status.get("completed", 0)
        error_count = by_status.get("failed", 0) + by_status.get("timeout", 0)
        
        return {
            "total": total,
            "by_status": by_status,
            "avg_duration_ms": round(avg_duration, 2),
            "success_rate": round((success_count / total) * 100, 2) if total > 0 else 0,
            "error_rate": round((error_count / total) * 100, 2) if total > 0 else 0,
        }


class MetricsService:
    """Service for tool performance metrics."""
    
    def __init__(self, db: AsyncSession) -> None:
        """Initialize metrics service."""
        self.db = db
    
    async def record_metric(
        self,
        org_id: uuid.UUID,
        tool_id: uuid.UUID,
        metric_type: str,
        metric_value: float,
        metric_unit: str = "count",
        dimensions: dict[str, Any] | None = None,
        workspace_id: uuid.UUID | None = None,
    ) -> ToolMetricResponse:
        """Record a tool metric.
        
        Args:
            org_id: Organization ID
            tool_id: Tool ID
            metric_type: Metric type
            metric_value: Metric value
            metric_unit: Metric unit
            dimensions: Metric dimensions
            workspace_id: Workspace ID
            
        Returns:
            Created metric response
        """
        # Create metric
        metric = ToolMetric(
            org_id=org_id,
            tool_id=tool_id,
            metric_type=metric_type,
            metric_value=metric_value,
            metric_unit=metric_unit,
            metric_dimensions=dimensions or {},
            workspace_id=workspace_id,
        )
        
        self.db.add(metric)
        await self.db.commit()
        await self.db.refresh(metric)
        
        return ToolMetricResponse.model_validate(metric)
    
    async def get_metrics(
        self,
        org_id: uuid.UUID,
        tool_id: uuid.UUID | None = None,
        metric_type: str | None = None,
        time_range: timedelta = timedelta(hours=24),
        page: int = 1,
        page_size: int = 50,
    ) -> tuple[list[ToolMetricResponse], int]:
        """Get metrics with filtering.
        
        Args:
            org_id: Organization ID
            tool_id: Filter by tool ID
            metric_type: Filter by metric type
            time_range: Time range
            page: Page number
            page_size: Items per page
            
        Returns:
            Tuple of (metrics, total count)
        """
        # Calculate time range
        start_time = datetime.utcnow() - time_range
        
        # Build query
        query = select(ToolMetric).where(
            and_(
                ToolMetric.org_id == org_id,
                ToolMetric.collected_at >= start_time,
            )
        )
        
        # Apply filters
        if tool_id:
            query = query.where(ToolMetric.tool_id == tool_id)
        if metric_type:
            query = query.where(ToolMetric.metric_type == metric_type)
        
        # Get total count
        count_query = select(func.count(ToolMetric.id)).where(query.whereclause)
        total_result = await self.db.execute(count_query)
        total = total_result.scalar() or 0
        
        # Apply pagination
        offset = (page - 1) * page_size
        query = query.order_by(desc(ToolMetric.collected_at)).offset(offset).limit(page_size)
        
        # Execute query
        result = await self.db.execute(query)
        metrics = result.scalars().all()
        
        return (
            [ToolMetricResponse.model_validate(m) for m in metrics],
            total,
        )
    
    async def aggregate_metrics(
        self,
        org_id: uuid.UUID,
        tool_id: uuid.UUID,
        metric_type: str,
        time_range: timedelta = timedelta(hours=24),
    ) -> ToolMetricsAggregation | None:
        """Aggregate metrics for a tool.
        
        Args:
            org_id: Organization ID
            tool_id: Tool ID
            metric_type: Metric type
            time_range: Time range
            
        Returns:
            Aggregated metrics or None if no metrics found
        """
        # Calculate time range
        start_time = datetime.utcnow() - time_range
        
        # Build query
        query = select(ToolMetric).where(
            and_(
                ToolMetric.org_id == org_id,
                ToolMetric.tool_id == tool_id,
                ToolMetric.metric_type == metric_type,
                ToolMetric.collected_at >= start_time,
            )
        )
        
        # Execute query
        result = await self.db.execute(query)
        metrics = result.scalars().all()
        
        if not metrics:
            return None
        
        # Calculate aggregations
        values = [m.metric_value for m in metrics]
        
        return ToolMetricsAggregation(
            tool_id=tool_id,
            metric_type=metric_type,
            count=len(values),
            sum_value=sum(values),
            avg_value=sum(values) / len(values),
            min_value=min(values),
            max_value=max(values),
            time_range={
                "start": start_time,
                "end": datetime.utcnow(),
            },
        )


class HealthMonitoringService:
    """Service for tool health monitoring."""
    
    def __init__(self, db: AsyncSession) -> None:
        """Initialize health monitoring service."""
        self.db = db
    
    async def update_health_status(
        self,
        tool_id: uuid.UUID,
        health_status: str,
        uptime_percentage: float | None = None,
        avg_response_time_ms: int | None = None,
        success_rate: float | None = None,
        error_count_last_hour: int = 0,
        last_error_message: str | None = None,
        consecutive_failures: int = 0,
        health_check_data: dict[str, Any] | None = None,
    ) -> ToolHealthStatusResponse:
        """Update tool health status.
        
        Args:
            tool_id: Tool ID
            health_status: Health status (healthy, degraded, unhealthy, unknown)
            uptime_percentage: Uptime percentage
            avg_response_time_ms: Average response time
            success_rate: Success rate
            error_count_last_hour: Error count in last hour
            last_error_message: Last error message
            consecutive_failures: Consecutive failures
            health_check_data: Additional health check data
            
        Returns:
            Updated health status response
        """
        # Get existing health status
        result = await self.db.execute(
            select(ToolHealthStatus).where(ToolHealthStatus.tool_id == tool_id)
        )
        health = result.scalar_one_or_none()
        
        # Determine if healthy
        is_healthy = health_status == "healthy"
        
        if health:
            # Update existing
            health.health_status = health_status
            health.last_check_at = datetime.utcnow()
            health.uptime_percentage = uptime_percentage
            health.avg_response_time_ms = avg_response_time_ms
            health.success_rate = success_rate
            health.error_count_last_hour = error_count_last_hour
            health.last_error_message = last_error_message
            health.consecutive_failures = consecutive_failures
            health.is_healthy = is_healthy
            health.health_check_data = health_check_data or {}
            health.updated_at = datetime.utcnow()
        else:
            # Create new
            health = ToolHealthStatus(
                tool_id=tool_id,
                health_status=health_status,
                last_check_at=datetime.utcnow(),
                uptime_percentage=uptime_percentage,
                avg_response_time_ms=avg_response_time_ms,
                success_rate=success_rate,
                error_count_last_hour=error_count_last_hour,
                last_error_message=last_error_message,
                consecutive_failures=consecutive_failures,
                is_healthy=is_healthy,
                health_check_data=health_check_data or {},
            )
            self.db.add(health)
        
        await self.db.commit()
        await self.db.refresh(health)
        
        return ToolHealthStatusResponse.model_validate(health)
    
    async def get_health_status(
        self,
        tool_id: uuid.UUID,
    ) -> ToolHealthStatusResponse | None:
        """Get tool health status.
        
        Args:
            tool_id: Tool ID
            
        Returns:
            Health status response or None if not found
        """
        result = await self.db.execute(
            select(ToolHealthStatus).where(ToolHealthStatus.tool_id == tool_id)
        )
        health = result.scalar_one_or_none()
        
        if not health:
            return None
        
        return ToolHealthStatusResponse.model_validate(health)
    
    async def get_unhealthy_tools(
        self,
        org_id: uuid.UUID,
    ) -> list[ToolHealthStatusResponse]:
        """Get all unhealthy tools for an organization.
        
        Args:
            org_id: Organization ID
            
        Returns:
            List of unhealthy tool health statuses
        """
        # Get tool IDs for organization
        from sqlalchemy import select, and_
        from docintel_api.modules.mcp.models import Tool
        
        tool_result = await self.db.execute(
            select(Tool.id).where(
                and_(
                    Tool.org_id == org_id,
                    Tool.deleted_at.is_(None),
                )
            )
        )
        tool_ids = [row[0] for row in tool_result.all()]
        
        if not tool_ids:
            return []
        
        # Get health statuses for tools
        result = await self.db.execute(
            select(ToolHealthStatus).where(
                and_(
                    ToolHealthStatus.tool_id.in_(tool_ids),
                    ToolHealthStatus.is_healthy == False,
                )
            )
        )
        
        health_statuses = result.scalars().all()
        return [ToolHealthStatusResponse.model_validate(h) for h in health_statuses]