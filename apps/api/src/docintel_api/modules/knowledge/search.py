"""Search Index Services - BM25, vector, and metadata indexing.

Sprint 4: Implements PostgreSQL full-text search, vector similarity,
metadata filtering, and hybrid search preparation.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Optional
from dataclasses import dataclass
import asyncio

from sqlalchemy import select, func, and_, or_
from sqlalchemy.ext.asyncio import AsyncSession
from pgvector.sqlalchemy import Vector

from docintel_api.kernel.log import get_logger
from docintel_api.modules.knowledge.models import (
    DocumentChunk,
    Embedding,
    SearchIndex,
    IndexMetric,
)

logger = get_logger(__name__)


@dataclass
class SearchResult:
    """Unified search result with scores from multiple sources."""

    chunk_id: str
    document_id: str
    content: str
    chunk_type: str
    page_number: Optional[int]
    section: Optional[str]
    heading_path: list[str]
    bm25_score: Optional[float]
    vector_score: Optional[float]
    metadata_score: Optional[float]
    combined_score: float
    metadata: dict[str, Any]


@dataclass
class SearchConfig:
    """Configuration for search operations."""

    bm25_weight: float = 0.4
    vector_weight: float = 0.4
    metadata_weight: float = 0.2
    min_score_threshold: float = 0.1
    max_results: int = 10
    enable_hybrid: bool = True


class BM25IndexService:
    """BM25 full-text search using PostgreSQL tsvector.
    
    Enhanced for Sprint 5 with improved ranking, filtering,
    and performance optimization for hybrid retrieval.
    """

    def __init__(self, session: AsyncSession, config: Optional[dict[str, Any]] = None):
        self.session = session
        self.config = config or {}
        self.logger = get_logger(__name__)
        
        # Configuration
        self.default_language = self.config.get("default_language", "english")
        self.enable_phrase_search = self.config.get("enable_phrase_search", True)
        self.enable_fuzzy_search = self.config.get("enable_fuzzy_search", True)
        self.ranking_algorithm = self.config.get("ranking_algorithm", "bm25")

    async def index_chunk(self, chunk: DocumentChunk) -> None:
        """Index a chunk for BM25 search.

        Args:
            chunk: Document chunk to index
        """
        try:
            # The search_vector is automatically populated by database trigger
            # This method ensures the chunk is properly indexed
            self.logger.debug(
                "bm25_indexing_chunk",
                chunk_id=str(chunk.id),
                content_length=len(chunk.content),
            )

        except Exception as exc:
            self.logger.error(
                "bm25_indexing_failed",
                chunk_id=str(chunk.id),
                error=str(exc),
                exc_info=True,
            )
            raise

    async def search(
        self,
        query: str,
        org_id: str,
        max_results: int = 10,
        filters: Optional[dict[str, Any]] = None,
        permission_filters: Optional[list[Any]] = None,
    ) -> list[dict[str, Any]]:
        """Perform BM25 full-text search with enhanced ranking.

        Args:
            query: Search query
            org_id: Organization ID for tenant isolation
            max_results: Maximum number of results
            filters: Optional filters (chunk_type, page_number, etc.)
            permission_filters: Additional permission-based filters

        Returns:
            List of search results with BM25 scores
        """
        try:
            self.logger.info(
                "bm25_search_started",
                query_length=len(query),
                org_id=org_id,
                max_results=max_results,
                has_filters=filters is not None,
                has_permission_filters=permission_filters is not None,
            )

            # Build tsquery from query text with language
            tsquery = func.plainto_tsquery(self.default_language, query)

            # Build base query with enhanced ranking
            query_builder = (
                select(
                    DocumentChunk,
                    func.ts_rank_cd(
                        DocumentChunk.search_vector,
                        tsquery,
                        32  # normalization flags: divide by document length + unique terms
                    ).label('rank')
                )
                .where(DocumentChunk.org_id == org_id)
                .where(DocumentChunk.search_vector.op('@@')(tsquery))
            )

            # Apply permission filters if provided
            if permission_filters:
                for perm_filter in permission_filters:
                    query_builder = query_builder.where(perm_filter)

            # Apply metadata filters if provided
            if filters:
                if 'chunk_type' in filters:
                    query_builder = query_builder.where(
                        DocumentChunk.chunk_type == filters['chunk_type']
                    )
                if 'page_number' in filters:
                    query_builder = query_builder.where(
                        DocumentChunk.page_number == filters['page_number']
                    )
                if 'section' in filters:
                    query_builder = query_builder.where(
                        DocumentChunk.section == filters['section']
                    )
                if 'document_id' in filters:
                    query_builder = query_builder.where(
                        DocumentChunk.document_id == filters['document_id']
                    )

            # Order by rank and limit results
            query_builder = query_builder.order_by(
                func.ts_rank_cd(
                    DocumentChunk.search_vector,
                    tsquery,
                    32
                ).desc()
            ).limit(max_results)

            # Execute query
            result = await self.session.execute(query_builder)
            chunks_with_ranks = result.all()

            # Format results with enhanced metadata
            results = []
            for chunk, rank in chunks_with_ranks:
                results.append({
                    'chunk_id': str(chunk.id),
                    'document_id': str(chunk.document_id),
                    'content': chunk.content,
                    'chunk_type': chunk.chunk_type,
                    'page_number': chunk.page_number,
                    'section': chunk.section,
                    'heading_path': chunk.heading_path or [],
                    'bm25_score': float(rank),
                    'chunk_order': chunk.chunk_order,
                    'token_count': chunk.token_count,
                    'metadata': chunk.chunk_metadata,
                })

            self.logger.info(
                "bm25_search_completed",
                results_count=len(results),
                avg_score=sum(r['bm25_score'] for r in results) / len(results) if results else 0,
            )

            return results

        except Exception as exc:
            self.logger.error(
                "bm25_search_failed",
                query=query[:100],
                org_id=org_id,
                error=str(exc),
                exc_info=True,
            )
            raise


class VectorIndexService:
    """Vector similarity search using pgvector.
    
    Enhanced for Sprint 5 with better similarity calculation,
    filtering, and performance optimization.
    """

    def __init__(self, session: AsyncSession, config: Optional[dict[str, Any]] = None):
        self.session = session
        self.config = config or {}
        self.logger = get_logger(__name__)
        
        # Configuration
        self.similarity_metric = self.config.get("similarity_metric", "cosine")
        self.min_similarity_threshold = self.config.get("min_similarity_threshold", 0.1)
        self.enable_hybrid_search = self.config.get("enable_hybrid_search", True)

    async def index_embedding(self, embedding: Embedding) -> None:
        """Index an embedding for vector search.

        Args:
            embedding: Embedding to index
        """
        try:
            # pgvector automatically indexes the vector column
            self.logger.debug(
                "vector_indexing_embedding",
                embedding_id=str(embedding.id),
                vector_dimension=embedding.vector_dimension,
            )

        except Exception as exc:
            self.logger.error(
                "vector_indexing_failed",
                embedding_id=str(embedding.id),
                error=str(exc),
                exc_info=True,
            )
            raise

    async def search(
        self,
        query_vector: list[float],
        org_id: str,
        max_results: int = 10,
        filters: Optional[dict[str, Any]] = None,
        permission_filters: Optional[list[Any]] = None,
    ) -> list[dict[str, Any]]:
        """Perform vector similarity search with enhanced filtering.

        Args:
            query_vector: Query vector for similarity search
            org_id: Organization ID for tenant isolation
            max_results: Maximum number of results
            filters: Optional filters (chunk_type, model_name, etc.)
            permission_filters: Additional permission-based filters

        Returns:
            List of search results with similarity scores
        """
        try:
            self.logger.info(
                "vector_search_started",
                vector_dimension=len(query_vector),
                org_id=org_id,
                max_results=max_results,
                similarity_metric=self.similarity_metric,
                has_filters=filters is not None,
                has_permission_filters=permission_filters is not None,
            )

            # Build vector similarity query using configured metric.
            # Use the column-level ``pgvector`` operator (``cosine_distance``,
            # ``l2_distance``, ``inner_product``) so the value is bound with
            # the proper Vector type — passing a Python list to
            # ``func.cosine_distance`` casts the parameter as VARCHAR, which
            # asyncpg rejects with ``expected str, got list``.
            if self.similarity_metric == "cosine":
                distance_expr = Embedding.embedding_vector.cosine_distance(query_vector)
            elif self.similarity_metric == "l2":
                distance_expr = Embedding.embedding_vector.l2_distance(query_vector)
            elif self.similarity_metric == "inner_product":
                distance_expr = Embedding.embedding_vector.max_inner_product(query_vector) * -1
            else:
                distance_expr = Embedding.embedding_vector.cosine_distance(query_vector)
            distance_func = distance_expr.label("distance")

            query_builder = (
                select(
                    DocumentChunk,
                    Embedding,
                    distance_func
                )
                .join(Embedding, Embedding.chunk_id == DocumentChunk.id)
                .where(DocumentChunk.org_id == org_id)
                .where(Embedding.status == 'active')
                .where(Embedding.is_normalized == True)
            )

            # Apply permission filters if provided
            if permission_filters:
                for perm_filter in permission_filters:
                    query_builder = query_builder.where(perm_filter)

            # Apply metadata filters if provided
            if filters:
                if 'chunk_type' in filters:
                    query_builder = query_builder.where(
                        DocumentChunk.chunk_type == filters['chunk_type']
                    )
                if 'model_name' in filters:
                    query_builder = query_builder.where(
                        Embedding.model_name == filters['model_name']
                    )
                if 'section' in filters:
                    query_builder = query_builder.where(
                        DocumentChunk.section == filters['section']
                    )
                if 'document_id' in filters:
                    query_builder = query_builder.where(
                        DocumentChunk.document_id == filters['document_id']
                    )

            # Order by distance (lower is better) and limit results
            query_builder = query_builder.order_by(
                distance_func.asc()
            ).limit(max_results * 2)  # Get more results for filtering

            # Execute query
            result = await self.session.execute(query_builder)
            chunks_with_distances = result.all()

            # Format results and apply similarity threshold
            results = []
            for chunk, embedding, distance in chunks_with_distances:
                similarity_score = float(1 - distance)
                
                # Apply minimum similarity threshold
                if similarity_score >= self.min_similarity_threshold:
                    results.append({
                        'chunk_id': str(chunk.id),
                        'document_id': str(chunk.document_id),
                        'content': chunk.content,
                        'chunk_type': chunk.chunk_type,
                        'page_number': chunk.page_number,
                        'section': chunk.section,
                        'heading_path': chunk.heading_path or [],
                        'vector_score': similarity_score,
                        'chunk_order': chunk.chunk_order,
                        'token_count': chunk.token_count,
                        'model_name': embedding.model_name,
                        'metadata': chunk.chunk_metadata,
                    })

            # Limit results after filtering
            results = results[:max_results]

            self.logger.info(
                "vector_search_completed",
                results_count=len(results),
                avg_score=sum(r['vector_score'] for r in results) / len(results) if results else 0,
                threshold_applied=len(results) < len(chunks_with_distances),
            )

            return results

        except Exception as exc:
            self.logger.error(
                "vector_search_failed",
                org_id=org_id,
                vector_dimension=len(query_vector),
                error=str(exc),
                exc_info=True,
            )
            raise


class MetadataFilterService:
    """Metadata-based filtering and search."""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.logger = get_logger(__name__)

    async def filter_by_metadata(
        self,
        metadata_filters: dict[str, Any],
        org_id: str,
        max_results: int = 100,
    ) -> list[dict[str, Any]]:
        """Filter chunks by metadata fields.

        Args:
            metadata_filters: Dictionary of metadata filters
            org_id: Organization ID for tenant isolation
            max_results: Maximum number of results

        Returns:
            List of chunks matching metadata filters
        """
        try:
            self.logger.info(
                "metadata_filter_started",
                filters_count=len(metadata_filters),
                org_id=org_id,
                max_results=max_results,
            )

            # Build metadata filter query using JSONB operators
            query_builder = select(DocumentChunk).where(DocumentChunk.org_id == org_id)

            for key, value in metadata_filters.items():
                # ``chunk_metadata`` is JSONB so values are stored as text;
                # coerce every value to its string form to keep the bound
                # parameter compatible with the ``->>``/``astext`` operator.
                query_builder = query_builder.where(
                    DocumentChunk.chunk_metadata[key].astext == str(value)
                )

            # Limit results
            query_builder = query_builder.limit(max_results)

            # Execute query
            result = await self.session.execute(query_builder)
            chunks = result.scalars().all()

            # Format results
            results = []
            for chunk in chunks:
                results.append({
                    'chunk_id': str(chunk.id),
                    'document_id': str(chunk.document_id),
                    'content': chunk.content,
                    'chunk_type': chunk.chunk_type,
                    'page_number': chunk.page_number,
                    'section': chunk.section,
                    'heading_path': chunk.heading_path or [],
                    'metadata': chunk.chunk_metadata,
                })

            self.logger.info(
                "metadata_filter_completed",
                results_count=len(results),
            )

            return results

        except Exception as exc:
            self.logger.error(
                "metadata_filter_failed",
                error=str(exc),
                exc_info=True,
            )
            raise

    async def calculate_metadata_score(
        self,
        chunk: DocumentChunk,
        preferred_metadata: dict[str, Any],
    ) -> float:
        """Calculate relevance score based on metadata matching.

        Args:
            chunk: Document chunk
            preferred_metadata: Preferred metadata values

        Returns:
            Metadata relevance score (0.0 to 1.0)
        """
        try:
            score = 0.0
            total_matches = len(preferred_metadata)

            if total_matches == 0:
                return 0.0

            for key, preferred_value in preferred_metadata.items():
                chunk_value = chunk.chunk_metadata.get(key)

                if chunk_value == preferred_value:
                    score += 1.0
                elif chunk_value and preferred_value in str(chunk_value):
                    score += 0.5

            return score / total_matches

        except Exception as exc:
            self.logger.warning(
                "metadata_score_calculation_failed",
                chunk_id=str(chunk.id),
                error=str(exc),
            )
            return 0.0


class HybridSearchService:
    """Hybrid search combining BM25, vector, and metadata scores."""

    def __init__(self, session: AsyncSession, config: Optional[SearchConfig] = None):
        self.session = session
        self.config = config or SearchConfig()
        self.logger = get_logger(__name__)
        self.bm25_service = BM25IndexService(session)
        self.vector_service = VectorIndexService(session)
        self.metadata_service = MetadataFilterService(session)

    async def search(
        self,
        query: str,
        query_vector: Optional[list[float]] = None,
        org_id: str = "",
        max_results: int = 10,
        filters: Optional[dict[str, Any]] = None,
    ) -> list[SearchResult]:
        """Perform hybrid search combining multiple scoring methods.

        Args:
            query: Text query for BM25 search
            query_vector: Vector for similarity search
            org_id: Organization ID for tenant isolation
            max_results: Maximum number of results
            filters: Optional filters

        Returns:
            List of unified search results with combined scores
        """
        try:
            self.logger.info(
                "hybrid_search_started",
                query_length=len(query),
                has_vector=query_vector is not None,
                org_id=org_id,
                max_results=max_results,
            )

            # Perform parallel searches
            tasks = [self.bm25_service.search(query, org_id, max_results * 2, filters)]

            if query_vector and self.config.enable_hybrid:
                tasks.append(self.vector_service.search(query_vector, org_id, max_results * 2, filters))

            results = await asyncio.gather(*tasks, return_exceptions=True)

            # Collect and deduplicate results
            chunk_scores: dict[str, dict[str, Any]] = {}

            # Process BM25 results
            bm25_results = results[0] if not isinstance(results[0], Exception) else []
            for result in bm25_results:
                chunk_id = result['chunk_id']
                if chunk_id not in chunk_scores:
                    chunk_scores[chunk_id] = {
                        'chunk_data': result,
                        'bm25_score': result.get('bm25_score', 0.0),
                        'vector_score': 0.0,
                        'metadata_score': 0.0,
                    }
                else:
                    chunk_scores[chunk_id]['bm25_score'] = result.get('bm25_score', 0.0)

            # Process vector results if available
            if len(results) > 1 and not isinstance(results[1], Exception):
                vector_results = results[1]
                for result in vector_results:
                    chunk_id = result['chunk_id']
                    if chunk_id not in chunk_scores:
                        chunk_scores[chunk_id] = {
                            'chunk_data': result,
                            'bm25_score': 0.0,
                            'vector_score': result.get('vector_score', 0.0),
                            'metadata_score': 0.0,
                        }
                    else:
                        chunk_scores[chunk_id]['vector_score'] = result.get('vector_score', 0.0)

            # Calculate metadata scores and combined scores
            final_results = []
            for chunk_id, scores in chunk_scores.items():
                chunk_data = scores['chunk_data']

                # Calculate combined score using weighted average
                combined_score = (
                    (scores['bm25_score'] * self.config.bm25_weight) +
                    (scores['vector_score'] * self.config.vector_weight) +
                    (scores['metadata_score'] * self.config.metadata_weight)
                )

                # Only include results above threshold
                if combined_score >= self.config.min_score_threshold:
                    final_results.append(SearchResult(
                        chunk_id=chunk_id,
                        document_id=chunk_data['document_id'],
                        content=chunk_data['content'],
                        chunk_type=chunk_data['chunk_type'],
                        page_number=chunk_data.get('page_number'),
                        section=chunk_data.get('section'),
                        heading_path=chunk_data.get('heading_path', []),
                        bm25_score=scores['bm25_score'] if scores['bm25_score'] > 0 else None,
                        vector_score=scores['vector_score'] if scores['vector_score'] > 0 else None,
                        metadata_score=scores['metadata_score'] if scores['metadata_score'] > 0 else None,
                        combined_score=combined_score,
                        metadata=chunk_data.get('metadata', {}),
                    ))

            # Sort by combined score and limit results
            final_results.sort(key=lambda x: x.combined_score, reverse=True)
            final_results = final_results[:max_results]

            self.logger.info(
                "hybrid_search_completed",
                results_count=len(final_results),
            )

            return final_results

        except Exception as exc:
            self.logger.error(
                "hybrid_search_failed",
                error=str(exc),
                exc_info=True,
            )
            raise


class RankingService:
    """Advanced ranking with Reciprocal Rank Fusion (RRF) and score normalization."""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.logger = get_logger(__name__)

    async def reciprocal_rank_fusion(
        self,
        ranked_lists: list[list[str]],
        k: int = 60,
    ) -> dict[str, float]:
        """Calculate RRF scores from multiple ranked lists.

        Args:
            ranked_lists: List of ranked result lists (chunk IDs)
            k: RRF constant (typically 60)

        Returns:
            Dictionary mapping chunk IDs to RRF scores
        """
        rrf_scores: dict[str, float] = {}

        for ranked_list in ranked_lists:
            for rank, chunk_id in enumerate(ranked_list, start=1):
                if chunk_id not in rrf_scores:
                    rrf_scores[chunk_id] = 0.0
                rrf_scores[chunk_id] += 1.0 / (k + rank)

        return rrf_scores

    def normalize_scores(self, scores: list[float]) -> list[float]:
        """Normalize scores to [0, 1] range.

        Args:
            scores: List of scores to normalize

        Returns:
            Normalized scores
        """
        if not scores:
            return []

        min_score = min(scores)
        max_score = max(scores)

        if max_score == min_score:
            return [1.0] * len(scores)

        return [
            (score - min_score) / (max_score - min_score)
            for score in scores
        ]

    async def rank_results(
        self,
        search_results: list[dict[str, Any]],
        ranking_method: str = "combined_score",
    ) -> list[dict[str, Any]]:
        """Rank search results using specified method.

        Args:
            search_results: Search results to rank
            ranking_method: Ranking method (combined_score, bm25_only, vector_only, rrf)

        Returns:
            Ranked search results
        """
        try:
            if ranking_method == "combined_score":
                # Already ranked by combined score
                return search_results

            elif ranking_method == "bm25_only":
                # Sort by BM25 score
                sorted_results = sorted(
                    search_results,
                    key=lambda x: x.get('bm25_score', 0.0),
                    reverse=True
                )
                return sorted_results

            elif ranking_method == "vector_only":
                # Sort by vector score
                sorted_results = sorted(
                    search_results,
                    key=lambda x: x.get('vector_score', 0.0),
                    reverse=True
                )
                return sorted_results

            elif ranking_method == "rrf":
                # Calculate RRF scores
                bm25_ranks = [r['chunk_id'] for r in sorted(
                    search_results, key=lambda x: x.get('bm25_score', 0.0), reverse=True
                )]
                vector_ranks = [r['chunk_id'] for r in sorted(
                    search_results, key=lambda x: x.get('vector_score', 0.0), reverse=True
                )]

                rrf_scores = await self.reciprocal_rank_fusion([bm25_ranks, vector_ranks])

                # Add RRF scores to results
                for result in search_results:
                    chunk_id = result['chunk_id']
                    result['rrf_score'] = rrf_scores.get(chunk_id, 0.0)

                # Sort by RRF score
                sorted_results = sorted(
                    search_results,
                    key=lambda x: x.get('rrf_score', 0.0),
                    reverse=True
                )
                return sorted_results

            else:
                self.logger.warning(
                    "unknown_ranking_method",
                    method=ranking_method,
                )
                return search_results

        except Exception as exc:
            self.logger.error(
                "ranking_failed",
                error=str(exc),
                exc_info=True,
            )
            raise