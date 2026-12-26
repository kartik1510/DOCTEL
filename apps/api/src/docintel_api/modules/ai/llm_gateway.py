"""LLM Gateway.

Provider abstraction layer for multiple LLM providers including:
- Google Gemini / Google AI Studio (DEFAULT production provider)
- OpenAI
- Anthropic
- NVIDIA (optional backup; OpenAI-compatible surface at integrate.api.nvidia.com/v1)
- Ollama
- OpenRouter

Implements retry policy, timeout handling, rate limit handling,
provider failover, cost tracking, and token accounting.

Per Sprint 6 requirements.
"""

from __future__ import annotations

import logging
import time
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
from typing import Any, Optional, Generator

logger = logging.getLogger(__name__)


class ProviderType(Enum):
    """Supported LLM providers."""

    OPENAI = "openai"
    ANTHROPIC = "anthropic"
    GOOGLE = "google"
    NVIDIA = "nvidia"
    OLLAMA = "ollama"
    OPENROUTER = "openrouter"
    MOCK = "mock"


@dataclass
class LLMRequest:
    """Request to LLM provider."""

    provider: ProviderType
    model: str
    messages: list[dict[str, str]]
    temperature: float = 0.7
    max_tokens: int = 1024
    top_p: float = 0.95
    stream: bool = False
    metadata: dict[str, Any] | None = None


@dataclass
class LLMResponse:
    """Response from LLM provider."""

    content: str
    model: str
    provider: ProviderType
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    finish_reason: str | None
    raw_response: dict[str, Any]
    latency_ms: int
    cost_usd: Decimal
    metadata: dict[str, Any] | None = None


@dataclass
class LLMError:
    """Error from LLM provider."""

    provider: ProviderType
    error_type: str
    error_message: str
    retryable: bool
    raw_error: Any | None = None


@dataclass
class StreamChunk:
    """A chunk from streaming response."""

    content: str
    delta: str
    finish_reason: str | None
    provider: ProviderType
    metadata: dict[str, Any] | None = None


# Cost per 1K tokens for various models (approximate)
MODEL_COSTS = {
    # OpenAI
    "gpt-4o": {"input": 0.005, "output": 0.015},
    "gpt-4o-mini": {"input": 0.00015, "output": 0.0006},
    "gpt-4-turbo": {"input": 0.01, "output": 0.03},
    "gpt-4": {"input": 0.03, "output": 0.06},
    "gpt-3.5-turbo": {"input": 0.0015, "output": 0.002},
    # Anthropic
    "claude-3-5-sonnet-20241022": {"input": 0.003, "output": 0.015},
    "claude-3-opus-20240229": {"input": 0.015, "output": 0.075},
    "claude-3-sonnet-20240229": {"input": 0.003, "output": 0.015},
    "claude-3-haiku-20240307": {"input": 0.00025, "output": 0.00125},
    # Google — Gemini is the default production provider. Prices are per 1K
    # tokens (Google publishes per-1M; divided by 1000 here to match the
    # units `calculate_cost` assumes).
    #
    # `gemini-flash-latest` / `gemini-pro-latest` are moving aliases, so their
    # cost is the current price of the generation they resolve to. Verified
    # against the live ListModels catalogue: `gemini-flash-latest` currently
    # resolves to a 3.x Flash model.
    "gemini-flash-latest": {"input": 0.0003, "output": 0.0025},
    "gemini-flash-lite-latest": {"input": 0.0001, "output": 0.0004},
    "gemini-pro-latest": {"input": 0.00125, "output": 0.010},
    "gemini-3-flash-preview": {"input": 0.0003, "output": 0.0025},
    "gemini-3.5-flash": {"input": 0.0003, "output": 0.0025},
    "gemini-3.6-flash": {"input": 0.0003, "output": 0.0025},
    "gemini-2.0-flash": {"input": 0.0001, "output": 0.0004},
    "gemini-1.5-pro": {"input": 0.00125, "output": 0.005},
    "gemini-1.5-flash": {"input": 0.000075, "output": 0.0003},
}

#: Default Google AI Studio OpenAI-compatible base URL. Gemini exposes an
#: OpenAI-shaped ``/chat/completions`` surface here, which lets us reuse the
#: already-vendored ``openai`` SDK instead of adding a new dependency (and
#: rebuilding the worker image) for a second HTTP client.
GOOGLE_OPENAI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai"

#: Native Gemini REST base URL — used for ``countTokens``, which the
#: OpenAI-compatible shim does not expose.
GOOGLE_NATIVE_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"


