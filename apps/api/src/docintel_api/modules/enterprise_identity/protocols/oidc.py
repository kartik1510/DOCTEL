"""OpenID Connect (OIDC) protocol implementation.

Per Sprint 12 requirements for Enterprise Identity & Access.
Implements OIDC authorization code flow, token validation, and UserInfo handling.
"""

from __future__ import annotations

import hashlib
import secrets
import time
from typing import Any
from urllib.parse import urlencode, urlparse

import httpx
from jose import jwk, jws
from jose.exceptions import JWSError, JWTError

from docintel_api.kernel.log import get_logger

logger = get_logger(__name__)


class OIDCProtocolError(Exception):
    """Base exception for OIDC protocol errors."""
    pass


class OIDCValidationError(OIDCProtocolError):
    """Raised when OIDC validation fails."""
    pass


class OIDCConfigurationError(OIDCProtocolError):
    """Raised when OIDC configuration is invalid."""
    pass


class OIDCClient:
    """OIDC client for authentication operations."""

    def __init__(self, config: dict[str, Any], encrypted_secrets: dict[str, str] | None = None) -> None:
        """Initialize OIDC client.
        
        Args:
            config: OIDC configuration dictionary
            encrypted_secrets: Dictionary containing encrypted secrets
        """
        self.config = config
        self.encrypted_secrets = encrypted_secrets or {}
        self.client_id = config.get("client_id", "")
        self.client_secret = encrypted_secrets.get("client_secret") if encrypted_secrets else None
        self.issuer = config.get("issuer", "")
        self.scopes = config.get("scopes", ["openid", "profile", "email"])
        
        # Endpoints
        self.authorization_endpoint = config.get("authorization_endpoint", "")
        self.token_endpoint = config.get("token_endpoint", "")
        self.userinfo_endpoint = config.get("userinfo_endpoint", "")
        self.jwks_uri = config.get("jwks_uri", "")
        self.end_session_endpoint = config.get("end_session_endpoint", "")
        
        # Flow settings
        self.response_type = config.get("response_type", "code")
        self.response_mode = config.get("response_mode")
        self.grant_type = config.get("grant_type", "authorization_code")
        self.token_endpoint_auth_method = config.get("token_endpoint_auth_method", "client_secret_post")
        
        # Security settings
        self.pkce_enabled = config.get("pkce_enabled", True)
        self.nonce_enabled = config.get("nonce_enabled", True)
        self.code_challenge_method = config.get("code_challenge_method", "S256")
        
        # Token validation
        self.id_token_signed_response_alg = config.get("id_token_signed_response_alg", "RS256")
        self.id_token_encrypted_response_alg = config.get("id_token_encrypted_response_alg")
        self.id_token_encrypted_response_enc = config.get("id_token_encrypted_response_enc")

    async def discover_endpoints(self, issuer: str | None = None) -> dict[str, Any]:
        """Discover OIDC endpoints via discovery document.
        
        Args:
            issuer: Issuer URL (defaults to configured issuer)
            
        Returns:
            Dictionary containing discovered endpoints
        """
        issuer_url = issuer or self.issuer
        
        if not issuer_url:
            raise OIDCConfigurationError("No issuer URL configured or provided")
        
        # Append .well-known/openid-configuration if not already present
        discovery_url = issuer_url
        if not discovery_url.endswith("/.well-known/openid-configuration"):
            discovery_url = discovery_url.rstrip("/") + "/.well-known/openid-configuration"
        
        try:
            async with httpx.AsyncClient() as client:
                response = await client.get(discovery_url)
                response.raise_for_status()
                discovery_data = response.json()
                
                # Update client configuration
                self.authorization_endpoint = discovery_data.get("authorization_endpoint", "")
                self.token_endpoint = discovery_data.get("token_endpoint", "")
                self.userinfo_endpoint = discovery_data.get("userinfo_endpoint", "")
                self.jwks_uri = discovery_data.get("jwks_uri", "")
                self.end_session_endpoint = discovery_data.get("end_session_endpoint", "")
                self.issuer = discovery_data.get("issuer", "")
                
                return discovery_data
        
        except httpx.HTTPError as e:
            raise OIDCConfigurationError(f"Failed to fetch discovery document: {e}")
        except Exception as e:
            raise OIDCConfigurationError(f"Failed to parse discovery document: {e}")

    def build_authorization_url(
        self,
        redirect_uri: str,
        state: str,
        scopes: list[str] | None = None,
        code_challenge: dict[str, str] | None = None,
        nonce: str | None = None,
        **kwargs: Any,
    ) -> str:
        """Build OIDC authorization URL.
        
        Args:
            redirect_uri: Redirect URI for callback
            state: State parameter for CSRF protection
            scopes: OAuth scopes to request
            code_challenge: PKCE code challenge dict with 'challenge' and 'verifier'
            nonce: Nonce parameter for token validation
            **kwargs: Additional parameters
            
        Returns:
            Complete authorization URL
        """
        if not self.authorization_endpoint:
            raise OIDCConfigurationError("No authorization endpoint configured")
        
        auth_params = {
            "client_id": self.client_id,
            "response_type": self.response_type,
            "redirect_uri": redirect_uri,
            "state": state,
            "scope": " ".join(scopes or self.scopes),
        }
        
        # Add response mode if specified
        if self.response_mode:
            auth_params["response_mode"] = self.response_mode
        
        # Add PKCE parameters if enabled
        if self.pkce_enabled and code_challenge:
            auth_params["code_challenge"] = code_challenge["challenge"]
            auth_params["code_challenge_method"] = self.code_challenge_method
        
        # Add nonce if enabled
        if self.nonce_enabled:
            auth_params["nonce"] = nonce or state
        
        # Add custom parameters
        auth_params.update(kwargs)
        
        return f"{self.authorization_endpoint}?{urlencode(auth_params)}"

    async def exchange_code_for_token(
        self,
        code: str,
        redirect_uri: str,
        state: str | None = None,
        code_verifier: str | None = None,
    ) -> dict[str, Any]:
        """Exchange authorization code for tokens.
        
        Args:
            code: Authorization code from provider
            redirect_uri: Redirect URI used in initial request
            state: State parameter from initial request
            code_verifier: PKCE code verifier
            
        Returns:
            Dictionary containing tokens and metadata
        """
        if not self.token_endpoint:
            raise OIDCConfigurationError("No token endpoint configured")
        
        token_data = {
            "grant_type": self.grant_type,
            "code": code,
            "redirect_uri": redirect_uri,
        }
        
        # Add client credentials based on auth method
        if self.token_endpoint_auth_method == "client_secret_post":
            if self.client_secret:
                token_data["client_id"] = self.client_id
                token_data["client_secret"] = self.client_secret
        elif self.token_endpoint_auth_method == "client_secret_basic":
            # Will be handled via Basic Auth header
            pass
        else:
            token_data["client_id"] = self.client_id
        
        # Add PKCE verifier if provided
        if self.pkce_enabled and code_verifier:
            token_data["code_verifier"] = code_verifier
        
        try:
            headers = {}
            if self.token_endpoint_auth_method == "client_secret_basic":
                import base64
                credentials = f"{self.client_id}:{self.client_secret}"
                encoded_credentials = base64.b64encode(credentials.encode()).decode()
                headers["Authorization"] = f"Basic {encoded_credentials}"
            
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    self.token_endpoint,
                    data=token_data,
                    headers=headers,
                )
                response.raise_for_status()
                return response.json()
        
        except httpx.HTTPError as e:
            logger.error(f"Token exchange failed: {e}")
            raise OIDCProtocolError(f"Failed to exchange code for tokens: {e}")
        except Exception as e:
            raise OIDCProtocolError(f"Unexpected error during token exchange: {e}")

    async def validate_id_token(
        self,
        id_token: str,
        nonce: str | None = None,
        max_age: int | None = None,
    ) -> dict[str, Any]:
        """Validate and decode ID token.
        
        Args:
            id_token: JWT ID token string
            nonce: Expected nonce value
            max_age: Maximum age of token in seconds
            
        Returns:
            Dictionary containing decoded ID token claims
        """
        if not self.jwks_uri:
            # Try to discover endpoints if JWKS URI not configured
            await self.discover_endpoints()
        
        try:
            # Get unverified header to find key ID
            unverified_header = jws.get_unverified_header(id_token)
            kid = unverified_header.get("kid")
            alg = unverified_header.get("alg")
            
            # Verify algorithm matches expected
            if alg != self.id_token_signed_response_alg:
                raise OIDCValidationError(
                    f"ID token signed with unexpected algorithm. "
                    f"Expected: {self.id_token_signed_response_alg}, Got: {alg}"
                )
            
            # Fetch signing keys
            signing_key = await self._get_signing_key(kid)
            
            # Verify and decode token
            options = {
                "verify_signature": True,
                "verify_aud": True,
                "verify_iat": True,
                "verify_exp": True,
                "verify_iss": True,
                "verify_nbf": True,
            }
            
            payload = jws.verify(
                id_token,
                signing_key,
                algorithms=[self.id_token_signed_response_alg],
                audience=self.client_id,
                issuer=self.issuer,
                options=options,
            )
            
            claims = self._decode_payload(payload)
            
            # Validate nonce if required
            if self.nonce_enabled and nonce:
                if claims.get("nonce") != nonce:
                    raise OIDCValidationError("Nonce mismatch in ID token")
            
            # Validate max_age if provided
            if max_age is not None:
                iat = claims.get("iat")
                if iat:
                    token_age = int(time.time()) - iat
                    if token_age > max_age:
                        raise OIDCValidationError(f"ID token too old (age: {token_age}s, max: {max_age}s)")
            
            # Validate required claims
            required_claims = ["iss", "sub", "aud", "exp", "iat"]
            missing_claims = [claim for claim in required_claims if claim not in claims]
            if missing_claims:
                raise OIDCValidationError(f"ID token missing required claims: {missing_claims}")
            
            return claims
        
        except (JWSError, JWTError) as e:
            raise OIDCValidationError(f"Invalid ID token: {e}")

    async def _get_signing_key(self, kid: str | None = None) -> dict[str, Any]:
        """Get signing key from JWKS endpoint.
        
        Args:
            kid: Key ID (optional)
            
        Returns:
            Dictionary containing signing key
        """
        try:
            async with httpx.AsyncClient() as client:
                response = await client.get(self.jwks_uri)
                response.raise_for_status()
                jwks_data = response.json()
            
            keys = jwks_data.get("keys", [])
            
            if not keys:
                raise OIDCConfigurationError("No keys found in JWKS endpoint")
            
            # If KID is specified, find matching key
            if kid:
                for key in keys:
                    if key.get("kid") == kid:
                        return key
                raise OIDCConfigurationError(f"No matching key found for KID: {kid}")
            
            # If no KID, use first key (not recommended for production)
            logger.warning("Using first key from JWKS (KID not specified)")
            return keys[0]
        
        except httpx.HTTPError as e:
            raise OIDCConfigurationError(f"Failed to fetch JWKS: {e}")

    def _decode_payload(self, payload: bytes) -> dict[str, Any]:
        """Decode JWT payload.
        
        Args:
            payload: Raw JWT payload bytes
            
        Returns:
            Dictionary containing decoded claims
        """
        try:
            import json
            return json.loads(payload.decode("utf-8"))
        except Exception as e:
            raise OIDCValidationError(f"Failed to decode token payload: {e}")

    async def get_userinfo(self, access_token: str) -> dict[str, Any]:
        """Get user information from UserInfo endpoint.
        
        Args:
            access_token: Access token from provider
            
        Returns:
            Dictionary containing user information
        """
        if not self.userinfo_endpoint:
            raise OIDCConfigurationError("No UserInfo endpoint configured")
        
        try:
            headers = {"Authorization": f"Bearer {access_token}"}
            
            async with httpx.AsyncClient() as client:
                response = await client.get(self.userinfo_endpoint, headers=headers)
                response.raise_for_status()
                return response.json()
        
        except httpx.HTTPError as e:
            logger.error(f"UserInfo request failed: {e}")
            raise OIDCProtocolError(f"Failed to get user info: {e}")

    async def refresh_token(self, refresh_token: str) -> dict[str, Any]:
        """Refresh access token using refresh token.
        
        Args:
            refresh_token: Refresh token from initial authentication
            
        Returns:
            Dictionary containing new tokens
        """
        if not self.token_endpoint:
            raise OIDCConfigurationError("No token endpoint configured")
        
        token_data = {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
        }
        
        if self.token_endpoint_auth_method == "client_secret_post":
            if self.client_secret:
                token_data["client_id"] = self.client_id
                token_data["client_secret"] = self.client_secret
        elif self.token_endpoint_auth_method == "client_secret_basic":
            # Will be handled via Basic Auth header
            pass
        else:
            token_data["client_id"] = self.client_id
        
        try:
            headers = {}
            if self.token_endpoint_auth_method == "client_secret_basic":
                import base64
                credentials = f"{self.client_id}:{self.client_secret}"
                encoded_credentials = base64.b64encode(credentials.encode()).decode()
                headers["Authorization"] = f"Basic {encoded_credentials}"
            
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    self.token_endpoint,
                    data=token_data,
                    headers=headers,
                )
                response.raise_for_status()
                return response.json()
        
        except httpx.HTTPError as e:
            logger.error(f"Token refresh failed: {e}")
            raise OIDCProtocolError(f"Failed to refresh token: {e}")

    def build_logout_url(
        self,
        post_logout_redirect_uri: str | None = None,
        state: str | None = None,
    ) -> str:
        """Build logout URL for RP-initiated logout.
        
        Args:
            post_logout_redirect_uri: URI to redirect after logout
            state: State parameter for CSRF protection
            
        Returns:
            Logout URL or None if not supported
        """
        if not self.end_session_endpoint:
            logger.warning("End session endpoint not configured - logout may not be supported")
            return None
        
        logout_params = {
            "client_id": self.client_id,
        }
        
        if post_logout_redirect_uri:
            logout_params["post_logout_redirect_uri"] = post_logout_redirect_uri
        
        if state:
            logout_params["state"] = state
        
        return f"{self.end_session_endpoint}?{urlencode(logout_params)}"


