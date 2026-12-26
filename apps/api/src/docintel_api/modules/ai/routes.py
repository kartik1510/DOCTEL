"""AI Response API Routes.

Implements the following endpoints:
- POST /v1/chat
- POST /v1/chat/stream
- GET /v1/chat/{conversation_id}
- GET /v1/chat/{conversation_id}/messages
- DELETE /v1/chat/{conversation_id}
- GET /v1/conversations
- DELETE /v1/conversations/{id}

Per Sprint 6 requirements and approved API Contract.
"""

from __future__ import annotations

import asyncio
import uuid
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.kernel.auth import require_authenticated
from docintel_api.kernel.db.session import get_session, session_scope
from docintel_api.kernel.log import get_logger
from docintel_api.kernel.settings import get_settings
from docintel_api.modules.ai.citation_engine import CitationEngine, CitationResult
from docintel_api.modules.ai.context_builder import BuiltContext, ContextBuilder
from docintel_api.modules.ai.conversation_service import ConversationService
from docintel_api.modules.ai.hallucination_guard import HallucinationGuard, ValidationResult
from docintel_api.modules.ai.llm_gateway import (
    LLMGateway,
    LLMRequest,
    ProviderType,
)
from docintel_api.modules.ai.models import Conversation
from docintel_api.modules.ai.prompt_builder import (
    BuiltPrompt,
    ConversationHistory,
    PromptBuilder,
    PromptContext,
    RetrievedContext,
)
from docintel_api.modules.ai.streaming import (
    StreamChunk,
    StreamingService,
)
from docintel_api.modules.ai.token_budget import TokenBudgetManager
from docintel_api.modules.knowledge.embeddings import (
    EmbeddingConfig,
    EmbeddingPipeline,
)
from docintel_api.modules.knowledge.hybrid_retrieval import (
    HybridRetrievalService,
    RetrievalConfig,
)

logger = get_logger(__name__)

router = APIRouter(prefix="/v1/chat", tags=["chat"])
conversations_router = APIRouter(prefix="/v1/conversations", tags=["conversations"])


# Request/Response Models
#
# Defaults for ``provider`` and ``model`` are set at module import time
# so they reflect the configured default provider (see
# ``_build_provider_configs``). NVIDIA NIM is the production default and
# exposes only a small catalogue of models, so defaulting to OpenAI's
# ``gpt-4o-mini`` would 404 every chat that doesn't pass an explicit
# ``model`` — including the frontend's "Ask" submit path.

# These are written by ``_initialise_request_defaults`` below. The
# ``ChatRequest`` Pydantic model reads them through ``default_factory``
# callables because pydantic v2 captures ``Field(default=...)`` at class
# definition time — mutating the module globals after import would not
# otherwise take effect on deserialisation.
_DEFAULT_PROVIDER: str = "openai"
_DEFAULT_MODEL: str = "gpt-4o-mini"


def _provider_default() -> str:
    """Module-level default provider, evaluated per-request."""
    return _DEFAULT_PROVIDER


def _model_default() -> str:
    """Module-level default model, evaluated per-request."""
    return _DEFAULT_MODEL


def _initialise_request_defaults(
    default_provider: ProviderType,
) -> tuple[str, str]:
    """Map a configured default provider to a default ``(provider, model)``.

    A model name is only valid for the provider that serves it — asking
    Gemini for ``gpt-4o-mini`` 404s just as asking NVIDIA for it did — so the
    pair is bound together at import time rather than hard-coded in the
    Pydantic model.

    Model names are read from settings (rather than duplicated here) so that
    overriding e.g. ``APP_GOOGLE_CHAT_MODEL`` actually changes the default a
    bare ``{query, workspace_id}`` request resolves to.
    """
    from docintel_api.kernel.settings import get_settings

    settings = get_settings()

    if default_provider == ProviderType.GOOGLE:
        return "google", settings.google_chat_model
    if default_provider == ProviderType.NVIDIA:
        return "nvidia", settings.nvidia_chat_model
    if default_provider == ProviderType.ANTHROPIC:
        return "anthropic", "claude-3-5-sonnet-20241022"
    if default_provider == ProviderType.MOCK:
        # Local dev / offline QA path — model name is informational
        # only; the MockProvider ignores it.
        return "mock", "docintel-mock"
    # OPENAI / unknown
    return "openai", "gpt-4o-mini"


