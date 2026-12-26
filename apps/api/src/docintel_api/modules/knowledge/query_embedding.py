"""Query embedding generation for retrieval.

Sprint 5: Generate query embeddings for vector similarity search.
"""

from __future__ import annotations

from typing import Any, Optional
from dataclasses import dataclass
from datetime import datetime
import asyncio

from docintel_api.kernel.log import get_logger
from docintel_api.modules.knowledge.embeddings import EmbeddingPipeline

logger = get_logger(__name__)


@dataclass
class QueryEmbeddingResult:
    """Result of query embedding generation."""
    
    query: str
    embedding_vector: list[float]
    model_name: str
    dimension: int
    generation_time_ms: float
    cached: bool
    cost_usd: Optional[float]


class QueryEmbeddingGenerator:
    """Generates embeddings for queries.
    
    Uses the same embedding model as document chunks to ensure
    compatible vector spaces for similarity search.
    """
    
    def __init__(
        self,
        embedding_pipeline: EmbeddingPipeline,
        config: Optional[dict[str, Any]] = None,
    ):
        """Initialize query embedding generator.
        
        Args:
            embedding_pipeline: Pipeline for generating embeddings
            config: Configuration options
        """
        self.embedding_pipeline = embedding_pipeline
        self.config = config or {}
        self.logger = get_logger(__name__)
        
        # Configuration
        self.model_name = self.config.get("model_name", "text-embedding-3-small")
        self.enable_cache = self.config.get("enable_cache", True)
        self.cache_ttl_seconds = self.config.get("cache_ttl_seconds", 3600)
        
    async def generate_query_embedding(
        self,
        query: str,
        use_cache: bool = True,
    ) -> QueryEmbeddingResult:
        """Generate embedding for a query.
        
        Args:
            query: Query text to embed
            use_cache: Whether to use cached embeddings
            
        Returns:
            QueryEmbeddingResult with embedding vector and metadata
        """
        start_time = datetime.now()
        
        self.logger.info("query_embedding_generation_started", query=query[:100])
        
        # Check cache if enabled
        cached = False
        if use_cache and self.enable_cache:
            # In production, implement proper caching
            # For now, we'll generate fresh embeddings
            pass
        
        # Generate embedding using the embedding pipeline
        try:
            embedding_result = await self.embedding_pipeline.generate_embedding(
                text=query,
                # Asymmetric retrieval models (NVIDIA embedqa) produce a
                # different vector for a query than for the same text as a
                # passage. Embedding a query in "passage" space measurably
                # degrades similarity against the indexed chunks.
                input_type="query",
            )
            
            generation_time = (datetime.now() - start_time).total_seconds() * 1000
            
            result = QueryEmbeddingResult(
                query=query,
                embedding_vector=embedding_result.vector,
                model_name=embedding_result.model_name,
                dimension=embedding_result.vector_dimension,
                generation_time_ms=generation_time,
                cached=embedding_result.cached,
                cost_usd=embedding_result.embedding_cost_usd,
            )
            
            self.logger.info(
                "query_embedding_generation_completed",
                query=query[:100],
                dimension=result.dimension,
                generation_time_ms=generation_time,
                cached=cached,
            )
            
            return result
            
        except Exception as exc:
            self.logger.error(
                "query_embedding_generation_failed",
                query=query[:100],
                error=str(exc),
                exc_info=True,
            )
            raise
    
    async def generate_batch_embeddings(
        self,
        queries: list[str],
        use_cache: bool = True,
    ) -> list[QueryEmbeddingResult]:
        """Generate embeddings for multiple queries in batch.
        
        Args:
            queries: List of query texts to embed
            use_cache: Whether to use cached embeddings
            
        Returns:
            List of QueryEmbeddingResult objects
        """
        self.logger.info("batch_query_embedding_started", query_count=len(queries))
        
        # Generate embeddings in parallel
        tasks = [
            self.generate_query_embedding(query, use_cache)
            for query in queries
        ]
        
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        # Filter out exceptions
        successful_results = []
        for i, result in enumerate(results):
            if isinstance(result, Exception):
                self.logger.error(
                    "batch_query_embedding_failed",
                    query=queries[i][:100],
                    error=str(result),
                )
            else:
                successful_results.append(result)
        
        self.logger.info(
            "batch_query_embedding_completed",
            total_queries=len(queries),
            successful=len(successful_results),
            failed=len(queries) - len(successful_results),
        )
        
        return successful_results