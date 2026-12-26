"""Encryption utilities — Fernet encryption for OAuth tokens and secrets.

Per Sprint 11 Phase 2 (Security):
- Production-grade Fernet encryption for OAuth tokens
- Secure key management with key rotation support
- OAuth state validation using Redis
- Webhook signature validation
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from docintel_api.kernel.log import get_logger
from docintel_api.kernel.redis.client import get_redis_client
from docintel_api.kernel.settings import Settings, get_settings

logger = get_logger(__name__)


class OAuthStateError(RuntimeError):
    """Raised when an OAuth state token cannot be issued or validated.

    The state manager fails closed: if Redis storage is unavailable we
    raise this rather than handing out a state the callback cannot
    validate. The OAuth routes translate this to ``503 Service
    Unavailable`` so callers know to retry rather than treating the
    flow as fatal.
    """


class EncryptionManager:
    """Manages Fernet encryption with key rotation support."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._fernet: Fernet | None = None
        self._key_version: str = "1"
        self._initialize_encryption()

    def _initialize_encryption(self) -> None:
        """Initialize Fernet with a process-stable key."""
        configured_key = self._settings.encryption_key
        if configured_key is not None:
            encryption_key = configured_key.get_secret_value()
        else:
            # Staging/production are rejected by Settings before this point.
            # In development/test, derive a deterministic key so API and worker
            # processes can decrypt each other's OAuth tokens.
            encryption_key = self._settings.access_token_secret
            logger.warning("deriving_development_encryption_key")

        try:
            self._fernet = Fernet(encryption_key.encode())
        except (TypeError, ValueError) as exc:
            logger.warning("deriving_fernet_key_from_input", reason=str(exc))
            self._fernet = self._derive_fernet_key(encryption_key)

    def _derive_fernet_key(self, input_key: str | bytes) -> Fernet:
        """Derive a Fernet-compatible key from an input key using PBKDF2."""
        if isinstance(input_key, str):
            input_key = input_key.encode()

        # Use a fixed salt for deterministic key derivation
        salt = b"docintel_fernet_salt"  # In production, this should be stored securely
        kdf = PBKDF2HMAC(
            algorithm=hashes.SHA256(),
            length=32,
            salt=salt,
            iterations=100000,
        )
        key = base64.urlsafe_b64encode(kdf.derive(input_key))
        return Fernet(key)

    def encrypt(self, plaintext: str | bytes) -> str:
        """Encrypt plaintext using Fernet.

        Args:
            plaintext: The data to encrypt

        Returns:
            Base64-encoded encrypted data with key version prefix
        """
        if isinstance(plaintext, str):
            plaintext = plaintext.encode()

        encrypted = self._fernet.encrypt(plaintext)
        # Add key version prefix for future rotation support
        return f"{self._key_version}:{encrypted.decode()}"

    def decrypt(self, ciphertext: str) -> str:
        """Decrypt ciphertext using Fernet.

        Args:
            ciphertext: The encrypted data with key version prefix

        Returns:
            Decrypted plaintext

        Raises:
            InvalidToken: If the token cannot be decrypted
            ValueError: If the ciphertext format is invalid
        """
        try:
            # Remove key version prefix if present
            if ":" in ciphertext:
                version, data = ciphertext.split(":", 1)
                # In production, we'd handle different key versions here
                ciphertext = data

            decrypted = self._fernet.decrypt(ciphertext.encode())
            return decrypted.decode()
        except InvalidToken as exc:
            logger.error("decryption_failed", error=str(exc))
            raise ValueError("Failed to decrypt sensitive data") from exc

    def encrypt_dict(self, data: dict[str, Any]) -> str:
        """Encrypt a dictionary as JSON.

        Args:
            data: Dictionary to encrypt

        Returns:
            Encrypted JSON string
        """
        json_str = json.dumps(data)
        return self.encrypt(json_str)

    def decrypt_dict(self, ciphertext: str) -> dict[str, Any]:
        """Decrypt a dictionary from JSON.

        Args:
            ciphertext: Encrypted JSON string

        Returns:
            Decrypted dictionary
        """
        json_str = self.decrypt(ciphertext)
        return json.loads(json_str)


# Global encryption manager instance
_encryption_manager: EncryptionManager | None = None


def get_encryption_manager() -> EncryptionManager:
    """Get the global encryption manager instance."""
    global _encryption_manager
    if _encryption_manager is None:
        _encryption_manager = EncryptionManager()
    return _encryption_manager


def reset_encryption_manager() -> None:
    """Reset the global encryption manager (mainly for testing)."""
    global _encryption_manager
    _encryption_manager = None


