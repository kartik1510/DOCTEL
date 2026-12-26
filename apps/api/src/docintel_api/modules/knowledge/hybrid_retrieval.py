"""Hybrid retrieval service.

Sprint 5: Complete hybrid retrieval pipeline with query processing,
search, fusion, reranking, and compression.
"""

from __future__ import annotations

from typing import Any, Optional
from dataclasses import dataclass
from datetime import datetime
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.kernel.log import get_logger
from docintel_api.modules.knowledge.query_preprocessing import (
    QueryPreprocessor,
    QueryPreprocessingResult,
)
from docintel_api.modules.knowledge.query_embedding import (
    QueryEmbeddingGenerator,
    QueryEmbeddingResult,
)
from docintel_api.modules.knowledge.query_rewriting import (
    QueryRewriter,
    QueryRewriteResult,
)
from docintel_api.modules.knowledge.permission_retrieval import (
    PermissionAwareRetrieval,
    RetrievalPermissions,
    PermissionLevel,
)
from docintel_api.modules.knowledge.search import (
    BM25IndexService,
    VectorIndexService,
)
from docintel_api.modules.knowledge.rrf import (
    ReciprocalRankFusion,
    FusedResult,
)
from docintel_api.modules.knowledge.cross_encoder import (
    CrossEncoderReranker,
    RerankingResult,
)
from docintel_api.modules.knowledge.context_compression import (
    ContextCompressor,
    CompressedResult,
)
from docintel_api.modules.knowledge.embeddings import EmbeddingPipeline

logger = get_logger(__name__)


@dataclass
class RetrievalConfig:
    """Configuration for retrieval operations."""
    
    enable_query_preprocessing: bool = True
    enable_query_rewriting: bool = True
    enable_bm25_search: bool = True
    enable_vector_search: bool = True
    enable_rrf_fusion: bool = True
    enable_cross_encoder: bool = True
    enable_context_compression: bool = True
    top_k: int = 10
    rerank_top_k: int = 50
    max_tokens: int = 4000
    
    # Weights and thresholds
    bm25_weight: float = 0.4
    vector_weight: float = 0.4
    min_score_threshold: float = 0.1
    
    # RRF parameters
    rrf_k_constant: int = 60
    
    # Permission settings
    permission_level: PermissionLevel = PermissionLevel.FULL


@dataclass
class RetrievalResult:
    """Final retrieval result."""
    
    query: str
    results: list[dict[str, Any]]
    metadata: dict[str, Any]
    performance_metrics: dict[str, Any]
    
    # Pipeline information
    preprocessing_result: Optional[QueryPreprocessingResult]
    rewrite_result: Optional[QueryRewriteResult]
    embedding_result: Optional[QueryEmbeddingResult]
    
    # Search results
    bm25_results: list[dict[str, Any]]
    vector_results: list[dict[str, Any]]
    fused_results: list[FusedResult]
    reranked_results: list[RerankingResult]
    compressed_results: list[CompressedResult]


