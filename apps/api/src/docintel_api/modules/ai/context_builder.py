"""Context Builder.

Implements context assembly from retrieved chunks including:
- Retrieved chunk ordering
- Context deduplication
- Token budgeting
- Chunk prioritization
- Metadata preservation
- Citation mapping
- Context compression

Per Sprint 6 requirements.
"""

from __future__ import annotations

import logging
import hashlib
import uuid
from dataclasses import dataclass, field
from typing import Any, Optional

# Import token budget manager directly to avoid circular dependencies
import sys
import os
sys.path.insert(0, os.path.dirname(__file__))
from token_budget import TokenBudgetManager

logger = logging.getLogger(__name__)


@dataclass
class ProcessedChunk:
    """A processed document chunk for context building."""

    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_version_id: Optional[uuid.UUID]
    text: str
    page_number: Optional[int]
    metadata: dict[str, Any]
    relevance_score: float
    original_position: int
    checksum: str
    is_duplicate: bool = False
    is_compressed: bool = False


@dataclass
class BuiltContext:
    """Result of context building."""

    chunks: list[ProcessedChunk]
    total_tokens: int
    total_chunks: int
    deduplication_count: int
    compression_ratio: float
    metadata_preserved: bool
    citation_mapping: dict[str, list[str]]
    context_metadata: dict[str, Any]


