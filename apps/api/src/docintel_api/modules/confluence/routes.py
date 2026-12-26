"""
Confluence Routes - REST API endpoints for Confluence operations

API routes for Confluence workspace management, synchronization,
MCP tools, and metrics.
"""

from typing import List, Optional
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from docintel_api.kernel.database import get_db
from docintel_api.modules.confluence.models import ConfluenceWorkspace, ConfluenceSpace, ConfluencePage
from docintel_api.modules.confluence.schemas import (
    ConfluenceWorkspaceResponse, ConfluenceSpaceResponse, ConfluencePageResponse,
    ConfluenceSyncStatusResponse, ConfluenceMetricsResponse
)
from docintel_api.modules.confluence.services.confluence_combined_services import (
    initialize_oauth, handle_oauth_callback, start_initial_sync, get_sync_status,
    discover_spaces, search_pages, get_page_details, search_pages_mcp, read_page_mcp,
    get_connector_metrics, get_workspace_metrics, ConfluenceMCPToolsService,
    ConfluencePageService
)


router = APIRouter(prefix="/confluence", tags=["confluence"])


# ============================================================================
# OAuth Endpoints
# ============================================================================

@router.post("/oauth/init")
async def confluence_oauth_init(
    redirect_uri: str = Query(..., description="OAuth redirect URI"),
    db: Session = Depends(get_db)
):
    """Initialize Confluence OAuth 2.0 flow"""
    result = await initialize_oauth(db, redirect_uri)
    return result


@router.post("/oauth/callback")
async def confluence_oauth_callback(
    code: str = Query(..., description="OAuth authorization code"),
    state: str = Query(..., description="State parameter"),
    org_id: UUID = Query(..., description="Organization ID"),
    db: Session = Depends(get_db)
):
    """Handle Confluence OAuth callback"""
    result = await handle_oauth_callback(db, code, state, org_id)
    return {"workspace_id": str(result.id), "workspace_name": result.workspace_name}


# ============================================================================
# Workspace Endpoints
# ============================================================================

@router.get("/workspaces", response_model=List[ConfluenceWorkspaceResponse])
def list_confluence_workspaces(
    org_id: UUID = Query(..., description="Organization ID"),
    db: Session = Depends(get_db)
):
    """List Confluence workspaces for organization"""
    workspaces = db.query(ConfluenceWorkspace).filter(
        ConfluenceWorkspace.org_id == org_id
    ).order_by(ConfluenceWorkspace.created_at.desc()).all()
    
    return [ConfluenceWorkspaceResponse.model_validate(ws) for ws in workspaces]


@router.get("/workspaces/{workspace_id}", response_model=ConfluenceWorkspaceResponse)
def get_confluence_workspace(
    workspace_id: UUID,
    db: Session = Depends(get_db)
):
    """Get workspace details"""
    workspace = db.get(ConfluenceWorkspace, workspace_id)
    if not workspace:
        raise HTTPException(status_code=404, detail="Workspace not found")
    
    return ConfluenceWorkspaceResponse.model_validate(workspace)


@router.get("/workspaces/{workspace_id}/spaces", response_model=List[ConfluenceSpaceResponse])
def list_confluence_spaces(
    workspace_id: UUID,
    is_selected: Optional[bool] = Query(None, description="Filter by selection status"),
    db: Session = Depends(get_db)
):
    """List spaces for workspace"""
    query = db.query(ConfluenceSpace).filter(ConfluenceSpace.workspace_id == workspace_id)
    
    if is_selected is not None:
        query = query.filter(ConfluenceSpace.is_selected == is_selected)
    
    spaces = query.order_by(ConfluenceSpace.space_name).all()
    return [ConfluenceSpaceResponse.model_validate(s) for s in spaces]


# ============================================================================
# Space Endpoints
# ============================================================================

@router.post("/workspaces/{workspace_id}/spaces/discover")
async def discover_confluence_spaces(
    workspace_id: UUID,
    db: Session = Depends(get_db)
):
    """Discover all spaces for workspace"""
    spaces = await discover_spaces(db, workspace_id)
    return {
        "message": f"Discovered {len(spaces)} spaces",
        "spaces": [ConfluenceSpaceResponse.model_validate(s) for s in spaces]
    }


# ============================================================================
# Page Endpoints
# ============================================================================

