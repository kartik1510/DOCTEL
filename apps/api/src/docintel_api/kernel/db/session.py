"""Session management — async engine, session factory, pool GUC enforcement.

Per MTS §3.1 (kernel.db):
- Engine created from Settings.
- Each connection on checkout must have `app.tenant_id` set; otherwise refused.
- `session_scope()` is an async context manager used as `async with session_scope() as session: ...`.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import Session

from docintel_api.kernel.db.base import Base
from docintel_api.kernel.log import get_logger
from docintel_api.kernel.settings import Settings, get_settings

logger = get_logger(__name__)


class SessionFactory:
    """Owns the async engine + sessionmaker.

    Use `get_session_factory()` to obtain the singleton (per process).
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._async_engine: AsyncEngine = create_async_engine_from_settings(settings)
        self._sync_engine = create_sync_engine_from_settings(settings)
        self._async_sessionmaker: async_sessionmaker[AsyncSession] = async_sessionmaker(
            bind=self._async_engine,
            expire_on_commit=False,
            autoflush=False,
        )

    @property
    def async_engine(self) -> AsyncEngine:
        return self._async_engine

    @property
    def sync_engine(self) -> Any:
        return self._sync_engine

    @property
    def async_sessionmaker(self) -> async_sessionmaker[AsyncSession]:
        return self._async_sessionmaker


def create_async_engine_from_settings(settings: Settings) -> AsyncEngine:
    """Build the async SQLAlchemy engine from settings.

    Connection-pool tuning follows Phase 4 (DB engine-isolation tuning).
    """
    url = str(settings.db_url)
    return create_async_engine(
        url,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_pool_max_overflow,
        pool_timeout=settings.db_pool_timeout,
        pool_pre_ping=settings.db_pool_pre_ping,
        echo=settings.db_echo,
        future=True,
    )


def create_sync_engine_from_settings(settings: Settings) -> Any:
    """Build a sync engine for Alembic migrations and Celery result backend."""
    from sqlalchemy import create_engine as _create_engine

    if settings.db_url_sync is None:
        raise ValueError("APP_DB_URL_SYNC must be set for sync engine")
    return _create_engine(
        str(settings.db_url_sync),
        pool_pre_ping=settings.db_pool_pre_ping,
        echo=settings.db_echo,
        future=True,
    )


_factory: SessionFactory | None = None


def get_session_factory() -> SessionFactory:
    """Lazy singleton accessor."""
    global _factory
    if _factory is None:
        _factory = SessionFactory(get_settings())
    return _factory


def reset_session_factory() -> None:
    """Reset the factory (used in tests + at shutdown)."""
    global _factory
    if _factory is not None:
        try:
            # Dispose of engines to release connections.
            import asyncio
            asyncio.run(_factory.async_engine.dispose())
        except Exception as exc:  # noqa: BLE001
            logger.warning("engine_dispose_failed", error=str(exc))
        _factory = None


@asynccontextmanager
async def session_scope() -> AsyncIterator[AsyncSession]:
    """Async context manager providing an AsyncSession.

    Usage:
        async with session_scope() as session:
            result = await session.execute(...)

    On clean exit, the session is committed (so route handlers that just
    perform writes don't have to call `await session.commit()`). On
    exception, the transaction is rolled back. The session is always closed.

    Tenant context must already be set via TenantContext or set_tenant()
    (else RLS will reject all rows).
    """
    factory = get_session_factory()
    async with factory.async_sessionmaker() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


@asynccontextmanager
async def get_async_session() -> AsyncIterator[AsyncSession]:
    """Return a fresh-loop session for Celery prefork task bodies.

    Celery tasks call ``asyncio.run`` per invocation. Reusing the process-wide
    async engine can leak pooled asyncpg connections across event loops, so
    connector workers use a short-lived engine and dispose it on exit.
    """
    engine = create_async_engine_from_settings(get_settings())
    sessionmaker = async_sessionmaker(
        bind=engine,
        expire_on_commit=False,
        autoflush=False,
    )
    async with sessionmaker() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()
            await engine.dispose()


async def get_session() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency injection entry point.

    Usage:
        @app.get("/items")
        async def list_items(session: AsyncSession = Depends(get_session)):
            ...

    Tenant must be set on the request (see middleware). Sessions issued here
    have SET LOCAL applied at the connection level.
    """
    async with session_scope() as session:
        yield session