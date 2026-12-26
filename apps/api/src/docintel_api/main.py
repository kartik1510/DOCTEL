"""DocIntel API — FastAPI bootstrap.

Implements MTS §2.2 (Service responsibilities), §6 (Engineering Rules), and §8 (Observability).
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import ORJSONResponse

# Importing modules registers their models on Base.metadata (Sprint 1).
from docintel_api import (
    __version__,
    modules,  # noqa: F401
)
from docintel_api.kernel.db.session import get_session_factory, session_scope
from docintel_api.kernel.health import router as health_router
from docintel_api.kernel.log import configure_logging, get_logger
from docintel_api.kernel.middleware import (
    IdempotencyMiddleware,
    PrincipalResolverMiddleware,
    RateLimitMiddleware,
    RequestIDMiddleware,
    SecurityHeadersMiddleware,
    install_exception_handlers,
)
from docintel_api.kernel.redis.client import close_redis_client, get_redis_client
from docintel_api.kernel.settings import get_settings
from docintel_api.kernel.telemetry import init_telemetry, mount_prometheus

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Application lifespan — start/stop hook.

    Per MTS §10: external services warmed at startup, closed at shutdown.
    """
    settings = get_settings()
    settings.instance_id = settings.instance_id or os.uname().nodename + ":" + str(os.getpid())

    logger.info(
        "api_starting",
        env=settings.env,
        version=__version__,
        region=settings.region,
        instance_id=settings.instance_id,
    )

    # Warm the async Redis and database connections so the first user request
    # does not pay DNS/TCP/connection setup. Startup remains bounded: compose
    # and Kubernetes readiness decide whether dependencies are available.
    redis_client = get_redis_client().async_client()
    await redis_client.ping()

    session_factory = get_session_factory()
    async with session_factory.async_engine.connect() as connection:
        from sqlalchemy import text as _text

        await connection.execute(_text("SELECT 1"))

    # Install SQLAlchemy event listener that applies tenant GUC on connection
    # checkout. Required for multi-tenant RLS (Sprint 1 critical path).
    try:
        from docintel_api.kernel.db.tenant import install_tenant_event_listeners

        engine = session_factory.async_engine
        install_tenant_event_listeners(engine, require_tenant=False)
    except Exception as exc:
        logger.warning("tenant_listener_install_failed", error=str(exc))

    # Init telemetry (FastAPI auto-instrumentation).
    try:
        # Engine is already initialized above (when installing tenant listener).
        init_telemetry(app=app, async_engine=engine)
    except Exception as exc:
        logger.warning("telemetry_init_failed", error=str(exc))

    # ----- Admin bootstrap (Sprint 17+) ------------------------------------
    # If ``APP_ADMIN_BOOTSTRAP_EMAIL`` is set, idempotently create / promote
    # that user to the ``admin`` role across all their orgs and ensure the
    # ``admin`` role exists with the full ``admin.*`` permission set.
    # This is the only way today for any user to get admin.* perms; see
    # modules/admin/bootstrap.py for the full rationale.
    try:
        from docintel_api.modules.admin.bootstrap import (
            is_admin_bootstrap_configured,
            run_admin_bootstrap,
        )

        if is_admin_bootstrap_configured():
            async with session_scope() as bootstrap_session:
                summary = await run_admin_bootstrap(bootstrap_session)
                await bootstrap_session.commit()
                logger.info("admin_bootstrap_summary", **summary)
    except Exception as exc:  # noqa: BLE001
        # Never let bootstrap failure prevent the API from starting; just
        # log loudly so the operator notices.
        logger.error("admin_bootstrap_failed", error=str(exc), exc_info=True)

    logger.info("api_ready")
    try:
        yield
    finally:
        logger.info("api_stopping")
        await close_redis_client()
        # Dispose SQLAlchemy pools in the current event loop. Calling the
        # synchronous test helper here would create a nested asyncio.run().
        await session_factory.async_engine.dispose()
        session_factory.sync_engine.dispose()
        logger.info("api_stopped")


