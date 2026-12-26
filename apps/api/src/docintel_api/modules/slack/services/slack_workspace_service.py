"""
Slack Workspace Service - Workspace management and metrics

Service for managing Slack workspaces, listing, updating, and disconnecting.
"""

from typing import Optional, List, Dict, Any, Tuple
from uuid import UUID
from datetime import datetime
from sqlalchemy.orm import Session
from sqlalchemy import select, func, and_, or_, update

from docintel_api.modules.slack.models import (
    SlackWorkspace, SlackChannel, SlackMessage, SlackAttachment, SlackUser
)
from docintel_api.modules.slack.schemas import SlackWorkspaceUpdate, SyncStatus
from docintel_api.modules.audit.service import emit_audit_log


class SlackWorkspaceService:
    """Service for managing Slack workspaces"""
    
    @staticmethod
    def get_workspace(db: Session, org_id: UUID, workspace_id: UUID) -> Optional[SlackWorkspace]:
        """Get workspace by ID"""
        return db.execute(
            select(SlackWorkspace).where(
                and_(
                    SlackWorkspace.id == workspace_id,
                    SlackWorkspace.org_id == org_id
                )
            )
        ).scalar_one_or_none()
    
    @staticmethod
    def list_workspaces(
        db: Session,
        org_id: UUID,
        is_active: Optional[bool] = None,
        page: int = 1,
        page_size: int = 50
    ) -> Tuple[List[SlackWorkspace], int]:
        """List workspaces for organization"""
        query = select(SlackWorkspace).where(SlackWorkspace.org_id == org_id)
        
        if is_active is not None:
            query = query.where(SlackWorkspace.is_active == is_active)
        
        query = query.order_by(SlackWorkspace.created_at.desc())
        
        # Get total count
        total = db.execute(
            select(func.count(SlackWorkspace.id)).where(SlackWorkspace.org_id == org_id)
        ).scalar()
        
        # Apply pagination
        offset = (page - 1) * page_size
        workspaces = db.execute(
            query.offset(offset).limit(page_size)
        ).scalars().all()
        
        return workspaces, total
    
    @staticmethod
    def update_workspace(
        db: Session,
        org_id: UUID,
        workspace_id: UUID,
        update_data: SlackWorkspaceUpdate
    ) -> Optional[SlackWorkspace]:
        """Update workspace settings"""
        workspace = SlackWorkspaceService.get_workspace(db, org_id, workspace_id)
        
        if not workspace:
            return None
        
        update_dict = update_data.dict(exclude_unset=True)
        
        for field, value in update_dict.items():
            setattr(workspace, field, value)
        
        workspace.updated_at = datetime.utcnow()
        db.commit()
        db.refresh(workspace)
        
        return workspace
    
    @staticmethod
    def disconnect_workspace(db: Session, org_id: UUID, workspace_id: UUID) -> bool:
        """Disconnect and deactivate workspace"""
        workspace = SlackWorkspaceService.get_workspace(db, org_id, workspace_id)
        
        if not workspace:
            return False
        
        workspace.is_active = False
        workspace.connection_status = "disconnected"
        workspace.updated_at = datetime.utcnow()
        db.commit()
        
        # Emit audit log
        emit_audit_log(
            db=db,
            org_id=org_id,
            action="slack.workspace.disconnected",
            resource_type="slack_workspace",
            resource_id=str(workspace.id),
            details={
                "workspace_id": workspace.workspace_id,
                "workspace_name": workspace.workspace_name
            },
            performed_by=org_id
        )
        
        return True
    
    @staticmethod
    def get_workspace_metrics(db: Session, org_id: UUID, workspace_id: UUID) -> Optional[Dict[str, Any]]:
        """Get workspace metrics"""
        workspace = SlackWorkspaceService.get_workspace(db, org_id, workspace_id)
        
        if not workspace:
            return None
        
        # Get channel metrics
        total_channels = db.execute(
            select(func.count(SlackChannel.id)).where(
                and_(
                    SlackChannel.workspace_id == workspace_id,
                    SlackChannel.org_id == org_id
                )
            )
        ).scalar()
        
        selected_channels = db.execute(
            select(func.count(SlackChannel.id)).where(
                and_(
                    SlackChannel.workspace_id == workspace_id,
                    SlackChannel.org_id == org_id,
                    SlackChannel.is_selected == True
                )
            )
        ).scalar()
        
        # Get message metrics
        total_messages = db.execute(
            select(func.count(SlackMessage.id)).where(
                and_(
                    SlackMessage.workspace_id == workspace_id,
                    SlackMessage.org_id == org_id
                )
            )
        ).scalar()
        
        # Get file metrics
        total_attachments = db.execute(
            select(func.count(SlackAttachment.id)).where(
                and_(
                    SlackAttachment.workspace_id == workspace_id,
                    SlackAttachment.org_id == org_id
                )
            )
        ).scalar()
        
        # Get user metrics
        total_users = db.execute(
            select(func.count(SlackUser.id)).where(
                and_(
                    SlackUser.workspace_id == workspace_id,
                    SlackUser.org_id == org_id
                )
            )
        ).scalar()
        
        return {
            "workspace_id": workspace.workspace_id,
            "workspace_name": workspace.workspace_name,
            "channels_indexed": total_channels,
            "channels_selected": selected_channels,
            "total_messages": total_messages,
            "total_attachments": total_attachments,
            "total_users": total_users,
            "last_sync_at": workspace.last_sync_at,
            "sync_status": workspace.last_sync_status,
            "connection_status": workspace.connection_status
        }
    
    @staticmethod
    def get_connector_metrics(db: Session, org_id: UUID) -> Dict[str, Any]:
        """Get overall connector metrics for organization"""
        # Get workspace metrics
        total_workspaces = db.execute(
            select(func.count(SlackWorkspace.id)).where(
                and_(
                    SlackWorkspace.org_id == org_id
                )
            )
        ).scalar()
        
        active_workspaces = db.execute(
            select(func.count(SlackWorkspace.id)).where(
                and_(
                    SlackWorkspace.org_id == org_id,
                    SlackWorkspace.is_active == True
                )
            )
        ).scalar()
        
        # Get channel metrics
        total_channels = db.execute(
            select(func.count(SlackChannel.id)).where(
                SlackChannel.org_id == org_id
            )
        ).scalar()
        
        selected_channels = db.execute(
            select(func.count(SlackChannel.id)).where(
                and_(
                    SlackChannel.org_id == org_id,
                    SlackChannel.is_selected == True
                )
            )
        ).scalar()
        
        # Get message metrics
        total_messages = db.execute(
            select(func.count(SlackMessage.id)).where(
                SlackMessage.org_id == org_id
            )
        ).scalar()
        
        # Get attachment metrics
        total_attachments = db.execute(
            select(func.count(SlackAttachment.id)).where(
                SlackAttachment.org_id == org_id
            )
        ).scalar()
        
        # Get user metrics
        total_users = db.execute(
            select(func.count(SlackUser.id)).where(
                SlackUser.org_id == org_id
            )
        ).scalar()
        
        return {
            "org_id": str(org_id),
            "total_workspaces": total_workspaces,
            "active_workspaces": active_workspaces,
            "total_channels": total_channels,
            "selected_channels": selected_channels,
            "total_messages": total_messages,
            "total_attachments": total_attachments,
            "total_users": total_users
        }