class PKCEHelper:
    """Helper for PKCE (Proof Key for Code Exchange)."""

    @staticmethod
    def generate_code_verifier() -> str:
        """Generate a cryptographically random code verifier.
        
        Returns:
            Base64 URL-encoded random string
        """
        # Generate 32 random bytes
        random_bytes = secrets.token_bytes(32)
        # Base64 URL-encode without padding
        code_verifier = base64_url_encode_no_padding(random_bytes)
        return code_verifier

    @staticmethod
    def generate_code_challenge(code_verifier: str) -> str:
        """Generate code challenge from code verifier.
        
        Args:
            code_verifier: Code verifier string
            
        Returns:
            Base64 URL-encoded challenge
        """
        # SHA256 hash the verifier
        digest = hashlib.sha256(code_verifier.encode("utf-8")).digest()
        # Base64 URL-encode without padding
        code_challenge = base64_url_encode_no_padding(digest)
        return code_challenge

    @staticmethod
    def generate_pkce_pair() -> dict[str, str]:
        """Generate a PKCE code verifier and challenge pair.
        
        Returns:
            Dictionary containing 'verifier' and 'challenge'
        """
        verifier = PKCEHelper.generate_code_verifier()
        challenge = PKCEHelper.generate_code_challenge(verifier)
        return {
            "verifier": verifier,
            "challenge": challenge,
            "method": "S256",
        }


