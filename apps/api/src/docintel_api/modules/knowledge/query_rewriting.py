"""Query rewriting and intent classification.

Sprint 5: Analyze query intent and rewrite queries for better retrieval.
"""

from __future__ import annotations

import re
from typing import Any, Optional
from dataclasses import dataclass
from datetime import datetime
from enum import Enum

from docintel_api.kernel.log import get_logger

logger = get_logger(__name__)


class QueryIntent(Enum):
    """Classification of query intent."""
    
    FACTUAL = "factual"  # Seeking specific facts
    DEFINITIONAL = "definitional"  # Seeking definitions
    PROCEDURAL = "procedural"  # Seeking how-to information
    COMPARATIVE = "comparative"  # Comparing entities/concepts
    ANALYTICAL = "analytical"  # Seeking analysis or insights
    NAVIGATIONAL = "navigational"  # Finding specific documents
    EXPLORATORY = "exploratory"  # Broad topic exploration
    UNKNOWN = "unknown"


@dataclass
class QueryRewriteResult:
    """Result of query rewriting."""
    
    original_query: str
    rewritten_queries: list[str]
    primary_intent: QueryIntent
    intent_confidence: float
    expansion_terms: list[str]
    processing_time_ms: float
    metadata: dict[str, Any]


class QueryRewriter:
    """Analyzes query intent and rewrites queries for better retrieval.
    
    Implements intent classification, query expansion, and generates
    multiple rewritten queries to improve retrieval recall.
    """
    
    def __init__(self, config: Optional[dict[str, Any]] = None):
        """Initialize query rewriter.
        
        Args:
            config: Configuration options
        """
        self.config = config or {}
        self.logger = get_logger(__name__)
        
        # Configuration
        self.enable_intent_classification = self.config.get(
            "enable_intent_classification", True
        )
        self.enable_query_expansion = self.config.get(
            "enable_query_expansion", True
        )
        self.max_rewritten_queries = self.config.get(
            "max_rewritten_queries", 5
        )
        
        # Intent classification patterns
        self.intent_patterns = {
            QueryIntent.FACTUAL: [
                r"what is",
                r"what are",
                r"who is",
                r"when did",
                r"where is",
                r"how many",
                r"how much",
            ],
            QueryIntent.DEFINITIONAL: [
                r"define",
                r"definition of",
                r"what does.*mean",
                r"explain.*term",
            ],
            QueryIntent.PROCEDURAL: [
                r"how to",
                r"how do i",
                r"steps for",
                r"process for",
                r"procedure for",
            ],
            QueryIntent.COMPARATIVE: [
                r"difference between",
                r"compare",
                r"vs\.?",
                r"versus",
                r"better than",
            ],
            QueryIntent.ANALYTICAL: [
                r"why does",
                r"why is",
                r"impact of",
                r"effect of",
                r"relationship between",
            ],
            QueryIntent.NAVIGATIONAL: [
                r"find.*document",
                r"locate.*file",
                r"where can i find",
                r"search for",
            ],
            QueryIntent.EXPLORATORY: [
                r"tell me about",
                r"information on",
                r"overview of",
                r"introduction to",
            ],
        }
        
        # Query expansion patterns
        self.expansion_terms = {
            "api": ["application programming interface", "endpoint", "rest"],
            "database": ["db", "data store", "storage"],
            "authentication": ["auth", "login", "security", "access control"],
            "authorization": ["permissions", "access control", "rbac"],
            "deployment": ["deploy", "release", "production"],
            "testing": ["test", "qa", "quality assurance"],
            "monitoring": ["monitor", "observe", "metrics", "logging"],
            "performance": ["optimize", "speed", "latency", "throughput"],
        }
    
    async def rewrite_query(
        self,
        query: str,
        context: Optional[dict[str, Any]] = None,
    ) -> QueryRewriteResult:
        """Analyze and rewrite a query for better retrieval.
        
        Args:
            query: Original query text
            context: Optional context (user history, workspace, etc.)
            
        Returns:
            QueryRewriteResult with rewritten queries and intent analysis
        """
        start_time = datetime.now()
        
        self.logger.info("query_rewriting_started", query=query[:100])
        
        # Step 1: Classify intent
        primary_intent = QueryIntent.UNKNOWN
        intent_confidence = 0.0
        
        if self.enable_intent_classification:
            primary_intent, intent_confidence = self._classify_intent(query)
        
        # Step 2: Generate rewritten queries
        rewritten_queries = [query]  # Always include original
        
        if self.enable_query_expansion:
            expanded_queries = self._generate_rewritten_queries(
                query,
                primary_intent,
            )
            rewritten_queries.extend(expanded_queries)
        
        # Limit number of rewritten queries
        rewritten_queries = rewritten_queries[:self.max_rewritten_queries]
        
        # Step 3: Extract expansion terms
        expansion_terms = self._extract_expansion_terms(query)
        
        processing_time = (datetime.now() - start_time).total_seconds() * 1000
        
        result = QueryRewriteResult(
            original_query=query,
            rewritten_queries=rewritten_queries,
            primary_intent=primary_intent,
            intent_confidence=intent_confidence,
            expansion_terms=expansion_terms,
            processing_time_ms=processing_time,
            metadata={
                "context": context,
                "rewritten_count": len(rewritten_queries) - 1,
                "intent_classification": self.enable_intent_classification,
                "query_expansion": self.enable_query_expansion,
            }
        )
        
        self.logger.info(
            "query_rewriting_completed",
            original_query=query[:100],
            primary_intent=primary_intent.value,
            intent_confidence=intent_confidence,
            rewritten_queries_count=len(rewritten_queries),
            processing_time_ms=processing_time,
        )
        
        return result
    
    def _classify_intent(self, query: str) -> tuple[QueryIntent, float]:
        """Classify the intent of a query.
        
        Args:
            query: Query text
            
        Returns:
            Tuple of (intent, confidence score)
        """
        import re
        
        query_lower = query.lower()
        best_intent = QueryIntent.UNKNOWN
        best_score = 0.0
        
        for intent, patterns in self.intent_patterns.items():
            score = 0.0
            for pattern in patterns:
                if re.search(pattern, query_lower):
                    score += 1.0
            
            # Normalize score by number of patterns
            if score > 0:
                score = score / len(patterns)
            
            if score > best_score:
                best_score = score
                best_intent = intent
        
        # If no pattern matched, default to exploratory
        if best_intent == QueryIntent.UNKNOWN:
            best_intent = QueryIntent.EXPLORATORY
            best_score = 0.3  # Low confidence
        
        return best_intent, min(best_score, 1.0)
    
    def _generate_rewritten_queries(
        self,
        query: str,
        intent: QueryIntent,
    ) -> list[str]:
        """Generate rewritten queries based on intent.
        
        Args:
            query: Original query
            intent: Classified query intent
            
        Returns:
            List of rewritten queries
        """
        rewritten = []
        query_lower = query.lower()
        
        # Intent-specific rewriting
        if intent == QueryIntent.FACTUAL:
            # Add specific factual patterns
            if not query_lower.startswith("what is"):
                rewritten.append(f"what is {query}")
            if not query_lower.startswith("what are"):
                rewritten.append(f"what are {query}")
        
        elif intent == QueryIntent.PROCEDURAL:
            # Add procedural patterns
            if not query_lower.startswith("how to"):
                rewritten.append(f"how to {query}")
            if not query_lower.startswith("steps for"):
                rewritten.append(f"steps for {query}")
        
        elif intent == QueryIntent.COMPARATIVE:
            # Extract comparison terms and create separate queries
            if " vs " in query_lower or " versus " in query_lower:
                terms = re.split(r"\s+vs\.?\s+|\s+versus\s+", query_lower)
                for term in terms:
                    if term.strip():
                        rewritten.append(term.strip())
        
        # General query expansion
        expansion_terms = self._extract_expansion_terms(query)
        for term in expansion_terms:
            if term in self.expansion_terms:
                for synonym in self.expansion_terms[term]:
                    expanded_query = query_lower.replace(term, synonym)
                    if expanded_query != query_lower:
                        rewritten.append(expanded_query)
        
        # Remove duplicates and original query
        unique_rewritten = list(set(rewritten))
        unique_rewritten = [q for q in unique_rewritten if q.lower() != query_lower]
        
        return unique_rewritten
    
    def _extract_expansion_terms(self, query: str) -> list[str]:
        """Extract terms that can be expanded.
        
        Args:
            query: Query text
            
        Returns:
            List of expansion terms found in query
        """
        query_lower = query.lower()
        found_terms = []
        
        for term in self.expansion_terms.keys():
            if term in query_lower:
                found_terms.append(term)
        
        return found_terms