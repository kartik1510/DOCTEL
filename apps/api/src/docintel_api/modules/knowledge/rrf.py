"""Reciprocal Rank Fusion (RRF) for hybrid retrieval.

Sprint 5: Fuse BM25 and vector search results using RRF algorithm.
"""

from __future__ import annotations

from typing import Any, Optional
from dataclasses import dataclass
from collections import defaultdict

from docintel_api.kernel.log import get_logger

logger = get_logger(__name__)


@dataclass
class FusedResult:
    """Result from rank fusion."""
    
    chunk_id: str
    document_id: str
    content: str
    chunk_type: str
    page_number: Optional[int]
    section: Optional[str]
    heading_path: list[str]
    bm25_score: Optional[float]
    vector_score: Optional[float]
    fused_score: float
    bm25_rank: Optional[int]
    vector_rank: Optional[int]
    metadata: dict[str, Any]


class ReciprocalRankFusion:
    """Implements Reciprocal Rank Fusion for hybrid search.
    
    Combines results from multiple retrieval methods (BM25, vector)
    using the RRF algorithm to improve ranking quality.
    
    RRF formula: score = Σ(1 / (k + rank_i))
    where k is a constant (default: 60) and rank_i is the rank in method i.
    """
    
    def __init__(self, config: Optional[dict[str, Any]] = None):
        """Initialize RRF fusion.
        
        Args:
            config: Configuration options
        """
        self.config = config or {}
        self.logger = get_logger(__name__)
        
        # RRF parameters
        self.k_constant = self.config.get("k_constant", 60)
        self.enable_score_normalization = self.config.get(
            "enable_score_normalization", True
        )
        self.min_results_from_each = self.config.get(
            "min_results_from_each", 5
        )
    
    def fuse_results(
        self,
        bm25_results: list[dict[str, Any]],
        vector_results: list[dict[str, Any]],
    ) -> list[FusedResult]:
        """Fuse BM25 and vector search results using RRF.
        
        Args:
            bm25_results: Results from BM25 search
            vector_results: Results from vector search
            
        Returns:
            List of fused results sorted by fused score
        """
        self.logger.info(
            "rrf_fusion_started",
            bm25_count=len(bm25_results),
            vector_count=len(vector_results),
            k_constant=self.k_constant,
        )
        
        # Create rank dictionaries
        bm25_ranks = {
            result['chunk_id']: rank + 1
            for rank, result in enumerate(bm25_results)
        }
        
        vector_ranks = {
            result['chunk_id']: rank + 1
            for rank, result in enumerate(vector_results)
        }
        
        # Create lookup dictionaries for metadata
        bm25_lookup = {result['chunk_id']: result for result in bm25_results}
        vector_lookup = {result['chunk_id']: result for result in vector_results}
        
        # Get all unique chunk IDs
        all_chunk_ids = set(bm25_ranks.keys()) | set(vector_ranks.keys())
        
        # Calculate RRF scores for each chunk
        fused_results = []
        
        for chunk_id in all_chunk_ids:
            # Get ranks (use large number if not present in a result set)
            bm25_rank = bm25_ranks.get(chunk_id, len(bm25_results) + self.k_constant)
            vector_rank = vector_ranks.get(chunk_id, len(vector_results) + self.k_constant)
            
            # Calculate RRF score
            rrf_score = (1 / (self.k_constant + bm25_rank)) + \
                       (1 / (self.k_constant + vector_rank))
            
            # Get metadata from whichever result set has it
            bm25_result = bm25_lookup.get(chunk_id)
            vector_result = vector_lookup.get(chunk_id)
            
            # Use bm25_result as primary, fall back to vector_result
            primary_result = bm25_result or vector_result
            
            if primary_result:
                # Normalize scores if enabled
                bm25_score = None
                vector_score = None
                
                if self.enable_score_normalization:
                    if bm25_result and 'bm25_score' in bm25_result:
                        bm25_score = self._normalize_score(
                            bm25_result['bm25_score'],
                            [r['bm25_score'] for r in bm25_results if 'bm25_score' in r]
                        )
                    if vector_result and 'vector_score' in vector_result:
                        vector_score = self._normalize_score(
                            vector_result['vector_score'],
                            [r['vector_score'] for r in vector_results if 'vector_score' in r]
                        )
                else:
                    bm25_score = bm25_result.get('bm25_score') if bm25_result else None
                    vector_score = vector_result.get('vector_score') if vector_result else None
                
                fused_result = FusedResult(
                    chunk_id=chunk_id,
                    document_id=primary_result['document_id'],
                    content=primary_result['content'],
                    chunk_type=primary_result.get('chunk_type', 'text'),
                    page_number=primary_result.get('page_number'),
                    section=primary_result.get('section'),
                    heading_path=primary_result.get('heading_path', []),
                    bm25_score=bm25_score,
                    vector_score=vector_score,
                    fused_score=rrf_score,
                    bm25_rank=bm25_ranks.get(chunk_id),
                    vector_rank=vector_ranks.get(chunk_id),
                    metadata=primary_result.get('metadata', {}),
                )
                
                fused_results.append(fused_result)
        
        # Sort by fused score (descending)
        fused_results.sort(key=lambda x: x.fused_score, reverse=True)
        
        self.logger.info(
            "rrf_fusion_completed",
            total_unique_chunks=len(all_chunk_ids),
            fused_results_count=len(fused_results),
            top_score=fused_results[0].fused_score if fused_results else 0,
        )
        
        return fused_results
    
    def fuse_multiple_results(
        self,
        result_sets: dict[str, list[dict[str, Any]]],
    ) -> list[FusedResult]:
        """Fuse results from multiple retrieval methods.
        
        Args:
            result_sets: Dictionary of method_name -> results
            
        Returns:
            List of fused results sorted by fused score
        """
        self.logger.info(
            "rrf_multi_fusion_started",
            methods=list(result_sets.keys()),
            method_counts={k: len(v) for k, v in result_sets.items()},
        )
        
        # Create rank dictionaries for each method
        method_ranks = {}
        method_lookups = {}
        
        for method_name, results in result_sets.items():
            method_ranks[method_name] = {
                result['chunk_id']: rank + 1
                for rank, result in enumerate(results)
            }
            method_lookups[method_name] = {
                result['chunk_id']: result
                for result in results
            }
        
        # Get all unique chunk IDs
        all_chunk_ids = set()
        for ranks in method_ranks.values():
            all_chunk_ids.update(ranks.keys())
        
        # Calculate RRF scores for each chunk
        fused_results = []
        
        for chunk_id in all_chunk_ids:
            rrf_score = 0.0
            method_scores = {}
            
            for method_name, ranks in method_ranks.items():
                rank = ranks.get(chunk_id, len(result_sets[method_name]) + self.k_constant)
                method_score = 1 / (self.k_constant + rank)
                rrf_score += method_score
                method_scores[method_name] = method_score
            
            # Get primary result (first method that has this chunk)
            primary_result = None
            for method_name, lookup in method_lookups.items():
                if chunk_id in lookup:
                    primary_result = lookup[chunk_id]
                    break
            
            if primary_result:
                fused_result = FusedResult(
                    chunk_id=chunk_id,
                    document_id=primary_result['document_id'],
                    content=primary_result['content'],
                    chunk_type=primary_result.get('chunk_type', 'text'),
                    page_number=primary_result.get('page_number'),
                    section=primary_result.get('section'),
                    heading_path=primary_result.get('heading_path', []),
                    bm25_score=method_scores.get('bm25'),
                    vector_score=method_scores.get('vector'),
                    fused_score=rrf_score,
                    bm25_rank=method_ranks.get('bm25', {}).get(chunk_id),
                    vector_rank=method_ranks.get('vector', {}).get(chunk_id),
                    metadata=primary_result.get('metadata', {}),
                )
                
                fused_results.append(fused_result)
        
        # Sort by fused score (descending)
        fused_results.sort(key=lambda x: x.fused_score, reverse=True)
        
        self.logger.info(
            "rrf_multi_fusion_completed",
            total_methods=len(result_sets),
            total_unique_chunks=len(all_chunk_ids),
            fused_results_count=len(fused_results),
        )
        
        return fused_results
    
    def _normalize_score(
        self,
        score: float,
        all_scores: list[float],
    ) -> float:
        """Normalize score to [0, 1] range.
        
        Args:
            score: Score to normalize
            all_scores: All scores from the result set
            
        Returns:
            Normalized score
        """
        if not all_scores:
            return 0.0
        
        max_score = max(all_scores)
        min_score = min(all_scores)
        
        if max_score == min_score:
            return 0.5  # All scores equal, return middle value
        
        return (score - min_score) / (max_score - min_score)
    
    def get_top_k(
        self,
        fused_results: list[FusedResult],
        k: int = 10,
    ) -> list[FusedResult]:
        """Get top-k results from fused results.
        
        Args:
            fused_results: Fused results
            k: Number of top results to return
            
        Returns:
            Top-k fused results
        """
        return fused_results[:k]