"""Health endpoints — /healthz, /readyz, /health.

Per MTS §10 (Deployment) and Phase 3 §8.

- /healthz: liveness — process alive
- /readyz:  readiness — DB + Redis + Celery reachable
- /health:  deep — external dependencies (Auth0, OpenAI, Anthropic) cached 60s
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from fastapi import APIRouter, Response, status

from docintel_api.kernel.log import get_logger
from docintel_api.kernel.redis.client import get_redis_client
from docintel_api.kernel.settings import get_settings

logger = get_logger(__name__)

router = APIRouter(tags=["health"], include_in_schema=True)


@router.get("/healthz")
async def liveness() -> dict[str, Any]:
    """Process liveness — always 200 if the process is up."""
    return {"status": "ok", "ts": time.time()}


@router.get("/readyz")
async def readiness(response: Response) -> dict[str, Any]:
    """Readiness — DB + Redis + Celery workers reachable.

    Returns 503 if any critical dependency is unreachable.
    """
    checks: dict[str, str] = {}

    # Run independent probes concurrently so readiness latency is bounded by
    # the slowest dependency rather than the sum of Redis, DB, and worker
    # timeouts.
    async def _redis() -> str:
        try:
            client = get_redis_client().async_client()
            await asyncio.wait_for(client.ping(), timeout=1.0)
            return "ok"
        except Exception as exc:
            return f"error: {exc}"

    async def _db() -> str:
        try:
            from sqlalchemy import text as _text

            from docintel_api.kernel.db.session import get_session_factory

            async def _ping() -> None:
                async with get_session_factory().async_engine.connect() as conn:
                    await conn.execute(_text("SELECT 1"))

            await asyncio.wait_for(_ping(), timeout=1.0)
            return "ok"
        except Exception as exc:
            return f"error: {exc}"

    async def _celery() -> str:
        try:
            from docintel_api.kernel.celery_health import ping_workers

            return "ok" if await ping_workers(timeout_s=1.0) else "unreachable"
        except Exception as exc:
            return f"error: {exc}"

    redis_result, db_result, celery_result = await asyncio.gather(
        _redis(), _db(), _celery()
    )
    checks.update(
        redis=redis_result,
        db=db_result,
        celery=celery_result,
    )

    healthy = all(v == "ok" for v in checks.values())
    if not healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {
        "status": "ok" if healthy else "degraded",
        "checks": checks,
        "ts": time.time(),
    }


_deep_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_DEEP_TTL = 60.0


@router.get("/health")
async def deep_health() -> dict[str, Any]:
    """Deep health — external dependencies with 60s cache.

    Only dependencies this deployment actually uses are probed. Optional
    integrations (the LLM provider, Google Drive) report ``not_configured``
    when no credentials are present; that is a valid state and does NOT
    mark the service degraded. Core infrastructure (Postgres, Redis, Celery)
    is covered by ``/readyz``.
    """
    now = time.time()
    cached = _deep_cache.get("deps")
    if cached and (now - cached[0]) < _DEEP_TTL:
        return cached[1]

    settings = get_settings()
    deps: dict[str, str] = {}

    async def _check(name: str, coro_factory: Any) -> None:
        try:
            await asyncio.wait_for(coro_factory(), timeout=3.0)
            deps[name] = "ok"
        except Exception as exc:
            deps[name] = f"error: {exc}"

    def _secret(value: Any) -> str:
        """Unwrap a pydantic SecretStr (or plain str) without logging it."""
        getter = getattr(value, "get_secret_value", None)
        return getter() if callable(getter) else (value or "")

    # Object storage (MinIO / S3) — required for uploads and previews.
    async def _object_storage() -> None:
        import httpx

        async with httpx.AsyncClient(timeout=3.0) as c:
            resp = await c.get(f"{settings.s3_endpoint_url}/minio/health/live")
            resp.raise_for_status()

    await _check("object_storage", _object_storage)

    # LLM provider (Google AI Studio / Gemini) — optional.
    if _secret(getattr(settings, "google_api_key", None)):

        async def _llm() -> None:
            import httpx

            key = _secret(settings.google_api_key)
            base = (
                getattr(settings, "google_base_url", None)
                or "https://generativelanguage.googleapis.com/v1beta"
            ).rstrip("/")
            # google_base_url may point at the OpenAI-compatibility surface
            # (".../v1beta/openai"); the native models endpoint lives one
            # level up, at the v1beta root.
            base = base.removesuffix("/openai")
            async with httpx.AsyncClient(timeout=3.0) as c:
                resp = await c.get(
                    f"{base}/models", headers={"x-goog-api-key": key}
                )
                resp.raise_for_status()

        await _check("llm_provider", _llm)
    else:
        deps["llm_provider"] = "not_configured"

    # Google Drive connector — optional.
    deps["google_drive"] = (
        "configured"
        if _secret(getattr(settings, "google_client_id", None))
        else "not_configured"
    )

    healthy = not any(v.startswith("error") for v in deps.values())
    payload = {
        "status": "ok" if healthy else "degraded",
        "dependencies": deps,
        "ts": now,
    }
    _deep_cache["deps"] = (now, payload)
    return payload
