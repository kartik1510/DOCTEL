"""Embedding Pipeline - Vector embedding generation with caching and retry.

Sprint 4: Implements embedding model abstraction, batched generation,
retry policy, versioned embeddings, embedding cache, and cost tracking.

Provider ordering (see ``EmbeddingPipeline.get_provider``):

  1. :class:`GeminiEmbeddingProvider` — DEFAULT. Targets
     ``google/gemini-embedding-001`` on the native Gemini REST surface
     (https://generativelanguage.googleapis.com/v1beta). Truncates to 1024
     dims via Matryoshka ``outputDimensionality`` so the existing
     ``Vector(1024)`` pgvector column and HNSW index are reused unchanged.
  2. :class:`NvidiaEmbeddingProvider` — backup path. Only selected when
     ``embedding_model`` explicitly names an ``nvidia/`` model. Useful for
     rollback or for tenants that still hold an NVIDIA credential.
  3. :class:`OpenAIEmbeddingProvider` — OpenAI fallback.
  4. :class:`LocalEmbeddingProvider` — deterministic hash vectors so
     indexing/retrieval keep working offline. Not semantically meaningful.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from decimal import Decimal
from typing import Any, Optional
from dataclasses import dataclass, replace
from abc import ABC, abstractmethod
import asyncio
from datetime import datetime, timedelta

from docintel_api.kernel.log import get_logger
from docintel_api.kernel.redis.client import get_redis_client
from docintel_api.kernel.settings import get_settings

logger = get_logger(__name__)


@dataclass
class EmbeddingResult:
    """Result of embedding generation."""

    vector: list[float]
    model_name: str
    model_version: Optional[str]
    vector_dimension: int
    is_normalized: bool
    embedding_cost_usd: Optional[Decimal]
    token_count: Optional[int]
    embedding_latency_ms: int
    cached: bool


@dataclass
class EmbeddingConfig:
    """Configuration for embedding generation."""

    model_name: str = "google/gemini-embedding-001"
    model_version: Optional[str] = None
    batch_size: int = 100
    normalize: bool = True
    use_cache: bool = True
    cache_ttl_seconds: int = 86400  # 24 hours
    retry_attempts: int = 3
    retry_delay_seconds: int = 1
    timeout_seconds: int = 30


class EmbeddingProvider(ABC):
    """Abstract base class for embedding providers."""

    def __init__(self, config: EmbeddingConfig):
        self.config = config
        self.logger = get_logger(self.__class__.__name__)

    @abstractmethod
    async def generate_embedding(
        self,
        text: str,
        timeout_seconds: Optional[int] = None,
    ) -> EmbeddingResult:
        """Generate embedding for a single text.

        Args:
            text: Text to embed
            timeout_seconds: Timeout for the request

        Returns:
            EmbeddingResult with vector and metadata
        """
        pass

    @abstractmethod
    async def generate_embeddings_batch(
        self,
        texts: list[str],
        timeout_seconds: Optional[int] = None,
    ) -> list[EmbeddingResult]:
        """Generate embeddings for multiple texts.

        Args:
            texts: List of texts to embed
            timeout_seconds: Timeout for the batch request

        Returns:
            List of EmbeddingResult
        """
        pass

    def _estimate_tokens(self, text: str) -> int:
        """Estimate token count (rough approximation)."""
        return len(text.split())


class OpenAIEmbeddingProvider(EmbeddingProvider):
    """OpenAI embedding provider implementation.

    Uses OpenAI's text-embedding-3-small model as per ADR-0007.
    """

    def __init__(self, config: EmbeddingConfig, api_key: Optional[str] = None):
        super().__init__(config)
        self.api_key = api_key
        self._client = None

    async def _get_client(self):
        """Get or create OpenAI client."""
        if self._client is None:
            try:
                from openai import AsyncOpenAI
                self._client = AsyncOpenAI(api_key=self.api_key)
            except ImportError:
                self.logger.warning("openai not available, using mock client")
                self._client = MockOpenAIClient()
        return self._client

    async def generate_embedding(
        self,
        text: str,
        timeout_seconds: Optional[int] = None,
    ) -> EmbeddingResult:
        """Generate embedding for a single text."""
        start_time = datetime.now()
        timeout = timeout_seconds or self.config.timeout_seconds

        try:
            client = await self._get_client()

            response = await client.embeddings.create(
                model=self.config.model_name,
                input=text,
                timeout=timeout,
            )

            latency_ms = int((datetime.now() - start_time).total_seconds() * 1000)
            vector = response.data[0].embedding

            result = EmbeddingResult(
                vector=vector,
                model_name=self.config.model_name,
                model_version=self.config.model_version,
                vector_dimension=len(vector),
                is_normalized=True,  # OpenAI embeddings are normalized
                embedding_cost_usd=self._calculate_cost(len(text)),
                token_count=self._estimate_tokens(text),
                embedding_latency_ms=latency_ms,
                cached=False,
            )

            self.logger.debug(
                "embedding_generated",
                model_name=self.config.model_name,
                text_length=len(text),
                vector_dimension=len(vector),
                latency_ms=latency_ms,
            )

            return result

        except Exception as exc:
            self.logger.error(
                "embedding_generation_failed",
                model_name=self.config.model_name,
                text_length=len(text),
                error=str(exc),
                exc_info=True,
            )
            raise

    async def generate_embeddings_batch(
        self,
        texts: list[str],
        timeout_seconds: Optional[int] = None,
    ) -> list[EmbeddingResult]:
        """Generate embeddings for multiple texts in batches."""
        if not texts:
            return []

        results = []
        timeout = timeout_seconds or self.config.timeout_seconds

        # Process in batches
        for i in range(0, len(texts), self.config.batch_size):
            batch = texts[i:i + self.config.batch_size]
            start_time = datetime.now()

            try:
                client = await self._get_client()

                response = await client.embeddings.create(
                    model=self.config.model_name,
                    input=batch,
                    timeout=timeout,
                )

                latency_ms = int((datetime.now() - start_time).total_seconds() * 1000)

                for j, embedding in enumerate(response.data):
                    text = batch[j]
                    vector = embedding.embedding

                    result = EmbeddingResult(
                        vector=vector,
                        model_name=self.config.model_name,
                        model_version=self.config.model_version,
                        vector_dimension=len(vector),
                        is_normalized=True,
                        embedding_cost_usd=self._calculate_cost(len(text)),
                        token_count=self._estimate_tokens(text),
                        embedding_latency_ms=latency_ms,
                        cached=False,
                    )
                    results.append(result)

                self.logger.debug(
                    "batch_embeddings_generated",
                    model_name=self.config.model_name,
                    batch_size=len(batch),
                    latency_ms=latency_ms,
                )

            except Exception as exc:
                self.logger.error(
                    "batch_embedding_generation_failed",
                    model_name=self.config.model_name,
                    batch_size=len(batch),
                    error=str(exc),
                    exc_info=True,
                )
                # Add failure results for this batch
                for text in batch:
                    results.append(EmbeddingResult(
                        vector=[],
                        model_name=self.config.model_name,
                        model_version=self.config.model_version,
                        vector_dimension=0,
                        is_normalized=False,
                        embedding_cost_usd=None,
                        token_count=None,
                        embedding_latency_ms=0,
                        cached=False,
                    ))
                raise

        return results

    def _calculate_cost(self, text_length: int) -> Optional[Decimal]:
        """Calculate embedding cost based on text length.

        OpenAI text-embedding-3-small costs $0.02 per 1M tokens.
        """
        if not text_length:
            return None

        # Estimate tokens (rough approximation: 4 chars per token)
        estimated_tokens = text_length / 4
        cost_usd = (estimated_tokens / 1_000_000) * 0.02
        return Decimal(str(round(cost_usd, 6)))


class MockOpenAIClient:
    """Mock OpenAI client for testing when OpenAI is not available."""

    def __init__(self):
        self.logger = get_logger(__name__)

    async def embeddings(self):
        """Return mock embeddings endpoint."""
        return self

    async def create(self, model: str, input: list[str] | str, timeout: int):
        """Create mock embeddings.

        Uses :class:`LocalEmbeddingProvider` for reproducibility — random
        vectors were fine for unit tests but produced obviously-incorrect
        retrieval rankings during end-to-end QA. Deterministic hashing
        keeps the cosine-similarity semantics and means the same text
        always yields the same vector, even across processes.
        """
        texts = [input] if isinstance(input, str) else input
        provider = _get_local_provider()
        vectors = await provider._embed_texts(texts)
        dim = len(vectors[0]) if vectors else int(get_settings().embedding_dim)

        class MockEmbedding:
            def __init__(self, vectors, model, dim):
                self.data = [MockData(v) for v in vectors]
                self.model = model
                self.dim = dim

        class MockData:
            def __init__(self, vector):
                self.embedding = vector

        return MockEmbedding(vectors, model, dim)


# ---------------------------------------------------------------------------
# Deterministic local embedding provider
# ---------------------------------------------------------------------------
#
# Used both as a fallback when OpenAI / NVIDIA credentials are absent
# (so the QA environment can still index + retrieve) and as the basis
# for the OpenAI mock client above. The approach:
#
# 1. Lower-case the text, tokenise on word boundaries.
# 2. For every (token, n-gram) tuple, hash with SHA-256 and use the first
#    4 bytes as a unit-vector update at indices derived from those bytes
#    (signed bits give ±1). Doing this across many tokens fills the
#    target dimensionality while keeping the function O(len(text)).
# 3. L2-normalise the resulting vector so cosine similarity reduces to
#    dot-product.
#
# Same text → same vector, every time. Different texts → different
# vectors. Texts that share tokens will have aligned components, which
# is what BM25-tier (lexical) + dense reranking cares about for QA
# sanity checks. This is NOT a substitute for a real embedding model
# in production — but it unblocks QA and offline dev.


_TOKEN_RE = re.compile(r"[a-z0-9]{2,}")


def _hash_to_signed_unit(token: str, salt: str) -> tuple[int, float]:
    """Hash a single (token, n-gram-feature) pair to a (index, value) pair."""
    digest = hashlib.sha256(f"{salt}:{token}".encode()).digest()
    index = int.from_bytes(digest[:4], "big", signed=False)
    sign = -1.0 if (digest[4] & 1) else 1.0
    # Bounded magnitude so a single token can't dominate the vector.
    magnitude = (digest[5] / 255.0) * 0.5 + 0.5
    return index, sign * magnitude


def _local_embed(text: str, dim: int) -> list[float]:
    """Compute a deterministic embedding for ``text`` at dimension ``dim``.

    Used by :class:`LocalEmbeddingProvider` and the OpenAI mock client.
    """
    if not text:
        return [0.0] * dim
    normalised = text.lower()
    tokens = _TOKEN_RE.findall(normalised)
    vector = [0.0] * dim

    def _accumulate(token: str, salt: str, weight: float) -> None:
        idx, val = _hash_to_signed_unit(token, salt)
        vector[idx % dim] += val * weight

    for token in tokens:
        _accumulate(token, "unigram", 1.0)
    for i in range(len(tokens) - 1):
        bigram = f"{tokens[i]}_{tokens[i+1]}"
        _accumulate(bigram, "bigram", 0.5)
    for i in range(len(tokens) - 2):
        trigram = f"{tokens[i]}_{tokens[i+1]}_{tokens[i+2]}"
        _accumulate(trigram, "trigram", 0.25)

    norm = math.sqrt(sum(x * x for x in vector))
    if norm == 0:
        return vector
    return [x / norm for x in vector]


class GeminiEmbeddingProvider(EmbeddingProvider):
    """Google Gemini embedding provider (native REST surface).

    Targets ``gemini-embedding-001`` on
    ``https://generativelanguage.googleapis.com/v1beta``. The endpoint is
    hit via :mod:`httpx` rather than the OpenAI-compat shim used for chat,
    because the embedding schema (``taskType`` / ``outputDimensionality`` /
    ``batchEmbedContents``) is Gemini-native and not exposed through the
    shim.

    Three properties of this model drive the implementation:

    * **Matryoshka truncation.** The model natively emits 3072-d vectors.
      We request ``outputDimensionality=1024`` so the existing
      ``Vector(1024)`` pgvector column and HNSW index are reused
      unchanged — no schema migration was required for this switch.
    * **Asymmetric.** The model distinguishes between
      ``RETRIEVAL_QUERY`` and ``RETRIEVAL_DOCUMENT`` task types. Embedding
      both sides with the same task measurably degrades similarity, so
      the caller threads the mode through via ``input_type``.
    * **Truncated vectors are not L2-normalised.** Native 3072-d output
      has unit L2 norm; the 1024-d truncation comes back unnormalised
      (L2 ~0.62). The cosine HNSW index and the ``is_normalized`` column
      assume unit vectors, so we re-normalise before returning.

    Output dimension is **1024** when ``outputDimensionality`` is set;
    the value is taken from ``settings.embedding_dim`` so the column,
    the HNSW index, and this provider stay in lockstep. Verified against
    the live endpoint for both task types, single and batched.
    """

    #: Verified against the live endpoint. Do not change without re-probing.
    DEFAULT_MODEL = "gemini-embedding-001"
    #: Native dimension when ``outputDimensionality`` is unset.
    NATIVE_DIMENSION = 3072

    #: Input ceiling enforced by the endpoint (input tokens).
    MAX_INPUT_TOKENS = 2048

    def __init__(
        self,
        config: EmbeddingConfig,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        output_dimensionality: Optional[int] = None,
    ):
        super().__init__(config)
        self.api_key = api_key
        self.base_url = (
            base_url or "https://generativelanguage.googleapis.com/v1beta"
        ).rstrip("/")
        # Pin to the default model unless the caller explicitly asked for
        # another ``models/...`` id via ``config.model_name``.
        if not config.model_name or config.model_name.startswith("google/"):
            self.model_name = (
                config.model_name.removeprefix("google/").strip()
                or self.DEFAULT_MODEL
            )
        else:
            self.model_name = config.model_name
        # ``output_dimensionality`` matches settings.embedding_dim — the
        # vector column and HNSW index both depend on this number.
        try:
            self.output_dimensionality = (
                output_dimensionality
                if output_dimensionality is not None
                else int(get_settings().embedding_dim)
            )
        except Exception:
            self.output_dimensionality = 1024
        self._client = None

    @property
    def dim(self) -> int:
        return self.output_dimensionality

    async def _get_client(self):
        if self._client is None:
            import httpx

            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                headers={
                    "x-goog-api-key": self.api_key or "",
                    "Content-Type": "application/json",
                },
                timeout=httpx.Timeout(30.0, connect=10.0),
            )
        return self._client

    @staticmethod
    def _normalise_task(input_type: Optional[str]) -> str:
        """Map a caller mode onto the Gemini ``taskType`` values.

        Gemini accepts ``RETRIEVAL_QUERY``, ``RETRIEVAL_DOCUMENT``,
        ``SEMANTIC_SIMILARITY``, ``CLASSIFICATION``, ``CLUSTERING``,
        ``QUESTION_ANSWERING``, ``FACT_VERIFICATION``, ``CODE_RETRIEVAL_QUERY``.
        Only the retrieval pair is asymmetric; everything else is fine as
        ``RETRIEVAL_DOCUMENT`` (symmetric use).
        """
        if (input_type or "passage").lower() in ("query", "q"):
            return "RETRIEVAL_QUERY"
        return "RETRIEVAL_DOCUMENT"

    @staticmethod
    def _renormalise(vector: list[float]) -> list[float]:
        """Restore unit L2 norm after Matryoshka truncation.

        Truncated 1024-d vectors come back with L2 ~0.62; the cosine HNSW
        index assumes unit vectors, so we re-normalise before returning.
        """
        norm = math.sqrt(sum(x * x for x in vector))
        if norm == 0:
            return vector
        return [x / norm for x in vector]

    async def _embed_one(
        self,
        text: str,
        task_type: str,
        timeout: int,
    ) -> list[float]:
        client = await self._get_client()
        url = f"/models/{self.model_name}:embedContent"
        body: dict[str, Any] = {
            "content": {"parts": [{"text": text}]},
            "taskType": task_type,
            "outputDimensionality": self.output_dimensionality,
        }
        response = await client.post(
            url, json=body, timeout=timeout
        )
        if response.status_code >= 400:
            raise RuntimeError(
                f"Gemini embedContent {response.status_code}: "
                f"{response.text[:500]}"
            )
        payload = response.json()
        values = payload.get("embedding", {}).get("values")
        if not values:
            raise RuntimeError(
                f"Gemini embedContent returned no values: {payload}"
            )
        return self._renormalise(list(values))

    async def _embed_batch(
        self,
        texts: list[str],
        task_type: str,
        timeout: int,
    ) -> list[list[float]]:
        client = await self._get_client()
        url = f"/models/{self.model_name}:batchEmbedContents"
        requests = [
            {
                "model": f"models/{self.model_name}",
                "content": {"parts": [{"text": t}]},
                "taskType": task_type,
                "outputDimensionality": self.output_dimensionality,
            }
            for t in texts
        ]
        # ``batchEmbedContents`` caps each request body at 100 items;
        # larger batches would 400.
        results: list[list[float]] = []
        for i in range(0, len(requests), 100):
            chunk = requests[i:i + 100]
            response = await client.post(url, json={"requests": chunk}, timeout=timeout)
            if response.status_code >= 400:
                raise RuntimeError(
                    f"Gemini batchEmbedContents {response.status_code}: "
                    f"{response.text[:500]}"
                )
            payload = response.json()
            for item in payload.get("embeddings", []):
                values = item.get("values")
                if not values:
                    raise RuntimeError(
                        f"Gemini batchEmbedContents returned an item "
                        f"without values: {item}"
                    )
                results.append(self._renormalise(list(values)))
        return results

    async def generate_embedding(
        self,
        text: str,
        timeout_seconds: Optional[int] = None,
        input_type: Optional[str] = None,
    ) -> EmbeddingResult:
        start_time = datetime.now()
        timeout = timeout_seconds or self.config.timeout_seconds
        task = self._normalise_task(input_type)

        try:
            vector = await self._embed_one(text, task, timeout)
            latency_ms = int((datetime.now() - start_time).total_seconds() * 1000)

            if len(vector) != self.output_dimensionality:
                # Silent dimension drift would corrupt the whole index;
                # fail loudly rather than write a mismatched vector.
                raise ValueError(
                    f"Gemini embedding returned dim={len(vector)}, "
                    f"expected {self.output_dimensionality}"
                )

            self.logger.debug(
                "embedding_generated",
                model_name=self.model_name,
                task_type=task,
                vector_dimension=len(vector),
                latency_ms=latency_ms,
            )

            return EmbeddingResult(
                vector=vector,
                model_name=f"google/{self.model_name}",
                model_version=self.config.model_version,
                vector_dimension=len(vector),
                is_normalized=True,
                embedding_cost_usd=Decimal("0.0"),
                token_count=self._estimate_tokens(text),
                embedding_latency_ms=latency_ms,
                cached=False,
            )
        except Exception as exc:
            self.logger.error(
                "embedding_generation_failed",
                model_name=self.model_name,
                task_type=task,
                text_length=len(text),
                error=str(exc),
            )
            raise

    async def generate_embeddings_batch(
        self,
        texts: list[str],
        timeout_seconds: Optional[int] = None,
        input_type: Optional[str] = None,
    ) -> list[EmbeddingResult]:
        if not texts:
            return []

        timeout = timeout_seconds or self.config.timeout_seconds
        task = self._normalise_task(input_type)
        results: list[EmbeddingResult] = []

        for i in range(0, len(texts), self.config.batch_size):
            batch = texts[i:i + self.config.batch_size]
            start_time = datetime.now()
            try:
                vectors = await self._embed_batch(batch, task, timeout)
                latency_ms = int(
                    (datetime.now() - start_time).total_seconds() * 1000
                )
                for text, vector in zip(batch, vectors):
                    if len(vector) != self.output_dimensionality:
                        raise ValueError(
                            f"Gemini embedding returned dim={len(vector)}, "
                            f"expected {self.output_dimensionality}"
                        )
                    results.append(
                        EmbeddingResult(
                            vector=vector,
                            model_name=f"google/{self.model_name}",
                            model_version=self.config.model_version,
                            vector_dimension=len(vector),
                            is_normalized=True,
                            embedding_cost_usd=Decimal("0.0"),
                            token_count=self._estimate_tokens(text),
                            embedding_latency_ms=latency_ms,
                            cached=False,
                        )
                    )
            except Exception as exc:
                self.logger.error(
                    "embedding_batch_failed",
                    model_name=self.model_name,
                    task_type=task,
                    batch_size=len(batch),
                    error=str(exc),
                )
                raise

        return results

    async def aclose(self) -> None:
        """Close the underlying HTTP client. Safe to call multiple times."""
        if self._client is not None:
            await self._client.aclose()
            self._client = None


class NvidiaEmbeddingProvider(EmbeddingProvider):
    """NVIDIA NIM embedding provider (OpenAI-compatible surface).

    Targets ``nvidia/nv-embedqa-e5-v5`` at ``integrate.api.nvidia.com/v1``.
    Two properties of this model drive the implementation:

    * **Asymmetric.** It is a retrieval-QA model, so passages and queries
      must be embedded with different ``input_type`` values (``passage``
      vs ``query``). Embedding a query as a passage measurably degrades
      similarity, so the caller threads the mode through.
    * **512-token input cap.** Longer inputs are rejected outright with
      HTTP 400 rather than silently truncated. The chunker caps at 1000
      *characters* (~250 tokens), so production chunks fit, but we guard
      and log instead of exploding a whole re-embed batch on one input.

    Output dimension is **1024** — verified empirically against the live
    endpoint for both input types, single and batched, short and long.
    This must stay in lockstep with ``settings.embedding_dim``, the
    ``Vector(dim=...)`` column, and the HNSW index.

    .. note::
        This provider is no longer the default — :class:`GeminiEmbeddingProvider`
        is. The class is retained so tenants that still hold an NVIDIA
        credential can keep using ``nvidia/nv-embedqa-e5-v5`` by setting
        ``APP_EMBEDDING_MODEL=nvidia/nv-embedqa-e5-v5``.
    """

    #: Verified against the live endpoint. Do not change without re-probing.
    DIMENSION = 1024
    #: Model-enforced input ceiling (tokens).
    MAX_INPUT_TOKENS = 512

    def __init__(
        self,
        config: EmbeddingConfig,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
    ):
        super().__init__(config)
        self.api_key = api_key
        self.base_url = base_url or "https://integrate.api.nvidia.com/v1"
        self._client = None

    @property
    def dim(self) -> int:
        return self.DIMENSION

    async def _get_client(self):
        if self._client is None:
            from openai import AsyncOpenAI

            self._client = AsyncOpenAI(
                api_key=self.api_key,
                base_url=self.base_url,
            )
        return self._client

    @staticmethod
    def _normalise_input_type(input_type: Optional[str]) -> str:
        """Map a caller mode onto the two values the model accepts."""
        return "query" if (input_type or "passage").lower() == "query" else "passage"

    async def _embed(
        self,
        texts: list[str],
        input_type: str,
        timeout: int,
    ) -> list[list[float]]:
        client = await self._get_client()
        response = await client.embeddings.create(
            model=self.config.model_name,
            input=texts,
            timeout=timeout,
            # `input_type` is an NVIDIA extension to the OpenAI schema, so it
            # travels via extra_body rather than a named kwarg.
            extra_body={"input_type": input_type, "truncate": "END"},
        )
        return [item.embedding for item in response.data]

    async def generate_embedding(
        self,
        text: str,
        timeout_seconds: Optional[int] = None,
        input_type: Optional[str] = None,
    ) -> EmbeddingResult:
        start_time = datetime.now()
        timeout = timeout_seconds or self.config.timeout_seconds
        mode = self._normalise_input_type(input_type)

        try:
            vectors = await self._embed([text], mode, timeout)
            vector = vectors[0]
            latency_ms = int((datetime.now() - start_time).total_seconds() * 1000)

            if len(vector) != self.DIMENSION:
                # A silent dimension drift would corrupt the whole index, so
                # fail loudly rather than write a mismatched vector.
                raise ValueError(
                    f"NVIDIA embedding returned dim={len(vector)}, "
                    f"expected {self.DIMENSION}"
                )

            self.logger.debug(
                "embedding_generated",
                model_name=self.config.model_name,
                input_type=mode,
                vector_dimension=len(vector),
                latency_ms=latency_ms,
            )

            return EmbeddingResult(
                vector=vector,
                model_name=self.config.model_name,
                model_version=self.config.model_version,
                vector_dimension=len(vector),
                is_normalized=True,
                embedding_cost_usd=Decimal("0.0"),
                token_count=self._estimate_tokens(text),
                embedding_latency_ms=latency_ms,
                cached=False,
            )
        except Exception as exc:
            self.logger.error(
                "embedding_generation_failed",
                model_name=self.config.model_name,
                input_type=mode,
                text_length=len(text),
                error=str(exc),
            )
            raise

    async def generate_embeddings_batch(
        self,
        texts: list[str],
        timeout_seconds: Optional[int] = None,
        input_type: Optional[str] = None,
    ) -> list[EmbeddingResult]:
        if not texts:
            return []

        timeout = timeout_seconds or self.config.timeout_seconds
        mode = self._normalise_input_type(input_type)
        results: list[EmbeddingResult] = []

        for i in range(0, len(texts), self.config.batch_size):
            batch = texts[i:i + self.config.batch_size]
            start_time = datetime.now()
            try:
                vectors = await self._embed(batch, mode, timeout)
                latency_ms = int(
                    (datetime.now() - start_time).total_seconds() * 1000
                )
                for text, vector in zip(batch, vectors):
                    if len(vector) != self.DIMENSION:
                        raise ValueError(
                            f"NVIDIA embedding returned dim={len(vector)}, "
                            f"expected {self.DIMENSION}"
                        )
                    results.append(
                        EmbeddingResult(
                            vector=vector,
                            model_name=self.config.model_name,
                            model_version=self.config.model_version,
                            vector_dimension=len(vector),
                            is_normalized=True,
                            embedding_cost_usd=Decimal("0.0"),
                            token_count=self._estimate_tokens(text),
                            embedding_latency_ms=latency_ms,
                            cached=False,
                        )
                    )
            except Exception as exc:
                self.logger.error(
                    "batch_embedding_generation_failed",
                    model_name=self.config.model_name,
                    input_type=mode,
                    batch_size=len(batch),
                    error=str(exc),
                )
                raise

        return results


class LocalEmbeddingProvider(EmbeddingProvider):
    """Deterministic, hash-based local embedding provider.

    Used when no real API key is configured. It does not require an
    SDK install and runs in-process, so retrieval + indexing continue
    to work in QA / dev / test environments without external creds.
    """

    def __init__(self, config: EmbeddingConfig):
        super().__init__(config)
        self._dim = int(config.model_name.split(":")[-1]) if (
            config.model_name and config.model_name.startswith("dim:")
        ) else self._resolve_dim()

    def _resolve_dim(self) -> int:
        try:
            return int(get_settings().embedding_dim)
        except Exception:
            # Matches settings.embedding_dim default (NVIDIA nv-embedqa-e5-v5).
            return 1024

    @property
    def dim(self) -> int:
        return self._dim

    async def _embed_texts(self, texts: list[str]) -> list[list[float]]:
        return [_local_embed(t, self._dim) for t in texts]

    async def generate_embedding(
        self,
        text: str,
        timeout_seconds: Optional[int] = None,
    ) -> EmbeddingResult:
        start_time = datetime.now()
        vector = _local_embed(text, self._dim)
        latency_ms = int((datetime.now() - start_time).total_seconds() * 1000)
        return EmbeddingResult(
            vector=vector,
            model_name="local-hash",
            model_version="1",
            vector_dimension=self._dim,
            is_normalized=True,
            embedding_cost_usd=Decimal("0.0"),
            token_count=self._estimate_tokens(text),
            embedding_latency_ms=latency_ms,
            cached=False,
        )

    async def generate_embeddings_batch(
        self,
        texts: list[str],
        timeout_seconds: Optional[int] = None,
    ) -> list[EmbeddingResult]:
        start_time = datetime.now()
        results: list[EmbeddingResult] = []
        for t in texts:
            vector = _local_embed(t, self._dim)
            results.append(EmbeddingResult(
                vector=vector,
                model_name="local-hash",
                model_version="1",
                vector_dimension=self._dim,
                is_normalized=True,
                embedding_cost_usd=Decimal("0.0"),
                token_count=self._estimate_tokens(t),
                embedding_latency_ms=0,
                cached=False,
            ))
        total_ms = int((datetime.now() - start_time).total_seconds() * 1000)
        for r in results:
            r.embedding_latency_ms = total_ms
        return results


_local_provider: Optional[LocalEmbeddingProvider] = None


def _get_local_provider() -> LocalEmbeddingProvider:
    """Return a process-wide :class:`LocalEmbeddingProvider`.

    The dim is derived from settings once; resetting the settings cache
    (e.g. in tests) invalidates this instance via
    :func:`_reset_local_provider`.
    """
    global _local_provider
    if _local_provider is None:
        _local_provider = LocalEmbeddingProvider(EmbeddingConfig())
    return _local_provider


def _reset_local_provider() -> None:
    """Clear the cached local provider. Tests only."""
    global _local_provider
    _local_provider = None


class EmbeddingCache:
    """Redis-based embedding cache."""

    def __init__(self, config: EmbeddingConfig):
        self.config = config
        self.logger = get_logger(__name__)
        self._redis = None

    async def _get_redis(self):
        """Get the async Redis client.

        ``get_redis_client()`` returns a process-wide ``RedisClient``
        wrapper (synchronous) — awaiting it raises
        ``TypeError: object RedisClient can't be used in 'await' expression``.
        Use ``RedisClient.async_client()`` to obtain a real async client.
        """
        if self._redis is None:
            wrapper = get_redis_client()
            self._redis = wrapper.async_client()
        return self._redis

    def _get_cache_key(self, text: str, model_name: str) -> str:
        """Generate cache key for text."""
        content_hash = hashlib.sha256(text.encode()).hexdigest()
        return f"embedding:{model_name}:{content_hash}"

    async def get(self, text: str, model_name: str) -> Optional[dict[str, Any]]:
        """Get cached embedding if available."""
        if not self.config.use_cache:
            return None

        try:
            redis = await self._get_redis()
            key = self._get_cache_key(text, model_name)
            cached_data = await redis.get(key)

            if cached_data:
                return json.loads(cached_data)

        except Exception as exc:
            self.logger.warning(
                "cache_get_failed",
                error=str(exc),
            )

        return None

    async def set(self, text: str, model_name: str, embedding_data: dict[str, Any]) -> None:
        """Cache embedding result."""
        if not self.config.use_cache:
            return

        try:
            redis = await self._get_redis()
            key = self._get_cache_key(text, model_name)
            value = json.dumps(embedding_data)

            await redis.setex(
                key,
                self.config.cache_ttl_seconds,
                value,
            )

        except Exception as exc:
            self.logger.warning(
                "cache_set_failed",
                error=str(exc),
            )

    async def delete(self, text: str, model_name: str) -> None:
        """Delete cached embedding."""
        try:
            redis = await self._get_redis()
            key = self._get_cache_key(text, model_name)
            await redis.delete(key)

        except Exception as exc:
            self.logger.warning(
                "cache_delete_failed",
                error=str(exc),
            )


class EmbeddingPipeline:
    """Main embedding pipeline with retry logic and caching."""

    def __init__(
        self,
        config: Optional[EmbeddingConfig] = None,
        api_key: Optional[str] = None,
    ):
        self.config = config or EmbeddingConfig()
        self.api_key = api_key
        self.logger = get_logger(__name__)
        self._provider: Optional[EmbeddingProvider] = None
        self._provider_is_openai: Optional[bool] = None
        self._provider_kind: Optional[str] = None
        self._cache = EmbeddingCache(self.config)

    @staticmethod
    def _is_real_nvidia_key(api_key: Optional[str]) -> bool:
        """True if a real, non-placeholder NVIDIA key is configured."""
        if not api_key:
            return False
        return api_key.startswith("nvapi-") and not api_key.startswith("nvapi-dev")

    @staticmethod
    def _is_real_gemini_key(api_key: Optional[str]) -> bool:
        """True if a real, non-placeholder Gemini key is configured.

        Gemini ships two key shapes: ``AIza…`` for the consumer AI Studio
        surface and ``AQ.…`` for enterprise tokens. Both are valid —
        we don't try to validate the prefix because future prefixes are
        a real possibility. We just reject obvious placeholders that
        show up in dev ``.env`` files (``aq.dev…``, ``aiza-dev…``,
        ``mock…``, ``test-key``).
        """
        if not api_key:
            return False
        lowered = api_key.lower()
        if lowered.startswith(("aq.dev", "aiza-dev", "mock", "test-key", "placeholder")):
            return False
        return True

    def _resolve_nvidia_credentials(self) -> tuple[Optional[str], str, str]:
        """Return ``(api_key, base_url, model_name)`` from settings."""
        try:
            settings = get_settings()
            key = (
                settings.nvidia_api_key.get_secret_value()
                if settings.nvidia_api_key is not None
                else None
            )
            base_url = settings.nvidia_base_url
            model = settings.embedding_model
        except Exception:
            return None, "https://integrate.api.nvidia.com/v1", self.config.model_name
        # `embedding_model` is namespaced (``nvidia/nv-embedqa-e5-v5``); the
        # NIM endpoint expects that full id, so it is passed through as-is.
        return key, base_url, model

    def _resolve_gemini_credentials(self) -> tuple[Optional[str], str, str]:
        """Return ``(api_key, base_url, model_name)`` from settings."""
        try:
            settings = get_settings()
            key = (
                settings.google_api_key.get_secret_value()
                if settings.google_api_key is not None
                else None
            )
            # The ``google_base_url`` setting points at the OpenAI-compat
            # surface used by chat; the embedding endpoint is the *native*
            # one. Derive it by stripping the ``/openai`` suffix.
            base_url = settings.google_base_url
            if base_url.endswith("/openai"):
                base_url = base_url[: -len("/openai")]
            model = settings.embedding_model
        except Exception:
            return (
                None,
                "https://generativelanguage.googleapis.com/v1beta",
                self.config.model_name,
            )
        return key, base_url, model

    def get_provider(self, api_key: Optional[str] = None) -> EmbeddingProvider:
        """Return the configured embedding provider.

        Selection order (first match wins):

        1. :class:`GeminiEmbeddingProvider` when a real ``APP_GOOGLE_API_KEY``
           is configured AND ``embedding_model`` does NOT explicitly pin
           to a non-Gemini model. This is the production path — the same
           credential powers chat, so a single secret runs the whole AI
           stack.
        2. :class:`NvidiaEmbeddingProvider` only when ``embedding_model``
           explicitly starts with ``nvidia/`` (opt-in backup). Useful for
           rollback or for tenants that still hold an NVIDIA credential.
        3. :class:`OpenAIEmbeddingProvider` when a real OpenAI key is set.
        4. :class:`LocalEmbeddingProvider` — deterministic hash vectors so
           indexing/retrieval keep working offline. These are **not**
           semantically meaningful; they exist to keep dev/CI unblocked.

        The provider is memoised per kind so a credential change at runtime
        swaps the provider rather than returning a stale one.
        """
        gemini_key, gemini_base_url, gemini_model = self._resolve_gemini_credentials()
        nvidia_key, nvidia_base_url, nvidia_model = self._resolve_nvidia_credentials()

        # Explicit NVIDIA pin overrides the default Gemini selection so a
        # tenant can keep using ``nvidia/nv-embedqa-e5-v5`` by setting
        # APP_EMBEDDING_MODEL — this is the documented backup path.
        if (
            self._is_real_nvidia_key(nvidia_key)
            and nvidia_model.startswith("nvidia/")
        ):
            if self._provider is not None and self._provider_kind == "nvidia":
                return self._provider
            cfg = replace(self.config, model_name=nvidia_model)
            self._provider = NvidiaEmbeddingProvider(
                cfg, nvidia_key, nvidia_base_url
            )
            self._provider_kind = "nvidia"
            self._provider_is_openai = False
            self.logger.info(
                "embedding_provider_selected",
                provider="nvidia",
                model=nvidia_model,
                dimension=NvidiaEmbeddingProvider.DIMENSION,
            )
            return self._provider

        if self._is_real_gemini_key(gemini_key):
            if self._provider is not None and self._provider_kind == "gemini":
                return self._provider
            try:
                from docintel_api.kernel.settings import get_settings as _gs

                dim = int(_gs().embedding_dim)
            except Exception:
                dim = 1024
            cfg = replace(self.config, model_name=gemini_model)
            self._provider = GeminiEmbeddingProvider(
                cfg, gemini_key, gemini_base_url, output_dimensionality=dim,
            )
            self._provider_kind = "gemini"
            self._provider_is_openai = False
            self.logger.info(
                "embedding_provider_selected",
                provider="gemini",
                model=f"google/{self._provider.model_name}",
                dimension=dim,
            )
            return self._provider

        effective_key = api_key or self.api_key
        use_openai = self._is_real_openai_key(effective_key)
        if self._provider is not None and self._provider_is_openai == use_openai:
            return self._provider
        if use_openai:
            self._provider = OpenAIEmbeddingProvider(self.config, effective_key)
        else:
            self.logger.info(
                "embedding_provider_offline — using LocalEmbeddingProvider "
                "(set APP_GOOGLE_API_KEY to a real Gemini key for real vectors)"
            )
            self._provider = LocalEmbeddingProvider(self.config)
        self._provider_is_openai = use_openai
        return self._provider

    @staticmethod
    def _is_real_openai_key(api_key: Optional[str]) -> bool:
        """True if the configured OpenAI key is a real, non-placeholder key."""
        if not api_key:
            return False
        lowered = api_key.lower()
        if not lowered.startswith("sk-"):
            return False
        if lowered.startswith(("sk-dev", "sk-ant-dev")):
            return False
        return True

    async def generate_embedding(
        self,
        text: str,
        api_key: Optional[str] = None,
        timeout_seconds: Optional[int] = None,
        input_type: Optional[str] = None,
    ) -> EmbeddingResult:
        """Generate embedding for a single text with retry and caching.

        Args:
            text: Text to embed
            api_key: API key for the embedding provider
            timeout_seconds: Timeout for the request
            input_type: ``"query"`` or ``"passage"``. Only meaningful for
                asymmetric retrieval models (NVIDIA embedqa). Queries and
                passages land in separate cache namespaces because they are
                different vectors for the same text.

        Returns:
            EmbeddingResult with vector and metadata

        Raises:
            ValueError: If all retry attempts fail
        """
        if not text.strip():
            raise ValueError("Cannot embed empty text")

        provider = self.get_provider(api_key)
        if isinstance(provider, NvidiaEmbeddingProvider):
            mode = provider._normalise_input_type(input_type)
            cache_model = f"nvidia:{provider.config.model_name}:{mode}"
        elif isinstance(provider, OpenAIEmbeddingProvider):
            cache_model = f"openai:{self.config.model_name}"
        else:
            cache_model = f"local-hash:{provider.dim}"

        # Keep local and remote vectors in separate cache namespaces. They are
        # different vector spaces even when the configured model name matches.
        cached_data = await self._cache.get(text, cache_model)
        if cached_data:
            self.logger.debug("embedding_cache_hit", model_name=cache_model)
            return EmbeddingResult(
                vector=cached_data["vector"],
                model_name=cached_data["model_name"],
                model_version=cached_data.get("model_version"),
                vector_dimension=cached_data["vector_dimension"],
                is_normalized=cached_data["is_normalized"],
                embedding_cost_usd=None,  # Cost not tracked for cached
                token_count=cached_data.get("token_count"),
                embedding_latency_ms=0,
                cached=True,
            )

        # Generate with retry
        last_error = None

        for attempt in range(self.config.retry_attempts):
            try:
                if isinstance(provider, NvidiaEmbeddingProvider):
                    result = await provider.generate_embedding(
                        text, timeout_seconds, input_type=input_type
                    )
                else:
                    result = await provider.generate_embedding(text, timeout_seconds)

                # Cache successful result
                await self._cache.set(text, cache_model, {
                    "vector": result.vector,
                    "model_name": result.model_name,
                    "model_version": result.model_version,
                    "vector_dimension": result.vector_dimension,
                    "is_normalized": result.is_normalized,
                    "token_count": result.token_count,
                })

                return result

            except Exception as exc:
                last_error = exc
                self.logger.warning(
                    "embedding_attempt_failed",
                    attempt=attempt + 1,
                    max_attempts=self.config.retry_attempts,
                    error=str(exc),
                )

                if attempt < self.config.retry_attempts - 1:
                    # Wait before retrying (exponential backoff)
                    delay = self.config.retry_delay_seconds * (2 ** attempt)
                    await asyncio.sleep(delay)

        # All attempts failed
        error_message = f"All {self.config.retry_attempts} embedding attempts failed: {last_error}"
        self.logger.error(
            "embedding_all_attempts_failed",
            error=error_message,
        )
        raise ValueError(error_message) from last_error

    async def generate_embeddings_batch(
        self,
        texts: list[str],
        api_key: Optional[str] = None,
        timeout_seconds: Optional[int] = None,
    ) -> list[EmbeddingResult]:
        """Generate embeddings for multiple texts with retry and caching.

        Args:
            texts: List of texts to embed
            api_key: API key for the embedding provider
            timeout_seconds: Timeout for the batch request

        Returns:
            List of EmbeddingResult

        Raises:
            ValueError: If batch generation fails
        """
        if not texts:
            return []

        self.logger.info(
            "batch_embedding_started",
            text_count=len(texts),
            model_name=self.config.model_name,
            batch_size=self.config.batch_size,
        )

        results = []
        failed_indices = []

        # Process texts
        for i, text in enumerate(texts):
            if not text.strip():
                # Add empty result for empty text
                results.append(EmbeddingResult(
                    vector=[],
                    model_name=self.config.model_name,
                    model_version=self.config.model_version,
                    vector_dimension=0,
                    is_normalized=False,
                    embedding_cost_usd=None,
                    token_count=None,
                    embedding_latency_ms=0,
                    cached=False,
                ))
                continue

            try:
                result = await self.generate_embedding(text, api_key, timeout_seconds)
                results.append(result)
            except Exception as exc:
                self.logger.error(
                    "batch_item_failed",
                    index=i,
                    text_length=len(text),
                    error=str(exc),
                )
                failed_indices.append(i)
                # Add failure result
                results.append(EmbeddingResult(
                    vector=[],
                    model_name=self.config.model_name,
                    model_version=self.config.model_version,
                    vector_dimension=0,
                    is_normalized=False,
                    embedding_cost_usd=None,
                    token_count=None,
                    embedding_latency_ms=0,
                    cached=False,
                ))

        success_count = len(results) - len(failed_indices)
        self.logger.info(
            "batch_embedding_completed",
            text_count=len(texts),
            success_count=success_count,
            failed_count=len(failed_indices),
        )

        if failed_indices and not self.config.retry_attempts:
            raise ValueError(f"Failed to embed {len(failed_indices)} texts in batch")

        return results

    async def clear_cache(self, model_name: Optional[str] = None) -> None:
        """Clear embedding cache.

        Args:
            model_name: Optional model name filter
        """
        try:
            redis = await self._get_redis()

            if model_name:
                # Clear cache for specific model
                pattern = f"embedding:{model_name}:*"
            else:
                # Clear all embedding cache
                pattern = "embedding:*"

            keys = []
            async for key in redis.scan_iter(match=pattern):
                keys.append(key)

            if keys:
                await redis.delete(*keys)
                self.logger.info(
                    "cache_cleared",
                    pattern=pattern,
                    keys_count=len(keys),
                )

        except Exception as exc:
            self.logger.warning(
                "cache_clear_failed",
                error=str(exc),
            )


class EmbeddingCostTracker:
    """Track embedding costs and usage."""

    def __init__(self):
        self.total_cost_usd = Decimal("0")
        self.total_tokens = 0
        self.total_embeddings = 0
        self.model_costs: dict[str, Decimal] = {}
        self.logger = get_logger(__name__)

    def record_embedding(
        self,
        model_name: str,
        cost_usd: Optional[Decimal],
        token_count: Optional[int],
    ) -> None:
        """Record embedding cost and usage.

        Args:
            model_name: Model name
            cost_usd: Cost in USD
            token_count: Token count
        """
        if cost_usd:
            self.total_cost_usd += cost_usd
            if model_name not in self.model_costs:
                self.model_costs[model_name] = Decimal("0")
            self.model_costs[model_name] += cost_usd

        if token_count:
            self.total_tokens += token_count

        self.total_embeddings += 1

    def get_statistics(self) -> dict[str, Any]:
        """Get cost and usage statistics.

        Returns:
            Dict with cost and usage statistics
        """
        return {
            "total_cost_usd": float(self.total_cost_usd),
            "total_tokens": self.total_tokens,
            "total_embeddings": self.total_embeddings,
            "average_tokens_per_embedding": (
                self.total_tokens / self.total_embeddings if self.total_embeddings > 0 else 0
            ),
            "average_cost_per_1k_tokens": (
                float(self.total_cost_usd) / (self.total_tokens / 1000) if self.total_tokens > 0 else 0
            ),
            "cost_by_model": {k: float(v) for k, v in self.model_costs.items()},
        }

    def reset(self) -> None:
        """Reset all tracking data."""
        self.total_cost_usd = Decimal("0")
        self.total_tokens = 0
        self.total_embeddings = 0
        self.model_costs = {}