class BaseLLMProvider(ABC):
    """Abstract base class for LLM providers."""

    def __init__(self, api_key: str, timeout: int = 60):
        """Initialize provider.

        Args:
            api_key: API key for the provider
            timeout: Request timeout in seconds
        """
        self.api_key = api_key
        self.timeout = timeout

    @abstractmethod
    def generate(self, request: LLMRequest) -> LLMResponse:
        """Generate a response from the LLM.

        Args:
            request: LLM request

        Returns:
            LLM response
        """
        pass

    @abstractmethod
    def generate_stream(self, request: LLMRequest) -> Generator[StreamChunk, None, None]:
        """Generate a streaming response from the LLM.

        Args:
            request: LLM request

        Yields:
            Stream chunks
        """
        pass

    @abstractmethod
    def count_tokens(self, text: str, model: str) -> int:
        """Count tokens in text.

        Args:
            text: Text to count tokens for
            model: Model name

        Returns:
            Token count
        """
        pass

    def calculate_cost(
        self, prompt_tokens: int, completion_tokens: int, model: str
    ) -> Decimal:
        """Calculate cost for token usage.

        Args:
            prompt_tokens: Number of prompt tokens
            completion_tokens: Number of completion tokens
            model: Model name

        Returns:
            Cost in USD
        """
        if model not in MODEL_COSTS:
            logger.warning(f"Unknown model {model}, using default cost calculation")
            return Decimal("0.0")

        costs = MODEL_COSTS[model]
        input_cost = Decimal(str(costs["input"])) * Decimal(prompt_tokens) / Decimal("1000")
        output_cost = Decimal(str(costs["output"])) * Decimal(completion_tokens) / Decimal("1000")
        return input_cost + output_cost


class OpenAIProvider(BaseLLMProvider):
    """OpenAI API provider."""

    def __init__(self, api_key: str, timeout: int = 60):
        """Initialize OpenAI provider.

        Args:
            api_key: OpenAI API key
            timeout: Request timeout in seconds
        """
        super().__init__(api_key, timeout)
        try:
            import openai
            self.client = openai.OpenAI(api_key=api_key, timeout=timeout)
        except ImportError:
            logger.error("OpenAI package not installed")
            raise

    def generate(self, request: LLMRequest) -> LLMResponse:
        """Generate response using OpenAI API.

        Args:
            request: LLM request

        Returns:
            LLM response
        """
        start_time = time.time()

        try:
            response = self.client.chat.completions.create(
                model=request.model,
                messages=request.messages,
                temperature=request.temperature,
                max_tokens=request.max_tokens,
                top_p=request.top_p,
                stream=False,
            )

            latency_ms = int((time.time() - start_time) * 1000)

            usage = response.usage
            prompt_tokens = usage.prompt_tokens
            completion_tokens = usage.completion_tokens
            total_tokens = usage.total_tokens

            cost = self.calculate_cost(prompt_tokens, completion_tokens, request.model)

            return LLMResponse(
                content=response.choices[0].message.content or "",
                model=response.model,
                provider=ProviderType.OPENAI,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                finish_reason=response.choices[0].finish_reason,
                raw_response=response.model_dump(),
                latency_ms=latency_ms,
                cost_usd=cost,
                metadata=request.metadata,
            )

        except Exception as e:
            logger.error(f"OpenAI API error: {e}")
            raise

    def generate_stream(self, request: LLMRequest) -> Generator[StreamChunk, None, None]:
        """Generate streaming response using OpenAI API.

        Args:
            request: LLM request

        Yields:
            Stream chunks
        """
        try:
            stream = self.client.chat.completions.create(
                model=request.model,
                messages=request.messages,
                temperature=request.temperature,
                max_tokens=request.max_tokens,
                top_p=request.top_p,
                stream=True,
            )

            for chunk in stream:
                if chunk.choices and chunk.choices[0].delta.content:
                    yield StreamChunk(
                        content=chunk.choices[0].delta.content,
                        delta=chunk.choices[0].delta.content,
                        finish_reason=chunk.choices[0].finish_reason,
                        provider=ProviderType.OPENAI,
                        metadata=request.metadata,
                    )

        except Exception as e:
            logger.error(f"OpenAI streaming error: {e}")
            raise

    def count_tokens(self, text: str, model: str) -> int:
        """Count tokens using OpenAI tokenizer.

        Args:
            text: Text to count tokens for
            model: Model name

        Returns:
            Token count
        """
        try:
            import tiktoken
            encoding = tiktoken.encoding_for_model(model)
            return len(encoding.encode(text))
        except ImportError:
            logger.warning("tiktoken not installed, using rough estimate")
            return len(text) // 4


