"""
Jira OAuth Service - OAuth 2.0 authentication and token management

Service for handling Jira OAuth 2.0 authentication, token encryption,
and workspace connection.
"""

import os
import secrets
import time
from typing import Optional, List, Dict, Any, Tuple
from datetime import datetime, timedelta
from uuid import UUID
import httpx
from cryptography.fernet import Fernet
from sqlalchemy.orm import Session
from sqlalchemy import select

from docintel_api.modules.jira.models import JiraWorkspace
from docintel_api.modules.jira.schemas import (
    JiraOAuthInitRequest, JiraOAuthInitResponse, 
    JiraOAuthCallbackRequest, JiraOAuthTokenResponse,
    JiraWorkspaceResponse
)
from docintel_api.modules.audit.service import emit_audit_log


# Constants
JIRA_CLIENT_ID = os.getenv("JIRA_CLIENT_ID", "")
JIRA_CLIENT_SECRET = os.getenv("JIRA_CLIENT_SECRET", "")
JIRA_OAUTH_AUTH_URL = "https://auth.atlassian.com/authorize"
JIRA_OAUTH_TOKEN_URL = "https://auth.atlassian.com/oauth/token"
JIRA_API_BASE_URL = "https://api.atlassian.com/ex/jira"
JIRA_SCOPES = [
    "read:jira-work",
    "read:jira-user",
    "read:account",
    "offline_access",
    "write:webhook"
]

# Token encryption
ENCRYPTION_KEY = os.getenv("JIRA_ENCRYPTION_KEY", Fernet.generate_key())
if isinstance(ENCRYPTION_KEY, str):
    ENCRYPTION_KEY = ENCRYPTION_KEY.encode()

CIPHER_SUITE = Fernet(ENCRYPTION_KEY)

# State storage (in production, use Redis)
OAUTH_STATES: Dict[str, Tuple[datetime, str]] = {}


