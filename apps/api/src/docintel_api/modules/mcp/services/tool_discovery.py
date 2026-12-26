"""MCP tool discovery service.

Per Sprint 7 requirements for MCP Framework & Tool Runtime.
Handles tool discovery, search, and capability negotiation.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import select, and_, or_
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.modules.mcp.models import Tool, ToolPermission
from docintel_api.modules.mcp.schemas import ToolResponse


class ToolDiscoveryService:
    """Service for tool discovery and capability negotiation."""
    
    def __init__(self, db: AsyncSession) -> None:
        """Initialize tool discovery service."""
        self.db = db
    
    async def discover_tools(
        self,
        org_id: uuid.UUID,
        user_id: uuid.UUID,
        workspace_id: uuid.UUID | None = None,
        category: str | None = None,
        tool_type: str | None = None,
        capability: str | None = None,
        enabled_only: bool = True,
    ) -> list[ToolResponse]:
        """Discover tools available to a user in a workspace.
        
        Args:
            org_id: Organization ID
            user_id: User ID
            workspace_id: Workspace ID (None = org-wide)
            category: Filter by category
            tool_type: Filter by tool type
            capability: Filter by capability
            enabled_only: Only show enabled tools
            
        Returns:
            List of available tools
        """
        # Build base query for tools
        query = select(Tool).where(
            and_(
                Tool.org_id == org_id,
                Tool.deleted_at.is_(None),
            )
        )
        
        # Apply filters
        if enabled_only:
            query = query.where(Tool.enabled == True)
        if category:
            query = query.where(Tool.category == category)
        if tool_type:
            query = query.where(Tool.tool_type == tool_type)
        
        # Execute query
        result = await self.db.execute(query)
        tools = result.scalars().all()
        
        # Filter by permissions and capabilities
        available_tools = []
        for tool in tools:
            # Check permissions
            has_permission = await self._check_tool_permission(
                org_id, tool.id, user_id, workspace_id
            )
            if not has_permission:
                continue
            
            # Check capabilities
            if capability:
                has_capability = self._check_capability(tool, capability)
                if not has_capability:
                    continue
            
            available_tools.append(ToolResponse.model_validate(tool))
        
        return available_tools
    
    async def discover_tools_by_capability(
        self,
        org_id: uuid.UUID,
        capability: str,
        user_id: uuid.UUID | None = None,
        workspace_id: uuid.UUID | None = None,
    ) -> list[ToolResponse]:
        """Discover tools with a specific capability.
        
        Args:
            org_id: Organization ID
            capability: Required capability
            user_id: User ID (None = skip permission check)
            workspace_id: Workspace ID
            
        Returns:
            List of tools with the capability
        """
        # Build query for tools
        query = select(Tool).where(
            and_(
                Tool.org_id == org_id,
                Tool.enabled == True,
                Tool.deleted_at.is_(None),
            )
        )
        
        # Execute query
        result = await self.db.execute(query)
        tools = result.scalars().all()
        
        # Filter by capability
        matching_tools = []
        for tool in tools:
            # Check capabilities
            has_capability = self._check_capability(tool, capability)
            if not has_capability:
                continue
            
            # Check permissions if user_id provided
            if user_id:
                has_permission = await self._check_tool_permission(
                    org_id, tool.id, user_id, workspace_id
                )
                if not has_permission:
                    continue
            
            matching_tools.append(ToolResponse.model_validate(tool))
        
        return matching_tools
    
    async def search_tools(
        self,
        org_id: uuid.UUID,
        search_term: str,
        user_id: uuid.UUID | None = None,
        workspace_id: uuid.UUID | None = None,
        enabled_only: bool = True,
    ) -> list[ToolResponse]:
        """Search tools by name, description, or category.
        
        Args:
            org_id: Organization ID
            search_term: Search term
            user_id: User ID (None = skip permission check)
            workspace_id: Workspace ID
            enabled_only: Only show enabled tools
            
        Returns:
            List of matching tools
        """
        # Build query with search
        search_pattern = f"%{search_term}%"
        query = select(Tool).where(
            and_(
                Tool.org_id == org_id,
                Tool.deleted_at.is_(None),
                or_(
                    Tool.name.ilike(search_pattern),
                    Tool.description.ilike(search_pattern),
                    Tool.category.ilike(search_pattern),
                ),
            )
        )
        
        # Apply enabled filter
        if enabled_only:
            query = query.where(Tool.enabled == True)
        
        # Execute query
        result = await self.db.execute(query)
        tools = result.scalars().all()
        
        # Filter by permissions if user_id provided
        if user_id:
            available_tools = []
            for tool in tools:
                has_permission = await self._check_tool_permission(
                    org_id, tool.id, user_id, workspace_id
                )
                if has_permission:
                    available_tools.append(ToolResponse.model_validate(tool))
            
            return available_tools
        
        return [ToolResponse.model_validate(tool) for tool in tools]
    
    async def get_tool_capabilities(
        self,
        org_id: uuid.UUID,
        tool_id: uuid.UUID,
    ) -> list[dict[str, Any]]:
        """Get capabilities for a specific tool.
        
        Args:
            org_id: Organization ID
            tool_id: Tool ID
            
        Returns:
            List of tool capabilities
            
        Raises:
            ValueError: If tool not found
        """
        # Get tool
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
            raise ValueError(f"Tool {tool_id} not found")
        
        return tool.capabilities
    
    async def negotiate_capabilities(
        self,
        org_id: uuid.UUID,
        tool_id: uuid.UUID,
        required_capabilities: list[str],
    ) -> dict[str, Any]:
        """Negotiate capabilities with a tool.
        
        Args:
            org_id: Organization ID
            tool_id: Tool ID
            required_capabilities: List of required capabilities
            
        Returns:
            Negotiation result with supported capabilities
        """
        # Get tool capabilities
        tool_capabilities = await self.get_tool_capabilities(org_id, tool_id)
        
        # Check which required capabilities are supported
        supported = []
        unsupported = []
        
        tool_capability_names = [cap.get("name", "") for cap in tool_capabilities]
        
        for required in required_capabilities:
            if required in tool_capability_names:
                supported.append(required)
            else:
                unsupported.append(required)
        
        return {
            "tool_id": tool_id,
            "required_capabilities": required_capabilities,
            "supported_capabilities": supported,
            "unsupported_capabilities": unsupported,
            "can_fulfill": len(unsupported) == 0,
        }
    
    async def _check_tool_permission(
        self,
        org_id: uuid.UUID,
        tool_id: uuid.UUID,
        user_id: uuid.UUID,
        workspace_id: uuid.UUID | None,
    ) -> bool:
        """Check if user has permission to use a tool.
        
        Args:
            org_id: Organization ID
            tool_id: Tool ID
            user_id: User ID
            workspace_id: Workspace ID
            
        Returns:
            True if user has permission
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
        
        if result.scalar_one_or_none():
            return True
        
        # Check for role-based permission (would require user role lookup)
        # For now, just check direct user permission
        
        return False
    
    def _check_capability(
        self,
        tool: Tool,
        capability: str,
    ) -> bool:
        """Check if tool has a specific capability.
        
        Args:
            tool: Tool model
            capability: Capability name
            
        Returns:
            True if tool has capability
        """
        capability_names = [cap.get("name", "") for cap in tool.capabilities]
        return capability in capability_names
    
    async def get_tool_categories(
        self,
        org_id: uuid.UUID,
    ) -> list[str]:
        """Get all tool categories for an organization.
        
        Args:
            org_id: Organization ID
            
        Returns:
            List of unique categories
        """
        result = await self.db.execute(
            select(Tool.category)
            .where(
                and_(
                    Tool.org_id == org_id,
                    Tool.deleted_at.is_(None),
                )
            )
            .distinct()
        )
        
        categories = [row[0] for row in result.all()]
        return sorted(categories)
    
    async def get_tool_types(
        self,
        org_id: uuid.UUID,
    ) -> list[str]:
        """Get all tool types for an organization.
        
        Args:
            org_id: Organization ID
            
        Returns:
            List of unique tool types
        """
        result = await self.db.execute(
            select(Tool.tool_type)
            .where(
                and_(
                    Tool.org_id == org_id,
                    Tool.deleted_at.is_(None),
                )
            )
            .distinct()
        )
        
        tool_types = [row[0] for row in result.all()]
        return sorted(tool_types)