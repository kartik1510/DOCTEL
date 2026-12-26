"""Retrieval monitoring and metrics collection.

Sprint 5: Collect and track retrieval performance metrics.
"""

from __future__ import annotations

from typing import Any, Optional
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from collections import defaultdict
import statistics

from docintel_api.kernel.log import get_logger

logger = get_logger(__name__)


@dataclass
class RetrievalMetrics:
    """Metrics for a single retrieval operation."""
    
    query: str
    org_id: str
    user_id: Optional[str]
    timestamp: datetime
    
    # Latency metrics (ms)
    preprocessing_time_ms: Optional[float] = None
    rewriting_time_ms: Optional[float] = None
    embedding_time_ms: Optional[float] = None
    bm25_time_ms: Optional[float] = None
    vector_time_ms: Optional[float] = None
    fusion_time_ms: Optional[float] = None
    reranking_time_ms: Optional[float] = None
    compression_time_ms: Optional[float] = None
    total_time_ms: float = 0.0
    
    # Quality metrics
    results_count: int = 0
    avg_score: float = 0.0
    cache_hit: bool = False
    
    # Error tracking
    error: Optional[str] = None
    error_stage: Optional[str] = None


@dataclass
class AggregatedMetrics:
    """Aggregated metrics over a time period."""
    
    period_start: datetime
    period_end: datetime
    total_queries: int = 0
    successful_queries: int = 0
    failed_queries: int = 0
    
    # Latency percentiles (ms)
    p50_latency_ms: float = 0.0
    p95_latency_ms: float = 0.0
    p99_latency_ms: float = 0.0
    avg_latency_ms: float = 0.0
    
    # Component latencies (ms)
    avg_preprocessing_time_ms: float = 0.0
    avg_bm25_time_ms: float = 0.0
    avg_vector_time_ms: float = 0.0
    avg_reranking_time_ms: float = 0.0
    
    # Quality metrics
    avg_results_count: float = 0.0
    avg_score: float = 0.0
    
    # Cache metrics
    cache_hit_rate: float = 0.0
    
    # Error rate
    error_rate: float = 0.0
    
    # Quality metrics (from evaluation)
    recall_at_5: float = 0.0
    recall_at_10: float = 0.0
    precision_at_5: float = 0.0
    precision_at_10: float = 0.0
    mrr: float = 0.0
    ndcg: float = 0.0