class GeminiProvider(BaseLLMProvider):
    """Google AI Studio (Gemini API) provider — the production default.

    Implementation notes, all verified against the live endpoint:

    * **Transport.** Google exposes an OpenAI-compatible surface at
      ``generativelanguage.googleapis.com/v1beta/openai``, so we reuse the
      already-vendored ``openai`` SDK rather than adding ``google-genai``.
      That keeps the dependency set (and the worker image) unchanged, and
      means role mapping, streaming deltas, and ``usage`` accounting all
      follow the same code path as the other OpenAI-shaped providers.
      Gemini's native ``role: "model"`` quirk is handled by the shim, which
      accepts ``system``/``user``/``assistant`` as-is.
    * **Thinking models.** ``gemini-flash-latest`` resolves to a Gemini 3.x
      Flash model that spends tokens on internal reasoning before emitting
      any text. Those tokens count against ``max_tokens``, so a small budget
      can be consumed entirely by reasoning and return an EMPTY completion
      with ``finish_reason="length"``. Two mitigations: ``reasoning_effort``
      is sent to cap the thinking budget, and an empty completion is
      surfaced as a structured, non-raising response (see ``generate``).
    * **Token counting.** The OpenAI shim has no tokenizer endpoint, so
      ``count_tokens`` calls the native ``:countTokens`` REST method.
    """

    #: Model used when a request does not name one.
    DEFAULT_MODEL = "gemini-flash-latest"

    def __init__(
        self,
        api_key: str,
        timeout: int = 60,
        *,
        base_url: str = GOOGLE_OPENAI_BASE_URL,
        chat_model: str = DEFAULT_MODEL,
        reasoning_effort: str | None = "low",
    ):
        """Initialize the Gemini provider.

        Args:
            api_key: Google AI Studio API key.
            timeout: Request timeout in seconds.
            base_url: OpenAI-compatible base URL for the Gemini API.
            chat_model: Model to use when the request does not specify one.
            reasoning_effort: Thinking budget hint (``"low"``/``"medium"``/
                ``"high"``, or ``None`` to let the model decide). Gemini 3.x
                rejects a zero thinking budget, so ``"low"`` is the floor.
        """
        super().__init__(api_key, timeout)
        self.base_url = base_url
        self.chat_model = chat_model
        self.reasoning_effort = reasoning_effort
        try:
            import openai

            self.client = openai.OpenAI(
                api_key=api_key,
                base_url=base_url,
                timeout=timeout,
            )
        except ImportError:
            logger.error("OpenAI package not installed (required by GeminiProvider)")
            raise

    def _request_kwargs(self, request: LLMRequest) -> dict[str, Any]:
        """Build the kwargs shared by the streaming and non-streaming calls."""
        kwargs: dict[str, Any] = {
            "model": request.model or self.chat_model,
            "messages": request.messages,
            "temperature": request.temperature,
            "max_tokens": request.max_tokens,
            "top_p": request.top_p,
        }
        if self.reasoning_effort:
            # Caps how many tokens Gemini spends thinking before answering.
            # Accepted by the OpenAI-compatible shim; ignored by models that
            # do not reason, so it is safe to always send.
            kwargs["reasoning_effort"] = self.reasoning_effort
        return kwargs

    def generate(self, request: LLMRequest) -> LLMResponse:
        """Generate a response via the Gemini OpenAI-compatible surface."""
        start_time = time.time()

        try:
            response = self.client.chat.completions.create(
                **self._request_kwargs(request), stream=False
            )

            latency_ms = int((time.time() - start_time) * 1000)

            choice = response.choices[0] if response.choices else None
            content = (choice.message.content or "") if choice else ""
            finish_reason = choice.finish_reason if choice else None

            usage = response.usage
            prompt_tokens = usage.prompt_tokens if usage else 0
            completion_tokens = usage.completion_tokens if usage else 0
            total_tokens = (
                usage.total_tokens if usage else prompt_tokens + completion_tokens
            )

            metadata = dict(request.metadata or {})
            if not content:
                # A thinking model can burn the whole budget on reasoning and
                # return no text. That is a real, billable response — not an
                # exception — so we annotate it and let the caller decide
                # rather than retrying (which would just spend more tokens).
                logger.warning(
                    "gemini_empty_completion model=%s finish_reason=%s "
                    "total_tokens=%s — raise max_tokens or lower reasoning_effort",
                    response.model,
                    finish_reason,
                    total_tokens,
                )
                metadata["empty_completion"] = True
                metadata["empty_completion_reason"] = finish_reason

            return LLMResponse(
                content=content,
                model=response.model,
                provider=ProviderType.GOOGLE,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                finish_reason=finish_reason,
                raw_response=response.model_dump(),
                latency_ms=latency_ms,
                cost_usd=self.calculate_cost(
                    prompt_tokens, completion_tokens, response.model
                ),
                metadata=metadata or None,
            )

        except Exception as e:
            logger.error(f"Gemini API error: {e}")
            raise

    def generate_stream(self, request: LLMRequest) -> Generator[StreamChunk, None, None]:
        """Stream a response via the Gemini OpenAI-compatible surface.

        This is deliberately a *synchronous* generator: the chat route bridges
        it to SSE with ``asyncio.to_thread(next, ...)``, so an async generator
        here would hang the stream.
        """
        try:
            stream = self.client.chat.completions.create(
                **self._request_kwargs(request), stream=True
            )

            emitted_any = False
            last_finish_reason: str | None = None

            for chunk in stream:
                if not chunk.choices:
                    continue
                choice = chunk.choices[0]
                if choice.finish_reason:
                    last_finish_reason = choice.finish_reason
                delta = getattr(choice.delta, "content", None) or ""
                if not delta:
                    # Gemini emits reasoning-only frames with no text (they
                    # carry a thought signature instead). Skip them rather
                    # than pushing empty SSE tokens to the browser.
                    continue
                emitted_any = True
                yield StreamChunk(
                    content=delta,
                    delta=delta,
                    finish_reason=choice.finish_reason,
                    provider=ProviderType.GOOGLE,
                    metadata=request.metadata,
                )

            if not emitted_any:
                # The whole budget went to reasoning. Close the stream cleanly
                # so the SSE consumer terminates instead of waiting forever.
                logger.warning(
                    "gemini_empty_stream model=%s finish_reason=%s",
                    request.model or self.chat_model,
                    last_finish_reason,
                )
                metadata = dict(request.metadata or {})
                metadata["empty_completion"] = True
                metadata["empty_completion_reason"] = last_finish_reason
                yield StreamChunk(
                    content="",
                    delta="",
                    finish_reason=last_finish_reason or "stop",
                    provider=ProviderType.GOOGLE,
                    metadata=metadata,
                )

        except Exception as e:
            logger.error(f"Gemini streaming error: {e}")
            raise

    def count_tokens(self, text: str, model: str) -> int:
        """Count tokens with Gemini's native ``:countTokens`` endpoint.

        The OpenAI-compatible shim does not expose a tokenizer, so this calls
        the native REST surface directly and degrades to the ~4-chars-per-token
        estimate if the call fails (offline, quota, transport error).
        """
        model_id = (model or self.chat_model).split("/")[-1]
        try:
            import httpx

            response = httpx.post(
                f"{GOOGLE_NATIVE_BASE_URL}/models/{model_id}:countTokens",
                headers={
                    "x-goog-api-key": self.api_key,
                    "Content-Type": "application/json",
                },
                json={"contents": [{"parts": [{"text": text}]}]},
                timeout=min(self.timeout, 10),
            )
            response.raise_for_status()
            total = response.json().get("totalTokens")
            if isinstance(total, int) and total >= 0:
                return total
            raise ValueError(f"unexpected countTokens payload: {response.text[:200]}")
        except Exception as e:
            logger.warning(f"Gemini countTokens failed, using estimate: {e}")
            return len(text) // 4


