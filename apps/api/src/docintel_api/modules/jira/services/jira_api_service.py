"""
Jira API Service - Core Jira API client with rate limiting

Service for interacting with Jira Cloud API including projects,
boards, issues, comments, attachments, and worklogs.
"""

import asyncio
import time
from typing import Optional, List, Dict, Any, AsyncIterator
from datetime import datetime
from uuid import UUID
import httpx
from sqlalchemy.orm import Session
from sqlalchemy import select

from docintel_api.modules.jira.models import JiraWorkspace
from docintel_api.modules.jira.services.jira_oauth_service import JiraOAuthService


class JiraRateLimiter:
    """Rate limiter for Jira API requests"""
    
    def __init__(self, requests_per_second: int = 10):
        self.requests_per_second = requests_per_second
        self.tokens = requests_per_second
        self.last_update = time.time()
        self.lock = asyncio.Lock()
    
    async def acquire(self):
        """Acquire a token from the rate limiter"""
        async with self.lock:
            now = time.time()
            elapsed = now - self.last_update
            
            # Add tokens based on elapsed time
            self.tokens = min(
                self.requests_per_second,
                self.tokens + elapsed * self.requests_per_second
            )
            
            if self.tokens < 1:
                # Wait for tokens to be available
                sleep_time = (1 - self.tokens) / self.requests_per_second
                await asyncio.sleep(sleep_time)
                self.tokens = 0
            else:
                self.tokens -= 1
            
            self.last_update = time.time()


