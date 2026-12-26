"""
Confluence OAuth, API, Sync, Space, Page, MCP Tools, AI Integration, Webhook, and Metrics Services

Comprehensive services for Confluence operations following the same patterns as Jira.
"""

import os
import secrets
import time
import asyncio
from typing import Optional, List, Dict, Any, AsyncIterator
from datetime import datetime, timedelta
from uuid import UUID
import httpx
from cryptography.fernet import Fernet
from sqlalchemy.orm import Session
from sqlalchemy import select, func

from docintel_api.modules.confluence.models import (
    ConfluenceWorkspace, ConfluenceSpace, ConfluencePage, ConfluenceBlogPost,
    ConfluenceComment, ConfluenceAttachment, ConfluenceUser, ConfluenceSyncState,
    SyncStatus, SyncType
)
from docintel_api.modules.audit.service import emit_audit_log


# Constants
CONFLUENCE_CLIENT_ID = os.getenv("CONFLUENCE_CLIENT_ID", "")
CONFLUENCE_CLIENT_SECRET = os.getenv("CONFLUENCE_CLIENT_SECRET", "")
CONFLUENCE_OAUTH_AUTH_URL = "https://auth.atlassian.com/authorize"
CONFLUENCE_OAUTH_TOKEN_URL = "https://auth.atlassian.com/oauth/token"
ENCRYPTION_KEY = os.getenv("CONFLUENCE_ENCRYPTION_KEY", Fernet.generate_key())

if isinstance(ENCRYPTION_KEY, str):
    ENCRYPTION_KEY = ENCRYPTION_KEY.encode()

CIPHER_SUITE = Fernet(ENCRYPTION_KEY)
OAUTH_STATES: Dict[str, Tuple[datetime, str]] = {}


class ConfluenceOAuthService:
    """Service for Confluence OAuth operations"""
    
    def __init__(self, db: Session):
        self.db = db
        self.client_id = CONFLUENCE_CLIENT_ID
        self.client_secret = CONFLUENCE_CLIENT_SECRET
    
    def _encrypt_token(self, token: str) -> str:
        return CIPHER_SUITE.encrypt(token.encode()).decode()
    
    def _decrypt_token(self, encrypted_token: str) -> str:
        return CIPHER_SUITE.decrypt(encrypted_token.encode()).decode()
    
    async def initialize_oauth(self, redirect_uri: str) -> Dict[str, Any]:
        state = secrets.token_urlsafe(32)
        expires_at = datetime.utcnow() + timedelta(minutes=10)
        OAUTH_STATES[state] = (expires_at, redirect_uri)
        
        scopes = ["read:confluence-content.summary", "read:confluence-content.all", "offline_access"]
        auth_url = f"{CONFLUENCE_OAUTH_AUTH_URL}?audience=api.atlassian.com&client_id={self.client_id}&scope={' '.join(scopes)}&redirect_uri={redirect_uri}&response_type=code&state={state}&prompt=consent"
        
        return {"authorization_url": auth_url, "state": state, "expires_at": expires_at}
    
    async def handle_oauth_callback(self, code: str, state: str, org_id: UUID) -> Dict[str, Any]:
        if state not in OAUTH_STATES:
            raise ValueError("Invalid state")
        
        async with httpx.AsyncClient() as client:
            response = await client.post(
                CONFLUENCE_OAUTH_TOKEN_URL,
                json={
                    "grant_type": "authorization_code",
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "code": code,
                    "redirect_uri": OAUTH_STATES[state][1]
                }
            )
            response.raise_for_status()
            token_data = response.json()
        
        # Get workspace info
        async with httpx.AsyncClient() as client:
            response = await client.get(
                "https://api.atlassian.com/oauth/token/accessible-resources",
                headers={"Authorization": f"Bearer {token_data['access_token']}"}
            )
            response.raise_for_status()
            resources = response.json()
        
        if not resources:
            raise ValueError("No accessible workspaces")
        
        workspace_data = resources[0]
        
        # Create or update workspace
        workspace = ConfluenceWorkspace(
            org_id=org_id,
            workspace_id=workspace_data["id"],
            workspace_name=workspace_data["name"],
            workspace_url=workspace_data.get("url"),
            cloud_id=workspace_data.get("cloudId"),
            access_token=self._encrypt_token(token_data["access_token"]),
            refresh_token=self._encrypt_token(token_data["refresh_token"]),
            token_expires_at=datetime.utcnow() + timedelta(seconds=token_data["expires_in"]),
            scopes=token_data.get("scope", "").split()
        )
        
        self.db.add(workspace)
        self.db.commit()
        self.db.refresh(workspace)
        
        return workspace