class NvidiaProvider(BaseLLMProvider):
    """NVIDIA NIM provider — optional backup provider.

    Gemini is the production default (see :class:`GeminiProvider`); NVIDIA is
    retained so deployments holding an ``nvapi-`` key can fail over to it or
    request it explicitly per call.

    NVIDIA's hosted endpoints (integrate.api.nvidia.com/v1) expose an
    OpenAI-compatible chat/completions surface, so we reuse the OpenAI
    SDK pointed at the NVIDIA base URL. The provider is configured
    externally by ``LLMGateway`` via the ``base_url`` config key; we
    keep that name (rather than a constructor argument) to match the
    generic ``dict[str, Any]`` config shape used elsewhere.
    """

    def __init__(
        self,
        api_key: str,
        timeout: int = 60,
        *,
        base_url: str = "https://integrate.api.nvidia.com/v1",
    ):
        """Initialize NVIDIA provider.

        Args:
            api_key: NVIDIA API key (prefix ``nvapi-``).
            timeout: Request timeout in seconds.
            base_url: NVIDIA integration base URL.
        """
        super().__init__(api_key, timeout)
        self.base_url = base_url
        try:
            import openai
            self.client = openai.OpenAI(
                api_key=api_key,
                base_url=base_url,
                timeout=timeout,
            )
        except ImportError:
            logger.error("OpenAI package not installed (required by NvidiaProvider)")
            raise

    def generate(self, request: LLMRequest) -> LLMResponse:
        """Generate response via the NVIDIA NIM OpenAI-compatible surface."""
        start_time = time.time()

        try:
            response = self.client.chat.completions.create(
                model=request.model,
                messages=request.messages,
                temperature=request.temperature,
                max_tokens=request.max_tokens,
                top_p=request.top_p,
                stream=False,
            )

            latency_ms = int((time.time() - start_time) * 1000)

            usage = response.usage
            prompt_tokens = usage.prompt_tokens if usage else 0
            completion_tokens = usage.completion_tokens if usage else 0
            total_tokens = usage.total_tokens if usage else prompt_tokens + completion_tokens

            # NVIDIA has no first-party pricing for OSS models like
            # gpt-oss-120b, so we surface the zero-cost path and let
            # upstream cost tracking skip the calculation rather than
            # fabricate a price.
            cost = Decimal("0.0")

            return LLMResponse(
                content=response.choices[0].message.content or "",
                model=response.model,
                provider=ProviderType.NVIDIA,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                finish_reason=response.choices[0].finish_reason,
                raw_response=response.model_dump(),
                latency_ms=latency_ms,
                cost_usd=cost,
                metadata=request.metadata,
            )

        except Exception as e:
            logger.error(f"NVIDIA API error: {e}")
            raise

    def generate_stream(self, request: LLMRequest) -> Generator[StreamChunk, None, None]:
        """Stream response via the NVIDIA NIM OpenAI-compatible surface."""
        try:
            stream = self.client.chat.completions.create(
                model=request.model,
                messages=request.messages,
                temperature=request.temperature,
                max_tokens=request.max_tokens,
                top_p=request.top_p,
                stream=True,
            )

            for chunk in stream:
                if chunk.choices and chunk.choices[0].delta.content:
                    yield StreamChunk(
                        content=chunk.choices[0].delta.content,
                        delta=chunk.choices[0].delta.content,
                        finish_reason=chunk.choices[0].finish_reason,
                        provider=ProviderType.NVIDIA,
                        metadata=request.metadata,
                    )

        except Exception as e:
            logger.error(f"NVIDIA streaming error: {e}")
            raise

    def count_tokens(self, text: str, model: str) -> int:
        """Token count is approximated; NVIDIA endpoints do not expose tokenizers."""
        return len(text) // 4