class ChatRequest(BaseModel):
    """Request for chat completion.

    ``org_id`` and ``user_id`` are accepted for backward compatibility but
    are always overridden by the authenticated Principal — clients MUST
    NOT rely on the body for tenant/actor identity. The server resolves
    these from the Bearer token (or X-Dev-* headers in development) via
    :class:`PrincipalResolverMiddleware`. Sending them in the body is a
    tenant-spoofing risk, so we log a warning and ignore mismatches.

    The ``provider`` and ``model`` defaults are bound at module import
    time to the configured default provider — see
    ``_initialise_request_defaults``.
    """

    query: str = Field(..., description="User query or question")
    conversation_id: uuid.UUID | None = Field(
        None, description="Existing conversation ID"
    )
    # org_id / user_id are intentionally optional: they are derived from
    # the authenticated Principal. The platform's tenant context is
    # installed by PrincipalResolverMiddleware before this route runs.
    org_id: uuid.UUID | None = Field(
        None,
        description="(DEPRECATED) Organization ID — derived from Principal",
    )
    workspace_id: uuid.UUID = Field(..., description="Workspace ID")
    user_id: uuid.UUID | None = Field(
        None, description="(DEPRECATED) User ID — derived from Principal"
    )
    provider: str = Field(
        default_factory=_provider_default, description="LLM provider"
    )
    model: str = Field(default_factory=_model_default, description="Model name")
    temperature: float = Field(0.7, ge=0.0, le=2.0, description="Temperature for generation")
    max_tokens: int = Field(1024, ge=1, description="Maximum tokens to generate")
    stream: bool = Field(False, description="Whether to stream response")
    retrieve_context: bool = Field(True, description="Whether to retrieve context")


def _check_permission(principal: dict[str, Any], permission: str) -> None:
    """Raise 403 if the principal lacks ``permission``.

    Permissions are populated by the security layer from the resolved
    session's role memberships (see
    :func:`docintel_api.modules.orgs.routes.require_session`).
    """
    perms = set(principal.get("permissions") or [])
    if permission not in perms:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Missing permission: {permission}",
        )


def _resolve_tenant(
    principal: dict[str, Any],
    *,
    body_org_id: uuid.UUID | None = None,
    body_user_id: uuid.UUID | None = None,
) -> tuple[uuid.UUID, uuid.UUID]:
    """Return ``(org_id, user_id)`` from the Principal, ignoring client values.

    Client-supplied ``org_id``/``user_id`` are accepted (for backward
    compat with scripts) but MUST match the Principal — otherwise we 403.
    This blocks the classic IDOR where a caller swaps the body to read
    another tenant's conversations.
    """
    p_org_id = uuid.UUID(principal["org_id"]) if principal.get("org_id") else None
    p_user_id = uuid.UUID(principal["user_id"]) if principal.get("user_id") else None
    if p_org_id is None or p_user_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )
    if body_org_id is not None and body_org_id != p_org_id:
        logger.warning(
            "tenant_mismatch_org principal=%s body=%s",
            str(p_org_id),
            str(body_org_id),
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="org_id does not match authenticated principal",
        )
    if body_user_id is not None and body_user_id != p_user_id:
        logger.warning(
            "tenant_mismatch_user principal=%s body=%s",
            str(p_user_id),
            str(body_user_id),
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="user_id does not match authenticated principal",
        )
    return p_org_id, p_user_id


async def _retrieve_for_chat(
    *,
    session: AsyncSession,
    org_id: uuid.UUID,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    query: str,
) -> RetrievedContext:
    """Run the hybrid retrieval pipeline for a chat request.

    Returns a ``RetrievedContext`` populated with the top chunks for
    the principal's tenant and workspace. If retrieval fails for any
    reason (no embeddings, no chunks, transient DB error) we fall
    back to an empty context — the chat still answers, it just won't
    cite sources. Errors are logged so they show up in observability.
    """
    settings = get_settings()
    api_key = (
        settings.openai_api_key.get_secret_value()
        if settings.openai_api_key is not None
        else None
    )
    embedding_pipeline = EmbeddingPipeline(
        EmbeddingConfig(model_name=settings.embedding_model),
        api_key=api_key,
    )
    config = RetrievalConfig()
    retrieval_service = HybridRetrievalService(
        session, embedding_pipeline, config
    )

    try:
        result = await retrieval_service.retrieve(
            query=query,
            org_id=org_id,
            user_id=user_id,
            workspace_ids=[workspace_id],
        )
    except Exception as exc:
        logger.warning(
            "chat_retrieval_failed",
            org_id=str(org_id),
            workspace_id=str(workspace_id),
            error=str(exc),
            exc_info=True,
        )
        return RetrievedContext(
            chunks=[],
            query=query,
            retrieval_method="hybrid",
            total_chunks=0,
        )

    chunks = list(result.results or [])
    # Coerce UUIDs to strings for downstream Pydantic / citation code
    # which expects ``chunk["chunk_id"]`` and ``chunk["document_id"]``
    # to be UUID-shaped strings.
    normalised: list[dict[str, Any]] = []
    for chunk in chunks:
        relevance_score = chunk.get(
            "relevance_score",
            chunk.get(
                "confidence_score",
                chunk.get(
                    "reranked_score",
                    chunk.get(
                        "fused_score",
                        chunk.get("importance_score", 0.0),
                    ),
                ),
            ),
        )
        normalised.append(
            {
                **chunk,
                "chunk_id": str(chunk.get("chunk_id", "")),
                "document_id": str(chunk.get("document_id", "")),
                "page_number": chunk.get("page_number"),
                "text": chunk.get("text", chunk.get("content", "")),
                "relevance_score": relevance_score,
                "confidence_score": relevance_score,
                "score": relevance_score,
            }
        )

    return RetrievedContext(
        chunks=normalised,
        query=query,
        retrieval_method="hybrid",
        total_chunks=len(normalised),
        metadata={
            "workspace_ids": [str(workspace_id)],
            "performance_metrics": result.performance_metrics,
        },
    )


