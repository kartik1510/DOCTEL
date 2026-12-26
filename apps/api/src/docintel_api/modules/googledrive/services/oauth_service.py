"""Google Drive OAuth service.

Per Sprint 9 requirements for Google Drive MCP Connector.
Implements Google OAuth 2.0 integration with secure token management.
"""

from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any
from urllib.parse import urlencode

import httpx
from google_auth_oauthlib.flow import Flow
from google.oauth2.credentials import Credentials
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.kernel.audit import emit as audit_emit
from docintel_api.kernel.db.tenant import current_tenant_id
from docintel_api.kernel.encryption import (
    OAuthStateError,
    get_oauth_state_manager,
)
from docintel_api.kernel.errors import Conflict, NotFound, ValidationError
from docintel_api.kernel.log import get_logger
from docintel_api.kernel.settings import get_settings
from docintel_api.modules.googledrive.models import (
    GoogleDriveConnection,
    GoogleDriveConnectionStatus,
    GITHUB_CONNECTION_STATUSES,
)

logger = get_logger(__name__)


# =============================================================================
# Configuration
# =============================================================================
#
# Settings live in ``Settings`` (kernel/settings.py) so the entire
# platform shares one source of truth.  We resolve the values lazily —
# at first use — so that tests / scripts that patch env after import
# still see the correct values.
def _google_oauth_config() -> tuple[str, str, str, list[str]]:
    """Return ``(client_id, client_secret, redirect_uri, scopes)``.

    Falls back to empty strings / default scopes when the settings
    layer is unavailable (e.g. inside Alembic env without .env loaded).
    """
    try:
        settings = get_settings()
        client_id = settings.google_client_id or ""
        client_secret = (
            settings.google_client_secret.get_secret_value()
            if settings.google_client_secret is not None
            else ""
        )
        redirect_uri = settings.google_oauth_redirect_uri
        scopes = list(settings.google_oauth_scopes)
        return client_id, client_secret, redirect_uri, scopes
    except Exception:  # noqa: BLE001
        return (
            "",
            "",
            "http://localhost:3000/googledrive/callback",
            [
                "openid",
                "https://www.googleapis.com/auth/userinfo.email",
                "https://www.googleapis.com/auth/userinfo.profile",
                "https://www.googleapis.com/auth/drive.readonly",
                "https://www.googleapis.com/auth/drive.metadata.readonly",
            ],
        )


# Required OAuth scopes for Drive access (default if no override in
# settings).
#
# ``openid`` and the ``userinfo.*`` scopes are mandatory — without
# them the access token returned by Google is not authorized to call
# https://www.googleapis.com/oauth2/v3/userinfo and the callback
# fails with 401 Unauthorized.
_DEFAULT_SCOPES = [
    "openid",                                                  # Required for userinfo (sub claim)
    "https://www.googleapis.com/auth/userinfo.email",           # userinfo: email
    "https://www.googleapis.com/auth/userinfo.profile",         # userinfo: name + picture
    "https://www.googleapis.com/auth/drive.readonly",           # Read-only access to Drive files
    "https://www.googleapis.com/auth/drive.metadata.readonly",  # Read-only access to Drive metadata
]

# Token expiration handling
DEFAULT_TOKEN_EXPIRY_HOURS = 1
REFRESH_TOKEN_EXPIRY_DAYS = 30

# Google API endpoints
GOOGLE_DISCOVERY_URL = "https://www.googleapis.com/discovery/v1/apis/drive/v3/rest"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"


# =============================================================================
# OAuth Service
# =============================================================================