class AnthropicProvider(BaseLLMProvider):
    """Anthropic Claude provider."""

    def __init__(self, api_key: str, timeout: int = 60):
        """Initialize Anthropic provider.

        Args:
            api_key: Anthropic API key
            timeout: Request timeout in seconds
        """
        super().__init__(api_key, timeout)
        try:
            import anthropic
            self.client = anthropic.Anthropic(api_key=api_key, timeout=timeout)
        except ImportError:
            logger.error("Anthropic package not installed")
            raise

    def generate(self, request: LLMRequest) -> LLMResponse:
        """Generate response using Anthropic API.

        Args:
            request: LLM request

        Returns:
            LLM response
        """
        start_time = time.time()

        try:
            # Convert OpenAI-style messages to Anthropic format
            system_prompt = ""
            messages = []
            for msg in request.messages:
                if msg["role"] == "system":
                    system_prompt = msg["content"]
                else:
                    messages.append({"role": msg["role"], "content": msg["content"]})

            response = self.client.messages.create(
                model=request.model,
                system=system_prompt,
                messages=messages,
                temperature=request.temperature,
                max_tokens=request.max_tokens,
                top_p=request.top_p,
            )

            latency_ms = int((time.time() - start_time) * 1000)

            usage = response.usage
            prompt_tokens = usage.input_tokens
            completion_tokens = usage.output_tokens
            total_tokens = prompt_tokens + completion_tokens

            cost = self.calculate_cost(prompt_tokens, completion_tokens, request.model)

            return LLMResponse(
                content=response.content[0].text,
                model=response.model,
                provider=ProviderType.ANTHROPIC,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                finish_reason=response.stop_reason,
                raw_response=response.model_dump(),
                latency_ms=latency_ms,
                cost_usd=cost,
                metadata=request.metadata,
            )

        except Exception as e:
            logger.error(f"Anthropic API error: {e}")
            raise

    def generate_stream(self, request: LLMRequest) -> Generator[StreamChunk, None, None]:
        """Generate streaming response using Anthropic API.

        Args:
            request: LLM request

        Yields:
            Stream chunks
        """
        try:
            # Convert messages format
            system_prompt = ""
            messages = []
            for msg in request.messages:
                if msg["role"] == "system":
                    system_prompt = msg["content"]
                else:
                    messages.append({"role": msg["role"], "content": msg["content"]})

            with self.client.messages.stream(
                model=request.model,
                system=system_prompt,
                messages=messages,
                temperature=request.temperature,
                max_tokens=request.max_tokens,
                top_p=request.top_p,
            ) as stream:
                for text in stream.text_stream:
                    yield StreamChunk(
                        content=text,
                        delta=text,
                        finish_reason=None,
                        provider=ProviderType.ANTHROPIC,
                        metadata=request.metadata,
                    )

        except Exception as e:
            logger.error(f"Anthropic streaming error: {e}")
            raise

    def count_tokens(self, text: str, model: str) -> int:
        """Count tokens using Anthropic tokenizer.

        Args:
            text: Text to count tokens for
            model: Model name

        Returns:
            Token count
        """
        # Rough estimate - Anthropic doesn't expose tokenizer
        return len(text) // 4


