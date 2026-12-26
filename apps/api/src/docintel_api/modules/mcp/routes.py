"""MCP API routes.

Per Sprint 7 requirements for MCP Framework & Tool Runtime.
Provides REST API endpoints for tool management and execution.
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.kernel.db.session import get_session as get_db
from docintel_api.kernel.auth import get_current_user
from docintel_api.modules.mcp.services import (
    ToolRegistryService,
    ToolManifestService,
    ToolDiscoveryService,
    ToolPermissionService,
    ToolExecutionRuntime,
    AuditService,
)
from docintel_api.modules.mcp.schemas import (
    ToolCreate,
    ToolUpdate,
    ToolResponse,
    ToolListResponse,
    ToolManifestCreate,
    ToolManifestResponse,
    ToolPermissionCreate,
    ToolPermissionUpdate,
    ToolPermissionResponse,
    ToolExecutionCreate,
    ToolExecutionResponse,
    ToolExecutionListResponse,
)


router = APIRouter(prefix="/mcp", tags=["MCP"])


# ============================================================================
# Dependencies
# ============================================================================

async def get_tool_registry_service(
    db: AsyncSession = Depends(get_db),
) -> ToolRegistryService:
    """Get tool registry service."""
    return ToolRegistryService(db)


async def get_tool_discovery_service(
    db: AsyncSession = Depends(get_db),
) -> ToolDiscoveryService:
    """Get tool discovery service."""
    return ToolDiscoveryService(db)


async def get_permission_service(
    db: AsyncSession = Depends(get_db),
) -> ToolPermissionService:
    """Get permission service."""
    return ToolPermissionService(db)


async def get_tool_runtime(
    db: AsyncSession = Depends(get_db),
) -> ToolExecutionRuntime:
    """Get tool execution runtime."""
    return ToolExecutionRuntime(db)


async def get_audit_service(
    db: AsyncSession = Depends(get_db),
) -> AuditService:
    """Get audit service."""
    return AuditService(db)


# ============================================================================
# Tool Management Routes
# ============================================================================

@router.post("/tools", response_model=ToolResponse, status_code=status.HTTP_201_CREATED)
async def create_tool(
    tool_data: ToolCreate,
    current_user: dict[str, Any] = Depends(get_current_user),
    service: ToolRegistryService = Depends(get_tool_registry_service),
) -> ToolResponse:
    """Create a new tool.
    
    Args:
        tool_data: Tool creation data
        current_user: Current authenticated user
        service: Tool registry service
        
    Returns:
        Created tool
    """
    org_id = current_user.get("org_id")
    
    try:
        return await service.create_tool(org_id, tool_data)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.get("/tools", response_model=ToolListResponse)
async def list_tools(
    category: str | None = Query(None, description="Filter by category"),
    tool_type: str | None = Query(None, description="Filter by tool type"),
    enabled_only: bool = Query(True, description="Only show enabled tools"),
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(50, ge=1, le=100, description="Items per page"),
    current_user: dict[str, Any] = Depends(get_current_user),
    service: ToolRegistryService = Depends(get_tool_registry_service),
) -> ToolListResponse:
    """List tools with filtering and pagination.
    
    Args:
        category: Filter by category
        tool_type: Filter by tool type
        enabled_only: Only show enabled tools
        page: Page number
        page_size: Items per page
        current_user: Current authenticated user
        service: Tool registry service
        
    Returns:
        Paginated tool list
    """
    org_id = current_user.get("org_id")
    
    return await service.list_tools(
        org_id=org_id,
        category=category,
        tool_type=tool_type,
        enabled_only=enabled_only,
        page=page,
        page_size=page_size,
    )


@router.get("/tools/{tool_id}", response_model=ToolResponse)
async def get_tool(
    tool_id: uuid.UUID,
    current_user: dict[str, Any] = Depends(get_current_user),
    service: ToolRegistryService = Depends(get_tool_registry_service),
) -> ToolResponse:
    """Get a tool by ID.
    
    Args:
        tool_id: Tool ID
        current_user: Current authenticated user
        service: Tool registry service
        
    Returns:
        Tool details
    """
    org_id = current_user.get("org_id")
    
    tool = await service.get_tool(org_id, tool_id)
    if not tool:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tool not found")
    
    return tool


@router.put("/tools/{tool_id}", response_model=ToolResponse)
async def update_tool(
    tool_id: uuid.UUID,
    tool_data: ToolUpdate,
    current_user: dict[str, Any] = Depends(get_current_user),
    service: ToolRegistryService = Depends(get_tool_registry_service),
) -> ToolResponse:
    """Update a tool.
    
    Args:
        tool_id: Tool ID
        tool_data: Tool update data
        current_user: Current authenticated user
        service: Tool registry service
        
    Returns:
        Updated tool
    """
    org_id = current_user.get("org_id")
    
    tool = await service.update_tool(org_id, tool_id, tool_data)
    if not tool:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tool not found")
    
    return tool


@router.delete("/tools/{tool_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_tool(
    tool_id: uuid.UUID,
    current_user: dict[str, Any] = Depends(get_current_user),
    service: ToolRegistryService = Depends(get_tool_registry_service),
) -> None:
    """Delete a tool.
    
    Args:
        tool_id: Tool ID
        current_user: Current authenticated user
        service: Tool registry service
    """
    org_id = current_user.get("org_id")
    
    success = await service.delete_tool(org_id, tool_id)
    if not success:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tool not found")


@router.post("/tools/{tool_id}/enable", response_model=ToolResponse)
async def enable_tool(
    tool_id: uuid.UUID,
    current_user: dict[str, Any] = Depends(get_current_user),
    service: ToolRegistryService = Depends(get_tool_registry_service),
) -> ToolResponse:
    """Enable a tool.
    
    Args:
        tool_id: Tool ID
        current_user: Current authenticated user
        service: Tool registry service
        
    Returns:
        Updated tool
    """
    org_id = current_user.get("org_id")
    
    tool = await service.enable_tool(org_id, tool_id)
    if not tool:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tool not found")
    
    return tool


@router.post("/tools/{tool_id}/disable", response_model=ToolResponse)
async def disable_tool(
    tool_id: uuid.UUID,
    current_user: dict[str, Any] = Depends(get_current_user),
    service: ToolRegistryService = Depends(get_tool_registry_service),
) -> ToolResponse:
    """Disable a tool.
    
    Args:
        tool_id: Tool ID
        current_user: Current authenticated user
        service: Tool registry service
        
    Returns:
        Updated tool
    """
    org_id = current_user.get("org_id")
    
    tool = await service.disable_tool(org_id, tool_id)
    if not tool:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tool not found")
    
    return tool


# ============================================================================
# Tool Execution Routes
# ============================================================================

@router.post("/tools/{tool_id}/execute", response_model=ToolExecutionResponse)
async def execute_tool(
    tool_id: uuid.UUID,
    execution_request: ToolExecutionCreate,
    current_user: dict[str, Any] = Depends(get_current_user),
    runtime: ToolExecutionRuntime = Depends(get_tool_runtime),
) -> ToolExecutionResponse:
    """Execute a tool.
    
    Args:
        tool_id: Tool ID
        execution_request: Execution request
        current_user: Current authenticated user
        runtime: Tool execution runtime
        
    Returns:
        Execution result
    """
    org_id = current_user.get("org_id")
    user_id = current_user.get("id")
    
    # Override tool_id from path
    execution_request.tool_id = tool_id
    
    try:
        return await runtime.execute_tool(org_id, user_id, execution_request)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))


@router.get("/executions/{execution_id}", response_model=ToolExecutionResponse)
async def get_execution(
    execution_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
    runtime: ToolExecutionRuntime = Depends(get_tool_runtime),
) -> ToolExecutionResponse:
    """Get execution status.
    
    Args:
        execution_id: Execution ID
        current_user: Current authenticated user
        runtime: Tool execution runtime
        
    Returns:
        Execution status
    """
    org_id = current_user.get("org_id")
    
    execution = await runtime.get_execution_status(org_id, execution_id)
    if not execution:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Execution not found")
    
    return execution


@router.post("/executions/{execution_id}/cancel", status_code=status.HTTP_204_NO_CONTENT)
async def cancel_execution(
    execution_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
    runtime: ToolExecutionRuntime = Depends(get_tool_runtime),
) -> None:
    """Cancel a running execution.
    
    Args:
        execution_id: Execution ID
        current_user: Current authenticated user
        runtime: Tool execution runtime
    """
    org_id = current_user.get("org_id")
    
    success = await runtime.cancel_execution(org_id, execution_id)
    if not success:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Execution not found")


# ============================================================================
# Tool Permission Routes
# ============================================================================

@router.post("/permissions", response_model=ToolPermissionResponse, status_code=status.HTTP_201_CREATED)
async def grant_permission(
    permission_data: ToolPermissionCreate,
    current_user: dict[str, Any] = Depends(get_current_user),
    service: ToolPermissionService = Depends(get_permission_service),
) -> ToolPermissionResponse:
    """Grant tool permission.
    
    Args:
        permission_data: Permission creation data
        current_user: Current authenticated user
        service: Permission service
        
    Returns:
        Created permission
    """
    org_id = current_user.get("org_id")
    user_id = current_user.get("id")
    
    try:
        return await service.grant_permission(org_id, permission_data, user_id)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.delete("/permissions/{permission_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_permission(
    permission_id: uuid.UUID,
    current_user: dict[str, Any] = Depends(get_current_user),
    service: ToolPermissionService = Depends(get_permission_service),
) -> None:
    """Revoke tool permission.
    
    Args:
        permission_id: Permission ID
        current_user: Current authenticated user
        service: Permission service
    """
    org_id = current_user.get("org_id")
    
    success = await service.revoke_permission(org_id, permission_id)
    if not success:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Permission not found")


@router.get("/tools/{tool_id}/permissions", response_model=list[ToolPermissionResponse])
async def get_tool_permissions(
    tool_id: uuid.UUID,
    current_user: dict[str, Any] = Depends(get_current_user),
    service: ToolPermissionService = Depends(get_permission_service),
) -> list[ToolPermissionResponse]:
    """Get permissions for a tool.
    
    Args:
        tool_id: Tool ID
        current_user: Current authenticated user
        service: Permission service
        
    Returns:
        List of permissions
    """
    org_id = current_user.get("org_id")
    workspace_id = current_user.get("workspace_id")
    
    return await service.get_tool_permissions(org_id, tool_id, workspace_id)


@router.get("/users/me/permissions", response_model=list[ToolPermissionResponse])
async def get_my_permissions(
    current_user: dict[str, Any] = Depends(get_current_user),
    service: ToolPermissionService = Depends(get_permission_service),
) -> list[ToolPermissionResponse]:
    """Get current user's tool permissions.
    
    Args:
        current_user: Current authenticated user
        service: Permission service
        
    Returns:
        List of permissions
    """
    org_id = current_user.get("org_id")
    user_id = current_user.get("id")
    workspace_id = current_user.get("workspace_id")
    
    return await service.get_user_permissions(org_id, user_id, workspace_id)


# ============================================================================
# Tool Manifest Routes
# ============================================================================

@router.post("/manifests", response_model=ToolManifestResponse, status_code=status.HTTP_201_CREATED)
async def create_manifest(
    manifest_data: ToolManifestCreate,
    current_user: dict[str, Any] = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ToolManifestResponse:
    """Create a tool manifest.
    
    Args:
        manifest_data: Manifest creation data
        current_user: Current authenticated user
        db: Database session
        
    Returns:
        Created manifest
    """
    service = ToolManifestService(db)
    return await service.create_manifest(manifest_data)


@router.get("/manifests/{tool_name}", response_model=ToolManifestResponse)
async def get_manifest(
    tool_name: str,
    current_user: dict[str, Any] = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ToolManifestResponse:
    """Get a tool manifest by name.
    
    Args:
        tool_name: Tool name
        current_user: Current authenticated user
        db: Database session
        
    Returns:
        Tool manifest
    """
    service = ToolManifestService(db)
    manifest = await service.get_manifest(tool_name)
    
    if not manifest:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Manifest not found")
    
    return manifest


@router.get("/manifests", response_model=list[ToolManifestResponse])
async def list_manifests(
    active_only: bool = Query(True, description="Only show active manifests"),
    current_user: dict[str, Any] = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[ToolManifestResponse]:
    """List tool manifests.
    
    Args:
        active_only: Only show active manifests
        current_user: Current authenticated user
        db: Database session
        
    Returns:
        List of manifests
    """
    service = ToolManifestService(db)
    return await service.list_manifests(active_only=active_only)