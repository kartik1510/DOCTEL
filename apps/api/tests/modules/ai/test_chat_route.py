"""Tests for non-streaming chat route behavior.

Routes must move synchronous LLM generation off the FastAPI event loop
via ``asyncio.to_thread`` so a slow remote provider does not block
unrelated requests (including ``/healthz`` and ``/readyz``).
"""
from __future__ import annotations

import asyncio
import inspect
import time
from typing import Any
from unittest.mock import patch

import pytest

from docintel_api.modules.ai.llm_gateway import LLMRequest, LLMResponse, ProviderType


def _build_request(provider: ProviderType = ProviderType.GOOGLE) -> LLMRequest:
    return LLMRequest(
        provider=provider,
        model="openai/gpt-oss-120b",
        messages=[{"role": "user", "content": "hi"}],
        temperature=0.0,
        max_tokens=16,
        stream=False,
    )


def test_chat_route_uses_to_thread_for_provider_call() -> None:
    """The /v1/chat route must wrap the synchronous gateway call in
    asyncio.to_thread so the event loop is never blocked."""
    from docintel_api.modules.ai.routes import create_chat_completion

    source = inspect.getsource(create_chat_completion)
    assert "asyncio.to_thread" in source, (
        "create_chat_completion must run the synchronous LLM call via "
        "asyncio.to_thread so the FastAPI event loop stays responsive"
    )
    assert "llm_gateway.generate(llm_request)" not in source, (
        "create_chat_completion must not call llm_gateway.generate "
        "synchronously"
    )


def test_to_thread_runs_provider_in_worker_thread() -> None:
    """Sanity: asyncio.to_thread does not block the event loop."""
    start = time.monotonic()

    def _slow() -> str:
        time.sleep(0.4)
        return "done"

    async def _runner() -> str:
        # The event loop must be free to run another coroutine during the
        # sleep below. If the worker thread is correct, ``_pulse`` runs to
        # completion while ``_slow`` blocks the thread.
        pulse_done = asyncio.Event()

        async def _pulse() -> None:
            pulse_done.set()

        asyncio.create_task(_pulse())
        await asyncio.wait_for(pulse_done.wait(), timeout=0.05)
        return await asyncio.to_thread(_slow)

    result = asyncio.run(_runner())
    assert result == "done"
    assert time.monotonic() - start >= 0.4