class HybridRetrievalService:
    """Complete hybrid retrieval pipeline.
    
    Orchestrates the full retrieval pipeline:
    1. Query preprocessing
    2. Query rewriting
    3. Query embedding
    4. Permission validation
    5. BM25 retrieval
    6. Vector retrieval
    7. RRF fusion
    8. Cross-encoder reranking
    9. Context compression
    10. Result assembly
    """
    
    def __init__(
        self,
        session: AsyncSession,
        embedding_pipeline: EmbeddingPipeline,
        config: Optional[RetrievalConfig] = None,
    ):
        """Initialize hybrid retrieval service.
        
        Args:
            session: Database session
            embedding_pipeline: Pipeline for generating embeddings
            config: Retrieval configuration
        """
        self.session = session
        self.embedding_pipeline = embedding_pipeline
        self.config = config or RetrievalConfig()
        self.logger = get_logger(__name__)
        
        # Initialize components
        self.query_preprocessor = QueryPreprocessor()
        self.query_rewriter = QueryRewriter()
        self.query_embedding_generator = QueryEmbeddingGenerator(embedding_pipeline)
        self.permission_retrieval = PermissionAwareRetrieval(session)
        self.bm25_service = BM25IndexService(session)
        self.vector_service = VectorIndexService(session)
        self.rrf = ReciprocalRankFusion({"k_constant": self.config.rrf_k_constant})
        self.cross_encoder = CrossEncoderReranker({"top_k_rerank": self.config.rerank_top_k})
        self.context_compressor = ContextCompressor({"max_tokens": self.config.max_tokens})

    @staticmethod
    def _fused_to_dict(fused: FusedResult) -> dict[str, Any]:
        """Convert an ``FusedResult`` dataclass into the plain dict shape
        that downstream stages (cross-encoder reranker, context
        compressor) expect.

        The reranker does ``result['content']`` etc.; dataclasses raise
        ``TypeError: 'FusedResult' object is not subscriptable`` if we
        pass them through unchanged. ``vars(...)`` already returns a
        shallow copy of the dataclass fields, which is exactly the shape
        the reranker needs.
        """
        return vars(fused)
    
    async def retrieve(
        self,
        query: str,
        org_id: str,
        user_id: Optional[str] = None,
        workspace_ids: Optional[list[str]] = None,
        filters: Optional[dict[str, Any]] = None,
        config_override: Optional[RetrievalConfig] = None,
    ) -> RetrievalResult:
        """Perform hybrid retrieval.
        
        Args:
            query: Search query
            org_id: Organization ID
            user_id: User ID for permissions
            workspace_ids: Accessible workspace IDs
            filters: Additional filters
            config_override: Override default configuration
            
        Returns:
            Complete retrieval result with all pipeline stages
        """
        start_time = datetime.now()
        
        # Use override config if provided
        config = config_override or self.config
        
        self.logger.info(
            "hybrid_retrieval_started",
            query=query[:100],
            org_id=org_id,
            user_id=user_id,
            config=config,
        )
        
        # Initialize result tracking
        preprocessing_result = None
        rewrite_result = None
        embedding_result = None
        bm25_results = []
        vector_results = []
        fused_results = []
        reranked_results = []
        compressed_results = []
        
        performance_metrics = {}
        
        try:
            # Step 1: Query preprocessing
            if config.enable_query_preprocessing:
                preprocessing_start = datetime.now()
                preprocessing_result = await self.query_preprocessor.preprocess_query(
                    query,
                    user_id,
                )
                performance_metrics["preprocessing_time_ms"] = (
                    datetime.now() - preprocessing_start
                ).total_seconds() * 1000
                processed_query = preprocessing_result.normalized_query
            else:
                processed_query = query
            
            # Step 2: Query rewriting
            if config.enable_query_rewriting:
                rewrite_start = datetime.now()
                rewrite_result = await self.query_rewriter.rewrite_query(processed_query)
                performance_metrics["rewriting_time_ms"] = (
                    datetime.now() - rewrite_start
                ).total_seconds() * 1000
                # Use primary rewritten query for search
                search_query = rewrite_result.rewritten_queries[0] if rewrite_result.rewritten_queries else processed_query
            else:
                search_query = processed_query
            
            # Step 3: Query embedding
            if config.enable_vector_search:
                embedding_start = datetime.now()
                embedding_result = await self.query_embedding_generator.generate_query_embedding(
                    search_query
                )
                performance_metrics["embedding_time_ms"] = (
                    datetime.now() - embedding_start
                ).total_seconds() * 1000
            else:
                embedding_result = None
            
            # Step 4: Permission validation
            permissions = await self.permission_retrieval.create_permissions(
                org_id=org_id,
                user_id=user_id,
                workspace_ids=workspace_ids,
                permission_level=config.permission_level,
                document_filters=filters,
            )
            
            # Build permission filters
            permission_filters = self.permission_retrieval.build_permission_filters(
                permissions
            )
            
            # Step 5: BM25 retrieval
            if config.enable_bm25_search:
                bm25_start = datetime.now()
                bm25_results = await self.bm25_service.search(
                    query=search_query,
                    org_id=org_id,
                    max_results=config.top_k * 2,  # Get more for fusion
                    filters=filters,
                    permission_filters=permission_filters,
                )
                performance_metrics["bm25_time_ms"] = (
                    datetime.now() - bm25_start
                ).total_seconds() * 1000
            
            # Step 6: Vector retrieval
            if config.enable_vector_search and embedding_result:
                vector_start = datetime.now()
                vector_results = await self.vector_service.search(
                    query_vector=embedding_result.embedding_vector,
                    org_id=org_id,
                    max_results=config.top_k * 2,  # Get more for fusion
                    filters=filters,
                    permission_filters=permission_filters,
                )
                performance_metrics["vector_time_ms"] = (
                    datetime.now() - vector_start
                ).total_seconds() * 1000
            
            # Step 7: RRF fusion
            #
            # The RRF helper returns ``FusedResult`` dataclasses (see
            # ``modules.knowledge.rrf.FusedResult``). The cross-encoder
            # reranker expects plain ``dict`` results — it does
            # ``result['content']`` / ``result['chunk_id']`` etc. Without
            # this conversion the reranker raises ``TypeError: 'FusedResult'
            # object is not subscriptable``. Normalise every branch to
            # dicts before they reach the reranker / compression stages so
            # downstream code can rely on a single shape.
            # Always run RRF — even when only one side has hits. The
            # previous code skipped fusion entirely if either side was
            # empty, leaving ``fusion_time_ms`` null and producing
            # "vector-only" or "BM25-only" runs that masqueraded as
            # hybrid. With a single list, RRF ranks the items by their
            # single-source score and the cross-encoder downstream still
            # sees a fused_score. Result: a query that only matches BM25
            # or only matches vector still gets the proper hybrid
            # semantic rerank on top of it.
            if config.enable_rrf_fusion and (bm25_results or vector_results):
                rrf_start = datetime.now()
                rrf_raw = self.rrf.fuse_results(
                    bm25_results or [],
                    vector_results or [],
                )
                fused_results = [self._fused_to_dict(r) for r in rrf_raw]
                performance_metrics["fusion_time_ms"] = (
                    datetime.now() - rrf_start
                ).total_seconds() * 1000

            # Step 8: Cross-encoder reranking
            if config.enable_cross_encoder and fused_results:
                rerank_start = datetime.now()
                reranked_results = await self.cross_encoder.rerank(
                    query=search_query,
                    results=fused_results,
                    top_k=config.top_k,
                )
                performance_metrics["reranking_time_ms"] = (
                    datetime.now() - rerank_start
                ).total_seconds() * 1000
                final_results = [
                    {
                        # Surface the reranker's signals so the chat
                        # normaliser and the search page can show a real
                        # confidence. ``vars(r)`` would also leak
                        # private dataclass fields; be explicit.
                        "chunk_id": r.chunk_id,
                        "document_id": r.document_id,
                        "content": r.content,
                        "chunk_type": r.chunk_type,
                        "page_number": r.page_number,
                        "section": r.section,
                        "heading_path": r.heading_path,
                        "reranked_score": r.reranked_score,
                        "confidence_score": r.confidence,
                        "original_score": r.original_score,
                        "metadata": r.metadata,
                    }
                    for r in reranked_results
                ]
            else:
                final_results = fused_results[:config.top_k]
            
            # Step 9: Context compression
            if config.enable_context_compression and final_results:
                compress_start = datetime.now()
                compressed_results = self.context_compressor.compress(
                    final_results,
                    query=search_query,
                )
                performance_metrics["compression_time_ms"] = (
                    datetime.now() - compress_start
                ).total_seconds() * 1000
                final_results = [
                    {
                        "chunk_id": r.chunk_id,
                        "document_id": r.document_id,
                        "content": r.compressed_content,
                        "original_content": r.content,
                        "chunk_type": r.chunk_type,
                        "section": r.section,
                        "heading_path": r.heading_path,
                        "page_number": r.page_number,
                        "importance_score": r.importance_score,
                        # The reranker's confidence is the cross-query
                        # comparable signal the search route uses to
                        # decide "is this a real match". Preserve it
                        # through compression so the /v1/search/retrieve
                        # has_relevant_results floor reflects it (instead
                        # of always-defaulting to 0.0).
                        "confidence_score": r.importance_score,
                        "tokens_saved": r.tokens_saved,
                        "metadata": r.metadata,
                    }
                    for r in compressed_results
                ]
            
            # Calculate total time
            total_time = (datetime.now() - start_time).total_seconds() * 1000
            performance_metrics["total_time_ms"] = total_time
            
            # Create final result
            result = RetrievalResult(
                query=query,
                results=final_results,
                metadata={
                    "org_id": org_id,
                    "user_id": user_id,
                    "workspace_ids": workspace_ids,
                    "filters": filters,
                    "config_used": config.__dict__,
                },
                performance_metrics=performance_metrics,
                preprocessing_result=preprocessing_result,
                rewrite_result=rewrite_result,
                embedding_result=embedding_result,
                bm25_results=bm25_results,
                vector_results=vector_results,
                fused_results=fused_results,
                reranked_results=reranked_results,
                compressed_results=compressed_results,
            )
            
            self.logger.info(
                "hybrid_retrieval_completed",
                query=query[:100],
                results_count=len(final_results),
                total_time_ms=total_time,
                pipeline_stages=list(performance_metrics.keys()),
            )
            
            return result
            
        except Exception as exc:
            self.logger.error(
                "hybrid_retrieval_failed",
                query=query[:100],
                org_id=org_id,
                error=str(exc),
                exc_info=True,
            )
            raise