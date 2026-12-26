"""
Slack OAuth Service - OAuth 2.0 authentication and token management

Service for handling Slack OAuth 2.0 authentication, token encryption,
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

from docintel_api.modules.slack.models import SlackWorkspace
from docintel_api.modules.slack.schemas import (
    SlackOAuthTokenResponse, SlackWorkspaceResponse
)
from docintel_api.modules.audit.service import emit_audit_log


# Constants
SLACK_CLIENT_ID = os.getenv("SLACK_CLIENT_ID", "")
SLACK_CLIENT_SECRET = os.getenv("SLACK_CLIENT_SECRET", "")
SLACK_OAUTH_AUTH_URL = "https://slack.com/oauth/v2/authorize"
SLACK_OAUTH_TOKEN_URL = "https://slack.com/oauth/v2/token"
SLACK_API_BASE_URL = "https://slack.com/api"
SLACK_SCOPES = [
    "channels:read",
    "channels:history", 
    "groups:read",
    "groups:history",
    "im:read",
    "im:history",
    "mpim:read",
    "mpim:history",
    "files:read",
    "users:read",
    "users:read.email",
    "chat:read",
    "reactions:read",
    "stars:read"
]

# Token encryption
ENCRYPTION_KEY = os.getenv("SLACK_ENCRYPTION_KEY", Fernet.generate_key())
cipher_suite = Fernet(ENCRYPTION_KEY)

# OAuth state management (in production, use Redis)
_oauth_states: Dict[str, Dict[str, Any]] = {}


class SlackOAuthService:
    """Service for handling Slack OAuth 2.0 authentication"""
    
    @staticmethod
    def generate_state(org_id: UUID, redirect_uri: str, scopes: List[str]) -> str:
        """Generate OAuth state parameter with embedded metadata"""
        state_data = {
            "org_id": str(org_id),
            "redirect_uri": redirect_uri,
            "scopes": scopes,
            "timestamp": time.time()
        }
        state = secrets.token_urlsafe(32)
        _oauth_states[state] = state_data
        
        # Clean up old states (older than 10 minutes)
        SlackOAuthService._cleanup_old_states()
        
        return state
    
    @staticmethod
    def validate_state(state: str) -> Optional[Dict[str, Any]]:
        """Validate and retrieve OAuth state"""
        if state not in _oauth_states:
            return None
        
        state_data = _oauth_states[state]
        
        # Check if state expired (10 minutes)
        if time.time() - state_data["timestamp"] > 600:
            del _oauth_states[state]
            return None
        
        return state_data
    
    @staticmethod
    def _cleanup_old_states():
        """Clean up expired OAuth states"""
        current_time = time.time()
        expired_states = [
            state for state, data in _oauth_states.items()
            if current_time - data["timestamp"] > 600
        ]
        for state in expired_states:
            del _oauth_states[state]
    
    @staticmethod
    def get_oauth_url(org_id: UUID, redirect_uri: str, scopes: Optional[List[str]] = None) -> str:
        """Generate Slack OAuth authorization URL"""
        if scopes is None:
            scopes = SLACK_SCOPES
        
        state = SlackOAuthService.generate_state(org_id, redirect_uri, scopes)
        
        params = {
            "client_id": SLACK_CLIENT_ID,
            "redirect_uri": redirect_uri,
            "scope": " ".join(scopes),
            "state": state,
            "user_scope": ""  # Add user scopes if needed
        }
        
        query_string = "&".join([f"{key}={value}" for key, value in params.items()])
        return f"{SLACK_OAUTH_AUTH_URL}?{query_string}"
    
    @staticmethod
    async def exchange_code_for_token(
        code: str, 
        redirect_uri: str
    ) -> Optional[SlackOAuthTokenResponse]:
        """Exchange authorization code for access token"""
        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    SLACK_OAUTH_TOKEN_URL,
                    data={
                        "client_id": SLACK_CLIENT_ID,
                        "client_secret": SLACK_CLIENT_SECRET,
                        "code": code,
                        "redirect_uri": redirect_uri
                    },
                    headers={"Accept": "application/json"},
                    timeout=30.0
                )
                
                if response.status_code != 200:
                    return None
                
                data = response.json()
                
                if not data.get("ok"):
                    return None
                
                return SlackOAuthTokenResponse(
                    access_token=data["access_token"],
                    refresh_token=data.get("refresh_token"),
                    expires_in=data.get("expires_in"),
                    scope=data["scope"]
                )
                
        except Exception as e:
            print(f"Error exchanging code for token: {e}")
            return None
    
    @staticmethod
    def encrypt_token(token: str) -> str:
        """Encrypt OAuth token for storage"""
        return cipher_suite.encrypt(token.encode()).decode()
    
    @staticmethod
    def decrypt_token(encrypted_token: str) -> str:
        """Decrypt OAuth token for use"""
        return cipher_suite.decrypt(encrypted_token.encode()).decode()
    
    @staticmethod
    async def handle_oauth_callback(
        db: Session,
        code: str, 
        state: str,
        error: Optional[str] = None
    ) -> Tuple[bool, Optional[str], Optional[SlackWorkspaceResponse]]:
        """Handle OAuth callback from Slack"""
        if error:
            return False, f"OAuth error: {error}", None
        
        # Validate state
        state_data = SlackOAuthService.validate_state(state)
        if not state_data:
            return False, "Invalid or expired OAuth state", None
        
        org_id = UUID(state_data["org_id"])
        redirect_uri = state_data["redirect_uri"]
        
        # Exchange code for token
        token_response = await SlackOAuthService.exchange_code_for_token(code, redirect_uri)
        if not token_response:
            return False, "Failed to exchange authorization code for token", None
        
        # Get workspace info using the token
        from .slack_api_service import SlackAPIService
        workspace_info = await SlackAPIService.get_team_info(token_response.access_token)
        if not workspace_info:
            return False, "Failed to retrieve workspace information", None
        
        # Check if workspace already exists
        existing_workspace = db.execute(
            select(SlackWorkspace).where(
                SlackWorkspace.workspace_id == workspace_info["team"]["id"]
            )
        ).scalar_one_or_none()
        
        if existing_workspace:
            # Update existing workspace
            existing_workspace.access_token = SlackOAuthService.encrypt_token(token_response.access_token)
            if token_response.refresh_token:
                existing_workspace.refresh_token = SlackOAuthService.encrypt_token(token_response.refresh_token)
            if token_response.expires_in:
                existing_workspace.token_expires_at = datetime.utcnow() + timedelta(seconds=token_response.expires_in)
            existing_workspace.connection_status = "connected"
            existing_workspace.error_message = None
            existing_workspace.updated_at = datetime.utcnow()
            
            db.commit()
            db.refresh(existing_workspace)
            
            workspace = existing_workspace
        else:
            # Create new workspace
            workspace = SlackWorkspace(
                org_id=org_id,
                workspace_id=workspace_info["team"]["id"],
                workspace_name=workspace_info["team"]["name"],
                workspace_url=workspace_info["team"].get("url"),
                domain=workspace_info["team"].get("domain"),
                access_token=SlackOAuthService.encrypt_token(token_response.access_token),
                refresh_token=SlackOAuthService.encrypt_token(token_response.refresh_token) if token_response.refresh_token else None,
                token_expires_at=datetime.utcnow() + timedelta(seconds=token_response.expires_in) if token_response.expires_in else None,
                bot_user_id=workspace_info["authed_user"]["id"],
                bot_scopes=token_response.scope.split(",") if token_response.scope else [],
                team_icon=workspace_info["team"].get("icon"),
                connection_status="connected",
                is_active=True
            )
            
            db.add(workspace)
            db.commit()
            db.refresh(workspace)
            
            # Emit audit log
            emit_audit_log(
                db=db,
                org_id=org_id,
                action="slack.workspace.connected",
                resource_type="slack_workspace",
                resource_id=str(workspace.id),
                details={
                    "workspace_id": workspace.workspace_id,
                    "workspace_name": workspace.workspace_name
                },
                performed_by=org_id
            )
        
        return True, None, SlackWorkspaceResponse.from_orm(workspace)
    
    @staticmethod
    async def refresh_workspace_token(db: Session, workspace: SlackWorkspace) -> bool:
        """Refresh expired OAuth token"""
        if not workspace.refresh_token:
            return False
        
        try:
            refresh_token = SlackOAuthService.decrypt_token(workspace.refresh_token)
            
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    "https://slack.com/api/oauth.v2.access",
                    data={
                        "client_id": SLACK_CLIENT_ID,
                        "client_secret": SLACK_CLIENT_SECRET,
                        "refresh_token": refresh_token,
                        "grant_type": "refresh_token"
                    },
                    headers={"Accept": "application/json"},
                    timeout=30.0
                )
                
                if response.status_code != 200:
                    return False
                
                data = response.json()
                
                if not data.get("ok"):
                    return False
                
                # Update workspace with new tokens
                workspace.access_token = SlackOAuthService.encrypt_token(data["access_token"])
                if data.get("refresh_token"):
                    workspace.refresh_token = SlackOAuthService.encrypt_token(data["refresh_token"])
                if data.get("expires_in"):
                    workspace.token_expires_at = datetime.utcnow() + timedelta(seconds=data["expires_in"])
                
                workspace.updated_at = datetime.utcnow()
                db.commit()
                
                return True
                
        except Exception as e:
            print(f"Error refreshing token: {e}")
            return False