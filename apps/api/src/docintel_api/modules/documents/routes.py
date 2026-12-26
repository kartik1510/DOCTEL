"""Documents routes — /v1/documents/* (Phase 7 §2.3).

Endpoints implemented (Sprint 2 scope):
- GET    /v1/documents
- GET    /v1/documents/{document_id}
- PATCH  /v1/documents/{document_id}
- DELETE /v1/documents/{document_id}              — soft delete
- POST   /v1/documents/{document_id}/restore
- POST   /v1/documents/{document_id}/versions      — add new version
- GET    /v1/documents/{document_id}/versions
- GET    /v1/documents/{document_id}/versions/{version_id}
- GET    /v1/documents/{document_id}/status

The two upload endpoints (POST /v1/uploads/presign and POST /v1/uploads/{id}/complete)
live in `modules/ingest/routes.py`.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from docintel_api.kernel.auth import resolve_session_principal
from docintel_api.kernel.db.session import session_scope
from docintel_api.kernel.errors import NotFound, PermissionDenied
from docintel_api.kernel.log import get_logger
from docintel_api.kernel.s3.client import get_s3_client
from docintel_api.kernel.settings import get_settings
from docintel_api.modules.documents.schemas import (
    DocumentListResponse,
    DocumentOut,
    DocumentStatusEventOut,
    DocumentStatusOut,
    DocumentUpdate,
    DocumentVersionOut,
    NewVersionRequest,
    NewVersionResponse,
)
from docintel_api.modules.documents.services import DocumentService
from docintel_api.shared.schemas.auth import SessionPrincipal

logger = get_logger(__name__)

router = APIRouter(prefix="/v1/documents", tags=["documents"])


# Hard ceiling for a single upload (2.5 GB). Per-org caps live in tenant settings.
MAX_UPLOAD_BYTES = 2_684_354_560


# ----------------------------------------------------------------------
# Auth helper — delegates to the shared resolver that accepts either a
# Bearer header OR the HttpOnly ``docintel_at`` cookie set on login.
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


@router.get("", response_model=DocumentListResponse)
async def list_documents(
    principal: Annotated[SessionPrincipal, Depends(require_session)],
    workspace_id: Optional[uuid.UUID] = Query(default=None),
    folder_id: Optional[uuid.UUID] = Query(default=None),
    source_type: Optional[str] = Query(default=None),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    q: Optional[str] = Query(default=None),
    cursor: Optional[uuid.UUID] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> DocumentListResponse:
    """List documents (cursor-paginated)."""
    perms = list(principal.permissions)
    require_permission(perms, "document.read")
    async with session_scope() as session:
        svc = DocumentService(session, actor_id=principal.user_id, org_id=principal.org_id)
        items, next_cursor = await svc.list(
            workspace_id=workspace_id,
            folder_id=folder_id,
            source_type=source_type,
            status=status_filter,
            q=q,
            cursor=cursor,
            limit=limit,
        )
        await session.commit()
    return DocumentListResponse(
        items=[DocumentOut.model_validate(d) for d in items],
        next_cursor=next_cursor,
    )


@router.get("/{document_id}", response_model=DocumentOut)
async def get_document(
    document_id: uuid.UUID,
    principal: Annotated[SessionPrincipal, Depends(require_session)],
) -> DocumentOut:
    perms = list(principal.permissions)
    require_permission(perms, "document.read")
    async with session_scope() as session:
        svc = DocumentService(session, actor_id=principal.user_id, org_id=principal.org_id)
        doc = await svc.get(document_id)
        output = DocumentOut.model_validate(doc)
        if doc.current_version_id is not None:
            version = await svc.get_version(doc.current_version_id)
            if version.object_key:
                output.download_url = get_s3_client().presign_get(
                    get_settings().s3_bucket_raw,
                    version.object_key,
                )
        await session.commit()
    return output


@router.patch("/{document_id}", response_model=DocumentOut)
async def update_document(
    document_id: uuid.UUID,
    payload: DocumentUpdate,
    principal: Annotated[SessionPrincipal, Depends(require_session)],
) -> DocumentOut:
    perms = list(principal.permissions)
    require_permission(perms, "document.update")
    async with session_scope() as session:
        svc = DocumentService(session, actor_id=principal.user_id, org_id=principal.org_id)
        doc = await svc.update(
            document_id,
            title=payload.title,
            workspace_id=payload.workspace_id,
            folder_id=payload.folder_id,
            metadata=payload.metadata,
        )
        # Validate the response inside the session_scope so the
        # server-default ``updated_at`` column can be lazily loaded
        # while the session is still bound. The service's
        # ``session.refresh`` keeps the instance attached.
        result = DocumentOut.model_validate(doc)
        await session.commit()
    return result


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def soft_delete_document(
    document_id: uuid.UUID,
    principal: Annotated[SessionPrincipal, Depends(require_session)],
) -> Response:
    perms = list(principal.permissions)
    require_permission(perms, "document.delete")
    async with session_scope() as session:
        svc = DocumentService(session, actor_id=principal.user_id, org_id=principal.org_id)
        await svc.soft_delete(document_id)
        await session.commit()
    return Response(status_code=204)


@router.post("/{document_id}/restore", response_model=DocumentOut)
async def restore_document(
    document_id: uuid.UUID,
    principal: Annotated[SessionPrincipal, Depends(require_session)],
) -> DocumentOut:
    perms = list(principal.permissions)
    require_permission(perms, "document.delete")
    async with session_scope() as session:
        svc = DocumentService(session, actor_id=principal.user_id, org_id=principal.org_id)
        doc = await svc.restore(document_id)
        await session.commit()
    return DocumentOut.model_validate(doc)


@router.post(
    "/{document_id}/versions",
    response_model=NewVersionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def add_new_version(
    document_id: uuid.UUID,
    payload: NewVersionRequest,
    principal: Annotated[SessionPrincipal, Depends(require_session)],
) -> NewVersionResponse:
    """Create a new version (replace bytes) — returns a presigned PUT URL.

    Per Phase 7 §2.3 /upload-completion contract; implementation here is the
    Sprint 2 variant: presign + register version. The actual completion
    happens via POST /v1/uploads/{document_id}/complete (see ingest routes).
    """
    perms = list(principal.permissions)
    require_permission(perms, "document.version.create")

    if payload.size_bytes > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"size_bytes exceeds hard cap of {MAX_UPLOAD_BYTES}",
        )

    settings_bucket = "ekos-raw"  # per-env override handled in Sprint 11+

    async with session_scope() as session:
        svc = DocumentService(session, actor_id=principal.user_id, org_id=principal.org_id)
        doc = await svc.get(document_id)

        # Decide object key for the new version.
        next_n = await svc.next_version_number(document_id)
        object_key = (
            f"org/{doc.org_id}/documents/{document_id}/v{next_n}/{payload.filename}"
        )

        # Create the version row (immutable). The actual bytes arrive via
        # the upload/complete cycle; the version carries the object_key.
        sha_bytes: bytes | None = None
        if payload.checksum_sha256:
            try:
                sha_bytes = bytes.fromhex(payload.checksum_sha256)
            except ValueError as exc:
                raise HTTPException(
                    status_code=400, detail="checksum_sha256 must be hex"
                ) from exc
        version = await svc.create_version(
            document_id=document_id,
            object_key=object_key,
            mime_type=payload.mime_type,
            size_bytes=payload.size_bytes,
            checksum_sha256=sha_bytes,
        )
        # Move status back into the pipeline.
        if doc.status in {"failed", "ready"}:
            await svc.update_status(
                document_id, "queued", reason="new_version_uploaded"
            )
        await session.commit()

    # Issue a presigned PUT (outside the transaction so we don't hold the DB
    # while signing). Best-effort — client may re-request.
    try:
        s3 = get_s3_client()
        upload_url = s3.presign_put(settings_bucket, object_key, ttl_seconds=900)
    except Exception as exc:  # noqa: BLE001
        logger.warning("presign_failed_on_new_version", error=str(exc))
        upload_url = ""

    return NewVersionResponse(
        version=DocumentVersionOut.model_validate(version),
        upload_url=upload_url,
        expires_at=datetime.now(timezone.utc) + timedelta(seconds=900),
        object_key=object_key,
    )


@router.get("/{document_id}/versions", response_model=list[DocumentVersionOut])
async def list_versions(
    document_id: uuid.UUID,
    principal: Annotated[SessionPrincipal, Depends(require_session)],
) -> list[DocumentVersionOut]:
    perms = list(principal.permissions)
    require_permission(perms, "document.read")
    async with session_scope() as session:
        svc = DocumentService(session, actor_id=principal.user_id, org_id=principal.org_id)
        versions = await svc.list_versions(document_id)
        await session.commit()
    return [DocumentVersionOut.model_validate(v) for v in versions]


@router.get(
    "/{document_id}/versions/{version_id}",
    response_model=DocumentVersionOut,
)
async def get_version(
    document_id: uuid.UUID,
    version_id: uuid.UUID,
    principal: Annotated[SessionPrincipal, Depends(require_session)],
) -> DocumentVersionOut:
    perms = list(principal.permissions)
    require_permission(perms, "document.read")
    async with session_scope() as session:
        svc = DocumentService(session, actor_id=principal.user_id, org_id=principal.org_id)
        version = await svc.get_version(version_id)
        if version.document_id != document_id:
            raise NotFound(
                f"Version {version_id} does not belong to document {document_id}"
            )
        await session.commit()
    return DocumentVersionOut.model_validate(version)


@router.get("/{document_id}/status", response_model=DocumentStatusOut)
async def get_document_status(
    document_id: uuid.UUID,
    principal: Annotated[SessionPrincipal, Depends(require_session)],
) -> DocumentStatusOut:
    perms = list(principal.permissions)
    require_permission(perms, "document.status.read")
    async with session_scope() as session:
        svc = DocumentService(session, actor_id=principal.user_id, org_id=principal.org_id)
        doc, history = await svc.get_status(document_id)
        await session.commit()

    return DocumentStatusOut(
        document_id=doc.id,
        current_status=doc.status,
        history=[DocumentStatusEventOut.model_validate(e) for e in history],
    )