"""Test encryption utilities - Fernet encryption, OAuth state validation, webhook signatures."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.fernet import Fernet

from docintel_api.kernel.encryption import (
    EncryptionManager,
    OAuthStateManager,
    WebhookSignatureValidator,
    KeyRotationManager,
    encrypt_oauth_token,
    decrypt_oauth_token,
    encrypt_api_key,
    decrypt_api_key,
    get_encryption_manager,
    get_oauth_state_manager,
    get_webhook_validator,
    reset_encryption_manager,
    reset_oauth_state_manager,
    reset_webhook_validator,
)


class TestEncryptionManager:
    """Test Fernet encryption manager."""

    def test_encrypt_decrypt_string(self) -> None:
        """Test basic string encryption and decryption."""
        manager = EncryptionManager()
        plaintext = "sensitive_oauth_token_value"

        encrypted = manager.encrypt(plaintext)
        assert encrypted != plaintext
        assert ":" in encrypted  # Key version prefix

        decrypted = manager.decrypt(encrypted)
        assert decrypted == plaintext

    def test_encrypt_decrypt_bytes(self) -> None:
        """Test bytes encryption and decryption."""
        manager = EncryptionManager()
        plaintext_bytes = b"sensitive_binary_data"

        encrypted = manager.encrypt(plaintext_bytes)
        decrypted = manager.decrypt(encrypted)

        assert decrypted == plaintext_bytes.decode()

    def test_encrypt_decrypt_dict(self) -> None:
        """Test dictionary encryption and decryption."""
        manager = EncryptionManager()
        data = {
            "access_token": "token123",
            "refresh_token": "refresh456",
            "expires_at": "2024-12-31T23:59:59Z",
        }

        encrypted = manager.encrypt_dict(data)
        decrypted = manager.decrypt_dict(encrypted)

        assert decrypted == data
        assert decrypted["access_token"] == "token123"

    def test_invalid_token_raises_error(self) -> None:
        """Test that invalid tokens raise appropriate errors."""
        manager = EncryptionManager()
        invalid_token = "invalid_token_data"

        with pytest.raises(ValueError, match="Failed to decrypt"):
            manager.decrypt(invalid_token)

    def test_malformed_token_raises_error(self) -> None:
        """Test that malformed tokens raise errors."""
        manager = EncryptionManager()
        malformed_token = "1:malformed_base64!@#$"

        with pytest.raises(ValueError, match="Failed to decrypt"):
            manager.decrypt(malformed_token)


class TestOAuthStateManager:
    """Test OAuth state management with Redis."""

    def test_generate_and_validate_state(self) -> None:
        """Test state generation and validation."""
        manager = OAuthStateManager()
        user_id = uuid.uuid4()
        provider = "google"

        state = manager.generate_state(user_id, provider)
        assert state
        assert len(state) == 43  # secrets.token_urlsafe(32) produces 43 chars

        is_valid, returned_user_id, _returned_org_id = manager.validate_state(
            state, provider
        )

        assert is_valid
        assert returned_user_id == user_id

    def test_state_validation_fails_for_wrong_provider(self) -> None:
        """Test that validation fails for wrong provider."""
        manager = OAuthStateManager()
        user_id = uuid.uuid4()

        state = manager.generate_state(user_id, "google")
        is_valid, returned_user_id, _ = manager.validate_state(state, "github")

        assert not is_valid
        assert returned_user_id is None

    def test_state_validation_rejects_mismatched_user(self) -> None:
        """Test that validation rejects a stolen state bound to a different user."""
        manager = OAuthStateManager()
        issued_for = uuid.uuid4()
        attacker = uuid.uuid4()

        state = manager.generate_state(issued_for, "google")

        is_valid, returned_user_id, _ = manager.validate_state(
            state, "google", expected_user_id=attacker
        )

        assert not is_valid
        assert returned_user_id is None

    def test_state_validation_accepts_when_principal_matches(self) -> None:
        """Test that validation succeeds when the principal matches."""
        manager = OAuthStateManager()
        user_id = uuid.uuid4()
        org_id = uuid.uuid4()

        state = manager.generate_state(user_id, "google", org_id=org_id)

        is_valid, returned_user_id, returned_org_id = manager.validate_state(
            state, "google", expected_user_id=user_id, expected_org_id=org_id
        )

        assert is_valid
        assert returned_user_id == user_id
        assert returned_org_id == org_id

    def test_state_consumed_after_validation(self) -> None:
        """Test that states are consumed after validation."""
        manager = OAuthStateManager()
        user_id = uuid.uuid4()

        state = manager.generate_state(user_id, "google")

        # First validation should succeed
        is_valid_1, _, _ = manager.validate_state(state, "google")
        assert is_valid_1

        # Second validation should fail (state consumed)
        is_valid_2, _, _ = manager.validate_state(state, "google")
        assert not is_valid_2

    def test_state_expiration(self) -> None:
        """Test that states expire after TTL."""
        manager = OAuthStateManager(ttl_seconds=1)  # 1 second TTL
        user_id = uuid.uuid4()

        state = manager.generate_state(user_id, "google")

        # Wait for state to expire
        import time
        time.sleep(2)

        is_valid, returned_user_id, _ = manager.validate_state(state, "google")
        assert not is_valid
        assert returned_user_id is None


class TestWebhookSignatureValidator:
    """Test webhook signature validation."""

    def test_generate_and_validate_signature(self) -> None:
        """Test signature generation and validation."""
        validator = WebhookSignatureValidator()
        payload = b'{"event": "file.created", "file_id": "123"}'
        secret = "webhook_secret_key"

        timestamp, signature = validator.generate_signature(payload, secret)
        is_valid = validator.validate_signature(payload, signature, timestamp, secret)

        assert is_valid

    def test_invalid_signature_fails(self) -> None:
        """Test that invalid signatures fail validation."""
        validator = WebhookSignatureValidator()
        payload = b'{"event": "file.created", "file_id": "123"}'
        secret = "webhook_secret_key"
        wrong_secret = "wrong_secret"

        timestamp, signature = validator.generate_signature(payload, secret)
        is_valid = validator.validate_signature(payload, signature, timestamp, wrong_secret)

        assert not is_valid

    def test_timestamp_validation_prevents_replay(self) -> None:
        """Test that timestamp validation prevents replay attacks."""
        validator = WebhookSignatureValidator()
        payload = b'{"event": "file.created", "file_id": "123"}'
        secret = "webhook_secret_key"

        # Use a very old timestamp
        old_timestamp = str(int((datetime.now(timezone.utc) - timedelta(hours=2)).timestamp()))
        _, signature = validator.generate_signature(payload, secret)

        is_valid = validator.validate_signature(payload, signature, old_timestamp, secret)
        assert not is_valid

    def test_future_timestamp_validation(self) -> None:
        """Test that future timestamps are rejected."""
        validator = WebhookSignatureValidator()
        payload = b'{"event": "file.created", "file_id": "123"}'
        secret = "webhook_secret_key"

        # Use a future timestamp
        future_timestamp = str(int((datetime.now(timezone.utc) + timedelta(hours=1)).timestamp()))
        _, signature = validator.generate_signature(payload, secret)

        is_valid = validator.validate_signature(payload, signature, future_timestamp, secret)
        assert not is_valid


class TestKeyRotationManager:
    """Test encryption key rotation."""

    def test_key_rotation(self) -> None:
        """Test key rotation functionality."""
        manager = KeyRotationManager()
        old_version = manager._current_key_version

        # Rotate to a new key
        new_key = Fernet.generate_key().decode()
        new_version = manager.rotate_key(new_key)

        assert new_version != old_version
        assert int(new_version) > int(old_version)

    def test_decrypt_with_rotation_support(self) -> None:
        """Test decryption with rotation support."""
        manager = KeyRotationManager()

        # Create a manager with the first key
        old_key = Fernet.generate_key().decode()
        first_version = manager.rotate_key(old_key)

        # Encrypt with the first key
        plaintext = "test_data"
        encrypted_1 = get_encryption_manager().encrypt(plaintext)

        # Rotate to a new key
        new_key = Fernet.generate_key().decode()
        second_version = manager.rotate_key(new_key)

        # Should still be able to decrypt old data using rotation manager
        decrypted = manager.decrypt_with_rotation_support(encrypted_1)
        assert decrypted == plaintext


class TestConvenienceFunctions:
    """Test convenience functions for common operations."""

    def test_encrypt_decrypt_oauth_token(self) -> None:
        """Test OAuth token encryption convenience functions."""
        token = "ya29.a0AfH6SMBx..."
        encrypted = encrypt_oauth_token(token)
        decrypted = decrypt_oauth_token(encrypted)

        assert decrypted == token

    def test_encrypt_decrypt_api_key(self) -> None:
        """Test API key encryption convenience functions."""
        api_key = "sk-1234567890abcdef"
        encrypted = encrypt_api_key(api_key)
        decrypted = decrypt_api_key(encrypted)

        assert decrypted == api_key


class TestGlobalInstances:
    """Test global instance management."""

    def test_get_encryption_manager_singleton(self) -> None:
        """Test that encryption manager is a singleton."""
        reset_encryption_manager()
        manager1 = get_encryption_manager()
        manager2 = get_encryption_manager()

        assert manager1 is manager2

    def test_get_oauth_state_manager_singleton(self) -> None:
        """Test that OAuth state manager is a singleton."""
        reset_oauth_state_manager()
        manager1 = get_oauth_state_manager()
        manager2 = get_oauth_state_manager()

        assert manager1 is manager2

    def test_get_webhook_validator_singleton(self) -> None:
        """Test that webhook validator is a singleton."""
        reset_webhook_validator()
        validator1 = get_webhook_validator()
        validator2 = get_webhook_validator()

        assert validator1 is validator2

    def test_reset_functions_work(self) -> None:
        """Test that reset functions create new instances."""
        reset_encryption_manager()
        manager1 = get_encryption_manager()
        reset_encryption_manager()
        manager2 = get_encryption_manager()

        assert manager1 is not manager2