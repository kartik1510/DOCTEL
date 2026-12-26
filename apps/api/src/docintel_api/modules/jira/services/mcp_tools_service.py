"""
Jira MCP Tools Service - MCP tool implementations for Jira

Service exposing Jira functionality through MCP tools for AI agents.
"""

from typing import Optional, List, Dict, Any
from uuid import UUID
from sqlalchemy.orm import Session
from sqlalchemy import select, or_, and_

from docintel_api.modules.jira.models import (
    JiraWorkspace, JiraProject, JiraBoard, JiraIssue, JiraComment,
    JiraIssueType, JiraPriority, JiraStatus, JiraBoardType
)
from docintel_api.modules.jira.services.jira_issue_service import JiraIssueService
from docintel_api.modules.jira.services.jira_project_service import JiraProjectService
from docintel_api.modules.jira.services.jira_board_service import JiraBoardService


class JiraMCPToolsService:
    """Service for Jira MCP tool operations"""
    
    def __init__(self, db: Session, workspace_id: UUID):
        self.db = db
        self.workspace_id = workspace_id
        self.workspace = self._get_workspace()
        self.issue_service = JiraIssueService(db, workspace_id)
        self.project_service = JiraProjectService(db, workspace_id)
        self.board_service = JiraBoardService(db, workspace_id)
    
    def _get_workspace(self) -> JiraWorkspace:
        """Get workspace record"""
        workspace = self.db.get(JiraWorkspace, self.workspace_id)
        if not workspace:
            raise ValueError("Workspace not found")
        return workspace
    
    async def search_issues_mcp(
        self,
        query: str,
        project_keys: Optional[List[str]] = None,
        issue_types: Optional[List[str]] = None,
        statuses: Optional[List[str]] = None,
        limit: int = 10
    ) -> Dict[str, Any]:
        """
        MCP tool: Search Jira issues
        
        Args:
            query: Search query (can be JQL or natural language)
            project_keys: Filter by project keys
            issue_types: Filter by issue types
            statuses: Filter by statuses
            limit: Maximum results
            
        Returns:
            Search results with MCP tool response format
        """
        # Build JQL query from parameters
        jql = self._build_jql_query(query, project_keys, issue_types, statuses)
        
        # Search issues
        search_result = await self.issue_service.search_issues(jql, max_results=limit)
        
        issues = search_result.get("issues", [])
        formatted_results = []
        
        for issue_data in issues:
            fields = issue_data.get("fields", {})
            formatted_issue = {
                "key": issue_data.get("key"),
                "id": issue_data.get("id"),
                "summary": fields.get("summary"),
                "description": fields.get("description"),
                "status": fields.get("status", {}).get("name"),
                "priority": fields.get("priority", {}).get("name"),
                "issue_type": fields.get("issuetype", {}).get("name"),
                "assignee": fields.get("assignee", {}).get("displayName"),
                "reporter": fields.get("reporter", {}).get("displayName"),
                "created": fields.get("created"),
                "updated": fields.get("updated"),
                "project": fields.get("project", {}).get("key"),
                "labels": fields.get("labels", []),
                "components": [c.get("name") for c in fields.get("components", [])],
                "url": issue_data.get("self")
            }
            formatted_results.append(formatted_issue)
        
        return {
            "tool": "search_issues",
            "success": True,
            "data": {
                "total": search_result.get("total", 0),
                "issues": formatted_results,
                "limit": limit,
                "query": jql
            }
        }
    
    def _build_jql_query(
        self,
        query: str,
        project_keys: Optional[List[str]] = None,
        issue_types: Optional[List[str]] = None,
        statuses: Optional[List[str]] = None
    ) -> str:
        """Build JQL query from parameters"""
        jql_parts = []
        
        # Handle natural language query (simplified)
        if query and not query.lower().startswith(("project=", "status=", "type=", "assignee=")):
            # If it's not JQL, search in summary and description
            jql_parts.append(f'text ~ "{query}"')
        else:
            jql_parts.append(query)
        
        # Add project filters
        if project_keys:
            project_filter = " OR ".join([f'project = "{key}"' for key in project_keys])
            jql_parts.append(f"({project_filter})")
        
        # Add issue type filters
        if issue_types:
            type_filter = " OR ".join([f'issuetype = "{t}"' for t in issue_types])
            jql_parts.append(f"({type_filter})")
        
        # Add status filters
        if statuses:
            status_filter = " OR ".join([f'status = "{s}"' for s in statuses])
            jql_parts.append(f"({status_filter})")
        
        return " AND ".join(jql_parts) if jql_parts else "ORDER BY updated DESC"
    
    async def read_issue_mcp(
        self,
        issue_key: str,
        include_comments: bool = True,
        include_attachments: bool = False,
        include_worklogs: bool = False
    ) -> Dict[str, Any]:
        """
        MCP tool: Read Jira issue details
        
        Args:
            issue_key: Issue key
            include_comments: Include comments
            include_attachments: Include attachments metadata
            include_worklogs: Include worklogs
            
        Returns:
            Issue details with MCP tool response format
        """
        issue_details = await self.issue_service.get_issue_details(
            issue_key,
            include_comments,
            include_attachments,
            include_worklogs
        )
        
        if not issue_details:
            return {
                "tool": "read_issue",
                "success": False,
                "error": f"Issue {issue_key} not found"
            }
        
        issue_data = issue_details.get("issue", {})
        fields = issue_data.get("fields", {})
        
        formatted_issue = {
            "key": issue_data.get("key"),
            "id": issue_data.get("id"),
            "summary": fields.get("summary"),
            "description": fields.get("description"),
            "status": fields.get("status", {}).get("name"),
            "priority": fields.get("priority", {}).get("name"),
            "issue_type": fields.get("issuetype", {}).get("name"),
            "assignee": {
                "name": fields.get("assignee", {}).get("displayName"),
                "email": fields.get("assignee", {}).get("emailAddress")
            },
            "reporter": {
                "name": fields.get("reporter", {}).get("displayName"),
                "email": fields.get("reporter", {}).get("emailAddress")
            },
            "created": fields.get("created"),
            "updated": fields.get("updated"),
            "due_date": fields.get("duedate"),
            "resolution_date": fields.get("resolutiondate"),
            "project": {
                "key": fields.get("project", {}).get("key"),
                "name": fields.get("project", {}).get("name")
            },
            "labels": fields.get("labels", []),
            "components": [c.get("name") for c in fields.get("components", [])],
            "attachments_count": len(fields.get("attachment", [])),
            "comments_count": fields.get("comment", {}).get("total", 0),
            "url": issue_data.get("self"),
            "custom_fields": self._extract_custom_fields(fields)
        }
        
        result = {
            "tool": "read_issue",
            "success": True,
            "data": {"issue": formatted_issue}
        }
        
        # Add comments if requested
        if include_comments and "comments" in issue_details:
            result["data"]["comments"] = [
                {
                    "id": c.get("id"),
                    "author": c.get("author", {}).get("displayName"),
                    "body": c.get("body"),
                    "created": c.get("created"),
                    "updated": c.get("updated"),
                    "is_internal": c.get("visibility", {}).get("type") == "group"
                }
                for c in issue_details["comments"]
            ]
        
        # Add attachments if requested
        if include_attachments and "attachments" in issue_details:
            result["data"]["attachments"] = [
                {
                    "id": a.get("id"),
                    "filename": a.get("filename"),
                    "size": a.get("size"),
                    "content_type": a.get("mimeType"),
                    "url": a.get("self")
                }
                for a in issue_details["attachments"]
            ]
        
        # Add worklogs if requested
        if include_worklogs and "worklogs" in issue_details:
            result["data"]["worklogs"] = [
                {
                    "id": w.get("id"),
                    "author": w.get("author", {}).get("displayName"),
                    "time_spent": w.get("timeSpent"),
                    "started": w.get("started"),
                    "comment": w.get("comment")
                }
                for w in issue_details["worklogs"]
            ]
        
        return result
    
    def _extract_custom_fields(self, fields: Dict[str, Any]) -> Dict[str, Any]:
        """Extract custom fields from issue fields"""
        custom_fields = {}
        
        for key, value in fields.items():
            if key.startswith("customfield_"):
                custom_fields[key] = value
        
        return custom_fields
    
    async def read_comments_mcp(
        self,
        issue_key: str,
        limit: int = 50
    ) -> Dict[str, Any]:
        """
        MCP tool: Read Jira issue comments
        
        Args:
            issue_key: Issue key
            limit: Maximum comments
            
        Returns:
            Comments with MCP tool response format
        """
        comments = await self.issue_service.get_issue_comments(issue_key, max_results=limit)
        
        formatted_comments = [
            {
                "id": c.get("id"),
                "author": {
                    "name": c.get("author", {}).get("displayName"),
                    "email": c.get("author", {}).get("emailAddress")
                },
                "body": c.get("body"),
                "created": c.get("created"),
                "updated": c.get("updated"),
                "is_internal": c.get("visibility", {}).get("type") == "group"
            }
            for c in comments
        ]
        
        return {
            "tool": "read_comments",
            "success": True,
            "data": {
                "issue_key": issue_key,
                "comments": formatted_comments,
                "total": len(formatted_comments)
            }
        }
    
    async def search_projects_mcp(
        self,
        query: Optional[str] = None,
        limit: int = 20
    ) -> Dict[str, Any]:
        """
        MCP tool: Search Jira projects
        
        Args:
            query: Search query
            limit: Maximum results
            
        Returns:
            Projects with MCP tool response format
        """
        projects = self.project_service.list_projects(limit=limit)
        
        # Filter by query if provided
        if query:
            projects = [
                p for p in projects
                if query.lower() in p.project_name.lower() or 
                   query.lower() in p.project_key.lower()
            ]
        
        formatted_projects = [
            {
                "id": str(p.id),
                "key": p.project_key,
                "name": p.project_name,
                "description": p.description,
                "type": p.project_type_key,
                "lead": p.lead_name,
                "is_selected": p.is_selected,
                "issue_count": p.issue_count,
                "url": p.url
            }
            for p in projects[:limit]
        ]
        
        return {
            "tool": "search_projects",
            "success": True,
            "data": {
                "projects": formatted_projects,
                "total": len(formatted_projects)
            }
        }
    
    async def list_boards_mcp(
        self,
        project_key: Optional[str] = None,
        board_type: Optional[str] = None,
        limit: int = 20
    ) -> Dict[str, Any]:
        """
        MCP tool: List Jira boards
        
        Args:
            project_key: Filter by project key
            board_type: Filter by board type (scrum/kanban)
            limit: Maximum results
            
        Returns:
            Boards with MCP tool response format
        """
        boards = self.board_service.list_boards(limit=limit)
        
        # Filter by project if provided
        if project_key:
            # This would need join with project table
            pass
        
        # Filter by board type if provided
        if board_type:
            try:
                board_type_enum = JiraBoardType(board_type.lower())
                boards = [b for b in boards if b.board_type == board_type_enum]
            except ValueError:
                pass
        
        formatted_boards = [
            {
                "id": str(b.id),
                "board_id": b.board_id,
                "name": b.board_name,
                "type": b.board_type.value if b.board_type else None,
                "project_id": str(b.project_id) if b.project_id else None,
                "is_selected": b.is_selected,
                "url": b.url
            }
            for b in boards[:limit]
        ]
        
        return {
            "tool": "list_boards",
            "success": True,
            "data": {
                "boards": formatted_boards,
                "total": len(formatted_boards)
            }
        }
    
    async def download_attachment_mcp(
        self,
        attachment_id: str
    ) -> Dict[str, Any]:
        """
        MCP tool: Download Jira attachment
        
        Args:
            attachment_id: Attachment ID
            
        Returns:
            Attachment download information
        """
        # Get attachment record
        attachment = self.db.execute(
            select(JiraAttachment).where(
                JiraAttachment.attachment_id == attachment_id
            )
        ).scalar_one_or_none()
        
        if not attachment:
            return {
                "tool": "download_attachment",
                "success": False,
                "error": f"Attachment {attachment_id} not found"
            }
        
        # In a real implementation, you would download and process the file
        # For now, return metadata
        return {
            "tool": "download_attachment",
            "success": True,
            "data": {
                "attachment_id": attachment_id,
                "filename": attachment.filename,
                "size": attachment.size,
                "content_type": attachment.content_type,
                "download_url": attachment.download_url,
                "document_id": str(attachment.document_id) if attachment.document_id else None,
                "is_processed": attachment.is_processed
            }
        }


