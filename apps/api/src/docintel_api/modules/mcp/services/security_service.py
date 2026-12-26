"""MCP secret management service.

Per Sprint 7 requirements for MCP Framework & Tool Runtime.
Handles secure storage and retrieval of secrets.
"""

from __future__ import annotations

import base64
import json
import uuid
from typing import Any

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.modules.mcp.models import Tool, OAuthToken


class SecretManager:
    """Service for managing secrets with encryption."""
    
    def __init__(
        self,
        db: AsyncSession,
        encryption_key: str | None = None,
    ) -> None:
        """Initialize secret manager.
        
        Args:
            db: Database session
            encryption_key: Encryption key (from env)
        """
        self.db = db
        
        # Initialize encryption
        if encryption_key:
            self._fernet = self._create_fernet(encryption_key)
        else:
            # For development, create a key (should not be used in production)
            self._fernet = Fernet(Fernet.generate_key())
    
    def _create_fernet(self, key: str) -> Fernet:
        """Create Fernet cipher from key.
        
        Args:
            key: Encryption key
            
        Returns:
            Fernet cipher
        """
        # Derive a proper Fernet key from the input
        kdf = PBKDF2HMAC(
            algorithm=hashes.SHA256(),
            length=32,
            salt=b'docintel_salt',  # In production, use proper salt
            iterations=100000,
        )
        key_bytes = kdf.derive(key.encode())
        return Fernet(base64.urlsafe_b64encode(key_bytes))
    
    def encrypt_secret(self, secret: str) -> str:
        """Encrypt a secret.
        
        Args:
            secret: Secret to encrypt
            
        Returns:
            Encrypted secret
        """
        secret_bytes = secret.encode('utf-8')
        encrypted_bytes = self._fernet.encrypt(secret_bytes)
        return base64.urlsafe_b64encode(encrypted_bytes).decode('utf-8')
    
    def decrypt_secret(self, encrypted_secret: str) -> str:
        """Decrypt a secret.
        
        Args:
            encrypted_secret: Encrypted secret
            
        Returns:
            Decrypted secret
        """
        encrypted_bytes = base64.urlsafe_b64decode(encrypted_secret.encode('utf-8'))
        decrypted_bytes = self._fernet.decrypt(encrypted_bytes)
        return decrypted_bytes.decode('utf-8')
    
    def encrypt_dict(self, data: dict[str, Any]) -> str:
        """Encrypt a dictionary.
        
        Args:
            data: Dictionary to encrypt
            
        Returns:
            Encrypted data as JSON string
        """
        json_str = json.dumps(data)
        return self.encrypt_secret(json_str)
    
    def decrypt_dict(self, encrypted_data: str) -> dict[str, Any]:
        """Decrypt a dictionary.
        
        Args:
            encrypted_data: Encrypted data
            
        Returns:
            Decrypted dictionary
        """
        json_str = self.decrypt_secret(encrypted_data)
        return json.loads(json_str)
    
    async def store_tool_secret(
        self,
        org_id: uuid.UUID,
        tool_id: uuid.UUID,
        secret_key: str,
        secret_value: str,
    ) -> None:
        """Store a secret for a tool.
        
        Args:
            org_id: Organization ID
            tool_id: Tool ID
            secret_key: Secret key (e.g., "api_key", "token")
            secret_value: Secret value
        """
        # Get tool
        from sqlalchemy import select, and_
        result = await self.db.execute(
            select(Tool).where(
                and_(
                    Tool.id == tool_id,
                    Tool.org_id == org_id,
                    Tool.deleted_at.is_(None),
                )
            )
        )
        tool = result.scalar_one_or_none()
        
        if not tool:
            raise ValueError(f"Tool {tool_id} not found")
        
        # Encrypt and store in tool configuration
        encrypted_value = self.encrypt_secret(secret_value)
        tool.configuration[secret_key] = f"ENC:{encrypted_value}"
        
        await self.db.commit()
    
    async def get_tool_secret(
        self,
        org_id: uuid.UUID,
        tool_id: uuid.UUID,
        secret_key: str,
    ) -> str | None:
        """Get a secret for a tool.
        
        Args:
            org_id: Organization ID
            tool_id: Tool ID
            secret_key: Secret key
            
        Returns:
            Decrypted secret value or None if not found
        """
        # Get tool
        from sqlalchemy import select, and_
        result = await self.db.execute(
            select(Tool).where(
                and_(
                    Tool.id == tool_id,
                    Tool.org_id == org_id,
                    Tool.deleted_at.is_(None),
                )
            )
        )
        tool = result.scalar_one_or_none()
        
        if not tool:
            raise ValueError(f"Tool {tool_id} not found")
        
        # Get encrypted value
        encrypted_value = tool.configuration.get(secret_key)
        if not encrypted_value:
            return None
        
        # Check if encrypted
        if not encrypted_value.startswith("ENC:"):
            # Not encrypted, return as-is
            return encrypted_value
        
        # Decrypt
        encrypted_part = encrypted_value[4:]  # Remove "ENC:" prefix
        return self.decrypt_secret(encrypted_part)
    
    async def rotate_tool_secrets(
        self,
        org_id: uuid.UUID,
        tool_id: uuid.UUID,
        old_encryption_key: str,
        new_encryption_key: str,
    ) -> None:
        """Rotate encryption keys for tool secrets.
        
        Args:
            org_id: Organization ID
            tool_id: Tool ID
            old_encryption_key: Old encryption key
            new_encryption_key: New encryption key
        """
        # Create ciphers
        old_fernet = self._create_fernet(old_encryption_key)
        new_fernet = self._create_fernet(new_encryption_key)
        
        # Get tool
        from sqlalchemy import select, and_
        result = await self.db.execute(
            select(Tool).where(
                and_(
                    Tool.id == tool_id,
                    Tool.org_id == org_id,
                    Tool.deleted_at.is_(None),
                )
            )
        )
        tool = result.scalar_one_or_none()
        
        if not tool:
            raise ValueError(f"Tool {tool_id} not found")
        
        # Rotate secrets in configuration
        for key, value in tool.configuration.items():
            if isinstance(value, str) and value.startswith("ENC:"):
                # Decrypt with old key
                encrypted_part = value[4:]
                encrypted_bytes = base64.urlsafe_b64decode(encrypted_part.encode('utf-8'))
                decrypted_bytes = old_fernet.decrypt(encrypted_bytes)
                secret_value = decrypted_bytes.decode('utf-8')
                
                # Encrypt with new key
                secret_bytes = secret_value.encode('utf-8')
                new_encrypted_bytes = new_fernet.encrypt(secret_bytes)
                new_encrypted_value = base64.urlsafe_b64encode(new_encrypted_bytes).decode('utf-8')
                
                tool.configuration[key] = f"ENC:{new_encrypted_value}"
        
        await self.db.commit()
    
    async def sanitize_for_logging(
        self,
        data: dict[str, Any],
        sensitive_keys: set[str] | None = None,
    ) -> dict[str, Any]:
        """Sanitize data for logging by removing secrets.
        
        Args:
            data: Data to sanitize
            sensitive_keys: Keys to sanitize (default: common secret keys)
            
        Returns:
            Sanitized data
        """
        if sensitive_keys is None:
            sensitive_keys = {
                'password', 'secret', 'token', 'api_key', 'access_token',
                'refresh_token', 'private_key', 'authorization', 'credential',
            }
        
        sanitized = {}
        for key, value in data.items():
            if any(sensitive in key.lower() for sensitive in sensitive_keys):
                # Mask sensitive value
                if isinstance(value, str) and len(value) > 8:
                    sanitized[key] = value[:4] + '****' + value[-4:]
                else:
                    sanitized[key] = '****'
            elif isinstance(value, dict):
                sanitized[key] = await self.sanitize_for_logging(value, sensitive_keys)
            else:
                sanitized[key] = value
        
        return sanitized


