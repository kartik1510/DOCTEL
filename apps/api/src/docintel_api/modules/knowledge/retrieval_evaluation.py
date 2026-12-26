"""Retrieval evaluation framework.

Sprint 5: Comprehensive evaluation framework for retrieval quality assessment.
"""

from __future__ import annotations

from typing import Any, Optional
from dataclasses import dataclass
from datetime import datetime
import statistics

from docintel_api.kernel.log import get_logger

logger = get_logger(__name__)


@dataclass
class EvaluationQuery:
    """Single evaluation query with ground truth."""
    
    query_id: str
    query_text: str
    relevant_chunk_ids: list[str]
    relevance_scores: dict[str, float]  # chunk_id -> relevance score
    org_id: str
    metadata: dict[str, Any]


@dataclass
class EvaluationResult:
    """Result of evaluating a single query."""
    
    query_id: str
    retrieved_chunk_ids: list[str]
    relevant_chunk_ids: list[str]
    
    # Metrics
    recall_at_1: float
    recall_at_5: float
    recall_at_10: float
    precision_at_1: float
    precision_at_5: float
    precision_at_10: float
    mrr: float
    ndcg_at_5: float
    ndcg_at_10: float
    
    # Performance
    latency_ms: float
    
    # Details
    hits_at_positions: list[int]  # Positions where relevant chunks were found
    missing_relevant: list[str]  # Relevant chunks not retrieved


@dataclass
class BenchmarkReport:
    """Complete benchmark evaluation report."""
    
    benchmark_id: str
    timestamp: datetime
    total_queries: int
    avg_metrics: dict[str, float]
    per_query_results: list[EvaluationResult]
    
    # Performance metrics
    avg_latency_ms: float
    p50_latency_ms: float
    p95_latency_ms: float
    p99_latency_ms: float
    
    # Quality metrics
    recall_at_5: float
    recall_at_10: float
    precision_at_5: float
    precision_at_10: float
    mrr: float
    ndcg_at_10: float
    
    # Statistics
    queries_with_zero_results: int
    queries_perfect_recall: int  # All relevant docs retrieved
    queries_no_relevant_retrieved: int


