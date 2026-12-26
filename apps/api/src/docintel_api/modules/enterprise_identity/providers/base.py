"""Base identity provider interface.

Per Sprint 12 requirements for Enterprise Identity & Access.
Defines the contract for all identity provider implementations.
"""

from __future__ import annotations

import abc
from typing import Any
from uuid import UUID


class IdentityProviderError(Exception):
    """Base exception for identity provider errors."""
    pass


class ProviderConfigurationError(IdentityProviderError):
    """Raised when provider configuration is invalid."""
    pass


class ProviderAuthenticationError(IdentityProviderError):
    """Raised when authentication fails."""
    pass


class ProviderSynchronizationError(IdentityProviderError):
    """Raised when synchronization fails."""
    pass


class BaseIdentityProvider(abc.ABC):
    """Abstract base class for identity providers.
    
    All provider implementations (Azure AD, Okta, Google Workspace) must inherit
    from this class and implement the required methods.
    """

    def __init__(
        self,
        provider_id: UUID,
        org_id: UUID,
        config: dict[str, Any],
        *,
        encrypted_secrets: dict[str, str] | None = None,
    ) -> None:
        """Initialize the identity provider.
        
        Args:
            provider_id: UUID of the identity provider configuration
            org_id: UUID of the organization
            config: Provider configuration dictionary
            encrypted_secrets: Dictionary of encrypted secrets (client_secret, tokens, etc.)
        """
        self.provider_id = provider_id
        self.org_id = org_id
        self.config = config
        self.encrypted_secrets = encrypted_secrets or {}

    @abc.abstractmethod
    async def validate_configuration(self) -> bool:
        """Validate the provider configuration.
        
        Returns:
            True if configuration is valid
            
        Raises:
            ProviderConfigurationError: If configuration is invalid
        """
        pass

    @abc.abstractmethod
    async def initiate_authentication(
        self,
        *,
        redirect_uri: str,
        state: str,
        scopes: list[str] | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Initiate authentication flow.
        
        Args:
            redirect_uri: URI to redirect after authentication
            state: State parameter for CSRF protection
            scopes: OAuth scopes or SAML attributes to request
            **kwargs: Additional provider-specific parameters
            
        Returns:
            Dictionary containing authentication initiation details
            (e.g., auth_url for OIDC, saml_request for SAML)
        """
        pass

    @abc.abstractmethod
    async def handle_callback(
        self,
        *,
        request_data: dict[str, Any],
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Handle authentication callback from provider.
        
        Args:
            request_data: Callback data from provider
            **kwargs: Additional provider-specific parameters
            
        Returns:
            Dictionary containing user information and tokens
        """
        pass

    @abc.abstractmethod
    async def get_user_info(self, *, access_token: str) -> dict[str, Any]:
        """Get user information from provider.
        
        Args:
            access_token: Access token from provider
            
        Returns:
            Dictionary containing user information
        """
        pass

    @abc.abstractmethod
    async def refresh_access_token(self, *, refresh_token: str) -> dict[str, Any]:
        """Refresh an expired access token.
        
        Args:
            refresh_token: Refresh token from initial authentication
            
        Returns:
            Dictionary containing new tokens
        """
        pass

    async def logout(self, *, access_token: str, redirect_uri: str | None = None) -> dict[str, Any]:
        """Handle logout with the provider.
        
        Args:
            access_token: Access token to invalidate
            redirect_uri: Optional URI to redirect after logout
            
        Returns:
            Dictionary containing logout details (e.g., logout_url)
        """
        # Default implementation - some providers may not support logout
        return {"logout_url": redirect_uri}

    @abc.abstractmethod
    async def get_metadata(self) -> dict[str, Any]:
        """Get provider metadata.
        
        Returns:
            Dictionary containing provider metadata
        """
        pass


class SAMLMixin:
    """Mixin class for SAML-specific functionality."""

    async def generate_saml_request(self, *, sso_url: str, relay_state: str | None = None) -> str:
        """Generate SAML authentication request.
        
        Args:
            sso_url: Identity provider SSO URL
            relay_state: Optional relay state parameter
            
        Returns:
            Base64-encoded SAML request
        """
        raise NotImplementedError("Subclasses must implement generate_saml_request")

    async def validate_saml_response(self, *, saml_response: str) -> dict[str, Any]:
        """Validate SAML response from provider.
        
        Args:
            saml_response: Base64-encoded SAML response
            
        Returns:
            Dictionary containing extracted user information
        """
        raise NotImplementedError("Subclasses must implement validate_saml_response")


class OIDCMixin:
    """Mixin class for OIDC-specific functionality."""

    async def exchange_code_for_token(
        self,
        *,
        code: str,
        redirect_uri: str,
        state: str | None = None,
    ) -> dict[str, Any]:
        """Exchange authorization code for tokens.
        
        Args:
            code: Authorization code from provider
            redirect_uri: Redirect URI used in initial request
            state: State parameter from initial request
            
        Returns:
            Dictionary containing access_token, refresh_token, id_token, etc.
        """
        raise NotImplementedError("Subclasses must implement exchange_code_for_token")

    async def validate_id_token(self, *, id_token: str) -> dict[str, Any]:
        """Validate and decode ID token.
        
        Args:
            id_token: JWT ID token from provider
            
        Returns:
            Dictionary containing decoded ID token claims
        """
        raise NotImplementedError("Subclasses must implement validate_id_token")

    async def discover_endpoints(self, *, issuer: str) -> dict[str, Any]:
        """Discover OIDC endpoints via discovery document.
        
        Args:
            issuer: Issuer URL
            
        Returns:
            Dictionary containing discovered endpoints
        """
        raise NotImplementedError("Subclasses must implement discover_endpoints")


class SCIMMixin:
    """Mixin class for SCIM-specific functionality."""

    async def scim_list_users(
        self,
        *,
        filter_query: str | None = None,
        start_index: int = 1,
        count: int = 100,
    ) -> dict[str, Any]:
        """List users via SCIM.
        
        Args:
            filter_query: SCIM filter query
            start_index: Starting index for pagination
            count: Number of records to return
            
        Returns:
            Dictionary containing user list and pagination info
        """
        raise NotImplementedError("Subclasses must implement scim_list_users")

    async def scim_list_groups(
        self,
        *,
        filter_query: str | None = None,
        start_index: int = 1,
        count: int = 100,
    ) -> dict[str, Any]:
        """List groups via SCIM.
        
        Args:
            filter_query: SCIM filter query
            start_index: Starting index for pagination
            count: Number of records to return
            
        Returns:
            Dictionary containing group list and pagination info
        """
        raise NotImplementedError("Subclasses must implement scim_list_groups")

    async def scim_get_user(self, *, user_id: str) -> dict[str, Any]:
        """Get a specific user via SCIM.
        
        Args:
            user_id: SCIM user ID
            
        Returns:
            Dictionary containing user information
        """
        raise NotImplementedError("Subclasses must implement scim_get_user")

    async def scim_get_group(self, *, group_id: str) -> dict[str, Any]:
        """Get a specific group via SCIM.
        
        Args:
            group_id: SCIM group ID
            
        Returns:
            Dictionary containing group information
        """
        raise NotImplementedError("Subclasses must implement scim_get_group")


class SynchronizationMixin:
    """Mixin class for user/group synchronization functionality."""

    async def synchronize_users(
        self,
        *,
        full_sync: bool = False,
        delta_token: str | None = None,
    ) -> tuple[list[dict[str, Any]], str | None, dict[str, Any]]:
        """Synchronize users from provider.
        
        Args:
            full_sync: Whether to perform full sync (vs incremental)
            delta_token: Token for incremental synchronization
            
        Returns:
            Tuple of (user_data_list, next_delta_token, sync_stats)
        """
        raise NotImplementedError("Subclasses must implement synchronize_users")

    async def synchronize_groups(
        self,
        *,
        full_sync: bool = False,
        delta_token: str | None = None,
    ) -> tuple[list[dict[str, Any]], str | None, dict[str, Any]]:
        """Synchronize groups from provider.
        
        Args:
            full_sync: Whether to perform full sync (vs incremental)
            delta_token: Token for incremental synchronization
            
        Returns:
            Tuple of (group_data_list, next_delta_token, sync_stats)
        """
        raise NotImplementedError("Subclasses must implement synchronize_groups")

    async def map_attributes(
        self,
        *,
        external_attributes: dict[str, Any],
        attribute_mapping: dict[str, str],
    ) -> dict[str, Any]:
        """Map external attributes to internal format.
        
        Args:
            external_attributes: Raw attributes from provider
            attribute_mapping: Mapping rules
            
        Returns:
            Dictionary containing mapped attributes
        """
        mapped_attributes: dict[str, Any] = {}
        
        for internal_key, external_key in attribute_mapping.items():
            if external_key in external_attributes:
                mapped_attributes[internal_key] = external_attributes[external_key]
        
        # Include unmapped attributes
        for key, value in external_attributes.items():
            if key not in attribute_mapping.values():
                mapped_attributes[key] = value
        
        return mapped_attributes


class JITProvisioningMixin:
    """Mixin class for Just-In-Time provisioning functionality."""

    async def provision_user(
        self,
        *,
        user_info: dict[str, Any],
        organization_id: UUID,
        default_role_id: UUID | None = None,
    ) -> dict[str, Any]:
        """Provision a new user via JIT provisioning.
        
        Args:
            user_info: User information from identity provider
            organization_id: Organization ID to provision user in
            default_role_id: Optional default role to assign
            
        Returns:
            Dictionary containing provisioned user information
        """
        raise NotImplementedError("Subclasses must implement provision_user")

    async def map_groups_to_roles(
        self,
        *,
        user_groups: list[str],
        group_mappings: list[dict[str, Any]],
    ) -> list[UUID]:
        """Map external groups to internal RBAC roles.
        
        Args:
            user_groups: List of external group names/IDs
            group_mappings: List of group mapping configurations
            
        Returns:
            List of role IDs the user should have
        """
        role_ids: list[UUID] = []
        
        for user_group in user_groups:
            for mapping in group_mappings:
                if (
                    mapping["external_group_id"] == user_group or
                    mapping["external_group_name"] == user_group
                ):
                    if mapping["enabled"]:
                        role_ids.append(UUID(mapping["role_id"]))
        
        # Sort by priority (highest first)
        if role_ids:
            role_ids = list(set(role_ids))  # Remove duplicates
        
        return role_ids


class BaseSAMLProvider(SAMLMixin, SynchronizationMixin, JITProvisioningMixin, BaseIdentityProvider):
    """Base class for SAML 2.0 providers."""

    async def initiate_authentication(
        self,
        *,
        redirect_uri: str,
        state: str,
        scopes: list[str] | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Initiate SAML authentication."""
        relay_state = kwargs.get("relay_state", state)
        saml_request = await self.generate_saml_request(
            sso_url=self.config.get("idp_sso_url", ""),
            relay_state=relay_state,
        )
        return {
            "saml_request": saml_request,
            "relay_state": relay_state,
            "sso_url": self.config.get("idp_sso_url", ""),
        }

    async def handle_callback(
        self,
        *,
        request_data: dict[str, Any],
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Handle SAML response callback."""
        saml_response = request_data.get("SAMLResponse", "")
        user_info = await self.validate_saml_response(saml_response=saml_response)
        return user_info

    async def get_user_info(self, *, access_token: str) -> dict[str, Any]:
        """SAML doesn't have separate user info endpoint."""
        raise NotImplementedError("SAML doesn't support separate user info calls")

    async def refresh_access_token(self, *, refresh_token: str) -> dict[str, Any]:
        """SAML doesn't use refresh tokens."""
        raise NotImplementedError("SAML doesn't support refresh tokens")


class BaseOIDCProvider(OIDCMixin, SCIMMixin, SynchronizationMixin, JITProvisioningMixin, BaseIdentityProvider):
    """Base class for OIDC providers."""

    async def initiate_authentication(
        self,
        *,
        redirect_uri: str,
        state: str,
        scopes: list[str] | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Initiate OIDC authentication."""
        auth_url = self._build_authorization_url(
            redirect_uri=redirect_uri,
            state=state,
            scopes=scopes or self.config.get("scopes", []),
            **kwargs,
        )
        return {"auth_url": auth_url, "state": state}

    def _build_authorization_url(
        self,
        *,
        redirect_uri: str,
        state: str,
        scopes: list[str],
        **kwargs: Any,
    ) -> str:
        """Build OIDC authorization URL."""
        raise NotImplementedError("Subclasses must implement _build_authorization_url")

    async def handle_callback(
        self,
        *,
        request_data: dict[str, Any],
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Handle OIDC callback."""
        code = request_data.get("code", "")
        state = request_data.get("state", "")
        redirect_uri = kwargs.get("redirect_uri", "")
        
        tokens = await self.exchange_code_for_token(
            code=code,
            redirect_uri=redirect_uri,
            state=state,
        )
        
        # Extract user info from ID token
        id_token = tokens.get("id_token", "")
        user_info = await self.validate_id_token(id_token=id_token)
        
        # Optionally call UserInfo endpoint for additional data
        if "userinfo_endpoint" in self.config:
            try:
                user_info = await self.get_user_info(access_token=tokens.get("access_token", ""))
            except Exception:
                pass  # Use ID token data if UserInfo fails
        
        user_info["tokens"] = tokens
        return user_info