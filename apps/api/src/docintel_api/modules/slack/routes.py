"""
Slack API Routes - REST API endpoints for Slack connector

Routes for OAuth, workspace management, channel operations, synchronization,
and metrics following existing API conventions.
"""

from typing import List, Optional
from uuid import UUID
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status, BackgroundTasks, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session
from pydantic import BaseModel, Field

from docintel_api.kernel.database import get_db
from docintel_api.modules.rbac.service import require
from docintel_api.modules.audit.service import emit_audit_log
from docintel_api.modules.slack.models import (
    SlackWorkspace, SlackChannel, SlackUser, SlackSyncState, SyncType
)
from docintel_api.modules.slack.schemas import (
    SlackOAuthInitRequest, SlackOAuthResponse, SlackWorkspaceResponse,
    SlackWorkspaceUpdate, SlackWorkspaceListResponse, SlackChannelResponse,
    SlackChannelListResponse, SlackChannelSelectRequest, SlackChannelValidator,
    SlackSyncRequest, SlackSyncResponse, SlackSyncStatusResponse,
    SlackSyncListResponse, SlackMetricsResponse, SlackErrorResponse,
    SlackEventVerificationRequest, SlackEventCallbackRequest
)
from docintel_api.modules.slack.services import (
    SlackOAuthService, SlackWorkspaceService, SlackChannelService,
    SlackUserService, SlackSyncService, SlackEventsService
)

router = APIRouter(prefix="/slack", tags=["Slack"])

# Helper function to get current org_id from request context
async def get_org_id(request: Request) -> UUID:
    """Get organization ID from request context"""
    # This should be integrated with the existing authentication system
    # For now, return a placeholder
    org_id = request.headers.get("X-Organization-ID")
    if not org_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Organization ID required"
        )
    return UUID(org_id)


# OAuth Routes
@router.post("/oauth/init", response_model=dict)
async def initiate_oauth(
    request: SlackOAuthInitRequest,
    db: Session = Depends(get_db)
):
    """Initiate Slack OAuth flow"""
    try:
        # Check permissions
        require(db, request.org_id, "slack:connect")
        
        # Generate OAuth URL
        oauth_url = SlackOAuthService.get_oauth_url(
            org_id=request.org_id,
            redirect_uri=request.redirect_uri,
            scopes=request.scopes
        )
        
        return {
            "oauth_url": oauth_url,
            "state": request.state
        }
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to initiate OAuth: {str(e)}"
        )


@router.post("/oauth/callback", response_model=dict)
async def oauth_callback(
    request: Request,
    db: Session = Depends(get_db)
):
    """Handle OAuth callback from Slack"""
    try:
        # Get callback parameters
        code = request.query_params.get("code")
        state = request.query_params.get("state")
        error = request.query_params.get("error")
        
        # Handle OAuth callback
        success, error_message, workspace = await SlackOAuthService.handle_oauth_callback(
            db=db,
            code=code,
            state=state,
            error=error
        )
        
        if not success:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=error_message
            )
        
        return {
            "success": True,
            "workspace": workspace.dict()
        }
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"OAuth callback failed: {str(e)}"
        )


# Workspace Routes
@router.get("/workspaces", response_model=SlackWorkspaceListResponse)
async def list_workspaces(
    org_id: UUID = Depends(get_org_id),
    is_active: Optional[bool] = None,
    page: int = 1,
    page_size: int = 50,
    db: Session = Depends(get_db)
):
    """List connected Slack workspaces"""
    try:
        # Check permissions
        require(db, org_id, "slack:read")
        
        # Get workspaces
        workspaces, total = SlackWorkspaceService.list_workspaces(
            db=db,
            org_id=org_id,
            is_active=is_active,
            page=page,
            page_size=page_size
        )
        
        return SlackWorkspaceListResponse(
            workspaces=[SlackWorkspaceResponse.from_orm(ws) for ws in workspaces],
            total=total,
            page=page,
            page_size=page_size
        )
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to list workspaces: {str(e)}"
        )


@router.get("/workspaces/{workspace_id}", response_model=SlackWorkspaceResponse)
async def get_workspace(
    workspace_id: UUID,
    org_id: UUID = Depends(get_org_id),
    db: Session = Depends(get_db)
):
    """Get workspace details"""
    try:
        # Check permissions
        require(db, org_id, "slack:read")
        
        # Get workspace
        workspace = SlackWorkspaceService.get_workspace(db, org_id, workspace_id)
        
        if not workspace:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Workspace not found"
            )
        
        return SlackWorkspaceResponse.from_orm(workspace)
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to get workspace: {str(e)}"
        )


@router.patch("/workspaces/{workspace_id}", response_model=SlackWorkspaceResponse)
async def update_workspace(
    workspace_id: UUID,
    update_data: SlackWorkspaceUpdate,
    org_id: UUID = Depends(get_org_id),
    db: Session = Depends(get_db)
):
    """Update workspace settings"""
    try:
        # Check permissions
        require(db, org_id, "slack:write")
        
        # Update workspace
        workspace = SlackWorkspaceService.update_workspace(
            db=db,
            org_id=org_id,
            workspace_id=workspace_id,
            update_data=update_data
        )
        
        if not workspace:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Workspace not found"
            )
        
        return SlackWorkspaceResponse.from_orm(workspace)
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to update workspace: {str(e)}"
        )


