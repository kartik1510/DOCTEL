"""
Jira Issue Service - Issue management and synchronization

Service for managing Jira issues including comments, attachments, and worklogs.
"""

from typing import Optional, List, Dict, Any
from datetime import datetime
from uuid import UUID
from sqlalchemy.orm import Session
from sqlalchemy import select

from docintel_api.modules.jira.models import (
    JiraWorkspace, JiraProject, JiraBoard, JiraIssue, JiraComment,
    JiraAttachment, JiraWorklog, JiraIssueType, JiraPriority, JiraStatus
)
from docintel_api.modules.jira.services.jira_api_service import JiraAPIService


class JiraIssueService:
    """Service for Jira issue operations"""
    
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
    
    async def search_issues(
        self,
        jql: str,
        start_at: int = 0,
        max_results: int = 50,
        fields: Optional[List[str]] = None
    ) -> Dict[str, Any]:
        """
        Search issues with JQL
        
        Args:
            jql: JQL query string
            start_at: Pagination start
            max_results: Maximum results
            fields: Fields to include
            
        Returns:
            Search results
        """
        api_service = JiraAPIService(self.db, self.workspace_id)
        
        try:
            return await api_service.search_issues(jql, start_at, max_results, fields)
        finally:
            await api_service.close()
    
    async def get_issue_details(
        self,
        issue_id_or_key: str,
        include_comments: bool = False,
        include_attachments: bool = False,
        include_worklogs: bool = False
    ) -> Optional[Dict[str, Any]]:
        """
        Get detailed issue information
        
        Args:
            issue_id_or_key: Issue ID or key
            include_comments: Include comments
            include_attachments: Include attachments
            include_worklogs: Include worklogs
            
        Returns:
            Issue details
        """
        api_service = JiraAPIService(self.db, self.workspace_id)
        
        try:
            expand = []
            if include_comments:
                expand.append("renderedFields")
            
            issue_data = await api_service.get_issue(
                issue_id_or_key,
                expand=expand if expand else None
            )
            
            result = {"issue": issue_data}
            
            if include_comments:
                result["comments"] = await self.get_issue_comments(issue_id_or_key)
            
            if include_attachments:
                result["attachments"] = await self.get_issue_attachments(issue_id_or_key)
            
            if include_worklogs:
                result["worklogs"] = await self.get_issue_worklogs(issue_id_or_key)
            
            return result
            
        finally:
            await api_service.close()
    
    async def sync_issue(self, issue_data: Dict[str, Any]) -> Optional[JiraIssue]:
        """
        Sync issue data from API
        
        Args:
            issue_data: Issue data from Jira API
            
        Returns:
            Created or updated issue
        """
        fields = issue_data.get("fields", {})
        
        # Get project
        project = None
        if "project" in fields:
            project = self.db.execute(
                select(JiraProject).where(
                    JiraProject.workspace_id == self.workspace_id,
                    JiraProject.project_key == fields["project"].get("key")
                )
            ).scalar_one_or_none()
        
        # Map issue type
        issue_type_str = fields.get("issuetype", {}).get("name", "").lower().replace(" ", "_").replace("-", "_")
        issue_type = None
        try:
            issue_type = JiraIssueType(issue_type_str)
        except ValueError:
            # Default to task if unknown type
            issue_type = JiraIssueType.TASK
        
        # Map priority
        priority_str = fields.get("priority", {}).get("name", "").lower()
        priority = None
        try:
            priority = JiraPriority(priority_str)
        except ValueError:
            priority = JiraPriority.MEDIUM
        
        # Map status
        status_str = fields.get("status", {}).get("name", "").lower().replace(" ", "_")
        status = None
        try:
            status = JiraStatus(status_str)
        except ValueError:
            status = JiraStatus.BACKLOG
        
        # Check if issue exists
        existing_issue = self.db.execute(
            select(JiraIssue).where(
                JiraIssue.workspace_id == self.workspace_id,
                JiraIssue.issue_key == issue_data.get("key")
            )
        ).scalar_one_or_none()
        
        issue_data_dict = {
            "org_id": self.workspace.org_id,
            "workspace_id": self.workspace_id,
            "project_id": project.id if project else None,
            "issue_id": str(issue_data.get("id")),
            "issue_key": issue_data.get("key"),
            "summary": fields.get("summary", ""),
            "description": fields.get("description"),
            "issue_type": issue_type,
            "priority": priority,
            "status": status,
            "assignee_account_id": fields.get("assignee", {}).get("accountId"),
            "assignee_name": fields.get("assignee", {}).get("displayName"),
            "assignee_email": fields.get("assignee", {}).get("emailAddress"),
            "reporter_account_id": fields.get("reporter", {}).get("accountId"),
            "reporter_name": fields.get("reporter", {}).get("displayName"),
            "reporter_email": fields.get("reporter", {}).get("emailAddress"),
            "created_date": self._parse_date(fields.get("created")),
            "updated_date": self._parse_date(fields.get("updated")),
            "due_date": self._parse_date(fields.get("duedate")),
            "resolution_date": self._parse_date(fields.get("resolutiondate")),
            "labels": fields.get("labels", []),
            "components": [c.get("name") for c in fields.get("components", [])],
            "custom_fields": self._extract_custom_fields(fields),
            "environment": fields.get("environment"),
            "parent_issue_id": fields.get("parent", {}).get("id"),
            "parent_issue_key": fields.get("parent", {}).get("key"),
            "epic_key": fields.get("customfield_10011"),  # Epic key custom field
            "epic_name": fields.get("customfield_10014"),  # Epic name custom field
            "attachments_count": len(fields.get("attachment", [])),
            "comments_count": fields.get("comment", {}).get("total", 0),
            "worklogs_count": fields.get("worklog", {}).get("total", 0),
            "subtasks_count": len(fields.get("subtasks", [])),
        }
        
        # Handle agile fields
        if "aggregateprogress" in fields:
            total = fields["aggregateprogress"].get("total", 0)
            progress = fields["aggregateprogress"].get("progress", 0)
            issue_data_dict["remaining_estimate"] = (total - progress) / 60  # Convert to minutes
        
        if "timeestimate" in fields:
            issue_data_dict["remaining_estimate"] = fields["timeestimate"] / 60
        
        if "timespent" in fields:
            issue_data_dict["time_spent"] = fields["timespent"] / 60
        
        if "aggregatetimeoriginalestimate" in fields:
            issue_data_dict["original_estimate"] = fields["aggregatetimeoriginalestimate"] / 60
        
        # Story points
        if "customfield_10002" in fields:  # Story points custom field
            try:
                issue_data_dict["story_points"] = float(fields["customfield_10002"])
            except (ValueError, TypeError):
                pass
        
        # Sprint information
        if "sprint" in fields and fields["sprint"]:
            issue_data_dict["sprint_id"] = fields["sprint"].get("id")
            issue_data_dict["sprint_name"] = fields["sprint"].get("name")
        
        if existing_issue:
            # Update existing issue
            for key, value in issue_data_dict.items():
                if key not in ["issue_id", "issue_key"] and hasattr(existing_issue, key):
                    setattr(existing_issue, key, value)
            
            existing_issue.updated_at = datetime.utcnow()
            issue = existing_issue
        else:
            # Create new issue
            issue = JiraIssue(**issue_data_dict)
            self.db.add(issue)
            self.db.flush()  # Get the ID before syncing relations
        
        # Sync comments
        await self._sync_issue_comments(issue, issue_data)
        
        # Sync attachments
        await self._sync_issue_attachments(issue, issue_data)
        
        # Sync worklogs
        await self._sync_issue_worklogs(issue, issue_data)
        
        return issue
    
    def _parse_date(self, date_str: Optional[str]) -> Optional[datetime]:
        """Parse date string to datetime"""
        if not date_str:
            return None
        try:
            return datetime.fromisoformat(date_str.replace('Z', '+00:00'))
        except (ValueError, AttributeError):
            return None
    
    def _extract_custom_fields(self, fields: Dict[str, Any]) -> Dict[str, Any]:
        """Extract custom fields from issue fields"""
        custom_fields = {}
        
        # Common custom field patterns
        for key, value in fields.items():
            if key.startswith("customfield_"):
                custom_fields[key] = value
        
        return custom_fields
    
    async def _sync_issue_comments(self, issue: JiraIssue, issue_data: Dict[str, Any]):
        """Sync issue comments"""
        comment_data = issue_data.get("fields", {}).get("comment", {})
        if not comment_data or "comments" not in comment_data:
            return
        
        for comment_item in comment_data["comments"]:
            existing_comment = self.db.execute(
                select(JiraComment).where(
                    JiraComment.issue_id == issue.id,
                    JiraComment.comment_id == str(comment_item.get("id"))
                )
            ).scalar_one_or_none()
            
            comment_dict = {
                "org_id": issue.org_id,
                "workspace_id": issue.workspace_id,
                "issue_id": issue.id,
                "comment_id": str(comment_item.get("id")),
                "body": comment_item.get("body", ""),
                "author_account_id": comment_item.get("author", {}).get("accountId"),
                "author_name": comment_item.get("author", {}).get("displayName"),
                "author_email": comment_item.get("author", {}).get("emailAddress"),
                "created_date": self._parse_date(comment_item.get("created")),
                "updated_date": self._parse_date(comment_item.get("updated")),
                "is_internal": comment_item.get("visibility", {}).get("type") == "group"
            }
            
            if existing_comment:
                for key, value in comment_dict.items():
                    if key != "comment_id" and hasattr(existing_comment, key):
                        setattr(existing_comment, key, value)
                existing_comment.updated_at = datetime.utcnow()
            else:
                new_comment = JiraComment(**comment_dict)
                self.db.add(new_comment)
        
        # Update comment count
        issue.comments_count = len(comment_data["comments"])
    
    async def _sync_issue_attachments(self, issue: JiraIssue, issue_data: Dict[str, Any]):
        """Sync issue attachments"""
        attachment_data = issue_data.get("fields", {}).get("attachment", [])
        if not attachment_data:
            return
        
        for attachment_item in attachment_data:
            existing_attachment = self.db.execute(
                select(JiraAttachment).where(
                    JiraAttachment.issue_id == issue.id,
                    JiraAttachment.attachment_id == str(attachment_item.get("id"))
                )
            ).scalar_one_or_none()
            
            attachment_dict = {
                "org_id": issue.org_id,
                "workspace_id": issue.workspace_id,
                "issue_id": issue.id,
                "attachment_id": str(attachment_item.get("id")),
                "filename": attachment_item.get("filename"),
                "content_type": attachment_item.get("mimeType"),
                "size": attachment_item.get("size"),
                "url": attachment_item.get("self"),
                "thumbnail_url": attachment_item.get("thumbnail"),
                "author_account_id": attachment_item.get("author", {}).get("accountId"),
                "author_name": attachment_item.get("author", {}).get("displayName"),
                "author_email": attachment_item.get("author", {}).get("emailAddress"),
                "created_date": self._parse_date(attachment_item.get("created"))
            }
            
            if existing_attachment:
                for key, value in attachment_dict.items():
                    if key != "attachment_id" and hasattr(existing_attachment, key):
                        setattr(existing_attachment, key, value)
                existing_attachment.updated_at = datetime.utcnow()
            else:
                new_attachment = JiraAttachment(**attachment_dict)
                self.db.add(new_attachment)
        
        # Update attachment count
        issue.attachments_count = len(attachment_data)
    
    async def _sync_issue_worklogs(self, issue: JiraIssue, issue_data: Dict[str, Any]):
        """Sync issue worklogs"""
        worklog_data = issue_data.get("fields", {}).get("worklog", {})
        if not worklog_data or "worklogs" not in worklog_data:
            return
        
        for worklog_item in worklog_data["worklogs"]:
            existing_worklog = self.db.execute(
                select(JiraWorklog).where(
                    JiraWorklog.issue_id == issue.id,
                    JiraWorklog.worklog_id == str(worklog_item.get("id"))
                )
            ).scalar_one_or_none()
            
            worklog_dict = {
                "org_id": issue.org_id,
                "workspace_id": issue.workspace_id,
                "issue_id": issue.id,
                "worklog_id": str(worklog_item.get("id")),
                "time_spent": worklog_item.get("timeSpent"),
                "time_spent_seconds": worklog_item.get("timeSpentSeconds"),
                "started_date": self._parse_date(worklog_item.get("started")),
                "author_account_id": worklog_item.get("author", {}).get("accountId"),
                "author_name": worklog_item.get("author", {}).get("displayName"),
                "author_email": worklog_item.get("author", {}).get("emailAddress"),
                "comment": worklog_item.get("comment"),
                "created_date": self._parse_date(worklog_item.get("created")),
                "updated_date": self._parse_date(worklog_item.get("updated"))
            }
            
            if existing_worklog:
                for key, value in worklog_dict.items():
                    if key != "worklog_id" and hasattr(existing_worklog, key):
                        setattr(existing_worklog, key, value)
                existing_worklog.updated_at = datetime.utcnow()
            else:
                new_worklog = JiraWorklog(**worklog_dict)
                self.db.add(new_worklog)
        
        # Update worklog count
        issue.worklogs_count = len(worklog_data["worklogs"])
    
    async def get_issue_comments(
        self,
        issue_id_or_key: str,
        start_at: int = 0,
        max_results: int = 50
    ) -> List[Dict[str, Any]]:
        """
        Get issue comments from API
        
        Args:
            issue_id_or_key: Issue ID or key
            start_at: Pagination start
            max_results: Maximum results
            
        Returns:
            List of comments
        """
        api_service = JiraAPIService(self.db, self.workspace_id)
        
        try:
            result = await api_service.get_issue_comments(issue_id_or_key, start_at, max_results)
            return result.get("comments", [])
        finally:
            await api_service.close()
    
    async def get_issue_attachments(self, issue_id_or_key: str) -> List[Dict[str, Any]]:
        """
        Get issue attachments from API
        
        Args:
            issue_id_or_key: Issue ID or key
            
        Returns:
            List of attachments
        """
        api_service = JiraAPIService(self.db, self.workspace_id)
        
        try:
            return await api_service.get_issue_attachments(issue_id_or_key)
        finally:
            await api_service.close()
    
    async def get_issue_worklogs(
        self,
        issue_id_or_key: str,
        start_at: int = 0,
        max_results: int = 50
    ) -> List[Dict[str, Any]]:
        """
        Get issue worklogs from API
        
        Args:
            issue_id_or_key: Issue ID or key
            start_at: Pagination start
            max_results: Maximum results
            
        Returns:
            List of worklogs
        """
        api_service = JiraAPIService(self.db, self.workspace_id)
        
        try:
            result = await api_service.get_issue_worklogs(issue_id_or_key, start_at, max_results)
            return result.get("worklogs", [])
        finally:
            await api_service.close()
    
    def search_local_issues(
        self,
        project_id: Optional[UUID] = None,
        issue_type: Optional[JiraIssueType] = None,
        status: Optional[JiraStatus] = None,
        limit: int = 100
    ) -> List[JiraIssue]:
        """
        Search local issues with filters
        
        Args:
            project_id: Filter by project
            issue_type: Filter by issue type
            status: Filter by status
            limit: Maximum results
            
        Returns:
            List of issues
        """
        query = select(JiraIssue).where(
            JiraIssue.workspace_id == self.workspace_id
        )
        
        if project_id is not None:
            query = query.where(JiraIssue.project_id == project_id)
        
        if issue_type is not None:
            query = query.where(JiraIssue.issue_type == issue_type)
        
        if status is not None:
            query = query.where(JiraIssue.status == status)
        
        return self.db.execute(
            query.order_by(JiraIssue.updated_date.desc()).limit(limit)
        ).scalars().all()


