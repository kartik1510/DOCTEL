"""Error model — AppError hierarchy → RFC 7807 Problem+JSON.

Per MTS §6.4 and Phase 7 §6:
- Public API maps internal errors to Problem JSON.
- Standard fields: type, title, status, code, trace_id.
- Optional: detail, instance, retryable, retry_after_seconds, errors[].
- Forbidden: leaking internals (stack traces, internal exception messages).
"""

from __future__ import annotations

from http import HTTPStatus
from typing import Any

from pydantic import BaseModel, Field


# ----- Problem JSON Schema -----

class FieldError(BaseModel):
    """Per-field validation error."""

    field: str = Field(..., description="JSONPath-style location (e.g. 'items[0].name')")
    code: str = Field(..., description="Short machine code (e.g. 'max_length')")
    message: str = Field(..., description="Human-readable error message")


class Problem(BaseModel):
    """RFC 7807 Problem Details."""

    type: str = Field(default="about:blank", description="URI identifying the error type")
    title: str = Field(..., description="Short, human-readable summary")
    status: int = Field(..., description="HTTP status code", ge=100, le=599)
    detail: str | None = Field(default=None, description="Human-readable explanation")
    instance: str | None = Field(default=None, description="URI identifying the occurrence")
    code: str = Field(..., description="Machine-readable error code")
    trace_id: str | None = Field(default=None, description="OpenTelemetry trace id")
    retryable: bool = Field(default=False)
    retry_after_seconds: int | None = Field(default=None, ge=0)
    errors: list[FieldError] = Field(default_factory=list)


# ----- Exception hierarchy -----

