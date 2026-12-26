"""Permission-aware retrieval for multi-tenant security.

Sprint 5: Enforce tenant isolation and RBAC in all retrieval operations.
"""

from __future__ import annotations

import uuid
from typing import Any, Optional
from dataclasses import dataclass
from enum import Enum

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.kernel.log import get_logger
from docintel_api.modules.documents.models import Document
from docintel_api.modules.knowledge.models import DocumentChunk


logger = get_logger(__name__)


class PermissionLevel(Enum):
    """Permission levels for document access."""
    
    NONE = "none"  # No access
    METADATA = "metadata"  # Can see metadata only
    PREVIEW = "preview"  # Can see preview (first N chunks)
    FULL = "full"  # Full access to all content


@dataclass
class RetrievalPermissions:
    """Permissions for a retrieval operation."""
    
    org_id: str
    user_id: Optional[str]
    workspace_ids: list[str]
    permission_level: PermissionLevel
    document_filters: dict[str, Any]
    version_filters: dict[str, Any]
    
    def can_access_chunk(self, chunk: DocumentChunk) -> bool:
        """Check if a chunk can be accessed.
        
        Args:
            chunk: Document chunk to check
            
        Returns:
            True if chunk can be accessed, False otherwise
        """
        # Check org_id match (defense in depth)
        if str(chunk.org_id) != self.org_id:
            return False
        
        # Check workspace access
        if self.workspace_ids and chunk.chunk_metadata.get("workspace_id"):
            if chunk.chunk_metadata["workspace_id"] not in self.workspace_ids:
                return False
        
        # Check document-level filters
        if self.document_filters:
            for key, value in self.document_filters.items():
                if chunk.chunk_metadata.get(key) != value:
                    return False
        
        # Check version filters
        if self.version_filters and chunk.version_id:
            for key, value in self.version_filters.items():
                if key == "version_id" and str(chunk.version_id) != value:
                    return False
        
        # Check permission level
        if self.permission_level == PermissionLevel.NONE:
            return False
        elif self.permission_level == PermissionLevel.METADATA:
            # Only metadata access, no content
            return False
        elif self.permission_level == PermissionLevel.PREVIEW:
            # Preview access - check if chunk is within preview limit
            preview_limit = self.document_filters.get("preview_limit", 5)
            if chunk.chunk_order >= preview_limit:
                return False
        
        return True


