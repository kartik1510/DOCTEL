"""
Jira Project Service - Project discovery and management

Service for discovering and managing Jira projects.
"""

from typing import Optional, List, Dict, Any
from datetime import datetime
from uuid import UUID
from sqlalchemy.orm import Session
from sqlalchemy import select, and_

from docintel_api.modules.jira.models import JiraWorkspace, JiraProject
from docintel_api.modules.jira.services.jira_api_service import JiraAPIService
from docintel_api.modules.audit.service import emit_audit_log


class JiraProjectService:
    """Service for Jira project operations"""
    
    def __init__(self, db: Session, workspace_id: UUID):
        self.db = db
        self.workspace_id = workspace_id
        self.workspace = self._get_workspace()
    
    def _get_workspace(self) -> JiraWorkspace:
        """Get workspace record"""
        workspace = self.db.get(JiraWorkspace, self.workspace_id)
        if not workspace:
            raise ValueError("Workspace not found")
        return workspace
    
    async def discover_projects(self) -> List[JiraProject]:
        """
        Discover all accessible projects
        
        Returns:
            List of discovered projects
        """
        api_service = JiraAPIService(self.db, self.workspace_id)
        projects = []
        
        try:
            async for project_batch in api_service.iter_projects(batch_size=50):
                for project_data in project_batch:
                    project = await self._sync_project_data(project_data)
                    if project:
                        projects.append(project)
            
            self.db.commit()
            
            await emit_audit_log(
                self.db,
                action="jira_projects_discovered",
                resource_type="jira_workspace",
                resource_id=str(self.workspace_id),
                details={"projects_count": len(projects)}
            )
            
        finally:
            await api_service.close()
        
        return projects
    
    async def _sync_project_data(self, project_data: Dict[str, Any]) -> Optional[JiraProject]:
        """
        Sync project data from API
        
        Args:
            project_data: Project data from Jira API
            
        Returns:
            Created or updated project
        """
        # Check if project exists
        existing_project = self.db.execute(
            select(JiraProject).where(
                JiraProject.workspace_id == self.workspace_id,
                JiraProject.project_id == str(project_data.get("id"))
            )
        ).scalar_one_or_none()
        
        project_data_dict = {
            "org_id": self.workspace.org_id,
            "workspace_id": self.workspace_id,
            "project_id": str(project_data.get("id")),
            "project_key": project_data.get("key"),
            "project_name": project_data.get("name"),
            "description": project_data.get("description"),
            "project_type_key": project_data.get("projectTypeKey"),
            "url": project_data.get("self"),
            "avatar_url": project_data.get("avatarUrls", {}).get("48x48"),
            "lead_account_id": project_data.get("lead", {}).get("accountId"),
            "lead_name": project_data.get("lead", {}).get("displayName"),
            "lead_email": project_data.get("lead", {}).get("emailAddress"),
            "insight": {
                "category": project_data.get("style"),
                "is_private": project_data.get("isPrivate", False)
            }
        }
        
        if existing_project:
            # Update existing project
            for key, value in project_data_dict.items():
                if key != "project_id" and hasattr(existing_project, key):
                    setattr(existing_project, key, value)
            
            existing_project.updated_at = datetime.utcnow()
            project = existing_project
        else:
            # Create new project
            project = JiraProject(**project_data_dict)
            self.db.add(project)
        
        return project
    
    async def get_project_details(self, project_id: str) -> Optional[Dict[str, Any]]:
        """
        Get detailed project information from Jira API
        
        Args:
            project_id: Project ID or key
            
        Returns:
            Project details
        """
        api_service = JiraAPIService(self.db, self.workspace_id)
        
        try:
            project_data = await api_service.get_project(project_id)
            return project_data
        finally:
            await api_service.close()
    
    async def sync_project(self, project_id: str) -> Optional[JiraProject]:
        """
        Sync a specific project
        
        Args:
            project_id: Project ID or key
            
        Returns:
            Synced project
        """
        project_data = await self.get_project_details(project_id)
        if project_data:
            return await self._sync_project_data(project_data)
        return None
    
    def get_local_project(self, project_id: UUID) -> Optional[JiraProject]:
        """
        Get local project record
        
        Args:
            project_id: Local project ID
            
        Returns:
            Project record
        """
        return self.db.get(JiraProject, project_id)
    
    def get_projects_by_key(self, project_key: str) -> Optional[JiraProject]:
        """
        Get project by key
        
        Args:
            project_key: Project key
            
        Returns:
            Project record
        """
        return self.db.execute(
            select(JiraProject).where(
                JiraProject.workspace_id == self.workspace_id,
                JiraProject.project_key == project_key
            )
        ).scalar_one_or_none()
    
    def list_projects(
        self,
        is_selected: Optional[bool] = None,
        limit: int = 100
    ) -> List[JiraProject]:
        """
        List projects with optional filtering
        
        Args:
            is_selected: Filter by selection status
            limit: Maximum results
            
        Returns:
            List of projects
        """
        query = select(JiraProject).where(
            JiraProject.workspace_id == self.workspace_id
        )
        
        if is_selected is not None:
            query = query.where(JiraProject.is_selected == is_selected)
        
        return self.db.execute(
            query.order_by(JiraProject.project_name).limit(limit)
        ).scalars().all()
    
    def select_projects(self, project_ids: List[UUID]) -> int:
        """
        Select projects for synchronization
        
        Args:
            project_ids: List of project IDs to select
            
        Returns:
            Number of projects selected
        """
        count = 0
        for project_id in project_ids:
            project = self.db.get(JiraProject, project_id)
            if project and project.workspace_id == self.workspace_id:
                project.is_selected = True
                count += 1
        
        self.db.commit()
        return count
    
    def deselect_projects(self, project_ids: List[UUID]) -> int:
        """
        Deselect projects from synchronization
        
        Args:
            project_ids: List of project IDs to deselect
            
        Returns:
            Number of projects deselected
        """
        count = 0
        for project_id in project_ids:
            project = self.db.get(JiraProject, project_id)
            if project and project.workspace_id == self.workspace_id:
                project.is_selected = False
                count += 1
        
        self.db.commit()
        return count


# Convenience functions
async def discover_projects(db: Session, workspace_id: UUID) -> List[JiraProject]:
    """Discover projects for workspace"""
    service = JiraProjectService(db, workspace_id)
    return await service.discover_projects()


async def get_project_details(db: Session, workspace_id: UUID, project_id: str) -> Optional[Dict[str, Any]]:
    """Get project details"""
    service = JiraProjectService(db, workspace_id)
    return await service.get_project_details(project_id)