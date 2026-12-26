"""Celery worker health probe.

Per MTS §3.16 + Phase 3 §8.

Used by /readyz to confirm at least one Celery worker is reachable.
"""

from __future__ import annotations

import asyncio
import socket
from typing import Any

from docintel_api.kernel.log import get_logger
from docintel_api.kernel.settings import get_settings

logger = get_logger(__name__)


async def ping_workers(timeout_s: float = 1.0) -> bool:
    """Best-effort liveness check for at least one Celery worker.

    Sprint 0 implementation: a TCP probe against the broker host/port.
    Sprint 1 will replace with a real Celery inspect call.
    """
    settings = get_settings()
    url = str(settings.celery_broker_url)
    # Parse host:port from redis://...
    try:
        if url.startswith("redis://"):
            _, rest = url.split("redis://", 1)
            if "@" in rest:
                rest = rest.split("@", 1)[1]
            host, _, port_s = rest.partition(":")
            port = int(port_s.split("/", 1)[0]) if port_s else 6379
        else:
            return False
    except Exception as exc:  # noqa: BLE001
        logger.warning("celery_broker_url_parse_failed", url=url, error=str(exc))
        return False

    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(host=host, port=port),
            timeout=timeout_s,
        )
        writer.close()
        await writer.wait_closed()
        return True
    except (socket.error, asyncio.TimeoutError, OSError):
        return False