class RetrievalEvaluator:
    """Evaluates retrieval quality using standard metrics.
    
    Metrics computed:
    - Recall@K: Fraction of relevant documents retrieved in top K
    - Precision@K: Fraction of retrieved documents that are relevant in top K
    - MRR (Mean Reciprocal Rank): Average of reciprocal ranks of first relevant doc
    - NDCG@K: Normalized Discounted Cumulative Gain at K
    """
    
    def __init__(self, config: Optional[dict[str, Any]] = None):
        """Initialize retrieval evaluator.
        
        Args:
            config: Configuration options
        """
        self.config = config or {}
        self.logger = get_logger(__name__)
        
        # Configuration
        self.eval_k_values = self.config.get("eval_k_values", [1, 5, 10])
        self.enable_detailed_logging = self.config.get("enable_detailed_logging", True)
    
    async def evaluate(
        self,
        retrieval_service: Any,
        evaluation_queries: list[EvaluationQuery],
    ) -> BenchmarkReport:
        """Run evaluation on a set of queries.
        
        Args:
            retrieval_service: Hybrid retrieval service
            evaluation_queries: List of evaluation queries with ground truth
            
        Returns:
            Complete benchmark report
        """
        benchmark_id = f"bench-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
        
        self.logger.info(
            "evaluation_started",
            benchmark_id=benchmark_id,
            query_count=len(evaluation_queries),
        )
        
        per_query_results = []
        latencies = []
        
        for eval_query in evaluation_queries:
            try:
                # Run retrieval
                start_time = datetime.now()
                result = await retrieval_service.retrieve(
                    query=eval_query.query_text,
                    org_id=eval_query.org_id,
                )
                latency_ms = (datetime.now() - start_time).total_seconds() * 1000
                latencies.append(latency_ms)
                
                # Extract retrieved chunk IDs
                retrieved_chunk_ids = [r["chunk_id"] for r in result.results]
                
                # Evaluate this query
                query_result = self._evaluate_query(
                    eval_query,
                    retrieved_chunk_ids,
                    latency_ms,
                )
                
                per_query_results.append(query_result)
                
            except Exception as exc:
                self.logger.error(
                    "evaluation_query_failed",
                    query_id=eval_query.query_id,
                    error=str(exc),
                    exc_info=True,
                )
                # Create failed result
                failed_result = EvaluationResult(
                    query_id=eval_query.query_id,
                    retrieved_chunk_ids=[],
                    relevant_chunk_ids=eval_query.relevant_chunk_ids,
                    recall_at_1=0.0,
                    recall_at_5=0.0,
                    recall_at_10=0.0,
                    precision_at_1=0.0,
                    precision_at_5=0.0,
                    precision_at_10=0.0,
                    mrr=0.0,
                    ndcg_at_5=0.0,
                    ndcg_at_10=0.0,
                    latency_ms=0.0,
                    hits_at_positions=[],
                    missing_relevant=eval_query.relevant_chunk_ids.copy(),
                )
                per_query_results.append(failed_result)
        
        # Calculate aggregate metrics
        report = self._generate_benchmark_report(
            benchmark_id,
            evaluation_queries,
            per_query_results,
            latencies,
        )
        
        self.logger.info(
            "evaluation_completed",
            benchmark_id=benchmark_id,
            avg_mrr=report.mrr,
            avg_ndcg=report.ndcg_at_10,
            avg_latency_ms=report.avg_latency_ms,
        )
        
        return report
    
    def _evaluate_query(
        self,
        eval_query: EvaluationQuery,
        retrieved_chunk_ids: list[str],
        latency_ms: float,
    ) -> EvaluationResult:
        """Evaluate a single query.
        
        Args:
            eval_query: Evaluation query with ground truth
            retrieved_chunk_ids: Retrieved chunk IDs
            latency_ms: Retrieval latency
            
        Returns:
            Evaluation result
        """
        relevant_set = set(eval_query.relevant_chunk_ids)
        retrieved_set = set(retrieved_chunk_ids)
        
        # Calculate Recall@K
        recall_at_1 = self._calculate_recall(retrieved_chunk_ids[:1], relevant_set)
        recall_at_5 = self._calculate_recall(retrieved_chunk_ids[:5], relevant_set)
        recall_at_10 = self._calculate_recall(retrieved_chunk_ids[:10], relevant_set)
        
        # Calculate Precision@K
        precision_at_1 = self._calculate_precision(retrieved_chunk_ids[:1], relevant_set)
        precision_at_5 = self._calculate_precision(retrieved_chunk_ids[:5], relevant_set)
        precision_at_10 = self._calculate_precision(retrieved_chunk_ids[:10], relevant_set)
        
        # Calculate MRR
        mrr = self._calculate_mrr(retrieved_chunk_ids, relevant_set)
        
        # Calculate NDCG@K
        ndcg_at_5 = self._calculate_ndcg(
            retrieved_chunk_ids[:5],
            eval_query.relevance_scores,
            k=5,
        )
        ndcg_at_10 = self._calculate_ndcg(
            retrieved_chunk_ids[:10],
            eval_query.relevance_scores,
            k=10,
        )
        
        # Track hits and missing
        hits_at_positions = [
            i + 1
            for i, chunk_id in enumerate(retrieved_chunk_ids[:10])
            if chunk_id in relevant_set
        ]
        missing_relevant = [
            chunk_id
            for chunk_id in eval_query.relevant_chunk_ids
            if chunk_id not in retrieved_set
        ]
        
        return EvaluationResult(
            query_id=eval_query.query_id,
            retrieved_chunk_ids=retrieved_chunk_ids,
            relevant_chunk_ids=eval_query.relevant_chunk_ids,
            recall_at_1=recall_at_1,
            recall_at_5=recall_at_5,
            recall_at_10=recall_at_10,
            precision_at_1=precision_at_1,
            precision_at_5=precision_at_5,
            precision_at_10=precision_at_10,
            mrr=mrr,
            ndcg_at_5=ndcg_at_5,
            ndcg_at_10=ndcg_at_10,
            latency_ms=latency_ms,
            hits_at_positions=hits_at_positions,
            missing_relevant=missing_relevant,
        )
    
    def _calculate_recall(
        self,
        retrieved: list[str],
        relevant: set[str],
    ) -> float:
        """Calculate recall@K.
        
        Args:
            retrieved: Retrieved document IDs
            relevant: Set of relevant document IDs
            
        Returns:
            Recall score
        """
        if not relevant:
            return 0.0
        
        retrieved_relevant = len(set(retrieved) & relevant)
        return retrieved_relevant / len(relevant)
    
    def _calculate_precision(
        self,
        retrieved: list[str],
        relevant: set[str],
    ) -> float:
        """Calculate precision@K.
        
        Args:
            retrieved: Retrieved document IDs
            relevant: Set of relevant document IDs
            
        Returns:
            Precision score
        """
        if not retrieved:
            return 0.0
        
        retrieved_relevant = len(set(retrieved) & relevant)
        return retrieved_relevant / len(retrieved)
    
    def _calculate_mrr(
        self,
        retrieved: list[str],
        relevant: set[str],
    ) -> float:
        """Calculate Mean Reciprocal Rank.
        
        Args:
            retrieved: Retrieved document IDs
            relevant: Set of relevant document IDs
            
        Returns:
            MRR score
        """
        for i, doc_id in enumerate(retrieved):
            if doc_id in relevant:
                return 1.0 / (i + 1)
        
        return 0.0
    
    def _calculate_ndcg(
        self,
        retrieved: list[str],
        relevance_scores: dict[str, float],
        k: int,
    ) -> float:
        """Calculate NDCG@K.
        
        Args:
            retrieved: Retrieved document IDs
            relevance_scores: Document ID -> relevance score mapping
            k: Cutoff value
            
        Returns:
            NDCG score
        """
        if not retrieved:
            return 0.0
        
        # Calculate DCG
        dcg = 0.0
        for i, doc_id in enumerate(retrieved[:k]):
            relevance = relevance_scores.get(doc_id, 0.0)
            dcg += relevance / (i + 1)  # Using log base e+1
        
        # Calculate ideal DCG (sort by relevance)
        ideal_relevances = sorted(
            [relevance_scores.get(doc_id, 0.0) for doc_id in relevance_scores.keys()],
            reverse=True,
        )[:k]
        idcg = sum(rel / (i + 1) for i, rel in enumerate(ideal_relevances))
        
        if idcg == 0:
            return 0.0
        
        return dcg / idcg
    
    def _generate_benchmark_report(
        self,
        benchmark_id: str,
        evaluation_queries: list[EvaluationQuery],
        per_query_results: list[EvaluationResult],
        latencies: list[float],
    ) -> BenchmarkReport:
        """Generate benchmark report from evaluation results.
        
        Args:
            benchmark_id: Benchmark ID
            evaluation_queries: Original evaluation queries
            per_query_results: Per-query evaluation results
            latencies: Query latencies
            
        Returns:
            Complete benchmark report
        """
        # Calculate average metrics
        recall_at_5 = statistics.mean([r.recall_at_5 for r in per_query_results])
        recall_at_10 = statistics.mean([r.recall_at_10 for r in per_query_results])
        precision_at_5 = statistics.mean([r.precision_at_5 for r in per_query_results])
        precision_at_10 = statistics.mean([r.precision_at_10 for r in per_query_results])
        mrr = statistics.mean([r.mrr for r in per_query_results])
        ndcg_at_10 = statistics.mean([r.ndcg_at_10 for r in per_query_results])
        
        # Calculate latency percentiles
        avg_latency_ms = statistics.mean(latencies) if latencies else 0
        p50_latency_ms = statistics.median(latencies) if latencies else 0
        sorted_latencies = sorted(latencies) if latencies else []
        p95_latency_ms = sorted_latencies[int(len(sorted_latencies) * 0.95)] if sorted_latencies else 0
        p99_latency_ms = sorted_latencies[int(len(sorted_latencies) * 0.99)] if sorted_latencies else 0
        
        # Calculate statistics
        queries_with_zero_results = sum(1 for r in per_query_results if not r.retrieved_chunk_ids)
        queries_perfect_recall = sum(1 for r in per_query_results if r.recall_at_10 == 1.0)
        queries_no_relevant_retrieved = sum(1 for r in per_query_results if r.mrr == 0.0)
        
        return BenchmarkReport(
            benchmark_id=benchmark_id,
            timestamp=datetime.now(),
            total_queries=len(per_query_results),
            avg_metrics={
                "recall_at_5": recall_at_5,
                "recall_at_10": recall_at_10,
                "precision_at_5": precision_at_5,
                "precision_at_10": precision_at_10,
                "mrr": mrr,
                "ndcg_at_10": ndcg_at_10,
            },
            per_query_results=per_query_results,
            avg_latency_ms=avg_latency_ms,
            p50_latency_ms=p50_latency_ms,
            p95_latency_ms=p95_latency_ms,
            p99_latency_ms=p99_latency_ms,
            recall_at_5=recall_at_5,
            recall_at_10=recall_at_10,
            precision_at_5=precision_at_5,
            precision_at_10=precision_at_10,
            mrr=mrr,
            ndcg_at_10=ndcg_at_10,
            queries_with_zero_results=queries_with_zero_results,
            queries_perfect_recall=queries_perfect_recall,
            queries_no_relevant_retrieved=queries_no_relevant_retrieved,
        )
    
    def generate_benchmark_dataset(
        self,
        num_queries: int = 100,
    ) -> list[EvaluationQuery]:
        """Generate a benchmark dataset for testing.
        
        Args:
            num_queries: Number of queries to generate
            
        Returns:
            List of evaluation queries
        """
        self.logger.info("generating_benchmark_dataset", num_queries=num_queries)
        
        # Mock implementation - in production, this would load from:
        # - Real user queries
        # - Curated test sets
        # - Domain-specific benchmarks
        
        queries = []
        for i in range(num_queries):
            query = EvaluationQuery(
                query_id=f"query-{i}",
                query_text=f"Test query {i} for evaluation",
                relevant_chunk_ids=[f"chunk-{i}-{j}" for j in range(3)],
                relevance_scores={f"chunk-{i}-{j}": 1.0 - (j * 0.1) for j in range(3)},
                org_id="test-org",
                metadata={"generated": True},
            )
            queries.append(query)
        
        return queries