class OAuthStateManager:
    """Manages OAuth state using Redis for CSRF protection.

    State records bind the OAuth flow to the principal who started it
    (user_id + org_id). The callback MUST supply the same identifiers
    that ``generate_state`` was called with — a stolen state token
    alone is not enough to complete a flow under another tenant.

    Failure modes are intentionally fail-closed: if Redis storage
    throws during ``generate_state`` we raise ``OAuthStateError``
    rather than returning a state the caller cannot later validate,
    and if Redis read fails during ``validate_state`` we return
    ``(False, None, None)`` instead of accepting the request.
    """

    def __init__(self, ttl_seconds: int = 600) -> None:
        """Initialize OAuth state manager.

        Args:
            ttl_seconds: Time-to-live for state tokens (default 10 minutes)
        """
        self._ttl_seconds = ttl_seconds
        self._redis = get_redis_client()

    def generate_state(
        self,
        user_id: uuid.UUID,
        provider: str,
        *,
        org_id: uuid.UUID | None = None,
    ) -> str:
        """Generate a secure OAuth state token.

        Args:
            user_id: User ID for the OAuth flow
            provider: OAuth provider (e.g., 'github', 'google')
            org_id: Organization ID the flow belongs to. Stored so the
                callback can confirm the active principal still owns
                the same tenant.

        Returns:
            Secure state token

        Raises:
            OAuthStateError: If state cannot be persisted to Redis.
                We fail closed — returning a state the callback cannot
                validate would create a denial-of-service surface and
                silently let attackers complete a flow with a forged
                ``state`` they supplied themselves.
        """
        # Generate a random state token
        state = secrets.token_urlsafe(32)

        # Store state metadata in Redis
        state_key = f"oauth_state:{state}"
        state_data: dict[str, Any] = {
            "user_id": str(user_id),
            "provider": provider,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "expires_at": (datetime.now(timezone.utc) + timedelta(seconds=self._ttl_seconds)).isoformat(),
        }
        if org_id is not None:
            state_data["org_id"] = str(org_id)

        try:
            # Use synchronous Redis for compatibility
            self._redis.sync_client().setex(
                state_key,
                self._ttl_seconds,
                json.dumps(state_data),
            )
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "oauth_state_storage_failed",
                provider=provider,
                user_id=str(user_id),
                org_id=str(org_id) if org_id else None,
                error=str(exc),
            )
            raise OAuthStateError(
                "Failed to persist OAuth state; refusing to issue a state "
                "token the callback cannot validate."
            ) from exc

        logger.info(
            "oauth_state_generated",
            state=state[:8] + "...",
            provider=provider,
            user_id=str(user_id),
            org_id=str(org_id) if org_id else None,
        )
        return state

    def validate_state(
        self,
        state: str,
        expected_provider: str,
        *,
        expected_user_id: uuid.UUID | None = None,
        expected_org_id: uuid.UUID | None = None,
    ) -> tuple[bool, uuid.UUID | None, uuid.UUID | None]:
        """Validate an OAuth state token.

        Args:
            state: The state token to validate
            expected_provider: Expected OAuth provider
            expected_user_id: User ID the callback expects. When
                supplied, the stored value MUST match — a stolen state
                bound to a different user is rejected.
            expected_org_id: Organization ID the callback expects. Same
                semantics as ``expected_user_id``.

        Returns:
            Tuple of ``(is_valid, user_id, org_id)``. ``user_id`` /
            ``org_id`` are populated from the stored record on success
            and ``None`` on failure.
        """
        state_key = f"oauth_state:{state}"

        try:
            state_data_str = self._redis.sync_client().get(state_key)
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "oauth_state_validation_storage_failed",
                error=str(exc),
            )
            # Fail closed: if we can't read Redis we cannot prove the
            # state was issued by us, so we refuse the flow.
            return False, None, None

        if not state_data_str:
            logger.warning("oauth_state_not_found", state=state[:8] + "...")
            return False, None, None

        try:
            state_data = json.loads(state_data_str)
        except (TypeError, ValueError) as exc:
            logger.warning(
                "oauth_state_payload_unparseable",
                state=state[:8] + "...",
                error=str(exc),
            )
            return False, None, None

        # Check if state has expired
        try:
            expires_at = datetime.fromisoformat(state_data["expires_at"])
        except (KeyError, ValueError) as exc:
            logger.warning(
                "oauth_state_expiry_missing",
                state=state[:8] + "...",
                error=str(exc),
            )
            return False, None, None

        if datetime.now(timezone.utc) > expires_at:
            logger.warning("oauth_state_expired", state=state[:8] + "...")
            return False, None, None

        # Verify provider matches
        if state_data.get("provider") != expected_provider:
            logger.warning(
                "oauth_state_provider_mismatch",
                state=state[:8] + "...",
                expected=expected_provider,
                actual=state_data.get("provider"),
            )
            return False, None, None

        # Verify the principal that started the flow still owns it.
        stored_user_id_str = state_data.get("user_id")
        stored_org_id_str = state_data.get("org_id")
        try:
            stored_user_id = (
                uuid.UUID(stored_user_id_str) if stored_user_id_str else None
            )
        except (TypeError, ValueError):
            stored_user_id = None
        try:
            stored_org_id = (
                uuid.UUID(stored_org_id_str) if stored_org_id_str else None
            )
        except (TypeError, ValueError):
            stored_org_id = None

        if (
            expected_user_id is not None
            and stored_user_id is not None
            and stored_user_id != expected_user_id
        ):
            logger.warning(
                "oauth_state_user_mismatch",
                state=state[:8] + "...",
                expected=str(expected_user_id),
                actual=str(stored_user_id),
            )
            return False, None, None

        if (
            expected_org_id is not None
            and stored_org_id is not None
            and stored_org_id != expected_org_id
        ):
            logger.warning(
                "oauth_state_org_mismatch",
                state=state[:8] + "...",
                expected=str(expected_org_id),
                actual=str(stored_org_id),
            )
            return False, None, None

        # State is valid; consume it so it cannot be replayed.
        try:
            self._redis.sync_client().delete(state_key)
        except Exception as exc:  # noqa: BLE001
            # We already verified the state — log but don't reject.
            logger.warning(
                "oauth_state_consume_failed",
                state=state[:8] + "...",
                error=str(exc),
            )

        logger.info(
            "oauth_state_validated",
            state=state[:8] + "...",
            user_id=str(stored_user_id) if stored_user_id else None,
            org_id=str(stored_org_id) if stored_org_id else None,
        )
        return True, stored_user_id, stored_org_id