class JiraAPIService:
    """Service for Jira API operations"""
    
    def __init__(self, db: Session, workspace_id: UUID):
        self.db = db
        self.workspace_id = workspace_id
        self.oauth_service = JiraOAuthService(db)
        self.rate_limiter = JiraRateLimiter(requests_per_second=10)
        self._base_url = None
        self._access_token = None
        self._client = None
    
    async def _get_api_client(self) -> httpx.AsyncClient:
        """Get or create HTTP client with fresh access token"""
        if self._client is None or self._access_token is None:
            await self._refresh_client()
        
        return self._client
    
    async def _refresh_client(self):
        """Refresh HTTP client with new access token"""
        workspace = self.db.execute(
            select(JiraWorkspace).where(JiraWorkspace.id == self.workspace_id)
        ).scalar_one_or_none()
        
        if not workspace:
            raise ValueError("Workspace not found")
        
        # Check if token needs refresh
        if workspace.token_expires_at and workspace.token_expires_at <= datetime.utcnow():
            await self.oauth_service.refresh_access_token(self.workspace_id)
            self.db.refresh(workspace)
        
        # Get base URL from workspace
        self._base_url = workspace.workspace_url.rstrip('/')
        if not self._base_url.startswith('https://'):
            self._base_url = f"https://{self._base_url}"
        
        # Get access token
        self._access_token = self.oauth_service.get_access_token(self.workspace_id)
        
        # Create HTTP client
        self._client = httpx.AsyncClient(
            base_url=self._base_url,
            headers={
                "Authorization": f"Bearer {self._access_token}",
                "Accept": "application/json",
                "Content-Type": "application/json"
            },
            timeout=30.0
        )
    
    async def _make_request(
        self, 
        method: str, 
        endpoint: str, 
        params: Optional[Dict[str, Any]] = None,
        json_data: Optional[Dict[str, Any]] = None,
        retry_count: int = 3
    ) -> Dict[str, Any]:
        """Make rate-limited API request with retry logic"""
        await self.rate_limiter.acquire()
        
        client = await self._get_api_client()
        
        for attempt in range(retry_count):
            try:
                response = await client.request(
                    method,
                    endpoint,
                    params=params,
                    json=json_data
                )
                response.raise_for_status()
                return response.json()
            
            except httpx.HTTPStatusError as e:
                if e.response.status_code == 401 and attempt < retry_count - 1:
                    # Token expired, refresh and retry
                    await self._refresh_client()
                    continue
                elif e.response.status_code == 429:
                    # Rate limited, wait and retry
                    retry_after = int(e.response.headers.get('Retry-After', 5))
                    await asyncio.sleep(retry_after)
                    continue
                else:
                    raise
            
            except httpx.RequestError:
                if attempt < retry_count - 1:
                    await asyncio.sleep(2 ** attempt)  # Exponential backoff
                    continue
                else:
                    raise
    
    async def get_projects(
        self, 
        start_at: int = 0, 
        max_results: int = 50
    ) -> Dict[str, Any]:
        """
        Get all accessible projects
        
        Args:
            start_at: Pagination start
            max_results: Maximum results per page
            
        Returns:
            Projects data
        """
        return await self._make_request(
            "GET",
            "/rest/api/3/project/search",
            params={
                "startAt": start_at,
                "maxResults": max_results
            }
        )
    
    async def get_project(self, project_id_or_key: str) -> Dict[str, Any]:
        """
        Get project details
        
        Args:
            project_id_or_key: Project ID or key
            
        Returns:
            Project data
        """
        return await self._make_request(
            "GET",
            f"/rest/api/3/project/{project_id_or_key}"
        )
    
    async def get_boards(
        self,
        project_key: Optional[str] = None,
        board_type: Optional[str] = None,
        start_at: int = 0,
        max_results: int = 50
    ) -> Dict[str, Any]:
        """
        Get boards
        
        Args:
            project_key: Filter by project key
            board_type: Filter by board type (scrum/kanban)
            start_at: Pagination start
            max_results: Maximum results per page
            
        Returns:
            Boards data
        """
        params = {
            "startAt": start_at,
            "maxResults": max_results
        }
        
        if project_key:
            params["projectKeyOrId"] = project_key
        
        if board_type:
            params["type"] = board_type
        
        return await self._make_request(
            "GET",
            "/rest/agile/1.0/board",
            params=params
        )
    
    async def get_board(self, board_id: str) -> Dict[str, Any]:
        """
        Get board details
        
        Args:
            board_id: Board ID
            
        Returns:
            Board data
        """
        return await self._make_request(
            "GET",
            f"/rest/agile/1.0/board/{board_id}"
        )
    
    async def get_board_issues(
        self,
        board_id: str,
        start_at: int = 0,
        max_results: int = 50
    ) -> Dict[str, Any]:
        """
        Get issues for a board
        
        Args:
            board_id: Board ID
            start_at: Pagination start
            max_results: Maximum results per page
            
        Returns:
            Board issues data
        """
        return await self._make_request(
            "GET",
            f"/rest/agile/1.0/board/{board_id}/issue",
            params={
                "startAt": start_at,
                "maxResults": max_results
            }
        )
    
    async def search_issues(
        self,
        jql: str,
        start_at: int = 0,
        max_results: int = 50,
        fields: Optional[List[str]] = None,
        expand: Optional[List[str]] = None
    ) -> Dict[str, Any]:
        """
        Search issues with JQL
        
        Args:
            jql: JQL query string
            start_at: Pagination start
            max_results: Maximum results per page
            fields: Fields to include
            expand: Fields to expand
            
        Returns:
            Search results data
        """
        params = {
            "jql": jql,
            "startAt": start_at,
            "maxResults": max_results
        }
        
        if fields:
            params["fields"] = ",".join(fields)
        
        if expand:
            params["expand"] = ",".join(expand)
        
        return await self._make_request(
            "POST",
            "/rest/api/3/search",
            json_data={"jql": jql, "startAt": start_at, "maxResults": max_results}
        )
    
    async def get_issue(
        self,
        issue_id_or_key: str,
        fields: Optional[List[str]] = None,
        expand: Optional[List[str]] = None
    ) -> Dict[str, Any]:
        """
        Get issue details
        
        Args:
            issue_id_or_key: Issue ID or key
            fields: Fields to include
            expand: Fields to expand
            
        Returns:
            Issue data
        """
        params = {}
        
        if fields:
            params["fields"] = ",".join(fields)
        
        if expand:
            params["expand"] = ",".join(expand)
        
        return await self._make_request(
            "GET",
            f"/rest/api/3/issue/{issue_id_or_key}",
            params=params
        )
    
    async def get_issue_comments(
        self,
        issue_id_or_key: str,
        start_at: int = 0,
        max_results: int = 50
    ) -> Dict[str, Any]:
        """
        Get issue comments
        
        Args:
            issue_id_or_key: Issue ID or key
            start_at: Pagination start
            max_results: Maximum results per page
            
        Returns:
            Comments data
        """
        return await self._make_request(
            "GET",
            f"/rest/api/3/issue/{issue_id_or_key}/comment",
            params={
                "startAt": start_at,
                "maxResults": max_results
            }
        )
    
    async def get_issue_attachments(
        self,
        issue_id_or_key: str
    ) -> List[Dict[str, Any]]:
        """
        Get issue attachments
        
        Args:
            issue_id_or_key: Issue ID or key
            
        Returns:
            Attachments data
        """
        issue = await self.get_issue(
            issue_id_or_key,
            fields=["id", "key", "fields.attachment"]
        )
        
        return issue.get("fields", {}).get("attachment", [])
    
    async def download_attachment(
        self,
        attachment_id: str
    ) -> bytes:
        """
        Download attachment content
        
        Args:
            attachment_id: Attachment ID
            
        Returns:
            Attachment content as bytes
        """
        client = await self._get_api_client()
        
        response = await client.get(f"/rest/api/3/attachment/content/{attachment_id}")
        response.raise_for_status()
        
        return response.content
    
    async def get_issue_worklogs(
        self,
        issue_id_or_key: str,
        start_at: int = 0,
        max_results: int = 50
    ) -> Dict[str, Any]:
        """
        Get issue worklogs
        
        Args:
            issue_id_or_key: Issue ID or key
            start_at: Pagination start
            max_results: Maximum results per page
            
        Returns:
            Worklogs data
        """
        return await self._make_request(
            "GET",
            f"/rest/api/3/issue/{issue_id_or_key}/worklog",
            params={
                "startAt": start_at,
                "maxResults": max_results
            }
        )
    
    async def get_users(
        self,
        start_at: int = 0,
        max_results: int = 50
    ) -> Dict[str, Any]:
        """
        Get users
        
        Args:
            start_at: Pagination start
            max_results: Maximum results per page
            
        Returns:
            Users data
        """
        return await self._make_request(
            "GET",
            "/rest/api/3/users/search",
            params={
                "startAt": start_at,
                "maxResults": max_results
            }
        )
    
    async def get_user(self, account_id: str) -> Dict[str, Any]:
        """
        Get user details
        
        Args:
            account_id: User account ID
            
        Returns:
            User data
        """
        return await self._make_request(
            "GET",
            "/rest/api/3/user",
            params={"accountId": account_id}
        )
    
    async def register_webhook(self, webhook_url: str, events: List[str]) -> Dict[str, Any]:
        """
        Register webhook for events
        
        Args:
            webhook_url: Webhook URL
            events: List of events to subscribe to
            
        Returns:
            Webhook registration data
        """
        return await self._make_request(
            "POST",
            "/rest/webhooks/1.0/webhook",
            json_data={
                "url": webhook_url,
                "events": events,
                "filters": {"issue-related-events-section": ""}
            }
        )
    
    async def unregister_webhook(self, webhook_id: str) -> None:
        """
        Unregister webhook
        
        Args:
            webhook_id: Webhook ID to remove
        """
        await self._make_request(
            "DELETE",
            f"/rest/webhooks/1.0/webhook/{webhook_id}"
        )
    
    async def close(self):
        """Close HTTP client"""
        if self._client:
            await self._client.aclose()
            self._client = None
    
    async def __aenter__(self):
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.close()
    
    async def iter_projects(
        self, 
        batch_size: int = 50
    ) -> AsyncIterator[List[Dict[str, Any]]]:
        """
        Iterate through all projects
        
        Args:
            batch_size: Number of projects per batch
            
        Yields:
            Batches of projects
        """
        start_at = 0
        
        while True:
            result = await self.get_projects(start_at, batch_size)
            projects = result.get("values", [])
            
            if not projects:
                break
            
            yield projects
            
            if len(projects) < batch_size:
                break
            
            start_at += batch_size
    
    async def iter_issues(
        self,
        jql: str,
        batch_size: int = 50,
        fields: Optional[List[str]] = None
    ) -> AsyncIterator[List[Dict[str, Any]]]:
        """
        Iterate through issues matching JQL
        
        Args:
            jql: JQL query
            batch_size: Number of issues per batch
            fields: Fields to include
            
        Yields:
            Batches of issues
        """
        start_at = 0
        
        while True:
            result = await self.search_issues(jql, start_at, batch_size, fields)
            issues = result.get("issues", [])
            
            if not issues:
                break
            
            yield issues
            
            if len(issues) < batch_size:
                break
            
            start_at += batch_size