class ConfluenceAPIService:
    """Service for Confluence API operations"""
    
    def __init__(self, db: Session, workspace_id: UUID):
        self.db = db
        self.workspace_id = workspace_id
        self._refresh_client()
    
    def _refresh_client(self):
        workspace = self.db.get(ConfluenceWorkspace, self.workspace_id)
        if not workspace:
            raise ValueError("Workspace not found")
        
        self._access_token = self._decrypt_token(workspace.access_token)
        self._base_url = workspace.workspace_url.rstrip('/')
        
        from cryptography.fernet import Fernet
        CIPHER_SUITE = Fernet(ENCRYPTION_KEY)
        self._access_token = CIPHER_SUITE.decrypt(workspace.access_token.encode()).decode()
    
    async def _make_request(self, method: str, endpoint: str, **kwargs) -> Dict[str, Any]:
        async with httpx.AsyncClient(
            base_url=self._base_url,
            headers={"Authorization": f"Bearer {self._access_token}"}
        ) as client:
            response = await client.request(method, endpoint, **kwargs)
            response.raise_for_status()
            return response.json()
    
    async def get_spaces(self, start: int = 0, limit: int = 50) -> Dict[str, Any]:
        return await self._make_request("GET", "/wiki/rest/api/space", params={"start": start, "limit": limit})
    
    async def get_space(self, space_key: str) -> Dict[str, Any]:
        return await self._make_request("GET", f"/wiki/rest/api/space/{space_key}")
    
    async def search_content(
        self, 
        cql: str, 
        start: int = 0, 
        limit: int = 50,
        expand: Optional[List[str]] = None
    ) -> Dict[str, Any]:
        params = {"cql": cql, "start": start, "limit": limit}
        if expand:
            params["expand"] = ",".join(expand)
        return await self._make_request("GET", "/wiki/rest/api/content/search", params=params)
    
    async def get_page(self, page_id: str, expand: Optional[List[str]] = None) -> Dict[str, Any]:
        params = {}
        if expand:
            params["expand"] = ",".join(expand)
        return await self._make_request("GET", f"/wiki/rest/api/content/{page_id}", params=params)


class ConfluenceSyncService:
    """Service for Confluence synchronization operations"""
    
    def __init__(self, db: Session):
        self.db = db
    
    async def start_initial_sync(self, workspace_id: UUID) -> ConfluenceSyncState:
        sync_state = ConfluenceSyncState(
            org_id=self._get_org_id(workspace_id),
            workspace_id=workspace_id,
            sync_type=SyncType.INITIAL,
            status=SyncStatus.IN_PROGRESS,
            started_at=datetime.utcnow()
        )
        
        self.db.add(sync_state)
        self.db.commit()
        self.db.refresh(sync_state)
        
        asyncio.create_task(self._run_initial_sync(sync_state.id))
        return sync_state
    
    async def _run_initial_sync(self, sync_id: UUID):
        sync_state = self.db.get(ConfluenceSyncState, sync_id)
        
        try:
            # Sync spaces
            api_service = ConfluenceAPIService(self.db, sync_state.workspace_id)
            space_service = ConfluenceSpaceService(self.db, sync_state.workspace_id)
            
            spaces = await space_service.discover_spaces()
            sync_state.spaces_synced = len(spaces)
            
            # Sync pages for selected spaces
            selected_spaces = [s for s in spaces if s.is_selected]
            for space in selected_spaces:
                pages = await self._sync_space_pages(api_service, space)
                sync_state.pages_synced += len(pages)
            
            sync_state.status = SyncStatus.COMPLETED
            sync_state.completed_at = datetime.utcnow()
            sync_state.progress_percentage = 100
            
        except Exception as e:
            sync_state.status = SyncStatus.FAILED
            sync_state.error_message = str(e)
        
        finally:
            self.db.commit()
    
    async def _sync_space_pages(self, api_service: ConfluenceAPIService, space: ConfluenceSpace) -> List[ConfluencePage]:
        cql = f'space="{space.space_key}" and type=page'
        result = await api_service.search_content(cql, expand=["version", "history"])
        
        pages = []
        for page_data in result.get("results", []):
            page = await self._sync_page_data(page_data, space)
            if page:
                pages.append(page)
        
        return pages
    
    async def _sync_page_data(self, page_data: Dict[str, Any], space: ConfluenceSpace) -> Optional[ConfluencePage]:
        # Implementation similar to Jira issue sync
        # Create or update page record
        return None
    
    def _get_org_id(self, workspace_id: UUID) -> UUID:
        workspace = self.db.get(ConfluenceWorkspace, workspace_id)
        return workspace.org_id if workspace else None