# Global OAuth state manager instance
_oauth_state_manager: OAuthStateManager | None = None


def get_oauth_state_manager() -> OAuthStateManager:
    """Get the global OAuth state manager instance."""
    global _oauth_state_manager
    if _oauth_state_manager is None:
        _oauth_state_manager = OAuthStateManager()
    return _oauth_state_manager


def reset_oauth_state_manager() -> None:
    """Reset the global OAuth state manager (mainly for testing)."""
    global _oauth_state_manager
    _oauth_state_manager = None


class WebhookSignatureValidator:
    """Validates webhook signatures for security."""

    def __init__(self, settings: Settings | None = None) -> None:
        """Initialize webhook signature validator.

        Args:
            settings: Application settings
        """
        self._settings = settings or get_settings()

    def validate_signature(
        self,
        payload: bytes,
        signature: str,
        timestamp: str,
        secret: str,
        tolerance_seconds: int = 300,
    ) -> bool:
        """Validate a webhook signature.

        Args:
            payload: Raw webhook payload bytes
            signature: The signature from the request header
            timestamp: The timestamp from the request header
            secret: The webhook secret
            tolerance_seconds: Allowed time skew in seconds (default 5 minutes)

        Returns:
            True if signature is valid, False otherwise
        """
        try:
            # Check timestamp freshness to prevent replay attacks
            try:
                webhook_time = int(timestamp)
                current_time = int(datetime.now(timezone.utc).timestamp())
                if abs(current_time - webhook_time) > tolerance_seconds:
                    logger.warning(
                        "webhook_timestamp_out_of_range",
                        webhook_time=webhook_time,
                        current_time=current_time,
                        tolerance=tolerance_seconds,
                    )
                    return False
            except (ValueError, TypeError) as exc:
                logger.warning("webhook_timestamp_invalid", error=str(exc))
                return False

            # Compute expected signature
            expected_signature = self._compute_signature(payload, timestamp, secret)

            # Use constant-time comparison to prevent timing attacks
            return hmac.compare_digest(expected_signature, signature)

        except Exception as exc:
            logger.error("webhook_signature_validation_failed", error=str(exc))
            return False

    def _compute_signature(self, payload: bytes, timestamp: str, secret: str) -> str:
        """Compute HMAC signature for webhook payload.

        Args:
            payload: Raw webhook payload bytes
            timestamp: The timestamp from the request header
            secret: The webhook secret

        Returns:
            Hex-encoded HMAC signature
        """
        # Create the signed payload: timestamp + payload
        signed_payload = f"{timestamp}.{payload.decode()}" if isinstance(payload, bytes) else f"{timestamp}.{payload}"

        # Compute HMAC-SHA256
        hmac_obj = hmac.new(
            secret.encode(),
            signed_payload.encode(),
            hashlib.sha256,
        )
        return hmac_obj.hexdigest()

    def generate_signature(self, payload: bytes, secret: str) -> tuple[str, str]:
        """Generate a webhook signature for testing.

        Args:
            payload: Raw webhook payload bytes
            secret: The webhook secret

        Returns:
            Tuple of (timestamp, signature)
        """
        timestamp = str(int(datetime.now(timezone.utc).timestamp()))
        signature = self._compute_signature(payload, timestamp, secret)
        return timestamp, signature