def register_module_routes(app: FastAPI) -> None:
    """Wire bounded-context routes.

    Each module owns its own prefix in its router; we include without an
    extra prefix to avoid double-prefixing.

    Sprint 1: identity, orgs, rbac, audit.
    Sprint 2: + documents, ingest.
    Sprint 3: + parsing.
    Sprint 4: + knowledge.
    """
    from docintel_api.modules.admin.routes import router as admin_routes
    from docintel_api.modules.ai.routes import (
        conversations_router,
    )
    from docintel_api.modules.ai.routes import (
        router as ai_router,
    )
    from docintel_api.modules.audit import register_routes as audit_routes
    from docintel_api.modules.documents import register_routes as documents_routes
    from docintel_api.modules.googledrive.routes import router as googledrive_router
    from docintel_api.modules.identity import register_routes as identity_routes
    from docintel_api.modules.ingest import register_routes as ingest_routes
    from docintel_api.modules.knowledge import indexing_router
    from docintel_api.modules.knowledge.retrieval_routes import retrieval_router
    from docintel_api.modules.mcp.routes import router as mcp_router
    from docintel_api.modules.orgs import register_routes as orgs_routes
    from docintel_api.modules.parsing import processing_router
    from docintel_api.modules.rbac import register_routes as rbac_routes

    identity_routes(app)
    orgs_routes(app)
    rbac_routes(app)
    audit_routes(app)
    documents_routes(app)
    ingest_routes(app)
    app.include_router(ai_router)
    app.include_router(conversations_router)
    app.include_router(processing_router)
    app.include_router(indexing_router)
    app.include_router(retrieval_router)
    app.include_router(admin_routes)
    app.include_router(mcp_router)
    app.include_router(googledrive_router)


def create_app() -> FastAPI:
    """Build the FastAPI app. Idempotent."""
    configure_logging()
    settings = get_settings()

    app = FastAPI(
        title="DocIntel API",
        description="Enterprise Knowledge Operating System for Engineering Teams.",
        version=__version__,
        lifespan=lifespan,
        default_response_class=ORJSONResponse,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
    )

    # ----- CORS -----
    # Tightened (Sprint 11+):
    # - Methods/headers are explicit allowlists; the wildcard `*` is no
    #   longer accepted for credentials-bearing requests.
    # - In production we reject a wildcard origin at startup (see Settings
    #   validator) and refuse HTTP origins.
    _cors_methods = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
    _cors_headers = [
        "Authorization",
        "Content-Type",
        "Idempotency-Key",
        "X-Request-Id",
        "X-Trace-Id",
        "X-Dev-User",  # kept for backwards-compat tooling but ignored by middleware
        "X-Dev-Org",
    ]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=_cors_methods,
        allow_headers=_cors_headers,
        expose_headers=[
            "X-Request-Id",
            "X-Trace-Id",
            "RateLimit-Limit",
            "RateLimit-Remaining",
            "RateLimit-Reset",
            "Retry-After",
            "Idempotent-Replayed",
        ],
        max_age=600,
    )

    # ----- Middleware (order matters) -----
    # Starlette's ``add_middleware`` does ``user_middleware.insert(0, ...)``,
    # so the LAST ``add_middleware`` call ends up at ``user_middleware[0]``
    # and is therefore the OUTERMOST layer in the wrap stack. To get the
    # execution order we want
    #
    #   SecurityHeaders → CORS → PrincipalResolver → RateLimit → Idempotency → RequestID → router
    #
    # we register them in *reverse* — RequestID first (innermost), and
    # SecurityHeadersMiddleware last (outermost, so headers are set on
    # every response including error envelopes).
    app.add_middleware(RequestIDMiddleware)
    app.add_middleware(IdempotencyMiddleware)
    app.add_middleware(RateLimitMiddleware)
    app.add_middleware(PrincipalResolverMiddleware)
    app.add_middleware(SecurityHeadersMiddleware)

    # ----- Health endpoints -----
    app.include_router(health_router)

    # ----- Prometheus /metrics -----
    mount_prometheus(app)

    # ----- Exception handlers -----
    install_exception_handlers(app)

    # ----- Module routes (Sprint 1: identity, orgs, rbac, audit; Sprint 2: + documents, ingest) -----
    register_module_routes(app)

    # ----- Startup banner -----
    @app.get("/", include_in_schema=False)
    async def root() -> dict[str, object]:
        return {
            "service": settings.name,
            "version": __version__,
            "env": settings.env,
            "region": settings.region,
            "docs": "/docs",
            "openapi": "/openapi.json",
        }

    logger.info("app_constructed", version=__version__)
    return app


# Module-level FastAPI instance for uvicorn.
app = create_app()
