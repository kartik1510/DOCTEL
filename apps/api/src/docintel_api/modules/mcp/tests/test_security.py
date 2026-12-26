"""MCP security service tests."""

import pytest
import uuid
from unittest.mock import AsyncMock, MagicMock

from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.modules.mcp.services.security_service import SecretManager, SecurityContext


@pytest.fixture
def db_session():
    """Mock database session."""
    return AsyncMock(spec=AsyncSession)


@pytest.fixture
def secret_manager(db_session):
    """Secret manager fixture."""
    return SecretManager(db_session, "test_encryption_key")


@pytest.fixture
def sample_org_id():
    """Sample organization ID."""
    return uuid.uuid4()


@pytest.fixture
def sample_tool_id():
    """Sample tool ID."""
    return uuid.uuid4()


class TestSecretManager:
    """Tests for SecretManager."""
    
    def test_encrypt_decrypt_secret(self, secret_manager):
        """Test encrypting and decrypting a secret."""
        secret = "my_super_secret_value"
        
        # Encrypt
        encrypted = secret_manager.encrypt_secret(secret)
        
        # Assert encrypted is different
        assert encrypted != secret
        assert encrypted.startswith("gAAA")  # Fernet base64 prefix
        
        # Decrypt
        decrypted = secret_manager.decrypt_secret(encrypted)
        
        # Assert original secret
        assert decrypted == secret
    
    def test_encrypt_decrypt_dict(self, secret_manager):
        """Test encrypting and decrypting a dictionary."""
        data = {
            "api_key": "secret_key_123",
            "token": "secret_token_456",
            "config": {
                "username": "user",
                "password": "pass",
            },
        }
        
        # Encrypt
        encrypted = secret_manager.encrypt_dict(data)
        
        # Decrypt
        decrypted = secret_manager.decrypt_dict(encrypted)
        
        # Assert original data
        assert decrypted == data
    
    def test_sanitize_for_logging(self, secret_manager):
        """Test sanitizing data for logging."""
        data = {
            "username": "user",
            "password": "secret123",
            "api_key": "key_abc123xyz",
            "token": "short",
            "normal_field": "value",
            "nested": {
                "secret": "nested_secret",
                "public": "public_value",
            },
        }
        
        # Sanitize
        sanitized = secret_manager.sanitize_for_logging(data)
        
        # Assert secrets are masked
        assert sanitized["username"] == "user"
        assert sanitized["password"] == "****"
        assert "key" in sanitized["api_key"]
        assert sanitized["api_key"] != "key_abc123xyz"
        assert sanitized["token"] == "****"
        assert sanitized["normal_field"] == "value"
        assert sanitized["nested"]["secret"] == "****"
        assert sanitized["nested"]["public"] == "public_value"
    
    @pytest.mark.asyncio
    async def test_store_tool_secret(
        self,
        secret_manager,
        db_session,
        sample_org_id,
        sample_tool_id,
    ):
        """Test storing a tool secret."""
        secret_key = "api_key"
        secret_value = "secret_api_key_123"
        
        # Mock tool
        mock_tool = MagicMock()
        mock_tool.configuration = {}
        
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = mock_tool
        db_session.execute.return_value = mock_result
        
        # Execute
        await secret_manager.store_tool_secret(
            sample_org_id,
            sample_tool_id,
            secret_key,
            secret_value,
        )
        
        # Assert
        assert secret_key in mock_tool.configuration
        assert mock_tool.configuration[secret_key].startswith("ENC:")
        db_session.commit.assert_called_once()
    
    @pytest.mark.asyncio
    async def test_get_tool_secret(
        self,
        secret_manager,
        db_session,
        sample_org_id,
        sample_tool_id,
    ):
        """Test retrieving a tool secret."""
        secret_key = "api_key"
        secret_value = "secret_api_key_123"
        
        # Mock tool with encrypted secret
        encrypted_value = secret_manager.encrypt_secret(secret_value)
        mock_tool = MagicMock()
        mock_tool.configuration = {
            secret_key: f"ENC:{encrypted_value}",
        }
        
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = mock_tool
        db_session.execute.return_value = mock_result
        
        # Execute
        result = await secret_manager.get_tool_secret(
            sample_org_id,
            sample_tool_id,
            secret_key,
        )
        
        # Assert
        assert result == secret_value
    
    @pytest.mark.asyncio
    async def test_get_tool_secret_not_found(
        self,
        secret_manager,
        db_session,
        sample_org_id,
        sample_tool_id,
    ):
        """Test retrieving non-existent secret."""
        secret_key = "nonexistent_key"
        
        # Mock tool without secret
        mock_tool = MagicMock()
        mock_tool.configuration = {}
        
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = mock_tool
        db_session.execute.return_value = mock_result
        
        # Execute
        result = await secret_manager.get_tool_secret(
            sample_org_id,
            sample_tool_id,
            secret_key,
        )
        
        # Assert
        assert result is None


class TestSecurityContext:
    """Tests for SecurityContext."""
    
    @pytest.fixture
    def security_context(self):
        """Security context fixture."""
        return SecurityContext(
            org_id=uuid.uuid4(),
            user_id=uuid.uuid4(),
            workspace_id=uuid.uuid4(),
            permissions=["tool.read", "tool.write"],
        )
    
    def test_has_permission_granted(self, security_context):
        """Test checking granted permission."""
        assert security_context.has_permission("tool.read") is True
        assert security_context.has_permission("tool.write") is True
    
    def test_has_permission_denied(self, security_context):
        """Test checking denied permission."""
        assert security_context.has_permission("tool.admin") is False
        assert security_context.has_permission("nonexistent") is False
    
    def test_require_permission_granted(self, security_context):
        """Test requiring granted permission."""
        # Should not raise
        security_context.require_permission("tool.read")
        security_context.require_permission("tool.write")
    
    def test_require_permission_denied(self, security_context):
        """Test requiring denied permission."""
        # Should raise
        with pytest.raises(PermissionError, match="Missing required permission"):
            security_context.require_permission("tool.admin")
    
    def test_is_in_workspace_same(self, security_context):
        """Test workspace check with same workspace."""
        assert security_context.is_in_workspace(security_context.workspace_id) is True
    
    def test_is_in_workspace_different(self, security_context):
        """Test workspace check with different workspace."""
        different_workspace = uuid.uuid4()
        assert security_context.is_in_workspace(different_workspace) is False
    
    def test_is_in_workspace_org_wide(self):
        """Test workspace check with org-wide context."""
        org_wide_context = SecurityContext(
            org_id=uuid.uuid4(),
            user_id=uuid.uuid4(),
            workspace_id=None,
            permissions=["tool.read"],
        )
        
        # Org-wide should match any workspace
        any_workspace = uuid.uuid4()
        assert org_wide_context.is_in_workspace(any_workspace) is True
    
    def test_security_context_properties(self, security_context):
        """Test security context properties."""
        assert isinstance(security_context.org_id, uuid.UUID)
        assert isinstance(security_context.user_id, uuid.UUID)
        assert isinstance(security_context.workspace_id, uuid.UUID)
        assert isinstance(security_context.permissions, list)
        assert len(security_context.permissions) == 2