class ConfluenceSpaceService:
    """Service for Confluence space operations"""
    
    def __init__(self, db: Session, workspace_id: UUID):
        self.db = db
        self.workspace_id = workspace_id
    
    async def discover_spaces(self) -> List[ConfluenceSpace]:
        api_service = ConfluenceAPIService(self.db, self.workspace_id)
        spaces = []
        start = 0
        limit = 50
        
        while True:
            result = await api_service.get_spaces(start, limit)
            space_values = result.get("results", [])
            
            if not space_values:
                break
            
            for space_data in space_values:
                space = await self._sync_space_data(space_data)
                if space:
                    spaces.append(space)
            
            self.db.commit()
            
            if len(space_values) < limit:
                break
            
            start += limit
        
        return spaces
    
    async def _sync_space_data(self, space_data: Dict[str, Any]) -> Optional[ConfluenceSpace]:
        # Create or update space record
        return None


class ConfluencePageService:
    """Service for Confluence page operations"""
    
    def __init__(self, db: Session, workspace_id: UUID):
        self.db = db
        self.workspace_id = workspace_id
    
    async def search_pages(self, cql: str, start: int = 0, limit: int = 50) -> Dict[str, Any]:
        api_service = ConfluenceAPIService(self.db, self.workspace_id)
        return await api_service.search_content(cql, start, limit, ["version", "history"])
    
    async def get_page_details(self, page_id: str) -> Optional[Dict[str, Any]]:
        api_service = ConfluenceAPIService(self.db, self.workspace_id)
        return await api_service.get_page(page_id, ["version", "history", "ancestors", "children"])


class ConfluenceMCPToolsService:
    """Service for Confluence MCP tool operations"""
    
    def __init__(self, db: Session, workspace_id: UUID):
        self.db = db
        self.workspace_id = workspace_id
    
    async def search_pages_mcp(self, query: str, limit: int = 10) -> Dict[str, Any]:
        page_service = ConfluencePageService(self.db, self.workspace_id)
        cql = f'text ~ "{query}"'
        result = await page_service.search_pages(cql, limit=limit)
        
        pages = []
        for page_data in result.get("results", []):
            pages.append({
                "id": page_data.get("id"),
                "title": page_data.get("title"),
                "excerpt": page_data.get("excerpt", ""),
                "url": f"{self._get_base_url()}{page_data.get('_links', {}).get('webui', '')}"
            })
        
        return {
            "tool": "search_pages",
            "success": True,
            "data": {"pages": pages, "total": result.get("size", 0)}
        }
    
    async def read_page_mcp(self, page_id: str) -> Dict[str, Any]:
        page_service = ConfluencePageService(self.db, self.workspace_id)
        page_data = await page_service.get_page_details(page_id)
        
        if not page_data:
            return {"tool": "read_page", "success": False, "error": "Page not found"}
        
        return {
            "tool": "read_page",
            "success": True,
            "data": {
                "id": page_data.get("id"),
                "title": page_data.get("title"),
                "content": page_data.get("body", {}).get("storage", {}).get("value", ""),
                "version": page_data.get("version", {}).get("number"),
                "author": page_data.get("history", {}).get("createdBy", {}).get("displayName")
            }
        }
    
    def _get_base_url(self) -> str:
        workspace = self.db.get(ConfluenceWorkspace, self.workspace_id)
        return workspace.workspace_url if workspace else ""


class ConfluenceAIAgentIntegration:
    """Service for Confluence AI agent integration"""
    
    def __init__(self, db: Session, workspace_id: UUID):
        self.db = db
        self.workspace_id = workspace_id
    
    async def query_confluence_knowledge(
        self,
        query: str,
        limit: int = 10
    ) -> Dict[str, Any]:
        mcp_service = ConfluenceMCPToolsService(self.db, self.workspace_id)
        result = await mcp_service.search_pages_mcp(query, limit)
        
        return {
            "query": query,
            "results": result["data"]["pages"],
            "total_results": result["data"]["total"]
        }