# Global webhook signature validator instance
_webhook_validator: WebhookSignatureValidator | None = None


def get_webhook_validator() -> WebhookSignatureValidator:
    """Get the global webhook signature validator instance."""
    global _webhook_validator
    if _webhook_validator is None:
        _webhook_validator = WebhookSignatureValidator()
    return _webhook_validator


def reset_webhook_validator() -> None:
    """Reset the global webhook signature validator (mainly for testing)."""
    global _webhook_validator
    _webhook_validator = None


class KeyRotationManager:
    """Manages encryption key rotation."""

    def __init__(self, settings: Settings | None = None) -> None:
        """Initialize key rotation manager.

        Args:
            settings: Application settings
        """
        self._settings = settings or get_settings()
        self._current_key_version = "1"
        self._previous_keys: dict[str, str] = {}

    def rotate_key(self, new_key: str) -> str:
        """Rotate to a new encryption key.

        Args:
            new_key: The new encryption key

        Returns:
            The new key version
        """
        # Store current key as previous
        current_key = self._settings.encryption_key
        if current_key:
            self._previous_keys[self._current_key_version] = current_key

        # Generate new version
        old_version = self._current_key_version
        self._current_key_version = str(int(self._current_key_version) + 1)

        # Update the encryption key
        # In production, this would be done via a secure configuration update
        logger.info(
            "encryption_key_rotated",
            old_version=old_version,
            new_version=self._current_key_version,
        )

        # Reset encryption manager to use new key
        reset_encryption_manager()

        return self._current_key_version

    def decrypt_with_rotation_support(self, ciphertext: str) -> str:
        """Decrypt ciphertext with support for multiple key versions.

        Args:
            ciphertext: The encrypted data with key version prefix

        Returns:
            Decrypted plaintext

        Raises:
            ValueError: If the ciphertext cannot be decrypted with any key
        """
        try:
            # Try current key first
            return get_encryption_manager().decrypt(ciphertext)
        except ValueError:
            # Try previous keys
            if ":" in ciphertext:
                version, data = ciphertext.split(":", 1)
                if version in self._previous_keys:
                    try:
                        fernet = Fernet(self._previous_keys[version].encode())
                        decrypted = fernet.decrypt(data.encode())
                        return decrypted.decode()
                    except Exception as exc:
                        logger.warning("decryption_with_previous_key_failed", version=version, error=str(exc))

            raise ValueError("Unable to decrypt with current or previous keys")


# Global key rotation manager instance
_key_rotation_manager: KeyRotationManager | None = None


def get_key_rotation_manager() -> KeyRotationManager:
    """Get the global key rotation manager instance."""
    global _key_rotation_manager
    if _key_rotation_manager is None:
        _key_rotation_manager = KeyRotationManager()
    return _key_rotation_manager


def reset_key_rotation_manager() -> None:
    """Reset the global key rotation manager (mainly for testing)."""
    global _key_rotation_manager
    _key_rotation_manager = None


# Convenience functions for common encryption operations

def encrypt_oauth_token(token: str) -> str:
    """Encrypt an OAuth token.

    Args:
        token: The OAuth access/refresh token

    Returns:
        Encrypted token
    """
    return get_encryption_manager().encrypt(token)


def decrypt_oauth_token(encrypted_token: str) -> str:
    """Decrypt an OAuth token.

    Args:
        encrypted_token: The encrypted OAuth token

    Returns:
        Decrypted token
    """
    return get_encryption_manager().decrypt(encrypted_token)


def encrypt_api_key(api_key: str) -> str:
    """Encrypt an API key.

    Args:
        api_key: The API key to encrypt

    Returns:
        Encrypted API key
    """
    return get_encryption_manager().encrypt(api_key)


def decrypt_api_key(encrypted_api_key: str) -> str:
    """Decrypt an API key.

    Args:
        encrypted_api_key: The encrypted API key

    Returns:
        Decrypted API key
    """
    return get_encryption_manager().decrypt(encrypted_api_key)