"""Streaming Support.

Implements Server-Sent Events (SSE) streaming including:
- Token streaming
- Partial responses
- Cancellation
- Timeout handling
- Error recovery

Per Sprint 6 requirements.
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from fastapi.responses import StreamingResponse

logger = logging.getLogger(__name__)


@dataclass
class StreamEvent:
    """A streaming event."""

    event_type: str  # 'token', 'done', 'error', 'citation'
    data: dict[str, Any]
    timestamp: datetime


@dataclass
class StreamChunk:
    """A chunk of streamed content."""

    content: str
    delta: str
    is_final: bool = False
    metadata: dict[str, Any] | None = None


@dataclass
class StreamConfig:
    """Configuration for streaming."""

    timeout_seconds: int = 120
    chunk_delay_ms: int = 10
    enable_citations: bool = True
    max_buffer_size: int = 1000


class StreamingError(Exception):
    """Error during streaming."""

    def __init__(self, message: str, error_code: str = "STREAM_ERROR"):
        self.message = message
        self.error_code = error_code
        super().__init__(message)


class StreamingService:
    """Manages streaming of AI responses.

    Provides Server-Sent Events (SSE) streaming with proper
    error handling and cancellation support.
    """

    def __init__(self, config: StreamConfig | None = None):
        """Initialize streaming service.

        Args:
            config: Streaming configuration
        """
        self.config = config or StreamConfig()
        self.active_streams: dict[str, asyncio.Event] = {}

    async def create_stream(
        self,
        content_generator: AsyncGenerator[StreamChunk, None],
        stream_id: str | None = None,
    ) -> StreamingResponse:
        """Create a streaming response.

        Args:
            content_generator: Async generator of content chunks
            stream_id: Optional stream identifier

        Returns:
            FastAPI StreamingResponse
        """
        if stream_id is None:
            stream_id = str(uuid.uuid4())

        # Create cancellation event for this stream
        self.active_streams[stream_id] = asyncio.Event()

        async def event_generator():
            """Generate SSE events."""
            try:
                # Send initial event
                yield self._format_sse_event(
                    "stream_start",
                    {"stream_id": stream_id, "timestamp": datetime.utcnow().isoformat()}
                )

                full_content = ""
                chunk_count = 0

                cancelled = False
                async for chunk in content_generator:
                    # Check if stream was cancelled
                    if self.active_streams[stream_id].is_set():
                        logger.info(f"Stream {stream_id} cancelled")
                        yield self._format_sse_event(
                            "stream_cancelled",
                            {"stream_id": stream_id, "reason": "client_cancelled"}
                        )
                        cancelled = True
                        break

                    # Send chunk event
                    full_content += chunk.content
                    chunk_count += 1

                    yield self._format_sse_event(
                        "token",
                        {
                            "content": chunk.content,
                            "delta": chunk.delta,
                            "chunk_index": chunk_count,
                            "stream_id": stream_id,
                        }
                    )

                    # Small delay to prevent overwhelming the client
                    await asyncio.sleep(self.config.chunk_delay_ms / 1000)

                # Send completion only after a normal stream exit. Cancellation
                # already emitted its single terminal event above.
                if not cancelled:
                    yield self._format_sse_event(
                        "stream_complete",
                        {
                            "stream_id": stream_id,
                            "total_chunks": chunk_count,
                            "content_length": len(full_content),
                            "timestamp": datetime.utcnow().isoformat(),
                        }
                    )

            except asyncio.CancelledError:
                logger.info(f"Stream {stream_id} cancelled by client")
                yield self._format_sse_event(
                    "stream_cancelled",
                    {"stream_id": stream_id, "reason": "asyncio_cancelled"}
                )
            except Exception as e:
                logger.error(f"Stream {stream_id} error: {e}")
                yield self._format_sse_event(
                    "stream_error",
                    {
                        "stream_id": stream_id,
                        "error": str(e),
                        "error_type": type(e).__name__,
                    }
                )
            finally:
                # Cleanup
                self.active_streams.pop(stream_id, None)

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",  # Disable nginx buffering
            }
        )

    def _format_sse_event(self, event_type: str, data: dict[str, Any]) -> str:
        """Format data as SSE event.

        Args:
            event_type: Type of event
            data: Event data

        Returns:
            Formatted SSE event string
        """
        event = f"event: {event_type}\n"
        event += f"data: {json.dumps(data)}\n\n"
        return event

    async def stream_with_timeout(
        self,
        content_generator: AsyncGenerator[StreamChunk, None],
        timeout_seconds: int | None = None,
    ) -> AsyncGenerator[StreamChunk, None]:
        """Stream content with timeout.

        Args:
            content_generator: Content generator
            timeout_seconds: Timeout in seconds

        Yields:
            Stream chunks

        Raises:
            StreamingError: If timeout is exceeded
        """
        timeout = timeout_seconds or self.config.timeout_seconds

        try:
            async with asyncio.timeout(timeout):
                async for chunk in content_generator:
                    yield chunk
        except TimeoutError:
            raise StreamingError(
                f"Stream timeout after {timeout} seconds",
                "TIMEOUT"
            )

    async def buffer_and_stream(
        self,
        content_generator: AsyncGenerator[StreamChunk, None],
        buffer_size: int | None = None,
    ) -> AsyncGenerator[StreamChunk, None]:
        """Buffer chunks and stream at controlled rate.

        Args:
            content_generator: Content generator
            buffer_size: Maximum buffer size

        Yields:
            Stream chunks
        """
        buffer_size = buffer_size or self.config.max_buffer_size
        buffer = []

        async for chunk in content_generator:
            buffer.append(chunk)

            if len(buffer) >= buffer_size:
                for buffered_chunk in buffer:
                    yield buffered_chunk
                buffer = []

        # Yield remaining buffered chunks
        for buffered_chunk in buffer:
            yield buffered_chunk

    def cancel_stream(self, stream_id: str) -> bool:
        """Cancel an active stream.

        Args:
            stream_id: Stream identifier

        Returns:
            True if cancelled, False if not found
        """
        if stream_id in self.active_streams:
            self.active_streams[stream_id].set()
            logger.info(f"Cancelled stream {stream_id}")
            return True
        return False

    def get_active_streams(self) -> list[str]:
        """Get list of active stream IDs.

        Returns:
            List of active stream IDs
        """
        return list(self.active_streams.keys())

    async def create_error_stream(
        self,
        error_message: str,
        error_code: str = "STREAM_ERROR",
    ) -> StreamingResponse:
        """Create a stream that immediately sends an error.

        Args:
            error_message: Error message
            error_code: Error code

        Returns:
            StreamingResponse with error
        """
        async def error_generator():
            yield self._format_sse_event(
                "stream_error",
                {
                    "error": error_message,
                    "error_code": error_code,
                    "timestamp": datetime.utcnow().isoformat(),
                }
            )

        return StreamingResponse(
            error_generator(),
            media_type="text/event-stream",
        )


class StreamAggregator:
    """Aggregates streamed content for processing.

    Collects streamed chunks and provides the complete content
    along with metadata for post-processing.
    """

    def __init__(self):
        """Initialize stream aggregator."""
        self.chunks: list[StreamChunk] = []
        self.full_content = ""
        self.metadata: dict[str, Any] = {}
        self.start_time = datetime.utcnow()
        self.end_time: datetime | None = None
        self.error: str | None = None

    def add_chunk(self, chunk: StreamChunk) -> None:
        """Add a chunk to the aggregator.

        Args:
            chunk: Stream chunk to add
        """
        self.chunks.append(chunk)
        self.full_content += chunk.content

        if chunk.metadata:
            self.metadata.update(chunk.metadata)

        if chunk.is_final:
            self.end_time = datetime.utcnow()

    def get_full_content(self) -> str:
        """Get the complete aggregated content.

        Returns:
            Full content string
        """
        return self.full_content

    def get_content_length(self) -> int:
        """Get the length of aggregated content.

        Returns:
            Content length in characters
        """
        return len(self.full_content)

    def get_chunk_count(self) -> int:
        """Get the number of chunks received.

        Returns:
            Number of chunks
        """
        return len(self.chunks)

    def get_duration_ms(self) -> int | None:
        """Get the duration of the stream in milliseconds.

        Returns:
            Duration in milliseconds, or None if not complete
        """
        if self.end_time:
            delta = self.end_time - self.start_time
            return int(delta.total_seconds() * 1000)
        return None

    def set_error(self, error: str) -> None:
        """Set an error for the stream.

        Args:
            error: Error message
        """
        self.error = error
        self.end_time = datetime.utcnow()

    def is_complete(self) -> bool:
        """Check if the stream is complete.

        Returns:
            True if complete, False otherwise
        """
        return self.end_time is not None or self.error is not None

    def get_summary(self) -> dict[str, Any]:
        """Get a summary of the stream.

        Returns:
            Stream summary dictionary
        """
        return {
            "chunk_count": self.get_chunk_count(),
            "content_length": self.get_content_length(),
            "duration_ms": self.get_duration_ms(),
            "is_complete": self.is_complete(),
            "has_error": self.error is not None,
            "error": self.error,
            "metadata": self.metadata,
        }

    def reset(self) -> None:
        """Reset the aggregator for reuse."""
        self.chunks = []
        self.full_content = ""
        self.metadata = {}
        self.start_time = datetime.utcnow()
        self.end_time = None
        self.error = None


async def aggregate_stream(
    content_generator: AsyncGenerator[StreamChunk, None],
) -> tuple[str, dict[str, Any]]:
    """Aggregate a stream into complete content and metadata.

    Args:
        content_generator: Stream content generator

    Returns:
        Tuple of (full_content, metadata)
    """
    aggregator = StreamAggregator()

    async for chunk in content_generator:
        aggregator.add_chunk(chunk)

    return aggregator.get_full_content(), aggregator.get_summary()
