"""Idempotency — Redis-backed key store for write request replay.

Per MTS §6.4: every write accepts Idempotency-Key and dedupes for 24h.

Keys are stored under `idem:{org_id}:{key}` with TTL 24h.
Value is JSON: {body_hash, status_code, response}.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from docintel_api.kernel.db.tenant import current_tenant_id
from docintel_api.kernel.errors import Unauthenticated
from docintel_api.kernel.log import get_logger
from docintel_api.kernel.redis.client import get_redis_client

logger = get_logger(__name__)

IDEMPOTENCY_TTL_SECONDS = 60 * 60 * 24  # 24h


def _redis_key(key: str) -> str:
    org_id = current_tenant_id()
    if org_id is None:
        raise Unauthenticated("Idempotency requires an authenticated tenant")
    return f"idem:{org_id}:{key}"


async def check(key: str) -> dict[str, Any] | None:
    """Return cached response for this key, or None if absent."""
    client = get_redis_client().async_client()
    rkey = _redis_key(key)
    raw = await client.get(rkey)
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return None


async def store(key: str, body_hash: int, status_code: int, response: dict[str, Any]) -> None:
    """Cache a 2xx response for 24h."""
    client = get_redis_client().async_client()
    rkey = _redis_key(key)
    payload = {
        "body_hash": str(body_hash),
        "status_code": status_code,
        "response": response,
    }
    await client.set(rkey, json.dumps(payload, default=str), ex=IDEMPOTENCY_TTL_SECONDS)


def make_idempotency_key(payload: bytes) -> str:
    """Generate an idempotency key from a request payload.

    Useful for clients that want to dedupe retries at the wire level.
    """
    return hashlib.sha256(payload).hexdigest()