@router.post("/pages/search")
async def search_confluence_pages(
    workspace_id: UUID = Query(..., description="Workspace ID"),
    cql: str = Query(..., description="Confluence Query Language (CQL)"),
    start: int = Query(0, description="Pagination start"),
    limit: int = Query(50, ge=1, le=100, description="Maximum results"),
    db: Session = Depends(get_db)
):
    """Search pages with CQL"""
    result = await search_pages(db, workspace_id, cql, start=start, limit=limit)
    
    pages_data = result.get("results", [])
    pages = []
    
    for page_data in pages_data:
        pages.append({
            "id": str(UUID(int(page_data.get("id", "0")))) if page_data.get("id", "0").isdigit() else None,
            "org_id": str(db.get(ConfluenceWorkspace, workspace_id).org_id),
            "workspace_id": workspace_id,
            "page_id": page_data.get("id"),
            "page_title": page_data.get("title"),
            "status": page_data.get("status", "current"),
            "author_name": page_data.get("history", {}).get("createdBy", {}).get("displayName"),
            "created_date": page_data.get("history", {}).get("createdDate"),
            "updated_date": page_data.get("version", {}).get("when"),
            "version": page_data.get("version", {}).get("number"),
            "url": page_data.get("_links", {}).get("base") + page_data.get("_links", {}).get("webui", ""),
            "is_synced": False,
            "created_at": "2024-01-01T00:00:00",
            "updated_at": "2024-01-01T00:00:00"
        })
    
    return {
        "total": result.get("size", 0),
        "pages": pages,
        "limit": limit,
        "start": start
    }


@router.get("/pages/{page_id}")
async def get_confluence_page_details(
    workspace_id: UUID = Query(..., description="Workspace ID"),
    page_id: str = Query(..., description="Page ID"),
    db: Session = Depends(get_db)
):
    """Get page details"""
    result = await get_page_details(db, workspace_id, page_id)
    
    if not result:
        raise HTTPException(status_code=404, detail="Page not found")
    
    return {
        "id": result.get("id"),
        "title": result.get("title"),
        "content": result.get("body", {}).get("storage", {}).get("value", ""),
        "version": result.get("version", {}).get("number"),
        "author": result.get("history", {}).get("createdBy", {}).get("displayName"),
        "created_date": result.get("history", {}).get("createdDate"),
        "updated_date": result.get("version", {}).get("when")
    }


# ============================================================================
# Synchronization Endpoints
# ============================================================================

@router.post("/workspaces/{workspace_id}/sync", response_model=ConfluenceSyncStatusResponse)
async def start_confluence_sync(
    workspace_id: UUID,
    sync_type: str = Query("initial", description="Type of sync (initial/incremental)"),
    db: Session = Depends(get_db)
):
    """Start synchronization for workspace"""
    if sync_type == "initial":
        return await start_initial_sync(db, workspace_id)
    else:
        # For incremental sync, you'd implement similar logic
        return await start_initial_sync(db, workspace_id)


@router.get("/sync/{sync_id}", response_model=ConfluenceSyncStatusResponse)
def get_confluence_sync_status(
    sync_id: UUID,
    db: Session = Depends(get_db)
):
    """Get synchronization status"""
    sync_status = get_sync_status(db, sync_id)
    if not sync_status:
        raise HTTPException(status_code=404, detail="Sync not found")
    
    return ConfluenceSyncStatusResponse.model_validate(sync_status)


# ============================================================================
# Metrics Endpoints
# ============================================================================

@router.get("/metrics", response_model=ConfluenceMetricsResponse)
def get_confluence_connector_metrics(db: Session = Depends(get_db)):
    """Get overall Confluence connector metrics"""
    return get_connector_metrics(db)


@router.get("/workspaces/{workspace_id}/metrics")
def get_confluence_workspace_metrics(
    workspace_id: UUID,
    db: Session = Depends(get_db)
):
    """Get metrics for specific workspace"""
    return get_workspace_metrics(db, workspace_id)


# ============================================================================
# MCP Tool Endpoints
# ============================================================================

@router.post("/mcp/search-pages")
async def confluence_mcp_search_pages(
    workspace_id: UUID = Query(..., description="Workspace ID"),
    query: str = Query(..., description="Search query"),
    limit: int = Query(10, ge=1, le=50, description="Maximum results"),
    db: Session = Depends(get_db)
):
    """MCP tool: Search Confluence pages"""
    service = ConfluenceMCPToolsService(db, workspace_id)
    return await service.search_pages_mcp(query, limit)


@router.post("/mcp/read-page")
async def confluence_mcp_read_page(
    workspace_id: UUID = Query(..., description="Workspace ID"),
    page_id: str = Query(..., description="Page ID"),
    db: Session = Depends(get_db)
):
    """MCP tool: Read Confluence page details"""
    service = ConfluenceMCPToolsService(db, workspace_id)
    return await service.read_page_mcp(page_id)


# ============================================================================
# AI Integration Endpoints
# ============================================================================

@router.post("/knowledge/query")
async def query_confluence_knowledge_endpoint(
    workspace_id: UUID = Query(..., description="Workspace ID"),
    query: str = Query(..., description="Natural language query"),
    limit: int = Query(10, ge=1, le=20, description="Maximum results"),
    db: Session = Depends(get_db)
):
    """Query Confluence knowledge for AI agents"""
    from docintel_api.modules.confluence.services.confluence_combined_services import query_confluence_knowledge
    
    return await query_confluence_knowledge(db, workspace_id, query=query, limit=limit)