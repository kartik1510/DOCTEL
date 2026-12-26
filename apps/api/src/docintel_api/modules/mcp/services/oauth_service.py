"""MCP OAuth token management service.

Per Sprint 7 requirements for MCP Framework & Tool Runtime.
Handles OAuth token lifecycle and refresh.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import select, and_, or_
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.modules.mcp.models import OAuthToken, Tool
from docintel_api.modules.mcp.schemas import (
    OAuthTokenCreate,
    OAuthTokenUpdate,
    OAuthTokenResponse,
)


class OAuthTokenService:
    """Service for managing OAuth tokens."""
    
    def __init__(self, db: AsyncSession) -> None:
        """Initialize OAuth token service."""
        self.db = db
    
    async def store_token(
        self,
        org_id: uuid.UUID,
        user_id: uuid.UUID,
        token_data: OAuthTokenCreate,
    ) -> OAuthTokenResponse:
        """Store OAuth token for a tool.
        
        Args:
            org_id: Organization ID
            user_id: User ID
            token_data: Token creation data
            
        Returns:
            Created token response
        """
        # Create token
        token = OAuthToken(
            org_id=org_id,
            tool_id=token_data.tool_id,
            user_id=user_id,
            workspace_id=token_data.workspace_id,
            provider=token_data.provider,
            access_token=token_data.access_token,
            refresh_token=token_data.refresh_token,
            token_type=token_data.token_type,
            scope=token_data.scope,
            expires_at=token_data.expires_at,
            refresh_expires_at=token_data.refresh_expires_at,
            is_encrypted=True,
            status="active",
            metadata=token_data.metadata,
        )
        
        self.db.add(token)
        await self.db.commit()
        await self.db.refresh(token)
        
        return OAuthTokenResponse.model_validate(token)
    
    async def get_token(
        self,
        org_id: uuid.UUID,
        tool_id: uuid.UUID,
        user_id: uuid.UUID,
        workspace_id: uuid.UUID | None = None,
    ) -> OAuthTokenResponse | None:
        """Get OAuth token for a tool.
        
        Args:
            org_id: Organization ID
            tool_id: Tool ID
            user_id: User ID
            workspace_id: Workspace ID
            
        Returns:
            Token response or None if not found
        """
        # Build query
        query = select(OAuthToken).where(
            and_(
                OAuthToken.org_id == org_id,
                OAuthToken.tool_id == tool_id,
                OAuthToken.user_id == user_id,
                OAuthToken.deleted_at.is_(None),
                OAuthToken.status == "active",
            )
        )
        
        # Apply workspace filter
        if workspace_id:
            query = query.where(
                or_(
                    OAuthToken.workspace_id.is_(None),
                    OAuthToken.workspace_id == workspace_id,
                )
            )
        
        # Execute query
        result = await self.db.execute(query)
        token = result.scalar_one_or_none()
        
        if not token:
            return None
        
        return OAuthTokenResponse.model_validate(token)
    
    async def refresh_token(
        self,
        org_id: uuid.UUID,
        tool_id: uuid.UUID,
        user_id: uuid.UUID,
        workspace_id: uuid.UUID | None = None,
    ) -> OAuthTokenResponse | None:
        """Refresh OAuth token.
        
        Args:
            org_id: Organization ID
            tool_id: Tool ID
            user_id: User ID
            workspace_id: Workspace ID
            
        Returns:
            Updated token response or None if not found
            
        Raises:
            ValueError: If token cannot be refreshed
        """
        # Get token
        token = await self.get_token(org_id, tool_id, user_id, workspace_id)
        if not token:
            return None
        
        # Check if refresh token is available
        if not token.refresh_token:
            raise ValueError("No refresh token available")
        
        # Get tool for refresh endpoint
        tool_result = await self.db.execute(
            select(Tool).where(
                and_(
                    Tool.id == tool_id,
                    Tool.org_id == org_id,
                    Tool.deleted_at.is_(None),
                )
            )
        )
        tool = tool_result.scalar_one_or_none()
        
        if not tool or not tool.configuration.get("refresh_endpoint"):
            raise ValueError("No refresh endpoint configured")
        
        # Perform token refresh
        refresh_data = {
            "grant_type": "refresh_token",
            "refresh_token": token.refresh_token,
            "client_id": tool.configuration.get("client_id"),
            "client_secret": tool.configuration.get("client_secret"),
        }
        
        async with httpx.AsyncClient() as client:
            response = await client.post(
                tool.configuration["refresh_endpoint"],
                data=refresh_data,
            )
            response.raise_for_status()
            
            refresh_result = response.json()
        
        # Update token
        token_update = OAuthTokenUpdate(
            access_token=refresh_result.get("access_token"),
            refresh_token=refresh_result.get("refresh_token"),
            scope=refresh_result.get("scope"),
            expires_at=self._calculate_expiration(
                refresh_result.get("expires_in")
            ),
        )
        
        return await self.update_token(
            org_id, token.id, token_update
        )
    
    async def revoke_token(
        self,
        org_id: uuid.UUID,
        token_id: uuid.UUID,
    ) -> bool:
        """Revoke OAuth token.
        
        Args:
            org_id: Organization ID
            token_id: Token ID
            
        Returns:
            True if revoked, False if not found
        """
        # Get token
        token = await self.db.execute(
            select(OAuthToken).where(
                and_(
                    OAuthToken.id == token_id,
                    OAuthToken.org_id == org_id,
                    OAuthToken.deleted_at.is_(None),
                )
            )
        )
        token = token.scalar_one_or_none()
        
        if not token:
            return False
        
        # Soft delete
        token.deleted_at = datetime.utcnow()
        token.status = "revoked"
        
        await self.db.commit()
        
        return True
    
    async def update_token(
        self,
        org_id: uuid.UUID,
        token_id: uuid.UUID,
        token_data: OAuthTokenUpdate,
    ) -> OAuthTokenResponse | None:
        """Update OAuth token.
        
        Args:
            org_id: Organization ID
            token_id: Token ID
            token_data: Token update data
            
        Returns:
            Updated token response or None if not found
        """
        # Get token
        token = await self.db.execute(
            select(OAuthToken).where(
                and_(
                    OAuthToken.id == token_id,
                    OAuthToken.org_id == org_id,
                    OAuthToken.deleted_at.is_(None),
                )
            )
        )
        token = token.scalar_one_or_none()
        
        if not token:
            return None
        
        # Update fields
        update_data = token_data.model_dump(exclude_unset=True)
        for field, value in update_data.items():
            setattr(token, field, value)
        
        token.updated_at = datetime.utcnow()
        token.last_used_at = datetime.utcnow()
        
        await self.db.commit()
        await self.db.refresh(token)
        
        return OAuthTokenResponse.model_validate(token)
    
    async def get_valid_token(
        self,
        org_id: uuid.UUID,
        tool_id: uuid.UUID,
        user_id: uuid.UUID,
        workspace_id: uuid.UUID | None = None,
    ) -> OAuthTokenResponse | None:
        """Get valid OAuth token, refreshing if needed.
        
        Args:
            org_id: Organization ID
            tool_id: Tool ID
            user_id: User ID
            workspace_id: Workspace ID
            
        Returns:
            Valid token response or None if not found
        """
        # Get token
        token = await self.get_token(org_id, tool_id, user_id, workspace_id)
        if not token:
            return None
        
        # Check if token needs refresh
        if token.expires_at and token.expires_at < datetime.utcnow() + timedelta(minutes=5):
            # Token expires soon, refresh it
            try:
                return await self.refresh_token(
                    org_id, tool_id, user_id, workspace_id
                )
            except Exception:
                # Refresh failed, return current token
                return token
        
        # Update last used time
        await self.update_token_last_used(token.id)
        
        return token
    
    async def update_token_last_used(
        self,
        token_id: uuid.UUID,
    ) -> None:
        """Update token last used time.
        
        Args:
            token_id: Token ID
        """
        token = await self.db.execute(
            select(OAuthToken).where(OAuthToken.id == token_id)
        )
        token = token.scalar_one_or_none()
        
        if token:
            token.last_used_at = datetime.utcnow()
            await self.db.commit()
    
    async def cleanup_expired_tokens(
        self,
        org_id: uuid.UUID,
    ) -> int:
        """Clean up expired tokens.
        
        Args:
            org_id: Organization ID
            
        Returns:
            Number of tokens cleaned up
        """
        # Get expired tokens
        result = await self.db.execute(
            select(OAuthToken).where(
                and_(
                    OAuthToken.org_id == org_id,
                    OAuthToken.expires_at < datetime.utcnow(),
                    OAuthToken.deleted_at.is_(None),
                )
            )
        )
        tokens = result.scalars().all()
        
        # Soft delete expired tokens
        for token in tokens:
            token.deleted_at = datetime.utcnow()
            token.status = "expired"
        
        await self.db.commit()
        
        return len(tokens)
    
    def _calculate_expiration(
        self,
        expires_in: int | None,
    ) -> datetime | None:
        """Calculate token expiration time.
        
        Args:
            expires_in: Seconds until expiration
            
        Returns:
            Expiration datetime or None
        """
        if not expires_in:
            return None
        
        return datetime.utcnow() + timedelta(seconds=expires_in)