class MockProvider(BaseLLMProvider):
    """Mock provider for testing and offline dev.

    Synthesises a useful, grounded placeholder response from the retrieved
    context that the chat route attaches to the user message. Without this
    the placeholder ``APP_OPENAI_API_KEY`` would 401 every chat during local
    QA; with it, the Ask page returns a real answer that quotes the top
    chunks, cites the source documents, and is clearly labelled as a
    simulated completion so users know to wire a real key for production.

    The provider is wired in ``LLMGateway._initialize_providers`` whenever
    the configured key is a placeholder or empty.
    """

    _SIMULATED_NOTICE = (
        "_This response is a simulated completion generated by the offline "
        "mock provider because no real LLM credentials are configured. Set "
        "`APP_GOOGLE_API_KEY` in `.env` (or the secrets file) and restart the "
        "API to swap in a live grounded Gemini model. The retrieval, ranking, "
        "and citation pipeline above is real — only the language model is "
        "faked._"
    )

    def __init__(self, api_key: str = "mock", timeout: int = 60):
        super().__init__(api_key, timeout)

    @staticmethod
    def _split_user_message(content: str) -> tuple[str, list[dict[str, str]]]:
        """Split the assembled user message into (query, parsed_sources).

        The chat route concatenates ``components.retrieved_context`` with
        ``components.user_query`` (in that order) before handing the result
        off to the provider. We split them back apart so the mock can
        synthesise an answer that actually uses the retrieved chunks.
        """
        text = (content or "").strip()
        if not text:
            return "", []

        sources: list[dict[str, str]] = []
        query = text
        # ``Retrieved Context:`` is the marker the prompt builder uses; we
        # only split on the first occurrence to preserve the user query
        # even if it contains the word "Context".
        marker = "Retrieved Context:"
        idx = text.find(marker)
        if idx != -1:
            ctx_block = text[idx + len(marker):].lstrip("\n")
            # The user query is whatever comes after the chunks section —
            # heuristically the last paragraph of the message.
            tail = ""
            for sep in ("\n\nUser Query:", "\n\nQuery:", "\n\nQuestion:"):
                tail_idx = ctx_block.find(sep)
                if tail_idx != -1:
                    tail = ctx_block[tail_idx + len(sep):].strip()
                    ctx_block = ctx_block[:tail_idx]
                    break
            if not tail:
                # Fall back to "the last non-empty line that's not a chunk".
                # Chunks always start with "[Source N]" so a line that does
                # not is the user query.
                lines = [ln for ln in ctx_block.splitlines() if ln.strip()]
                if lines and not lines[-1].lstrip().startswith("[Source "):
                    tail = lines[-1].strip()
                    ctx_block = "\n".join(lines[:-1]).rstrip()

            sources = MockProvider._parse_sources(ctx_block)
            query = tail or ""

        return query.strip(), sources

    @staticmethod
    def _parse_sources(ctx_block: str) -> list[dict[str, str]]:
        """Parse ``[Source N] (Document: …, Relevance: 0.97)\\n<text>`` blocks."""
        sources: list[dict[str, str]] = []
        if not ctx_block:
            return sources
        # The prompt builder emits the header and meta on a single line:
        # ``[Source 1] (Document: …, Page: 2, Relevance: 0.97)``. Match on
        # the leading prefix and capture the meta from the trailing
        # parenthesised group.
        import re

        header_re = re.compile(r"^\s*\[Source\s+(?P<idx>[^\]]+)\](?P<meta>.*)$")
        lines = ctx_block.splitlines()
        current: dict[str, str] | None = None
        body: list[str] = []
        for line in lines:
            m = header_re.match(line)
            if m:
                if current is not None:
                    current["text"] = "\n".join(body).strip()
                    sources.append(current)
                current = {
                    "index": m.group("idx").strip(),
                    "text": "",
                    "meta": m.group("meta").strip().strip("()"),
                }
                body = []
                continue
            if current is None:
                continue
            body.append(line)
        if current is not None:
            current["text"] = "\n".join(body).strip()
            sources.append(current)
        return sources

    @staticmethod
    def _synthesise_answer(query: str, sources: list[dict[str, str]]) -> str:
        """Build a deterministic, grounded answer from the retrieved chunks.

        We don't have a real language model in mock mode, but the retrieval
        step is real and the top-K chunks are the answer. We pick the
        highest-relevance sources (already sorted by the retriever), quote
        the first sentence of each, and stitch them into a short answer.
        """
        if not sources:
            return (
                "I couldn't find any indexed content that matches your "
                "question in this workspace. Try uploading more documents, "
                "rephrasing, or broadening the workspace."
            )

        # Score each source by extracting its relevance number from the meta
        # line (best-effort). Falls back to declaration order.
        scored: list[tuple[float, dict[str, str]]] = []
        for src in sources:
            meta = src.get("meta", "")
            score = 0.0
            for token in meta.split(","):
                token = token.strip()
                if token.lower().startswith("relevance:"):
                    try:
                        score = float(token.split(":", 1)[1].strip())
                    except ValueError:
                        score = 0.0
                    break
            scored.append((score, src))
        scored.sort(key=lambda x: x[0], reverse=True)

        # Use the top 3 (or fewer) sources for the synthesised answer.
        top = [src for _, src in scored[:3] if src.get("text")]
        if not top:
            return (
                "I retrieved context that matches your question, but the "
                "chunks contained no readable content. The retrieval "
                "pipeline is working — the issue is upstream of the LLM."
            )

        # Pull a clean leading sentence from each chunk (up to ~280 chars)
        # so the answer reads as a real synthesis rather than a raw dump.
        # Also strip trailing prompt-builder metadata that occasionally
        # ends up in the last chunk's body (``Total chunks retrieved: …``).
        answers: list[str] = []
        for src in top:
            text = src["text"].strip()
            for trailing in (
                "\nTotal chunks retrieved:",
                "\nRetrieval method:",
                "\nUser Query:",
            ):
                cut_at = text.find(trailing)
                if cut_at != -1:
                    text = text[:cut_at].rstrip()
            cut = len(text)
            for sep in (". ", ".\n", "? ", "!\n"):
                idx = text.find(sep)
                if 0 < idx < cut:
                    cut = idx + 1
            snippet = text[:cut].strip() or text[:280].strip()
            answers.append(snippet)

        bullet_list = "\n".join(f"- {a}" for a in answers)
        lead = (
            f"Based on the {len(top)} most relevant document(s) I found for "
            f"\"{query}\":\n\n{bullet_list}"
        )
        return lead

    @staticmethod
    def _build_citation_lines(sources: list[dict[str, str]]) -> list[str]:
        """Render the top sources as [Source N] document-id lines for the
        user to see the evidence."""
        out: list[str] = []
        for src in sources[:3]:
            doc_id = ""
            meta = src.get("meta", "")
            for token in meta.split(","):
                token = token.strip()
                if token.lower().startswith("document:"):
                    doc_id = token.split(":", 1)[1].strip()
                    break
            idx = src.get("index", "?")
            label = f"[Source {idx}]"
            if doc_id:
                short = doc_id[:8] if len(doc_id) > 8 else doc_id
                out.append(f"- {label} document `{short}…`")
            else:
                out.append(f"- {label}")
        return out

    def _compose(self, request: LLMRequest) -> str:
        """Build a grounded placeholder response for dev."""
        last_user_content = ""
        for msg in reversed(request.messages):
            if msg.get("role") == "user":
                last_user_content = (msg.get("content") or "").strip()
                break

        if not last_user_content:
            return (
                "Hello! I'm running in mock mode because no real LLM "
                "credentials are configured. Set APP_NVIDIA_API_KEY "
                "(or APP_OPENAI_API_KEY) to enable a live provider."
            )

        query, sources = self._split_user_message(last_user_content)

        if not query and not sources:
            return (
                "I received your message but couldn't detect a question or "
                "any retrieved context. Try rephrasing the question or "
                "uploading documents to the workspace first."
            )

        answer = self._synthesise_answer(query, sources)
        citation_lines = self._build_citation_lines(sources)

        sections: list[str] = [answer]
        if citation_lines:
            sections.append("**Sources used**\n" + "\n".join(citation_lines))
        sections.append(self._SIMULATED_NOTICE)

        return "\n\n".join(sections)

    def generate(self, request: LLMRequest) -> LLMResponse:
        start_time = time.time()
        mock_response = self._compose(request)
        latency_ms = int((time.time() - start_time) * 1000)

        prompt_text = " ".join(msg["content"] for msg in request.messages)
        prompt_tokens = len(prompt_text) // 4
        completion_tokens = len(mock_response) // 4
        total_tokens = prompt_tokens + completion_tokens

        return LLMResponse(
            content=mock_response,
            model=request.model,
            provider=ProviderType.MOCK,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            finish_reason="stop",
            raw_response={"mock": True, "grounded": True},
            latency_ms=latency_ms,
            cost_usd=Decimal("0.0"),
            metadata=request.metadata,
        )

    def generate_stream(self, request: LLMRequest) -> Generator[StreamChunk, None, None]:
        mock_response = self._compose(request)
        # Stream word by word so streaming tests exercise the SSE path.
        words = mock_response.split()
        for i, word in enumerate(words):
            is_last = i == len(words) - 1
            yield StreamChunk(
                content=word + " ",
                delta=word + " ",
                finish_reason="stop" if is_last else None,
                provider=ProviderType.MOCK,
                metadata=request.metadata,
            )

    def count_tokens(self, text: str, model: str) -> int:
        return len(text) // 4