class SecurityContext:
    """Security context for tool execution."""
    
    def __init__(
        self,
        org_id: uuid.UUID,
        user_id: uuid.UUID,
        workspace_id: uuid.UUID | None = None,
        permissions: list[str] | None = None,
    ) -> None:
        """Initialize security context.
        
        Args:
            org_id: Organization ID
            user_id: User ID
            workspace_id: Workspace ID
            permissions: User permissions
        """
        self.org_id = org_id
        self.user_id = user_id
        self.workspace_id = workspace_id
        self.permissions = permissions or []
    
    def has_permission(self, permission: str) -> bool:
        """Check if user has permission.
        
        Args:
            permission: Permission to check
            
        Returns:
            True if user has permission
        """
        return permission in self.permissions
    
    def require_permission(self, permission: str) -> None:
        """Require permission, raising exception if not present.
        
        Args:
            permission: Required permission
            
        Raises:
            PermissionError: If user lacks permission
        """
        if not self.has_permission(permission):
            raise PermissionError(f"Missing required permission: {permission}")
    
    def is_in_workspace(self, workspace_id: uuid.UUID) -> bool:
        """Check if context is in workspace.
        
        Args:
            workspace_id: Workspace ID
            
        Returns:
            True if in workspace or context is org-wide
        """
        return self.workspace_id is None or self.workspace_id == workspace_id