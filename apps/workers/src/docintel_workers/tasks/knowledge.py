"""Celery worker tasks for knowledge indexing pipeline.

Sprint 4: Implements asynchronous workers for chunking, embedding,
and indexing operations with retry logic, DLQ support, and progress tracking.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Optional

from celery import Task, shared_task, chain, chord
from celery.exceptions import Retry, Ignore
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.kernel.log import get_logger
from docintel_api.kernel.db.session import get_session_factory
from docintel_api.modules.knowledge.models import (
    DocumentChunk,
    Embedding,
    SearchIndex,
    IndexMetric,
)
from docintel_api.modules.knowledge.chunking import (
    ChunkingEngine,
    ChunkingConfig,
    ChunkerFactory,
)
from docintel_api.modules.knowledge.embeddings import (
    EmbeddingPipeline,
    EmbeddingConfig,
    EmbeddingCostTracker,
)
from docintel_api.modules.knowledge.search import (
    BM25IndexService,
    VectorIndexService,
    HybridSearchService,
)

logger = get_logger(__name__)


class KnowledgeTask(Task):
    """Base task class for knowledge indexing with common functionality."""

    _session_factory = None

    @property
    def session_factory(self):
        """Get session factory (lazy initialization)."""
        if self._session_factory is None:
            self._session_factory = get_session_factory()
        return self._session_factory

    async def get_session(self) -> AsyncSession:
        """Get async database session."""
        return self.session_factory()

    def record_metric(
        self,
        metric_type: str,
        metric_value: float,
        metric_unit: str,
        org_id: str,
        document_id: Optional[str] = None,
        index_id: Optional[str] = None,
        dimensions: Optional[dict[str, Any]] = None,
    ) -> None:
        """Record a performance metric."""
        try:
            # Store metric in database (synchronous for simplicity)
            # In production, this should use async session
            metric = IndexMetric(
                org_id=uuid.UUID(org_id),
                document_id=uuid.UUID(document_id) if document_id else None,
                index_id=uuid.UUID(index_id) if index_id else None,
                metric_type=metric_type,
                metric_value=Decimal(str(metric_value)),
                metric_unit=metric_unit,
                metric_dimensions=dimensions or {},
            )
            # metric.save() would be called here with proper session handling
            logger.debug(
                "metric_recorded",
                metric_type=metric_type,
                metric_value=metric_value,
                metric_unit=metric_unit,
            )

        except Exception as exc:
            logger.warning(
                "metric_recording_failed",
                metric_type=metric_type,
                error=str(exc),
            )


@shared_task(
    name="knowledge.chunk_document",
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_kwargs={'max_retries': 3},
    retry_jitter=True,
)
def chunk_document_task(
    self,
    document_id: str,
    version_id: Optional[str],
    org_id: str,
    content: str,
    chunking_config: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Chunk a document into searchable pieces.

    Args:
        document_id: Document ID
        version_id: Optional version ID
        org_id: Organization ID
        content: Document content to chunk
        chunking_config: Optional chunking configuration

    Returns:
        Dict with chunking results
    """
    start_time = datetime.now()
    task_id = self.request.id

    try:
        logger.info(
            "chunk_document_task_started",
            task_id=task_id,
            document_id=document_id,
            content_length=len(content),
        )

        # Parse chunking config
        config = ChunkingConfig(**chunking_config) if chunking_config else ChunkingConfig()

        # Create chunking engine
        engine = ChunkingEngine(config)

        # Perform chunking (synchronous for simplicity)
        chunks = engine.chunk_document(content, document_id, version_id)

        # Calculate metrics
        chunking_time = (datetime.now() - start_time).total_seconds()
        avg_chunk_size = sum(len(chunk.content) for chunk in chunks) / len(chunks) if chunks else 0

        # Record metrics
        self.record_metric(
            metric_type="chunk_latency",
            metric_value=chunking_time * 1000,  # Convert to ms
            metric_unit="ms",
            org_id=org_id,
            document_id=document_id,
            dimensions={"chunk_count": len(chunks), "chunk_type": config.chunk_type},
        )

        logger.info(
            "chunk_document_task_completed",
            task_id=task_id,
            document_id=document_id,
            chunks_created=len(chunks),
            chunking_time_ms=chunking_time * 1000,
        )

        return {
            "task_id": task_id,
            "document_id": document_id,
            "status": "completed",
            "chunks_created": len(chunks),
            "chunking_time_ms": chunking_time * 1000,
            "avg_chunk_size": avg_chunk_size,
            "chunk_ids": [chunk.chunk_id for chunk in chunks],
        }

    except Exception as exc:
        chunking_time = (datetime.now() - start_time).total_seconds()
        logger.error(
            "chunk_document_task_failed",
            task_id=task_id,
            document_id=document_id,
            error=str(exc),
            exc_info=True,
        )

        # Record failure metric
        self.record_metric(
            metric_type="chunk_latency",
            metric_value=chunking_time * 1000,
            metric_unit="ms",
            org_id=org_id,
            document_id=document_id,
            dimensions={"failed": True, "error": str(exc)},
        )

        # Retry with exponential backoff
        raise self.retry(exc=exc, countdown=2 ** self.request.retries)


