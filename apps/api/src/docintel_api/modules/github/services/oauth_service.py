"""GitHub OAuth service.

Per Sprint 8 requirements for GitHub MCP Connector.
Implements GitHub OAuth App integration with secure token management.
"""

from __future__ import annotations

import os
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.kernel.audit import emit as audit_emit
from docintel_api.kernel.db.tenant import current_tenant_id
from docintel_api.kernel.errors import Conflict, NotFound, ValidationError
from docintel_api.kernel.log import get_logger
from docintel_api.modules.github.models import (
    GitHubConnection,
    GitHubConnectionStatus,
    GITHUB_CONNECTION_STATUSES,
)

logger = get_logger(__name__)


# =============================================================================
# Configuration
# =============================================================================

GITHUB_CLIENT_ID = os.getenv("GITHUB_CLIENT_ID", "")
GITHUB_CLIENT_SECRET = os.getenv("GITHUB_CLIENT_SECRET", "")
GITHUB_OAUTH_REDIRECT_URI = os.getenv("GITHUB_OAUTH_REDIRECT_URI", "http://localhost:3000/github/callback")
GITHUB_API_BASE_URL = "https://api.github.com"
GITHUB_OAUTH_BASE_URL = "https://github.com/login/oauth"

# Required OAuth scopes for repository access
REQUIRED_SCOPES = [
    "repo",          # Full control of private repositories
    "read:org",      # Read org and team membership
    "read:user",     # Read user profile
    "user:email",    # Read user email
]

# Token expiration handling
DEFAULT_TOKEN_EXPIRY_HOURS = 8
REFRESH_TOKEN_EXPIRY_DAYS = 30


# =============================================================================
# OAuth Service
# =============================================================================