class ChatResponse(BaseModel):
    """Response from chat completion."""

    conversation_id: uuid.UUID
    message_id: uuid.UUID
    content: str
    citations: list[dict[str, Any]]
    model: str
    provider: str
    tokens_used: dict[str, int]
    cost_usd: Decimal
    metadata: dict[str, Any]


class ConversationMetadata(BaseModel):
    """Metadata for conversation."""

    title: str | None = None
    description: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class MessageResponse(BaseModel):
    """Response for a single message."""

    message_id: uuid.UUID
    conversation_id: uuid.UUID
    role: str
    content: str
    created_at: str
    message_order: int
    metadata: dict[str, Any]


class ConversationListItem(BaseModel):
    """Sidebar-friendly summary of a conversation."""

    conversation_id: uuid.UUID
    title: str | None = None
    workspace_id: uuid.UUID
    user_id: uuid.UUID
    message_count: int
    total_tokens: int
    total_cost_usd: Decimal
    status: str
    created_at: str
    updated_at: str


class ConversationListResponse(BaseModel):
    """Wrapper for the conversations list endpoint."""

    conversations: list[ConversationListItem]


# Initialize services (these would be dependency injected in production)
token_budget_manager = TokenBudgetManager()
prompt_builder = PromptBuilder(token_budget_manager=token_budget_manager)
context_builder = ContextBuilder(token_budget_manager=token_budget_manager)
conversation_service = ConversationService()
citation_engine = CitationEngine()
hallucination_guard = HallucinationGuard()
streaming_service = StreamingService()

# LLM Gateway — providers are wired from settings at import time so that every
# request in this process routes through the same instance.
#
# Google AI Studio (Gemini) is the production default: when a real
# ``APP_GOOGLE_API_KEY`` is present it wins outright. NVIDIA, OpenAI, and
# Anthropic are retained as optional providers — each is registered whenever a
# real key exists, so a caller can still select one per-request or fail over to
# it, but none of them displaces Gemini as the default.
#
# When no real credential is available at all (unit tests, offline dev) a Mock
# provider becomes the default so the Ask page degrades to an actionable
# answer instead of a 500. A real key always takes precedence over the mock.
def _build_provider_configs() -> tuple[dict[ProviderType, dict[str, Any]], ProviderType]:
    from docintel_api.kernel.settings import get_settings

    settings = get_settings()
    configs: dict[ProviderType, dict[str, Any]] = {}

    def _secret(value: Any) -> str:
        return value.get_secret_value() if value is not None else ""

    google_key_value = _secret(settings.google_api_key)
    nvidia_key_value = _secret(settings.nvidia_api_key)
    openai_key_value = _secret(settings.openai_api_key)
    anthropic_key_value = _secret(settings.anthropic_api_key)

    # Dev placeholders per provider. Google keys ship in more than one shape
    # (``AIza…`` and ``AQ.…`` have both been observed), so we reject only the
    # explicit dev placeholders rather than allow-listing a real prefix.
    google_is_real = bool(google_key_value) and not google_key_value.lower().startswith(
        ("aq.dev", "aiza-dev", "mock")
    )
    nvidia_is_real = bool(nvidia_key_value) and not nvidia_key_value.startswith(
        ("nvapi-dev",)
    )
    openai_is_real = bool(openai_key_value) and not openai_key_value.startswith(
        ("sk-dev",)
    )
    anthropic_is_real = bool(anthropic_key_value) and not anthropic_key_value.startswith(
        ("sk-ant-dev",)
    )

    # Register every provider we hold a real credential for, so explicit
    # per-request selection and failover both work.
    if google_is_real:
        configs[ProviderType.GOOGLE] = {
            "api_key": google_key_value,
            "base_url": settings.google_base_url,
            "chat_model": settings.google_chat_model,
            "reasoning_effort": settings.google_reasoning_effort,
        }
    if nvidia_is_real:
        configs[ProviderType.NVIDIA] = {
            "api_key": nvidia_key_value,
            "base_url": settings.nvidia_base_url,
        }
    if openai_is_real:
        configs[ProviderType.OPENAI] = {"api_key": openai_key_value}
    if anthropic_is_real:
        configs[ProviderType.ANTHROPIC] = {"api_key": anthropic_key_value}

    # Default-provider precedence: Gemini first, then the optional backups.
    if google_is_real:
        default = ProviderType.GOOGLE
        logger.info(
            "chat_default_provider=google model=%s", settings.google_chat_model
        )
    elif nvidia_is_real:
        default = ProviderType.NVIDIA
        logger.info(
            "chat_default_provider=nvidia (backup — APP_GOOGLE_API_KEY not set)"
        )
    elif openai_is_real:
        default = ProviderType.OPENAI
        logger.info("chat_default_provider=openai (backup)")
    elif anthropic_is_real:
        default = ProviderType.ANTHROPIC
        logger.info("chat_default_provider=anthropic (backup)")
    else:
        # Offline / unit-test / dev path.
        logger.info(
            "chat_default_offline — no real GOOGLE/NVIDIA/OpenAI/Anthropic key "
            "configured; using MockProvider. Set APP_GOOGLE_API_KEY for live "
            "Gemini responses."
        )
        configs[ProviderType.MOCK] = {"api_key": "mock-key"}
        default = ProviderType.MOCK

    # Always register the remaining provider slots so an explicit request for
    # an unconfigured provider returns a useful mock response in local
    # development instead of a gateway-level "provider unavailable" 500.
    # ``setdefault`` never overwrites a real credential registered above.
    configs.setdefault(ProviderType.GOOGLE, {"api_key": "mock-key"})
    configs.setdefault(ProviderType.OPENAI, {"api_key": "mock-key"})
    configs.setdefault(ProviderType.ANTHROPIC, {"api_key": "mock-key"})
    configs.setdefault(ProviderType.NVIDIA, {"api_key": "mock-key"})
    return configs, default


