"""Redis client wrapper — sync + async interfaces.

Per MTS §3.1, §6, Phase 3 (Architecture §10).
Provides:
- async client (aioredis) for FastAPI hot path
- sync client for Celery + scripts
- pub/sub helpers
- token-bucket rate-limit script
"""

from __future__ import annotations

import json
from typing import Any

import redis.asyncio as aioredis
import redis as redislib
from redis.asyncio.connection import ConnectionPool as AsyncConnectionPool
from redis.connection import ConnectionPool as SyncConnectionPool

from docintel_api.kernel.log import get_logger
from docintel_api.kernel.settings import Settings, get_settings

logger = get_logger(__name__)


class RedisClient:
    """Wraps async + sync Redis clients with sensible defaults."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        url = str(settings.redis_url)

        # Async pool.
        self._async_pool: AsyncConnectionPool = AsyncConnectionPool.from_url(
            url,
            max_connections=settings.redis_max_connections,
            socket_timeout=settings.redis_socket_timeout,
            decode_responses=False,
        )

        # Sync pool (for Celery + scripts).
        self._sync_pool: SyncConnectionPool = SyncConnectionPool.from_url(
            url,
            max_connections=settings.redis_max_connections,
            socket_timeout=settings.redis_socket_timeout,
            decode_responses=False,
        )

    @property
    def async_pool(self) -> AsyncConnectionPool:
        return self._async_pool

    @property
    def sync_pool(self) -> SyncConnectionPool:
        return self._sync_pool

    def async_client(self) -> aioredis.Redis:
        return aioredis.Redis(connection_pool=self._async_pool)

    def sync_client(self) -> redislib.Redis:
        return redislib.Redis(connection_pool=self._sync_pool)

    async def close(self) -> None:
        await self._async_pool.aclose()
        self._sync_pool.disconnect()


_client: RedisClient | None = None


def get_redis_client() -> RedisClient:
    """Lazy singleton accessor."""
    global _client
    if _client is None:
        _client = RedisClient(get_settings())
    return _client


async def close_redis_client() -> None:
    """Async shutdown hook for FastAPI lifespan."""
    global _client
    if _client is not None:
        await _client.close()
        _client = None


def reset_redis_client() -> None:
    """Reset (used by tests)."""
    global _client
    _client = None


# ----- Lua scripts (registered lazily) -----

# Token-bucket rate limit:
# KEYS[1] = bucket key
# ARGV[1] = capacity
# ARGV[2] = refill_rate (tokens per second)
# ARGV[3] = now (epoch ms)
# ARGV[4] = cost
# Returns: {allowed (0|1), remaining, retry_after_ms}
TOKEN_BUCKET_LUA = """
local capacity = tonumber(ARGV[1])
local refill_rate = tonumber(ARGV[2])
local now_ms = tonumber(ARGV[3])
local cost = tonumber(ARGV[4])

local bucket = redis.call('HMGET', KEYS[1], 'tokens', 'last')
local tokens = tonumber(bucket[1]) or capacity
local last = tonumber(bucket[2]) or now_ms

local delta = math.max(0, now_ms - last)
local refill = (delta / 1000.0) * refill_rate
tokens = math.min(capacity, tokens + refill)

local allowed = 0
if tokens >= cost then
  tokens = tokens - cost
  allowed = 1
end

redis.call('HMSET', KEYS[1], 'tokens', tokens, 'last', now_ms)
redis.call('PEXPIRE', KEYS[1], 60000)

local retry_after_ms = 0
if allowed == 0 then
  retry_after_ms = math.ceil(((cost - tokens) / refill_rate) * 1000)
end

return {allowed, math.floor(tokens), retry_after_ms}
"""


# ----- Convenience helpers -----

async def cache_get_json(client: aioredis.Redis, key: str) -> Any:
    """Fetch a JSON-encoded value from Redis. Returns None if missing."""
    raw = await client.get(key)
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return None


async def cache_set_json(
    client: aioredis.Redis,
    key: str,
    value: Any,
    *,
    ttl_seconds: int,
) -> None:
    """Store a JSON-encoded value with TTL (seconds)."""
    await client.set(key, json.dumps(value, default=str), ex=ttl_seconds)


async def cache_invalidate_prefix(client: aioredis.Redis, prefix: str) -> int:
    """Invalidate all keys matching a prefix. Returns count."""
    count = 0
    async for key in client.scan_iter(match=f"{prefix}*"):
        await client.delete(key)
        count += 1
    return count