class JiraOAuthService:
    """Service for Jira OAuth operations"""
    
    def __init__(self, db: Session):
        self.db = db
        self.client_id = JIRA_CLIENT_ID
        self.client_secret = JIRA_CLIENT_SECRET
        self.auth_url = JIRA_OAUTH_AUTH_URL
        self.token_url = JIRA_OAUTH_TOKEN_URL
        
    def _encrypt_token(self, token: str) -> str:
        """Encrypt OAuth token"""
        return CIPHER_SUITE.encrypt(token.encode()).decode()
    
    def _decrypt_token(self, encrypted_token: str) -> str:
        """Decrypt OAuth token"""
        return CIPHER_SUITE.decrypt(encrypted_token.encode()).decode()
    
    def _generate_state(self, redirect_uri: str, expires_minutes: int = 10) -> str:
        """Generate and store state parameter"""
        state = secrets.token_urlsafe(32)
        expires_at = datetime.utcnow() + timedelta(minutes=expires_minutes)
        OAUTH_STATES[state] = (expires_at, redirect_uri)
        return state
    
    def _validate_state(self, state: str) -> Tuple[bool, Optional[str], Optional[str]]:
        """Validate state parameter"""
        if state not in OAUTH_STATES:
            return False, None, "Invalid state parameter"
        
        expires_at, redirect_uri = OAUTH_STATES[state]
        
        if datetime.utcnow() > expires_at:
            del OAUTH_STATES[state]
            return False, None, "State parameter expired"
        
        del OAUTH_STATES[state]
        return True, redirect_uri, None
    
    async def initialize_oauth(self, request: JiraOAuthInitRequest) -> JiraOAuthInitResponse:
        """
        Initialize Jira OAuth 2.0 flow
        
        Args:
            request: OAuth initialization request
            
        Returns:
            OAuth initialization response with authorization URL
        """
        # Generate state parameter
        state = self._generate_state(request.redirect_uri)
        
        # Build authorization URL
        auth_params = {
            "audience": "api.atlassian.com",
            "client_id": self.client_id,
            "scope": " ".join(JIRA_SCOPES),
            "redirect_uri": request.redirect_uri,
            "response_type": "code",
            "state": state,
            "prompt": "consent"
        }
        
        auth_url = f"{self.auth_url}?{'&'.join(f'{k}={v}' for k, v in auth_params.items())}"
        
        # Get expiration time
        expires_at = datetime.utcnow() + timedelta(minutes=10)
        
        # Emit audit log
        await emit_audit_log(
            self.db,
            action="jira_oauth_init",
            resource_type="jira_workspace",
            details={"state": state, "redirect_uri": request.redirect_uri}
        )
        
        return JiraOAuthInitResponse(
            authorization_url=auth_url,
            state=state,
            expires_at=expires_at
        )
    
    async def handle_oauth_callback(
        self, 
        request: JiraOAuthCallbackRequest,
        org_id: UUID
    ) -> JiraWorkspaceResponse:
        """
        Handle Jira OAuth callback
        
        Args:
            request: OAuth callback request
            org_id: Organization ID
            
        Returns:
            Created workspace response
        """
        # Validate state parameter
        is_valid, redirect_uri, error_message = self._validate_state(request.state)
        if not is_valid:
            raise ValueError(f"Invalid state: {error_message}")
        
        # Exchange authorization code for tokens
        token_data = await self._exchange_code_for_token(request.code, redirect_uri)
        
        # Get workspace information
        workspace_info = await self._get_workspace_info(token_data["access_token"])
        
        # Check if workspace already exists
        existing_workspace = self.db.execute(
            select(JiraWorkspace).where(
                JiraWorkspace.org_id == org_id,
                JiraWorkspace.workspace_id == workspace_info["id"]
            )
        ).scalar_one_or_none()
        
        if existing_workspace:
            # Update existing workspace
            existing_workspace.access_token = self._encrypt_token(token_data["access_token"])
            existing_workspace.refresh_token = self._encrypt_token(token_data["refresh_token"])
            existing_workspace.token_expires_at = datetime.utcnow() + timedelta(seconds=token_data["expires_in"])
            existing_workspace.scopes = token_data.get("scope", "").split()
            existing_workspace.is_active = True
            existing_workspace.connection_status = "connected"
            existing_workspace.updated_at = datetime.utcnow()
            
            workspace = existing_workspace
        else:
            # Create new workspace
            workspace = JiraWorkspace(
                org_id=org_id,
                workspace_id=workspace_info["id"],
                workspace_name=workspace_info["name"],
                workspace_url=workspace_info.get("url"),
                cloud_id=workspace_info.get("cloudId"),
                access_token=self._encrypt_token(token_data["access_token"]),
                refresh_token=self._encrypt_token(token_data["refresh_token"]),
                token_expires_at=datetime.utcnow() + timedelta(seconds=token_data["expires_in"]),
                scopes=token_data.get("scope", "").split(),
                avatar_url=workspace_info.get("avatarUrl"),
                timezone=workspace_info.get("timezone"),
                locale=workspace_info.get("locale"),
                is_active=True,
                connection_status="connected",
                sync_enabled=True
            )
            
            self.db.add(workspace)
        
        self.db.commit()
        self.db.refresh(workspace)
        
        # Emit audit log
        await emit_audit_log(
            self.db,
            action="jira_oauth_complete",
            resource_type="jira_workspace",
            resource_id=str(workspace.id),
            details={
                "workspace_id": workspace.workspace_id,
                "workspace_name": workspace.workspace_name,
                "org_id": str(org_id)
            }
        )
        
        return JiraWorkspaceResponse.model_validate(workspace)
    
    async def _exchange_code_for_token(self, code: str, redirect_uri: str) -> Dict[str, Any]:
        """Exchange authorization code for access token"""
        data = {
            "grant_type": "authorization_code",
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "code": code,
            "redirect_uri": redirect_uri
        }
        
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json"
        }
        
        async with httpx.AsyncClient() as client:
            response = await client.post(
                self.token_url,
                json=data,
                headers=headers,
                timeout=30.0
            )
            response.raise_for_status()
            return response.json()
    
    async def _get_workspace_info(self, access_token: str) -> Dict[str, Any]:
        """Get workspace information from Jira API"""
        # First get accessible resources
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Accept": "application/json"
        }
        
        async with httpx.AsyncClient() as client:
            response = await client.get(
                "https://api.atlassian.com/oauth/token/accessible-resources",
                headers=headers,
                timeout=30.0
            )
            response.raise_for_status()
            resources = response.json()
            
            if not resources:
                raise ValueError("No accessible Jira workspaces found")
            
            # Get first workspace
            workspace = resources[0]
            
            return {
                "id": workspace["id"],
                "name": workspace["name"],
                "url": workspace.get("url"),
                "cloudId": workspace.get("cloudId"),
                "avatarUrl": workspace.get("avatarUrl"),
                "timezone": workspace.get("timezone"),
                "locale": workspace.get("locale")
            }
    
    async def refresh_access_token(self, workspace_id: UUID) -> JiraTokenRefreshResponse:
        """
        Refresh access token for workspace
        
        Args:
            workspace_id: Workspace ID
            
        Returns:
            Token refresh response with new access token
        """
        workspace = self.db.execute(
            select(JiraWorkspace).where(JiraWorkspace.id == workspace_id)
        ).scalar_one_or_none()
        
        if not workspace:
            raise ValueError("Workspace not found")
        
        if not workspace.refresh_token:
            raise ValueError("No refresh token available")
        
        # Decrypt refresh token
        refresh_token = self._decrypt_token(workspace.refresh_token)
        
        # Refresh token
        data = {
            "grant_type": "refresh_token",
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "refresh_token": refresh_token
        }
        
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json"
        }
        
        async with httpx.AsyncClient() as client:
            response = await client.post(
                self.token_url,
                json=data,
                headers=headers,
                timeout=30.0
            )
            response.raise_for_status()
            token_data = response.json()
        
        # Update workspace tokens
        workspace.access_token = self._encrypt_token(token_data["access_token"])
        workspace.token_expires_at = datetime.utcnow() + timedelta(seconds=token_data["expires_in"])
        
        if "refresh_token" in token_data:
            workspace.refresh_token = self._encrypt_token(token_data["refresh_token"])
        
        workspace.updated_at = datetime.utcnow()
        workspace.error_count = 0  # Reset error count on successful refresh
        
        self.db.commit()
        
        # Emit audit log
        await emit_audit_log(
            self.db,
            action="jira_token_refresh",
            resource_type="jira_workspace",
            resource_id=str(workspace.id),
            details={"workspace_id": workspace.workspace_id}
        )
        
        return JiraTokenRefreshResponse(
            access_token=workspace.access_token,
            expires_at=workspace.token_expires_at
        )
    
    def get_access_token(self, workspace_id: UUID) -> str:
        """
        Get decrypted access token for workspace
        
        Args:
            workspace_id: Workspace ID
            
        Returns:
            Decrypted access token
        """
        workspace = self.db.execute(
            select(JiraWorkspace).where(JiraWorkspace.id == workspace_id)
        ).scalar_one_or_none()
        
        if not workspace:
            raise ValueError("Workspace not found")
        
        return self._decrypt_token(workspace.access_token)


# Convenience functions
async def initialize_oauth(db: Session, request: JiraOAuthInitRequest) -> JiraOAuthInitResponse:
    """Initialize OAuth flow"""
    service = JiraOAuthService(db)
    return await service.initialize_oauth(request)


async def handle_oauth_callback(
    db: Session, 
    request: JiraOAuthCallbackRequest,
    org_id: UUID
) -> JiraWorkspaceResponse:
    """Handle OAuth callback"""
    service = JiraOAuthService(db)
    return await service.handle_oauth_callback(request, org_id)


async def refresh_access_token(db: Session, workspace_id: UUID) -> JiraTokenRefreshResponse:
    """Refresh access token"""
    service = JiraOAuthService(db)
    return await service.refresh_access_token(workspace_id)