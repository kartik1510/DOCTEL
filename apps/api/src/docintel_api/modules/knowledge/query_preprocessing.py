"""Query preprocessing and normalization.

Sprint 5: Query preprocessing pipeline for hybrid retrieval.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Optional
from dataclasses import dataclass
from datetime import datetime

from docintel_api.kernel.log import get_logger

logger = get_logger(__name__)


@dataclass
class QueryPreprocessingResult:
    """Result of query preprocessing."""
    
    original_query: str
    normalized_query: str
    language: Optional[str]
    corrections_made: list[str]
    synonyms_added: list[str]
    processing_time_ms: float
    metadata: dict[str, Any]


class QueryPreprocessor:
    """Preprocesses queries for retrieval.
    
    Performs normalization, language detection, typo correction,
    and synonym expansion to improve retrieval quality.
    """
    
    def __init__(self, config: Optional[dict[str, Any]] = None):
        """Initialize query preprocessor.
        
        Args:
            config: Configuration options
        """
        self.config = config or {}
        self.logger = get_logger(__name__)
        
        # Load configuration
        self.enable_typo_correction = self.config.get("enable_typo_correction", True)
        self.enable_synonym_expansion = self.config.get("enable_synonym_expansion", True)
        self.enable_language_detection = self.config.get("enable_language_detection", True)
        
        # Simple synonym mapping (can be expanded)
        self.synonyms = {
            "ai": ["artificial intelligence", "machine learning"],
            "ml": ["machine learning"],
            "dl": ["deep learning"],
            "nlp": ["natural language processing"],
            "cv": ["computer vision"],
            "api": ["application programming interface"],
            "db": ["database"],
            "sql": ["structured query language"],
            "http": ["hypertext transfer protocol"],
            "https": ["hypertext transfer protocol secure"],
        }
        
    async def preprocess_query(
        self,
        query: str,
        user_id: Optional[str] = None,
    ) -> QueryPreprocessingResult:
        """Preprocess a query for retrieval.
        
        Args:
            query: Original user query
            user_id: Optional user ID for personalization
            
        Returns:
            QueryPreprocessingResult with normalized query and metadata
        """
        start_time = datetime.now()
        corrections_made = []
        synonyms_added = []
        
        self.logger.info("query_preprocessing_started", query=query[:100])
        
        # Step 1: Normalize query
        normalized = self._normalize_query(query)
        
        # Step 2: Language detection
        language = None
        if self.enable_language_detection:
            language = self._detect_language(normalized)
        
        # Step 3: Typo correction
        if self.enable_typo_correction:
            normalized, typos = self._correct_typos(normalized)
            corrections_made.extend(typos)
        
        # Step 4: Synonym expansion
        if self.enable_synonym_expansion:
            normalized, synonyms = self._expand_synonyms(normalized)
            synonyms_added.extend(synonyms)
        
        processing_time = (datetime.now() - start_time).total_seconds() * 1000
        
        result = QueryPreprocessingResult(
            original_query=query,
            normalized_query=normalized,
            language=language,
            corrections_made=corrections_made,
            synonyms_added=synonyms_added,
            processing_time_ms=processing_time,
            metadata={
                "user_id": user_id,
                "original_length": len(query),
                "normalized_length": len(normalized),
                "processing_steps": [
                    "normalization",
                    "language_detection" if self.enable_language_detection else None,
                    "typo_correction" if self.enable_typo_correction else None,
                    "synonym_expansion" if self.enable_synonym_expansion else None,
                ],
            }
        )
        
        self.logger.info(
            "query_preprocessing_completed",
            original_length=len(query),
            normalized_length=len(normalized),
            processing_time_ms=processing_time,
            corrections_count=len(corrections_made),
            synonyms_count=len(synonyms_added),
        )
        
        return result
    
    def _normalize_query(self, query: str) -> str:
        """Normalize query text.
        
        Args:
            query: Original query text
            
        Returns:
            Normalized query text
        """
        # Unicode normalization
        normalized = unicodedata.normalize("NFKC", query)
        
        # Convert to lowercase
        normalized = normalized.lower()
        
        # Remove excessive whitespace
        normalized = re.sub(r"\s+", " ", normalized)
        
        # Remove special characters but keep word boundaries
        normalized = re.sub(r"[^\w\s\-.,;:!?']", " ", normalized)
        
        # Trim whitespace
        normalized = normalized.strip()
        
        return normalized
    
    def _detect_language(self, query: str) -> Optional[str]:
        """Detect query language.
        
        Simple language detection based on character patterns.
        In production, use a proper language detection library.
        
        Args:
            query: Normalized query text
            
        Returns:
            Detected language code (e.g., 'en', 'es') or None
        """
        # Simple heuristic: check for non-ASCII characters
        if not query:
            return None
        
        # Count non-ASCII characters
        non_ascii = sum(1 for char in query if ord(char) > 127)
        
        # If more than 30% non-ASCII, likely non-English
        if non_ascii / len(query) > 0.3:
            # In production, use proper language detection
            return "unknown"
        
        return "en"
    
    def _correct_typos(self, query: str) -> tuple[str, list[str]]:
        """Correct typos in query.
        
        Simple typo correction using common patterns.
        In production, use a proper spell checker.
        
        Args:
            query: Normalized query text
            
        Returns:
            Tuple of (corrected query, list of corrections made)
        """
        corrections = []
        
        # Common typo corrections
        typo_map = {
            "teh": "the",
            "dont": "don't",
            "wont": "won't",
            "cant": "can't",
            "shoudl": "should",
            "becuase": "because",
            "recieve": "receive",
            "occured": "occurred",
            "seperate": "separate",
            "definately": "definitely",
            "maintainance": "maintenance",
            "begining": "beginning",
        }
        
        words = query.split()
        corrected_words = []
        
        for word in words:
            if word in typo_map:
                corrections.append(f"{word} → {typo_map[word]}")
                corrected_words.append(typo_map[word])
            else:
                corrected_words.append(word)
        
        corrected_query = " ".join(corrected_words)
        return corrected_query, corrections
    
    def _expand_synonyms(self, query: str) -> tuple[str, list[str]]:
        """Expand synonyms in query.
        
        Args:
            query: Normalized query text
            
        Returns:
            Tuple of (expanded query, list of synonyms added)
        """
        added_synonyms = []
        words = query.split()
        expanded_words = []
        
        for word in words:
            expanded_words.append(word)
            
            # Check for synonyms
            if word in self.synonyms:
                for synonym in self.synonyms[word]:
                    added_synonyms.append(f"{word} → {synonym}")
                    expanded_words.append(synonym)
        
        expanded_query = " ".join(expanded_words)
        return expanded_query, added_synonyms