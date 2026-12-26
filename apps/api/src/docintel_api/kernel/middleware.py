"""HTTP middleware — request id, idempotency, rate limit, error handler, tenant resolver.

Per MTS §6 (Engineering Rules):
- Every request gets an X-Request-Id; propagated into OTel + logs.
- POST/PATCH/DELETE honor Idempotency-Key (24h dedup).
- Errors → RFC 7807 Problem+JSON.
- Principal resolved from JWT; TenantContext installed for the request scope.
"""

from __future__ import annotations

import json
import uuid
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

from fastapi import Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from docintel_api.kernel.db.tenant import TenantContext
from docintel_api.kernel.errors import AppError, Problem
from docintel_api.kernel.idempotency import check as idem_check
from docintel_api.kernel.idempotency import store as idem_store
from docintel_api.kernel.log import get_logger
from docintel_api.kernel.ratelimit import consume as rl_consume
from docintel_api.kernel.security import Principal

logger = get_logger(__name__)


# ----- Current-request context (FastAPI request state) -----


def get_current_principal() -> Principal | None:
    """Return the principal bound to the current request, if any.

    Set by PrincipalResolverMiddleware.
    """

    # We store on the Request.state; fall back to None if absent.
    request = _current_request.get()
    if request is None:
        return None
    return getattr(request.state, "principal", None)


# ContextVar trick for accessing the current request in deps.
_current_request: ContextVar[Request | None] = ContextVar("docintel_current_request", default=None)


# ----- Middleware classes -----


class RequestIDMiddleware(BaseHTTPMiddleware):
    """Generate X-Request-Id and thread into OTel + logs."""

    async def dispatch(self, request: Request, call_next: Any) -> Response:
        request_id = request.headers.get("X-Request-Id") or str(uuid.uuid4())
        request.state.request_id = request_id
        # Bind into structlog context for this request.
        from structlog.contextvars import bind_contextvars, clear_contextvars

        clear_contextvars()
        bind_contextvars(request_id=request_id, route=request.url.path)

        token = _current_request.set(request)
        try:
            response = await call_next(request)
            response.headers["X-Request-Id"] = request_id
            return response
        finally:
            _current_request.reset(token)
            clear_contextvars()


class PrincipalResolverMiddleware(BaseHTTPMiddleware):
    """Resolve principal from Authorization header → request.state.

    Two token shapes are accepted and dispatched explicitly:
      * RS256 JWT (production)  — verified by :class:`JWTVerifier` against
        the Auth0 JWKS.
      * Opaque HMAC (development) — verified by
        :func:`verify_opaque_access_token` with the shared secret from
        settings. Issued by ``SessionService.issue_access_token``.

    The dispatch is structural (:func:`is_jwt_format`); neither verifier
    is ever handed the other's input. This is the fix for the
    ``Invalid header string: 'utf-8' codec can't decode byte ...`` log
    spam that previously broke every authenticated dev request.
    """

    async def dispatch(self, request: Request, call_next: Any) -> Response:
        principal = self._resolve_principal(request)
        request.state.principal = principal

        # Install TenantContext for the rest of the request. The token is
        # stashed on a per-request attribute (NOT ``self._ctx_token`` —
        # that would race between concurrent requests) so the finally
        # block resets the right contextvar token.
        ctx_token = None
        if principal is not None:
            from docintel_api.kernel.db.tenant import _tenant_context_var

            ctx = TenantContext(
                org_id=principal.org_id,
                user_id=principal.user_id,
                actor_type=principal.actor_type,
                trace_id=request.headers.get("X-Trace-Id"),
                request_id=getattr(request.state, "request_id", None),
            )
            ctx_token = _tenant_context_var.set(ctx)

        try:
            return await call_next(request)
        finally:
            if ctx_token is not None:
                from docintel_api.kernel.db.tenant import _tenant_context_var

                _tenant_context_var.reset(ctx_token)

    def _resolve_principal(self, request: Request) -> Principal | None:
        """Resolve the principal for this request, or None if anonymous.

        Anonymous requests are still allowed through — the middleware
        never 401s on its own. The 401 is emitted by route-level
        ``require_*`` dependencies and by :class:`IdempotencyMiddleware`
        when the Idempotency-Key header is set.

        NOTE: The previous ``X-Dev-User`` / ``X-Dev-Org`` bypass that
        granted Owner-equivalent permissions based on two header values
        has been REMOVED (Sprint 11+). It was a critical takeover vector
        when development environments were reachable from the network.
        All callers must authenticate via /v1/auth/login or /v1/auth/signup.
        """
        from docintel_api.kernel.security import (
            get_access_token_secret,
            get_jwt_verifier,
            is_jwt_format,
            principal_from_opaque_claims,
            verify_opaque_access_token,
        )

        # Standard Authorization: Bearer <token> path. The HttpOnly
        # ``docintel_at`` cookie is the equivalent for SPAs — accept it
        # when the Authorization header is absent so SPA requests that
        # rely on the cookie (rather than the in-memory bearer token)
        # still authenticate.
        token: str | None = None
        auth = request.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            token = auth.removeprefix("Bearer ").strip()
        if not token:
            cookie_token = request.cookies.get("docintel_at")
            if cookie_token:
                token = cookie_token
        if not token:
            return None

        # Explicit, structural dispatch — neither verifier ever sees the
        # other's token format.
        if is_jwt_format(token):
            verifier = get_jwt_verifier()
            try:
                claims = verifier.verify(token)
                return verifier.resolve_principal(claims)
            except Exception as exc:
                logger.warning("jwt_verify_failed", error=str(exc))
                return None

        # Opaque (dev) path. Verified with the shared secret; failures
        # are logged at info (anonymous caller) level.
        try:
            claims = verify_opaque_access_token(token, secret=get_access_token_secret())
            return principal_from_opaque_claims(claims)
        except Exception as exc:
            logger.info("opaque_token_invalid", error=str(exc))
            return None