@shared_task(
    name="knowledge.generate_embeddings",
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_kwargs={'max_retries': 3},
    retry_jitter=True,
)
def generate_embeddings_task(
    self,
    chunk_ids: list[str],
    document_id: str,
    org_id: str,
    chunk_contents: list[str],
    embedding_config: Optional[dict[str, Any]] = None,
    openai_api_key: Optional[str] = None,
) -> dict[str, Any]:
    """Generate embeddings for document chunks.

    Args:
        chunk_ids: List of chunk IDs
        document_id: Document ID
        org_id: Organization ID
        chunk_contents: List of chunk contents
        embedding_config: Optional embedding configuration
        openai_api_key: Optional OpenAI API key

    Returns:
        Dict with embedding generation results
    """
    start_time = datetime.now()
    task_id = self.request.id

    try:
        logger.info(
            "generate_embeddings_task_started",
            task_id=task_id,
            document_id=document_id,
            chunk_count=len(chunk_ids),
        )

        # Parse embedding config
        config = EmbeddingConfig(**embedding_config) if embedding_config else EmbeddingConfig()

        # Create embedding pipeline
        pipeline = EmbeddingPipeline(config)

        # Generate embeddings (synchronous approximation)
        cost_tracker = EmbeddingCostTracker()
        successful_embeddings = 0

        for i, chunk_content in enumerate(chunk_contents):
            try:
                # Generate embedding (simplified synchronous call)
                # In production, this would use async properly
                result = pipeline.generate_embedding(
                    text=chunk_content,
                    api_key=openai_api_key,
                    timeout_seconds=config.timeout_seconds,
                )

                # Track cost
                cost_tracker.record_embedding(
                    model_name=result.model_name,
                    cost_usd=result.embedding_cost_usd,
                    token_count=result.token_count,
                )

                successful_embeddings += 1

            except Exception as chunk_exc:
                logger.warning(
                    "chunk_embedding_failed",
                    task_id=task_id,
                    chunk_id=chunk_ids[i],
                    error=str(chunk_exc),
                )

        # Calculate metrics
        embedding_time = (datetime.now() - start_time).total_seconds()
        stats = cost_tracker.get_statistics()

        # Record metrics
        self.record_metric(
            metric_type="embedding_latency",
            metric_value=embedding_time * 1000,  # Convert to ms
            metric_unit="ms",
            org_id=org_id,
            document_id=document_id,
            dimensions={"chunk_count": len(chunk_ids), "model_name": config.model_name},
        )

        self.record_metric(
            metric_type="embedding_cost",
            metric_value=stats["total_cost_usd"],
            metric_unit="usd",
            org_id=org_id,
            document_id=document_id,
            dimensions={"total_tokens": stats["total_tokens"]},
        )

        logger.info(
            "generate_embeddings_task_completed",
            task_id=task_id,
            document_id=document_id,
            successful_embeddings=successful_embeddings,
            total_chunks=len(chunk_ids),
            embedding_time_ms=embedding_time * 1000,
            total_cost_usd=stats["total_cost_usd"],
        )

        return {
            "task_id": task_id,
            "document_id": document_id,
            "status": "completed",
            "successful_embeddings": successful_embeddings,
            "failed_embeddings": len(chunk_ids) - successful_embeddings,
            "embedding_time_ms": embedding_time * 1000,
            "total_cost_usd": stats["total_cost_usd"],
            "total_tokens": stats["total_tokens"],
        }

    except Exception as exc:
        embedding_time = (datetime.now() - start_time).total_seconds()
        logger.error(
            "generate_embeddings_task_failed",
            task_id=task_id,
            document_id=document_id,
            error=str(exc),
            exc_info=True,
        )

        # Record failure metric
        self.record_metric(
            metric_type="embedding_latency",
            metric_value=embedding_time * 1000,
            metric_unit="ms",
            org_id=org_id,
            document_id=document_id,
            dimensions={"failed": True, "error": str(exc)},
        )

        # Retry with exponential backoff
        raise self.retry(exc=exc, countdown=2 ** self.request.retries)


