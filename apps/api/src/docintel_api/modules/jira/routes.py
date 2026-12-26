"""
Jira Routes - REST API endpoints for Jira operations

API routes for Jira workspace management, synchronization,
MCP tools, and metrics.
"""

from typing import List, Optional
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.orm import Session

from docintel_api.kernel.database import get_db
from docintel_api.kernel.rbac import require
from docintel_api.modules.jira.schemas import (
    JiraOAuthInitRequest, JiraOAuthInitResponse,
    JiraOAuthCallbackRequest, JiraOAuthTokenResponse,
    JiraWorkspaceResponse, JiraWorkspaceUpdateRequest,
    JiraWorkspaceDisconnectRequest, JiraProjectResponse,
    JiraProjectSelectRequest, JiraBoardResponse,
    JiraIssueResponse, JiraSearchIssuesRequest,
    JiraSearchIssuesResponse, JiraSyncInitRequest,
    JiraSyncStatusResponse, JiraMetricsResponse,
    JiraWorkspaceMetricsResponse, JiraMCPSearchIssuesRequest,
    JiraMCPReadIssueRequest, JiraMCPReadCommentsRequest,
    JiraMCPSearchProjectsRequest, JiraMCPListBoardsRequest
)
from docintel_api.modules.jira.services.jira_oauth_service import (
    initialize_oauth, handle_oauth_callback, refresh_access_token
)
from docintel_api.modules.jira.services.jira_project_service import (
    JiraProjectService, discover_projects
)
from docintel_api.modules.jira.services.jira_board_service import (
    JiraBoardService, discover_boards
)
from docintel_api.modules.jira.services.jira_issue_service import (
    JiraIssueService
)
from docintel_api.modules.jira.services.jira_sync_service import (
    start_initial_sync, start_incremental_sync, get_sync_status
)
from docintel_api.modules.jira.services.jira_webhook_service import (
    handle_webhook_event, register_webhook, unregister_webhook
)
from docintel_api.modules.jira.services.jira_metrics_service import (
    get_connector_metrics, get_workspace_metrics, get_sync_metrics
)
from docintel_api.modules.jira.services.mcp_tools_service import (
    JiraMCPToolsService
)
from docintel_api.modules.jira.models import JiraWorkspace, JiraProject, JiraBoard


router = APIRouter(prefix="/jira", tags=["jira"])


# ============================================================================
# OAuth Endpoints
# ============================================================================

@router.post("/oauth/init", response_model=JiraOAuthInitResponse)
async def oauth_init(
    request: JiraOAuthInitRequest,
    db: Session = Depends(get_db)
):
    """
    Initialize Jira OAuth 2.0 flow
    
    Returns authorization URL for user to grant access
    """
    return await initialize_oauth(db, request)


@router.post("/oauth/callback", response_model=JiraWorkspaceResponse)
async def oauth_callback(
    request: JiraOAuthCallbackRequest,
    org_id: UUID = Query(..., description="Organization ID"),
    db: Session = Depends(get_db)
):
    """
    Handle Jira OAuth callback
    
    Completes OAuth flow and creates workspace connection
    """
    return await handle_oauth_callback(db, request, org_id)


@router.post("/oauth/refresh")
async def oauth_refresh(
    workspace_id: UUID = Query(..., description="Workspace ID"),
    db: Session = Depends(get_db)
):
    """
    Refresh access token for workspace
    
    Returns new access token when current token expires
    """
    return await refresh_access_token(db, workspace_id)


# ============================================================================
# Workspace Endpoints
# ============================================================================

@router.get("/workspaces", response_model=List[JiraWorkspaceResponse])
def list_workspaces(
    org_id: UUID = Query(..., description="Organization ID"),
    is_active: Optional[bool] = Query(None, description="Filter by active status"),
    db: Session = Depends(get_db)
):
    """List Jira workspaces for organization"""
    query = db.query(JiraWorkspace).filter(JiraWorkspace.org_id == org_id)
    
    if is_active is not None:
        query = query.filter(JiraWorkspace.is_active == is_active)
    
    workspaces = query.order_by(JiraWorkspace.created_at.desc()).all()
    return [JiraWorkspaceResponse.model_validate(ws) for ws in workspaces]


@router.get("/workspaces/{workspace_id}", response_model=JiraWorkspaceResponse)
def get_workspace(
    workspace_id: UUID,
    db: Session = Depends(get_db)
):
    """Get workspace details"""
    workspace = db.get(JiraWorkspace, workspace_id)
    if not workspace:
        raise HTTPException(status_code=404, detail="Workspace not found")
    
    return JiraWorkspaceResponse.model_validate(workspace)