class AppError(Exception):
    """Base exception. Maps to RFC 7807 at the boundary."""

    http_status: int = HTTPStatus.INTERNAL_SERVER_ERROR
    code: str = "internal_error"
    title: str = "Internal error"
    type_uri: str = "https://errors.docintel.example/internal"
    retryable: bool = False
    retry_after_seconds: int | None = None

    def __init__(
        self,
        detail: str | None = None,
        *,
        code: str | None = None,
        title: str | None = None,
        type_uri: str | None = None,
        retryable: bool | None = None,
        retry_after_seconds: int | None = None,
        errors: list[FieldError] | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(detail or self.title)
        self.detail = detail
        self.errors = errors or []
        self.extra = extra or {}
        if code is not None:
            self.code = code
        if title is not None:
            self.title = title
        if type_uri is not None:
            self.type_uri = type_uri
        if retryable is not None:
            self.retryable = retryable
        if retry_after_seconds is not None:
            self.retry_after_seconds = retry_after_seconds

    def to_problem(self, *, trace_id: str | None = None, instance: str | None = None) -> Problem:
        return Problem(
            type=self.type_uri,
            title=self.title,
            status=self.http_status,
            detail=self.detail,
            instance=instance,
            code=self.code,
            trace_id=trace_id,
            retryable=self.retryable,
            retry_after_seconds=self.retry_after_seconds,
            errors=self.errors,
        )


# ----- 400: Client errors -----

class ValidationFailed(AppError):
    http_status = HTTPStatus.BAD_REQUEST
    code = "validation_failed"
    title = "Validation failed"
    type_uri = "https://errors.docintel.example/validation"


class InvalidStateTransition(AppError):
    http_status = HTTPStatus.BAD_REQUEST
    code = "invalid_state_transition"
    title = "Invalid state transition"
    type_uri = "https://errors.docintel.example/invalid-state"


class IdempotencyKeyReused(AppError):
    http_status = HTTPStatus.BAD_REQUEST
    code = "idempotency_key_reused"
    title = "Idempotency-Key reused with different body"
    type_uri = "https://errors.docintel.example/idempotency"


class UnsupportedMimeType(AppError):
    http_status = HTTPStatus.UNSUPPORTED_MEDIA_TYPE
    code = "unsupported_media_type"
    title = "Unsupported media type"
    type_uri = "https://errors.docintel.example/upload"


class UploadTooLarge(AppError):
    http_status = HTTPStatus.REQUEST_ENTITY_TOO_LARGE
    code = "upload_too_large"
    title = "File too large"
    type_uri = "https://errors.docintel.example/upload"


class BusinessRuleViolation(AppError):
    http_status = HTTPStatus.UNPROCESSABLE_ENTITY
    code = "business_rule_violation"
    title = "Business rule violation"
    type_uri = "https://errors.docintel.example/business"


class WorkspaceOwnershipViolation(AppError):
    """A workspace was supplied that does not belong to the caller's org.

    This guards the document → workspace → org invariant: every Document
    must reference a Workspace whose `org_id` matches the Document's
    `org_id`. Raised by the runtime validation in `DocumentService` and
    the DB-level integrity trigger (see migration 0020).
    """

    http_status = HTTPStatus.UNPROCESSABLE_ENTITY
    code = "workspace_ownership_violation"
    title = "Workspace does not belong to organization"
    type_uri = "https://errors.docintel.example/tenant"


class WorkspaceRequired(AppError):
    """A workspace_id was required but the caller omitted it.

    Distinct from `WorkspaceOwnershipViolation` so callers can show a
    targeted UI hint ("please pick a workspace") rather than a generic
    tenant-mismatch error.
    """

    http_status = HTTPStatus.UNPROCESSABLE_ENTITY
    code = "workspace_required"
    title = "Workspace is required"
    type_uri = "https://errors.docintel.example/tenant"


# ----- 401 / 403: AuthN / AuthZ -----

class Unauthenticated(AppError):
    http_status = HTTPStatus.UNAUTHORIZED
    code = "unauthenticated"
    title = "Authentication required"
    type_uri = "https://errors.docintel.example/auth"


class InvalidRefreshToken(AppError):
    http_status = HTTPStatus.UNAUTHORIZED
    code = "invalid_refresh_token"
    title = "Invalid refresh token"
    type_uri = "https://errors.docintel.example/auth"


class Forbidden(AppError):
    http_status = HTTPStatus.FORBIDDEN
    code = "forbidden"
    title = "Forbidden"
    type_uri = "https://errors.docintel.example/authz"


class OrgSuspended(Forbidden):
    code = "org_suspended"
    title = "Organization suspended"
    type_uri = "https://errors.docintel.example/authz"


class PermissionDenied(Forbidden):
    code = "permission_denied"
    title = "Permission denied"
    type_uri = "https://errors.docintel.example/authz"


class LastOwnerCannotLeave(AppError):
    http_status = HTTPStatus.CONFLICT
    code = "last_owner_cannot_leave"
    title = "Last owner cannot leave"
    type_uri = "https://errors.docintel.example/conflict"


# ----- 404 / 409 / 410 / 412 -----

class NotFound(AppError):
    http_status = HTTPStatus.NOT_FOUND
    code = "not_found"
    title = "Resource not found"
    type_uri = "https://errors.docintel.example/not-found"


class Conflict(AppError):
    http_status = HTTPStatus.CONFLICT
    code = "conflict"
    title = "Conflict"
    type_uri = "https://errors.docintel.example/conflict"


class AlreadyExists(Conflict):
    code = "already_exists"
    title = "Resource already exists"


class Gone(AppError):
    http_status = HTTPStatus.GONE
    code = "gone"
    title = "Resource gone"
    type_uri = "https://errors.docintel.example/gone"


class PreconditionFailed(AppError):
    http_status = HTTPStatus.PRECONDITION_FAILED
    code = "precondition_failed"
    title = "Precondition failed"
    type_uri = "https://errors.docintel.example/precondition"


# ----- 429: Quota / rate limit -----

class QuotaExceeded(AppError):
    http_status = HTTPStatus.TOO_MANY_REQUESTS
    code = "quota_exceeded"
    title = "Quota exceeded"
    type_uri = "https://errors.docintel.example/quota"
    retryable = True
    retry_after_seconds = 60


class RateLimited(AppError):
    http_status = HTTPStatus.TOO_MANY_REQUESTS
    code = "rate_limited"
    title = "Rate limit exceeded"
    type_uri = "https://errors.docintel.example/rate-limit"
    retryable = True
    retry_after_seconds = 30


# ----- 5xx: Server / upstream -----

class InternalError(AppError):
    http_status = HTTPStatus.INTERNAL_SERVER_ERROR
    code = "internal_error"
    title = "Internal server error"
    type_uri = "https://errors.docintel.example/internal"


class UpstreamUnavailable(AppError):
    http_status = HTTPStatus.BAD_GATEWAY
    code = "upstream_unavailable"
    title = "Upstream unavailable"
    type_uri = "https://errors.docintel.example/upstream"
    retryable = True
    retry_after_seconds = 30


class AIServiceUnavailable(AppError):
    http_status = HTTPStatus.SERVICE_UNAVAILABLE
    code = "ai_provider_unavailable"
    title = "AI provider unavailable"
    type_uri = "https://errors.docintel.example/ai"
    retryable = True
    retry_after_seconds = 30


class AIModerationRefusal(AppError):
    """Soft refusal — still returns 200 from chat endpoint with refusal=true, but raised internally."""

    http_status = HTTPStatus.OK
    code = "ai_moderation_refusal"
    title = "AI declined to answer"
    type_uri = "https://errors.docintel.example/ai"


class AIModerationBlocked(AppError):
    http_status = HTTPStatus.SERVICE_UNAVAILABLE
    code = "ai_moderation_blocked"
    title = "AI moderation blocked content"
    type_uri = "https://errors.docintel.example/ai"


class AIRateLimited(AIServiceUnavailable):
    code = "ai_rate_limited"


class VectorUnavailable(AppError):
    http_status = HTTPStatus.SERVICE_UNAVAILABLE
    code = "vector_unavailable"
    title = "Vector store unavailable"
    type_uri = "https://errors.docintel.example/infra"
    retryable = True
    retry_after_seconds = 30


class ServiceUnavailable(AppError):
    http_status = HTTPStatus.SERVICE_UNAVAILABLE
    code = "service_unavailable"
    title = "Service unavailable"
    type_uri = "https://errors.docintel.example/infra"
    retryable = True
    retry_after_seconds = 60


class UpstreamTimeout(AppError):
    http_status = HTTPStatus.GATEWAY_TIMEOUT
    code = "upstream_timeout"
    title = "Upstream timeout"
    type_uri = "https://errors.docintel.example/upstream"
    retryable = True


# ----- Connector-specific -----

class ConnectorTokenExpired(AppError):
    http_status = HTTPStatus.CONFLICT
    code = "connector_token_expired"
    title = "Connector requires re-authentication"
    type_uri = "https://errors.docintel.example/connector"


class ConnectorRateLimited(AppError):
    http_status = HTTPStatus.SERVICE_UNAVAILABLE
    code = "connector_rate_limited"
    title = "Connector rate limited"
    type_uri = "https://errors.docintel.example/connector"
    retryable = True


class ConnectorSchemaDrift(AppError):
    http_status = HTTPStatus.SERVICE_UNAVAILABLE
    code = "connector_schema_drift"
    title = "Connector schema drift"
    type_uri = "https://errors.docintel.example/connector"


class StorageObjectLost(AppError):
    http_status = HTTPStatus.SERVICE_UNAVAILABLE
    code = "storage_object_lost"
    title = "Storage object lost"
    type_uri = "https://errors.docintel.example/storage"
    retryable = True


# ----- Aliases for backward compatibility -----

# Older code (and certain third-party style guides) refers to
# ``ValidationError``; the canonical name in this kernel is
# :class:`ValidationFailed`. Re-export it under both names so legacy imports
# keep working without forcing a sweep of every connector at RC1 time.
ValidationError = ValidationFailed


# ----- Maps -----

DEFAULT_PROBLEM_MAP: dict[type[AppError], Problem] = {}