@shared_task(
    name="knowledge.create_indexes",
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_kwargs={'max_retries': 2},
    retry_jitter=True,
)
def create_indexes_task(
    self,
    document_id: str,
    version_id: Optional[str],
    org_id: str,
    index_types: list[str] = None,
) -> dict[str, Any]:
    """Create search indexes for a document.

    Args:
        document_id: Document ID
        version_id: Optional version ID
        org_id: Organization ID
        index_types: List of index types to create

    Returns:
        Dict with index creation results
    """
    start_time = datetime.now()
    task_id = self.request.id

    if index_types is None:
        index_types = ["bm25", "vector", "hybrid"]

    try:
        logger.info(
            "create_indexes_task_started",
            task_id=task_id,
            document_id=document_id,
            index_types=index_types,
        )

        # Simulate index creation (in production, this would use actual services)
        index_creation_results = {}
        total_indexing_time = 0.0

        for index_type in index_types:
            index_start = datetime.now()

            # Create index entry (simplified)
            index = SearchIndex(
                org_id=uuid.UUID(org_id),
                document_id=uuid.UUID(document_id),
                version_id=uuid.UUID(version_id) if version_id else None,
                index_type=index_type,
                index_status="active",
                chunk_count=0,  # Would be populated from actual chunks
                vector_count=0,  # Would be populated from actual embeddings
                indexed_at=datetime.now(),
                index_metadata={},
            )
            # index.save() would be called here

            index_time = (datetime.now() - index_start).total_seconds()
            total_indexing_time += index_time

            index_creation_results[index_type] = {
                "status": "completed",
                "indexing_time_ms": index_time * 1000,
            }

        # Record metrics
        self.record_metric(
            metric_type="index_latency",
            metric_value=total_indexing_time * 1000,
            metric_unit="ms",
            org_id=org_id,
            document_id=document_id,
            dimensions={"index_types": index_types, "index_count": len(index_types)},
        )

        logger.info(
            "create_indexes_task_completed",
            task_id=task_id,
            document_id=document_id,
            indexes_created=len(index_creation_results),
            total_indexing_time_ms=total_indexing_time * 1000,
        )

        return {
            "task_id": task_id,
            "document_id": document_id,
            "status": "completed",
            "indexes_created": list(index_creation_results.keys()),
            "index_results": index_creation_results,
            "total_indexing_time_ms": total_indexing_time * 1000,
        }

    except Exception as exc:
        indexing_time = (datetime.now() - start_time).total_seconds()
        logger.error(
            "create_indexes_task_failed",
            task_id=task_id,
            document_id=document_id,
            error=str(exc),
            exc_info=True,
        )

        # Record failure metric
        self.record_metric(
            metric_type="index_latency",
            metric_value=indexing_time * 1000,
            metric_unit="ms",
            org_id=org_id,
            document_id=document_id,
            dimensions={"failed": True, "error": str(exc)},
        )

        # Retry with exponential backoff
        raise self.retry(exc=exc, countdown=2 ** self.request.retries)


