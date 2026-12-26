"""Context compression for optimized retrieval results.

Sprint 5: Compress retrieval results to optimize token usage while preserving key information.
"""

from __future__ import annotations

from typing import Any, Optional
from dataclasses import dataclass
from collections import Counter
import re

from docintel_api.kernel.log import get_logger

logger = get_logger(__name__)


@dataclass
class CompressedResult:
    """Compressed retrieval result."""
    
    chunk_id: str
    document_id: str
    content: str
    compressed_content: str
    chunk_type: str
    section: Optional[str]
    heading_path: list[str]
    page_number: Optional[int]
    importance_score: float
    tokens_saved: int
    metadata: dict[str, Any]


class ContextCompressor:
    """Compresses retrieval results to optimize token usage.
    
    Implements:
    - Duplicate removal
    - Redundant chunk elimination
    - Token budget optimization
    - Section prioritization
    - Heading preservation
    """
    
    def __init__(self, config: Optional[dict[str, Any]] = None):
        """Initialize context compressor.
        
        Args:
            config: Configuration options
        """
        self.config = config or {}
        self.logger = get_logger(__name__)
        
        # Configuration
        self.max_tokens = self.config.get("max_tokens", 4000)
        self.enable_deduplication = self.config.get(
            "enable_deduplication", True
        )
        self.enable_redundancy_removal = self.config.get(
            "enable_redundancy_removal", True
        )
        self.enable_section_prioritization = self.config.get(
            "enable_section_prioritization", True
        )
        self.preserve_headings = self.config.get("preserve_headings", True)
        self.similarity_threshold = self.config.get(
            "similarity_threshold", 0.85
        )
    
    def compress(
        self,
        results: list[dict[str, Any]],
        query: Optional[str] = None,
    ) -> list[CompressedResult]:
        """Compress retrieval results.
        
        Args:
            results: Retrieval results to compress
            query: Original query for relevance scoring
            
        Returns:
            Compressed and deduplicated results
        """
        self.logger.info(
            "context_compression_started",
            results_count=len(results),
            max_tokens=self.max_tokens,
        )
        
        if not results:
            return []
        
        # Step 1: Remove duplicates
        if self.enable_deduplication:
            results = self._remove_duplicates(results)
            self.logger.info("deduplication_completed", remaining_count=len(results))
        
        # Step 2: Remove redundant chunks
        if self.enable_redundancy_removal:
            results = self._remove_redundant_chunks(results)
            self.logger.info("redundancy_removal_completed", remaining_count=len(results))
        
        # Step 3: Calculate importance scores
        results = self._calculate_importance_scores(results, query)
        
        # Step 4: Prioritize sections
        if self.enable_section_prioritization:
            results = self._prioritize_sections(results)
        
        # Step 5: Compress content within token budget
        compressed_results = self._compress_to_token_budget(results)
        
        self.logger.info(
            "context_compression_completed",
            original_count=len(results),
            compressed_count=len(compressed_results),
            total_tokens_saved=sum(r.tokens_saved for r in compressed_results),
        )
        
        return compressed_results
    
    def _remove_duplicates(
        self,
        results: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Remove duplicate chunks based on content similarity.
        
        Args:
            results: Results to deduplicate
            
        Returns:
            Deduplicated results
        """
        seen_contents = set()
        unique_results = []
        
        for result in results:
            # Normalize content for comparison
            content_normalized = self._normalize_content(result['content'])
            
            # Check if we've seen this content
            is_duplicate = False
            for seen_content in seen_contents:
                similarity = self._calculate_similarity(content_normalized, seen_content)
                if similarity >= self.similarity_threshold:
                    is_duplicate = True
                    break
            
            if not is_duplicate:
                unique_results.append(result)
                seen_contents.add(content_normalized)
            else:
                self.logger.debug(
                    "duplicate_removed",
                    chunk_id=result['chunk_id'],
                )
        
        return unique_results
    
    def _remove_redundant_chunks(
        self,
        results: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Remove redundant chunks that overlap significantly.
        
        Args:
            results: Results to filter
            
        Returns:
            Results with redundant chunks removed
        """
        if len(results) <= 1:
            return results
        
        filtered_results = [results[0]]
        
        for current_result in results[1:]:
            is_redundant = False
            
            for kept_result in filtered_results:
                # Check if current chunk is contained within or overlaps significantly
                # with any kept chunk
                overlap_ratio = self._calculate_overlap_ratio(
                    current_result['content'],
                    kept_result['content']
                )
                
                if overlap_ratio >= self.similarity_threshold:
                    is_redundant = True
                    # Keep the one with higher score
                    current_score = current_result.get('fused_score', 0)
                    kept_score = kept_result.get('fused_score', 0)
                    
                    if current_score > kept_score:
                        filtered_results.remove(kept_result)
                        filtered_results.append(current_result)
                    
                    break
            
            if not is_redundant:
                filtered_results.append(current_result)
        
        return filtered_results
    
    def _calculate_importance_scores(
        self,
        results: list[dict[str, Any]],
        query: Optional[str],
    ) -> list[dict[str, Any]]:
        """Calculate importance scores for each result.
        
        Args:
            results: Results to score
            query: Original query for relevance
            
        Returns:
            Results with importance scores added
        """
        for result in results:
            # Base score from retrieval
            base_score = result.get('fused_score', result.get('reranked_score', 0.5))
            
            # Boost for sections (if available)
            section_boost = 0.0
            if result.get('section'):
                important_sections = ['introduction', 'conclusion', 'summary', 'overview']
                if result['section'].lower() in important_sections:
                    section_boost = 0.1
            
            # Boost for heading presence (if enabled)
            heading_boost = 0.0
            if self.preserve_headings and result.get('heading_path'):
                heading_boost = 0.05 * len(result['heading_path'])
            
            # Query relevance boost (if query provided)
            query_boost = 0.0
            if query:
                query_words = set(query.lower().split())
                content_words = set(result['content'].lower().split())
                overlap = len(query_words & content_words) / len(query_words) if query_words else 0
                query_boost = overlap * 0.1
            
            # Calculate final importance score
            importance_score = min(1.0, base_score + section_boost + heading_boost + query_boost)
            
            result['importance_score'] = importance_score
        
        # Sort by importance score
        results.sort(key=lambda x: x['importance_score'], reverse=True)
        
        return results
    
    def _prioritize_sections(
        self,
        results: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Prioritize results from important sections.
        
        Args:
            results: Results to prioritize
            
        Returns:
            Results with section-based prioritization applied
        """
        # Define section priority order
        section_priority = {
            'introduction': 1,
            'overview': 2,
            'summary': 3,
            'conclusion': 4,
            'key points': 5,
        }
        
        # Sort by section priority
        results.sort(
            key=lambda x: (
                section_priority.get((x.get('section') or '').lower(), 99),
                -x.get('importance_score', 0)
            )
        )
        
        return results
    
    def _compress_to_token_budget(
        self,
        results: list[dict[str, Any]],
    ) -> list[CompressedResult]:
        """Compress results to fit within token budget.
        
        Args:
            results: Results to compress
            
        Returns:
            Compressed results
        """
        compressed_results = []
        tokens_used = 0
        
        for result in results:
            if tokens_used >= self.max_tokens:
                break
            
            # Estimate token count
            content = result['content']
            token_count = self._estimate_tokens(content)
            
            # Compress content if needed
            if tokens_used + token_count > self.max_tokens:
                remaining_tokens = self.max_tokens - tokens_used
                compressed_content = self._truncate_content(content, remaining_tokens)
                actual_tokens = self._estimate_tokens(compressed_content)
            else:
                compressed_content = content
                actual_tokens = token_count
            
            # Calculate tokens saved
            tokens_saved = token_count - actual_tokens
            
            # Create compressed result
            compressed_result = CompressedResult(
                chunk_id=result['chunk_id'],
                document_id=result['document_id'],
                content=content,
                compressed_content=compressed_content,
                chunk_type=result['chunk_type'],
                section=result.get('section'),
                heading_path=result.get('heading_path', []),
                page_number=result.get('page_number'),
                importance_score=result.get('importance_score', 0.0),
                tokens_saved=tokens_saved,
                metadata=result.get('metadata', {}),
            )
            
            compressed_results.append(compressed_result)
            tokens_used += actual_tokens
        
        return compressed_results
    
    def _normalize_content(self, content: str) -> str:
        """Normalize content for comparison.
        
        Args:
            content: Content to normalize
            
        Returns:
            Normalized content
        """
        # Lowercase
        normalized = content.lower()
        
        # Remove extra whitespace
        normalized = re.sub(r'\s+', ' ', normalized)
        
        # Remove punctuation
        normalized = re.sub(r'[^\w\s]', '', normalized)
        
        return normalized.strip()
    
    def _calculate_similarity(self, text1: str, text2: str) -> float:
        """Calculate similarity between two texts.
        
        Args:
            text1: First text
            text2: Second text
            
        Returns:
            Similarity score in [0, 1]
        """
        words1 = set(text1.split())
        words2 = set(text2.split())
        
        if not words1 or not words2:
            return 0.0
        
        intersection = len(words1 & words2)
        union = len(words1 | words2)
        
        return intersection / union if union > 0 else 0.0
    
    def _calculate_overlap_ratio(self, text1: str, text2: str) -> float:
        """Calculate how much text1 overlaps with text2.
        
        Args:
            text1: First text (potentially contained in text2)
            text2: Second text (container)
            
        Returns:
            Overlap ratio in [0, 1]
        """
        if not text1 or not text2:
            return 0.0
        
        # Check if text1 is a substring of text2
        if text1 in text2:
            return len(text1) / len(text2)
        
        # Calculate word overlap
        words1 = text1.split()
        words2 = text2.split()
        
        if not words1:
            return 0.0
        
        # Count how many words from text1 appear in text2 in order
        matches = 0
        i = 0
        for word in words1:
            while i < len(words2) and words2[i] != word:
                i += 1
            if i < len(words2) and words2[i] == word:
                matches += 1
                i += 1
        
        return matches / len(words1)
    
    def _estimate_tokens(self, text: str) -> int:
        """Estimate token count for text.
        
        Args:
            text: Text to estimate tokens for
            
        Returns:
            Estimated token count
        """
        # Rough approximation: ~4 characters per token
        return max(1, len(text) // 4)
    
    def _truncate_content(self, content: str, max_tokens: int) -> str:
        """Truncate content to fit within token limit.
        
        Args:
            content: Content to truncate
            max_tokens: Maximum tokens allowed
            
        Returns:
            Truncated content
        """
        # Convert tokens to characters
        max_chars = max_tokens * 4
        
        if len(content) <= max_chars:
            return content
        
        # Preserve headings if possible
        if self.preserve_headings:
            # Find last complete sentence within limit
            truncated = content[:max_chars]
            last_period = truncated.rfind('.')
            if last_period > max_chars * 0.8:  # Keep if we're at least 80% there
                return content[:last_period + 1] + "..."
        
        return content[:max_chars] + "..."