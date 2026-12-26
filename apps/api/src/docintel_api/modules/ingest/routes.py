"""Ingest routes — /v1/uploads/* (Phase 7 §1.6 + §2.3).

Endpoints implemented (Sprint 2):
- POST /v1/uploads/presign
- POST /v1/uploads/{document_id}/complete

The other ingest surfaces (workers, retry, cancel) are public services
exposed to other modules but not HTTP endpoints per the approved API
contract.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, status

from docintel_api.kernel.auth import resolve_session_principal
from docintel_api.kernel.db.session import session_scope
from docintel_api.kernel.errors import PermissionDenied
from docintel_api.kernel.log import get_logger
from docintel_api.modules.ingest.schemas import (
    UploadCompleteRequest,
    UploadCompleteResponse,
    UploadPresignRequest,
    UploadPresignResponse,
)
from docintel_api.modules.ingest.services import UploadCoordinator
from docintel_api.modules.ingest.validators import DEFAULT_MAX_BYTES
from docintel_api.shared.schemas.auth import SessionPrincipal

logger = get_logger(__name__)

router = APIRouter(prefix="/v1/uploads", tags=["ingest"])


# ----------------------------------------------------------------------
# Auth helpers — delegates to the shared resolver that accepts Bearer
# headers OR the HttpOnly ``docintel_at`` cookie set on login.
# ----------------------------------------------------------------------


async def require_session(
    session_principal: Annotated[SessionPrincipal, Depends(resolve_session_principal)],
) -> SessionPrincipal:
    return session_principal


def require_permission(perms: list[str], perm: str) -> None:
    if perm not in perms:
        raise PermissionDenied(f"Missing permission: {perm}")


# ----------------------------------------------------------------------
# Endpoints
# ----------------------------------------------------------------------


@router.post(
    "/presign",
    response_model=UploadPresignResponse,
    status_code=status.HTTP_200_OK,
)
async def presign_upload(
    payload: UploadPresignRequest,
    principal: Annotated[SessionPrincipal, Depends(require_session)],
) -> UploadPresignResponse:
    """Request an upload (Phase 7 §2.3)."""
    perms = list(principal.permissions)
    require_permission(perms, "document.create")

    async with session_scope() as session:
        coord = UploadCoordinator(session, actor_id=principal.user_id)
        result = await coord.start_local_upload(
            filename=payload.filename,
            size_bytes=payload.size_bytes,
            mime_type=payload.mime_type,
            workspace_id=payload.workspace_id,
            folder_id=payload.folder_id,
            checksum_sha256=payload.checksum_sha256,
            idempotency_key=payload.idempotency_key,
            max_bytes=DEFAULT_MAX_BYTES,
        )
        await session.commit()
    return UploadPresignResponse(**result)


@router.post(
    "/{document_id}/complete",
    response_model=UploadCompleteResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def complete_upload(
    document_id: uuid.UUID,
    payload: UploadCompleteRequest,
    principal: Annotated[SessionPrincipal, Depends(require_session)],
) -> UploadCompleteResponse:
    """Confirm an upload (Phase 7 §2.3)."""
    perms = list(principal.permissions)
    require_permission(perms, "document.create")
    async with session_scope() as session:
        coord = UploadCoordinator(session, actor_id=principal.user_id)
        result = await coord.complete_upload(
            document_id=document_id,
            upload_id=payload.upload_id,
            s3_etag=payload.s3_etag,
            sha256=payload.sha256,
            idempotency_key=payload.idempotency_key,
        )
        await session.commit()
    return UploadCompleteResponse(**result)