class LLMGateway:
    """Gateway for managing multiple LLM providers.

    Provides unified interface for different LLM providers with
    retry logic, failover, and cost tracking.
    """

    def __init__(
        self,
        provider_configs: dict[ProviderType, dict[str, Any]],
        default_provider: ProviderType = ProviderType.OPENAI,
        max_retries: int = 3,
        retry_delay: float = 1.0,
    ):
        """Initialize LLM gateway.

        Args:
            provider_configs: Configuration for each provider
            default_provider: Default provider to use
            max_retries: Maximum number of retries
            retry_delay: Delay between retries in seconds
        """
        self.default_provider = default_provider
        self.max_retries = max_retries
        self.retry_delay = retry_delay

        self.providers: dict[ProviderType, BaseLLMProvider] = {}
        self._initialize_providers(provider_configs)

    def _initialize_providers(self, configs: dict[ProviderType, dict[str, Any]]) -> None:
        """Initialize configured providers.

        When a configured provider's API key looks like a placeholder
        (``sk-dev-*``, ``sk-ant-dev-*``, etc.) the gateway transparently
        installs :class:`MockProvider` instead of constructing the real
        SDK client, so unit tests and offline dev environments don't
        crash on placeholder credentials.
        """
        for provider_type, config in configs.items():
            try:
                api_key = config.get("api_key", "") or ""
                timeout = config.get("timeout", 60)
                placeholder = self._is_placeholder_key(api_key, provider_type)

                if placeholder:
                    logger.warning(
                        "provider_key_placeholder provider=%s — using MockProvider",
                        provider_type.value,
                    )
                    self.providers[provider_type] = MockProvider(api_key, timeout)
                    continue

                if provider_type == ProviderType.GOOGLE:
                    self.providers[provider_type] = GeminiProvider(
                        api_key,
                        timeout,
                        base_url=config.get("base_url", GOOGLE_OPENAI_BASE_URL),
                        chat_model=config.get(
                            "chat_model", GeminiProvider.DEFAULT_MODEL
                        ),
                        reasoning_effort=config.get("reasoning_effort", "low"),
                    )
                elif provider_type == ProviderType.OPENAI:
                    self.providers[provider_type] = OpenAIProvider(api_key, timeout)
                elif provider_type == ProviderType.ANTHROPIC:
                    self.providers[provider_type] = AnthropicProvider(api_key, timeout)
                elif provider_type == ProviderType.NVIDIA:
                    nvidia_base_url = config.get(
                        "base_url", "https://integrate.api.nvidia.com/v1"
                    )
                    self.providers[provider_type] = NvidiaProvider(
                        api_key, timeout, base_url=nvidia_base_url
                    )
                elif provider_type == ProviderType.MOCK:
                    self.providers[provider_type] = MockProvider(api_key, timeout)
                else:
                    logger.warning(f"Provider {provider_type} not implemented, using mock")
                    self.providers[provider_type] = MockProvider(api_key, timeout)

            except Exception as e:
                logger.error(f"Failed to initialize provider {provider_type}: {e}")

    @staticmethod
    def _is_placeholder_key(api_key: str, provider_type: ProviderType) -> bool:
        """True if the configured key looks like a dev placeholder.

        Placeholders are empty strings, the literal ``mock-key`` token,
        or anything starting with the documented dev prefixes
        (``sk-dev``, ``sk-ant-dev``, ``nvapi-dev``, ``co-dev``,
        ``re_dev``, ``pk-lf``, ``sk-lf``, ``aq.dev``). Real keys never match.

        Note on Google keys: real Google AI Studio keys are issued in more
        than one shape (``AIza…`` and ``AQ.…`` have both been observed), so
        this must NOT try to allow-list a Google prefix — it only rejects the
        explicit ``aq.dev``/``aiza-dev`` dev placeholders. Anything else is
        treated as real, which is the safe direction: a wrong guess here
        would silently swap a live provider for the mock.
        """
        if not api_key:
            return True
        lowered = api_key.lower()
        if lowered in ("mock-key", "mock"):
            return True
        for prefix in (
            "sk-dev",
            "sk-ant-dev",
            "nvapi-dev",
            "co-dev",
            "re_dev",
            "pk-lf",
            "sk-lf",
            "aq.dev",
            "aiza-dev",
        ):
            if lowered.startswith(prefix):
                return True
        return False

    def generate(
        self,
        request: LLMRequest,
        provider: Optional[ProviderType] = None,
    ) -> LLMResponse:
        """Generate response with retry logic.

        The provider is resolved in this order:

        1. ``provider`` argument (highest precedence — used by callers
           that pick per-request, e.g. failover).
        2. ``request.provider`` (set by the route from the chat body).
        3. ``self.default_provider`` (the gateway's configured default).

        Without this ordering, a chat request with
        ``provider="openai"`` (default) would be ignored in favour of the
        gateway default (e.g. NVIDIA), and the wrong provider would be
        called even though the request named one.

        Args:
            request: LLM request
            provider: Provider to use (falls back to request.provider, then default)

        Returns:
            LLM response
        """
        provider = provider or getattr(request, "provider", None) or self.default_provider

        if provider not in self.providers:
            logger.error(f"Provider {provider} not available")
            raise ValueError(f"Provider {provider} not available")

        llm_provider = self.providers[provider]

        for attempt in range(self.max_retries):
            try:
                return llm_provider.generate(request)
            except Exception as e:
                if attempt < self.max_retries - 1:
                    logger.warning(f"Attempt {attempt + 1} failed, retrying: {e}")
                    time.sleep(self.retry_delay * (2 ** attempt))  # Exponential backoff
                else:
                    logger.error(f"All {self.max_retries} attempts failed")
                    raise

        # Should not reach here
        raise RuntimeError("Unexpected error in generate")

    def generate_stream(
        self,
        request: LLMRequest,
        provider: Optional[ProviderType] = None,
    ) -> Generator[StreamChunk, None, None]:
        """Generate streaming response with retry logic.

        The provider is resolved in the same order as ``generate``
        (explicit arg → request.provider → default_provider).

        Args:
            request: LLM request
            provider: Provider to use (falls back to request.provider, then default)

        Yields:
            Stream chunks
        """
        provider = provider or getattr(request, "provider", None) or self.default_provider

        if provider not in self.providers:
            logger.error(f"Provider {provider} not available")
            raise ValueError(f"Provider {provider} not available")

        llm_provider = self.providers[provider]

        for attempt in range(self.max_retries):
            try:
                yield from llm_provider.generate_stream(request)
                return
            except Exception as e:
                # A stream may already have emitted visible content. Retrying
                # from the beginning would duplicate that content and charge
                # the user twice, so propagate the failure immediately.
                logger.error("LLM stream failed", extra={"attempt": attempt + 1, "error": str(e)})
                raise

    def count_tokens(self, text: str, model: str, provider: Optional[ProviderType] = None) -> int:
        """Count tokens using appropriate provider.

        Args:
            text: Text to count tokens for
            model: Model name
            provider: Provider to use for tokenization

        Returns:
            Token count
        """
        provider = provider or self.default_provider

        if provider not in self.providers:
            # Fallback to rough estimate
            return len(text) // 4

        try:
            return self.providers[provider].count_tokens(text, model)
        except Exception as e:
            logger.warning(f"Token counting failed, using estimate: {e}")
            return len(text) // 4