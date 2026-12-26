"""Tests for MockProvider grounding.

The mock provider is the fallback used in dev when no real LLM key is
configured. It must NOT just echo the user's question — it must parse
the retrieved context out of the assembled user message and synthesise
a grounded, cited answer that's clearly labelled as simulated.
"""
from __future__ import annotations

import pytest

from docintel_api.modules.ai.llm_gateway import (
    LLMRequest,
    MockProvider,
    ProviderType,
)


def _assembled_user_message(query: str) -> str:
    """Build the message exactly the way ``chat_service`` does.

    The chat route concatenates ``components.retrieved_context`` and
    ``components.user_query`` with ``\\n\\n``. The prompt builder emits
    ``Retrieved Context: <chunks>`` and ``User Query: <query>`` so the
    assembled user message has both halves.
    """
    chunks = (
        "Retrieved Context:\n"
        "[Source 1] (Document: 019f89d1-dbdd-7443-b1b9-89780db38167, "
        "Page: 1, Relevance: 1.00)\n"
        "DocIntel final QA document. The platform supports upload, "
        "indexing, hybrid search, AI Ask, citations, and Google Drive "
        "synchronization. Release verification marker: FINAL-QA-2026-07-22.\n"
        "\n"
        "[Source 2] (Document: 019fa532-c836-73ec-9916-f4fcf0b195a0, "
        "Relevance: 0.97)\n"
        "DocIntel Final Release Validation Test Document. This document "
        "is uploaded as part of the final release validation pass on "
        "2026-07-28. It tests the local-upload pipeline end-to-end.\n"
        "\n"
        "Total chunks retrieved: 3\n"
        "Retrieval method: hybrid\n"
    )
    return f"{chunks}\n\nUser Query: {query}"


def test_mock_provider_grounded_in_retrieved_context():
    provider = MockProvider()
    request = LLMRequest(
        provider=ProviderType.MOCK,
        model="docintel-mock",
        messages=[{"role": "user", "content": _assembled_user_message("What is in the release validation document?")}],
    )
    response = provider.generate(request)
    body = response.content

    # Must NOT be a generic "I'm in mock mode" echo.
    assert "You asked:" not in body
    # Must include the question and the retrieved chunk text.
    assert "release validation" in body.lower()
    assert "DocIntel" in body
    # Must cite at least one source.
    assert "[Source 1]" in body or "[Source 2]" in body
    # Must clearly mark itself as simulated.
    assert "simulated" in body.lower()
    # Metadata should reflect that grounding happened.
    assert response.raw_response == {"mock": True, "grounded": True}


def test_mock_provider_handles_missing_context():
    provider = MockProvider()
    request = LLMRequest(
        provider=ProviderType.MOCK,
        model="docintel-mock",
        messages=[{"role": "user", "content": "Hello, who are you?"}],
    )
    response = provider.generate(request)
    body = response.content.lower()
    # No retrieved context — should still be helpful and surface the simulated notice.
    assert "simulated" in body or "credentials" in body
    assert "no real llm" in body or "couldn't find" in body or "no indexed content" in body


def test_mock_provider_handles_empty_message():
    provider = MockProvider()
    request = LLMRequest(
        provider=ProviderType.MOCK,
        model="docintel-mock",
        messages=[{"role": "user", "content": ""}],
    )
    response = provider.generate(request)
    assert response.content
    # Should fall back to a guidance message.
    assert "credentials" in response.content.lower() or "simulated" in response.content.lower()


def test_mock_provider_stream_yields_same_grounded_text():
    provider = MockProvider()
    request = LLMRequest(
        provider=ProviderType.MOCK,
        model="docintel-mock",
        messages=[{"role": "user", "content": _assembled_user_message("test question")}],
    )
    chunks = list(provider.generate_stream(request))
    assert chunks, "expected at least one stream chunk"
    full = "".join(c.content for c in chunks).strip()
    assert "DocIntel" in full
    assert "simulated" in full.lower()
    # The last chunk must carry finish_reason=stop so the streaming
    # handshake completes cleanly.
    assert chunks[-1].finish_reason == "stop"


def test_mock_provider_citation_lines_omit_full_doc_id():
    """Document IDs in citations should be truncated, not the full UUID."""
    provider = MockProvider()
    request = LLMRequest(
        provider=ProviderType.MOCK,
        model="docintel-mock",
        messages=[{"role": "user", "content": _assembled_user_message("test")}],
    )
    response = provider.generate(request)
    # Full UUID should not appear in the user-facing citation lines.
    full_uuid = "019f89d1-dbdd-7443-b1b9-89780db38167"
    assert full_uuid not in response.content