# Convenience functions
async def search_issues_mcp(db: Session, workspace_id: UUID, **kwargs) -> Dict[str, Any]:
    """Search issues via MCP"""
    service = JiraMCPToolsService(db, workspace_id)
    return await service.search_issues_mcp(**kwargs)


async def read_issue_mcp(db: Session, workspace_id: UUID, issue_key: str, **kwargs) -> Dict[str, Any]:
    """Read issue via MCP"""
    service = JiraMCPToolsService(db, workspace_id)
    return await service.read_issue_mcp(issue_key, **kwargs)


async def read_comments_mcp(db: Session, workspace_id: UUID, issue_key: str, **kwargs) -> Dict[str, Any]:
    """Read comments via MCP"""
    service = JiraMCPToolsService(db, workspace_id)
    return await service.read_comments_mcp(issue_key, **kwargs)


async def search_projects_mcp(db: Session, workspace_id: UUID, **kwargs) -> Dict[str, Any]:
    """Search projects via MCP"""
    service = JiraMCPToolsService(db, workspace_id)
    return await service.search_projects_mcp(**kwargs)


async def list_boards_mcp(db: Session, workspace_id: UUID, **kwargs) -> Dict[str, Any]:
    """List boards via MCP"""
    service = JiraMCPToolsService(db, workspace_id)
    return await service.list_boards_mcp(**kwargs)