@router.patch("/workspaces/{workspace_id}", response_model=JiraWorkspaceResponse)
def update_workspace(
    workspace_id: UUID,
    request: JiraWorkspaceUpdateRequest,
    db: Session = Depends(get_db)
):
    """Update workspace settings"""
    workspace = db.get(JiraWorkspace, workspace_id)
    if not workspace:
        raise HTTPException(status_code=404, detail="Workspace not found")
    
    if request.sync_frequency is not None:
        workspace.sync_frequency = request.sync_frequency
    if request.sync_enabled is not None:
        workspace.sync_enabled = request.sync_enabled
    if request.is_active is not None:
        workspace.is_active = request.is_active
    
    db.commit()
    db.refresh(workspace)
    
    return JiraWorkspaceResponse.model_validate(workspace)


@router.post("/workspaces/{workspace_id}/disconnect")
def disconnect_workspace(
    workspace_id: UUID,
    request: JiraWorkspaceDisconnectRequest,
    db: Session = Depends(get_db)
):
    """Disconnect workspace"""
    if not request.confirm:
        raise HTTPException(status_code=400, detail="Confirmation required")
    
    workspace = db.get(JiraWorkspace, workspace_id)
    if not workspace:
        raise HTTPException(status_code=404, detail="Workspace not found")
    
    workspace.is_active = False
    workspace.connection_status = "disconnected"
    db.commit()
    
    return {"message": "Workspace disconnected successfully"}


@router.get("/workspaces/{workspace_id}/projects", response_model=List[JiraProjectResponse])
def list_workspace_projects(
    workspace_id: UUID,
    is_selected: Optional[bool] = Query(None, description="Filter by selection status"),
    db: Session = Depends(get_db)
):
    """List projects for workspace"""
    query = db.query(JiraProject).filter(JiraProject.workspace_id == workspace_id)
    
    if is_selected is not None:
        query = query.filter(JiraProject.is_selected == is_selected)
    
    projects = query.order_by(JiraProject.project_name).all()
    return [JiraProjectResponse.model_validate(p) for p in projects]


# ============================================================================
# Project Endpoints
# ============================================================================

@router.post("/workspaces/{workspace_id}/projects/discover")
async def discover_workspace_projects(
    workspace_id: UUID,
    db: Session = Depends(get_db)
):
    """
    Discover all projects for workspace
    
    Fetches all accessible projects from Jira API
    """
    projects = await discover_projects(db, workspace_id)
    return {
        "message": f"Discovered {len(projects)} projects",
        "projects": [JiraProjectResponse.model_validate(p) for p in projects]
    }


@router.post("/projects/select")
def select_projects(
    request: JiraProjectSelectRequest,
    db: Session = Depends(get_db)
):
    """Select projects for synchronization"""
    from docintel_api.modules.jira.services.jira_project_service import JiraProjectService
    
    if not request.project_ids:
        raise HTTPException(status_code=400, detail="No project IDs provided")
    
    # Get workspace from first project
    first_project = db.get(JiraProject, request.project_ids[0])
    if not first_project:
        raise HTTPException(status_code=404, detail="Project not found")
    
    service = JiraProjectService(db, first_project.workspace_id)
    count = service.select_projects(request.project_ids)
    
    return {"message": f"Selected {count} projects for sync"}


@router.post("/projects/deselect")
def deselect_projects(
    request: JiraProjectSelectRequest,
    db: Session = Depends(get_db)
):
    """Deselect projects from synchronization"""
    from docintel_api.modules.jira.services.jira_project_service import JiraProjectService
    
    if not request.project_ids:
        raise HTTPException(status_code=400, detail="No project IDs provided")
    
    # Get workspace from first project
    first_project = db.get(JiraProject, request.project_ids[0])
    if not first_project:
        raise HTTPException(status_code=404, detail="Project not found")
    
    service = JiraProjectService(db, first_project.workspace_id)
    count = service.deselect_projects(request.project_ids)
    
    return {"message": f"Deselected {count} projects from sync"}


# ============================================================================
# Board Endpoints
# ============================================================================

@router.post("/workspaces/{workspace_id}/boards/discover")
async def discover_workspace_boards(
    workspace_id: UUID,
    project_key: Optional[str] = Query(None, description="Filter by project key"),
    board_type: Optional[str] = Query(None, description="Filter by board type"),
    db: Session = Depends(get_db)
):
    """
    Discover boards for workspace
    
    Fetches boards from Jira API with optional filters
    """
    boards = await discover_boards(db, workspace_id)
    
    # Filter by project if provided
    if project_key:
        boards = [b for b in boards if b.project_id and b.project.project_key == project_key]
    
    # Filter by board type if provided
    if board_type:
        boards = [b for b in boards if b.board_type and b.board_type.value == board_type.lower()]
    
    return {
        "message": f"Discovered {len(boards)} boards",
        "boards": [JiraBoardResponse.model_validate(b) for b in boards]
    }


