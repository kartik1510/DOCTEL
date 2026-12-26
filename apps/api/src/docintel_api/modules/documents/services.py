"""Documents service — CRUD, state machine, dedup, versioning.

Per Phase 7 §1.5 (documents module public interface) and Sprint 2 brief.

State machine (must mirror DOCUMENT_STATES in models.py):
  pending_upload ──complete──▶ queued ──verify──▶ scanning ──scan──▶ metadata_extracted ──metadata──▶ ready
                                                                                                       │
                                                                                                       ▼
                                                                                                   quarantined (virus+)
                                                                                                       │
                                                                                                       ▼
                                                                                                    failed

Every state transition is validated, persists a `document_status_events` row,
and emits a hash-chained audit event.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any, Iterable, Optional

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.kernel.audit import emit as audit_emit
from docintel_api.kernel.db.tenant import current_tenant_id
from docintel_api.kernel.errors import (
    Conflict,
    InvalidStateTransition,
    NotFound,
    PermissionDenied,
    WorkspaceOwnershipViolation,
    WorkspaceRequired,
)
from docintel_api.kernel.log import get_logger
from docintel_api.modules.documents.models import (
    DOCUMENT_STATES,
    Document,
    DocumentStatusEvent,
    DocumentVersion,
)

logger = get_logger(__name__)


# ----------------------------------------------------------------------
# State machine
# ----------------------------------------------------------------------


# Allowed forward transitions (from -> {to, ...}).
# `*` allows transitioning to failed/quarantined from any non-terminal state.
_LEGAL_TRANSITIONS: dict[str, frozenset[str]] = {
    "pending_upload": frozenset({"queued", "failed"}),
    "queued": frozenset({"scanning", "failed"}),
    "scanning": frozenset({"metadata_extracted", "failed", "quarantined"}),
    "metadata_extracted": frozenset({"ready", "failed"}),
    "ready": frozenset({"failed"}),  # only re-open via failed for retry
    "failed": frozenset({"queued"}),  # allow retry
    "quarantined": frozenset(),  # terminal
}

_TERMINAL_STATES = frozenset({"quarantined"})


class StatusMachine:
    """Validates and applies document status transitions.

    The class is stateless; all persistence happens via the supplied session.
    """

    @staticmethod
    def can_transition(from_status: str, to_status: str) -> bool:
        if from_status not in DOCUMENT_STATES:
            return False
        if to_status not in DOCUMENT_STATES:
            return False
        return to_status in _LEGAL_TRANSITIONS.get(from_status, frozenset())

    @staticmethod
    def assert_can_transition(from_status: str, to_status: str) -> None:
        if not StatusMachine.can_transition(from_status, to_status):
            raise InvalidStateTransition(
                f"Illegal document status transition: {from_status!r} → {to_status!r} "
                f"(from={from_status}; to={to_status})"
            )

    @staticmethod
    def is_terminal(status: str) -> bool:
        return status in _TERMINAL_STATES


# ----------------------------------------------------------------------
# Deduper
# ----------------------------------------------------------------------


class Deduper:
    """Checksum-based dedup helper.

    Per Phase 7 §2.3 (workflow §2.1 step 8): if a checksum already exists
    for this org, we re-use the existing document and create a new version.
    """

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def find_by_checksum(
        self, *, org_id: uuid.UUID, sha256: bytes
    ) -> Optional[Document]:
        """Return the active document matching this sha256, or None.

        "Active" = not soft-deleted. The partial unique index
        `uq_documents_org_checksum_active` enforces this invariant at the
        DB level.
        """
        stmt = (
            select(Document)
            .where(
                Document.org_id == org_id,
                Document.checksum_sha256 == sha256,
                Document.deleted_at.is_(None),
            )
            .limit(1)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()


# ----------------------------------------------------------------------
# DocumentService
# ----------------------------------------------------------------------


class DocumentService:
    """Public document lifecycle service.

    Per Phase 7 §1.5:
    - register / get / list / update_metadata / soft_delete / hard_delete
    - list_versions / get_version / get_status
    - update_status (used by workers)
    """

    def __init__(
        self,
        session: AsyncSession,
        *,
        actor_id: Optional[uuid.UUID] = None,
        org_id: Optional[uuid.UUID] = None,
    ) -> None:
        """
        Args:
            org_id: Tenant scope. When set, ``get`` and ``list`` are hard-scoped
                to this organization so a caller can never read another tenant's
                documents. **Every request-serving caller must pass this**
                (``principal.org_id``). It is left optional only for trusted
                background workers, which act on a single document id supplied
                by an already-authorized task payload and legitimately run
                without a principal.
        """
        self.session = session
        self.actor_id = actor_id
        self.org_id = org_id

    # ------------------------------------------------------------------
    # create / register
    # ------------------------------------------------------------------

    async def register(
        self,
        *,
        source_type: str = "local",
        source_id: Optional[uuid.UUID] = None,
        external_id: Optional[str] = None,
        external_url: Optional[str] = None,
        title: Optional[str] = None,
        filename: Optional[str] = None,
        mime_type: Optional[str] = None,
        language: Optional[str] = None,
        workspace_id: Optional[uuid.UUID] = None,
        folder_id: Optional[uuid.UUID] = None,
        size_bytes: Optional[int] = None,
        checksum_sha256: Optional[bytes] = None,
        status: str = "pending_upload",
        metadata: Optional[dict[str, Any]] = None,
        # `allow_default_workspace_fallback` is True for the public upload
        # presign path (legacy clients that did not pass `workspace_id`),
        # but False for every internal call site so we never silently
        # rewrite a missing workspace into the Default. The repair
        # migration and the Drive connector set this explicitly when they
        # want a fallback.
        allow_default_workspace_fallback: bool = False,
    ) -> Document:
        """Register a new document. Returns the persisted row.

        If `checksum_sha256` collides with an active document in this org,
        raises `Conflict` (caller can decide to bump version instead).

        **Tenant-integrity invariants enforced here:**
        1. `workspace_id` is required (raises ``WorkspaceRequired``).
        2. The supplied `workspace_id` must belong to the active org
           (raises ``WorkspaceOwnershipViolation``). This guards the
           ``documents.workspace.org_id == documents.org_id`` invariant
           that the FK alone cannot express.
        3. If ``allow_default_workspace_fallback=True`` and the caller
           supplied ``workspace_id=None``, the org's `Default` workspace
           is resolved (and created if missing).
        """
        org_id = current_tenant_id()
        if org_id is None:
            raise PermissionDenied("register requires a tenant context")

        # Resolve workspace_id: required unless caller opts into the
        # org-Default fallback (used by the upload presign path).
        resolved_workspace_id = workspace_id
        if resolved_workspace_id is None:
            if not allow_default_workspace_fallback:
                raise WorkspaceRequired(
                    "workspace_id is required when registering a document",
                )
            resolved_workspace_id = await self._resolve_org_default_workspace(
                org_id=org_id
            )

        # Validate org ownership. Doing this BEFORE the INSERT means we
        # raise a clean 422 instead of a confusing FK violation. The DB
        # trigger (migration 0020) backstops this check at the storage
        # layer.
        await self._assert_workspace_in_org(
            workspace_id=resolved_workspace_id, org_id=org_id
        )

        doc = Document(
            id=uuid.uuid7(),
            org_id=org_id,
            workspace_id=resolved_workspace_id,
            folder_id=folder_id,
            source_type=source_type,
            source_id=source_id,
            external_id=external_id,
            external_url=external_url,
            title=title,
            filename=filename,
            mime_type=mime_type,
            language=language,
            checksum_sha256=checksum_sha256,
            size_bytes=size_bytes,
            status=status,
            document_metadata=metadata or {},
            created_by=self.actor_id,
            updated_by=self.actor_id,
        )
        self.session.add(doc)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            raise Conflict(
                "Document with this checksum already exists in this org "
                "(checksum_sha256)"
            ) from exc

        # Record the genesis status event.
        await self._record_status_event(
            document_id=doc.id,
            from_status=None,
            to_status=status,
            reason="registered",
        )

        await audit_emit(
            action="document.create",
            actor_id=self.actor_id,
            actor_type="user" if self.actor_id else "system",
            resource_type="document",
            resource_id=doc.id,
            detail={
                "source_type": source_type,
                "mime_type": mime_type,
                "size_bytes": size_bytes,
                "status": status,
            },
        )

        return doc

    # ------------------------------------------------------------------
    # read
    # ------------------------------------------------------------------

    async def get(self, document_id: uuid.UUID, *, include_deleted: bool = False) -> Document:
        doc = await self.session.get(Document, document_id)
        if doc is None:
            raise NotFound(f"Document {document_id} not found")
        # Tenant isolation: a document belonging to another org must be
        # indistinguishable from one that does not exist, otherwise the
        # 403-vs-404 difference leaks which ids are real.
        if self.org_id is not None and doc.org_id != self.org_id:
            raise NotFound(f"Document {document_id} not found")
        if doc.deleted_at is not None and not include_deleted:
            raise NotFound(f"Document {document_id} is deleted")
        return doc

    async def list(
        self,
        *,
        workspace_id: Optional[uuid.UUID] = None,
        folder_id: Optional[uuid.UUID] = None,
        source_type: Optional[str] = None,
        status: Optional[str] = None,
        q: Optional[str] = None,
        cursor: Optional[uuid.UUID] = None,
        limit: int = 50,
        include_deleted: bool = False,
    ) -> tuple[list[Document], Optional[str]]:
        """List documents with cursor pagination.

        Returns (items, next_cursor). `next_cursor` is the id of the last row
        (caller passes it as `?cursor=` to fetch the next page).
        """
        stmt = select(Document)
        if self.org_id is not None:
            stmt = stmt.where(Document.org_id == self.org_id)
        if workspace_id is not None:
            stmt = stmt.where(Document.workspace_id == workspace_id)
        if folder_id is not None:
            stmt = stmt.where(Document.folder_id == folder_id)
        if source_type is not None:
            stmt = stmt.where(Document.source_type == source_type)
        if status is not None:
            stmt = stmt.where(Document.status == status)
        if not include_deleted:
            stmt = stmt.where(Document.deleted_at.is_(None))
        if q:
            # Simple ILIKE on title + filename for Sprint 2 (full-text in Sprint 3).
            like = f"%{q}%"
            stmt = stmt.where(
                (Document.title.ilike(like)) | (Document.filename.ilike(like))
            )
        if cursor is not None:
            stmt = stmt.where(Document.id < cursor)
        stmt = stmt.order_by(Document.created_at.desc(), Document.id.desc()).limit(limit)
        result = await self.session.execute(stmt)
        items = list(result.scalars().all())
        next_cursor = str(items[-1].id) if len(items) == limit else None
        return items, next_cursor

    # ------------------------------------------------------------------
    # update
    # ------------------------------------------------------------------

    async def update(
        self,
        document_id: uuid.UUID,
        *,
        title: Optional[str] = None,
        workspace_id: Optional[uuid.UUID] = None,
        folder_id: Optional[uuid.UUID] = None,
        metadata: Optional[dict[str, Any]] = None,
    ) -> Document:
        """PATCH /v1/documents/{id} behaviour.

        If `workspace_id` is supplied (i.e. not None), validates that it
        belongs to the active org. This defends the
        ``documents.workspace.org_id == documents.org_id`` invariant —
        a previous version of this method silently accepted any UUID,
        which allowed callers to move documents into another tenant's
        workspace.
        """
        doc = await self.get(document_id)
        org_id = current_tenant_id()
        if org_id is None:
            raise PermissionDenied("update requires a tenant context")

        values: dict[str, Any] = {"updated_by": self.actor_id}
        if title is not None:
            values["title"] = title
        if workspace_id is not None:
            await self._assert_workspace_in_org(
                workspace_id=workspace_id, org_id=org_id
            )
            values["workspace_id"] = workspace_id
        if folder_id is not None:
            values["folder_id"] = folder_id
        if metadata is not None:
            # The SQLAlchemy ORM attribute is ``document_metadata`` while the
            # JSON column is exposed to API consumers as ``metadata`` (see
            # ``schemas.py``). Earlier code wrote ``values["metadata"]``
            # which raised ``InvalidRequestError: Unconsumed column names``
            # and surfaced as a 500. Map to the actual attribute name.
            values["document_metadata"] = metadata
        if len(values) > 1:  # i.e. there's something beyond updated_by
            await self.session.execute(
                update(Document).where(Document.id == document_id).values(**values)
            )
            # Flush + refresh so the post-update ``updated_at``
            # server-default is loaded into the in-memory row while the
            # Session is still bound. Without the explicit refresh,
            # Pydantic's lazy attribute lookup on the response
            # ``DocumentOut`` raises ``MissingGreenlet`` because the
            # implicit I/O runs after the session has been returned.
            await self.session.flush()
            doc = await self.session.get(Document, document_id)
            if doc is not None:
                await self.session.refresh(doc)
        await audit_emit(
            action="document.update",
            actor_id=self.actor_id,
            actor_type="user" if self.actor_id else "system",
            resource_type="document",
            resource_id=document_id,
            detail={"fields": [k for k in values.keys() if k != "updated_by"]},
            session=self.session,
        )
        return await self.get(document_id)

    async def update_metadata(
        self,
        document_id: uuid.UUID,
        patch: dict[str, Any],
    ) -> Document:
        """Merge a JSON patch into documents.metadata."""
        doc = await self.get(document_id)
        merged = dict(doc.document_metadata or {})
        merged.update(patch)
        await self.session.execute(
            update(Document)
            .where(Document.id == document_id)
            .values(document_metadata=merged, updated_by=self.actor_id)
        )
        await audit_emit(
            action="document.update_metadata",
            actor_id=self.actor_id,
            actor_type="user" if self.actor_id else "system",
            resource_type="document",
            resource_id=document_id,
            detail={"keys": list(patch.keys())},
        )
        return await self.get(document_id)

    # ------------------------------------------------------------------
    # delete / restore
    # ------------------------------------------------------------------

    async def soft_delete(self, document_id: uuid.UUID) -> None:
        doc = await self.get(document_id, include_deleted=True)
        if doc.deleted_at is not None:
            return  # idempotent
        if doc.status in _TERMINAL_STATES:
            # Allow soft-delete even from terminal states; caller wanted it gone.
            pass
        now = datetime.now(UTC)
        await self.session.execute(
            update(Document)
            .where(Document.id == document_id)
            .values(deleted_at=now, updated_by=self.actor_id)
        )
        await audit_emit(
            action="document.soft_delete",
            actor_id=self.actor_id,
            actor_type="user" if self.actor_id else "system",
            resource_type="document",
            resource_id=document_id,
        )

    async def restore(self, document_id: uuid.UUID) -> Document:
        doc = await self.get(document_id, include_deleted=True)
        if doc.deleted_at is None:
            return doc  # idempotent
        if doc.status == "quarantined":
            raise Conflict(
                "Cannot restore a quarantined document (status=quarantined)"
            )
        await self.session.execute(
            update(Document)
            .where(Document.id == document_id)
            .values(deleted_at=None, updated_by=self.actor_id)
        )
        await audit_emit(
            action="document.restore",
            actor_id=self.actor_id,
            actor_type="user" if self.actor_id else "system",
            resource_type="document",
            resource_id=document_id,
        )
        return await self.get(document_id)

    # ------------------------------------------------------------------
    # status transitions
    # ------------------------------------------------------------------

    async def update_status(
        self,
        document_id: uuid.UUID,
        new_status: str,
        *,
        reason: Optional[str] = None,
        actor_id: Optional[uuid.UUID] = None,
        actor_type: str = "system",
    ) -> Document:
        """Atomically transition the document's status.

        Validates the transition, persists the new status, records a
        `document_status_events` row, and emits an audit event.

        The active TenantContext is required (otherwise the documents row is
        not visible due to RLS).
        """
        if new_status not in DOCUMENT_STATES:
            raise InvalidStateTransition(
                f"Unknown status: {new_status!r} (to={new_status})"
            )
        doc = await self.session.get(Document, document_id)
        if doc is None:
            raise NotFound(f"Document {document_id} not found")
        StatusMachine.assert_can_transition(doc.status, new_status)
        previous = doc.status

        values: dict[str, Any] = {"status": new_status}
        if new_status == "failed":
            values["error_reason"] = reason
        await self.session.execute(
            update(Document).where(Document.id == document_id).values(**values)
        )

        await self._record_status_event(
            document_id=document_id,
            from_status=previous,
            to_status=new_status,
            reason=reason,
            actor_id=actor_id or self.actor_id,
            actor_type=actor_type,
        )
        await audit_emit(
            action="document.status_change",
            actor_id=actor_id or self.actor_id,
            actor_type=actor_type,
            resource_type="document",
            resource_id=document_id,
            detail={"from": previous, "to": new_status, "reason": reason},
        )

        # Re-fetch to pick up the new status.
        return await self.session.get(Document, document_id)  # type: ignore[return-value]

    async def _record_status_event(
        self,
        *,
        document_id: uuid.UUID,
        from_status: Optional[str],
        to_status: str,
        reason: Optional[str] = None,
        actor_id: Optional[uuid.UUID] = None,
        actor_type: str = "system",
    ) -> DocumentStatusEvent:
        event = DocumentStatusEvent(
            id=uuid.uuid7(),
            org_id=current_tenant_id(),
            document_id=document_id,
            from_status=from_status,
            to_status=to_status,
            reason=reason,
            actor_id=actor_id,
            actor_type=actor_type,
        )
        self.session.add(event)
        await self.session.flush()
        return event

    # ------------------------------------------------------------------
    # versions
    # ------------------------------------------------------------------

    async def list_versions(self, document_id: uuid.UUID) -> list[DocumentVersion]:
        # Verify the parent document belongs to the active tenant before
        # returning its versions. Without this any authenticated user can
        # pass a document_id from another org and receive its version list
        # (including org_id, object_key, size, timestamps).
        org_id = current_tenant_id()
        if org_id is None:
            raise PermissionDenied("list_versions requires a tenant context")
        doc = await self.session.get(Document, document_id)
        if doc is None or doc.org_id != org_id:
            # Return an empty list rather than a 404 so the UI keeps working
            # for documents that the caller can no longer see.
            return []
        stmt = (
            select(DocumentVersion)
            .where(DocumentVersion.document_id == document_id)
            .order_by(DocumentVersion.version.desc())
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def get_version(self, version_id: uuid.UUID) -> DocumentVersion:
        org_id = current_tenant_id()
        if org_id is None:
            raise PermissionDenied("get_version requires a tenant context")
        v = await self.session.get(DocumentVersion, version_id)
        if v is None:
            raise NotFound(f"Document version {version_id} not found")
        # Walk the parent document to enforce tenant isolation.
        doc = await self.session.get(Document, v.document_id)
        if doc is None or doc.org_id != org_id:
            raise NotFound(f"Document version {version_id} not found")
        return v

    async def next_version_number(self, document_id: uuid.UUID) -> int:
        """Return the next monotonic version number for this document."""
        stmt = (
            select(DocumentVersion.version)
            .where(DocumentVersion.document_id == document_id)
            .order_by(DocumentVersion.version.desc())
            .limit(1)
        )
        result = await self.session.execute(stmt)
        top = result.scalar_one_or_none()
        return (top or 0) + 1

    async def create_version(
        self,
        *,
        document_id: uuid.UUID,
        object_key: str,
        mime_type: Optional[str],
        size_bytes: Optional[int],
        checksum_sha256: Optional[bytes],
        parser: Optional[str] = None,
        parser_version: Optional[str] = None,
    ) -> DocumentVersion:
        """Append a new version row + flip `documents.current_version_id`."""
        next_n = await self.next_version_number(document_id)
        version = DocumentVersion(
            id=uuid.uuid7(),
            org_id=current_tenant_id(),
            document_id=document_id,
            version=next_n,
            object_key=object_key,
            mime_type=mime_type,
            size_bytes=size_bytes,
            checksum_sha256=checksum_sha256,
            parser=parser,
            parser_version=parser_version,
            created_by=self.actor_id,
        )
        self.session.add(version)
        await self.session.flush()

        # Promote to current_version_id.
        await self.session.execute(
            update(Document)
            .where(Document.id == document_id)
            .values(
                current_version_id=version.id,
                size_bytes=size_bytes if size_bytes is not None else Document.size_bytes,
                mime_type=mime_type if mime_type is not None else Document.mime_type,
                checksum_sha256=(
                    checksum_sha256 if checksum_sha256 is not None else Document.checksum_sha256
                ),
                updated_by=self.actor_id,
            )
        )
        await audit_emit(
            action="document.version.create",
            actor_id=self.actor_id,
            actor_type="user" if self.actor_id else "system",
            resource_type="document_version",
            resource_id=version.id,
            detail={"document_id": str(document_id), "version": next_n},
        )
        return version

    # ------------------------------------------------------------------
    # status read
    # ------------------------------------------------------------------

    async def get_status(self, document_id: uuid.UUID) -> tuple[Document, list[DocumentStatusEvent]]:
        doc = await self.get(document_id, include_deleted=True)
        stmt = (
            select(DocumentStatusEvent)
            .where(DocumentStatusEvent.document_id == document_id)
            .order_by(DocumentStatusEvent.created_at.asc(), DocumentStatusEvent.id.asc())
        )
        result = await self.session.execute(stmt)
        return doc, list(result.scalars().all())

    # ------------------------------------------------------------------
    # hard-delete (verified cascade; enqueues worker in Sprint 11+)
    # ------------------------------------------------------------------

    async def hard_delete(
        self,
        document_id: uuid.UUID,
        *,
        confirm_token: str,
    ) -> uuid.UUID:
        """Initiate a verified hard-delete.

        Sprint 2: only marks the row hard-deleted (cascades via FK); Sprint 11+
        replaces this with a Celery canvas that also tears down S3 objects
        and search caches.
        """
        if confirm_token != "CONFIRM-DELETE":
            raise PermissionDenied("Invalid confirm_token; expected 'CONFIRM-DELETE'")
        doc = await self.get(document_id, include_deleted=True)
        # Soft-delete first to remove from listings.
        if doc.deleted_at is None:
            await self.soft_delete(document_id)
        handle = uuid.uuid7()
        await audit_emit(
            action="document.hard_delete_requested",
            actor_id=self.actor_id,
            actor_type="user" if self.actor_id else "system",
            resource_type="document",
            resource_id=document_id,
            detail={"task_handle": str(handle)},
        )
        logger.warning("document_hard_delete_requested", document_id=str(document_id))
        return handle

    # ------------------------------------------------------------------
    # Tenant-integrity helpers
    # ------------------------------------------------------------------

    async def _assert_workspace_in_org(
        self,
        *,
        workspace_id: uuid.UUID,
        org_id: uuid.UUID,
    ) -> None:
        """Raise ``WorkspaceOwnershipViolation`` if the workspace isn't in org.

        Used by ``register`` and ``update`` to defend the
        ``documents.workspace.org_id == documents.org_id`` invariant at
        the application layer. The DB-level trigger installed by
        migration 0020 backstops this check.
        """
        from docintel_api.modules.orgs.services import OrganizationService

        org_svc = OrganizationService(self.session, actor_id=self.actor_id)
        try:
            await org_svc.assert_workspace_belongs_to_org(
                workspace_id=workspace_id, org_id=org_id
            )
        except NotFound as exc:
            # Don't leak whether the workspace exists in another org.
            raise WorkspaceOwnershipViolation(
                f"Workspace {workspace_id} does not belong to org {org_id} "
                f"(workspace_id={workspace_id})"
            ) from exc

    async def _resolve_org_default_workspace(self, *, org_id: uuid.UUID) -> uuid.UUID:
        """Return the org's Default workspace id, creating one if missing.

        Used as a fallback when callers opt into the
        ``allow_default_workspace_fallback=True`` mode (the public upload
        presign route). Internal call sites must pass ``workspace_id``
        explicitly so a missing value surfaces as ``WorkspaceRequired``.
        """
        from docintel_api.modules.orgs.services import OrganizationService

        org_svc = OrganizationService(self.session, actor_id=self.actor_id)
        ws = await org_svc.ensure_default_workspace(
            org_id=org_id, actor_id=self.actor_id
        )
        return ws.id


__all__ = [
    "Deduper",
    "DocumentService",
    "StatusMachine",
]