@router.post("/workspaces/{workspace_id}/disconnect")
async def disconnect_workspace(
    workspace_id: UUID,
    org_id: UUID = Depends(get_org_id),
    db: Session = Depends(get_db)
):
    """Disconnect workspace"""
    try:
        # Check permissions
        require(db, org_id, "slack:write")
        
        # Disconnect workspace
        success = SlackWorkspaceService.disconnect_workspace(db, org_id, workspace_id)
        
        if not success:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Workspace not found"
            )
        
        return {"message": "Workspace disconnected successfully"}
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to disconnect workspace: {str(e)}"
        )


# Channel Routes
@router.get("/workspaces/{workspace_id}/channels", response_model=SlackChannelListResponse)
async def list_channels(
    workspace_id: UUID,
    org_id: UUID = Depends(get_org_id),
    channel_type: Optional[str] = None,
    is_selected: Optional[bool] = None,
    is_archived: bool = False,
    page: int = 1,
    page_size: int = 50,
    db: Session = Depends(get_db)
):
    """List channels in workspace"""
    try:
        # Check permissions
        require(db, org_id, "slack:read")
        
        # Convert channel_type string to enum
        from docintel_api.modules.slack.models import SlackChannelType
        channel_type_enum = None
        if channel_type:
            channel_type_enum = SlackChannelType(channel_type)
        
        # Get channels
        channels, total = SlackChannelService.list_channels(
            db=db,
            org_id=org_id,
            workspace_id=workspace_id,
            channel_type=channel_type_enum,
            is_selected=is_selected,
            is_archived=is_archived,
            page=page,
            page_size=page_size
        )
        
        return SlackChannelListResponse(
            channels=[SlackChannelResponse.from_orm(ch) for ch in channels],
            total=total,
            page=page,
            page_size=page_size
        )
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to list channels: {str(e)}"
        )


@router.post("/channels/select")
async def select_channels(
    request: SlackChannelSelectRequest,
    org_id: UUID = Depends(get_org_id),
    db: Session = Depends(get_db)
):
    """Select channels for synchronization"""
    try:
        # Check permissions
        require(db, org_id, "slack:write")
        
        # Select channels
        selected_count = SlackChannelService.select_channels(
            db=db,
            org_id=org_id,
            channel_ids=request.channel_ids
        )
        
        return {
            "message": f"Successfully selected {selected_count} channels"
        }
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to select channels: {str(e)}"
        )


@router.post("/channels/deselect")
async def deselect_channels(
    request: SlackChannelSelectRequest,
    org_id: UUID = Depends(get_org_id),
    db: Session = Depends(get_db)
):
    """Deselect channels from synchronization"""
    try:
        # Check permissions
        require(db, org_id, "slack:write")
        
        # Deselect channels
        deselected_count = SlackChannelService.deselect_channels(
            db=db,
            org_id=org_id,
            channel_ids=request.channel_ids
        )
        
        return {
            "message": f"Successfully deselected {deselected_count} channels"
        }
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to deselect channels: {str(e)}"
        )


# Synchronization Routes
@router.post("/workspaces/{workspace_id}/sync", response_model=SlackSyncResponse)
async def sync_workspace(
    workspace_id: UUID,
    sync_request: SlackSyncRequest,
    background_tasks: BackgroundTasks,
    org_id: UUID = Depends(get_org_id),
    db: Session = Depends(get_db)
):
    """Synchronize workspace content"""
    try:
        # Check permissions
        require(db, org_id, "slack:write")
        
        # Get workspace
        workspace = SlackWorkspaceService.get_workspace(db, org_id, workspace_id)
        
        if not workspace:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Workspace not found"
            )
        
        # Start sync in background
        sync_id = uuid4()
        
        async def run_sync():
            try:
                if sync_request.sync_type == SyncType.INITIAL or sync_request.force_full:
                    results = await SlackSyncService.sync_workspace_channels(
                        db=db,
                        workspace=workspace,
                        channel_ids=sync_request.channel_ids,
                        force_full=sync_request.force_full
                    )
                else:
                    await SlackSyncService.sync_incremental(
                        db=db,
                        workspace=workspace
                    )
            except Exception as e:
                print(f"Sync failed: {e}")
        
        background_tasks.add_task(run_sync)
        
        # Create sync state
        sync_state = SlackSyncService.create_sync_state(
            db=db,
            workspace_id=workspace_id,
            resource_type="workspace",
            resource_id=None,
            sync_type=sync_request.sync_type,
            items_total=0
        )
        
        return SlackSyncResponse(
            sync_id=sync_state.id,
            workspace_id=workspace_id,
            sync_type=sync_request.sync_type,
            sync_status=sync_state.sync_status,
            items_processed=sync_state.items_processed,
            items_total=sync_state.items_total,
            started_at=sync_state.started_at,
            completed_at=sync_state.completed_at
        )
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to start sync: {str(e)}"
        )


