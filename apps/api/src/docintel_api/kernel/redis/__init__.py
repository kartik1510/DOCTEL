"""Redis kernel — singleton client for cache, sessions, rate-limit, broker, pubsub.

Per MTS §3.1 and Phase 3 (Architecture):
- Single Redis instance for v1.
- AOF persistence enabled.
- Key prefixes separate concerns: cache:*, sess:*, rl:*, queue:*, pubsub:*.
"""

from docintel_api.kernel.redis.client import (
    RedisClient,
    close_redis_client,
    get_redis_client,
    reset_redis_client,
)

__all__ = [
    "RedisClient",
    "close_redis_client",
    "get_redis_client",
    "reset_redis_client",
]