"""Shared Pydantic schemas — common patterns.

Per Phase 7 §2 (REST API Specification) and MTS §6.10.
"""

from __future__ import annotations

from typing import Generic, List, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class ProblemResponse(BaseModel):
    """RFC 7807 Problem Details (mirror of kernel.errors.Problem)."""

    model_config = ConfigDict(extra="forbid")

    type: str = Field(default="about:blank")
    title: str
    status: int = Field(ge=100, le=599)
    detail: str | None = None
    instance: str | None = None
    code: str
    trace_id: str | None = None
    retryable: bool = False
    retry_after_seconds: int | None = Field(default=None, ge=0)
    errors: list["FieldError"] = Field(default_factory=list)


class FieldError(BaseModel):
    """Per-field validation error."""

    model_config = ConfigDict(extra="forbid")

    field: str
    code: str
    message: str


class CursorPage(BaseModel, Generic[T]):
    """Cursor-paginated response wrapper (Phase 7 §2.17)."""

    model_config = ConfigDict(extra="forbid")

    items: list[T]
    next_cursor: str | None = None


# Late-binding forward ref resolution
ProblemResponse.model_rebuild()