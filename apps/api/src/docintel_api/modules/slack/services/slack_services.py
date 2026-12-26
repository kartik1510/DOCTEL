"""
Slack Services - Core business logic for Slack integration

Services for OAuth 2.0, workspace management, channel discovery,
synchronization, and API client operations.
"""

import os
import json
import secrets
import hashlib
import time
from typing import Optional, List, Dict, Any, Tuple
from datetime import datetime, timedelta
from uuid import UUID, uuid4
import httpx
from cryptography.fernet import Fernet
from sqlalchemy.orm import Session
from sqlalchemy import select, update, and_, or_, func

from docintel_api.kernel.database import get_db
from docintel_api.modules.slack.models import (
    SlackWorkspace, SlackChannel, SlackMessage, SlackThread,
    SlackAttachment, SlackUser, SlackSyncState, SyncStatus, SyncType
)
from docintel_api.modules.slack.schemas import (
    SlackOAuthInitRequest, SlackOAuthCallbackRequest, SlackOAuthTokenResponse,
    SlackWorkspaceCreate, SlackWorkspaceUpdate, SlackChannelUpdate,
    SlackSyncRequest, SlackSyncResponse, SlackSyncStatusResponse,
    SlackWorkspaceResponse, SlackChannelResponse, SlackUserResponse
)
from docintel_api.modules.rbac.service import require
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


class SlackAPIService:
    """Service for interacting with Slack API"""
    
    @staticmethod
    async def make_api_call(
        access_token: str, 
        endpoint: str, 
        method: str = "GET",
        params: Optional[Dict[str, Any]] = None,
        data: Optional[Dict[str, Any]] = None,
        files: Optional[Dict[str, Any]] = None
    ) -> Optional[Dict[str, Any]]:
        """Make authenticated API call to Slack"""
        try:
            url = f"{SLACK_API_BASE_URL}/{endpoint}"
            headers = {
                "Authorization": f"Bearer {access_token}",
                "Accept": "application/json"
            }
            
            async with httpx.AsyncClient(timeout=60.0) as client:
                if method == "GET":
                    response = await client.get(url, headers=headers, params=params)
                elif method == "POST":
                    response = await client.post(url, headers=headers, json=data, files=files)
                else:
                    return None
                
                if response.status_code != 200:
                    return None
                
                result = response.json()
                
                if not result.get("ok"):
                    return None
                
                return result
                
        except Exception as e:
            print(f"Slack API call error: {e}")
            return None
    
    @staticmethod
    async def get_team_info(access_token: str) -> Optional[Dict[str, Any]]:
        """Get workspace/team information"""
        return await SlackAPIService.make_api_call(access_token, "team.info")
    
    @staticmethod
    async def list_channels(
        access_token: str, 
        types: Optional[str] = None,
        exclude_archived: bool = True,
        limit: int = 1000
    ) -> Optional[List[Dict[str, Any]]]:
        """List channels in workspace"""
        params = {
            "limit": limit,
            "exclude_archived": int(exclude_archived)
        }
        if types:
            params["types"] = types
        
        result = await SlackAPIService.make_api_call(access_token, "conversations.list", params=params)
        
        if result and result.get("channels"):
            return result["channels"]
        
        return []
    
    @staticmethod
    async def get_channel_info(access_token: str, channel_id: str) -> Optional[Dict[str, Any]]:
        """Get detailed information about a channel"""
        return await SlackAPIService.make_api_call(
            access_token, 
            "conversations.info",
            params={"channel": channel_id}
        )
    
    @staticmethod
    async def join_channel(access_token: str, channel_id: str) -> bool:
        """Join a channel (if bot has permission)"""
        result = await SlackAPIService.make_api_call(
            access_token,
            "conversations.join",
            method="POST",
            data={"channel": channel_id}
        )
        return result is not None and result.get("ok", False)
    
    @staticmethod
    async def list_users(access_token: str, limit: int = 1000) -> Optional[List[Dict[str, Any]]]:
        """List users in workspace"""
        result = await SlackAPIService.make_api_call(access_token, "users.list", params={"limit": limit})
        
        if result and result.get("members"):
            return result["members"]
        
        return []
    
    @staticmethod
    async def get_user_info(access_token: str, user_id: str) -> Optional[Dict[str, Any]]:
        """Get detailed information about a user"""
        return await SlackAPIService.make_api_call(
            access_token,
            "users.info",
            params={"user": user_id}
        )
    
    @staticmethod
    async def get_messages(
        access_token: str,
        channel_id: str,
        limit: int = 100,
        cursor: Optional[str] = None,
        oldest: Optional[str] = None,
        latest: Optional[str] = None,
        inclusive: bool = False
    ) -> Optional[Dict[str, Any]]:
        """Get messages from a channel"""
        params = {
            "channel": channel_id,
            "limit": limit,
            "inclusive": int(inclusive)
        }
        
        if cursor:
            params["cursor"] = cursor
        if oldest:
            params["oldest"] = oldest
        if latest:
            params["latest"] = latest
        
        return await SlackAPIService.make_api_call(access_token, "conversations.history", params=params)
    
    @staticmethod
    async def get_thread_replies(
        access_token: str,
        channel_id: str,
        thread_ts: str,
        limit: int = 100,
        cursor: Optional[str] = None
    ) -> Optional[Dict[str, Any]]:
        """Get replies in a thread"""
        params = {
            "channel": channel_id,
            "ts": thread_ts,
            "limit": limit
        }
        
        if cursor:
            params["cursor"] = cursor
        
        return await SlackAPIService.make_api_call(access_token, "conversations.replies", params=params)
    
    @staticmethod
    async def list_files(
        access_token: str,
        channel_id: Optional[str] = None,
        user_id: Optional[str] = None,
        limit: int = 100,
        page: int = 1,
        ts_from: Optional[str] = None,
        ts_to: Optional[str] = None
    ) -> Optional[Dict[str, Any]]:
        """List files in workspace"""
        params = {
            "limit": limit,
            "page": page
        }
        
        if channel_id:
            params["channel"] = channel_id
        if user_id:
            params["user"] = user_id
        if ts_from:
            params["ts_from"] = ts_from
        if ts_to:
            params["ts_to"] = ts_to
        
        return await SlackAPIService.make_api_call(access_token, "files.list", params=params)
    
    @staticmethod
    async def get_file_info(access_token: str, file_id: str) -> Optional[Dict[str, Any]]:
        """Get detailed information about a file"""
        return await SlackAPIService.make_api_call(
            access_token,
            "files.info",
            params={"file": file_id}
        )
    
    @staticmethod
    async def download_file(access_token: str, file_url: str) -> Optional[bytes]:
        """Download file from Slack"""
        try:
            async with httpx.AsyncClient(timeout=300.0) as client:
                response = await client.get(
                    file_url,
                    headers={"Authorization": f"Bearer {access_token}"}
                )
                
                if response.status_code == 200:
                    return response.content
                
                return None
                
        except Exception as e:
            print(f"Error downloading file: {e}")
            return None
    
    @staticmethod
    async def get_conversations(
        access_token: str,
        user_id: str,
        query: str,
        limit: int = 50
    ) -> Optional[List[Dict[str, Any]]]:
        """Search conversations (if user scope is available)"""
        return await SlackAPIService.make_api_call(
            access_token,
            "search.messages",
            params={"query": query, "count": limit}
        )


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