def base64_url_encode_no_padding(data: bytes) -> str:
    """Base64 URL-encode data without padding.
    
    Args:
        data: Bytes to encode
        
    Returns:
        Base64 URL-encoded string
    """
    import base64
    encoded = base64.urlsafe_b64encode(data)
    return encoded.decode("utf-8").rstrip("=")


class OIDCUtils:
    """Utility functions for OIDC operations."""

    @staticmethod
    def generate_state() -> str:
        """Generate a cryptographically random state parameter.
        
        Returns:
            Random state string
        """
        return secrets.token_urlsafe(32)

    @staticmethod
    def generate_nonce() -> str:
        """Generate a cryptographically random nonce parameter.
        
        Returns:
            Random nonce string
        """
        return secrets.token_urlsafe(32)

    @staticmethod
    def validate_redirect_uri(redirect_uri: str, allowed_uris: list[str]) -> bool:
        """Validate redirect URI against allowed list.
        
        Args:
            redirect_uri: Redirect URI to validate
            allowed_uris: List of allowed redirect URIs
            
        Returns:
            True if redirect URI is allowed
        """
        # Exact match
        if redirect_uri in allowed_uris:
            return True
        
        # Check for path-based matching (e.g., https://example.com/callback/*)
        for allowed_uri in allowed_uris:
            if allowed_uri.endswith("/*"):
                base = allowed_uri[:-2]
                if redirect_uri.startswith(base):
                    return True
        
        # Check for domain-based matching
        redirect_parsed = urlparse(redirect_uri)
        for allowed_uri in allowed_uris:
            allowed_parsed = urlparse(allowed_uri)
            if (
                redirect_parsed.scheme == allowed_parsed.scheme and
                redirect_parsed.netloc == allowed_parsed.netloc and
                redirect_parsed.path.startswith(allowed_parsed.path)
            ):
                return True
        
        return False

    @staticmethod
    def extract_user_info_from_claims(claims: dict[str, Any]) -> dict[str, Any]:
        """Extract user information from OIDC claims.
        
        Args:
            claims: Decoded ID token claims
            
        Returns:
            Dictionary containing user information
        """
        return {
            "external_id": claims.get("sub", ""),
            "external_username": claims.get("preferred_username", claims.get("email", "")),
            "external_email": claims.get("email", ""),
            "display_name": claims.get("name", ""),
            "first_name": claims.get("given_name", ""),
            "last_name": claims.get("family_name", ""),
            "attributes": {
                "email_verified": claims.get("email_verified"),
                "phone_number": claims.get("phone_number"),
                "address": claims.get("address"),
                "locale": claims.get("locale"),
                "updated_at": claims.get("updated_at"),
            },
        }


__all__ = [
    "OIDCProtocolError",
    "OIDCValidationError",
    "OIDCConfigurationError",
    "OIDCClient",
    "PKCEHelper",
    "OIDCUtils",
]