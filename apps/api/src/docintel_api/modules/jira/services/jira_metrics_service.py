"""
Jira Metrics Service - Metrics collection and reporting

Service for collecting and reporting Jira connector metrics.
"""

from typing import Optional, Dict, Any, List
from datetime import datetime, timedelta
from uuid import UUID
from sqlalchemy.orm import Session
from sqlalchemy import select, func, and_

from docintel_api.modules.jira.models import (
    JiraWorkspace, JiraProject, JiraBoard, JiraIssue, JiraComment,
    JiraAttachment, JiraWorklog, JiraUser, JiraSyncState
)
from docintel_api.modules.jira.schemas import (
    JiraMetricsResponse, JiraWorkspaceMetricsResponse
)


class JiraMetricsService:
    """Service for Jira metrics operations"""
    
    def __init__(self, db: Session):
        self.db = db
    
    def get_connector_metrics(self) -> JiraMetricsResponse:
        """
        Get overall connector metrics
        
        Returns:
            Connector metrics response
        """
        # Workspace metrics
        total_workspaces = self.db.scalar(
            select(func.count(JiraWorkspace.id))
        )
        
        active_workspaces = self.db.scalar(
            select(func.count(JiraWorkspace.id)).where(
                JiraWorkspace.is_active == True
            )
        )
        
        # Project metrics
        total_projects = self.db.scalar(
            select(func.count(JiraProject.id))
        )
        
        selected_projects = self.db.scalar(
            select(func.count(JiraProject.id)).where(
                JiraProject.is_selected == True
            )
        )
        
        # Board metrics
        total_boards = self.db.scalar(
            select(func.count(JiraBoard.id))
        )
        
        selected_boards = self.db.scalar(
            select(func.count(JiraBoard.id)).where(
                JiraBoard.is_selected == True
            )
        )
        
        # Issue metrics
        total_issues = self.db.scalar(
            select(func.count(JiraIssue.id))
        )
        
        synced_issues = self.db.scalar(
            select(func.count(JiraIssue.id)).where(
                JiraIssue.is_synced == True
            )
        )
        
        # Content metrics
        total_comments = self.db.scalar(
            select(func.count(JiraComment.id))
        )
        
        total_attachments = self.db.scalar(
            select(func.count(JiraAttachment.id))
        )
        
        processed_attachments = self.db.scalar(
            select(func.count(JiraAttachment.id)).where(
                JiraAttachment.is_processed == True
            )
        )
        
        total_worklogs = self.db.scalar(
            select(func.count(JiraWorklog.id))
        )
        
        total_users = self.db.scalar(
            select(func.count(JiraUser.id))
        )
        
        # Sync metrics
        active_syncs = self.db.scalar(
            select(func.count(JiraSyncState.id)).where(
                JiraSyncState.status == "in_progress"
            )
        )
        
        successful_syncs = self.db.scalar(
            select(func.count(JiraSyncState.id)).where(
                JiraSyncState.status == "completed"
            )
        )
        
        failed_syncs = self.db.scalar(
            select(func.count(JiraSyncState.id)).where(
                JiraSyncState.status == "failed"
            )
        )
        
        # Calculate average sync duration
        avg_sync_duration = self.db.scalar(
            select(func.avg(
                func.extract(
                    'epoch',
                    JiraSyncState.completed_at - JiraSyncState.started_at
                )
            )
        ).where(
            JiraSyncState.status == "completed",
            JiraSyncState.completed_at.isnot(None)
            )
        )
        
        # Calculate storage used (sum of attachment sizes)
        storage_used = self.db.scalar(
            select(func.sum(JiraAttachment.size)).where(
                JiraAttachment.size.isnot(None)
            )
        )
        
        return JiraMetricsResponse(
            # Workspace metrics
            total_workspaces=total_workspaces or 0,
            active_workspaces=active_workspaces or 0,
            
            # Project metrics
            total_projects=total_projects or 0,
            selected_projects=selected_projects or 0,
            
            # Board metrics
            total_boards=total_boards or 0,
            selected_boards=selected_boards or 0,
            
            # Issue metrics
            total_issues=total_issues or 0,
            synced_issues=synced_issues or 0,
            
            # Content metrics
            total_comments=total_comments or 0,
            total_attachments=total_attachments or 0,
            processed_attachments=processed_attachments or 0,
            total_worklogs=total_worklogs or 0,
            total_users=total_users or 0,
            
            # Sync metrics
            active_syncs=active_syncs or 0,
            successful_syncs=successful_syncs or 0,
            failed_syncs=failed_syncs or 0,
            avg_sync_duration=float(avg_sync_duration) if avg_sync_duration else None,
            
            # Storage metrics
            storage_used=storage_used or 0,
            
            # Timestamp
            generated_at=datetime.utcnow()
        )
    
    def get_workspace_metrics(self, workspace_id: UUID) -> Optional[JiraWorkspaceMetricsResponse]:
        """
        Get metrics for a specific workspace
        
        Args:
            workspace_id: Workspace ID
            
        Returns:
            Workspace metrics response
        """
        workspace = self.db.get(JiraWorkspace, workspace_id)
        if not workspace:
            return None
        
        # Project metrics
        total_projects = self.db.scalar(
            select(func.count(JiraProject.id)).where(
                JiraProject.workspace_id == workspace_id
            )
        )
        
        selected_projects = self.db.scalar(
            select(func.count(JiraProject.id)).where(
                JiraProject.workspace_id == workspace_id,
                JiraProject.is_selected == True
            )
        )
        
        # Board metrics
        total_boards = self.db.scalar(
            select(func.count(JiraBoard.id)).where(
                JiraBoard.workspace_id == workspace_id
            )
        )
        
        selected_boards = self.db.scalar(
            select(func.count(JiraBoard.id)).where(
                JiraBoard.workspace_id == workspace_id,
                JiraBoard.is_selected == True
            )
        )
        
        # Issue metrics
        total_issues = self.db.scalar(
            select(func.count(JiraIssue.id)).where(
                JiraIssue.workspace_id == workspace_id
            )
        )
        
        synced_issues = self.db.scalar(
            select(func.count(JiraIssue.id)).where(
                JiraIssue.workspace_id == workspace_id,
                JiraIssue.is_synced == True
            )
        )
        
        # Content metrics
        total_comments = self.db.scalar(
            select(func.count(JiraComment.id)).where(
                JiraComment.workspace_id == workspace_id
            )
        )
        
        total_attachments = self.db.scalar(
            select(func.count(JiraAttachment.id)).where(
                JiraAttachment.workspace_id == workspace_id
            )
        )
        
        processed_attachments = self.db.scalar(
            select(func.count(JiraAttachment.id)).where(
                JiraAttachment.workspace_id == workspace_id,
                JiraAttachment.is_processed == True
            )
        )
        
        total_worklogs = self.db.scalar(
            select(func.count(JiraWorklog.id)).where(
                JiraWorklog.workspace_id == workspace_id
            )
        )
        
        # Sync metrics
        total_syncs = self.db.scalar(
            select(func.count(JiraSyncState.id)).where(
                JiraSyncState.workspace_id == workspace_id
            )
        )
        
        successful_syncs = self.db.scalar(
            select(func.count(JiraSyncState.id)).where(
                JiraSyncState.workspace_id == workspace_id,
                JiraSyncState.status == "completed"
            )
        )
        
        return JiraWorkspaceMetricsResponse(
            workspace_id=workspace_id,
            workspace_name=workspace.workspace_name,
            
            # Project metrics
            total_projects=total_projects or 0,
            selected_projects=selected_projects or 0,
            
            # Board metrics
            total_boards=total_boards or 0,
            selected_boards=selected_boards or 0,
            
            # Issue metrics
            total_issues=total_issues or 0,
            synced_issues=synced_issues or 0,
            
            # Content metrics
            total_comments=total_comments or 0,
            total_attachments=total_attachments or 0,
            processed_attachments=processed_attachments or 0,
            total_worklogs=total_worklogs or 0,
            
            # Sync metrics
            last_sync_at=workspace.last_sync_at,
            last_sync_status=workspace.last_sync_status,
            total_syncs=total_syncs or 0,
            successful_syncs=successful_syncs or 0,
            
            # Timestamp
            generated_at=datetime.utcnow()
        )
    
    def get_sync_metrics(
        self,
        workspace_id: Optional[UUID] = None,
        hours: int = 24
    ) -> Dict[str, Any]:
        """
        Get sync metrics for a time period
        
        Args:
            workspace_id: Optional workspace ID filter
            hours: Number of hours to look back
            
        Returns:
            Sync metrics
        """
        time_threshold = datetime.utcnow() - timedelta(hours=hours)
        
        # Build query
        query = select(JiraSyncState).where(
            JiraSyncState.started_at >= time_threshold
        )
        
        if workspace_id:
            query = query.where(JiraSyncState.workspace_id == workspace_id)
        
        sync_states = self.db.execute(query).scalars().all()
        
        # Calculate metrics
        total_syncs = len(sync_states)
        successful_syncs = sum(1 for s in sync_states if s.status == "completed")
        failed_syncs = sum(1 for s in sync_states if s.status == "failed")
        in_progress_syncs = sum(1 for s in sync_states if s.status == "in_progress")
        
        # Calculate average duration for completed syncs
        completed_with_duration = [
            s for s in sync_states 
            if s.status == "completed" and s.completed_at
        ]
        
        if completed_with_duration:
            avg_duration = sum(
                (s.completed_at - s.started_at).total_seconds()
                for s in completed_with_duration
            ) / len(completed_with_duration)
        else:
            avg_duration = 0
        
        # Calculate total items synced
        total_issues_synced = sum(s.issues_synced for s in sync_states)
        total_comments_synced = sum(s.comments_synced for s in sync_states)
        total_attachments_synced = sum(s.attachments_synced for s in sync_states)
        
        # Calculate error rate
        error_rate = (failed_syncs / total_syncs * 100) if total_syncs > 0 else 0
        
        return {
            "time_period_hours": hours,
            "total_syncs": total_syncs,
            "successful_syncs": successful_syncs,
            "failed_syncs": failed_syncs,
            "in_progress_syncs": in_progress_syncs,
            "success_rate": (successful_syncs / total_syncs * 100) if total_syncs > 0 else 0,
            "error_rate": error_rate,
            "avg_duration_seconds": avg_duration,
            "total_issues_synced": total_issues_synced,
            "total_comments_synced": total_comments_synced,
            "total_attachments_synced": total_attachments_synced,
            "generated_at": datetime.utcnow().isoformat()
        }
    
    def get_project_metrics(self, project_id: UUID) -> Optional[Dict[str, Any]]:
        """
        Get metrics for a specific project
        
        Args:
            project_id: Project ID
            
        Returns:
            Project metrics
        """
        project = self.db.get(JiraProject, project_id)
        if not project:
            return None
        
        # Issue metrics
        total_issues = self.db.scalar(
            select(func.count(JiraIssue.id)).where(
                JiraIssue.project_id == project_id
            )
        )
        
        # Issues by status
        issues_by_status = {}
        for status in ["backlog", "in_progress", "in_review", "done", "blocked"]:
            count = self.db.scalar(
                select(func.count(JiraIssue.id)).where(
                    JiraIssue.project_id == project_id,
                    JiraIssue.status == status
                )
            )
            issues_by_status[status] = count or 0
        
        # Issues by type
        issues_by_type = {}
        for issue_type in ["story", "bug", "task", "epic", "sub_task"]:
            count = self.db.scalar(
                select(func.count(JiraIssue.id)).where(
                    JiraIssue.project_id == project_id,
                    JiraIssue.issue_type == issue_type
                )
            )
            issues_by_type[issue_type] = count or 0
        
        # Content metrics
        total_comments = self.db.scalar(
            select(func.count(JiraComment.id)).where(
                JiraComment.workspace_id == project.workspace_id
            )
        )
        
        total_attachments = self.db.scalar(
            select(func.count(JiraAttachment.id)).where(
                JiraAttachment.workspace_id == project.workspace_id
            )
        )
        
        return {
            "project_id": str(project_id),
            "project_key": project.project_key,
            "project_name": project.project_name,
            "total_issues": total_issues or 0,
            "issues_by_status": issues_by_status,
            "issues_by_type": issues_by_type,
            "total_comments": total_comments or 0,
            "total_attachments": total_attachments or 0,
            "last_issue_sync_at": project.last_issue_sync_at,
            "is_selected": project.is_selected,
            "sync_enabled": project.sync_enabled,
            "generated_at": datetime.utcnow().isoformat()
        }


# Convenience functions
def get_connector_metrics(db: Session) -> JiraMetricsResponse:
    """Get connector metrics"""
    service = JiraMetricsService(db)
    return service.get_connector_metrics()


def get_workspace_metrics(db: Session, workspace_id: UUID) -> Optional[JiraWorkspaceMetricsResponse]:
    """Get workspace metrics"""
    service = JiraMetricsService(db)
    return service.get_workspace_metrics(workspace_id)


def get_sync_metrics(db: Session, workspace_id: Optional[UUID] = None, hours: int = 24) -> Dict[str, Any]:
    """Get sync metrics"""
    service = JiraMetricsService(db)
    return service.get_sync_metrics(workspace_id, hours)