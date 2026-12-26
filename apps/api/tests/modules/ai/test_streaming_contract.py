"""Tests for chat streaming terminal-event semantics.

The frontend parser switches on `event:` names emitted by the streaming
service. Cancellation, provider failure, and normal completion must each
produce exactly one terminal event of the right type, and cancellation
must NOT also emit `stream_complete`.
"""
from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any, AsyncIterator, List

import pytest

from docintel_api.modules.ai.streaming import (
    StreamConfig,
    StreamChunk,
    StreamingError,
    StreamingService,
)


async def _sse(svc: StreamingService, gen: AsyncIterator[StreamChunk]) -> List[str]:
    response = await svc.create_stream(gen)
    chunks: list[bytes] = []

    async def consume() -> None:
        async for chunk in response.body_iterator:
            chunks.append(chunk if isinstance(chunk, bytes) else chunk.encode())

    task = asyncio.create_task(consume())
    # Drive enough of the event generator that cancellation can take effect.
    await asyncio.sleep(0)
    return [chunk.decode() for chunk in chunks]


@pytest.mark.asyncio
async def test_stream_complete_is_only_terminal_event_for_normal_completion() -> None:
    svc = StreamingService(StreamConfig(timeout_seconds=5, chunk_delay_ms=0))
    stream_id = str(uuid.uuid4())

    async def gen() -> AsyncIterator[StreamChunk]:
        yield StreamChunk(content="hello", delta="hello", is_final=True)

    response = await svc.create_stream(gen(), stream_id=stream_id)
    body_parts: list[bytes] = []
    async for chunk in response.body_iterator:
        if isinstance(chunk, bytes):
            body_parts.append(chunk)
        else:
            body_parts.append(chunk.encode())
    body = b"".join(body_parts).decode()
    events = [line for line in body.splitlines() if line.startswith("event:")]
    assert events[-1] == "event: stream_complete"


@pytest.mark.asyncio
async def test_cancellation_emits_stream_cancelled_without_stream_complete() -> None:
    svc = StreamingService(StreamConfig(timeout_seconds=5, chunk_delay_ms=0))
    stream_id = str(uuid.uuid4())

    async def gen() -> AsyncIterator[StreamChunk]:
        yield StreamChunk(content="a", delta="a")
        yield StreamChunk(content="b", delta="b")
        # Simulate the client closing the connection mid-stream.
        svc.cancel_stream(stream_id)
        yield StreamChunk(content="c", delta="c")

    response = await svc.create_stream(gen(), stream_id=stream_id)
    body_parts: list[bytes] = []
    async for chunk in response.body_iterator:
        if isinstance(chunk, bytes):
            body_parts.append(chunk)
        else:
            body_parts.append(chunk.encode())
    body = b"".join(body_parts).decode()
    events = [line for line in body.splitlines() if line.startswith("event:")]
    assert "event: stream_cancelled" in events
    assert "event: stream_complete" not in events


@pytest.mark.asyncio
async def test_streaming_error_is_classified_separately_from_completion() -> None:
    from docintel_api.modules.ai.streaming import StreamingError

    svc = StreamingService(StreamConfig(timeout_seconds=1, chunk_delay_ms=0))

    async def slow_gen() -> AsyncIterator[StreamChunk]:
        yield StreamChunk(content="first", delta="first")
        await asyncio.sleep(2.0)  # forces timeout

    with pytest.raises(StreamingError):
        async for _ in svc.stream_with_timeout(slow_gen()):
            pass
