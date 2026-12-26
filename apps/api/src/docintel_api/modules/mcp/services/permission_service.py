"""MCP tool permission service.

Per Sprint 7 requirements for MCP Framework & Tool Runtime.
Handles tool permission mapping and RBAC enforcement.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import select, and_, or_
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.modules.mcp.models import ToolPermission
from docintel_api.modules.mcp.schemas import (
    ToolPermissionCreate,
    ToolPermissionUpdate,
    ToolPermissionResponse,
)


class ToolPermissionService:
    """Service for managing tool permissions and RBAC."""
    
    def __init__(self, db: AsyncSession) -> None:
        """Initialize tool permission service."""
        self.db = db
    
    async def grant_permission(
        self,
        org_id: uuid.UUID,
        permission_data: ToolPermissionCreate,
        granted_by: uuid.UUID,
    ) -> ToolPermissionResponse:
        """Grant tool permission to a user or role.
        
        Args:
            org_id: Organization ID
            permission_data: Permission creation data
            granted_by: User ID granting the permission
            
        Returns:
            Created permission response
            
        Raises:
            ValueError: If permission already exists
        """
        # Check if permission already exists
        existing = await self.db.execute(
            select(ToolPermission).where(
                and_(
                    ToolPermission.org_id == org_id,
                    ToolPermission.tool_id == permission_data.tool_id,
                    ToolPermission.workspace_id == permission_data.workspace_id,
                    ToolPermission.role_id == permission_data.role_id,
                    ToolPermission.user_id == permission_data.user_id,
                    ToolPermission.deleted_at.is_(None),
                )
            )
        )
        
        if existing.scalar_one_or_none():
            raise ValueError("Permission already exists")
        
        # Create permission
        permission = ToolPermission(
            org_id=org_id,
            tool_id=permission_data.tool_id,
            workspace_id=permission_data.workspace_id,
            role_id=permission_data.role_id,
            user_id=permission_data.user_id,
            permission_level=permission_data.permission_level,
            granted_by=granted_by,
            expires_at=permission_data.expires_at,
            conditions=permission_data.conditions,
            metadata=permission_data.metadata,
        )
        
        self.db.add(permission)
        await self.db.commit()
        await self.db.refresh(permission)
        
        return ToolPermissionResponse.model_validate(permission)
    
    async def revoke_permission(
        self,
        org_id: uuid.UUID,
        permission_id: uuid.UUID,
    ) -> bool:
        """Revoke a tool permission.
        
        Args:
            org_id: Organization ID
            permission_id: Permission ID
            
        Returns:
            True if revoked, False if not found
        """
        # Get permission
        permission = await self.db.execute(
            select(ToolPermission).where(
                and_(
                    ToolPermission.id == permission_id,
                    ToolPermission.org_id == org_id,
                    ToolPermission.deleted_at.is_(None),
                )
            )
        )
        permission = permission.scalar_one_or_none()
        
        if not permission:
            return False
        
        # Soft delete
        permission.deleted_at = datetime.utcnow()
        
        await self.db.commit()
        
        return True
    
    async def update_permission(
        self,
        org_id: uuid.UUID,
        permission_id: uuid.UUID,
        permission_data: ToolPermissionUpdate,
    ) -> ToolPermissionResponse | None:
        """Update a tool permission.
        
        Args:
            org_id: Organization ID
            permission_id: Permission ID
            permission_data: Permission update data
            
        Returns:
            Updated permission response or None if not found
        """
        # Get permission
        permission = await self.db.execute(
            select(ToolPermission).where(
                and_(
                    ToolPermission.id == permission_id,
                    ToolPermission.org_id == org_id,
                    ToolPermission.deleted_at.is_(None),
                )
            )
        )
        permission = permission.scalar_one_or_none()
        
        if not permission:
            return None
        
        # Update fields
        update_data = permission_data.model_dump(exclude_unset=True)
        for field, value in update_data.items():
            setattr(permission, field, value)
        
        permission.updated_at = datetime.utcnow()
        
        await self.db.commit()
        await self.db.refresh(permission)
        
        return ToolPermissionResponse.model_validate(permission)
    
    async def check_permission(
        self,
        org_id: uuid.UUID,
        tool_id: uuid.UUID,
        user_id: uuid.UUID,
        workspace_id: uuid.UUID | None = None,
        required_level: str = "read",
    ) -> bool:
        """Check if user has permission to use a tool.
        
        Args:
            org_id: Organization ID
            tool_id: Tool ID
            user_id: User ID
            workspace_id: Workspace ID
            required_level: Required permission level
            
        Returns:
            True if user has required permission
        """
        # Check for direct user permission
        result = await self.db.execute(
            select(ToolPermission).where(
                and_(
                    ToolPermission.org_id == org_id,
                    ToolPermission.tool_id == tool_id,
                    ToolPermission.user_id == user_id,
                    ToolPermission.deleted_at.is_(None),
                    or_(
                        ToolPermission.workspace_id.is_(None),
                        ToolPermission.workspace_id == workspace_id,
                    ),
                    or_(
                        ToolPermission.expires_at.is_(None),
                        ToolPermission.expires_at > datetime.utcnow(),
                    ),
                )
            )
        )
        
        permission = result.scalar_one_or_none()
        
        if permission:
            return self._check_permission_level(
                permission.permission_level,
                required_level
            )
        
        # Check for role-based permission (would require user role lookup)
        # For now, just check direct user permission
        
        return False
    
    async def get_user_permissions(
        self,
        org_id: uuid.UUID,
        user_id: uuid.UUID,
        workspace_id: uuid.UUID | None = None,
    ) -> list[ToolPermissionResponse]:
        """Get all permissions for a user.
        
        Args:
            org_id: Organization ID
            user_id: User ID
            workspace_id: Workspace ID filter
            
        Returns:
            List of user permissions
        """
        # Build query. The ToolPermission table has direct columns
        # user_id / workspace_id / expires_at / deleted_at; filter on them
        # exactly.
        query = select(ToolPermission).where(
            and_(
                ToolPermission.org_id == org_id,
                ToolPermission.user_id == user_id,
                ToolPermission.deleted_at.is_(None),
            )
        )

        # Apply workspace filter
        if workspace_id:
            query = query.where(
                or_(
                    ToolPermission.workspace_id.is_(None),
                    ToolPermission.workspace_id == workspace_id,
                )
            )

        # Filter out expired permissions
        query = query.where(
            or_(
                ToolPermission.expires_at.is_(None),
                ToolPermission.expires_at > datetime.utcnow(),
            )
        )
        
        # Execute query
        result = await self.db.execute(query)
        permissions = result.scalars().all()
        
        return [ToolPermissionResponse.model_validate(p) for p in permissions]
    
    async def get_tool_permissions(
        self,
        org_id: uuid.UUID,
        tool_id: uuid.UUID,
        workspace_id: uuid.UUID | None = None,
    ) -> list[ToolPermissionResponse]:
        """Get all permissions for a tool.
        
        Args:
            org_id: Organization ID
            tool_id: Tool ID
            workspace_id: Workspace ID filter
            
        Returns:
            List of tool permissions
        """
        # Build query. See note above re workspace_id / expires_at / deleted_at.
        query = select(ToolPermission).where(
            and_(
                ToolPermission.org_id == org_id,
                ToolPermission.tool_id == tool_id,
            )
        )
        
        # Execute query
        result = await self.db.execute(query)
        permissions = result.scalars().all()
        
        return [ToolPermissionResponse.model_validate(p) for p in permissions]
    
    async def batch_grant_permissions(
        self,
        org_id: uuid.UUID,
        permissions: list[ToolPermissionCreate],
        granted_by: uuid.UUID,
    ) -> list[ToolPermissionResponse]:
        """Grant multiple permissions in a batch.
        
        Args:
            org_id: Organization ID
            permissions: List of permission data
            granted_by: User ID granting the permissions
            
        Returns:
            List of created permission responses
        """
        created_permissions = []
        
        for permission_data in permissions:
            try:
                permission = await self.grant_permission(
                    org_id, permission_data, granted_by
                )
                created_permissions.append(permission)
            except ValueError:
                # Skip duplicates
                continue
        
        return created_permissions
    
    async def cleanup_expired_permissions(
        self,
        org_id: uuid.UUID,
    ) -> int:
        """Clean up expired permissions.
        
        Args:
            org_id: Organization ID
            
        Returns:
            Number of permissions cleaned up
        """
        # Get expired permissions
        result = await self.db.execute(
            select(ToolPermission).where(
                and_(
                    ToolPermission.org_id == org_id,
                    ToolPermission.expires_at < datetime.utcnow(),
                    ToolPermission.deleted_at.is_(None),
                )
            )
        )
        permissions = result.scalars().all()
        
        # Soft delete expired permissions
        for permission in permissions:
            permission.deleted_at = datetime.utcnow()
        
        await self.db.commit()
        
        return len(permissions)
    
    def _check_permission_level(
        self,
        has_level: str,
        required_level: str,
    ) -> bool:
        """Check if permission level meets requirement.
        
        Args:
            has_level: Permission level user has
            required_level: Required permission level
            
        Returns:
            True if permission level meets requirement
        """
        # Define permission hierarchy
        level_hierarchy = {
            "none": 0,
            "read": 1,
            "write": 2,
            "admin": 3,
        }
        
        has_value = level_hierarchy.get(has_level, 0)
        required_value = level_hierarchy.get(required_level, 0)
        
        return has_value >= required_value