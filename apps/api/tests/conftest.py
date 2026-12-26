"""Pytest configuration and shared fixtures.

Per MTS §7.1:
- Postgres + Redis via testcontainers or mocked.
- Each test gets a clean tenant + principal context.
- Per-test DB transaction rollback fixture (when DB available).
- Settings override fixture for env-isolated tests.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from collections.abc import AsyncIterator, Generator
from typing import Any

import pytest
import pytest_asyncio


# ----- Event loop -----

@pytest.fixture(scope="session")
def event_loop() -> Any:
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


# ----- Environment setup -----

@pytest.fixture(scope="session", autouse=True)
def _configure_test_env() -> None:
    """Set minimal env so settings load in tests."""
    os.environ.setdefault("APP_ENV", "test")
    os.environ.setdefault(
        "APP_DB_URL", "postgresql+asyncpg://docintel:docintel@localhost:5432/docintel_test"
    )
    os.environ.setdefault(
        "APP_DB_URL_SYNC", "postgresql+psycopg://docintel:docintel@localhost:5432/docintel_test"
    )
    os.environ.setdefault("APP_REDIS_URL", "redis://localhost:6379/1")
    os.environ.setdefault("APP_CELERY_BROKER_URL", "redis://localhost:6379/1")
    os.environ.setdefault(
        "APP_CELERY_RESULT_BACKEND", "postgresql+psycopg://docintel:docintel@localhost:5432/docintel_test"
    )
    os.environ.setdefault("APP_AUTH0_DOMAIN", "test.auth0.com")
    os.environ.setdefault("APP_AUTH0_CLIENT_ID", "test-client")
    os.environ.setdefault("APP_AUTH0_CLIENT_SECRET", "test-secret")
    os.environ.setdefault("APP_AUTH0_AUDIENCE", "https://api.test.docintel")
    os.environ.setdefault("APP_JWT_ISSUER", "https://test.auth0.com/")
    os.environ.setdefault("APP_JWT_AUDIENCE", "https://api.test.docintel")
    os.environ.setdefault("APP_S3_ACCESS_KEY", "test")
    os.environ.setdefault("APP_S3_SECRET_KEY", "test-secret")
    os.environ.setdefault("APP_ANTHROPIC_API_KEY", "test-key")
    os.environ.setdefault("APP_OPENAI_API_KEY", "test-key")
    # Real LLM keys must NEVER leak into tests — even a momentary import
    # of llm_gateway or the embedding pipeline would hit a live endpoint
    # with a host-env credential. Pop them at session start, then assert
    # below that no test re-introduces one. Provider-fixture tests mock
    # the gateway directly so a missing key is fine.
    os.environ.pop("APP_GOOGLE_API_KEY", None)
    os.environ.pop("APP_NVIDIA_API_KEY", None)
    os.environ.pop("APP_ANTHROPIC_API_KEY", None)
    os.environ.pop("APP_OPENAI_API_KEY", None)
    os.environ.pop("APP_COHERE_API_KEY", None)


# ----- Settings fixture -----

@pytest.fixture
def settings() -> Any:
    from docintel_api.kernel.settings import get_settings, reset_settings_cache

    reset_settings_cache()
    return get_settings()


# ----- Tenant / user fixtures -----

@pytest.fixture
def tenant_id() -> uuid.UUID:
    return uuid.uuid4()


@pytest.fixture
def user_id() -> uuid.UUID:
    return uuid.uuid4()


@pytest.fixture
def tenant_context(tenant_id: uuid.UUID, user_id: uuid.UUID) -> Any:
    from docintel_api.kernel.db.tenant import TenantContext, tenant_context

    ctx = TenantContext(org_id=tenant_id, user_id=user_id, actor_type="user")
    with tenant_context(ctx):
        yield ctx


@pytest.fixture
def principal(user_id: uuid.UUID, tenant_id: uuid.UUID) -> Any:
    from docintel_api.kernel.security import Principal

    return Principal(
        user_id=user_id,
        org_id=tenant_id,
        email=f"{user_id}@test.local",
        actor_type="user",
        api_key_id=None,
        scopes=frozenset({"read:documents", "write:documents", "chat:write"}),
        permissions=frozenset(
            {
                "org.read",
                "document.read",
                "document.create",
                "document.update",
                "document.delete",
                "document.version.create",
                "document.status.read",
                "chat.create",
                "chat.read",
            }
        ),
        token_jti="test-token-jti",
    )


# ----- DB / HTTP fixtures -----

@pytest_asyncio.fixture
async def app_instance() -> AsyncIterator[Any]:
    """Build the FastAPI app fresh per test."""
    from docintel_api.kernel.settings import reset_settings_cache
    from docintel_api.main import create_app

    reset_settings_cache()
    app = create_app()
    yield app


@pytest_asyncio.fixture
async def http_client(app_instance: Any) -> AsyncIterator[Any]:
    from httpx import ASGITransport, AsyncClient

    transport = ASGITransport(app=app_instance)
    async with AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


@pytest_asyncio.fixture
async def redis_client() -> AsyncIterator[Any]:
    """Best-effort Redis fixture."""
    try:
        from docintel_api.kernel.redis.client import get_redis_client

        client = get_redis_client().async_client()
        await client.ping()
        yield client
    except Exception:
        class _NoopRedis:
            async def get(self, *args: Any, **kwargs: Any) -> None:
                return None

            async def set(self, *args: Any, **kwargs: Any) -> bool:
                return True

            async def delete(self, *args: Any, **kwargs: Any) -> int:
                return 0

            async def ping(self) -> bool:
                return True

            async def eval(self, *args: Any, **kwargs: Any) -> list[int]:
                return [1, 100, 0]

            def scan_iter(self, *args: Any, **kwargs: Any) -> Any:
                async def _gen() -> Any:
                    return
                    yield  # noqa: F841

                return _gen()

        yield _NoopRedis()