_provider_configs, _default_provider = _build_provider_configs()
llm_gateway = LLMGateway(
    provider_configs=_provider_configs,
    default_provider=_default_provider,
    # Cap the LLM call window so the chat endpoint can never hang
    # longer than this when the upstream is slow. 3 retries × 60s
    # = 180s of dead air was the previous default; the validation
    # pass against an intermittent NVIDIA NIM endpoint made the
    # chat endpoint unusable. A single 25s attempt is enough for a
    # production model and fails fast on degradation.
    max_retries=1,
)


def _resolve_provider(provider: str) -> ProviderType:
    """Coerce a client-supplied provider string to :class:`ProviderType`.

    ``ProviderType(value)`` raises ``ValueError`` for anything unrecognised,
    which the route's broad exception handler would turn into an opaque 500.
    A bad provider name is a client error, so it becomes a 400 that lists the
    valid values. ``"gemini"`` is accepted as an alias for ``"google"`` since
    it is the name users reach for.
    """
    normalised = (provider or "").strip().lower()
    if normalised in ("gemini", "google-ai-studio", "googleai"):
        normalised = ProviderType.GOOGLE.value
    try:
        return ProviderType(normalised)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Unknown LLM provider: {provider!r}. "
                f"Valid providers: {sorted(p.value for p in ProviderType)}"
            ),
        ) from None

# Bind ChatRequest's defaults to the configured default provider. This
# has to happen AFTER `_build_provider_configs` has decided which
# provider we're talking to, otherwise the frontend's bare
# `{query, workspace_id, stream}` body would fall through to the
# OpenAI default and 404 against NVIDIA NIM.
# ``default_factory`` reads the module globals on each request, so
# rewriting them here is enough — no Pydantic field mutation needed.
_DEFAULT_PROVIDER, _DEFAULT_MODEL = _initialise_request_defaults(_default_provider)
logger.info(
    "chat_defaults_bound default_provider=%s default_model=%s",
    _DEFAULT_PROVIDER,
    _DEFAULT_MODEL,
)