# ============================================================================
# Synchronization Endpoints
# ============================================================================

@router.post("/workspaces/{workspace_id}/sync", response_model=JiraSyncStatusResponse)
async def start_sync(
    workspace_id: UUID,
    request: JiraSyncInitRequest,
    db: Session = Depends(get_db)
):
    """
    Start synchronization for workspace
    
    Can be initial or incremental sync
    """
    if request.sync_type.value == "initial":
        return await start_initial_sync(db, workspace_id, request.project_ids, request.full_refresh)
    else:
        return await start_incremental_sync(db, workspace_id)


@router.get("/sync/{sync_id}", response_model=JiraSyncStatusResponse)
def get_sync_status_endpoint(
    sync_id: UUID,
    db: Session = Depends(get_db)
):
    """Get synchronization status"""
    sync_status = get_sync_status(db, sync_id)
    if not sync_status:
        raise HTTPException(status_code=404, detail="Sync not found")
    
    return JiraSyncStatusResponse.model_validate(sync_status)


@router.get("/workspaces/{workspace_id}/syncs", response_model=List[JiraSyncStatusResponse])
def list_workspace_syncs(
    workspace_id: UUID,
    limit: int = Query(10, ge=1, le=50, description="Maximum results"),
    db: Session = Depends(get_db)
):
    """List sync operations for workspace"""
    from docintel_api.modules.jira.services.jira_sync_service import JiraSyncService
    
    service = JiraSyncService(db)
    syncs = service.get_workspace_syncs(workspace_id, limit)
    
    return [JiraSyncStatusResponse.model_validate(s) for s in syncs]


# ============================================================================
# Metrics Endpoints
# ============================================================================

@router.get("/metrics", response_model=JiraMetricsResponse)
def get_jira_metrics(db: Session = Depends(get_db)):
    """Get overall Jira connector metrics"""
    return get_connector_metrics(db)


@router.get("/workspaces/{workspace_id}/metrics", response_model=JiraWorkspaceMetricsResponse)
def get_workspace_metrics_endpoint(
    workspace_id: UUID,
    db: Session = Depends(get_db)
):
    """Get metrics for specific workspace"""
    metrics = get_workspace_metrics(db, workspace_id)
    if not metrics:
        raise HTTPException(status_code=404, detail="Workspace not found")
    
    return metrics


@router.get("/workspaces/{workspace_id}/sync-metrics")
def get_workspace_sync_metrics_endpoint(
    workspace_id: UUID,
    hours: int = Query(24, ge=1, le=720, description="Hours to look back"),
    db: Session = Depends(get_db)
):
    """Get sync metrics for workspace"""
    return get_sync_metrics(db, workspace_id, hours)


# ============================================================================
# MCP Tool Endpoints
# ============================================================================

@router.post("/mcp/search-issues")
async def mcp_search_issues(
    workspace_id: UUID = Query(..., description="Workspace ID"),
    request: JiraMCPSearchIssuesRequest = None,
    query: str = Query(..., description="Search query"),
    project_keys: Optional[List[str]] = Query(None, description="Filter by projects"),
    issue_types: Optional[List[str]] = Query(None, description="Filter by issue types"),
    statuses: Optional[List[str]] = Query(None, description="Filter by statuses"),
    limit: int = Query(10, ge=1, le=50, description="Maximum results"),
    db: Session = Depends(get_db)
):
    """MCP tool: Search Jira issues"""
    service = JiraMCPToolsService(db, workspace_id)
    
    return await service.search_issues_mcp(
        query=query or (request.query if request else ""),
        project_keys=project_keys,
        issue_types=issue_types,
        statuses=statuses,
        limit=limit
    )


@router.post("/mcp/read-issue")
async def mcp_read_issue(
    workspace_id: UUID = Query(..., description="Workspace ID"),
    request: JiraMCPReadIssueRequest = None,
    issue_key: str = Query(..., description="Issue key"),
    include_comments: bool = Query(True, description="Include comments"),
    include_attachments: bool = Query(False, description="Include attachments"),
    include_worklogs: bool = Query(False, description="Include worklogs"),
    db: Session = Depends(get_db)
):
    """MCP tool: Read Jira issue details"""
    service = JiraMCPToolsService(db, workspace_id)
    
    return await service.read_issue_mcp(
        issue_key=issue_key or (request.issue_key if request else ""),
        include_comments=include_comments,
        include_attachments=include_attachments,
        include_worklogs=include_worklogs
    )


