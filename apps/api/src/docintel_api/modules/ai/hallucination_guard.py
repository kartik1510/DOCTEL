"""Hallucination Guard.

Implements safety validation including:
- Empty retrieval detection
- Unsupported claim detection
- Confidence thresholds
- Evidence validation
- Safe refusal generation
- "I don't know" responses when evidence is insufficient

Grounds every response in retrieved content.

Per Sprint 6 requirements.
"""

from __future__ import annotations

import logging
import re
import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Optional

logger = logging.getLogger(__name__)


@dataclass
class ValidationResult:
    """Result of hallucination validation."""

    is_safe: bool
    confidence_score: float
    issues: list[str]
    warnings: list[str]
    suggested_response: Optional[str]
    evidence_coverage: float
    requires_refusal: bool


@dataclass
class ClaimAnalysis:
    """Analysis of a claim in generated content."""

    claim: str
    start_offset: int
    end_offset: int
    is_supported: bool
    confidence: float
    supporting_chunks: list[uuid.UUID]
    issue_type: Optional[str]


class HallucinationGuard:
    """Validates AI responses to prevent hallucinations.

    Ensures that generated responses are grounded in retrieved
    content and identifies unsupported claims.
    """

    # Confidence thresholds
    MIN_EVIDENCE_THRESHOLD = 0.3
    GOOD_EVIDENCE_THRESHOLD = 0.7
    HIGH_CONFIDENCE_THRESHOLD = 0.8

    # Minimum retrieval requirements
    MIN_RETRIEVAL_COUNT = 1
    MIN_RETRIEVAL_SCORE = 0.5

    # Refusal templates
    REFUSAL_TEMPLATES = {
        "no_retrieval": "I don't have any relevant documents to answer your question. Could you please provide more context or rephrase your question?",
        "insufficient_evidence": "Based on the available documents, I don't have sufficient information to provide a complete answer to your question. The retrieved documents don't contain enough details about this topic.",
        "contradictory": "The available documents contain conflicting information about this topic. I cannot provide a definitive answer without more specific or consistent sources.",
        "off_topic": "Your question appears to be outside the scope of the available documents. I can only answer questions based on the content that has been indexed.",
    }

    # Patterns for detecting speculative language
    SPECULATIVE_PATTERNS = [
        r"\b(might|could|possibly|perhaps|maybe|probably)\b",
        r"\b(I believe|I think|It seems)\b",
        r"\b(likely|presumably|apparently)\b",
    ]

    # Patterns for detecting unsupported claims
    UNSUPPORTED_CLAIM_PATTERNS = [
        r"\b(always|never|every|all|none)\b",
        r"\b(certainly|definitely|absolutely|undoubtedly)\b",
        r"\b(proven|proves|demonstrates)\b",
    ]

    def __init__(
        self,
        min_evidence_threshold: float = MIN_EVIDENCE_THRESHOLD,
        high_confidence_threshold: float = HIGH_CONFIDENCE_THRESHOLD,
    ):
        """Initialize the hallucination guard.

        Args:
            min_evidence_threshold: Minimum evidence coverage threshold
            high_confidence_threshold: High confidence threshold
        """
        self.min_evidence_threshold = min_evidence_threshold
        self.high_confidence_threshold = high_confidence_threshold

    def validate_response(
        self,
        generated_content: str,
        retrieved_chunks: list[dict[str, Any]],
        retrieval_metadata: dict[str, Any] | None = None,
    ) -> ValidationResult:
        """Validate generated response for hallucinations.

        Args:
            generated_content: AI-generated response
            retrieved_chunks: Retrieved document chunks
            retrieval_metadata: Additional retrieval metadata

        Returns:
            ValidationResult with validation details
        """
        issues = []
        warnings = []
        suggested_response = None

        # Step 1: Check if retrieval was successful
        retrieval_validation = self._validate_retrieval(retrieved_chunks, retrieval_metadata)
        if not retrieval_validation["is_valid"]:
            issues.append(retrieval_validation["issue"])
            requires_refusal = True
            suggested_response = self._generate_refusal(
                retrieval_validation["refusal_type"],
                generated_content,
            )
            return ValidationResult(
                is_safe=False,
                confidence_score=0.0,
                issues=issues,
                warnings=warnings,
                suggested_response=suggested_response,
                evidence_coverage=0.0,
                requires_refusal=True,
            )

        # Step 2: Analyze claims in generated content
        claim_analyses = self._analyze_claims(generated_content, retrieved_chunks)

        # Step 3: Calculate evidence coverage
        evidence_coverage = self._calculate_evidence_coverage(claim_analyses)

        # Step 4: Check for unsupported claims
        unsupported_claims = [
            analysis for analysis in claim_analyses
            if not analysis.is_supported
        ]

        if unsupported_claims:
            issues.append(f"Found {len(unsupported_claims)} unsupported claims")
            for claim in unsupported_claims[:3]:  # Show first 3
                issues.append(f"  - {claim.claim[:100]}...")

        # Step 5: Check for speculative language
        speculative_language = self._detect_speculative_language(generated_content)
        if speculative_language:
            warnings.append(f"Response contains speculative language: {speculative_language}")

        # Step 6: Calculate overall confidence
        confidence_score = self._calculate_confidence_score(
            evidence_coverage,
            len(unsupported_claims),
            len(claim_analyses),
        )

        # Step 7: Determine if response is safe
        is_safe = confidence_score >= self.high_confidence_threshold

        # Step 8: Determine if refusal is needed
        requires_refusal = not is_safe or evidence_coverage < self.min_evidence_threshold

        if requires_refusal and not suggested_response:
            suggested_response = self._generate_refusal(
                "insufficient_evidence",
                generated_content,
            )

        return ValidationResult(
            is_safe=is_safe,
            confidence_score=confidence_score,
            issues=issues,
            warnings=warnings,
            suggested_response=suggested_response,
            evidence_coverage=evidence_coverage,
            requires_refusal=requires_refusal,
        )

    def _validate_retrieval(
        self,
        chunks: list[dict[str, Any]],
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Validate if retrieval was successful.

        Args:
            chunks: Retrieved chunks
            metadata: Retrieval metadata

        Returns:
            Validation result dictionary
        """
        # Check if we have any chunks
        if not chunks:
            return {
                "is_valid": False,
                "issue": "No documents were retrieved for this query",
                "refusal_type": "no_retrieval",
            }

        # Check minimum retrieval count
        if len(chunks) < self.MIN_RETRIEVAL_COUNT:
            return {
                "is_valid": False,
                "issue": f"Insufficient documents retrieved: {len(chunks)} < {self.MIN_RETRIEVAL_COUNT}",
                "refusal_type": "insufficient_evidence",
            }

        # Check retrieval quality
        avg_score = sum(chunk.get("score", 0.0) for chunk in chunks) / len(chunks)
        if avg_score < self.MIN_RETRIEVAL_SCORE:
            return {
                "is_valid": False,
                "issue": f"Low retrieval quality: average score {avg_score:.2f} < {self.MIN_RETRIEVAL_SCORE}",
                "refusal_type": "insufficient_evidence",
            }

        return {"is_valid": True}

    def _analyze_claims(
        self,
        content: str,
        chunks: list[dict[str, Any]],
    ) -> list[ClaimAnalysis]:
        """Analyze claims in generated content.

        Args:
            content: Generated content to analyze
            chunks: Retrieved chunks for validation

        Returns:
            List of claim analyses
        """
        # Split content into sentences
        sentences = self._split_into_sentences(content)

        analyses = []
        for sentence in sentences:
            analysis = self._analyze_claim(sentence, chunks)
            if analysis:
                analyses.append(analysis)

        return analyses

    def _split_into_sentences(self, text: str) -> list[str]:
        """Split text into sentences.

        Args:
            text: Text to split

        Returns:
            List of sentences
        """
        # Simple sentence splitting
        sentences = re.split(r'(?<=[.!?])\s+', text)
        return [s.strip() for s in sentences if s.strip()]

    def _analyze_claim(
        self,
        claim: str,
        chunks: list[dict[str, Any]],
    ) -> Optional[ClaimAnalysis]:
        """Analyze a single claim.

        Args:
            claim: Claim text
            chunks: Retrieved chunks

        Returns:
            Claim analysis or None
        """
        # Find start offset (simplified - would need actual text positions)
        start_offset = 0  # Placeholder
        end_offset = len(claim)

        # Check if claim is supported by chunks
        supporting_chunks = self._find_supporting_chunks(claim, chunks)

        if supporting_chunks:
            # Calculate confidence based on supporting evidence
            confidence = self._calculate_claim_confidence(claim, supporting_chunks)
            return ClaimAnalysis(
                claim=claim,
                start_offset=start_offset,
                end_offset=end_offset,
                is_supported=True,
                confidence=confidence,
                supporting_chunks=[uuid.UUID(chunk["chunk_id"]) for chunk in supporting_chunks],
                issue_type=None,
            )
        else:
            # Check if it's a general statement that doesn't need support
            if self._is_general_statement(claim):
                return ClaimAnalysis(
                    claim=claim,
                    start_offset=start_offset,
                    end_offset=end_offset,
                    is_supported=True,
                    confidence=0.8,  # Moderate confidence for general statements
                    supporting_chunks=[],
                    issue_type=None,
                )
            else:
                return ClaimAnalysis(
                    claim=claim,
                    start_offset=start_offset,
                    end_offset=end_offset,
                    is_supported=False,
                    confidence=0.0,
                    supporting_chunks=[],
                    issue_type="unsupported_claim",
                )

    def _find_supporting_chunks(
        self,
        claim: str,
        chunks: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Find chunks that support a claim.

        Args:
            claim: Claim text
            chunks: Retrieved chunks

        Returns:
            List of supporting chunks
        """
        supporting = []

        # Simple word overlap for now
        claim_words = set(claim.lower().split())

        for chunk in chunks:
            chunk_text = chunk.get("text", "").lower()
            chunk_words = set(chunk_text.split())

            # Calculate overlap
            overlap = claim_words.intersection(chunk_words)
            if overlap:
                # Calculate similarity
                similarity = len(overlap) / len(claim_words) if claim_words else 0
                if similarity >= 0.3:  # 30% overlap threshold
                    supporting.append(chunk)

        return supporting

    def _calculate_claim_confidence(
        self,
        claim: str,
        supporting_chunks: list[dict[str, Any]],
    ) -> float:
        """Calculate confidence for a supported claim.

        Args:
            claim: Claim text
            supporting_chunks: Supporting chunks

        Returns:
            Confidence score
        """
        # Base confidence from number of supporting chunks
        chunk_confidence = min(1.0, len(supporting_chunks) / 3) * 0.5

        # Confidence from chunk scores
        avg_chunk_score = sum(chunk.get("score", 0.5) for chunk in supporting_chunks) / len(supporting_chunks)
        score_confidence = avg_chunk_score * 0.3

        # Confidence from claim specificity
        specificity_confidence = self._calculate_claim_specificity(claim) * 0.2

        return chunk_confidence + score_confidence + specificity_confidence

    def _calculate_claim_specificity(self, claim: str) -> float:
        """Calculate how specific a claim is.

        Args:
            claim: Claim text

        Returns:
            Specificity score
        """
        # More specific claims have numbers, dates, proper nouns
        specific_patterns = [
            r'\d+',  # Numbers
            r'\b[A-Z][a-z]+\b',  # Proper nouns
            r'\b\d{4}\b',  # Years
        ]

        specificity_score = 0.0
        for pattern in specific_patterns:
            if re.search(pattern, claim):
                specificity_score += 0.2

        return min(1.0, specificity_score)

    def _is_general_statement(self, claim: str) -> bool:
        """Check if a claim is a general statement that doesn't need evidence.

        Args:
            claim: Claim text

        Returns:
            True if general statement
        """
        general_patterns = [
            r'^(I understand|I see|Thank you|Based on)',
            r'^(Here|The following|Below)',
            r'^(To answer|In response)',
            r'^(According to|As mentioned)',
        ]

        for pattern in general_patterns:
            if re.match(pattern, claim.strip(), re.IGNORECASE):
                return True

        return False

    def _calculate_evidence_coverage(self, analyses: list[ClaimAnalysis]) -> float:
        """Calculate overall evidence coverage.

        Args:
            analyses: Claim analyses

        Returns:
            Evidence coverage ratio
        """
        if not analyses:
            return 0.0

        supported_claims = sum(1 for analysis in analyses if analysis.is_supported)
        return supported_claims / len(analyses)

    def _calculate_confidence_score(
        self,
        evidence_coverage: float,
        unsupported_count: int,
        total_claims: int,
    ) -> float:
        """Calculate overall confidence score.

        Args:
            evidence_coverage: Evidence coverage ratio
            unsupported_count: Number of unsupported claims
            total_claims: Total number of claims

        Returns:
            Confidence score
        """
        if total_claims == 0:
            return 0.5  # Neutral confidence

        # Base score from evidence coverage
        base_score = evidence_coverage

        # Penalty for unsupported claims
        unsupported_ratio = unsupported_count / total_claims
        penalty = unsupported_ratio * 0.5

        # Final confidence score
        confidence = max(0.0, base_score - penalty)

        return confidence

    def _detect_speculative_language(self, content: str) -> Optional[str]:
        """Detect speculative language in content.

        Args:
            content: Content to check

        Returns:
            Detected speculative language or None
        """
        for pattern in self.SPECULATIVE_PATTERNS:
            matches = re.findall(pattern, content, re.IGNORECASE)
            if matches:
                return f"Found speculative terms: {', '.join(set(matches))}"

        return None

    def _generate_refusal(
        self,
        refusal_type: str,
        original_content: str,
    ) -> str:
        """Generate a safe refusal response.

        Args:
            refusal_type: Type of refusal
            original_content: Original generated content

        Returns:
            Refusal response
        """
        template = self.REFUSAL_TEMPLATES.get(
            refusal_type,
            self.REFUSAL_TEMPLATES["insufficient_evidence"]
        )

        # Add helpful context if available
        if original_content and len(original_content) > 50:
            # Try to extract any useful partial information
            useful_parts = self._extract_useful_parts(original_content)
            if useful_parts:
                template += f"\n\nHowever, I can tell you that: {useful_parts}"

        return template

    def _extract_useful_parts(self, content: str) -> Optional[str]:
        """Extract potentially useful parts from content.

        Args:
            content: Content to analyze

        Returns:
            Useful parts or None
        """
        # Extract sentences that are well-supported
        sentences = self._split_into_sentences(content)

        useful_sentences = []
        for sentence in sentences:
            # Simple heuristic: sentences with numbers or specific details
            if re.search(r'\d+', sentence) and len(sentence) > 20:
                useful_sentences.append(sentence)

        if useful_sentences:
            return " ".join(useful_sentences[:2])  # Return first 2 useful sentences

        return None

    def enhance_response_with_caveats(
        self,
        content: str,
        validation_result: ValidationResult,
    ) -> str:
        """Enhance response with appropriate caveats.

        Args:
            content: Original content
            validation_result: Validation result

        Returns:
            Enhanced content with caveats
        """
        if validation_result.is_safe:
            return content

        # Add caveats based on issues
        caveats = []

        if validation_result.evidence_coverage < 0.7:
            caveats.append("This response is based on limited available information.")

        if validation_result.warnings:
            caveats.append("Some statements in this response are speculative.")

        if caveats:
            caveat_text = " ".join(caveats)
            return f"{content}\n\nNote: {caveat_text}"

        return content