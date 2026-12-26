"""
Jira Synchronization Service - Initial and incremental synchronization

Service for synchronizing Jira workspaces including projects, boards,
issues, comments, attachments, worklogs, and users.
"""

import asyncio
from typing import Optional, List, Dict, Any
from datetime import datetime, timedelta
from uuid import UUID
from sqlalchemy.orm import Session
from sqlalchemy import select, update, and_

from docintel_api.modules.jira.models import (
    JiraWorkspace, JiraProject, JiraBoard, JiraIssue, JiraComment,
    JiraAttachment, JiraWorklog, JiraUser, JiraSyncState,
    SyncStatus, SyncType
)
from docintel_api.modules.jira.services.jira_api_service import JiraAPIService
from docintel_api.modules.jira.services.jira_project_service import JiraProjectService
from docintel_api.modules.jira.services.jira_board_service import JiraBoardService
from docintel_api.modules.jira.services.jira_issue_service import JiraIssueService
from docintel_api.modules.audit.service import emit_audit_log


class JiraSyncService:
    """Service for Jira synchronization operations"""
    
    def __init__(self, db: Session):
        self.db = db
    
    async def start_initial_sync(
        self,
        workspace_id: UUID,
        project_ids: Optional[List[UUID]] = None,
        full_refresh: bool = False
    ) -> JiraSyncState:
        """
        Start initial synchronization for workspace
        
        Args:
            workspace_id: Workspace ID
            project_ids: Specific projects to sync (None = all selected)
            full_refresh: Force full refresh of all data
            
        Returns:
            Sync state record
        """
        # Create sync state record
        sync_state = JiraSyncState(
            org_id=self._get_org_id(workspace_id),
            workspace_id=workspace_id,
            sync_type=SyncType.INITIAL,
            status=SyncStatus.IN_PROGRESS,
            started_at=datetime.utcnow()
        )
        
        self.db.add(sync_state)
        self.db.commit()
        self.db.refresh(sync_state)
        
        # Start async sync task
        asyncio.create_task(self._run_initial_sync(sync_state.id, project_ids, full_refresh))
        
        return sync_state
    
    async def _run_initial_sync(
        self,
        sync_id: UUID,
        project_ids: Optional[List[UUID]] = None,
        full_refresh: bool = False
    ):
        """Run initial synchronization in background"""
        sync_state = self.db.get(JiraSyncState, sync_id)
        
        try:
            api_service = JiraAPIService(self.db, sync_state.workspace_id)
            
            # Sync projects
            await self._sync_projects(api_service, sync_state, project_ids, full_refresh)
            
            # Sync boards
            await self._sync_boards(api_service, sync_state)
            
            # Sync issues
            await self._sync_issues(api_service, sync_state, full_refresh)
            
            # Update workspace last sync
            workspace = self.db.get(JiraWorkspace, sync_state.workspace_id)
            workspace.last_sync_at = datetime.utcnow()
            workspace.last_sync_status = "completed"
            workspace.error_message = None
            
            # Mark sync as completed
            sync_state.status = SyncStatus.COMPLETED
            sync_state.completed_at = datetime.utcnow()
            sync_state.progress_percentage = 100
            
            await emit_audit_log(
                self.db,
                action="jira_sync_complete",
                resource_type="jira_sync_state",
                resource_id=str(sync_id),
                details={
                    "sync_type": "initial",
                    "workspace_id": str(sync_state.workspace_id),
                    "projects_synced": sync_state.projects_synced,
                    "issues_synced": sync_state.issues_synced
                }
            )
            
        except Exception as e:
            # Mark sync as failed
            sync_state.status = SyncStatus.FAILED
            sync_state.completed_at = datetime.utcnow()
            sync_state.error_message = str(e)
            sync_state.errors_count += 1
            
            # Update workspace error state
            workspace = self.db.get(JiraWorkspace, sync_state.workspace_id)
            workspace.last_sync_status = "failed"
            workspace.error_message = str(e)
            workspace.error_count += 1
            workspace.last_error_at = datetime.utcnow()
            
            await emit_audit_log(
                self.db,
                action="jira_sync_failed",
                resource_type="jira_sync_state",
                resource_id=str(sync_id),
                details={"error": str(e)}
            )
            
        finally:
            self.db.commit()
            await api_service.close()
    
    async def _sync_projects(
        self,
        api_service: JiraAPIService,
        sync_state: JiraSyncState,
        project_ids: Optional[List[UUID]] = None,
        full_refresh: bool = False
    ):
        """Synchronize projects"""
        project_service = JiraProjectService(self.db, sync_state.workspace_id)
        
        if project_ids:
            # Sync specific projects
            for project_id in project_ids:
                project = self.db.get(JiraProject, project_id)
                if project:
                    await project_service.sync_project(project.project_id)
                    sync_state.projects_synced += 1
        else:
            # Sync all selected projects
            selected_projects = self.db.execute(
                select(JiraProject).where(
                    JiraProject.workspace_id == sync_state.workspace_id,
                    JiraProject.is_selected == True
                )
            ).scalars().all()
            
            for project in selected_projects:
                await project_service.sync_project(project.project_id)
                sync_state.projects_synced += 1
        
        self.db.commit()
    
    async def _sync_boards(
        self,
        api_service: JiraAPIService,
        sync_state: JiraSyncState
    ):
        """Synchronize boards"""
        board_service = JiraBoardService(self.db, sync_state.workspace_id)
        
        # Get selected projects
        selected_projects = self.db.execute(
            select(JiraProject).where(
                JiraProject.workspace_id == sync_state.workspace_id,
                JiraProject.is_selected == True
            )
        ).scalars().all()
        
        for project in selected_projects:
            boards = await board_service.discover_boards_for_project(project.project_key)
            sync_state.boards_synced += len(boards)
        
        self.db.commit()
    
    async def _sync_issues(
        self,
        api_service: JiraAPIService,
        sync_state: JiraSyncState,
        full_refresh: bool = False
    ):
        """Synchronize issues"""
        issue_service = JiraIssueService(self.db, sync_state.workspace_id)
        
        # Get selected projects
        selected_projects = self.db.execute(
            select(JiraProject).where(
                JiraProject.workspace_id == sync_state.workspace_id,
                JiraProject.is_selected == True
            )
        ).scalars().all()
        
        total_issues = 0
        synced_issues = 0
        
        for project in selected_projects:
            # Build JQL query for project
            jql = f'project = "{project.project_key}"'
            
            if not full_refresh:
                # Only sync recently updated issues
                updated_since = sync_state.started_at - timedelta(days=30)
                jql += f' AND updated >= "{updated_since.strftime("%Y-%m-%d")}"'
            
            # Get total count first
            search_result = await api_service.search_issues(jql, max_results=0)
            total_issues += search_result.get("total", 0)
            
            sync_state.total_items = (sync_state.total_items or 0) + search_result.get("total", 0)
            
            # Sync issues in batches
            async for issues_batch in api_service.iter_issues(jql, batch_size=50):
                for issue_data in issues_batch:
                    await issue_service.sync_issue(issue_data)
                    synced_issues += 1
                    sync_state.issues_synced += 1
                    sync_state.processed_items += 1
                    
                    # Update progress
                    if sync_state.total_items:
                        sync_state.progress_percentage = int(
                            (sync_state.processed_items / sync_state.total_items) * 100
                        )
                
                self.db.commit()
        
        sync_state.total_items = total_issues
    
    async def start_incremental_sync(
        self,
        workspace_id: UUID,
        hours: int = 24
    ) -> JiraSyncState:
        """
        Start incremental synchronization for workspace
        
        Args:
            workspace_id: Workspace ID
            hours: Number of hours to look back for changes
            
        Returns:
            Sync state record
        """
        # Create sync state record
        sync_state = JiraSyncState(
            org_id=self._get_org_id(workspace_id),
            workspace_id=workspace_id,
            sync_type=SyncType.INCREMENTAL,
            status=SyncStatus.IN_PROGRESS,
            started_at=datetime.utcnow()
        )
        
        self.db.add(sync_state)
        self.db.commit()
        self.db.refresh(sync_state)
        
        # Start async sync task
        asyncio.create_task(self._run_incremental_sync(sync_state.id, hours))
        
        return sync_state
    
    async def _run_incremental_sync(
        self,
        sync_id: UUID,
        hours: int
    ):
        """Run incremental synchronization in background"""
        sync_state = self.db.get(JiraSyncState, sync_id)
        
        try:
            api_service = JiraAPIService(self.db, sync_state.workspace_id)
            issue_service = JiraIssueService(self.db, sync_state.workspace_id)
            
            # Calculate time threshold
            updated_since = datetime.utcnow() - timedelta(hours=hours)
            
            # Get selected projects
            selected_projects = self.db.execute(
                select(JiraProject).where(
                    JiraProject.workspace_id == sync_state.workspace_id,
                    JiraProject.is_selected == True
                )
            ).scalars().all()
            
            total_issues = 0
            
            for project in selected_projects:
                # Build JQL query for recently updated issues
                jql = (
                    f'project = "{project.project_key}" '
                    f'AND updated >= "{updated_since.strftime("%Y-%m-%d %H:%M")}"'
                )
                
                # Get total count
                search_result = await api_service.search_issues(jql, max_results=0)
                total_issues += search_result.get("total", 0)
                
                sync_state.total_items = (sync_state.total_items or 0) + search_result.get("total", 0)
                
                # Sync issues
                async for issues_batch in api_service.iter_issues(jql, batch_size=50):
                    for issue_data in issues_batch:
                        await issue_service.sync_issue(issue_data)
                        sync_state.issues_synced += 1
                        sync_state.processed_items += 1
                        
                        # Update progress
                        if sync_state.total_items:
                            sync_state.progress_percentage = int(
                                (sync_state.processed_items / sync_state.total_items) * 100
                            )
                    
                    self.db.commit()
            
            # Update workspace
            workspace = self.db.get(JiraWorkspace, sync_state.workspace_id)
            workspace.last_sync_at = datetime.utcnow()
            workspace.last_sync_status = "completed"
            workspace.error_message = None
            
            # Mark sync as completed
            sync_state.status = SyncStatus.COMPLETED
            sync_state.completed_at = datetime.utcnow()
            sync_state.progress_percentage = 100
            
            await emit_audit_log(
                self.db,
                action="jira_incremental_sync_complete",
                resource_type="jira_sync_state",
                resource_id=str(sync_id),
                details={
                    "hours": hours,
                    "issues_synced": sync_state.issues_synced
                }
            )
            
        except Exception as e:
            sync_state.status = SyncStatus.FAILED
            sync_state.completed_at = datetime.utcnow()
            sync_state.error_message = str(e)
            sync_state.errors_count += 1
            
            workspace = self.db.get(JiraWorkspace, sync_state.workspace_id)
            workspace.last_sync_status = "failed"
            workspace.error_message = str(e)
            
            await emit_audit_log(
                self.db,
                action="jira_incremental_sync_failed",
                resource_type="jira_sync_state",
                resource_id=str(sync_id),
                details={"error": str(e)}
            )
            
        finally:
            self.db.commit()
            await api_service.close()
    
    def get_sync_status(self, sync_id: UUID) -> Optional[JiraSyncState]:
        """
        Get sync status
        
        Args:
            sync_id: Sync ID
            
        Returns:
            Sync state record
        """
        return self.db.get(JiraSyncState, sync_id)
    
    def get_workspace_syncs(
        self,
        workspace_id: UUID,
        limit: int = 10
    ) -> List[JiraSyncState]:
        """
        Get sync operations for workspace
        
        Args:
            workspace_id: Workspace ID
            limit: Maximum results
            
        Returns:
            List of sync states
        """
        return self.db.execute(
            select(JiraSyncState)
            .where(JiraSyncState.workspace_id == workspace_id)
            .order_by(JiraSyncState.started_at.desc())
            .limit(limit)
        ).scalars().all()
    
    def _get_org_id(self, workspace_id: UUID) -> UUID:
        """Get organization ID for workspace"""
        workspace = self.db.get(JiraWorkspace, workspace_id)
        return workspace.org_id if workspace else None


# Convenience functions
async def start_initial_sync(
    db: Session,
    workspace_id: UUID,
    project_ids: Optional[List[UUID]] = None,
    full_refresh: bool = False
) -> JiraSyncState:
    """Start initial sync"""
    service = JiraSyncService(db)
    return await service.start_initial_sync(workspace_id, project_ids, full_refresh)


async def start_incremental_sync(
    db: Session,
    workspace_id: UUID,
    hours: int = 24
) -> JiraSyncState:
    """Start incremental sync"""
    service = JiraSyncService(db)
    return await service.start_incremental_sync(workspace_id, hours)


def get_sync_status(db: Session, sync_id: UUID) -> Optional[JiraSyncState]:
    """Get sync status"""
    service = JiraSyncService(db)
    return service.get_sync_status(sync_id)