@router.post("", response_model=ChatResponse, status_code=status.HTTP_200_OK)
async def create_chat_completion(
    request: ChatRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[dict[str, Any], Depends(require_authenticated)],
) -> ChatResponse:
    """Create a chat completion.

    Processes a user query, retrieves context, generates an AI response,
    and returns the result with citations.

    The authenticated principal supplies ``org_id`` / ``user_id``; the
    request body's ``org_id`` / ``user_id`` are ignored (and rejected if
    they don't match the principal).
    """
    _check_permission(principal, "chat.create")
    org_id, user_id = _resolve_tenant(
        principal,
        body_org_id=request.org_id,
        body_user_id=request.user_id,
    )
    try:
        # Step 1: Get or create conversation
        if request.conversation_id:
            conversation = await conversation_service.get_conversation(
                request.conversation_id,
                org_id,
                user_id=user_id,
            )
            if not conversation:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Conversation not found"
                )
        else:
            conversation = await conversation_service.create_conversation(
                org_id=org_id,
                workspace_id=request.workspace_id,
                user_id=user_id,
            )

        # Step 2: Retrieve context (if enabled)
        retrieved_context: RetrievedContext = RetrievedContext()
        if request.retrieve_context:
            retrieved_context = await _retrieve_for_chat(
                session=session,
                org_id=org_id,
                user_id=user_id,
                workspace_id=request.workspace_id,
                query=request.query,
            )
            if not retrieved_context.chunks:
                logger.info(
                    "chat_retrieval_empty",
                    org_id=str(org_id),
                    workspace_id=str(request.workspace_id),
                    query=request.query[:100],
                )

        # Step 3: Build prompt
        prompt_context = PromptContext(
            org_id=org_id,
            workspace_id=request.workspace_id,
            user_id=user_id,
            conversation_id=conversation.id,
        )

        # Get conversation history
        history_messages = await conversation_service.get_conversation_history_for_llm(
            conversation.id,
            org_id,
            max_tokens=2000,
        )

        conversation_history = ConversationHistory(
            messages=history_messages,
            max_messages=conversation.max_messages,
        )

        built_prompt: BuiltPrompt = prompt_builder.build_prompt(
            user_query=request.query,
            prompt_context=prompt_context,
            retrieved_context=retrieved_context,
            conversation_history=conversation_history,
            model_name=request.model,
        )

        # Step 4: Build context from retrieved chunks
        if retrieved_context.chunks:
            built_context: BuiltContext = context_builder.build_context(
                retrieved_chunks=retrieved_context.chunks,
                max_tokens=3000,
                model_name=request.model,
            )
        else:
            built_context = BuiltContext(
                chunks=[],
                total_tokens=0,
                total_chunks=0,
                deduplication_count=0,
                compression_ratio=1.0,
                metadata_preserved=True,
                citation_mapping={},
                context_metadata={},
            )

        # Step 5: Create LLM request
        user_content = "\n\n".join(
            part
            for part in (
                built_prompt.components.retrieved_context,
                built_prompt.components.user_query,
            )
            if part
        )
        messages = [
            {"role": "system", "content": built_prompt.system_prompt},
            *[{"role": msg["role"], "content": msg["content"]} for msg in history_messages],
            {"role": "user", "content": user_content},
        ]

        llm_request = LLMRequest(
            provider=_resolve_provider(request.provider),
            model=request.model,
            messages=messages,
            temperature=request.temperature,
            max_tokens=request.max_tokens,
            stream=False,
            metadata={"conversation_id": str(conversation.id)},
        )

        # Step 6: Generate response. Provider SDKs are synchronous, so run the
        # entire call (including retry backoff) off the FastAPI event loop.
        # This keeps health checks and unrelated requests responsive while a
        # remote LLM is slow or rate-limited.
        llm_response = await asyncio.to_thread(llm_gateway.generate, llm_request)

        # Step 7: Validate for hallucinations
        validation_result: ValidationResult = hallucination_guard.validate_response(
            generated_content=llm_response.content,
            retrieved_chunks=retrieved_context.chunks,
        )

        raw_citation_result = (
            citation_engine.generate_citations(
                generated_content=llm_response.content,
                retrieved_chunks=retrieved_context.chunks,
            )
            if retrieved_context.chunks
            else None
        )

        final_content = llm_response.content
        if (
            validation_result.requires_refusal
            and validation_result.suggested_response
            and not (raw_citation_result and raw_citation_result.total_citations)
        ):
            final_content = validation_result.suggested_response
        elif not validation_result.is_safe and not (
            raw_citation_result and raw_citation_result.total_citations
        ):
            final_content = hallucination_guard.enhance_response_with_caveats(
                llm_response.content,
                validation_result,
            )

        # Step 8: Generate citations
        if raw_citation_result is not None and final_content == llm_response.content:
            citation_result = raw_citation_result
        elif retrieved_context.chunks:
            citation_result = citation_engine.generate_citations(
                generated_content=final_content,
                retrieved_chunks=retrieved_context.chunks,
            )
        else:
            citation_result = CitationResult(
                citations=[],
                uncited_claims=[],
                total_citations=0,
                coverage_ratio=0.0,
            )

        # Step 9: Store user message
        user_message = await conversation_service.add_message(
            conversation_id=conversation.id,
            org_id=org_id,
            user_id=user_id,
            message_type="user",
            role="user",
            content=request.query,
        )

        # Step 10: Store assistant message
        assistant_message = await conversation_service.add_message(
            conversation_id=conversation.id,
            org_id=org_id,
            user_id=user_id,
            message_type="assistant",
            role="assistant",
            content=final_content,
            parent_message_id=user_message.id,
            metadata={
                "validation": {
                    "is_safe": validation_result.is_safe,
                    "confidence_score": validation_result.confidence_score,
                    "evidence_coverage": validation_result.evidence_coverage,
                },
                "citations": {
                    "count": citation_result.total_citations,
                    "coverage_ratio": citation_result.coverage_ratio,
                },
            },
        )

        # Step 11: Update conversation stats
        await conversation_service.update_conversation_stats(
            conversation_id=conversation.id,
            org_id=org_id,
            tokens_used=llm_response.total_tokens,
            cost_usd=llm_response.cost_usd,
        )

        # Format citations for response
        formatted_citations = []
        for citation_match in citation_result.citations:
            formatted_citations.append({
                "source_id": str(citation_match.source.chunk_id),
                "document_id": str(citation_match.source.document_id),
                "page_number": citation_match.source.page_number,
                "confidence_score": citation_match.source.confidence_score,
                "cited_text": citation_match.cited_text,
            })

        return ChatResponse(
            conversation_id=conversation.id,
            message_id=assistant_message.id,
            content=final_content,
            citations=formatted_citations,
            model=llm_response.model,
            provider=llm_response.provider.value,
            tokens_used={
                "prompt": llm_response.prompt_tokens,
                "completion": llm_response.completion_tokens,
                "total": llm_response.total_tokens,
            },
            cost_usd=llm_response.cost_usd,
            metadata={
                "validation": {
                    "is_safe": validation_result.is_safe,
                    "confidence_score": validation_result.confidence_score,
                    "issues": validation_result.issues,
                    "warnings": validation_result.warnings,
                },
                "retrieval": {
                    "chunks_retrieved": len(retrieved_context.chunks),
                    "context_tokens": built_context.total_tokens,
                },
                "citations": {
                    "count": citation_result.total_citations,
                    "coverage_ratio": citation_result.coverage_ratio,
                },
            },
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error in chat completion: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to generate response: {e!s}"
        )