@router.post("/mcp/read-comments")
async def mcp_read_comments(
    workspace_id: UUID = Query(..., description="Workspace ID"),
    request: JiraMCPReadCommentsRequest = None,
    issue_key: str = Query(..., description="Issue key"),
    limit: int = Query(50, ge=1, le=100, description="Maximum comments"),
    db: Session = Depends(get_db)
):
    """MCP tool: Read Jira issue comments"""
    service = JiraMCPToolsService(db, workspace_id)
    
    return await service.read_comments_mcp(
        issue_key=issue_key or (request.issue_key if request else ""),
        limit=limit
    )


@router.post("/mcp/search-projects")
async def mcp_search_projects(
    workspace_id: UUID = Query(..., description="Workspace ID"),
    request: JiraMCPSearchProjectsRequest = None,
    query: Optional[str] = Query(None, description="Search query"),
    limit: int = Query(20, ge=1, le=50, description="Maximum results"),
    db: Session = Depends(get_db)
):
    """MCP tool: Search Jira projects"""
    service = JiraMCPToolsService(db, workspace_id)
    
    return await service.search_projects_mcp(
        query=query,
        limit=limit
    )


@router.post("/mcp/list-boards")
async def mcp_list_boards(
    workspace_id: UUID = Query(..., description="Workspace ID"),
    request: JiraMCPListBoardsRequest = None,
    project_key: Optional[str] = Query(None, description="Filter by project key"),
    board_type: Optional[str] = Query(None, description="Filter by board type"),
    limit: int = Query(20, ge=1, le=50, description="Maximum results"),
    db: Session = Depends(get_db)
):
    """MCP tool: List Jira boards"""
    service = JiraMCPToolsService(db, workspace_id)
    
    return await service.list_boards_mcp(
        project_key=project_key,
        board_type=board_type,
        limit=limit
    )


# ============================================================================
# Webhook Endpoints
# ============================================================================

@router.post("/webhook/{workspace_id}")
async def handle_webhook(
    workspace_id: UUID,
    event_data: dict,
    db: Session = Depends(get_db)
):
    """
    Handle incoming webhook from Jira
    
    Processes real-time updates from Jira
    """
    result = await handle_webhook_event(db, workspace_id, event_data)
    return result


@router.post("/workspaces/{workspace_id}/webhook/register")
async def register_webhook_endpoint(
    workspace_id: UUID,
    webhook_url: str = Query(..., description="Webhook URL"),
    events: Optional[List[str]] = Query(None, description="Events to subscribe to"),
    db: Session = Depends(get_db)
):
    """Register webhook with Jira"""
    return await register_webhook(db, workspace_id, webhook_url, events)


@router.post("/workspaces/{workspace_id}/webhook/{webhook_id}/unregister")
async def unregister_webhook_endpoint(
    workspace_id: UUID,
    webhook_id: str,
    db: Session = Depends(get_db)
):
    """Unregister webhook from Jira"""
    return await unregister_webhook(db, workspace_id, webhook_id)


# ============================================================================
# Issue Search Endpoints
# ============================================================================

@router.post("/issues/search", response_model=JiraSearchIssuesResponse)
async def search_issues_endpoint(
    workspace_id: UUID = Query(..., description="Workspace ID"),
    request: JiraSearchIssuesRequest,
    db: Session = Depends(get_db)
):
    """Search issues with JQL or filters"""
    service = JiraIssueService(db, workspace_id)
    
    # Build JQL from request
    jql = service._build_jql_from_request(request)
    
    search_result = await service.search_issues(
        jql=jql,
        start_at=request.offset,
        max_results=request.limit,
        fields=request.fields
    )
    
    issues_data = search_result.get("issues", [])
    issues = []
    
    for issue_data in issues_data:
        fields = issue_data.get("fields", {})
        issue_response = {
            "id": str(UUID(int(issue_data.get("id", "0")))) if issue_data.get("id", "0").isdigit() else None,
            "org_id": service.workspace.org_id,
            "workspace_id": workspace_id,
            "issue_id": str(issue_data.get("id")),
            "issue_key": issue_data.get("key"),
            "summary": fields.get("summary"),
            "description": fields.get("description"),
            "status": fields.get("status", {}).get("name"),
            "priority": fields.get("priority", {}).get("name"),
            "issue_type": fields.get("issuetype", {}).get("name"),
            "assignee_name": fields.get("assignee", {}).get("displayName"),
            "created_date": fields.get("created"),
            "updated_date": fields.get("updated"),
            "labels": fields.get("labels", []),
            "url": issue_data.get("self"),
            "comments_count": fields.get("comment", {}).get("total", 0),
            "attachments_count": len(fields.get("attachment", []))
        }
        issues.append(issue_response)
    
    return JiraSearchIssuesResponse(
        total=search_result.get("total", 0),
        issues=issues,
        limit=request.limit,
        offset=request.offset
    )