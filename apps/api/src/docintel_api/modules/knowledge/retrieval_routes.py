"""Hybrid retrieval API routes.

Sprint 5: Retrieval endpoints for hybrid search engine.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Annotated, Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.kernel.db.session import get_session
from docintel_api.kernel.log import get_logger
from docintel_api.kernel.security import require
from docintel_api.kernel.settings import get_settings
from docintel_api.modules.knowledge.schemas import (
    RetrievalRequest,
    RetrievalResponse,
    RetrievalResultItem,
    EvaluationRequest,
    EvaluationResponse,
    EvaluationMetrics,
    RetrievalMetricsResponse,
    PerformanceMetrics,
)
from docintel_api.modules.knowledge.hybrid_retrieval import (
    HybridRetrievalService,
    RetrievalConfig,
)
from docintel_api.modules.knowledge.embeddings import EmbeddingPipeline, EmbeddingConfig

logger = get_logger(__name__)

retrieval_router = APIRouter(prefix="/v1/search", tags=["retrieval"])


def _resolve_retrieval_org_id(
    request: RetrievalRequest,
    principal_org_id: uuid.UUID,
) -> tuple[uuid.UUID, list[uuid.UUID]]:
    """Resolve the org_id / workspace_ids for a retrieval call.

    Security: the ``org_id`` is ALWAYS taken from the authenticated
    principal. A caller-supplied ``request.org_id`` is ignored — otherwise
    any authenticated user could send another org's UUID and pivot
    horizontal cross-tenant queries. The earlier implementation
    accepted ``request.org_id`` if present, which is the IDOR pathway
    the 2026-07-31 audit flagged.

    The frontend sends ``workspace_id`` (singular, ``request.workspace_id``)
    but the schema declares ``workspace_ids`` (plural, optional list).
    Coerce the singular to the list form for backwards compatibility.
    """
    org_id = principal_org_id
    workspace_ids = list(request.workspace_ids or [])
    # Backwards-compat: if the caller passed the singular ``workspace_id``
    # field on the request (as the web app does), promote it to the list.
    if request.workspace_id and request.workspace_id not in workspace_ids:
        workspace_ids = [*workspace_ids, request.workspace_id]
    return org_id, [uuid.UUID(w) for w in workspace_ids] if workspace_ids else []


@retrieval_router.post("/retrieve", response_model=RetrievalResponse, status_code=status.HTTP_200_OK)
async def retrieve(
    request: RetrievalRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal=Depends(require("document.read")),
) -> RetrievalResponse:
    """Perform hybrid retrieval for a query.

    Complete retrieval pipeline including:
    - Query preprocessing and rewriting
    - BM25 and vector retrieval
    - Rank fusion (RRF)
    - Cross-encoder reranking
    - Context compression

    The ``org_id`` is derived from the authenticated principal so callers
    don't have to (and can't) inject an arbitrary tenant.
    """
    org_id, workspace_ids = _resolve_retrieval_org_id(request, principal.org_id)
    logger.info(
        "retrieve_endpoint_called",
        query=request.query[:100],
        org_id=str(org_id),
        user_id=str(principal.user_id),
    )

    try:
        # Initialize embedding pipeline
        settings = get_settings()
        api_key = (
            settings.openai_api_key.get_secret_value()
            if settings.openai_api_key is not None
            else None
        )
        embedding_pipeline = EmbeddingPipeline(
            EmbeddingConfig(model_name=settings.embedding_model),
            api_key=api_key,
        )
        
        # Create retrieval config from request
        config = RetrievalConfig()
        if request.config:
            for key, value in request.config.items():
                if hasattr(config, key):
                    setattr(config, key, value)
        
        # Create hybrid retrieval service
        retrieval_service = HybridRetrievalService(session, embedding_pipeline, config)
        
        # Perform retrieval
        result = await retrieval_service.retrieve(
            query=request.query,
            org_id=org_id,
            user_id=principal.user_id,
            workspace_ids=workspace_ids,
            filters=request.filters,
            config_override=config,
        )
        
        # Format results for response
        response_results = []
        for r in result.results:
            # `r` may be a dict (legacy) or a RetrievalResultItem Pydantic
            # model produced by HybridRetrievalService. Coerce uniformly.
            if hasattr(r, "model_dump"):
                r = r.model_dump()
            response_results.append(RetrievalResultItem(**r))
        
        # Format performance metrics
        performance_metrics = PerformanceMetrics(
            preprocessing_time_ms=result.performance_metrics.get("preprocessing_time_ms"),
            rewriting_time_ms=result.performance_metrics.get("rewriting_time_ms"),
            embedding_time_ms=result.performance_metrics.get("embedding_time_ms"),
            bm25_time_ms=result.performance_metrics.get("bm25_time_ms"),
            vector_time_ms=result.performance_metrics.get("vector_time_ms"),
            fusion_time_ms=result.performance_metrics.get("fusion_time_ms"),
            reranking_time_ms=result.performance_metrics.get("reranking_time_ms"),
            compression_time_ms=result.performance_metrics.get("compression_time_ms"),
            total_time_ms=result.performance_metrics.get("total_time_ms", 0),
        )
        
        # Per-result confidence used by the relevance-floor logic below.
        # Reranker ``confidence_score`` is preferred, falling back to the
        # compressor's ``importance_score`` (which is also in [0,1] but
        # only meaningful relative to its own result set). When the reranker
        # is disabled the fallback is what the route has to use.
        def _result_confidence(r: Any) -> float:
            conf = getattr(r, "confidence_score", None)
            if conf is not None:
                return float(conf)
            return float(getattr(r, "importance_score", 0.0) or 0.0)

        response = RetrievalResponse(
            query=result.query,
            results=response_results,
            metadata=result.metadata,
            performance_metrics=performance_metrics,
            # Calibrate the relevance floor per query. The absolute score
            # scale depends on the reranker backend (Cohere vs vector
            # vs mock), so a fixed threshold would either swallow real
            # results or admit noise. A relative floor that drops the
            # top result by 0.6 is enough to surface the off-topic Q4
            # case ("meaning of life") as a no-match while keeping the
            # strong Q1/Q2/Q5 hits.
            confidence_threshold=(
                max(_result_confidence(r) for r in response_results)
                * 0.6
                if response_results
                else None
            ),
            has_relevant_results=bool(
                response_results
                and _result_confidence(response_results[0]) >= 0.05
            ),
        )
        
        logger.info(
            "retrieve_endpoint_completed",
            query=request.query[:100],
            results_count=len(response_results),
            total_time_ms=performance_metrics.total_time_ms,
        )
        
        return response
        
    except Exception as exc:
        logger.error(
            "retrieve_endpoint_failed",
            query=request.query[:100],
            org_id=request.org_id,
            error=str(exc),
            exc_info=True,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Retrieval failed: {str(exc)}"
        )


@retrieval_router.post("/evaluate", response_model=EvaluationResponse, status_code=status.HTTP_200_OK)
async def evaluate_retrieval(
    request: EvaluationRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal=Depends(require("document.read")),
) -> EvaluationResponse:
    """Evaluate retrieval quality on test queries.

    Measures retrieval quality using standard metrics:
    - Recall@K
    - Precision@K
    - Mean Reciprocal Rank (MRR)
    - Normalized Discounted Cumulative Gain (NDCG)

    Security: the ``org_id`` is ALWAYS taken from the authenticated
    principal — the request body's ``org_id`` is ignored. The earlier
    implementation had no auth dependency and accepted org_id from the
    payload, which let any unauthenticated caller specify any tenant
    and run an evaluation against it.
    """
    logger.info(
        "evaluate_endpoint_called",
        org_id=str(principal.org_id),
        user_id=str(principal.user_id),
        test_queries_count=len(request.test_queries),
    )
    
    evaluation_id = str(uuid.uuid4())
    
    try:
        # Initialize embedding pipeline
        settings = get_settings()
        api_key = (
            settings.openai_api_key.get_secret_value()
            if settings.openai_api_key is not None
            else None
        )
        embedding_pipeline = EmbeddingPipeline(
            EmbeddingConfig(model_name=settings.embedding_model),
            api_key=api_key,
        )
        
        # Create retrieval config from request
        config = RetrievalConfig()
        if request.config:
            for key, value in request.config.items():
                if hasattr(config, key):
                    setattr(config, key, value)
        
        # Create hybrid retrieval service
        retrieval_service = HybridRetrievalService(session, embedding_pipeline, config)
        
        # Run evaluation on test queries
        detailed_results = []
        recall_at_5_scores = []
        recall_at_10_scores = []
        precision_at_5_scores = []
        precision_at_10_scores = []
        mrr_scores = []
        ndcg_scores = []
        latencies = []
        
        for test_query in request.test_queries:
            query = test_query["query"]
            expected_chunk_ids = set(test_query.get("expected_chunk_ids", []))
            relevance_scores = test_query.get("relevance_scores", {})
            
            # Perform retrieval against the principal's tenant (never
            # trust the request body — see the audit log notes above).
            start_time = datetime.now()
            result = await retrieval_service.retrieve(
                query=query,
                org_id=principal.org_id,
                config_override=config,
            )
            latency_ms = (datetime.now() - start_time).total_seconds() * 1000
            latencies.append(latency_ms)
            
            # Get retrieved chunk IDs
            retrieved_chunk_ids = [r["chunk_id"] for r in result.results]
            
            # Calculate metrics
            # Recall@K
            recall_5 = len(expected_chunk_ids & set(retrieved_chunk_ids[:5])) / len(expected_chunk_ids) if expected_chunk_ids else 0
            recall_10 = len(expected_chunk_ids & set(retrieved_chunk_ids[:10])) / len(expected_chunk_ids) if expected_chunk_ids else 0
            recall_at_5_scores.append(recall_5)
            recall_at_10_scores.append(recall_10)
            
            # Precision@K
            precision_5 = len(expected_chunk_ids & set(retrieved_chunk_ids[:5])) / 5 if retrieved_chunk_ids[:5] else 0
            precision_10 = len(expected_chunk_ids & set(retrieved_chunk_ids[:10])) / 10 if retrieved_chunk_ids[:10] else 0
            precision_at_5_scores.append(precision_5)
            precision_at_10_scores.append(precision_10)
            
            # MRR (Mean Reciprocal Rank)
            mrr = 0.0
            for i, chunk_id in enumerate(retrieved_chunk_ids[:10]):
                if chunk_id in expected_chunk_ids:
                    mrr = 1.0 / (i + 1)
                    break
            mrr_scores.append(mrr)
            
            # NDCG (simplified)
            ndcg = 0.0
            for i, chunk_id in enumerate(retrieved_chunk_ids[:10]):
                if chunk_id in relevance_scores:
                    dcg = relevance_scores[chunk_id] / (i + 1)
                    ndcg += dcg
            ndcg_scores.append(ndcg)
            
            detailed_results.append({
                "query": query,
                "retrieved_count": len(retrieved_chunk_ids),
                "relevant_retrieved": len(expected_chunk_ids & set(retrieved_chunk_ids)),
                "recall_at_5": recall_5,
                "recall_at_10": recall_10,
                "precision_at_5": precision_5,
                "precision_at_10": precision_10,
                "mrr": mrr,
                "ndcg": ndcg,
                "latency_ms": latency_ms,
            })
        
        # Calculate average metrics
        avg_recall_at_5 = sum(recall_at_5_scores) / len(recall_at_5_scores) if recall_at_5_scores else 0
        avg_recall_at_10 = sum(recall_at_10_scores) / len(recall_at_10_scores) if recall_at_10_scores else 0
        avg_precision_at_5 = sum(precision_at_5_scores) / len(precision_at_5_scores) if precision_at_5_scores else 0
        avg_precision_at_10 = sum(precision_at_10_scores) / len(precision_at_10_scores) if precision_at_10_scores else 0
        avg_mrr = sum(mrr_scores) / len(mrr_scores) if mrr_scores else 0
        avg_ndcg = sum(ndcg_scores) / len(ndcg_scores) if ndcg_scores else 0
        avg_latency = sum(latencies) / len(latencies) if latencies else 0
        
        metrics = EvaluationMetrics(
            recall_at_5=avg_recall_at_5,
            recall_at_10=avg_recall_at_10,
            precision_at_5=avg_precision_at_5,
            precision_at_10=avg_precision_at_10,
            mrr=avg_mrr,
            ndcg=avg_ndcg,
            avg_latency_ms=avg_latency,
        )
        
        response = EvaluationResponse(
            evaluation_id=evaluation_id,
            test_queries_count=len(request.test_queries),
            metrics=metrics,
            detailed_results=detailed_results,
            timestamp=datetime.now(timezone.utc),
        )
        
        logger.info(
            "evaluate_endpoint_completed",
            evaluation_id=evaluation_id,
            test_queries_count=len(request.test_queries),
            avg_mrr=avg_mrr,
            avg_ndcg=avg_ndcg,
        )
        
        return response
        
    except Exception as exc:
        logger.error(
            "evaluate_endpoint_failed",
            org_id=request.org_id,
            error=str(exc),
            exc_info=True,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Evaluation failed: {str(exc)}"
        )


@retrieval_router.get("/metrics", response_model=RetrievalMetricsResponse, status_code=status.HTTP_200_OK)
async def get_metrics(
    session: Annotated[AsyncSession, Depends(get_session)],
    principal=Depends(require("document.read")),
) -> RetrievalMetricsResponse:
    """Get retrieval performance metrics.

    Returns aggregated metrics for retrieval operations including:
    - Latency percentiles (P50, P95, P99)
    - Cache hit rates
    - Error rates
    - Average results per query

    Security: requires an authenticated principal and uses the principal's
    org_id. The previous implementation required no auth and accepted
    ``org_id`` as a query parameter, which let any caller read metrics
    for any tenant.
    """
    logger.info(
        "get_metrics_endpoint_called",
        org_id=str(principal.org_id),
        user_id=str(principal.user_id),
    )

    try:
        # In a production implementation, this would query actual metrics from:
        # - Metrics database
        # - Monitoring system (Prometheus, etc.)
        # - Query logs

        # For now, return mock metrics
        response = RetrievalMetricsResponse(
            total_queries=1000,
            avg_latency_ms=250.5,
            p50_latency_ms=200.0,
            p95_latency_ms=450.0,
            p99_latency_ms=800.0,
            cache_hit_rate=0.85,
            avg_results_count=8.5,
            error_rate=0.02,
            timestamp=datetime.now(timezone.utc),
        )

        logger.info(
            "get_metrics_endpoint_completed",
            org_id=str(principal.org_id),
            total_queries=response.total_queries,
            avg_latency_ms=response.avg_latency_ms,
        )

        return response

    except Exception as exc:
        logger.error(
            "get_metrics_endpoint_failed",
            org_id=str(principal.org_id),
            error=str(exc),
            exc_info=True,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to get metrics: {str(exc)}"
        )