async def _iterate_llm_stream(llm_request: LLMRequest):
    """Advance the synchronous provider iterator without blocking asyncio."""
    stream_iterator = iter(llm_gateway.generate_stream(llm_request))
    stream_end = object()
    try:
        while True:
            chunk = await asyncio.to_thread(next, stream_iterator, stream_end)
            if chunk is stream_end:
                return
            yield chunk
    finally:
        close = getattr(stream_iterator, "close", None)
        if close is not None:
            await asyncio.to_thread(close)


@router.post("/stream", response_class=StreamingResponse)
async def create_chat_completion_stream(
    request: ChatRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
    principal: Annotated[dict[str, Any], Depends(require_authenticated)],
) -> StreamingResponse:
    """Create a streaming chat completion.

    Streams the AI response token by token using Server-Sent Events.

    The authenticated principal supplies ``org_id`` / ``user_id``; the
    request body's ``org_id`` / ``user_id`` are ignored.
    """
    _check_permission(principal, "chat.create")
    org_id, user_id = _resolve_tenant(
        principal,
        body_org_id=request.org_id,
        body_user_id=request.user_id,
    )

    # Retrieve context once before we open the streaming generator so
    # the first chunk carries real chunks and the LLM prompt is grounded.
    retrieved_context: RetrievedContext = RetrievedContext()
    if request.retrieve_context:
        retrieved_context = await _retrieve_for_chat(
            session=session,
            org_id=org_id,
            user_id=user_id,
            workspace_id=request.workspace_id,
            query=request.query,
        )
        if not retrieved_context.chunks:
            logger.info(
                "chat_stream_retrieval_empty",
                org_id=str(org_id),
                workspace_id=str(request.workspace_id),
                query=request.query[:100],
            )

    async def content_generator():
        """Generate streaming content."""
        try:
            # Get or create conversation
            if request.conversation_id:
                conversation = await conversation_service.get_conversation(
                    request.conversation_id,
                    org_id,
                )
                if not conversation:
                    yield StreamChunk(
                        content="",
                        delta="",
                        is_final=True,
                        metadata={"error": "Conversation not found"}
                    )
                    return
            else:
                conversation = await conversation_service.create_conversation(
                    org_id=org_id,
                    workspace_id=request.workspace_id,
                    user_id=user_id,
                )

            # Build prompt (with retrieved context for grounding)
            prompt_context = PromptContext(
                org_id=org_id,
                workspace_id=request.workspace_id,
                user_id=user_id,
                conversation_id=conversation.id,
            )

            built_prompt = prompt_builder.build_prompt(
                user_query=request.query,
                prompt_context=prompt_context,
                retrieved_context=retrieved_context,
                model_name=request.model,
            )

            stream_user_content = "\n\n".join(
                part
                for part in (
                    built_prompt.components.retrieved_context,
                    built_prompt.components.user_query,
                )
                if part
            )

            # Create LLM request
            llm_request = LLMRequest(
                provider=_resolve_provider(request.provider),
                model=request.model,
                messages=[
                    {"role": "system", "content": built_prompt.system_prompt},
                    {"role": "user", "content": stream_user_content},
                ],
                temperature=request.temperature,
                max_tokens=request.max_tokens,
                stream=True,
                metadata={"conversation_id": str(conversation.id)},
            )

            # Stream response. Apply the service's total stream deadline so a
            # stalled provider cannot leave the browser waiting indefinitely.
            full_content = ""
            async for stream_chunk in streaming_service.stream_with_timeout(
                _iterate_llm_stream(llm_request)
            ):
                full_content += stream_chunk.content
                yield StreamChunk(
                    content=stream_chunk.content,
                    delta=stream_chunk.delta,
                    is_final=stream_chunk.finish_reason is not None,
                    metadata={
                        "conversation_id": str(conversation.id),
                        "finish_reason": stream_chunk.finish_reason,
                    },
                )

            # Store messages after streaming completes
            user_message = await conversation_service.add_message(
                conversation_id=conversation.id,
                org_id=org_id,
                user_id=user_id,
                message_type="user",
                role="user",
                content=request.query,
            )

            assistant_message = await conversation_service.add_message(
                conversation_id=conversation.id,
                org_id=org_id,
                user_id=user_id,
                message_type="assistant",
                role="assistant",
                content=full_content,
                parent_message_id=user_message.id,
            )

        except Exception as e:
            # Let StreamingService translate provider/retrieval failures into a
            # stream_error terminal event. Yielding an empty final token here
            # incorrectly made failed streams look successful to the frontend.
            logger.error(f"Error in streaming chat completion: {e}")
            raise

    return await streaming_service.create_stream(content_generator())