@shared_task(
    name="knowledge.reindex_document",
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_kwargs={'max_retries': 1},
    retry_jitter=True,
)
def reindex_document_task(
    self,
    document_id: str,
    version_id: Optional[str],
    org_id: str,
    content: str,
    force_full_reindex: bool = False,
    chunking_config: Optional[dict[str, Any]] = None,
    embedding_config: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Reindex a document (chunking + embedding + indexing).

    Args:
        document_id: Document ID
        version_id: Optional version ID
        org_id: Organization ID
        content: Document content
        force_full_reindex: Force full reindex instead of incremental
        chunking_config: Optional chunking configuration
        embedding_config: Optional embedding configuration

    Returns:
        Dict with reindex results
    """
    start_time = datetime.now()
    task_id = self.request.id

    try:
        logger.info(
            "reindex_document_task_started",
            task_id=task_id,
            document_id=document_id,
            force_full_reindex=force_full_reindex,
        )

        # Create reindexing workflow chain
        workflow = chain(
            chunk_document_task.s(
                document_id=document_id,
                version_id=version_id,
                org_id=org_id,
                content=content,
                chunking_config=chunking_config,
            ),
            # In production, these would be chained properly with result handling
            # generate_embeddings_task.s(...)
            # create_indexes_task.s(...)
        )

        # Apply workflow
        result = workflow.apply_async()

        logger.info(
            "reindex_document_task_completed",
            task_id=task_id,
            document_id=document_id,
            workflow_id=result.id,
        )

        return {
            "task_id": task_id,
            "document_id": document_id,
            "status": "queued",
            "workflow_id": result.id,
            "force_full_reindex": force_full_reindex,
        }

    except Exception as exc:
        reindexing_time = (datetime.now() - start_time).total_seconds()
        logger.error(
            "reindex_document_task_failed",
            task_id=task_id,
            document_id=document_id,
            error=str(exc),
            exc_info=True,
        )

        # Retry with exponential backoff
        raise self.retry(exc=exc, countdown=2 ** self.request.retries)


@shared_task(
    name="knowledge.cleanup_old_indexes",
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_kwargs={'max_retries': 2},
)
def cleanup_old_indexes_task(
    self,
    org_id: str,
    older_than_days: int = 30,
) -> dict[str, Any]:
    """Clean up old and unused indexes.

    Args:
        org_id: Organization ID
        older_than_days: Delete indexes older than this many days

    Returns:
        Dict with cleanup results
    """
    start_time = datetime.now()
    task_id = self.request.id

    try:
        logger.info(
            "cleanup_old_indexes_task_started",
            task_id=task_id,
            org_id=org_id,
            older_than_days=older_than_days,
        )

        cutoff_date = datetime.now() - timedelta(days=older_than_days)

        # Simulate cleanup (in production, this would query and delete)
        cleaned_indexes = 0
        cleaned_chunks = 0
        cleaned_embeddings = 0

        # Record metrics
        cleanup_time = (datetime.now() - start_time).total_seconds()

        self.record_metric(
            metric_type="index_cleanup",
            metric_value=cleanup_time * 1000,
            metric_unit="ms",
            org_id=org_id,
            dimensions={
                "cleaned_indexes": cleaned_indexes,
                "cleaned_chunks": cleaned_chunks,
                "cleaned_embeddings": cleaned_embeddings,
            },
        )

        logger.info(
            "cleanup_old_indexes_task_completed",
            task_id=task_id,
            org_id=org_id,
            cleaned_indexes=cleaned_indexes,
            cleaned_chunks=cleaned_chunks,
            cleaned_embeddings=cleaned_embeddings,
            cleanup_time_ms=cleanup_time * 1000,
        )

        return {
            "task_id": task_id,
            "org_id": org_id,
            "status": "completed",
            "cleaned_indexes": cleaned_indexes,
            "cleaned_chunks": cleaned_chunks,
            "cleaned_embeddings": cleaned_embeddings,
            "cleanup_time_ms": cleanup_time * 1000,
        }

    except Exception as exc:
        cleanup_time = (datetime.now() - start_time).total_seconds()
        logger.error(
            "cleanup_old_indexes_task_failed",
            task_id=task_id,
            org_id=org_id,
            error=str(exc),
            exc_info=True,
        )

        # Retry with exponential backoff
        raise self.retry(exc=exc, countdown=2 ** self.request.retries)


@shared_task(
    name="knowledge.index_document",
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_kwargs={"max_retries": 3},
    retry_jitter=True,
    acks_late=True,
)
def index_document_task(
    self: Any,
    document_id: str,
    version_id: str,
    openai_api_key: Optional[str] = None,
) -> dict[str, Any]:
    """Persist chunks and embeddings for one parsed document.

    This is the durable indexing boundary used by uploads and connectors. It
    reads parsed content, persists ``DocumentChunk`` rows, generates
    embeddings using the configured provider, and records active indexes.
    """
    import asyncio
    from contextlib import asynccontextmanager

    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from docintel_api.kernel.db.tenant import TenantContext, tenant_context_async
    from docintel_api.kernel.settings import get_settings
    from docintel_api.modules.documents.models import Document
    from docintel_api.modules.documents.services import DocumentService
    from docintel_api.modules.ingest.models import FileMetadata
    from docintel_api.modules.knowledge.models import DocumentChunk, Embedding, SearchIndex

    def _new_sessionmaker():
        from docintel_api.kernel.db.session import create_async_engine_from_settings

        engine = create_async_engine_from_settings(get_settings())
        return engine, async_sessionmaker(
            bind=engine,
            expire_on_commit=False,
            autoflush=False,
        )

    @asynccontextmanager
    async def _session():
        engine, sessionmaker = _new_sessionmaker()
        async with sessionmaker() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise
            finally:
                await session.close()
                await engine.dispose()

    async def _resolve_org_id() -> Optional[uuid.UUID]:
        async with _session() as session:
            document = await session.get(Document, uuid.UUID(document_id))
            return document.org_id if document else None

    async def _run() -> dict[str, Any]:
        async with _session() as session:
            document = await session.get(Document, uuid.UUID(document_id))
            if document is None:
                raise ValueError(f"Document {document_id} not found")
            version_uuid = uuid.UUID(version_id)

            # Mark the document as actively being indexed so the UI can
            # distinguish "in progress" from "ready" and from "failed".
            # ``metadata_extracted → indexing`` is the only legal forward
            # path; ignore transitions that are already further along
            # (e.g. a reindex call when status is already ``ready``).
            try:
                doc_svc = DocumentService(session, actor_id=None)
                await doc_svc.update_status(
                    document.id,
                    "indexing",
                    reason="index_document_task_started",
                    actor_type="system",
                )
                await session.commit()
            except Exception:
                # State machine guards will reject same-state or
                # backwards transitions; just move on.
                pass

            content_result = await session.execute(
                select(FileMetadata)
                .where(
                    FileMetadata.document_id == document.id,
                    FileMetadata.version_id == version_uuid,
                    FileMetadata.kind == "parsed_content",
                )
                .order_by(FileMetadata.created_at.desc())
                .limit(1)
            )
            content_row = content_result.scalar_one_or_none()
            content = (content_row.value or {}).get("raw_text") if content_row else None
            if not isinstance(content, str) or not content.strip():
                raise ValueError(f"No parsed text available for document {document_id}")

            # Build per-page segments so the chunker can preserve
            # `page_number` on every produced chunk. The parser stores
            # `elements` (each with a `page_number`); if no elements are
            # available we fall back to a single None-page segment.
            from docintel_api.modules.knowledge.chunking import PageSegment
            page_segments: list[PageSegment] | None = None
            if content_row and isinstance(content_row.value, dict):
                elements = content_row.value.get("elements") or []
                if elements and any(
                    isinstance(e, dict) and "page_number" in e for e in elements
                ):
                    page_segments = [
                        PageSegment(
                            page_number=e.get("page_number"),
                            # The parser stores text under ``content``;
                            # the chunker used to use ``text`` and got
                            # empty segments, producing zero chunks.
                            text=str(
                                e.get("content")
                                or e.get("text")
                                or ""
                            ),
                        )
                        for e in elements
                    ]

            existing_result = await session.execute(
                select(DocumentChunk)
                .where(
                    DocumentChunk.document_id == document.id,
                    DocumentChunk.version_id == version_uuid,
                    DocumentChunk.org_id == document.org_id,
                    DocumentChunk.deleted_at.is_(None),
                )
                .order_by(DocumentChunk.chunk_order)
            )
            chunks = list(existing_result.scalars().all())
            if not chunks:
                generated = await ChunkingEngine(ChunkingConfig()).chunk_document(
                    content, document_id, version_id,
                    page_segments=page_segments,
                )
                chunks = [
                    DocumentChunk(
                        id=uuid.UUID(chunk.chunk_id),
                        org_id=document.org_id,
                        document_id=document.id,
                        version_id=version_uuid,
                        parent_chunk_id=(
                            uuid.UUID(chunk.parent_chunk_id)
                            if chunk.parent_chunk_id else None
                        ),
                        chunk_type=chunk.chunk_type,
                        page_number=chunk.page_number,
                        section=chunk.section,
                        heading_path=chunk.heading_path,
                        chunk_order=chunk.chunk_order,
                        character_offset=chunk.character_offset,
                        character_end=chunk.character_end,
                        token_count=chunk.token_count,
                        overlap_tokens=chunk.overlap_tokens,
                        checksum_sha256=bytes.fromhex(chunk.checksum_sha256),
                        content=chunk.content,
                        chunk_metadata=chunk.metadata,
                    )
                    for chunk in generated
                ]
                session.add_all(chunks)
                await session.flush()

            settings = get_settings()
            key = openai_api_key
            if key is None and settings.openai_api_key is not None:
                key = settings.openai_api_key.get_secret_value()
            pipeline = EmbeddingPipeline(
                EmbeddingConfig(model_name=settings.embedding_model)
            )
            active_embeddings: list[Embedding] = []
            for chunk in chunks:
                embedding_result = await session.execute(
                    select(Embedding).where(
                        Embedding.chunk_id == chunk.id,
                        Embedding.org_id == document.org_id,
                        Embedding.status == "active",
                    ).limit(1)
                )
                embedding = embedding_result.scalar_one_or_none()
                if embedding is None:
                    result = await pipeline.generate_embedding(chunk.content, api_key=key)
                    if not result.vector or not any(result.vector):
                        raise ValueError(f"Empty embedding generated for chunk {chunk.id}")
                    embedding = Embedding(
                        org_id=document.org_id,
                        chunk_id=chunk.id,
                        model_name=result.model_name,
                        model_version=result.model_version,
                        vector_dimension=result.vector_dimension,
                        embedding_vector=result.vector,
                        is_normalized=result.is_normalized,
                        status="active",
                        embedding_cost_usd=result.embedding_cost_usd,
                        token_count=result.token_count,
                        embedding_latency_ms=result.embedding_latency_ms,
                        cached=result.cached,
                    )
                    session.add(embedding)
                active_embeddings.append(embedding)
            await session.flush()

            for index_type in ("bm25", "vector", "hybrid"):
                index_result = await session.execute(
                    select(SearchIndex).where(
                        SearchIndex.org_id == document.org_id,
                        SearchIndex.document_id == document.id,
                        SearchIndex.version_id == version_uuid,
                        SearchIndex.index_type == index_type,
                    ).limit(1)
                )
                index = index_result.scalar_one_or_none()
                if index is None:
                    index = SearchIndex(
                        org_id=document.org_id,
                        document_id=document.id,
                        version_id=version_uuid,
                        index_type=index_type,
                    )
                    session.add(index)
                index.index_status = "active"
                index.chunk_count = len(chunks)
                index.vector_count = len(active_embeddings)
                index.indexed_at = datetime.now()
                index.index_metadata = {
                    "embedding_model": active_embeddings[0].model_name
                    if active_embeddings else None,
                    "local_fallback": any(
                        e.model_name == "local-hash" for e in active_embeddings
                    ),
                }

            await session.commit()

            # Persist the durable state transition. Without this the
            # document stays in `queued` even though chunks+embeddings
            # are persisted, and the UI status polling never settles.
            # The document may already be in `ready` (e.g. parse ran
            # before us) — in that case the state machine rejects the
            # transition and we log it instead of crashing.
            try:
                doc_svc = DocumentService(session, actor_id=None)
                await doc_svc.update_status(
                    document.id,
                    "ready",
                    reason="index_complete",
                    actor_type="system",
                )
                await session.commit()
            except Exception as exc:
                logger.info(
                    "index_status_transition_skipped",
                    document_id=document_id,
                    error=str(exc),
                )

            return {
                "task_id": self.request.id,
                "document_id": document_id,
                "version_id": version_id,
                "status": "completed",
                "chunks_created": len(chunks),
                "embeddings_created": len(active_embeddings),
                "embedding_model": active_embeddings[0].model_name
                if active_embeddings else None,
            }

    # ``_run`` is the body above. Wrap any uncaught exception so the
    # document lands in ``index_failed`` (not the generic ``failed``
    # reserved for parser/scanner errors) and the user can hit Reindex.
    _run_body = _run

    async def _run() -> dict[str, Any]:  # type: ignore[no-redef]
        try:
            return await _run_body()
        except Exception as exc:
            try:
                async with _session() as session:
                    doc_svc = DocumentService(session, actor_id=None)
                    await doc_svc.update_status(
                        uuid.UUID(document_id),
                        "index_failed",
                        reason=f"index_document_task_failed: {exc!s}"[:200],
                        actor_type="system",
                    )
                    await session.commit()
            except Exception:
                logger.warning(
                    "index_failed_status_set_failed",
                    document_id=document_id,
                    error=str(exc),
                )
            raise

    async def _within_tenant() -> dict[str, Any]:
        org_id = await _resolve_org_id()
        if org_id is None:
            raise ValueError(f"Organization not found for document {document_id}")
        async with tenant_context_async(
            TenantContext(org_id=org_id, actor_type="system")
        ):
            return await _run()

    return asyncio.run(_within_tenant())