class ContextBuilder:
    """Builds optimized context from retrieved chunks.

    Processes retrieved document chunks to create an optimal context
    for AI generation while managing token budgets and preserving metadata.
    """

    def __init__(self, token_budget_manager: Optional[TokenBudgetManager] = None):
        """Initialize the context builder.

        Args:
            token_budget_manager: Token budget manager for optimization
        """
        self.token_budget_manager = token_budget_manager or TokenBudgetManager()

    def build_context(
        self,
        retrieved_chunks: list[dict[str, Any]],
        max_tokens: int,
        model_name: Optional[str] = None,
        prioritize_by_relevance: bool = True,
        preserve_metadata: bool = True,
        enable_compression: bool = True,
        min_chunk_length: int = 50,
    ) -> BuiltContext:
        """Build optimized context from retrieved chunks.

        Args:
            retrieved_chunks: Raw retrieved chunks from search
            max_tokens: Maximum tokens for context
            model_name: Model name for token counting
            prioritize_by_relevance: Whether to prioritize by relevance score
            preserve_metadata: Whether to preserve chunk metadata
            enable_compression: Whether to enable context compression
            min_chunk_length: Minimum length for chunks to include

        Returns:
            BuiltContext with processed and optimized chunks
        """
        # Step 1: Process chunks
        processed_chunks = self._process_chunks(
            retrieved_chunks,
            preserve_metadata,
        )

        # Step 2: Deduplicate chunks
        deduplicated_chunks, dedup_count = self._deduplicate_chunks(processed_chunks)

        # Step 3: Order chunks
        ordered_chunks = self._order_chunks(
            deduplicated_chunks,
            prioritize_by_relevance,
        )

        # Step 4: Filter by length
        filtered_chunks = self._filter_chunks_by_length(
            ordered_chunks,
            min_chunk_length,
        )

        # Step 5: Compress if needed
        if enable_compression:
            compressed_chunks, compression_ratio = self._compress_chunks(
                filtered_chunks,
                max_tokens,
                model_name,
            )
        else:
            compressed_chunks = filtered_chunks
            compression_ratio = 1.0

        # Step 6: Create citation mapping
        citation_mapping = self._create_citation_mapping(compressed_chunks)

        # Calculate total tokens
        total_tokens = sum(
            self.token_budget_manager.count_tokens(chunk.text, model_name).total_tokens
            for chunk in compressed_chunks
        )

        return BuiltContext(
            chunks=compressed_chunks,
            total_tokens=total_tokens,
            total_chunks=len(compressed_chunks),
            deduplication_count=dedup_count,
            compression_ratio=compression_ratio,
            metadata_preserved=preserve_metadata,
            citation_mapping=citation_mapping,
            context_metadata={
                "original_chunk_count": len(retrieved_chunks),
                "processed_chunk_count": len(processed_chunks),
                "deduplicated_chunk_count": len(deduplicated_chunks),
                "final_chunk_count": len(compressed_chunks),
                "max_tokens": max_tokens,
                "actual_tokens": total_tokens,
                "model_name": model_name,
            },
        )

    def _process_chunks(
        self,
        chunks: list[dict[str, Any]],
        preserve_metadata: bool,
    ) -> list[ProcessedChunk]:
        """Process raw chunks into ProcessedChunk objects.

        Args:
            chunks: Raw retrieved chunks
            preserve_metadata: Whether to preserve metadata

        Returns:
            List of processed chunks
        """
        processed = []
        for idx, chunk in enumerate(chunks):
            try:
                processed_chunk = ProcessedChunk(
                    chunk_id=uuid.UUID(chunk["chunk_id"]),
                    document_id=uuid.UUID(chunk["document_id"]),
                    document_version_id=uuid.UUID(chunk["document_version_id"]) if chunk.get("document_version_id") else None,
                    text=chunk.get("text", ""),
                    page_number=chunk.get("page_number"),
                    metadata=chunk.get("metadata", {}) if preserve_metadata else {},
                    relevance_score=chunk.get("relevance_score", chunk.get("score", 0.0)),
                    original_position=idx,
                    checksum=self._calculate_checksum(chunk.get("text", "")),
                )
                processed.append(processed_chunk)
            except (KeyError, ValueError) as e:
                logger.warning(f"Skipping invalid chunk at position {idx}: {e}")
                continue

        return processed

    def _calculate_checksum(self, text: str) -> str:
        """Calculate checksum for deduplication.

        Args:
            text: Text to calculate checksum for

        Returns:
            Checksum string
        """
        return hashlib.sha256(text.encode()).hexdigest()

    def _deduplicate_chunks(
        self, chunks: list[ProcessedChunk]
    ) -> tuple[list[ProcessedChunk], int]:
        """Remove duplicate chunks based on content checksum.

        Args:
            chunks: Processed chunks to deduplicate

        Returns:
            Tuple of (deduplicated_chunks, duplicate_count)
        """
        seen_checksums = set()
        unique_chunks = []
        duplicate_count = 0

        for chunk in chunks:
            if chunk.checksum not in seen_checksums:
                seen_checksums.add(chunk.checksum)
                unique_chunks.append(chunk)
            else:
                # Mark as duplicate for reference
                chunk.is_duplicate = True
                duplicate_count += 1

        return unique_chunks, duplicate_count

    def _order_chunks(
        self,
        chunks: list[ProcessedChunk],
        prioritize_by_relevance: bool,
    ) -> list[ProcessedChunk]:
        """Order chunks for optimal context.

        Args:
            chunks: Chunks to order
            prioritize_by_relevance: Whether to prioritize by relevance score

        Returns:
            Ordered list of chunks
        """
        if prioritize_by_relevance:
            # Sort by relevance score (descending), then by original position
            return sorted(
                chunks,
                key=lambda x: (-x.relevance_score, x.original_position)
            )
        else:
            # Keep original order (typically by document/page)
            return sorted(chunks, key=lambda x: x.original_position)

    def _filter_chunks_by_length(
        self,
        chunks: list[ProcessedChunk],
        min_length: int,
    ) -> list[ProcessedChunk]:
        """Filter chunks by minimum length.

        Args:
            chunks: Chunks to filter
            min_length: Minimum character length

        Returns:
            Filtered list of chunks
        """
        return [
            chunk for chunk in chunks
            if len(chunk.text.strip()) >= min_length
        ]

    def _compress_chunks(
        self,
        chunks: list[ProcessedChunk],
        max_tokens: int,
        model_name: Optional[str] = None,
    ) -> tuple[list[ProcessedChunk], float]:
        """Compress chunks to fit within token budget.

        Args:
            chunks: Chunks to compress
            max_tokens: Maximum tokens allowed
            model_name: Model name for token counting

        Returns:
            Tuple of (compressed_chunks, compression_ratio)
        """
        current_tokens = 0
        compressed_chunks = []

        for chunk in chunks:
            chunk_tokens = self.token_budget_manager.count_tokens(chunk.text, model_name).total_tokens

            if current_tokens + chunk_tokens <= max_tokens:
                compressed_chunks.append(chunk)
                current_tokens += chunk_tokens
            else:
                # Try to fit a partial chunk
                remaining_tokens = max_tokens - current_tokens
                if remaining_tokens > 0:
                    partial_chunk = self._create_partial_chunk(chunk, remaining_tokens, model_name)
                    if partial_chunk:
                        compressed_chunks.append(partial_chunk)
                        current_tokens += self.token_budget_manager.count_tokens(partial_chunk.text, model_name).total_tokens
                break

        # Calculate compression ratio
        original_tokens = sum(
            self.token_budget_manager.count_tokens(chunk.text, model_name).total_tokens
            for chunk in chunks
        )
        compression_ratio = current_tokens / original_tokens if original_tokens > 0 else 1.0

        return compressed_chunks, compression_ratio

    def _create_partial_chunk(
        self,
        chunk: ProcessedChunk,
        max_tokens: int,
        model_name: Optional[str] = None,
    ) -> Optional[ProcessedChunk]:
        """Create a partial chunk to fit remaining token budget.

        Args:
            chunk: Original chunk to compress
            max_tokens: Maximum tokens for partial chunk
            model_name: Model name for token counting

        Returns:
            Partial chunk or None if too small
        """
        chunk_tokens = self.token_budget_manager.count_tokens(chunk.text, model_name).total_tokens
        ratio = max_tokens / chunk_tokens

        if ratio < 0.1:  # Less than 10% of original
            return None

        partial_length = int(len(chunk.text) * ratio)
        partial_text = chunk.text[:partial_length]

        # Ensure we don't cut in the middle of a word
        if partial_length < len(chunk.text):
            last_space = partial_text.rfind(' ')
            if last_space > partial_length * 0.8:  # If we can keep 80%+
                partial_text = partial_text[:last_space]

        if len(partial_text) < 50:  # Minimum meaningful length
            return None

        partial_chunk = ProcessedChunk(
            chunk_id=chunk.chunk_id,
            document_id=chunk.document_id,
            document_version_id=chunk.document_version_id,
            text=partial_text,
            page_number=chunk.page_number,
            metadata=chunk.metadata.copy(),
            relevance_score=chunk.relevance_score,
            original_position=chunk.original_position,
            checksum=chunk.checksum,  # Keep original checksum
            is_duplicate=chunk.is_duplicate,
            is_compressed=True,
        )

        return partial_chunk

    def _create_citation_mapping(
        self, chunks: list[ProcessedChunk]
    ) -> dict[str, list[str]]:
        """Create mapping from chunks to citation references.

        Args:
            chunks: Processed chunks

        Returns:
            Citation mapping dictionary
        """
        mapping = {}
        for idx, chunk in enumerate(chunks, 1):
            chunk_key = str(chunk.chunk_id)
            citations = []
            citations.append(f"Source {idx}")
            if chunk.page_number:
                citations.append(f"Page {chunk.page_number}")
            if chunk.document_version_id:
                citations.append(f"Version {chunk.document_version_id}")
            mapping[chunk_key] = citations
        return mapping

    def get_context_summary(self, built_context: BuiltContext) -> str:
        """Get a summary of the built context.

        Args:
            built_context: Built context to summarize

        Returns:
            Summary string
        """
        summary_parts = [
            f"Total chunks: {built_context.total_chunks}",
            f"Total tokens: {built_context.total_tokens}",
            f"Duplicates removed: {built_context.deduplication_count}",
            f"Compression ratio: {built_context.compression_ratio:.2%}",
            f"Metadata preserved: {built_context.metadata_preserved}",
        ]

        # Document diversity
        doc_ids = {chunk.document_id for chunk in built_context.chunks}
        summary_parts.append(f"Unique documents: {len(doc_ids)}")

        # Page coverage
        pages = {chunk.page_number for chunk in built_context.chunks if chunk.page_number}
        summary_parts.append(f"Pages covered: {len(pages)}")

        # Relevance statistics
        relevance_scores = [chunk.relevance_score for chunk in built_context.chunks]
        if relevance_scores:
            avg_relevance = sum(relevance_scores) / len(relevance_scores)
            max_relevance = max(relevance_scores)
            summary_parts.append(f"Avg relevance: {avg_relevance:.2f}")
            summary_parts.append(f"Max relevance: {max_relevance:.2f}")

        return " | ".join(summary_parts)

    def export_context_for_llm(
        self, built_context: BuiltContext
    ) -> list[dict[str, Any]]:
        """Export context in format suitable for LLM consumption.

        Args:
            built_context: Built context to export

        Returns:
            List of context items for LLM
        """
        export_data = []
        for idx, chunk in enumerate(built_context.chunks, 1):
            item = {
                "source_id": idx,
                "chunk_id": str(chunk.chunk_id),
                "document_id": str(chunk.document_id),
                "text": chunk.text,
                "relevance_score": chunk.relevance_score,
            }
            if chunk.page_number:
                item["page_number"] = chunk.page_number
            if chunk.document_version_id:
                item["document_version_id"] = str(chunk.document_version_id)
            if chunk.metadata:
                item["metadata"] = chunk.metadata

            export_data.append(item)

        return export_data