@router.get("/{conversation_id}", response_model=dict)
async def get_conversation(
    conversation_id: uuid.UUID,
    principal: Annotated[dict[str, Any], Depends(require_authenticated)],
) -> dict:
    """Get conversation details.

    Retrieves information about a specific conversation including
    metadata and statistics. ``org_id`` is derived from the
    authenticated principal.
    """
    _check_permission(principal, "chat.read")
    org_id, _user_id = _resolve_tenant(principal)
    user_id = principal["user_id"]
    conversation = await conversation_service.get_conversation(conversation_id, org_id, user_id=user_id)
    if not conversation:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found"
        )

    return {
        "conversation_id": conversation.id,
        "org_id": conversation.org_id,
        "workspace_id": conversation.workspace_id,
        "user_id": conversation.user_id,
        "title": conversation.title,
        "description": conversation.description,
        "status": conversation.status,
        "message_count": conversation.message_count,
        "total_tokens_used": conversation.total_tokens_used,
        "total_cost_usd": float(conversation.total_cost_usd),
        "context_window_size": conversation.context_window_size,
        "max_messages": conversation.max_messages,
        "created_at": conversation.created_at.isoformat(),
        "updated_at": conversation.updated_at.isoformat(),
        "metadata": conversation.conversation_metadata,
    }


@router.get("/{conversation_id}/messages", response_model=list[MessageResponse])
async def get_conversation_messages(
    conversation_id: uuid.UUID,
    principal: Annotated[dict[str, Any], Depends(require_authenticated)],
    limit: int | None = None,
) -> list[MessageResponse]:
    """Get messages from a conversation.

    Retrieves all messages from a conversation, optionally limited.
    ``org_id`` is derived from the authenticated principal.
    """
    _check_permission(principal, "chat.read")
    org_id, _user_id = _resolve_tenant(principal)
    user_id = principal["user_id"]
    messages = await conversation_service.get_conversation_messages(
        conversation_id,
        org_id,
        limit=limit,
        include_system=False,
        user_id=user_id,
    )

    return [
        MessageResponse(
            message_id=msg.message_id,
            conversation_id=msg.conversation_id,
            role=msg.role,
            content=msg.content,
            created_at=msg.created_at.isoformat(),
            message_order=msg.message_order,
            metadata=msg.metadata,
        )
        for msg in messages
    ]


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation(
    conversation_id: uuid.UUID,
    principal: Annotated[dict[str, Any], Depends(require_authenticated)],
) -> None:
    """Delete a conversation.

    Soft deletes a conversation and all its messages. ``org_id`` is
    derived from the authenticated principal.
    """
    _check_permission(principal, "chat.delete")
    org_id, user_id = _resolve_tenant(principal)
    success = await conversation_service.delete_conversation(
        conversation_id, org_id, user_id
    )
    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found"
        )


