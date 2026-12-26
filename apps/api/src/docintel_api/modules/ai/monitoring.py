"""Monitoring and Metrics.

Tracks performance and quality metrics for AI operations including:
- Prompt tokens
- Completion tokens
- Total latency
- LLM latency
- Retrieval latency
- Prompt build time
- Context size
- Citation count
- Hallucination rate
- Cost per request

Per Sprint 6 requirements.
"""

from __future__ import annotations

import logging
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import select, and_, func
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.modules.ai.models import (
    AIRequest,
    AIResponse,
    AIMetric,
    Citation,
)
from docintel_api.kernel.db.session import get_session

logger = logging.getLogger(__name__)


@dataclass
class RequestMetrics:
    """Metrics collected during a single AI request."""

    request_id: uuid.UUID
    org_id: uuid.UUID
    user_id: uuid.UUID
    workspace_id: uuid.UUID
    provider: str
    model: str

    # Timing metrics
    total_latency_ms: int = 0
    prompt_build_time_ms: int = 0
    retrieval_latency_ms: int = 0
    llm_latency_ms: int = 0

    # Token metrics
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0

    # Context metrics
    context_size: int = 0
    retrieval_count: int = 0

    # Quality metrics
    citation_count: int = 0
    confidence_score: Optional[float] = None
    hallucination_detected: bool = False

    # Cost metrics
    cost_usd: Decimal = Decimal("0.000000")

    # Status
    status: str = "pending"
    error_message: Optional[str] = None

    # Additional metadata
    metadata: dict[str, Any] = field(default_factory=dict)

    # Timestamps
    started_at: datetime = field(default_factory=datetime.utcnow)
    completed_at: Optional[datetime] = None