@router.get("/sync/{sync_id}", response_model=SlackSyncStatusResponse)
async def get_sync_status(
    sync_id: UUID,
    org_id: UUID = Depends(get_org_id),
    db: Session = Depends(get_db)
):
    """Get synchronization status"""
    try:
        # Check permissions
        require(db, org_id, "slack:read")
        
        # Get sync state
        sync_state = db.execute(
            select(SlackSyncState).where(
                and_(
                    SlackSyncState.id == sync_id,
                    SlackSyncState.org_id == org_id
                )
            )
        ).scalar_one_or_none()
        
        if not sync_state:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Sync not found"
            )
        
        # Calculate progress percentage
        progress_percentage = 0.0
        if sync_state.items_total > 0:
            progress_percentage = (sync_state.items_processed / sync_state.items_total) * 100
        
        return SlackSyncStatusResponse(
            sync_id=sync_state.id,
            workspace_id=sync_state.workspace_id,
            resource_type=sync_state.resource_type,
            resource_id=sync_state.resource_id,
            sync_type=sync_state.sync_type,
            sync_status=sync_state.sync_status,
            items_processed=sync_state.items_processed,
            items_total=sync_state.items_total,
            progress_percentage=progress_percentage,
            started_at=sync_state.started_at,
            completed_at=sync_state.completed_at,
            error_message=sync_state.error_message,
            metadata=sync_state.metadata
        )
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to get sync status: {str(e)}"
        )


@router.get("/workspaces/{workspace_id}/sync", response_model=SlackSyncListResponse)
async def list_syncs(
    workspace_id: UUID,
    org_id: UUID = Depends(get_org_id),
    page: int = 1,
    page_size: int = 50,
    db: Session = Depends(get_db)
):
    """List synchronization operations"""
    try:
        # Check permissions
        require(db, org_id, "slack:read")
        
        # Get sync states
        sync_states = db.execute(
            select(SlackSyncState).where(
                and_(
                    SlackSyncState.workspace_id == workspace_id,
                    SlackSyncState.org_id == org_id
                )
            ).order_by(SlackSyncState.started_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).scalars().all()
        
        # Get total count
        total = db.execute(
            select(func.count(SlackSyncState.id)).where(
                and_(
                    SlackSyncState.workspace_id == workspace_id,
                    SlackSyncState.org_id == org_id
                )
            )
        ).scalar()
        
        return SlackSyncListResponse(
            syncs=[
                SlackSyncStatusResponse(
                    sync_id=sync.id,
                    workspace_id=sync.workspace_id,
                    resource_type=sync.resource_type,
                    resource_id=sync.resource_id,
                    sync_type=sync.sync_type,
                    sync_status=sync.sync_status,
                    items_processed=sync.items_processed,
                    items_total=sync.items_total,
                    progress_percentage=(sync.items_processed / sync.items_total * 100) if sync.items_total > 0 else 0.0,
                    started_at=sync.started_at,
                    completed_at=sync.completed_at,
                    error_message=sync.error_message,
                    metadata=sync.metadata
                )
                for sync in sync_states
            ],
            total=total,
            page=page,
            page_size=page_size
        )
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to list syncs: {str(e)}"
        )


# Metrics Routes
@router.get("/metrics", response_model=SlackMetricsResponse)
async def get_metrics(
    org_id: UUID = Depends(get_org_id),
    db: Session = Depends(get_db)
):
    """Get connector metrics"""
    try:
        # Check permissions
        require(db, org_id, "slack:read")
        
        # Get connector metrics
        connector_metrics = SlackWorkspaceService.get_connector_metrics(db, org_id)
        
        return SlackMetricsResponse(
            org_id=org_id,
            workspace_metrics=[],
            sync_metrics=[],
            connector_metrics=connector_metrics,
            generated_at=datetime.utcnow()
        )
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to get metrics: {str(e)}"
        )


# Events Routes
@router.post("/events")
async def handle_slack_event(
    request: Request,
    db: Session = Depends(get_db)
):
    """Handle Slack Events API webhook"""
    try:
        # Parse request body
        if request.headers.get("content-type") == "application/x-www-form-urlencoded":
            form_data = await request.form()
            event_data = dict(form_data)
        else:
            event_data = await request.json()
        
        # Handle URL verification
        if event_data.get("type") == "url_verification":
            verification_request = SlackEventVerificationRequest(**event_data)
            
            if SlackEventsService.verify_webhook_url(verification_request):
                return {"challenge": verification_request.challenge}
            else:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Invalid verification token"
                )
        
        # Handle event callback
        if event_data.get("type") == "event_callback":
            callback_request = SlackEventCallbackRequest(**event_data)
            success = await SlackEventsService.handle_event_callback(
                db=db,
                request=callback_request
            )
            
            if success:
                return {"status": "ok"}
            else:
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail="Failed to process event"
                )
        
        return {"status": "ok"}
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to handle event: {str(e)}"
        )


# Add missing imports
from uuid import uuid4
from sqlalchemy import and_, func