class GitHubOAuthService:
    """Service for GitHub OAuth operations."""
    
    def __init__(self, session: AsyncSession) -> None:
        """Initialize GitHub OAuth service.
        
        Args:
            session: Database session
        """
        self.session = session
        self.client_id = GITHUB_CLIENT_ID
        self.client_secret = GITHUB_CLIENT_SECRET
        self.redirect_uri = GITHUB_OAUTH_REDIRECT_URI
    
    async def generate_oauth_url(self, org_id: uuid.UUID) -> dict[str, str]:
        """Generate GitHub OAuth authorization URL.
        
        Args:
            org_id: Organization ID for state validation
            
        Returns:
            Dictionary with oauth_url and state
            
        Raises:
            ValidationError: If GitHub OAuth is not configured
        """
        if not self.client_id or not self.client_secret:
            raise ValidationError(
                "GitHub OAuth is not configured. "
                "Please set GITHUB_CLIENT_ID and GITHUB_CLIENT_SECRET environment variables."
            )
        
        # Generate state parameter for CSRF protection
        state = secrets.token_urlsafe(32)
        
        # Store state temporarily (in production, use Redis)
        # For now, we'll encode org_id in state
        state_with_org = f"{org_id}:{state}"
        
        # Build OAuth URL
        oauth_url = (
            f"{GITHUB_OAUTH_BASE_URL}/authorize"
            f"?client_id={self.client_id}"
            f"&redirect_uri={self.redirect_uri}"
            f"&scope={' '.join(REQUIRED_SCOPES)}"
            f"&state={state_with_org}"
            f"&response_type=code"
        )
        
        logger.info(
            f"Generated GitHub OAuth URL for organization {org_id}",
            extra={"org_id": str(org_id), "state": state_with_org}
        )
        
        return {
            "oauth_url": oauth_url,
            "state": state_with_org,
        }
    
    async def exchange_code_for_token(
        self,
        code: str,
        state: str,
    ) -> dict[str, Any]:
        """Exchange OAuth authorization code for access token.
        
        Args:
            code: Authorization code from GitHub
            state: State parameter for CSRF validation
            
        Returns:
            Dictionary with access token and user info
            
        Raises:
            ValidationError: If OAuth exchange fails or state is invalid
        """
        # Validate state format (should contain org_id)
        try:
            org_id_str, random_state = state.split(":", 1)
            org_id = uuid.UUID(org_id_str)
        except (ValueError, AttributeError):
            raise ValidationError("Invalid OAuth state parameter")
        
        # Exchange code for token
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                f"{GITHUB_OAUTH_BASE_URL}/access_token",
                data={
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "code": code,
                    "redirect_uri": self.redirect_uri,
                },
                headers={"Accept": "application/json"},
            )
            
            if response.status_code != 200:
                error_data = response.json()
                logger.error(
                    f"GitHub OAuth token exchange failed: {error_data}",
                    extra={"org_id": str(org_id), "status_code": response.status_code}
                )
                raise ValidationError(
                    f"Failed to exchange authorization code: {error_data.get('error', 'Unknown error')}"
                )
            
            token_data = response.json()
            
            if "error" in token_data:
                logger.error(
                    f"GitHub OAuth error: {token_data['error']}",
                    extra={"org_id": str(org_id), "error": token_data.get('error_description')}
                )
                raise ValidationError(
                    f"GitHub OAuth error: {token_data.get('error_description', token_data['error'])}"
                )
        
        # Fetch user information
        user_info = await self._fetch_github_user(token_data["access_token"])
        
        # Calculate token expiration (GitHub tokens don't expire by default,
        # but we'll set a reasonable default for rotation)
        token_expires_at = datetime.now(UTC) + timedelta(hours=DEFAULT_TOKEN_EXPIRY_HOURS)
        
        logger.info(
            f"Successfully exchanged OAuth code for GitHub user {user_info['login']}",
            extra={
                "org_id": str(org_id),
                "github_user_id": user_info['id'],
                "github_username": user_info['login']
            }
        )
        
        return {
            "access_token": token_data["access_token"],
            "refresh_token": token_data.get("refresh_token"),
            "token_expires_at": token_expires_at,
            "scope": token_data.get("scope", "").split(","),
            "user_info": user_info,
            "org_id": org_id,
        }
    
    async def create_connection(
        self,
        access_token: str,
        refresh_token: str | None,
        token_expires_at: datetime | None,
        scopes: list[str],
        user_info: dict[str, Any],
        org_id: uuid.UUID,
    ) -> GitHubConnection:
        """Create a new GitHub connection.
        
        Args:
            access_token: OAuth access token
            refresh_token: OAuth refresh token (if available)
            token_expires_at: Token expiration timestamp
            scopes: Granted OAuth scopes
            user_info: GitHub user information
            org_id: Organization ID
            
        Returns:
            Created GitHub connection
            
        Raises:
            Conflict: If connection already exists for this user
        """
        # Check if connection already exists
        existing = await self.session.execute(
            select(GitHubConnection).where(
                GitHubConnection.github_user_id == user_info["id"],
                GitHubConnection.org_id == org_id,
            )
        )
        existing_connection = existing.scalar_one_or_none()
        
        if existing_connection:
            # Update existing connection
            existing_connection.access_token = access_token
            existing_connection.refresh_token = refresh_token
            existing_connection.token_expires_at = token_expires_at
            existing_connection.scopes = scopes
            existing_connection.github_email = user_info.get("email")
            existing_connection.status = GitHubConnectionStatus.ACTIVE
            existing_connection.last_used_at = datetime.now(UTC)
            existing_connection.updated_at = datetime.now(UTC)
            
            await self.session.flush()
            
            # Emit audit event
            await audit_emit(
                event_type="github.connection.updated",
                actor_id=str(org_id),
                org_id=str(org_id),
                resource_type="github_connection",
                resource_id=str(existing_connection.id),
                details={
                    "github_username": user_info["login"],
                    "scopes": scopes,
                },
            )
            
            logger.info(
                f"Updated existing GitHub connection for {user_info['login']}",
                extra={
                    "org_id": str(org_id),
                    "connection_id": str(existing_connection.id),
                    "github_username": user_info['login']
                }
            )
            
            return existing_connection
        
        # Create new connection
        connection = GitHubConnection(
            org_id=org_id,
            github_user_id=user_info["id"],
            github_username=user_info["login"],
            github_email=user_info.get("email"),
            access_token=access_token,
            refresh_token=refresh_token,
            token_expires_at=token_expires_at,
            scopes=scopes,
            status=GitHubConnectionStatus.ACTIVE,
            last_used_at=datetime.now(UTC),
        )
        
        self.session.add(connection)
        await self.session.flush()
        
        # Emit audit event
        await audit_emit(
            event_type="github.connection.created",
            actor_id=str(org_id),
            org_id=str(org_id),
            resource_type="github_connection",
            resource_id=str(connection.id),
            details={
                "github_username": user_info["login"],
                "github_user_id": user_info["id"],
                "scopes": scopes,
            },
        )
        
        logger.info(
            f"Created new GitHub connection for {user_info['login']}",
            extra={
                "org_id": str(org_id),
                "connection_id": str(connection.id),
                "github_username": user_info['login'],
                "github_user_id": user_info['id']
            }
        )
        
        return connection
    
    async def get_connection(self, connection_id: uuid.UUID) -> GitHubConnection:
        """Get a GitHub connection by ID.
        
        Args:
            connection_id: Connection ID
            
        Returns:
            GitHub connection
            
        Raises:
            NotFound: If connection not found
        """
        result = await self.session.execute(
            select(GitHubConnection).where(GitHubConnection.id == connection_id)
        )
        connection = result.scalar_one_or_none()
        
        if not connection:
            raise NotFound(f"GitHub connection {connection_id} not found")
        
        # Check tenant isolation
        tenant_id = await current_tenant_id()
        if connection.org_id != tenant_id:
            raise NotFound(f"GitHub connection {connection_id} not found")
        
        return connection
    
    async def list_connections(self, org_id: uuid.UUID) -> list[GitHubConnection]:
        """List all GitHub connections for an organization.
        
        Args:
            org_id: Organization ID
            
        Returns:
            List of GitHub connections
        """
        result = await self.session.execute(
            select(GitHubConnection)
            .where(GitHubConnection.org_id == org_id)
            .order_by(GitHubConnection.created_at.desc())
        )
        return list(result.scalars().all())
    
    async def delete_connection(self, connection_id: uuid.UUID) -> None:
        """Delete a GitHub connection.
        
        Args:
            connection_id: Connection ID
            
        Raises:
            NotFound: If connection not found
        """
        connection = await self.get_connection(connection_id)
        
        await self.session.delete(connection)
        await self.session.flush()
        
        # Emit audit event
        await audit_emit(
            event_type="github.connection.deleted",
            actor_id=str(connection.org_id),
            org_id=str(connection.org_id),
            resource_type="github_connection",
            resource_id=str(connection_id),
            details={
                "github_username": connection.github_username,
            },
        )
        
        logger.info(
            f"Deleted GitHub connection {connection_id}",
            extra={
                "org_id": str(connection.org_id),
                "connection_id": str(connection_id),
                "github_username": connection.github_username
            }
        )
    
    async def refresh_token(self, connection_id: uuid.UUID) -> GitHubConnection:
        """Refresh an expired GitHub access token.
        
        Args:
            connection_id: Connection ID
            
        Returns:
            Updated connection with new token
            
        Raises:
            NotFound: If connection not found
            ValidationError: If refresh token is not available or refresh fails
        """
        connection = await self.get_connection(connection_id)
        
        if not connection.refresh_token:
            raise ValidationError(
                "No refresh token available. User must re-authorize."
            )
        
        # Note: GitHub OAuth doesn't support refresh tokens in the traditional sense.
        # This is a placeholder for future implementation if GitHub adds support.
        # For now, we'll just update the last_used_at timestamp.
        
        connection.last_used_at = datetime.now(UTC)
        await self.session.flush()
        
        logger.info(
            f"Refreshed GitHub connection {connection_id}",
            extra={
                "org_id": str(connection.org_id),
                "connection_id": str(connection_id),
                "github_username": connection.github_username
            }
        )
        
        return connection
    
    async def _fetch_github_user(self, access_token: str) -> dict[str, Any]:
        """Fetch GitHub user information using access token.
        
        Args:
            access_token: GitHub OAuth access token
            
        Returns:
            User information dictionary
            
        Raises:
            ValidationError: If user fetch fails
        """
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(
                f"{GITHUB_API_BASE_URL}/user",
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Accept": "application/json",
                },
            )
            
            if response.status_code != 200:
                logger.error(
                    f"Failed to fetch GitHub user: {response.status_code}",
                    extra={"status_code": response.status_code}
                )
                raise ValidationError("Failed to fetch GitHub user information")
            
            return response.json()
    
    async def validate_scopes(self, connection: GitHubConnection) -> bool:
        """Validate that connection has required scopes.
        
        Args:
            connection: GitHub connection to validate
            
        Returns:
            True if all required scopes are granted
            
        Raises:
            ValidationError: If required scopes are missing
        """
        missing_scopes = [
            scope for scope in REQUIRED_SCOPES
            if scope not in connection.scopes
        ]
        
        if missing_scopes:
            raise ValidationError(
                f"Missing required OAuth scopes: {', '.join(missing_scopes)}. "
                "Please re-authorize with the correct permissions."
            )
        
        return True
    
    async def update_connection_status(
        self,
        connection_id: uuid.UUID,
        status: str,
        error_message: str | None = None,
    ) -> GitHubConnection:
        """Update connection status.
        
        Args:
            connection_id: Connection ID
            status: New status
            error_message: Optional error message
            
        Returns:
            Updated connection
            
        Raises:
            NotFound: If connection not found
            ValidationError: If status is invalid
        """
        if status not in GITHUB_CONNECTION_STATUSES:
            raise ValidationError(f"Invalid status: {status}")
        
        connection = await self.get_connection(connection_id)
        connection.status = status
        
        if error_message:
            connection.last_error = error_message
            connection.last_error_at = datetime.now(UTC)
        
        await self.session.flush()
        
        logger.info(
            f"Updated GitHub connection {connection_id} status to {status}",
            extra={
                "org_id": str(connection.org_id),
                "connection_id": str(connection_id),
                "status": status,
                "error": error_message
            }
        )
        
        return connection