"""MCP tool registry service.

Per Sprint 7 requirements for MCP Framework & Tool Runtime.
Handles tool registration, management, and lifecycle.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import select, and_, or_
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.modules.mcp.models import Tool, ToolManifest
from docintel_api.modules.mcp.schemas import (
    ToolCreate,
    ToolUpdate,
    ToolResponse,
    ToolListResponse,
    ToolManifestCreate,
    ToolManifestResponse,
)


class ToolRegistryService:
    """Service for managing tool registry and lifecycle."""
    
    def __init__(self, db: AsyncSession) -> None:
        """Initialize tool registry service."""
        self.db = db
    
    async def create_tool(
        self,
        org_id: uuid.UUID,
        tool_data: ToolCreate,
    ) -> ToolResponse:
        """Create a new tool in the registry.
        
        Args:
            org_id: Organization ID
            tool_data: Tool creation data
            
        Returns:
            Created tool response
            
        Raises:
            ValueError: If tool name/version combination already exists
        """
        # Check if tool already exists
        existing = await self.db.execute(
            select(Tool).where(
                and_(
                    Tool.org_id == org_id,
                    Tool.name == tool_data.name,
                    Tool.version == tool_data.version,
                    Tool.deleted_at.is_(None),
                )
            )
        )
        if existing.scalar_one_or_none():
            raise ValueError(f"Tool '{tool_data.name}' version '{tool_data.version}' already exists")
        
        # Create tool
        tool = Tool(
            org_id=org_id,
            name=tool_data.name,
            version=tool_data.version,
            description=tool_data.description,
            category=tool_data.category,
            tool_type=tool_data.tool_type,
            endpoint_url=tool_data.endpoint_url,
            auth_type=tool_data.auth_type,
            timeout_seconds=tool_data.timeout_seconds,
            max_retries=tool_data.max_retries,
            rate_limit_per_minute=tool_data.rate_limit_per_minute,
            enabled=tool_data.enabled,
            requires_approval=tool_data.requires_approval,
            input_schema=tool_data.input_schema,
            output_schema=tool_data.output_schema,
            capabilities=tool_data.capabilities,
            configuration=tool_data.configuration,
            metadata=tool_data.metadata,
        )
        
        self.db.add(tool)
        await self.db.commit()
        await self.db.refresh(tool)
        
        return ToolResponse.model_validate(tool)
    
    async def get_tool(
        self,
        org_id: uuid.UUID,
        tool_id: uuid.UUID,
    ) -> ToolResponse | None:
        """Get a tool by ID.
        
        Args:
            org_id: Organization ID
            tool_id: Tool ID
            
        Returns:
            Tool response or None if not found
        """
        result = await self.db.execute(
            select(Tool).where(
                and_(
                    Tool.id == tool_id,
                    Tool.org_id == org_id,
                    Tool.deleted_at.is_(None),
                )
            )
        )
        tool = result.scalar_one_or_none()
        
        if not tool:
            return None
        
        return ToolResponse.model_validate(tool)
    
    async def get_tool_by_name(
        self,
        org_id: uuid.UUID,
        tool_name: str,
        version: str | None = None,
    ) -> ToolResponse | None:
        """Get a tool by name (and optionally version).
        
        Args:
            org_id: Organization ID
            tool_name: Tool name
            version: Tool version (None = latest)
            
        Returns:
            Tool response or None if not found
        """
        query = select(Tool).where(
            and_(
                Tool.org_id == org_id,
                Tool.name == tool_name,
                Tool.deleted_at.is_(None),
            )
        )
        
        if version:
            query = query.where(Tool.version == version)
        else:
            query = query.order_by(Tool.created_at.desc())
        
        result = await self.db.execute(query.limit(1))
        tool = result.scalar_one_or_none()
        
        if not tool:
            return None
        
        return ToolResponse.model_validate(tool)
    
    async def list_tools(
        self,
        org_id: uuid.UUID,
        category: str | None = None,
        tool_type: str | None = None,
        enabled_only: bool = True,
        page: int = 1,
        page_size: int = 50,
    ) -> ToolListResponse:
        """List tools with filtering and pagination.
        
        Args:
            org_id: Organization ID
            category: Filter by category
            tool_type: Filter by tool type
            enabled_only: Only show enabled tools
            page: Page number
            page_size: Items per page
            
        Returns:
            Paginated tool list
        """
        # Build query
        query = select(Tool).where(
            and_(
                Tool.org_id == org_id,
                Tool.deleted_at.is_(None),
            )
        )
        
        # Apply filters
        if category:
            query = query.where(Tool.category == category)
        if tool_type:
            query = query.where(Tool.tool_type == tool_type)
        if enabled_only:
            query = query.where(Tool.enabled == True)
        
        # Get total count
        count_result = await self.db.execute(select(Tool.id).where(query.whereclause))
        total = len(count_result.all())
        
        # Apply pagination
        offset = (page - 1) * page_size
        query = query.order_by(Tool.created_at.desc()).offset(offset).limit(page_size)
        
        # Execute query
        result = await self.db.execute(query)
        tools = result.scalars().all()
        
        return ToolListResponse(
            tools=[ToolResponse.model_validate(tool) for tool in tools],
            total=total,
            page=page,
            page_size=page_size,
        )
    
    async def update_tool(
        self,
        org_id: uuid.UUID,
        tool_id: uuid.UUID,
        tool_data: ToolUpdate,
    ) -> ToolResponse | None:
        """Update an existing tool.
        
        Args:
            org_id: Organization ID
            tool_id: Tool ID
            tool_data: Tool update data
            
        Returns:
            Updated tool response or None if not found
        """
        # Get tool
        tool = await self.db.execute(
            select(Tool).where(
                and_(
                    Tool.id == tool_id,
                    Tool.org_id == org_id,
                    Tool.deleted_at.is_(None),
                )
            )
        )
        tool = tool.scalar_one_or_none()
        
        if not tool:
            return None
        
        # Update fields
        update_data = tool_data.model_dump(exclude_unset=True)
        for field, value in update_data.items():
            setattr(tool, field, value)
        
        tool.updated_at = datetime.utcnow()
        
        await self.db.commit()
        await self.db.refresh(tool)
        
        return ToolResponse.model_validate(tool)
    
    async def delete_tool(
        self,
        org_id: uuid.UUID,
        tool_id: uuid.UUID,
    ) -> bool:
        """Soft delete a tool.
        
        Args:
            org_id: Organization ID
            tool_id: Tool ID
            
        Returns:
            True if deleted, False if not found
        """
        # Get tool
        tool = await self.db.execute(
            select(Tool).where(
                and_(
                    Tool.id == tool_id,
                    Tool.org_id == org_id,
                    Tool.deleted_at.is_(None),
                )
            )
        )
        tool = tool.scalar_one_or_none()
        
        if not tool:
            return False
        
        # Soft delete
        tool.deleted_at = datetime.utcnow()
        tool.enabled = False
        
        await self.db.commit()
        
        return True
    
    async def enable_tool(
        self,
        org_id: uuid.UUID,
        tool_id: uuid.UUID,
    ) -> ToolResponse | None:
        """Enable a tool.
        
        Args:
            org_id: Organization ID
            tool_id: Tool ID
            
        Returns:
            Updated tool response or None if not found
        """
        tool = await self.db.execute(
            select(Tool).where(
                and_(
                    Tool.id == tool_id,
                    Tool.org_id == org_id,
                    Tool.deleted_at.is_(None),
                )
            )
        )
        tool = tool.scalar_one_or_none()
        
        if not tool:
            return None
        
        tool.enabled = True
        tool.updated_at = datetime.utcnow()
        
        await self.db.commit()
        await self.db.refresh(tool)
        
        return ToolResponse.model_validate(tool)
    
    async def disable_tool(
        self,
        org_id: uuid.UUID,
        tool_id: uuid.UUID,
    ) -> ToolResponse | None:
        """Disable a tool.
        
        Args:
            org_id: Organization ID
            tool_id: Tool ID
            
        Returns:
            Updated tool response or None if not found
        """
        tool = await self.db.execute(
            select(Tool).where(
                and_(
                    Tool.id == tool_id,
                    Tool.org_id == org_id,
                    Tool.deleted_at.is_(None),
                )
            )
        )
        tool = tool.scalar_one_or_none()
        
        if not tool:
            return None
        
        tool.enabled = False
        tool.updated_at = datetime.utcnow()
        
        await self.db.commit()
        await self.db.refresh(tool)
        
        return ToolResponse.model_validate(tool)


class ToolManifestService:
    """Service for managing tool manifests."""
    
    def __init__(self, db: AsyncSession) -> None:
        """Initialize tool manifest service."""
        self.db = db
    
    async def create_manifest(
        self,
        manifest_data: ToolManifestCreate,
    ) -> ToolManifestResponse:
        """Create a new tool manifest.
        
        Args:
            manifest_data: Manifest creation data
            
        Returns:
            Created manifest response
        """
        # Check if manifest already exists
        existing = await self.db.execute(
            select(ToolManifest).where(
                ToolManifest.tool_name == manifest_data.tool_name
            )
        )
        if existing.scalar_one_or_none():
            # Update existing manifest
            manifest = existing.scalar_one()
            manifest.manifest_version = manifest_data.manifest_version
            manifest.schema_version = manifest_data.schema_version
            manifest.manifest_data = manifest_data.manifest_data
            manifest.capabilities = manifest_data.capabilities
            manifest.dependencies = manifest_data.dependencies
            manifest.validation_rules = manifest_data.validation_rules
            manifest.published_at = manifest_data.published_at
            manifest.is_active = manifest_data.is_active
            manifest.updated_at = datetime.utcnow()
        else:
            # Create new manifest
            manifest = ToolManifest(
                tool_name=manifest_data.tool_name,
                manifest_version=manifest_data.manifest_version,
                schema_version=manifest_data.schema_version,
                manifest_data=manifest_data.manifest_data,
                capabilities=manifest_data.capabilities,
                dependencies=manifest_data.dependencies,
                validation_rules=manifest_data.validation_rules,
                published_at=manifest_data.published_at,
                is_active=manifest_data.is_active,
            )
            self.db.add(manifest)
        
        await self.db.commit()
        await self.db.refresh(manifest)
        
        return ToolManifestResponse.model_validate(manifest)
    
    async def get_manifest(
        self,
        tool_name: str,
    ) -> ToolManifestResponse | None:
        """Get a tool manifest by name.
        
        Args:
            tool_name: Tool name
            
        Returns:
            Manifest response or None if not found
        """
        result = await self.db.execute(
            select(ToolManifest).where(
                and_(
                    ToolManifest.tool_name == tool_name,
                    ToolManifest.is_active == True,
                )
            )
        )
        manifest = result.scalar_one_or_none()
        
        if not manifest:
            return None
        
        return ToolManifestResponse.model_validate(manifest)
    
    async def list_manifests(
        self,
        active_only: bool = True,
    ) -> list[ToolManifestResponse]:
        """List tool manifests.
        
        Args:
            active_only: Only show active manifests
            
        Returns:
            List of manifest responses
        """
        query = select(ToolManifest)
        
        if active_only:
            query = query.where(ToolManifest.is_active == True)
        
        query = query.order_by(ToolManifest.created_at.desc())
        
        result = await self.db.execute(query)
        manifests = result.scalars().all()
        
        return [ToolManifestResponse.model_validate(m) for m in manifests]