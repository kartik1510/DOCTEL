"""Audit log query schemas (Phase 7 §2.13).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Dict, Optional

from pydantic import BaseModel, ConfigDict, Field


class AuditEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    org_id: uuid.UUID
    actor_id: Optional[uuid.UUID]
    actor_type: str
    api_key_id: Optional[uuid.UUID]
    action: str
    resource_type: str
    resource_id: Optional[uuid.UUID]
    ip: Optional[str]
    user_agent: Optional[str]
    request_id: Optional[uuid.UUID]
    trace_id: Optional[uuid.UUID]
    detail: Optional[Dict[str, Any]] = None
    row_hash: str  # hex
    prev_hash: Optional[str] = None  # hex
    created_at: datetime


class AuditIntegrityReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    org_id: uuid.UUID
    period: str  # YYYY-MM
    rows_checked: int
    status: str  # ok | mismatch
    mismatches: Optional[list[dict]] = None