class MetricsCollector:
    """Collects and stores metrics for AI operations.

    Provides comprehensive tracking of performance, cost, and quality
    metrics for monitoring and optimization.
    """

    # Metric types
    METRIC_LATENCY = "latency"
    METRIC_TOKENS = "tokens"
    METRIC_COST = "cost"
    METRIC_QUALITY = "quality"
    METRIC_PERFORMANCE = "performance"
    METRIC_ERROR = "error"

    def __init__(self):
        """Initialize metrics collector."""
        self._active_requests: dict[uuid.UUID, RequestMetrics] = {}

    def start_request_tracking(
        self,
        request_id: uuid.UUID,
        org_id: uuid.UUID,
        user_id: uuid.UUID,
        workspace_id: uuid.UUID,
        provider: str,
        model: str,
    ) -> RequestMetrics:
        """Start tracking a new request.

        Args:
            request_id: Request identifier
            org_id: Organization ID
            user_id: User ID
            workspace_id: Workspace ID
            provider: LLM provider
            model: Model name

        Returns:
            Request metrics object
        """
        metrics = RequestMetrics(
            request_id=request_id,
            org_id=org_id,
            user_id=user_id,
            workspace_id=workspace_id,
            provider=provider,
            model=model,
            started_at=datetime.utcnow(),
        )

        self._active_requests[request_id] = metrics
        logger.debug(f"Started tracking request {request_id}")
        return metrics

    def get_request_metrics(self, request_id: uuid.UUID) -> Optional[RequestMetrics]:
        """Get metrics for an active request.

        Args:
            request_id: Request identifier

        Returns:
            Request metrics or None
        """
        return self._active_requests.get(request_id)

    def end_request_tracking(
        self,
        request_id: uuid.UUID,
        status: str = "completed",
        error_message: Optional[str] = None,
    ) -> Optional[RequestMetrics]:
        """End tracking for a request.

        Args:
            request_id: Request identifier
            status: Final status
            error_message: Error message if failed

        Returns:
            Final request metrics or None
        """
        metrics = self._active_requests.get(request_id)
        if not metrics:
            logger.warning(f"No active metrics found for request {request_id}")
            return None

        metrics.status = status
        metrics.error_message = error_message
        metrics.completed_at = datetime.utcnow()

        # Calculate total latency if not set
        if metrics.total_latency_ms == 0 and metrics.completed_at:
            delta = metrics.completed_at - metrics.started_at
            metrics.total_latency_ms = int(delta.total_seconds() * 1000)

        # Remove from active tracking
        del self._active_requests[request_id]

        logger.debug(f"Ended tracking request {request_id} with status {status}")
        return metrics

    async def store_request_metrics(
        self,
        metrics: RequestMetrics,
    ) -> None:
        """Store request metrics in database.

        Args:
            metrics: Request metrics to store
        """
        async with get_session() as session:
            # Store in ai_metrics table
            metric_entries = [
                AIMetric(
                    org_id=metrics.org_id,
                    ai_request_id=metrics.request_id,
                    metric_type=self.METRIC_LATENCY,
                    metric_value=Decimal(str(metrics.total_latency_ms)),
                    metric_unit="ms",
                    metric_dimensions={
                        "provider": metrics.provider,
                        "model": metrics.model,
                        "component": "total",
                    },
                ),
                AIMetric(
                    org_id=metrics.org_id,
                    ai_request_id=metrics.request_id,
                    metric_type=self.METRIC_LATENCY,
                    metric_value=Decimal(str(metrics.llm_latency_ms)),
                    metric_unit="ms",
                    metric_dimensions={
                        "provider": metrics.provider,
                        "model": metrics.model,
                        "component": "llm",
                    },
                ),
                AIMetric(
                    org_id=metrics.org_id,
                    ai_request_id=metrics.request_id,
                    metric_type=self.METRIC_TOKENS,
                    metric_value=Decimal(str(metrics.total_tokens)),
                    metric_unit="tokens",
                    metric_dimensions={
                        "provider": metrics.provider,
                        "model": metrics.model,
                        "token_type": "total",
                    },
                ),
                AIMetric(
                    org_id=metrics.org_id,
                    ai_request_id=metrics.request_id,
                    metric_type=self.METRIC_COST,
                    metric_value=metrics.cost_usd,
                    metric_unit="usd",
                    metric_dimensions={
                        "provider": metrics.provider,
                        "model": metrics.model,
                    },
                ),
            ]

            # Add quality metrics
            if metrics.confidence_score is not None:
                metric_entries.append(
                    AIMetric(
                        org_id=metrics.org_id,
                        ai_request_id=metrics.request_id,
                        metric_type=self.METRIC_QUALITY,
                        metric_value=Decimal(str(metrics.confidence_score)),
                        metric_dimensions={
                            "provider": metrics.provider,
                            "model": metrics.model,
                            "quality_metric": "confidence",
                        },
                    )
                )

            # Add performance metrics
            metric_entries.append(
                AIMetric(
                    org_id=metrics.org_id,
                    ai_request_id=metrics.request_id,
                    metric_type=self.METRIC_PERFORMANCE,
                    metric_value=Decimal(str(metrics.context_size)),
                    metric_unit="tokens",
                    metric_dimensions={
                        "provider": metrics.provider,
                        "model": metrics.model,
                        "performance_metric": "context_size",
                    },
                )
            )

            # Add error metric if failed
            if status := "failed" if metrics.error_message else None:
                metric_entries.append(
                    AIMetric(
                        org_id=metrics.org_id,
                        ai_request_id=metrics.request_id,
                        metric_type=self.METRIC_ERROR,
                        metric_value=Decimal("1"),
                        metric_dimensions={
                            "provider": metrics.provider,
                            "model": metrics.model,
                            "error_message": metrics.error_message,
                        },
                    )
                )

            session.add_all(metric_entries)
            await session.commit()

            logger.debug(f"Stored {len(metric_entries)} metrics for request {metrics.request_id}")

    async def get_aggregate_metrics(
        self,
        org_id: uuid.UUID,
        start_date: datetime,
        end_date: datetime,
        metric_type: Optional[str] = None,
    ) -> dict[str, Any]:
        """Get aggregated metrics for a time period.

        Args:
            org_id: Organization ID
            start_date: Start of time period
            end_date: End of time period
            metric_type: Filter by metric type

        Returns:
            Aggregated metrics dictionary
        """
        async with get_session() as session:
            conditions = [
                AIMetric.org_id == org_id,
                AIMetric.collected_at >= start_date,
                AIMetric.collected_at <= end_date,
            ]

            if metric_type:
                conditions.append(AIMetric.metric_type == metric_type)

            # Get basic aggregations
            result = await session.execute(
                select(
                    AIMetric.metric_type,
                    AIMetric.metric_unit,
                    func.count(AIMetric.id).label("count"),
                    func.avg(AIMetric.metric_value).label("avg_value"),
                    func.sum(AIMetric.metric_value).label("sum_value"),
                    func.min(AIMetric.metric_value).label("min_value"),
                    func.max(AIMetric.metric_value).label("max_value"),
                )
                .where(and_(*conditions))
                .group_by(AIMetric.metric_type, AIMetric.metric_unit)
            )

            rows = result.all()

            aggregates = {}
            for row in rows:
                metric_type_name = row.metric_type
                aggregates[metric_type_name] = {
                    "unit": row.metric_unit,
                    "count": row.count,
                    "avg": float(row.avg_value) if row.avg_value else 0.0,
                    "sum": float(row.sum_value) if row.sum_value else 0.0,
                    "min": float(row.min_value) if row.min_value else 0.0,
                    "max": float(row.max_value) if row.max_value else 0.0,
                }

            return aggregates

    async def get_model_performance(
        self,
        org_id: uuid.UUID,
        start_date: datetime,
        end_date: datetime,
    ) -> dict[str, Any]:
        """Get performance metrics by model.

        Args:
            org_id: Organization ID
            start_date: Start of time period
            end_date: End of time period

        Returns:
            Model performance dictionary
        """
        async with get_session() as session:
            # Get metrics by provider and model from dimensions
            result = await session.execute(
                select(
                    AIRequest.provider,
                    AIRequest.model_name,
                    func.count(AIRequest.id).label("request_count"),
                    func.avg(AIRequest.total_latency_ms).label("avg_latency"),
                    func.sum(AIRequest.context_tokens).label("total_context_tokens"),
                )
                .where(
                    and_(
                        AIRequest.org_id == org_id,
                        AIRequest.created_at >= start_date,
                        AIRequest.created_at <= end_date,
                    )
                )
                .group_by(AIRequest.provider, AIRequest.model_name)
            )

            rows = result.all()

            model_performance = {}
            for row in rows:
                key = f"{row.provider}:{row.model_name}"
                model_performance[key] = {
                    "provider": row.provider,
                    "model": row.model_name,
                    "request_count": row.request_count,
                    "avg_latency_ms": float(row.avg_latency) if row.avg_latency else 0.0,
                    "total_context_tokens": row.total_context_tokens or 0,
                }

            return model_performance

    async def get_hallucination_rate(
        self,
        org_id: uuid.UUID,
        start_date: datetime,
        end_date: datetime,
    ) -> float:
        """Calculate hallucination rate for a time period.

        Args:
            org_id: Organization ID
            start_date: Start of time period
            end_date: End of time period

        Returns:
            Hallucination rate (0.0 to 1.0)
        """
        async with get_session() as session:
            # Get total responses and hallucinated responses
            result = await session.execute(
                select(
                    func.count(AIResponse.id).label("total"),
                    func.sum(
                        func.cast(AIResponse.hallucination_detected, type_=Integer)
                    ).label("hallucinated"),
                )
                .where(
                    and_(
                        AIResponse.org_id == org_id,
                        AIResponse.created_at >= start_date,
                        AIResponse.created_at <= end_date,
                    )
                )
            )

            row = result.one()
            total = row.total or 0
            hallucinated = row.hallucinated or 0

            if total == 0:
                return 0.0

            return hallucinated / total

    async def get_average_citation_count(
        self,
        org_id: uuid.UUID,
        start_date: datetime,
        end_date: datetime,
    ) -> float:
        """Get average citation count per response.

        Args:
            org_id: Organization ID
            start_date: Start of time period
            end_date: End of time period

        Returns:
            Average citation count
        """
        async with get_session() as session:
            result = await session.execute(
                select(
                    func.count(Citation.id).label("total_citations"),
                    func.count(
                        func.distinct(Citation.ai_response_id)
                    ).label("total_responses"),
                )
                .where(
                    and_(
                        Citation.org_id == org_id,
                        Citation.created_at >= start_date,
                        Citation.created_at <= end_date,
                    )
                )
            )

            row = result.one()
            total_citations = row.total_citations or 0
            total_responses = row.total_responses or 0

            if total_responses == 0:
                return 0.0

            return total_citations / total_responses

    def create_performance_report(
        self,
        metrics: RequestMetrics,
    ) -> dict[str, Any]:
        """Create a performance report for a single request.

        Args:
            metrics: Request metrics

        Returns:
            Performance report dictionary
        """
        report = {
            "request_id": str(metrics.request_id),
            "org_id": str(metrics.org_id),
            "user_id": str(metrics.user_id),
            "provider": metrics.provider,
            "model": metrics.model,
            "status": metrics.status,

            # Timing
            "timing": {
                "total_latency_ms": metrics.total_latency_ms,
                "prompt_build_time_ms": metrics.prompt_build_time_ms,
                "retrieval_latency_ms": metrics.retrieval_latency_ms,
                "llm_latency_ms": metrics.llm_latency_ms,
                "llm_percentage": (
                    metrics.llm_latency_ms / metrics.total_latency_ms * 100
                    if metrics.total_latency_ms > 0
                    else 0.0
                ),
            },

            # Tokens
            "tokens": {
                "prompt_tokens": metrics.prompt_tokens,
                "completion_tokens": metrics.completion_tokens,
                "total_tokens": metrics.total_tokens,
                "tokens_per_second": (
                    metrics.total_tokens / (metrics.llm_latency_ms / 1000)
                    if metrics.llm_latency_ms > 0
                    else 0.0
                ),
            },

            # Context
            "context": {
                "context_size": metrics.context_size,
                "retrieval_count": metrics.retrieval_count,
            },

            # Quality
            "quality": {
                "citation_count": metrics.citation_count,
                "confidence_score": metrics.confidence_score,
                "hallucination_detected": metrics.hallucination_detected,
            },

            # Cost
            "cost": {
                "cost_usd": float(metrics.cost_usd),
                "cost_per_1k_tokens": (
                    float(metrics.cost_usd) / (metrics.total_tokens / 1000)
                    if metrics.total_tokens > 0
                    else 0.0
                ),
            },

            # Timing
            "timestamps": {
                "started_at": metrics.started_at.isoformat(),
                "completed_at": metrics.completed_at.isoformat() if metrics.completed_at else None,
            },

            # Additional metadata
            "metadata": metrics.metadata,
        }

        if metrics.error_message:
            report["error"] = metrics.error_message

        return report


class MetricsTimer:
    """Context manager for timing operations."""

    def __init__(self, metrics: RequestMetrics, field_name: str):
        """Initialize timer.

        Args:
            metrics: Request metrics object
            field_name: Name of the field to update
        """
        self.metrics = metrics
        self.field_name = field_name
        self.start_time: Optional[float] = None

    def __enter__(self):
        """Start timing."""
        self.start_time = time.time()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """End timing and update metrics."""
        if self.start_time is not None:
            elapsed_ms = int((time.time() - self.start_time) * 1000)
            setattr(self.metrics, self.field_name, elapsed_ms)
        return False


# Global metrics collector instance
metrics_collector = MetricsCollector()