class IdempotencyMiddleware(BaseHTTPMiddleware):
    """Honor Idempotency-Key on writes; replay cached response.

    Auth gate: when an Idempotency-Key is set, the request MUST be
    authenticated. The check is performed BEFORE the body is read, so
    that an unauthenticated request is rejected with a proper HTTP 401
    instead of crashing inside ``BaseHTTPMiddleware``'s body-replay path
    (which would otherwise return HTTP 500).

    Note on error shape: ``BaseHTTPMiddleware`` runs ``dispatch`` inside
    an ``anyio.create_task_group``; any raised exception is re-raised
    as an ``ExceptionGroup`` *outside* of ``ExceptionMiddleware`` (user
    middlewares sit between ``ServerErrorMiddleware`` and
    ``ExceptionMiddleware``). To keep the response a clean 401
    ``application/problem+json`` we return a ``JSONResponse`` directly
    rather than raising.
    """

    async def dispatch(self, request: Request, call_next: Any) -> Response:
        if request.method not in {"POST", "PATCH", "PUT", "DELETE"}:
            return await call_next(request)

        key = request.headers.get("Idempotency-Key")
        if not key:
            return await call_next(request)

        # --- Auth gate ---------------------------------------------------
        # The tenant context is installed by PrincipalResolverMiddleware,
        # which must run before this middleware (see main.py). If no
        # principal was resolved, we cannot scope the idempotency key and
        # must reject. We emit a 401 JSONResponse directly — raising
        # would tunnel through ``BaseHTTPMiddleware``'s task group and
        # arrive at the server as a wrapped ``ExceptionGroup``, which
        # ``ServerErrorMiddleware`` (the only middleware between us and
        # the wire) reports as HTTP 500.
        from docintel_api.kernel.db.tenant import current_tenant_id

        if current_tenant_id() is None:
            from docintel_api.kernel.errors import Unauthenticated

            trace_id = getattr(request.state, "request_id", None)
            problem = Unauthenticated(
                "Idempotency-Key requires an authenticated tenant"
            ).to_problem(trace_id=trace_id, instance=str(request.url))
            return JSONResponse(
                content=problem.model_dump(exclude_none=True),
                status_code=401,
                headers={"WWW-Authenticate": 'Bearer realm="docintel"'},
                media_type="application/problem+json",
            )

        # --- Read body (only after auth is confirmed) --------------------
        body = await request.body()
        body_hash = hash(body)

        cached = await idem_check(key)
        if cached is not None:
            if cached.get("body_hash") != body_hash:
                from docintel_api.kernel.errors import IdempotencyKeyReused

                problem = IdempotencyKeyReused(
                    "Idempotency-Key reused with a different request body"
                ).to_problem(
                    trace_id=getattr(request.state, "request_id", None),
                    instance=str(request.url),
                )
                return JSONResponse(
                    content=problem.model_dump(exclude_none=True),
                    status_code=400,
                    media_type="application/problem+json",
                )
            return JSONResponse(
                content=cached["response"],
                status_code=cached["status_code"],
                headers={"Idempotent-Replayed": "true"},
            )

        response = await call_next(request)

        # Streaming bodies must pass through untouched. Consuming the iterator
        # here would buffer the entire SSE response before sending its first
        # event, defeating streaming and causing client timeouts.
        content_type = response.headers.get("content-type", "").lower()
        if content_type.startswith("text/event-stream"):
            response.headers["Idempotent-Replayed"] = "false"
            return response

        # Cache 2xx responses only.
        if 200 <= response.status_code < 300:
            try:
                response_body = b""
                async for chunk in response.body_iterator:  # type: ignore[attr-defined]
                    response_body += chunk
                await idem_store(
                    key,
                    body_hash,
                    response.status_code,
                    json.loads(response_body.decode("utf-8")),
                )
                return Response(
                    content=response_body,
                    status_code=response.status_code,
                    headers={**dict(response.headers), "Idempotent-Replayed": "false"},
                    media_type=response.media_type,
                )
            except Exception as exc:
                logger.warning("idem_cache_failed", error=str(exc))

        return response


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Per-user / per-IP token bucket.

    Sprint 0: stub returns allowed=True. Sprint 1 wires Lua script.
    """

    async def dispatch(self, request: Request, call_next: Any) -> Response:
        principal = getattr(request.state, "principal", None)
        from docintel_api.kernel.settings import get_settings

        settings = get_settings()

        # Bucket key.
        if principal is not None:
            bucket_key = f"rl:user:{principal.user_id}:default"
        else:
            ip = request.client.host if request.client else "unknown"
            bucket_key = f"rl:ip:{ip}:default"

        result = await rl_consume(bucket_key, capacity=settings.rate_limit_default_per_min)
        if not result["allowed"]:
            from docintel_api.kernel.errors import RateLimited

            raise RateLimited(
                "Rate limit exceeded",
                retry_after_seconds=max(1, result.get("retry_after_ms", 1000) // 1000),
            )

        response = await call_next(request)
        response.headers["RateLimit-Remaining"] = str(result.get("remaining", 0))
        return response


# ----- Error handler -----


def _iter_exception_group(exc: BaseException) -> list[BaseException]:
    """Flatten a (possibly nested) ``BaseExceptionGroup`` to its leaf causes.

    Starlette's ``BaseHTTPMiddleware`` runs ``dispatch`` inside an
    ``anyio.create_task_group``. When the dispatch raises, the exception
    is re-raised as a ``BaseExceptionGroup`` wrapping the original
    exception. FastAPI's ``_lookup_exception_handler`` walks the MRO and
    would match an ``AppError`` directly — but it doesn't see the inner
    exception through the wrapping ``ExceptionGroup`` (whose MRO is
    ``ExceptionGroup → BaseExceptionGroup → Exception``, *not*
    ``… → AppError``). This helper extracts the leaf causes so the
    dedicated handlers can see them.
    """
    if isinstance(exc, BaseExceptionGroup):
        leaves: list[BaseException] = []
        for inner in exc.exceptions:
            leaves.extend(_iter_exception_group(inner))
        return leaves
    return [exc]


def install_exception_handlers(app: Any) -> None:
    """Register global exception handlers on a FastAPI app."""

    @app.exception_handler(RequestValidationError)
    async def _request_validation_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        """Map FastAPI/Pydantic v2 422s into the project's RFC 7807 envelope.

        Without this, FastAPI's default handler returns ``{"detail": [...]}``
        where ``detail`` is a list of ``{type, loc, msg, input}`` objects.
        That was the exact shape that crashed the React frontend with
        "Objects are not valid as a React child" when rendered in a toast
        or alert. By building a Problem directly we keep every error
        response on the same wire contract: ``{type, title, status, code,
        detail: string, trace_id?}`` — and the per-field breakdown goes in
        the ``errors`` array (typed via ``FieldError``) for clients that
        want to highlight form fields.
        """
        from docintel_api.kernel.errors import FieldError

        errors = exc.errors() or []
        parts: list[str] = []
        field_errors: list[FieldError] = []
        for entry in errors:
            if not isinstance(entry, dict):
                continue
            loc = entry.get("loc") or ()
            msg = entry.get("msg")
            if not isinstance(msg, str):
                msg = "Invalid value"
            # Render the location path so users see *which* field failed,
            # but drop the leading "body"/"query"/"path" segment since it's
            # not useful to an API consumer — only the field name matters.
            if isinstance(loc, (list, tuple)):
                field_parts = [
                    str(p) for p in loc if p not in {"body", "query", "path", "header", "cookie"}
                ]
                field = ".".join(field_parts)
            else:
                field = str(loc)
            parts.append(f"{field}: {msg}" if field else msg)
            field_errors.append(
                FieldError(
                    field=field or "_",
                    code=str(entry.get("type")) if entry.get("type") else "invalid",
                    message=msg,
                )
            )
        detail = "; ".join(parts) if parts else "Request validation failed"

        trace_id = getattr(request.state, "request_id", None)
        problem = Problem(
            type="https://errors.docintel.example/validation",
            title="Validation failed",
            status=422,
            detail=detail,
            instance=str(request.url),
            code="validation_failed",
            trace_id=trace_id,
            errors=field_errors,
        )
        logger.info(
            "request_validation_failed",
            path=request.url.path,
            method=request.method,
            errors=errors,
        )
        return JSONResponse(
            content=problem.model_dump(exclude_none=True),
            status_code=422,
            media_type="application/problem+json",
        )

    @app.exception_handler(AppError)
    async def _app_error_handler(request: Request, exc: AppError) -> JSONResponse:
        trace_id = getattr(request.state, "request_id", None)
        problem = exc.to_problem(trace_id=trace_id, instance=str(request.url))
        headers: dict[str, str] = {}
        if exc.retry_after_seconds is not None:
            headers["Retry-After"] = str(exc.retry_after_seconds)
        if exc.http_status == status.HTTP_401_UNAUTHORIZED:
            headers["WWW-Authenticate"] = 'Bearer realm="docintel"'
        return JSONResponse(
            content=problem.model_dump(exclude_none=True),
            status_code=exc.http_status,
            headers=headers,
            media_type="application/problem+json",
        )

    # Catch exceptions raised inside ``BaseHTTPMiddleware`` (which
    # Starlette wraps in an ``ExceptionGroup`` via its anyio task group).
    # Without this, an ``Unauthenticated`` raised by IdempotencyMiddleware
    # would never reach the ``AppError`` handler — the group wrapper
    # ``isinstance`` doesn't match ``AppError`` — and would fall through
    # to ``ServerErrorMiddleware`` which returns a plain HTTP 500.
    # ``ExceptionGroup`` is registered (not ``BaseExceptionGroup``) because
    # Starlette's ``add_exception_handler`` requires the class to be a
    # subclass of ``Exception``; ``ExceptionGroup`` is (it inherits from
    # both ``BaseExceptionGroup`` and ``Exception``).
    if ExceptionGroup is not None:

        @app.exception_handler(ExceptionGroup)  # type: ignore[arg-type,misc]
        async def _exception_group_handler(request: Request, exc: ExceptionGroup) -> JSONResponse:
            for inner in _iter_exception_group(exc):
                if isinstance(inner, AppError):
                    return await _app_error_handler(request, inner)  # type: ignore[arg-type]
            # No AppError in the group — treat as a generic 500.
            logger.exception(
                "unhandled_exception_group",
                error=str(exc),
                path=request.url.path,
            )
            from docintel_api.kernel.errors import InternalError

            problem = InternalError("An internal error occurred").to_problem(
                trace_id=getattr(request.state, "request_id", None),
                instance=str(request.url),
            )
            return JSONResponse(
                content=problem.model_dump(exclude_none=True),
                status_code=500,
                media_type="application/problem+json",
            )

    @app.exception_handler(Exception)
    async def _unhandled_handler(request: Request, exc: Exception) -> JSONResponse:
        from docintel_api.kernel.errors import InternalError

        logger.exception("unhandled_exception", error=str(exc), path=request.url.path)
        problem = InternalError("An internal error occurred").to_problem(
            trace_id=getattr(request.state, "request_id", None),
            instance=str(request.url),
        )
        return JSONResponse(
            content=problem.model_dump(exclude_none=True),
            status_code=500,
            media_type="application/problem+json",
        )


# ----- Security response headers ----------------------------------------


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Add defence-in-depth response headers to every HTTP response.

    Adds:
    - ``Strict-Transport-Security`` (HSTS) — only on production-style envs.
    - ``X-Content-Type-Options: nosniff``.
    - ``X-Frame-Options: DENY`` (this API never renders in a frame).
    - ``Referrer-Policy: no-referrer``.
    - ``Permissions-Policy`` denying powerful features.
    - ``Content-Security-Policy`` — strict; the API serves JSON, not HTML.
    - ``Cross-Origin-Opener-Policy: same-origin``.

    HSTS is deliberately omitted in ``development`` so a developer hitting
    ``http://localhost`` doesn't get stuck when they later swap to HTTPS.
    """

    async def dispatch(self, request: Request, call_next: Any) -> Response:
        response = await call_next(request)
        from docintel_api.kernel.settings import get_settings

        settings = get_settings()

        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), interest-cohort=()")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'none'; frame-ancestors 'none'; base-uri 'none'",
        )
        response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        response.headers.setdefault("Cross-Origin-Resource-Policy", "same-site")

        if settings.env in ("staging", "production"):
            response.headers.setdefault(
                "Strict-Transport-Security",
                "max-age=31536000; includeSubDomains",
            )
        return response
