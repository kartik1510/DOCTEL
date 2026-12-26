"""Index Lifecycle Management - Create, Update, Delete, Rebuild, Incremental, Versioned, Garbage Collection.

Sprint 4: Manages the complete lifecycle of search indexes with support for
incremental updates, versioned indexes, and garbage collection.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Optional, List

from sqlalchemy import select, and_, func
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.kernel.log import get_logger
from docintel_api.modules.knowledge.models import (
    DocumentChunk,
    Embedding,
    SearchIndex,
    IndexMetric,
)
from docintel_api.modules.knowledge.search import (
    BM25IndexService,
    VectorIndexService,
    HybridSearchService,
)

logger = get_logger(__name__)


class IndexLifecycleService:
    """Manages the complete lifecycle of search indexes."""

    def __init__(self, session: AsyncSession, org_id: str):
        self.session = session
        self.org_id = org_id
        self.logger = get_logger(__name__)
        self.bm25_service = BM25IndexService(session)
        self.vector_service = VectorIndexService(session)

    async def create_index(
        self,
        document_id: str,
        version_id: Optional[str],
        index_type: str,
        metadata: Optional[dict[str, Any]] = None,
    ) -> SearchIndex:
        """Create a new search index.

        Args:
            document_id: Document ID
            version_id: Optional version ID
            index_type: Type of index (bm25, vector, metadata, keyword, hybrid)
            metadata: Optional index metadata

        Returns:
            Created SearchIndex
        """
        try:
            self.logger.info(
                "create_index_started",
                document_id=document_id,
                index_type=index_type,
                version_id=version_id,
            )

            # Check if index already exists
            existing_index = await self._get_existing_index(
                document_id, version_id, index_type
            )

            if existing_index:
                self.logger.info(
                    "index_already_exists",
                    document_id=document_id,
                    index_type=index_type,
                    existing_status=existing_index.index_status,
                )
                return existing_index

            # Create new index
            new_index = SearchIndex(
                org_id=uuid.UUID(self.org_id),
                document_id=uuid.UUID(document_id),
                version_id=uuid.UUID(version_id) if version_id else None,
                index_type=index_type,
                index_status="building",
                chunk_count=0,
                vector_count=0,
                index_metadata=metadata or {},
            )

            self.session.add(new_index)
            await self.session.flush()

            self.logger.info(
                "create_index_completed",
                document_id=document_id,
                index_type=index_type,
                index_id=str(new_index.id),
            )

            return new_index

        except Exception as exc:
            self.logger.error(
                "create_index_failed",
                document_id=document_id,
                index_type=index_type,
                error=str(exc),
                exc_info=True,
            )
            raise

    async def update_index(
        self,
        index_id: str,
        status: Optional[str] = None,
        chunk_count: Optional[int] = None,
        vector_count: Optional[int] = None,
        metadata: Optional[dict[str, Any]] = None,
    ) -> SearchIndex:
        """Update an existing search index.

        Args:
            index_id: Index ID to update
            status: New status
            chunk_count: New chunk count
            vector_count: New vector count
            metadata: New metadata

        Returns:
            Updated SearchIndex
        """
        try:
            self.logger.info(
                "update_index_started",
                index_id=index_id,
            )

            # Get existing index
            result = await self.session.execute(
                select(SearchIndex).where(SearchIndex.id == uuid.UUID(index_id))
            )
            index = result.scalar_one_or_none()

            if not index:
                raise ValueError(f"Index not found: {index_id}")

            # Update fields
            if status is not None:
                index.index_status = status
            if chunk_count is not None:
                index.chunk_count = chunk_count
            if vector_count is not None:
                index.vector_count = vector_count
            if metadata is not None:
                index.index_metadata.update(metadata)

            if status == "active":
                index.indexed_at = datetime.now()

            await self.session.flush()

            self.logger.info(
                "update_index_completed",
                index_id=index_id,
                new_status=index.index_status,
            )

            return index

        except Exception as exc:
            self.logger.error(
                "update_index_failed",
                index_id=index_id,
                error=str(exc),
                exc_info=True,
            )
            raise

    async def delete_index(
        self,
        index_id: str,
        hard_delete: bool = False,
    ) -> bool:
        """Delete a search index.

        Args:
            index_id: Index ID to delete
            hard_delete: If True, permanently delete; otherwise soft delete

        Returns:
            True if deleted successfully
        """
        try:
            self.logger.info(
                "delete_index_started",
                index_id=index_id,
                hard_delete=hard_delete,
            )

            # Get existing index
            result = await self.session.execute(
                select(SearchIndex).where(SearchIndex.id == uuid.UUID(index_id))
            )
            index = result.scalar_one_or_none()

            if not index:
                self.logger.warning(
                    "delete_index_not_found",
                    index_id=index_id,
                )
                return False

            if hard_delete:
                # Hard delete
                await self.session.delete(index)
            else:
                # Soft delete
                index.deleted_at = datetime.now()

            await self.session.flush()

            self.logger.info(
                "delete_index_completed",
                index_id=index_id,
                hard_delete=hard_delete,
            )

            return True

        except Exception as exc:
            self.logger.error(
                "delete_index_failed",
                index_id=index_id,
                error=str(exc),
                exc_info=True,
            )
            raise

    async def rebuild_index(
        self,
        document_id: str,
        version_id: Optional[str],
        index_type: str,
    ) -> SearchIndex:
        """Rebuild an index from scratch.

        Args:
            document_id: Document ID
            version_id: Optional version ID
            index_type: Type of index to rebuild

        Returns:
            Rebuilt SearchIndex
        """
        try:
            self.logger.info(
                "rebuild_index_started",
                document_id=document_id,
                index_type=index_type,
            )

            # Delete existing index (hard delete)
            existing_index = await self._get_existing_index(
                document_id, version_id, index_type
            )
            if existing_index:
                await self.delete_index(str(existing_index.id), hard_delete=True)

            # Create new index
            new_index = await self.create_index(
                document_id, version_id, index_type
            )

            self.logger.info(
                "rebuild_index_completed",
                document_id=document_id,
                index_type=index_type,
                new_index_id=str(new_index.id),
            )

            return new_index

        except Exception as exc:
            self.logger.error(
                "rebuild_index_failed",
                document_id=document_id,
                index_type=index_type,
                error=str(exc),
                exc_info=True,
            )
            raise

    async def incremental_index(
        self,
        document_id: str,
        new_chunks: List[DocumentChunk],
        new_embeddings: List[Embedding],
    ) -> dict[str, Any]:
        """Incrementally add new chunks and embeddings to existing indexes.

        Args:
            document_id: Document ID
            new_chunks: New chunks to index
            new_embeddings: New embeddings to index

        Returns:
            Dict with incremental indexing results
        """
        try:
            self.logger.info(
                "incremental_index_started",
                document_id=document_id,
                new_chunks=len(new_chunks),
                new_embeddings=len(new_embeddings),
            )

            results = {
                "document_id": document_id,
                "chunks_indexed": 0,
                "embeddings_indexed": 0,
                "indexes_updated": [],
            }

            # Index new chunks for BM25
            for chunk in new_chunks:
                await self.bm25_service.index_chunk(chunk)
                results["chunks_indexed"] += 1

            # Index new embeddings for vector search
            for embedding in new_embeddings:
                await self.vector_service.index_embedding(embedding)
                results["embeddings_indexed"] += 1

            # Update index counts
            index_types = ["bm25", "vector"]
            for index_type in index_types:
                index = await self._get_existing_index(document_id, None, index_type)
                if index:
                    if index_type == "bm25":
                        index.chunk_count += results["chunks_indexed"]
                    else:
                        index.vector_count += results["embeddings_indexed"]

                    results["indexes_updated"].append(index_type)
                    await self.session.flush()

            self.logger.info(
                "incremental_index_completed",
                document_id=document_id,
                results=results,
            )

            return results

        except Exception as exc:
            self.logger.error(
                "incremental_index_failed",
                document_id=document_id,
                error=str(exc),
                exc_info=True,
            )
            raise

    async def create_versioned_index(
        self,
        document_id: str,
        version_id: str,
        index_type: str,
    ) -> SearchIndex:
        """Create a version-specific index.

        Args:
            document_id: Document ID
            version_id: Version ID
            index_type: Type of index

        Returns:
            Created SearchIndex
        """
        try:
            self.logger.info(
                "create_versioned_index_started",
                document_id=document_id,
                version_id=version_id,
                index_type=index_type,
            )

            # Create index with version
            index = await self.create_index(
                document_id, version_id, index_type
            )

            # Add version metadata
            index.index_metadata["version_id"] = version_id
            index.index_metadata["is_versioned"] = True

            await self.session.flush()

            self.logger.info(
                "create_versioned_index_completed",
                document_id=document_id,
                version_id=version_id,
                index_type=index_type,
                index_id=str(index.id),
            )

            return index

        except Exception as exc:
            self.logger.error(
                "create_versioned_index_failed",
                document_id=document_id,
                version_id=version_id,
                index_type=index_type,
                error=str(exc),
                exc_info=True,
            )
            raise

    async def garbage_collect_indexes(
        self,
        older_than_days: int = 30,
        keep_count_per_document: int = 2,
    ) -> dict[str, Any]:
        """Garbage collect old and unused indexes.

        Args:
            older_than_days: Delete indexes older than this many days
            keep_count_per_document: Keep this many recent indexes per document

        Returns:
            Dict with garbage collection results
        """
        try:
            self.logger.info(
                "garbage_collect_started",
                org_id=self.org_id,
                older_than_days=older_than_days,
                keep_count_per_document=keep_count_per_document,
            )

            cutoff_date = datetime.now() - timedelta(days=older_than_days)

            # Find old indexes
            result = await self.session.execute(
                select(SearchIndex).where(
                    and_(
                        SearchIndex.org_id == uuid.UUID(self.org_id),
                        SearchIndex.created_at < cutoff_date,
                        SearchIndex.index_status == "superseded",
                    )
                )
            )
            old_indexes = result.scalars().all()

            deleted_count = 0
            for index in old_indexes:
                try:
                    await self.delete_index(str(index.id), hard_delete=True)
                    deleted_count += 1
                except Exception as exc:
                    self.logger.warning(
                        "garbage_collect_index_failed",
                        index_id=str(index.id),
                        error=str(exc),
                    )

            self.logger.info(
                "garbage_collect_completed",
                org_id=self.org_id,
                deleted_count=deleted_count,
            )

            return {
                "org_id": self.org_id,
                "deleted_count": deleted_count,
                "older_than_days": older_than_days,
            }

        except Exception as exc:
            self.logger.error(
                "garbage_collect_failed",
                org_id=self.org_id,
                error=str(exc),
                exc_info=True,
            )
            raise

    async def get_index_status(
        self,
        document_id: str,
        version_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """Get comprehensive indexing status for a document.

        Args:
            document_id: Document ID
            version_id: Optional version ID

        Returns:
            Dict with indexing status
        """
        try:
            # Get all indexes for document
            query = select(SearchIndex).where(
                and_(
                    SearchIndex.org_id == uuid.UUID(self.org_id),
                    SearchIndex.document_id == uuid.UUID(document_id),
                )
            )

            if version_id:
                query = query.where(SearchIndex.version_id == uuid.UUID(version_id))

            result = await self.session.execute(query)
            indexes = result.scalars().all()

            # Get chunk and embedding counts
            chunks_result = await self.session.execute(
                select(func.count(DocumentChunk.id)).where(
                    and_(
                        DocumentChunk.org_id == uuid.UUID(self.org_id),
                        DocumentChunk.document_id == uuid.UUID(document_id),
                    )
                )
            )
            chunk_count = chunks_result.scalar() or 0

            embeddings_result = await self.session.execute(
                select(func.count(Embedding.id)).where(
                    and_(
                        Embedding.org_id == uuid.UUID(self.org_id),
                        Embedding.status == "active",
                    )
                ).join(
                    DocumentChunk, Embedding.chunk_id == DocumentChunk.id
                ).where(
                    DocumentChunk.document_id == uuid.UUID(document_id)
                )
            )
            embedding_count = embeddings_result.scalar() or 0

            # Calculate progress
            total_indexes = len(indexes)
            active_indexes = sum(1 for idx in indexes if idx.index_status == "active")
            progress_percentage = (active_indexes / total_indexes * 100) if total_indexes > 0 else 0

            return {
                "document_id": document_id,
                "version_id": version_id,
                "chunk_count": chunk_count,
                "embedding_count": embedding_count,
                "total_indexes": total_indexes,
                "active_indexes": active_indexes,
                "progress_percentage": progress_percentage,
                "indexes": [
                    {
                        "index_type": idx.index_type,
                        "index_status": idx.index_status,
                        "chunk_count": idx.chunk_count,
                        "vector_count": idx.vector_count,
                        "indexed_at": idx.indexed_at.isoformat() if idx.indexed_at else None,
                    }
                    for idx in indexes
                ],
            }

        except Exception as exc:
            self.logger.error(
                "get_index_status_failed",
                document_id=document_id,
                error=str(exc),
                exc_info=True,
            )
            raise

    async def _get_existing_index(
        self,
        document_id: str,
        version_id: Optional[str],
        index_type: str,
    ) -> Optional[SearchIndex]:
        """Get existing index for document/version/type.

        Args:
            document_id: Document ID
            version_id: Optional version ID
            index_type: Index type

        Returns:
            Existing SearchIndex or None
        """
        query = select(SearchIndex).where(
            and_(
                SearchIndex.org_id == uuid.UUID(self.org_id),
                SearchIndex.document_id == uuid.UUID(document_id),
                SearchIndex.index_type == index_type,
            )
        )

        if version_id:
            query = query.where(SearchIndex.version_id == uuid.UUID(version_id))

        result = await self.session.execute(query)
        return result.scalar_one_or_none()


class IndexHealthMonitor:
    """Monitor index health and performance."""

    def __init__(self, session: AsyncSession, org_id: str):
        self.session = session
        self.org_id = org_id
        self.logger = get_logger(__name__)

    async def get_health_metrics(
        self,
        document_id: Optional[str] = None,
        time_range_hours: int = 24,
    ) -> dict[str, Any]:
        """Get health metrics for indexes.

        Args:
            document_id: Optional document ID to filter
            time_range_hours: Time range for metrics in hours

        Returns:
            Dict with health metrics
        """
        try:
            cutoff_time = datetime.now() - timedelta(hours=time_range_hours)

            # Get recent metrics
            query = select(IndexMetric).where(
                and_(
                    IndexMetric.org_id == uuid.UUID(self.org_id),
                    IndexMetric.collected_at >= cutoff_time,
                )
            )

            if document_id:
                query = query.where(IndexMetric.document_id == uuid.UUID(document_id))

            result = await self.session.execute(query)
            metrics = result.scalars().all()

            # Aggregate metrics by type
            metric_groups: dict[str, list[Decimal]] = {}
            for metric in metrics:
                if metric.metric_type not in metric_groups:
                    metric_groups[metric.metric_type] = []
                metric_groups[metric.metric_type].append(metric.metric_value)

            # Calculate statistics
            health_metrics = {}
            for metric_type, values in metric_groups.items():
                if values:
                    health_metrics[metric_type] = {
                        "avg": float(sum(values) / len(values)),
                        "min": float(min(values)),
                        "max": float(max(values)),
                        "count": len(values),
                    }

            # Get index status
            index_query = select(SearchIndex).where(
                SearchIndex.org_id == uuid.UUID(self.org_id)
            )

            if document_id:
                index_query = index_query.where(
                    SearchIndex.document_id == uuid.UUID(document_id)
                )

            index_result = await self.session.execute(index_query)
            indexes = index_result.scalars().all()

            health_metrics["index_status"] = {
                "total": len(indexes),
                "active": sum(1 for idx in indexes if idx.index_status == "active"),
                "building": sum(1 for idx in indexes if idx.index_status == "building"),
                "stale": sum(1 for idx in indexes if idx.index_status == "stale"),
                "failed": sum(1 for idx in indexes if idx.index_status == "failed"),
            }

            return health_metrics

        except Exception as exc:
            self.logger.error(
                "get_health_metrics_failed",
                org_id=self.org_id,
                document_id=document_id,
                error=str(exc),
                exc_info=True,
            )
            raise

    async def detect_stale_indexes(
        self,
        stale_threshold_hours: int = 48,
    ) -> list[str]:
        """Detect indexes that haven't been updated recently.

        Args:
            stale_threshold_hours: Hours since last update to consider stale

        Returns:
            List of stale index IDs
        """
        try:
            cutoff_time = datetime.now() - timedelta(hours=stale_threshold_hours)

            result = await self.session.execute(
                select(SearchIndex.id).where(
                    and_(
                        SearchIndex.org_id == uuid.UUID(self.org_id),
                        SearchIndex.index_status == "active",
                        SearchIndex.updated_at < cutoff_time,
                    )
                )
            )
            stale_indexes = result.scalars().all()

            return [str(idx_id) for idx_id in stale_indexes]

        except Exception as exc:
            self.logger.error(
                "detect_stale_indexes_failed",
                org_id=self.org_id,
                error=str(exc),
                exc_info=True,
            )
            raise