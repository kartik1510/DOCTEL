"""Metrics Service.

Per Sprint 13 requirements for Metrics Tracking.
Implements metrics collection for performance, cost tracking, and analytics.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Optional, List, Dict

from sqlalchemy import select, and_, func, desc
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.modules.agents.models import (
    AgentMetrics, AgentTask, ToolExecution, AgentTask as AgentTaskModel,
)
from docintel_api.modules.agents.schemas import AgentMetricsCreate

logger = logging.getLogger(__name__)


class MetricsService:
    """Service for collecting and analyzing agent metrics."""
    
    def __init__(self, db: AsyncSession) -> None:
        """Initialize metrics service."""
        self.db = db
    
    async def create_metric(
        self,
        metric_data: AgentMetricsCreate,
        org_id: str,
        user_id: Optional[str] = None,
    ) -> AgentMetrics:
        """Create a new metric entry."""
        logger.debug(f"Creating metric: {metric_data.metric_name}")
        
        metric = AgentMetrics(
            org_id=org_id,
            user_id=user_id,
            metric_type=metric_data.metric_type,
            metric_name=metric_data.metric_name,
            metric_value=float(metric_data.metric_value),
            metric_unit=metric_data.metric_unit,
            aggregation_period=metric_data.aggregation_period,
            period_start=metric_data.period_start,
            period_end=metric_data.period_end,
            dimensions=metric_data.dimensions or {},
            extra_metadata=metric_data.metadata or {},
        )
        
        self.db.add(metric)
        await self.db.commit()
        await self.db.refresh(metric)
        
        return metric
    
    async def get_metrics(
        self,
        org_id: str,
        metric_type: Optional[MetricTypeEnum] = None,
        metric_name: Optional[str] = None,
        user_id: Optional[str] = None,
        aggregation_period: Optional[AggregationPeriodEnum] = None,
        period_start: Optional[datetime] = None,
        period_end: Optional[datetime] = None,
        limit: int = 100,
    ) -> List[AgentMetrics]:
        """Query metrics with filters."""
        filters = [AgentMetrics.org_id == org_id]
        
        if metric_type:
            filters.append(AgentMetrics.metric_type == metric_type)
        
        if metric_name:
            filters.append(AgentMetrics.metric_name == metric_name)
        
        if user_id:
            filters.append(AgentMetrics.user_id == user_id)
        
        if aggregation_period:
            filters.append(AgentMetrics.aggregation_period == aggregation_period)
        
        if period_start:
            filters.append(AgentMetrics.period_start >= period_start)
        
        if period_end:
            filters.append(AgentMetrics.period_end <= period_end)
        
        result = await self.db.execute(
            select(AgentMetrics)
            .where(and_(*filters))
            .order_by(AgentMetrics.period_start.desc())
            .limit(limit)
        )
        
        return result.scalars().all()
    
    async def collect_task_metrics(
        self,
        task_id: str,
        org_id: str,
    ) -> Dict[str, Any]:
        """Collect comprehensive metrics for a task."""
        task = await self._get_task(task_id, org_id)
        if not task:
            raise ValueError(f"Task {task_id} not found")
        
        # Get tool executions
        result = await self.db.execute(
            select(ToolExecution).where(ToolExecution.task_id == task_id)
        )
        executions = result.scalars().all()
        
        # Calculate metrics
        total_executions = len(executions)
        successful_executions = len([e for e in executions if e.status == "completed"])
        failed_executions = len([e for e in executions if e.status == "failed"])
        
        total_duration = sum(e.duration_ms for e in executions)
        total_cost = sum(e.cost for e in executions)
        total_retries = sum(e.retry_count for e in executions)
        
        # Calculate averages
        avg_duration = total_duration / total_executions if total_executions > 0 else 0
        avg_cost = total_cost / total_executions if total_executions > 0 else Decimal("0.00")
        avg_retries = total_retries / total_executions if total_executions > 0 else 0
        
        return {
            "task_id": task_id,
            "status": task.status,
            "total_steps": task.steps_total,
            "completed_steps": task.steps_completed,
            "total_executions": total_executions,
            "successful_executions": successful_executions,
            "failed_executions": failed_executions,
            "success_rate_percent": round(successful_executions / total_executions * 100, 2) if total_executions > 0 else 0,
            "total_duration_ms": total_duration,
            "avg_duration_ms": round(avg_duration, 2),
            "total_cost": str(total_cost),
            "avg_cost": str(avg_cost),
            "total_retries": total_retries,
            "avg_retries": round(avg_retries, 2),
            "total_task_duration_ms": task.total_duration_ms,
            "total_task_cost": str(task.total_cost),
        }
    
    async def collect_performance_metrics(
        self,
        org_id: str,
        period_start: datetime,
        period_end: datetime,
    ) -> Dict[str, Any]:
        """Collect performance metrics for an organization."""
        # Get all tasks in period
        result = await self.db.execute(
            select(AgentTaskModel).where(
                and_(
                    AgentTaskModel.org_id == org_id,
                    AgentTaskModel.created_at >= period_start,
                    AgentTaskModel.created_at <= period_end,
                )
            )
        )
        tasks = result.scalars().all()
        
        total_tasks = len(tasks)
        completed_tasks = len([t for t in tasks if t.status == "completed"])
        failed_tasks = len([t for t in tasks if t.status == "failed"])
        cancelled_tasks = len([t for t in tasks if t.status == "cancelled"])
        
        # Calculate success rate
        completed_or_failed = completed_tasks + failed_tasks
        success_rate = (completed_tasks / completed_or_failed * 100) if completed_or_failed > 0 else 0
        
        # Calculate averages
        avg_duration = 0.0
        avg_cost = Decimal("0.00")
        avg_steps = 0.0
        
        completed_task_objects = [t for t in tasks if t.status == "completed"]
        if completed_task_objects:
            avg_duration = sum(t.total_duration_ms for t in completed_task_objects) / len(completed_task_objects)
            avg_cost = sum(t.total_cost for t in completed_task_objects) / len(completed_task_objects)
            avg_steps = sum(t.steps_total for t in completed_task_objects) / len(completed_task_objects)
        
        return {
            "org_id": org_id,
            "period_start": period_start.isoformat(),
            "period_end": period_end.isoformat(),
            "total_tasks": total_tasks,
            "completed_tasks": completed_tasks,
            "failed_tasks": failed_tasks,
            "cancelled_tasks": cancelled_tasks,
            "success_rate_percent": round(success_rate, 2),
            "avg_duration_ms": round(avg_duration, 2),
            "avg_cost": str(avg_cost),
            "avg_steps_per_task": round(avg_steps, 2),
        }
    
    async def collect_cost_metrics(
        self,
        org_id: str,
        period_start: datetime,
        period_end: datetime,
        user_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Collect cost metrics."""
        filters = [
            AgentTaskModel.org_id == org_id,
            AgentTaskModel.created_at >= period_start,
            AgentTaskModel.created_at <= period_end,
        ]
        
        if user_id:
            filters.append(AgentTaskModel.user_id == user_id)
        
        # Get tasks
        result = await self.db.execute(
            select(AgentTaskModel).where(and_(*filters))
        )
        tasks = result.scalars().all()
        
        # Get all tool executions for these tasks
        task_ids = [t.id for t in tasks]
        result = await self.db.execute(
            select(ToolExecution).where(ToolExecution.task_id.in_(task_ids))
        )
        executions = result.scalars().all()
        
        # Calculate costs
        total_cost = sum(t.total_cost for t in tasks)
        total_execution_cost = sum(e.cost for e in executions)
        
        # Cost by tool
        cost_by_tool = {}
        for execution in executions:
            tool_key = f"{execution.tool_name}.{execution.operation}"
            cost_by_tool[tool_key] = cost_by_tool.get(tool_key, Decimal("0.00")) + execution.cost
        
        # Cost by user
        cost_by_user = {}
        for task in tasks:
            user_key = str(task.user_id)
            cost_by_user[user_key] = cost_by_user.get(user_key, Decimal("0.00")) + task.total_cost
        
        # Daily cost breakdown
        daily_costs = {}
        for task in tasks:
            day_key = task.created_at.date().isoformat()
            daily_costs[day_key] = daily_costs.get(day_key, Decimal("0.00")) + task.total_cost
        
        return {
            "org_id": org_id,
            "period_start": period_start.isoformat(),
            "period_end": period_end.isoformat(),
            "total_cost": str(total_cost),
            "total_execution_cost": str(total_execution_cost),
            "total_tasks": len(tasks),
            "total_executions": len(executions),
            "avg_cost_per_task": str(total_cost / len(tasks)) if tasks else "0.00",
            "avg_cost_per_execution": str(total_execution_cost / len(executions)) if executions else "0.00",
            "cost_by_tool": {k: str(v) for k, v in cost_by_tool.items()},
            "cost_by_user": {k: str(v) for k, v in cost_by_user.items()},
            "daily_costs": {k: str(v) for k, v in daily_costs.items()},
        }
    
    async def collect_usage_metrics(
        self,
        org_id: str,
        period_start: datetime,
        period_end: datetime,
    ) -> Dict[str, Any]:
        """Collect usage metrics."""
        filters = [
            AgentTaskModel.org_id == org_id,
            AgentTaskModel.created_at >= period_start,
            AgentTaskModel.created_at <= period_end,
        ]
        
        # Get tasks
        result = await self.db.execute(
            select(AgentTaskModel).where(and_(*filters))
        )
        tasks = result.scalars().all()
        
        # Get executions
        task_ids = [t.id for t in tasks]
        result = await self.db.execute(
            select(ToolExecution).where(ToolExecution.task_id.in_(task_ids))
        )
        executions = result.scalars().all()
        
        # Usage by tool
        usage_by_tool = {}
        for execution in executions:
            tool_key = execution.tool_name
            usage_by_tool[tool_key] = usage_by_tool.get(tool_key, 0) + 1
        
        # Usage by operation
        usage_by_operation = {}
        for execution in executions:
            op_key = f"{execution.tool_name}.{execution.operation}"
            usage_by_operation[op_key] = usage_by_operation.get(op_key, 0) + 1
        
        # Usage by user
        usage_by_user = {}
        for task in tasks:
            user_key = str(task.user_id)
            usage_by_user[user_key] = usage_by_user.get(user_key, 0) + 1
        
        # Unique users
        unique_users = len(set(t.user_id for t in tasks))
        
        return {
            "org_id": org_id,
            "period_start": period_start.isoformat(),
            "period_end": period_end.isoformat(),
            "total_tasks": len(tasks),
            "total_executions": len(executions),
            "unique_users": unique_users,
            "avg_tasks_per_user": round(len(tasks) / unique_users, 2) if unique_users > 0 else 0,
            "usage_by_tool": usage_by_tool,
            "usage_by_operation": usage_by_operation,
            "usage_by_user": {k: v for k, v in usage_by_user.items()},
        }
    
    async def record_aggregated_metrics(
        self,
        org_id: str,
        aggregation_period: AggregationPeriodEnum,
    ) -> int:
        """Record aggregated metrics for a period."""
        # Determine period based on aggregation type
        now = datetime.utcnow()
        
        if aggregation_period == AggregationPeriodEnum.HOUR:
            period_start = now - timedelta(hours=1)
            period_end = now
        elif aggregation_period == AggregationPeriodEnum.DAY:
            period_start = now - timedelta(days=1)
            period_end = now
        elif aggregation_period == AggregationPeriodEnum.WEEK:
            period_start = now - timedelta(weeks=1)
            period_end = now
        elif aggregation_period == AggregationPeriodEnum.MONTH:
            period_start = now - timedelta(days=30)
            period_end = now
        else:
            raise ValueError(f"Unknown aggregation period: {aggregation_period}")
        
        # Collect metrics
        performance = await self.collect_performance_metrics(org_id, period_start, period_end)
        cost = await self.collect_cost_metrics(org_id, period_start, period_end)
        usage = await self.collect_usage_metrics(org_id, period_start, period_end)
        
        # Create metric entries
        metrics_created = 0
        
        # Performance metrics
        for metric_name, value in [
            ("total_tasks", performance["total_tasks"]),
            ("success_rate_percent", performance["success_rate_percent"]),
            ("avg_duration_ms", performance["avg_duration_ms"]),
            ("avg_cost", float(performance["avg_cost"]) if isinstance(performance["avg_cost"], (int, float, str)) else 0.0),
        ]:
            try:
                metric_data = AgentMetricsCreate(
                    metric_type=MetricTypeEnum.PERFORMANCE,
                    metric_name=metric_name,
                    metric_value=value,
                    metric_unit="count" if "tasks" in metric_name else "percent" if "rate" in metric_name else "ms" if "duration" in metric_name else "dollars",
                    aggregation_period=aggregation_period,
                    period_start=period_start,
                    period_end=period_end,
                    dimensions={"period": aggregation_period.value},
                )
                await self.create_metric(metric_data, org_id)
                metrics_created += 1
            except Exception as e:
                logger.error(f"Failed to create metric {metric_name}: {e}")
        
        # Cost metrics
        for metric_name, value in [
            ("total_cost", float(cost["total_cost"]) if isinstance(cost["total_cost"], (int, float, str)) else 0.0),
            ("avg_cost_per_task", float(cost["avg_cost_per_task"]) if isinstance(cost["avg_cost_per_task"], (int, float, str)) else 0.0),
        ]:
            try:
                metric_data = AgentMetricsCreate(
                    metric_type=MetricTypeEnum.COST,
                    metric_name=metric_name,
                    metric_value=value,
                    metric_unit="dollars",
                    aggregation_period=aggregation_period,
                    period_start=period_start,
                    period_end=period_end,
                    dimensions={"period": aggregation_period.value},
                )
                await self.create_metric(metric_data, org_id)
                metrics_created += 1
            except Exception as e:
                logger.error(f"Failed to create metric {metric_name}: {e}")
        
        # Usage metrics
        for metric_name, value in [
            ("total_executions", usage["total_executions"]),
            ("unique_users", usage["unique_users"]),
        ]:
            try:
                metric_data = AgentMetricsCreate(
                    metric_type=MetricTypeEnum.USAGE,
                    metric_name=metric_name,
                    metric_value=value,
                    metric_unit="count",
                    aggregation_period=aggregation_period,
                    period_start=period_start,
                    period_end=period_end,
                    dimensions={"period": aggregation_period.value},
                )
                await self.create_metric(metric_data, org_id)
                metrics_created += 1
            except Exception as e:
                logger.error(f"Failed to create metric {metric_name}: {e}")
        
        logger.info(f"Created {metrics_created} aggregated metrics for org {org_id}")
        return metrics_created
    
    async def get_cost_forecast(
        self,
        org_id: str,
        forecast_days: int = 30,
    ) -> Dict[str, Any]:
        """Generate cost forecast based on historical data."""
        # Get last 30 days of data
        period_end = datetime.utcnow()
        period_start = period_end - timedelta(days=30)
        
        cost_metrics = await self.collect_cost_metrics(org_id, period_start, period_end)
        
        # Calculate average daily cost
        daily_costs = cost_metrics["daily_costs"]
        avg_daily_cost = sum(float(v) for v in daily_costs.values()) / len(daily_costs) if daily_costs else 0
        
        # Simple forecast (linear extrapolation)
        forecast_total = avg_daily_cost * forecast_days
        
        # Forecast by tool
        cost_by_tool = cost_metrics["cost_by_tool"]
        forecast_by_tool = {}
        for tool, cost in cost_by_tool.items():
            forecast_by_tool[tool] = str(Decimal(str(cost)) / 30 * forecast_days)
        
        return {
            "org_id": org_id,
            "forecast_days": forecast_days,
            "historical_period_days": 30,
            "avg_daily_cost": round(avg_daily_cost, 2),
            "forecast_total_cost": round(forecast_total, 2),
            "forecast_by_tool": forecast_by_tool,
            "confidence": "low",  # Simple linear forecast has low confidence
        }
    
    async def get_metrics_summary(
        self,
        org_id: str,
        days: int = 30,
    ) -> Dict[str, Any]:
        """Get comprehensive metrics summary."""
        period_end = datetime.utcnow()
        period_start = period_end - timedelta(days=days)
        
        # Collect all metric types
        performance = await self.collect_performance_metrics(org_id, period_start, period_end)
        cost = await self.collect_cost_metrics(org_id, period_start, period_end)
        usage = await self.collect_usage_metrics(org_id, period_start, period_end)
        
        # Get forecast
        forecast = await self.get_cost_forecast(org_id)
        
        return {
            "org_id": org_id,
            "period_days": days,
            "period_start": period_start.isoformat(),
            "period_end": period_end.isoformat(),
            "performance": performance,
            "cost": cost,
            "usage": usage,
            "forecast": forecast,
        }
    
    async def cleanup_old_metrics(
        self,
        org_id: str,
        retention_days: int = 90,
    ) -> int:
        """Clean up old metrics beyond retention period."""
        cutoff_date = datetime.utcnow() - timedelta(days=retention_days)
        
        result = await self.db.execute(
            select(AgentMetrics).where(
                and_(
                    AgentMetrics.org_id == org_id,
                    AgentMetrics.recorded_at < cutoff_date
                )
            )
        )
        old_metrics = result.scalars().all()
        
        count = 0
        for metric in old_metrics:
            await self.db.delete(metric)
            count += 1
        
        await self.db.commit()
        
        logger.info(f"Cleaned up {count} old metrics for org {org_id}")
        return count
    
    async def _get_task(
        self,
        task_id: str,
        org_id: str,
    ) -> Optional[AgentTaskModel]:
        """Get task by ID and org."""
        result = await self.db.execute(
            select(AgentTaskModel).where(
                and_(
                    AgentTaskModel.id == task_id,
                    AgentTaskModel.org_id == org_id,
                )
            )
        )
        return result.scalar_one_or_none()