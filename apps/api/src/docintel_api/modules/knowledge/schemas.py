"""Knowledge indexing schemas.

Sprint 4: Request/response schemas for knowledge indexing APIs.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field


# ============================================================================
# Document Chunk Schemas
# ============================================================================

class ChunkMetadata(BaseModel):
    """Metadata for document chunks."""

    chunk_type: str = Field(..., description="Chunking strategy used")
    page_number: Optional[int] = Field(None, description="Page number if applicable")
    section: Optional[str] = Field(None, description="Section name")
    heading_path: list[str] = Field(default_factory=list, description="Hierarchical heading path")
    chunk_order: int = Field(..., description="Order within document")
    character_offset: int = Field(..., description="Character offset in document")
    character_end: int = Field(..., description="Character end position in document")
    token_count: Optional[int] = Field(None, description="Token count")
    overlap_tokens: int = Field(default=0, description="Overlap tokens with previous chunk")

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ChunkMetadata:
        """Create ChunkMetadata from dictionary."""
        return cls(**data)


class DocumentChunkResponse(BaseModel):
    """Response model for a document chunk."""

    id: str
    document_id: str
    version_id: Optional[str]
    parent_chunk_id: Optional[str]
    content: str
    metadata: dict[str, Any]
    chunk_metadata: ChunkMetadata
    created_at: datetime

    @classmethod
    def from_db(cls, chunk: Any) -> DocumentChunkResponse:
        """Create DocumentChunkResponse from database model."""
        return cls(
            id=str(chunk.id),
            document_id=str(chunk.document_id),
            version_id=str(chunk.version_id) if chunk.version_id else None,
            parent_chunk_id=str(chunk.parent_chunk_id) if chunk.parent_chunk_id else None,
            content=chunk.content,
            metadata=chunk.metadata,
            chunk_metadata=ChunkMetadata(
                chunk_type=chunk.chunk_type,
                page_number=chunk.page_number,
                section=chunk.section,
                heading_path=chunk.heading_path or [],
                chunk_order=chunk.chunk_order,
                character_offset=chunk.character_offset,
                character_end=chunk.character_end,
                token_count=chunk.token_count,
                overlap_tokens=chunk.overlap_tokens,
            ),
            created_at=chunk.created_at,
        )


class ChunkingConfig(BaseModel):
    """Configuration for chunking strategies."""

    model_config = ConfigDict(extra="forbid")

    chunk_type: str = Field(default="recursive", description="Chunking strategy")
    chunk_size: int = Field(default=1000, description="Target chunk size in characters")
    chunk_overlap: int = Field(default=200, description="Overlap between chunks in characters")
    page_aware: bool = Field(default=True, description="Consider page boundaries")
    heading_aware: bool = Field(default=True, description="Consider headings")
    code_aware: bool = Field(default=True, description="Detect and preserve code blocks")
    table_aware: bool = Field(default=True, description="Detect and preserve tables")


class ChunkingProgress(BaseModel):
    """Progress information for chunking operation."""

    document_id: str
    status: str
    total_chunks: int
    completed_chunks: int
    progress_percentage: float
    errors: list[str] = Field(default_factory=list)

    @classmethod
    def calculate_progress(
        cls,
        document_id: str,
        status: str,
        total_chunks: int,
        completed_chunks: int,
        errors: list[str] = [],
    ) -> ChunkingProgress:
        """Calculate chunking progress."""
        progress = (completed_chunks / total_chunks * 100) if total_chunks > 0 else 0.0
        return cls(
            document_id=document_id,
            status=status,
            total_chunks=total_chunks,
            completed_chunks=completed_chunks,
            progress_percentage=round(progress, 2),
            errors=errors,
        )


# ============================================================================
# Embedding Schemas
# ============================================================================

class EmbeddingMetadata(BaseModel):
    """Metadata for embeddings."""

    model_name: str
    model_version: Optional[str]
    vector_dimension: int
    is_normalized: bool = True
    status: str
    embedding_cost_usd: Optional[Decimal]
    token_count: Optional[int]
    embedding_latency_ms: Optional[int]
    cached: bool

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> EmbeddingMetadata:
        """Create EmbeddingMetadata from dictionary."""
        return cls(**data)


class EmbeddingResponse(BaseModel):
    """Response model for an embedding."""

    id: str
    chunk_id: str
    metadata: EmbeddingMetadata
    created_at: datetime

    @classmethod
    def from_db(cls, embedding: Any) -> EmbeddingResponse:
        """Create EmbeddingResponse from database model."""
        return cls(
            id=str(embedding.id),
            chunk_id=str(embedding.chunk_id),
            metadata=EmbeddingMetadata(
                model_name=embedding.model_name,
                model_version=embedding.model_version,
                vector_dimension=embedding.vector_dimension,
                is_normalized=embedding.is_normalized,
                status=embedding.status,
                embedding_cost_usd=embedding.embedding_cost_usd,
                token_count=embedding.token_count,
                embedding_latency_ms=embedding.embedding_latency_ms,
                cached=embedding.cached,
            ),
            created_at=embedding.created_at,
        )


class EmbeddingConfig(BaseModel):
    """Configuration for embedding generation."""

    model_config = ConfigDict(extra="forbid")

    model_name: str = Field(default="google/gemini-embedding-001", description="Embedding model name")
    model_version: Optional[str] = Field(None, description="Model version")
    batch_size: int = Field(default=100, description="Batch size for embedding generation")
    normalize: bool = Field(default=True, description="Normalize vectors")
    use_cache: bool = Field(default=True, description="Use embedding cache")
    retry_attempts: int = Field(default=3, description="Retry attempts on failure")
    timeout_seconds: int = Field(default=30, description="Timeout per request")


class EmbeddingProgress(BaseModel):
    """Progress information for embedding operation."""

    document_id: str
    status: str
    total_chunks: int
    completed_embeddings: int
    progress_percentage: float
    cost_usd: Decimal
    errors: list[str] = Field(default_factory=list)

    @classmethod
    def calculate_progress(
        cls,
        document_id: str,
        status: str,
        total_chunks: int,
        completed_embeddings: int,
        cost_usd: Decimal,
        errors: list[str] = [],
    ) -> EmbeddingProgress:
        """Calculate embedding progress."""
        progress = (completed_embeddings / total_chunks * 100) if total_chunks > 0 else 0.0
        return cls(
            document_id=document_id,
            status=status,
            total_chunks=total_chunks,
            completed_embeddings=completed_embeddings,
            progress_percentage=round(progress, 2),
            cost_usd=cost_usd,
            errors=errors,
        )


# ============================================================================
# Search Index Schemas
# ============================================================================

class SearchIndexResponse(BaseModel):
    """Response model for a search index."""

    id: str
    document_id: str
    version_id: Optional[str]
    index_type: str
    index_status: str
    chunk_count: int
    vector_count: int
    indexed_at: Optional[datetime]
    metadata: dict[str, Any]
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_db(cls, index: Any) -> SearchIndexResponse:
        """Create SearchIndexResponse from database model."""
        return cls(
            id=str(index.id),
            document_id=str(index.document_id),
            version_id=str(index.version_id) if index.version_id else None,
            index_type=index.index_type,
            index_status=index.index_status,
            chunk_count=index.chunk_count,
            vector_count=index.vector_count,
            indexed_at=index.indexed_at,
            metadata=index.metadata,
            created_at=index.created_at,
            updated_at=index.updated_at,
        )


class IndexingStatus(BaseModel):
    """Overall indexing status for a document."""

    model_config = ConfigDict(extra="forbid")

    document_id: str
    chunking_status: Optional[str]
    embedding_status: Optional[str]
    indexing_status: str
    overall_progress: float
    chunks_generated: int
    embeddings_generated: int
    indexes_created: int
    errors: list[str] = Field(default_factory=list)


class IndexingMetrics(BaseModel):
    """Performance metrics for indexing operations."""

    model_config = ConfigDict(extra="forbid")

    document_id: Optional[str]
    index_type: Optional[str]
    metrics: dict[str, Any] = Field(default_factory=dict)

    @classmethod
    def from_metrics(
        cls,
        document_id: Optional[str],
        index_type: Optional[str],
        metrics_data: dict[str, Any],
    ) -> IndexingMetrics:
        """Create IndexingMetrics from raw metrics data."""
        return cls(
            document_id=document_id,
            index_type=index_type,
            metrics=metrics_data,
        )


# ============================================================================
# Error Schemas
# ============================================================================

class IndexingError(BaseModel):
    """Error information for indexing operations."""

    error_type: str
    error_message: str
    document_id: Optional[str]
    chunk_id: Optional[str]
    retryable: bool
    suggested_action: str


class IndexingErrorResponse(BaseModel):
    """Standard error response for indexing operations."""

    success: bool = False
    error: IndexingError
    request_id: Optional[str] = None


class ReindexRequest(BaseModel):
    """Request model for reindexing a document."""

    model_config = ConfigDict(extra="forbid")

    document_id: Optional[str] = Field(
        default=None,
        description="Optional document id mirror; must match the path if supplied.",
    )
    version_id: Optional[uuid.UUID] = Field(
        default=None,
        description="Optional specific document version to reindex.",
    )
    chunking_config: Optional[ChunkingConfig] = Field(None, description="Custom chunking configuration")
    embedding_config: Optional[EmbeddingConfig] = Field(None, description="Custom embedding configuration")
    force: bool = Field(default=False, description="Force reindexing even if up to date")


class ReindexProgress(BaseModel):
    """Progress information for reindexing operation."""

    model_config = ConfigDict(extra="forbid")

    document_id: str
    reindex_id: str
    status: str
    chunking_status: Optional[str] = None
    embedding_status: Optional[str] = None
    indexing_status: str = "pending"
    overall_progress: float = 0.0
    chunks_generated: int = 0
    embeddings_generated: int = 0
    indexes_created: int = 0
    errors: list[str] = Field(default_factory=list)


class ReindexResponse(BaseModel):
    """Response model for reindexing request."""

    model_config = ConfigDict(extra="forbid")

    document_id: str
    reindex_id: str
    status: str
    message: str
    progress: ReindexProgress
    estimated_completion_time: Optional[datetime] = None


# ============================================================================
# Retrieval Schemas (Sprint 5)
# ============================================================================

class RetrievalRequest(BaseModel):
    """Request model for retrieval operations.

    `org_id` is intentionally optional in the payload — the route resolves it
    from the authenticated principal so callers cannot inject another
    tenant's data. `workspace_id` (singular) is accepted as a convenience for
    the web client and is promoted into the `workspace_ids` list.
    """

    query: str = Field(..., description="Search query")
    org_id: Optional[str] = Field(
        None,
        description=(
            "Organization ID. Optional — resolved from the principal if absent."
        ),
    )
    user_id: Optional[str] = Field(None, description="User ID for permissions")
    workspace_id: Optional[str] = Field(
        None,
        description="Single workspace ID (convenience for the web client).",
    )
    workspace_ids: Optional[list[str]] = Field(None, description="Accessible workspace IDs")
    top_k: Optional[int] = Field(
        None,
        description="Convenience: number of results to return.",
    )
    filters: Optional[dict[str, Any]] = Field(None, description="Additional filters")
    config: Optional[dict[str, Any]] = Field(None, description="Retrieval configuration overrides")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "query": "How to implement authentication in FastAPI",
                "org_id": "org-123",
                "user_id": "user-456",
                "workspace_ids": ["workspace-1"],
                "filters": {
                    "chunk_type": "code-aware",
                    "section": "implementation"
                },
                "config": {
                    "top_k": 10,
                    "enable_cross_encoder": True,
                    "max_tokens": 4000
                }
            }
        }
    )


class RetrievalResultItem(BaseModel):
    """Single retrieval result item."""

    chunk_id: str = Field(..., description="Chunk ID")
    document_id: str = Field(..., description="Document ID")
    content: str = Field(..., description="Compressed content")
    original_content: Optional[str] = Field(None, description="Original content")
    chunk_type: str = Field(..., description="Chunk type")
    section: Optional[str] = Field(None, description="Section name")
    heading_path: list[str] = Field(default_factory=list, description="Heading path")
    page_number: Optional[int] = Field(None, description="Page number")
    importance_score: float = Field(..., description="Importance score")
    # Reranker-derived confidence in [0,1]. Used by the search page to
    # decide whether a result set contains any real matches. Falls back
    # to ``importance_score`` when the reranker is disabled.
    confidence_score: Optional[float] = Field(
        default=None,
        description="Confidence score from cross-encoder reranker",
    )
    tokens_saved: int = Field(..., description="Tokens saved by compression")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Additional metadata")


class PerformanceMetrics(BaseModel):
    """Performance metrics for retrieval."""

    preprocessing_time_ms: Optional[float] = Field(None, description="Query preprocessing time")
    rewriting_time_ms: Optional[float] = Field(None, description="Query rewriting time")
    embedding_time_ms: Optional[float] = Field(None, description="Query embedding time")
    bm25_time_ms: Optional[float] = Field(None, description="BM25 retrieval time")
    vector_time_ms: Optional[float] = Field(None, description="Vector retrieval time")
    fusion_time_ms: Optional[float] = Field(None, description="RRF fusion time")
    reranking_time_ms: Optional[float] = Field(None, description="Cross-encoder reranking time")
    compression_time_ms: Optional[float] = Field(None, description="Context compression time")
    total_time_ms: float = Field(..., description="Total retrieval time")


class RetrievalResponse(BaseModel):
    """Response model for retrieval operations."""

    query: str = Field(..., description="Original query")
    results: list[RetrievalResultItem] = Field(..., description="Retrieval results")
    metadata: dict[str, Any] = Field(..., description="Retrieval metadata")
    performance_metrics: PerformanceMetrics = Field(..., description="Performance metrics")
    # Calibrated relevance floor for this query. The frontend uses it to
    # decide whether to show results or a "No relevant results" empty
    # state. ``None`` means the system couldn't compute one (no
    # candidates at all) and the UI should show its own empty state.
    confidence_threshold: Optional[float] = Field(
        default=None,
        description=(
            "Per-query relevance floor in [0,1]. Results below this score "
            "are NOT real matches and the UI must not display them as "
            "such. Computed from the top result's confidence so it is "
            "calibrated to each query's score distribution."
        ),
    )
    has_relevant_results: bool = Field(
        default=True,
        description=(
            "False when no candidate cleared the relevance floor. The UI "
            "should show a 'no relevant results' state and not the "
            "score-sorted list of low-confidence items."
        ),
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "query": "How to implement authentication",
                "results": [],
                "metadata": {
                    "org_id": "org-123",
                    "user_id": "user-456",
                    "total_results": 10
                },
                "performance_metrics": {
                    "total_time_ms": 250.5,
                    "bm25_time_ms": 45.2,
                    "vector_time_ms": 78.3
                }
            }
        }
    )


class EvaluationRequest(BaseModel):
    """Request model for retrieval evaluation."""

    test_queries: list[dict[str, Any]] = Field(..., description="Test queries with expected results")
    org_id: str = Field(..., description="Organization ID")
    config: Optional[dict[str, Any]] = Field(None, description="Retrieval configuration")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "test_queries": [
                    {
                        "query": "How to implement authentication",
                        "expected_chunk_ids": ["chunk-1", "chunk-2"],
                        "relevance_scores": [1.0, 0.8]
                    }
                ],
                "org_id": "org-123",
                "config": {
                    "top_k": 10,
                    "enable_evaluation": True
                }
            }
        }
    )


class EvaluationMetrics(BaseModel):
    """Evaluation metrics for retrieval quality."""

    recall_at_5: float = Field(..., description="Recall@5")
    recall_at_10: float = Field(..., description="Recall@10")
    precision_at_5: float = Field(..., description="Precision@5")
    precision_at_10: float = Field(..., description="Precision@10")
    mrr: float = Field(..., description="Mean Reciprocal Rank")
    ndcg: float = Field(..., description="Normalized Discounted Cumulative Gain")
    avg_latency_ms: float = Field(..., description="Average query latency")


class EvaluationResponse(BaseModel):
    """Response model for retrieval evaluation."""

    evaluation_id: str = Field(..., description="Evaluation ID")
    test_queries_count: int = Field(..., description="Number of test queries")
    metrics: EvaluationMetrics = Field(..., description="Evaluation metrics")
    detailed_results: list[dict[str, Any]] = Field(..., description="Detailed results per query")
    timestamp: datetime = Field(..., description="Evaluation timestamp")


class RetrievalMetricsResponse(BaseModel):
    """Response model for retrieval metrics."""

    total_queries: int = Field(..., description="Total queries processed")
    avg_latency_ms: float = Field(..., description="Average latency")
    p50_latency_ms: float = Field(..., description="P50 latency")
    p95_latency_ms: float = Field(..., description="P95 latency")
    p99_latency_ms: float = Field(..., description="P99 latency")
    cache_hit_rate: float = Field(..., description="Cache hit rate")
    avg_results_count: float = Field(..., description="Average results per query")
    error_rate: float = Field(..., description="Error rate")
    timestamp: datetime = Field(..., description="Metrics timestamp")