# Convenience functions
async def search_issues(db: Session, workspace_id: UUID, jql: str, **kwargs) -> Dict[str, Any]:
    """Search issues"""
    service = JiraIssueService(db, workspace_id)
    return await service.search_issues(jql, **kwargs)


async def get_issue_details(db: Session, workspace_id: UUID, issue_id_or_key: str, **kwargs) -> Optional[Dict[str, Any]]:
    """Get issue details"""
    service = JiraIssueService(db, workspace_id)
    return await service.get_issue_details(issue_id_or_key, **kwargs)


async def get_issue_comments(db: Session, workspace_id: UUID, issue_id_or_key: str, **kwargs) -> List[Dict[str, Any]]:
    """Get issue comments"""
    service = JiraIssueService(db, workspace_id)
    return await service.get_issue_comments(issue_id_or_key, **kwargs)


async def get_issue_attachments(db: Session, workspace_id: UUID, issue_id_or_key: str) -> List[Dict[str, Any]]:
    """Get issue attachments"""
    service = JiraIssueService(db, workspace_id)
    return await service.get_issue_attachments(issue_id_or_key)


async def get_issue_worklogs(db: Session, workspace_id: UUID, issue_id_or_key: str, **kwargs) -> List[Dict[str, Any]]:
    """Get issue worklogs"""
    service = JiraIssueService(db, workspace_id)
    return await service.get_issue_worklogs(issue_id_or_key, **kwargs)