# ---------------------------------------------------------------------------
# /v1/conversations
#
# The chat router exposes `/v1/chat/{conversation_id}` for individual
# lookups, but the SPA expects a top-level `/v1/conversations` endpoint
# for the sidebar history feed. These handlers sit on a dedicated
# router so the URLs read naturally without colliding with the
# pattern-matching of `/v1/chat/{conversation_id}`.
# ---------------------------------------------------------------------------


@conversations_router.get("", response_model=ConversationListResponse)
async def list_conversations(
    principal: Annotated[dict[str, Any], Depends(require_authenticated)],
    workspace_id: uuid.UUID | None = None,
    limit: int = 50,
    offset: int = 0,
) -> ConversationListResponse:
    """List the caller's conversations, newest first.

    ``org_id`` is always derived from the Principal; ``workspace_id``
    optionally narrows the scope. Each entry carries a sidebar-friendly
    title (auto-generated from the first user message when present)
    plus message counts and token usage.
    """
    _check_permission(principal, "chat.read")
    org_id, user_id = _resolve_tenant(principal)
    try:
        summaries = await conversation_service.list_conversations(
            org_id=org_id,
            user_id=user_id,
            workspace_id=workspace_id,
            limit=min(max(limit, 1), 100),
            offset=max(offset, 0),
        )
    except Exception as exc:
        logger.error("list_conversations_failed error=%s", exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to list conversations",
        )

    # Pull the title for each conversation (which may be unset) by
    # reading the underlying Conversation row. Conversations without
    # a stored title fall back to a snippet of the first user message
    # so the sidebar always has something meaningful to render.
    items: list[ConversationListItem] = []
    if summaries:
        async with session_scope() as session:
            ids = [s.conversation_id for s in summaries]
            rows = await session.execute(
                select(Conversation).where(
                    and_(
                        Conversation.id.in_(ids),
                        Conversation.org_id == org_id,
                        Conversation.deleted_at.is_(None),
                    )
                )
            )
            by_id = {row.id: row for row in rows.scalars().all()}
            titles = await _fill_missing_titles(session, summaries, by_id, org_id)
        for s in summaries:
            row = by_id.get(s.conversation_id)
            items.append(
                ConversationListItem(
                    conversation_id=s.conversation_id,
                    title=titles.get(
                        s.conversation_id,
                        row.title if row is not None else None,
                    ),
                    workspace_id=(row.workspace_id if row is not None else uuid.UUID(int=0)),
                    user_id=(row.user_id if row is not None else user_id),
                    message_count=s.message_count,
                    total_tokens=s.total_tokens,
                    total_cost_usd=s.total_cost,
                    status=s.status,
                    created_at=s.created_at.isoformat(),
                    updated_at=s.updated_at.isoformat(),
                )
            )

    return ConversationListResponse(conversations=items)


async def _fill_missing_titles(
    session: Any,
    summaries: list[Any],
    by_id: dict[uuid.UUID, Any],
    org_id: uuid.UUID,
) -> dict[uuid.UUID, str]:
    """Return conversation_id → display title.

    Conversations whose title is ``None`` get a snippet of the first
    user message so the sidebar always shows something meaningful.
    """
    from docintel_api.modules.ai.models import ConversationMessage

    titles: dict[uuid.UUID, str] = {}
    fallback_ids = [s.conversation_id for s in summaries if not by_id.get(s.conversation_id).title if by_id.get(s.conversation_id)]
    if fallback_ids:
        rows = await session.execute(
            select(ConversationMessage).where(
                and_(
                    ConversationMessage.conversation_id.in_(fallback_ids),
                    # org-scope only — this is a backfill that legitimately
                    # looks at other users' first messages to seed titles
                    # for the sidebar; the route already restricted
                    # `fallback_ids` to the caller's own org above.
                    ConversationMessage.org_id == org_id,
                    ConversationMessage.role == "user",
                    ConversationMessage.deleted_at.is_(None),
                )
            ).order_by(ConversationMessage.message_order.asc())
        )
        first_user: dict[uuid.UUID, str] = {}
        for msg in rows.scalars().all():
            if msg.conversation_id not in first_user:
                first_user[msg.conversation_id] = msg.content
        for cid, content in first_user.items():
            snippet = (content or "").strip().replace("\n", " ")
            titles[cid] = snippet[:60] + ("…" if len(snippet) > 60 else "")
    return titles


@conversations_router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation_v1(
    conversation_id: uuid.UUID,
    principal: Annotated[dict[str, Any], Depends(require_authenticated)],
) -> None:
    """Delete a conversation via the canonical ``/v1/conversations/{id}`` URL.

    Mirrors the historical ``/v1/chat/{id}`` delete handler so the SPA
    can call either URL during the deprecation window.
    """
    _check_permission(principal, "chat.delete")
    org_id, user_id = _resolve_tenant(principal)
    success = await conversation_service.delete_conversation(
        conversation_id, org_id, user_id
    )
    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found",
        )
