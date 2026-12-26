"""Rate limit — token bucket via Redis Lua.

Per MTS §6.4 / Phase 3 (Failure Architecture).
"""

from __future__ import annotations

import time

from docintel_api.kernel.log import get_logger
from docintel_api.kernel.redis.client import TOKEN_BUCKET_LUA, get_redis_client

logger = get_logger(__name__)


async def consume(
    bucket_key: str,
    *,
    capacity: int = 300,
    refill_rate: float = 5.0,
    cost: int = 1,
) -> dict[str, int | bool]:
    """Consume `cost` tokens from the named bucket.

    Returns {allowed: bool, remaining: int, retry_after_ms: int}.
    Falls back to allow-all if Redis is unreachable (fail-open).
    """
    try:
        client = get_redis_client().async_client()
        now_ms = int(time.time() * 1000)
        result = await client.eval(
            TOKEN_BUCKET_LUA,
            1,
            bucket_key,
            str(capacity),
            str(refill_rate),
            str(now_ms),
            str(cost),
        )
        allowed, remaining, retry_after_ms = result
        return {
            "allowed": bool(int(allowed)),
            "remaining": int(remaining),
            "retry_after_ms": int(retry_after_ms),
        }
    except Exception as exc:  # noqa: BLE001
        logger.warning("ratelimit_check_failed", error=str(exc), bucket=bucket_key)
        # Fail-open on Redis outage; better to serve traffic than block all.
        return {"allowed": True, "remaining": capacity, "retry_after_ms": 0}