class GoogleDriveOAuthService:
    """Service for Google Drive OAuth operations."""
    
    def __init__(self, session: AsyncSession) -> None:
        """Initialize Google Drive OAuth service.
        
        Args:
            session: Database session
        """
        self.session = session
        client_id, client_secret, redirect_uri, scopes = _google_oauth_config()
        self.client_id = client_id
        self.client_secret = client_secret
        self.redirect_uri = redirect_uri
        self.scopes = scopes or _DEFAULT_SCOPES
    
    async def generate_oauth_url(
        self,
        org_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> dict[str, str]:
        """Generate Google OAuth authorization URL.

        Args:
            org_id: Organization ID for state validation
            user_id: User ID initiating the OAuth flow. Bound into
                the state record so the callback can confirm the
                principal that started the flow is the one completing it.

        Returns:
            Dictionary containing oauth_url and state parameters

        Raises:
            ValidationError: If client credentials are not configured
            OAuthStateError: If the state token cannot be persisted to
                Redis. The caller will surface this as a 503.
        """
        if not self.client_id or not self.client_secret:
            raise ValidationError("Google OAuth credentials not configured")

        state_manager = get_oauth_state_manager()
        state = state_manager.generate_state(
            user_id=user_id,
            provider="google",
            org_id=org_id,
        )

        oauth_url = f"{GOOGLE_AUTH_URL}?{urlencode({
            'client_id': self.client_id,
            'redirect_uri': self.redirect_uri,
            'response_type': 'code',
            'scope': ' '.join(self.scopes),
            'state': state,
            'access_type': 'offline',
            'prompt': 'consent',
        })}"

        logger.info(
            "Generated Google OAuth URL",
            extra={
                "org_id": str(org_id),
                "user_id": str(user_id),
                "state": state,
                "scopes_requested": list(self.scopes),
                "has_openid_scope": "openid" in self.scopes,
                "has_userinfo_scope": any("userinfo" in s for s in self.scopes),
            }
        )

        return {
            "oauth_url": oauth_url,
            "state": state,
        }

    async def exchange_code_for_token(
        self,
        code: str,
        state: str,
        org_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> GoogleDriveConnection:
        """Exchange OAuth authorization code for access tokens.

        Args:
            code: OAuth authorization code
            state: OAuth state parameter
            org_id: Organization ID
            user_id: User ID completing the callback. Must match the
                ``user_id`` recorded when ``generate_oauth_url`` was
                called.

        Returns:
            GoogleDriveConnection object

        Raises:
            ValidationError: If code is invalid or exchange fails
            Conflict: If connection already exists for this org
            OAuthStateError: If the state token cannot be read from
                Redis (surfaces as 503 rather than a silent accept).
        """
        state_manager = get_oauth_state_manager()
        is_valid, _stored_user_id, _stored_org_id = state_manager.validate_state(
            state,
            "google",
            expected_user_id=user_id,
            expected_org_id=org_id,
        )

        if not is_valid:
            raise ValidationError("Invalid or expired OAuth state parameter")

        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    GOOGLE_TOKEN_URL,
                    data={
                        "code": code,
                        "client_id": self.client_id,
                        "client_secret": self.client_secret,
                        "redirect_uri": self.redirect_uri,
                        "grant_type": "authorization_code",
                    },
                    headers={
                        "Content-Type": "application/x-www-form-urlencoded",
                    },
                )
                response.raise_for_status()
                token_data = response.json()
        except httpx.HTTPError as e:
            logger.error("Failed to exchange code for token", exc_info=True)
            raise ValidationError(f"Failed to exchange code for token: {str(e)}")
        
        # Extract tokens
        access_token = token_data.get("access_token")
        refresh_token = token_data.get("refresh_token")
        expires_in = token_data.get("expires_in", DEFAULT_TOKEN_EXPIRY_HOURS * 3600)
        # ``scope`` is the *granted* scope list Google returned — may
        # be a subset of what we requested if the user revoked one in
        # the consent screen. Log it so we can spot token/userinfo
        # scope mismatches without re-running the full flow.
        granted_scope = token_data.get("scope", "")

        logger.info(
            "Google token exchange completed",
            extra={
                "org_id": str(org_id),
                "user_id": str(user_id),
                "granted_scope": granted_scope,
                "scopes_requested": list(self.scopes),
                "has_openid_in_grant": "openid" in granted_scope.split(),
                "has_userinfo_in_grant": any(
                    "userinfo" in s for s in granted_scope.split()
                ),
            },
        )
        
        if not access_token or not refresh_token:
            raise ValidationError("Invalid token response from Google")
        
        # Calculate token expiration
        token_expires_at = datetime.now(UTC) + timedelta(seconds=expires_in)
        
        # Get user info from Google
        user_info = await self._get_user_info(access_token)
        
        # Check if connection already exists
        existing_connection = await self.session.execute(
            select(GoogleDriveConnection).where(
                GoogleDriveConnection.org_id == org_id,
                GoogleDriveConnection.google_user_id == user_info["id"],
            )
        )
        existing_conn = existing_connection.scalar_one_or_none()
        
        if existing_conn:
            # Update existing connection
            existing_conn.access_token = self._encrypt_token(access_token)
            existing_conn.refresh_token = self._encrypt_token(refresh_token)
            existing_conn.token_expires_at = token_expires_at
            existing_conn.status = GoogleDriveConnectionStatus.ACTIVE
            existing_conn.last_used_at = datetime.now(UTC)
            existing_conn.scopes = self.scopes
            
            connection = existing_conn
            logger.info("Updated existing Google Drive connection")
        else:
            # Create new connection
            connection = GoogleDriveConnection(
                org_id=org_id,
                google_user_id=user_info["id"],
                google_email=user_info["email"],
                google_name=user_info["name"],
                google_picture_url=user_info.get("picture"),
                access_token=self._encrypt_token(access_token),
                refresh_token=self._encrypt_token(refresh_token),
                token_expires_at=token_expires_at,
                status=GoogleDriveConnectionStatus.ACTIVE,
                scopes=self.scopes,
                last_used_at=datetime.now(UTC),
            )
            
            self.session.add(connection)
            
            logger.info("Created new Google Drive connection")
        
        await self.session.commit()
        await self.session.refresh(connection)
        
        # Emit audit event. ``audit.emit`` derives ``org_id`` from the
        # active TenantContext (set by the auth middleware), takes the
        # action as a positional arg, and accepts the entity write via
        # ``session=`` so the audit row commits in the same transaction
        # as the connection write above.
        await audit_emit(
            "googledrive.connection.created",
            actor_id=user_id,
            actor_type="user",
            resource_type="googledrive_connection",
            resource_id=connection.id,
            detail={
                "google_email": user_info["email"],
                "scopes": list(self.scopes),
            },
            session=self.session,
        )

        return connection
    
    async def refresh_access_token(self, connection_id: uuid.UUID) -> GoogleDriveConnection:
        """Refresh access token using refresh token.
        
        Args:
            connection_id: Connection ID
            
        Returns:
            Updated GoogleDriveConnection object
            
        Raises:
            NotFound: If connection not found
            ValidationError: If token refresh fails
        """
        # Get connection
        connection = await self._get_connection(connection_id)
        
        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    GOOGLE_TOKEN_URL,
                    data={
                        "refresh_token": self._decrypt_token(connection.refresh_token),
                        "client_id": self.client_id,
                        "client_secret": self.client_secret,
                        "grant_type": "refresh_token",
                    },
                    headers={
                        "Content-Type": "application/x-www-form-urlencoded",
                    },
                )
                response.raise_for_status()
                token_data = response.json()
        except httpx.HTTPError as e:
            logger.error(f"Failed to refresh token for connection {connection_id}", exc_info=True)
            connection.status = GoogleDriveConnectionStatus.EXPIRED
            connection.last_error = f"Failed to refresh token: {str(e)}"
            connection.last_error_at = datetime.now(UTC)
            await self.session.commit()
            raise ValidationError(f"Failed to refresh token: {str(e)}")
        
        # Extract tokens
        access_token = token_data.get("access_token")
        expires_in = token_data.get("expires_in", DEFAULT_TOKEN_EXPIRY_HOURS * 3600)
        
        if not access_token:
            raise ValidationError("Invalid token response from Google")
        
        # Update connection
        connection.access_token = self._encrypt_token(access_token)
        connection.token_expires_at = datetime.now(UTC) + timedelta(seconds=expires_in)
        connection.status = GoogleDriveConnectionStatus.ACTIVE
        connection.last_used_at = datetime.now(UTC)
        connection.last_error = None
        connection.last_error_at = None
        
        await self.session.commit()
        await self.session.refresh(connection)
        
        logger.info(f"Refreshed access token for connection {connection_id}")
        
        return connection
    
    async def get_connection(self, connection_id: uuid.UUID) -> GoogleDriveConnection:
        """Get connection by ID.
        
        Args:
            connection_id: Connection ID
            
        Returns:
            GoogleDriveConnection object
            
        Raises:
            NotFound: If connection not found
        """
        return await self._get_connection(connection_id)
    
    async def get_connection_for_org(self, org_id: uuid.UUID) -> list[GoogleDriveConnection]:
        """Get all connections for an organization.
        
        Args:
            org_id: Organization ID
            
        Returns:
            List of GoogleDriveConnection objects
        """
        result = await self.session.execute(
            select(GoogleDriveConnection).where(
                GoogleDriveConnection.org_id == org_id,
            )
        )
        return list(result.scalars().all())
    
    async def delete_connection(self, connection_id: uuid.UUID) -> None:
        """Delete connection.
        
        Args:
            connection_id: Connection ID
            
        Raises:
            NotFound: If connection not found
        """
        connection = await self._get_connection(connection_id)
        
        await self.session.delete(connection)
        await self.session.commit()
        
        logger.info(f"Deleted Google Drive connection {connection_id}")
    
    def get_access_token(self, connection: GoogleDriveConnection) -> str:
        """Get decrypted access token.
        
        Args:
            connection: GoogleDriveConnection object
            
        Returns:
            Decrypted access token
            
        Raises:
            ValidationError: If token is expired
        """
        if connection.token_expires_at < datetime.now(UTC):
            raise ValidationError("Access token has expired")
        
        return self._decrypt_token(connection.access_token)
    
    # =========================================================================
    # Private Helper Methods
    # =========================================================================
    
    async def _get_user_info(self, access_token: str) -> dict[str, Any]:
        """Get user info from Google using access token.
        
        Args:
            access_token: Access token
            
        Returns:
            Dictionary containing user information
        """
        try:
            async with httpx.AsyncClient() as client:
                response = await client.get(
                    "https://www.googleapis.com/oauth2/v3/userinfo",
                    headers={
                        "Authorization": f"Bearer {access_token}",
                    },
                )
                response.raise_for_status()
                user_info = response.json()
        except httpx.HTTPError as e:
            logger.error("Failed to get user info from Google", exc_info=True)
            raise ValidationError(f"Failed to get user info: {str(e)}")
        
        return {
            "id": user_info.get("sub"),
            "email": user_info.get("email"),
            "name": user_info.get("name"),
            "picture": user_info.get("picture"),
        }
    
    async def _get_connection(self, connection_id: uuid.UUID) -> GoogleDriveConnection:
        """Get connection by ID with error handling.
        
        Args:
            connection_id: Connection ID
            
        Returns:
            GoogleDriveConnection object
            
        Raises:
            NotFound: If connection not found
        """
        result = await self.session.execute(
            select(GoogleDriveConnection).where(
                GoogleDriveConnection.id == connection_id,
                GoogleDriveConnection.org_id == current_tenant_id(),
            )
        )
        connection = result.scalar_one_or_none()
        
        if not connection:
            raise NotFound(f"Google Drive connection {connection_id} not found")
        
        return connection
    
    def _encrypt_token(self, token: str) -> str:
        """Encrypt token for storage.

        Args:
            token: Plain text token

        Returns:
            Encrypted token using Fernet encryption
        """
        try:
            from docintel_api.kernel.encryption import encrypt_oauth_token

            encrypted = encrypt_oauth_token(token)
            logger.info("token_encrypted", token_length=len(token), encrypted_length=len(encrypted))
            return encrypted
        except Exception as exc:
            logger.error("token_encryption_failed", error=str(exc))
            raise ValueError("Failed to encrypt OAuth token") from exc
    
    def _decrypt_token(self, encrypted_token: str) -> str:
        """Decrypt token from storage.

        Args:
            encrypted_token: Encrypted token

        Returns:
            Decrypted token using Fernet encryption
        """
        try:
            from docintel_api.kernel.encryption import decrypt_oauth_token

            decrypted = decrypt_oauth_token(encrypted_token)
            logger.info("token_decrypted", encrypted_length=len(encrypted_token), decrypted_length=len(decrypted))
            return decrypted
        except Exception as exc:
            logger.error("token_decryption_failed", error=str(exc))
            raise ValueError("Failed to decrypt OAuth token") from exc