class RetrievalMonitor:
    """Monitors and collects retrieval metrics.
    
    Tracks:
    - Retrieval latency (overall and per component)
    - Cache hit rates
    - Error rates
    - Quality metrics (Recall@K, Precision@K, MRR, NDCG)
    """
    
    def __init__(self, config: Optional[dict[str, Any]] = None):
        """Initialize retrieval monitor.
        
        Args:
            config: Configuration options
        """
        self.config = config or {}
        self.logger = get_logger(__name__)
        
        # Configuration
        self.max_metrics_history = self.config.get("max_metrics_history", 10000)
        self.aggregation_window_seconds = self.config.get(
            "aggregation_window_seconds", 300
        )  # 5 minutes
        
        # Metrics storage
        self.metrics_history: list[RetrievalMetrics] = []
        self.aggregated_metrics: dict[str, AggregatedMetrics] = {}
        
        # Component-level tracking
        self.component_latencies: dict[str, list[float]] = defaultdict(list)
        self.error_counts: dict[str, int] = defaultdict(int)
        
    def record_retrieval(
        self,
        metrics: RetrievalMetrics,
    ) -> None:
        """Record retrieval metrics.
        
        Args:
            metrics: Retrieval metrics to record
        """
        self.metrics_history.append(metrics)
        
        # Keep history within limit
        if len(self.metrics_history) > self.max_metrics_history:
            self.metrics_history = self.metrics_history[-self.max_metrics_history:]
        
        # Update component latencies
        if metrics.preprocessing_time_ms:
            self.component_latencies["preprocessing"].append(metrics.preprocessing_time_ms)
        if metrics.bm25_time_ms:
            self.component_latencies["bm25"].append(metrics.bm25_time_ms)
        if metrics.vector_time_ms:
            self.component_latencies["vector"].append(metrics.vector_time_ms)
        if metrics.reranking_time_ms:
            self.component_latencies["reranking"].append(metrics.reranking_time_ms)
        
        # Update error counts
        if metrics.error:
            error_key = f"{metrics.error_stage}:{metrics.error}" if metrics.error_stage else metrics.error
            self.error_counts[error_key] += 1
        
        self.logger.debug(
            "retrieval_metrics_recorded",
            query=metrics.query[:50],
            total_time_ms=metrics.total_time_ms,
            results_count=metrics.results_count,
        )
    
    def get_aggregated_metrics(
        self,
        org_id: Optional[str] = None,
        period_seconds: int = 300,
    ) -> AggregatedMetrics:
        """Get aggregated metrics for a time period.
        
        Args:
            org_id: Organization ID to filter by
            period_seconds: Time period in seconds
            
        Returns:
            Aggregated metrics
        """
        period_start = datetime.now() - timedelta(seconds=period_seconds)
        period_end = datetime.now()
        
        # Filter metrics by time period and org_id
        filtered_metrics = [
            m for m in self.metrics_history
            if m.timestamp >= period_start
            and (org_id is None or m.org_id == org_id)
        ]
        
        if not filtered_metrics:
            return AggregatedMetrics(
                period_start=period_start,
                period_end=period_end,
            )
        
        # Calculate basic counts
        total_queries = len(filtered_metrics)
        successful_queries = sum(1 for m in filtered_metrics if not m.error)
        failed_queries = total_queries - successful_queries
        
        # Calculate latency percentiles
        latencies = [m.total_time_ms for m in filtered_metrics]
        avg_latency_ms = statistics.mean(latencies)
        p50_latency_ms = statistics.median(latencies)
        
        sorted_latencies = sorted(latencies)
        p95_latency_ms = sorted_latencies[int(len(sorted_latencies) * 0.95)] if sorted_latencies else 0
        p99_latency_ms = sorted_latencies[int(len(sorted_latencies) * 0.99)] if sorted_latencies else 0
        
        # Calculate component latencies
        preprocessing_times = [m.preprocessing_time_ms for m in filtered_metrics if m.preprocessing_time_ms]
        avg_preprocessing_time_ms = statistics.mean(preprocessing_times) if preprocessing_times else 0
        
        bm25_times = [m.bm25_time_ms for m in filtered_metrics if m.bm25_time_ms]
        avg_bm25_time_ms = statistics.mean(bm25_times) if bm25_times else 0
        
        vector_times = [m.vector_time_ms for m in filtered_metrics if m.vector_time_ms]
        avg_vector_time_ms = statistics.mean(vector_times) if vector_times else 0
        
        reranking_times = [m.reranking_time_ms for m in filtered_metrics if m.reranking_time_ms]
        avg_reranking_time_ms = statistics.mean(reranking_times) if reranking_times else 0
        
        # Calculate quality metrics
        results_counts = [m.results_count for m in filtered_metrics]
        avg_results_count = statistics.mean(results_counts) if results_counts else 0
        
        scores = [m.avg_score for m in filtered_metrics if m.avg_score > 0]
        avg_score = statistics.mean(scores) if scores else 0
        
        # Calculate cache hit rate
        cache_hits = sum(1 for m in filtered_metrics if m.cache_hit)
        cache_hit_rate = cache_hits / total_queries if total_queries > 0 else 0
        
        # Calculate error rate
        error_rate = failed_queries / total_queries if total_queries > 0 else 0
        
        return AggregatedMetrics(
            period_start=period_start,
            period_end=period_end,
            total_queries=total_queries,
            successful_queries=successful_queries,
            failed_queries=failed_queries,
            p50_latency_ms=p50_latency_ms,
            p95_latency_ms=p95_latency_ms,
            p99_latency_ms=p99_latency_ms,
            avg_latency_ms=avg_latency_ms,
            avg_preprocessing_time_ms=avg_preprocessing_time_ms,
            avg_bm25_time_ms=avg_bm25_time_ms,
            avg_vector_time_ms=avg_vector_time_ms,
            avg_reranking_time_ms=avg_reranking_time_ms,
            avg_results_count=avg_results_count,
            avg_score=avg_score,
            cache_hit_rate=cache_hit_rate,
            error_rate=error_rate,
        )
    
    def get_component_metrics(
        self,
        component: str,
        period_seconds: int = 300,
    ) -> dict[str, float]:
        """Get metrics for a specific component.
        
        Args:
            component: Component name (e.g., "bm25", "vector", "reranking")
            period_seconds: Time period in seconds
            
        Returns:
            Component metrics
        """
        period_start = datetime.now() - timedelta(seconds=period_seconds)
        
        # Filter metrics by time period
        filtered_metrics = [
            m for m in self.metrics_history
            if m.timestamp >= period_start
        ]
        
        if not filtered_metrics:
            return {}
        
        # Get component-specific latencies
        latencies = []
        for m in filtered_metrics:
            if component == "preprocessing" and m.preprocessing_time_ms:
                latencies.append(m.preprocessing_time_ms)
            elif component == "bm25" and m.bm25_time_ms:
                latencies.append(m.bm25_time_ms)
            elif component == "vector" and m.vector_time_ms:
                latencies.append(m.vector_time_ms)
            elif component == "reranking" and m.reranking_time_ms:
                latencies.append(m.reranking_time_ms)
        
        if not latencies:
            return {}
        
        return {
            "avg_latency_ms": statistics.mean(latencies),
            "p50_latency_ms": statistics.median(latencies),
            "p95_latency_ms": sorted(latencies)[int(len(latencies) * 0.95)],
            "p99_latency_ms": sorted(latencies)[int(len(latencies) * 0.99)],
            "min_latency_ms": min(latencies),
            "max_latency_ms": max(latencies),
        }
    
    def get_error_summary(
        self,
        period_seconds: int = 300,
    ) -> dict[str, Any]:
        """Get error summary for a time period.
        
        Args:
            period_seconds: Time period in seconds
            
        Returns:
            Error summary
        """
        period_start = datetime.now() - timedelta(seconds=period_seconds)
        
        # Filter metrics by time period
        filtered_metrics = [
            m for m in self.metrics_history
            if m.timestamp >= period_start and m.error
        ]
        
        if not filtered_metrics:
            return {"total_errors": 0, "errors_by_stage": {}}
        
        # Group errors by stage
        errors_by_stage = defaultdict(list)
        for m in filtered_metrics:
            stage = m.error_stage or "unknown"
            errors_by_stage[stage].append(m.error)
        
        return {
            "total_errors": len(filtered_metrics),
            "errors_by_stage": {
                stage: {
                    "count": len(errors),
                    "most_common": max(set(errors), key=errors.count) if errors else None,
                }
                for stage, errors in errors_by_stage.items()
            },
        }
    
    def reset_metrics(self) -> None:
        """Reset all metrics."""
        self.metrics_history.clear()
        self.component_latencies.clear()
        self.error_counts.clear()
        self.logger.info("metrics_reset")


# Global monitor instance
_global_monitor: Optional[RetrievalMonitor] = None


def get_monitor() -> RetrievalMonitor:
    """Get global monitor instance.
    
    Returns:
        Global RetrievalMonitor instance
    """
    global _global_monitor
    if _global_monitor is None:
        _global_monitor = RetrievalMonitor()
    return _global_monitor