class PermissionAwareRetrieval:
    """Enforces permissions in all retrieval operations.
    
    Ensures tenant isolation, RBAC compliance, workspace access,
    document visibility, and version selection in all retrieval.
    """
    
    def __init__(
        self,
        session: AsyncSession,
        config: Optional[dict[str, Any]] = None,
    ):
        """Initialize permission-aware retrieval.
        
        Args:
            session: Database session
            config: Configuration options
        """
        self.session = session
        self.config = config or {}
        self.logger = get_logger(__name__)
        
        # Configuration
        self.strict_mode = self.config.get("strict_mode", True)
        self.enable_audit_logging = self.config.get("enable_audit_logging", True)
    
    def build_permission_filters(
        self,
        permissions: RetrievalPermissions,
    ) -> list[Any]:
        """Build SQL filters for permission enforcement.
        
        Args:
            permissions: Retrieval permissions
            
        Returns:
            List of SQLAlchemy filter expressions
        """
        filters = []
        
        # Always enforce org_id (tenant isolation)
        filters.append(DocumentChunk.org_id == permissions.org_id)
        
        # Filter through the canonical document relation. Workspace ownership
        # belongs to ``documents``; chunk metadata is optional and must not be
        # treated as an authorization source.
        if permissions.workspace_ids:
            workspace_ids = [uuid.UUID(str(value)) for value in permissions.workspace_ids]
            filters.append(
                DocumentChunk.document_id.in_(
                    select(Document.id).where(
                        Document.org_id == permissions.org_id,
                        Document.workspace_id.in_(workspace_ids),
                        Document.deleted_at.is_(None),
                    )
                )
            )

        # Apply document-level filters
        if permissions.document_filters:
            for key, value in permissions.document_filters.items():
                if key != "preview_limit":  # Skip preview_limit, it's handled differently
                    filters.append(
                        DocumentChunk.chunk_metadata[key].astext == str(value)
                    )
        
        # Apply version filters
        if permissions.version_filters:
            if "version_id" in permissions.version_filters:
                filters.append(
                    DocumentChunk.version_id == permissions.version_filters["version_id"]
                )
            if "latest_only" in permissions.version_filters:
                if permissions.version_filters["latest_only"]:
                    # Filter for chunks without version_id (latest) or specific version
                    filters.append(
                        or_(
                            DocumentChunk.version_id.is_(None),
                            DocumentChunk.version_id == permissions.version_filters.get("version_id"),
                        )
                    )
        
        # Apply permission level constraints
        if permissions.permission_level == PermissionLevel.PREVIEW:
            preview_limit = permissions.document_filters.get("preview_limit", 5)
            filters.append(DocumentChunk.chunk_order < preview_limit)
        
        return filters
    
    def filter_results_by_permissions(
        self,
        chunks: list[DocumentChunk],
        permissions: RetrievalPermissions,
    ) -> list[DocumentChunk]:
        """Filter retrieval results by permissions.
        
        Args:
            chunks: Retrieved chunks
            permissions: Retrieval permissions
            
        Returns:
            Filtered list of chunks
        """
        filtered_chunks = []
        
        for chunk in chunks:
            if permissions.can_access_chunk(chunk):
                filtered_chunks.append(chunk)
            else:
                self.logger.warning(
                    "access_denied_to_chunk",
                    chunk_id=str(chunk.id),
                    user_id=permissions.user_id,
                    org_id=permissions.org_id,
                    reason="permission_check_failed",
                )
        
        if self.enable_audit_logging and len(chunks) != len(filtered_chunks):
            self.logger.info(
                "permission_filtering_applied",
                total_chunks=len(chunks),
                accessible_chunks=len(filtered_chunks),
                filtered_count=len(chunks) - len(filtered_chunks),
                user_id=permissions.user_id,
                org_id=permissions.org_id,
            )
        
        return filtered_chunks
    
    async def create_permissions(
        self,
        org_id: str,
        user_id: Optional[str] = None,
        workspace_ids: Optional[list[str]] = None,
        permission_level: PermissionLevel = PermissionLevel.FULL,
        document_filters: Optional[dict[str, Any]] = None,
        version_filters: Optional[dict[str, Any]] = None,
    ) -> RetrievalPermissions:
        """Create retrieval permissions object.
        
        Args:
            org_id: Organization ID (required for tenant isolation)
            user_id: User ID for RBAC
            workspace_ids: List of accessible workspace IDs
            permission_level: Permission level for access
            document_filters: Additional document-level filters
            version_filters: Version selection filters
            
        Returns:
            RetrievalPermissions object
        """
        self.logger.info(
            "creating_retrieval_permissions",
            org_id=org_id,
            user_id=user_id,
            permission_level=permission_level.value,
            workspace_count=len(workspace_ids) if workspace_ids else 0,
        )
        
        # Validate required fields
        if not org_id:
            raise ValueError("org_id is required for retrieval permissions")
        
        # Default workspace_ids to empty list (all workspaces in org)
        if workspace_ids is None:
            workspace_ids = []
        
        # Default filters
        if document_filters is None:
            document_filters = {}
        if version_filters is None:
            version_filters = {}
        
        permissions = RetrievalPermissions(
            org_id=org_id,
            user_id=user_id,
            workspace_ids=workspace_ids,
            permission_level=permission_level,
            document_filters=document_filters,
            version_filters=version_filters,
        )
        
        return permissions
    
    def validate_permissions(
        self,
        permissions: RetrievalPermissions,
    ) -> tuple[bool, Optional[str]]:
        """Validate permissions object.
        
        Args:
            permissions: Permissions to validate
            
        Returns:
            Tuple of (is_valid, error_message)
        """
        if not permissions.org_id:
            return False, "org_id is required"
        
        if permissions.permission_level == PermissionLevel.NONE:
            return False, "permission_level cannot be NONE"
        
        return True, None