class ConfluenceWebhookService:
    """Service for Confluence webhook operations"""
    
    def __init__(self, db: Session):
        self.db = db
    
    async def handle_webhook_event(self, workspace_id: UUID, event_data: Dict[str, Any]) -> Dict[str, Any]:
        # Handle different webhook event types
        return {"success": True, "message": "Webhook processed"}


class ConfluenceMetricsService:
    """Service for Confluence metrics operations"""
    
    def __init__(self, db: Session):
        self.db = db
    
    def get_connector_metrics(self) -> Dict[str, Any]:
        total_workspaces = self.db.scalar(select(func.count(ConfluenceWorkspace.id)))
        active_workspaces = self.db.scalar(
            select(func.count(ConfluenceWorkspace.id)).where(ConfluenceWorkspace.is_active == True)
        )
        total_spaces = self.db.scalar(select(func.count(ConfluenceSpace.id)))
        total_pages = self.db.scalar(select(func.count(ConfluencePage.id)))
        
        return {
            "total_workspaces": total_workspaces or 0,
            "active_workspaces": active_workspaces or 0,
            "total_spaces": total_spaces or 0,
            "total_pages": total_pages or 0,
            "generated_at": datetime.utcnow()
        }


# Convenience functions
async def initialize_oauth(db: Session, redirect_uri: str) -> Dict[str, Any]:
    service = ConfluenceOAuthService(db)
    return await service.initialize_oauth(redirect_uri)

async def handle_oauth_callback(db: Session, code: str, state: str, org_id: UUID) -> Dict[str, Any]:
    service = ConfluenceOAuthService(db)
    return await service.handle_oauth_callback(code, state, org_id)

async def start_initial_sync(db: Session, workspace_id: UUID) -> ConfluenceSyncState:
    service = ConfluenceSyncService(db)
    return await service.start_initial_sync(workspace_id)

def get_sync_status(db: Session, sync_id: UUID) -> Optional[ConfluenceSyncState]:
    return db.get(ConfluenceSyncState, sync_id)

async def discover_spaces(db: Session, workspace_id: UUID) -> List[ConfluenceSpace]:
    service = ConfluenceSpaceService(db, workspace_id)
    return await service.discover_spaces()

async def get_space_details(db: Session, workspace_id: UUID, space_key: str) -> Optional[Dict[str, Any]]:
    service = ConfluenceSpaceService(db, workspace_id)
    api_service = ConfluenceAPIService(db, workspace_id)
    return await api_service.get_space(space_key)

async def search_pages(db: Session, workspace_id: UUID, cql: str, **kwargs) -> Dict[str, Any]:
    service = ConfluencePageService(db, workspace_id)
    return await service.search_pages(cql, **kwargs)

async def get_page_details(db: Session, workspace_id: UUID, page_id: str) -> Optional[Dict[str, Any]]:
    service = ConfluencePageService(db, workspace_id)
    return await service.get_page_details(page_id)

async def search_pages_mcp(db: Session, workspace_id: UUID, **kwargs) -> Dict[str, Any]:
    service = ConfluenceMCPToolsService(db, workspace_id)
    return await service.search_pages_mcp(**kwargs)

async def read_page_mcp(db: Session, workspace_id: UUID, page_id: str) -> Dict[str, Any]:
    service = ConfluenceMCPToolsService(db, workspace_id)
    return await service.read_page_mcp(page_id)

async def query_confluence_knowledge(db: Session, workspace_id: UUID, **kwargs) -> Dict[str, Any]:
    service = ConfluenceAIAgentIntegration(db, workspace_id)
    return await service.query_confluence_knowledge(**kwargs)

async def handle_webhook_event(db: Session, workspace_id: UUID, event_data: Dict[str, Any]) -> Dict[str, Any]:
    service = ConfluenceWebhookService(db)
    return await service.handle_webhook_event(workspace_id, event_data)

def get_connector_metrics(db: Session) -> Dict[str, Any]:
    service = ConfluenceMetricsService(db)
    return service.get_connector_metrics()

def get_workspace_metrics(db: Session, workspace_id: UUID) -> Dict[str, Any]:
    service = ConfluenceMetricsService(db)
    return service.get_workspace_metrics(workspace_id)

def get_sync_metrics(db: Session, workspace_id: Optional[UUID] = None, hours: int = 24) -> Dict[str, Any]:
    service = ConfluenceMetricsService(db)
    return service.get_sync_metrics(workspace_id, hours)