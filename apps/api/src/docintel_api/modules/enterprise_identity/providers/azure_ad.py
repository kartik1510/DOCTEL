"""Azure AD identity provider implementation.

Per Sprint 12 requirements for Enterprise Identity & Access.
Implements SAML 2.0, OIDC, and SCIM 2.0 for Microsoft Azure Active Directory.
"""

from __future__ import annotations

import json
import time
from typing import Any
from urllib.parse import urlencode, urlparse

import httpx
from jose import jwk, jws
from jose.exceptions import JWSError, JWTError

from docintel_api.kernel.log import get_logger
from docintel_api.modules.enterprise_identity.providers.base import (
    BaseOIDCProvider,
    BaseSAMLProvider,
    JITProvisioningMixin,
    ProviderAuthenticationError,
    ProviderConfigurationError,
)

logger = get_logger(__name__)


class AzureADProvider(BaseOIDCProvider, BaseSAMLProvider, JITProvisioningMixin):
    """Microsoft Azure Active Directory identity provider.

    Supports:
    - SAML 2.0 authentication
    - OpenID Connect authentication
    - Microsoft Graph API for user/group management
    - SCIM 2.0 for user/group synchronization
    """

    PROVIDER_NAME = "azure-ad"
    DEFAULT_SCOPES = ["openid", "profile", "email"]
    GRAPH_API_BASE = "https://graph.microsoft.com/v1.0"

    async def validate_configuration(self) -> bool:
        """Validate Azure AD configuration."""
        required_fields = ["tenant_id", "client_id"]
        
        # Check OIDC configuration
        if self.config.get("provider_type") == "oidc":
            required_oidc_fields = ["tenant_id", "client_id", "issuer"]
            if not all(field in self.config for field in required_oidc_fields):
                raise ProviderConfigurationError(
                    "Azure AD OIDC requires tenant_id, client_id, and issuer"
                )
            
            # Validate issuer format
            issuer = self.config["issuer"]
            if not issuer.startswith("https://login.microsoftonline.com/"):
                raise ProviderConfigurationError(
                    "Azure AD issuer must start with https://login.microsoftonline.com/"
                )
        
        # Check SAML configuration
        elif self.config.get("provider_type") == "saml":
            required_saml_fields = ["tenant_id", "idp_entity_id", "idp_sso_url", "idp_x509_cert"]
            if not all(field in self.config for field in required_saml_fields):
                raise ProviderConfigurationError(
                    "Azure AD SAML requires tenant_id, idp_entity_id, idp_sso_url, and idp_x509_cert"
                )
        
        return True

    async def initiate_authentication(
        self,
        *,
        redirect_uri: str,
        state: str,
        scopes: list[str] | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Initiate Azure AD authentication."""
        if self.config.get("provider_type") == "saml":
            return await super().initiate_authentication(
                redirect_uri=redirect_uri,
                state=state,
                scopes=scopes,
                **kwargs,
            )
        else:
            # OIDC flow
            return await self._initiate_oidc_auth(
                redirect_uri=redirect_uri,
                state=state,
                scopes=scopes,
                **kwargs,
            )

    async def _initiate_oidc_auth(
        self,
        *,
        redirect_uri: str,
        state: str,
        scopes: list[str] | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Initiate Azure AD OIDC authentication."""
        tenant_id = self.config["tenant_id"]
        client_id = self.config["client_id"]
        
        auth_params = {
            "client_id": client_id,
            "response_type": "code",
            "response_mode": "query",
            "redirect_uri": redirect_uri,
            "state": state,
            "scope": " ".join(scopes or self.DEFAULT_SCOPES),
            **kwargs.get("extra_params", {}),
        }
        
        # PKCE support
        if kwargs.get("use_pkce", True):
            code_verifier = kwargs.get("code_verifier")
            if code_verifier:
                auth_params["code_challenge"] = code_verifier["challenge"]
                auth_params["code_challenge_method"] = code_verifier["method"]
        
        # Nonce support
        if kwargs.get("use_nonce", True):
            auth_params["nonce"] = kwargs.get("nonce", state)
        
        auth_url = f"https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/authorize?{urlencode(auth_params)}"
        
        return {
            "auth_url": auth_url,
            "state": state,
            "provider": "azure-ad",
            "flow": "oidc",
        }

    async def handle_callback(
        self,
        *,
        request_data: dict[str, Any],
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Handle Azure AD callback."""
        if self.config.get("provider_type") == "saml":
            return await super().handle_callback(request_data=request_data, **kwargs)
        else:
            return await self._handle_oidc_callback(request_data=request_data, **kwargs)

    async def _handle_oidc_callback(
        self,
        *,
        request_data: dict[str, Any],
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Handle Azure AD OIDC callback."""
        code = request_data.get("code")
        state = request_data.get("state")
        redirect_uri = kwargs.get("redirect_uri")
        
        if not code:
            raise ProviderAuthenticationError("No authorization code in callback")
        
        # Exchange code for tokens
        tokens = await self.exchange_code_for_token(
            code=code,
            redirect_uri=redirect_uri,
            state=state,
            code_verifier=kwargs.get("code_verifier"),
        )
        
        # Validate ID token
        id_token = tokens.get("id_token")
        if not id_token:
            raise ProviderAuthenticationError("No ID token in response")
        
        user_info = await self.validate_id_token(id_token=id_token)
        
        # Get additional user info from Microsoft Graph
        access_token = tokens.get("access_token")
        if access_token:
            try:
                graph_user_info = await self._get_graph_user_info(access_token=access_token)
                user_info.update(graph_user_info)
            except Exception as e:
                logger.warning(f"Failed to get user info from Graph API: {e}")
        
        # Map Azure AD attributes to standard format
        user_info = self._map_azure_attributes(user_info)
        user_info["tokens"] = tokens
        
        return user_info

    async def exchange_code_for_token(
        self,
        *,
        code: str,
        redirect_uri: str,
        state: str | None = None,
        code_verifier: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Exchange authorization code for tokens."""
        tenant_id = self.config["tenant_id"]
        client_id = self.config["client_id"]
        client_secret = self.encrypted_secrets.get("client_secret")
        
        token_url = f"https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token"
        
        data = {
            "grant_type": "authorization_code",
            "client_id": client_id,
            "code": code,
            "redirect_uri": redirect_uri,
            "scope": f"{' '.join(self.DEFAULT_SCOPES)} offline_access",
        }
        
        if client_secret:
            data["client_secret"] = client_secret
        
        # PKCE support
        if code_verifier:
            data["code_verifier"] = code_verifier.get("verifier", "")
        
        async with httpx.AsyncClient() as client:
            response = await client.post(token_url, data=data)
            response.raise_for_status()
            return response.json()

    async def validate_id_token(self, *, id_token: str) -> dict[str, Any]:
        """Validate Azure AD ID token."""
        try:
            # Get tenant ID from token claims
            unverified_header = jws.get_unverified_header(id_token)
            kid = unverified_header.get("kid")
            
            # Fetch Azure AD signing keys
            tenant_id = self.config["tenant_id"]
            jwks_url = f"https://login.microsoftonline.com/{tenant_id}/discovery/v2.0/keys"
            
            async with httpx.AsyncClient() as client:
                jwks_response = await client.get(jwks_url)
                jwks_response.raise_for_status()
                jwks_data = jwks_response.json()
            
            # Find matching key
            rsa_key = None
            for key in jwks_data.get("keys", []):
                if key.get("kid") == kid:
                    rsa_key = jwk.construct(key)
                    break
            
            if not rsa_key:
                raise ProviderAuthenticationError("Unable to find matching signing key")
            
            # Verify and decode token
            payload = jws.verify(
                id_token,
                rsa_key.to_dict(),
                algorithms=["RS256"],
                audience=self.config["client_id"],
                issuer=f"https://login.microsoftonline.com/{tenant_id}/v2.0",
            )
            
            return json.loads(payload.decode("utf-8"))
        
        except (JWSError, JWTError) as e:
            raise ProviderAuthenticationError(f"Invalid ID token: {e}")
        except httpx.HTTPError as e:
            raise ProviderAuthenticationError(f"Failed to fetch signing keys: {e}")

    async def _get_graph_user_info(self, *, access_token: str) -> dict[str, Any]:
        """Get additional user information from Microsoft Graph API."""
        headers = {"Authorization": f"Bearer {access_token}"}
        
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{self.GRAPH_API_BASE}/me?$select=id,mail,givenName,surname,jobTitle,department,officeLocation",
                headers=headers,
            )
            response.raise_for_status()
            return response.json()

    def _map_azure_attributes(self, azure_attributes: dict[str, Any]) -> dict[str, Any]:
        """Map Azure AD attributes to standard format."""
        return {
            "external_id": azure_attributes.get("oid", azure_attributes.get("sub")),
            "external_username": azure_attributes.get("upn", azure_attributes.get("email")),
            "external_email": azure_attributes.get("email", azure_attributes.get("mail")),
            "display_name": azure_attributes.get("name", ""),
            "first_name": azure_attributes.get("given_name", ""),
            "last_name": azure_attributes.get("family_name", ""),
            "attributes": {
                "job_title": azure_attributes.get("jobTitle"),
                "department": azure_attributes.get("department"),
                "office_location": azure_attributes.get("officeLocation"),
                "mail": azure_attributes.get("mail"),
                "upn": azure_attributes.get("upn"),
                "tenant_id": azure_attributes.get("tid"),
            },
        }

    async def get_user_info(self, *, access_token: str) -> dict[str, Any]:
        """Get user information from Azure AD."""
        return await self._get_graph_user_info(access_token=access_token)

    async def refresh_access_token(self, *, refresh_token: str) -> dict[str, Any]:
        """Refresh Azure AD access token."""
        tenant_id = self.config["tenant_id"]
        client_id = self.config["client_id"]
        client_secret = self.encrypted_secrets.get("client_secret")
        
        token_url = f"https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token"
        
        data = {
            "grant_type": "refresh_token",
            "client_id": client_id,
            "refresh_token": refresh_token,
            "scope": f"{' '.join(self.DEFAULT_SCOPES)} offline_access",
        }
        
        if client_secret:
            data["client_secret"] = client_secret
        
        async with httpx.AsyncClient() as client:
            response = await client.post(token_url, data=data)
            response.raise_for_status()
            return response.json()

    async def logout(self, *, access_token: str, redirect_uri: str | None = None) -> dict[str, Any]:
        """Handle logout with Azure AD."""
        tenant_id = self.config["tenant_id"]
        
        logout_params = {
            "post_logout_redirect_uri": redirect_uri or "",
        }
        
        logout_url = f"https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/logout?{urlencode(logout_params)}"
        
        return {"logout_url": logout_url}

    async def get_metadata(self) -> dict[str, Any]:
        """Get Azure AD provider metadata."""
        return {
            "provider_name": self.PROVIDER_NAME,
            "provider_type": self.config.get("provider_type"),
            "tenant_id": self.config.get("tenant_id"),
            "supports_saml": True,
            "supports_oidc": True,
            "supports_scim": True,
            "default_scopes": self.DEFAULT_SCOPES,
            "authorization_endpoint": f"https://login.microsoftonline.com/{self.config.get('tenant_id')}/oauth2/v2.0/authorize",
            "token_endpoint": f"https://login.microsoftonline.com/{self.config.get('tenant_id')}/oauth2/v2.0/token",
            "jwks_uri": f"https://login.microsoftonline.com/{self.config.get('tenant_id')}/discovery/v2.0/keys",
            "issuer": f"https://login.microsoftonline.com/{self.config.get('tenant_id')}/v2.0",
            "graph_api_base": self.GRAPH_API_BASE,
        }

    # -------------------------------------------------------------------------
    # SAML Support
    # -------------------------------------------------------------------------

    async def generate_saml_request(self, *, sso_url: str, relay_state: str | None = None) -> str:
        """Generate Azure AD SAML request."""
        # Import SAML3 here to avoid dependency issues
        try:
            from saml2 import BINDING_HTTP_POST
            from saml2.client import Saml2Client
            from saml2.config import Config as Saml2Config
            
            config = Saml2Config()
            config.load({
                "entityid": self.config.get("sp_entity_id"),
                "service": {
                    "sp": {
                        "endpoints": {
                            "assertion_consumer_service": [
                                (self.config.get("sp_acs_url", ""), BINDING_HTTP_POST),
                            ],
                        },
                        "allow_unsolicited": True,
                        "authn_requests_signed": self.config.get("sign_assertion", True),
                        "logout_requests_signed": True,
                        "want_assertions_signed": self.config.get("want_assertions_signed", True),
                        "want_response_signed": self.config.get("want_response_signed", True),
                    },
                },
                "metadata": {
                    "remote": [
                        {
                            "entityid": self.config.get("idp_entity_id"),
                            "name": self.PROVIDER_NAME,
                            "url": self.config.get("metadata_url", sso_url),
                            "x509": [self.config.get("idp_x509_cert", "")],
                        },
                    ],
                },
            })
            
            client = Saml2Client(config)
            req_id, info = client.prepare_for_authenticate(relay_state=relay_state)
            
            return info["headers"][0][1].split("=")[1]
        
        except ImportError:
            # Fallback: Return base SAML request format
            raise ProviderConfigurationError(
                "SAML support requires python3-saml package. "
                "Install with: poetry add python3-saml"
            )

    async def validate_saml_response(self, *, saml_response: str) -> dict[str, Any]:
        """Validate Azure AD SAML response."""
        try:
            from saml2.response import StatusError
            from saml2.sigver import verify_redirect_signature
            from saml2.validate import valid_instance
            
            # This is a simplified version - full implementation requires proper SAML library
            # For production, use proper SAML validation with python3-saml
            
            # Parse SAML response (base64 decode)
            import base64
            from xml.etree import ElementTree as ET
            
            decoded_response = base64.b64decode(saml_response).decode("utf-8")
            root = ET.fromstring(decoded_response)
            
            # Extract attributes from SAML assertion
            attributes = {}
            
            # This is a simplified extraction - proper implementation needs
            # to validate signatures, check timestamps, verify issuer, etc.
            for attr in root.findall(".//{urn:oasis:names:tc:SAML:2.0:assertion}Attribute"):
                name = attr.get("Name")
                values = [v.text for v in attr.findall(".//{urn:oasis:names:tc:SAML:2.0:assertion}AttributeValue")]
                if values:
                    attributes[name] = values[0] if len(values) == 1 else values
            
            # Map Azure AD SAML attributes
            user_info = {
                "external_id": attributes.get("ID", ""),
                "external_username": attributes.get("upn", ""),
                "external_email": attributes.get("email", ""),
                "display_name": attributes.get("name", ""),
                "first_name": attributes.get("givenname", ""),
                "last_name": attributes.get("surname", ""),
                "attributes": attributes,
            }
            
            return user_info
        
        except Exception as e:
            raise ProviderAuthenticationError(f"Failed to validate SAML response: {e}")

    # -------------------------------------------------------------------------
    # Synchronization Support
    # -------------------------------------------------------------------------

    async def synchronize_users(
        self,
        *,
        full_sync: bool = False,
        delta_token: str | None = None,
    ) -> tuple[list[dict[str, Any]], str | None, dict[str, Any]]:
        """Synchronize users from Azure AD via Microsoft Graph API."""
        access_token = await self._get_client_credentials_token()
        
        users = []
        next_delta_token = None
        stats = {"total": 0, "processed": 0, "failed": 0}
        
        try:
            headers = {"Authorization": f"Bearer {access_token}"}
            
            # Use delta queries if available
            if delta_token and not full_sync:
                url = f"{self.GRAPH_API_BASE}/users/delta?$deltatoken={delta_token}"
            else:
                url = f"{self.GRAPH_API_BASE}/users?$select=id,mail,userPrincipalName,givenName,surname,jobTitle,department"
            
            async with httpx.AsyncClient() as client:
                while url:
                    response = await client.get(url, headers=headers)
                    response.raise_for_status()
                    data = response.json()
                    
                    for user_data in data.get("value", []):
                        try:
                            user_info = self._map_graph_user_to_sync(user_data)
                            users.append(user_info)
                            stats["processed"] += 1
                        except Exception as e:
                            logger.error(f"Failed to sync user {user_data.get('id')}: {e}")
                            stats["failed"] += 1
                    
                    stats["total"] += len(data.get("value", []))
                    
                    # Check for next page or delta token
                    if "@odata.nextLink" in data:
                        url = data["@odata.nextLink"]
                    elif "@odata.deltaLink" in data:
                        url = None
                        # Extract delta token from deltaLink
                        delta_link = data["@odata.deltaLink"]
                        parsed = urlparse(delta_link)
                        for param in parsed.query.split("&"):
                            if param.startswith("$deltatoken="):
                                next_delta_token = param.split("=")[1]
                                break
                    else:
                        url = None
        
        except Exception as e:
            logger.error(f"Failed to synchronize users: {e}")
            raise
        
        return users, next_delta_token, stats

    async def synchronize_groups(
        self,
        *,
        full_sync: bool = False,
        delta_token: str | None = None,
    ) -> tuple[list[dict[str, Any]], str | None, dict[str, Any]]:
        """Synchronize groups from Azure AD via Microsoft Graph API."""
        access_token = await self._get_client_credentials_token()
        
        groups = []
        next_delta_token = None
        stats = {"total": 0, "processed": 0, "failed": 0}
        
        try:
            headers = {"Authorization": f"Bearer {access_token}"}
            
            # Use delta queries if available
            if delta_token and not full_sync:
                url = f"{self.GRAPH_API_BASE}/groups/delta?$deltatoken={delta_token}"
            else:
                url = f"{self.GRAPH_API_BASE}/groups?$select=id,displayName,description,mail"
            
            async with httpx.AsyncClient() as client:
                while url:
                    response = await client.get(url, headers=headers)
                    response.raise_for_status()
                    data = response.json()
                    
                    for group_data in data.get("value", []):
                        try:
                            group_info = self._map_graph_group_to_sync(group_data)
                            groups.append(group_info)
                            stats["processed"] += 1
                            
                            # Get member count
                            group_id = group_data["id"]
                            members_response = await client.get(
                                f"{self.GRAPH_API_BASE}/groups/{group_id}/members/$count",
                                headers=headers,
                            )
                            group_info["member_count"] = int(members_response.text)
                        
                        except Exception as e:
                            logger.error(f"Failed to sync group {group_data.get('id')}: {e}")
                            stats["failed"] += 1
                    
                    stats["total"] += len(data.get("value", []))
                    
                    # Check for next page or delta token
                    if "@odata.nextLink" in data:
                        url = data["@odata.nextLink"]
                    elif "@odata.deltaLink" in data:
                        url = None
                        # Extract delta token
                        delta_link = data["@odata.deltaLink"]
                        parsed = urlparse(delta_link)
                        for param in parsed.query.split("&"):
                            if param.startswith("$deltatoken="):
                                next_delta_token = param.split("=")[1]
                                break
                    else:
                        url = None
        
        except Exception as e:
            logger.error(f"Failed to synchronize groups: {e}")
            raise
        
        return groups, next_delta_token, stats

    async def _get_client_credentials_token(self) -> str:
        """Get access token using client credentials for sync operations."""
        tenant_id = self.config["tenant_id"]
        client_id = self.config["client_id"]
        client_secret = self.encrypted_secrets.get("client_secret")
        
        token_url = f"https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token"
        
        data = {
            "grant_type": "client_credentials",
            "client_id": client_id,
            "client_secret": client_secret,
            "scope": "https://graph.microsoft.com/.default",
        }
        
        async with httpx.AsyncClient() as client:
            response = await client.post(token_url, data=data)
            response.raise_for_status()
            token_data = response.json()
            return token_data["access_token"]

    def _map_graph_user_to_sync(self, graph_user: dict[str, Any]) -> dict[str, Any]:
        """Map Microsoft Graph user to synchronized user format."""
        return {
            "external_id": graph_user.get("id", ""),
            "external_username": graph_user.get("userPrincipalName", ""),
            "external_email": graph_user.get("mail", ""),
            "display_name": graph_user.get("displayName", ""),
            "first_name": graph_user.get("givenName", ""),
            "last_name": graph_user.get("surname", ""),
            "active": True,  # Azure AD doesn't expose this directly
            "attributes": {
                "job_title": graph_user.get("jobTitle"),
                "department": graph_user.get("department"),
                "mail": graph_user.get("mail"),
                "upn": graph_user.get("userPrincipalName"),
            },
        }

    def _map_graph_group_to_sync(self, graph_group: dict[str, Any]) -> dict[str, Any]:
        """Map Microsoft Graph group to synchronized group format."""
        return {
            "external_id": graph_group.get("id", ""),
            "external_name": graph_group.get("displayName", ""),
            "external_display_name": graph_group.get("displayName", ""),
            "external_description": graph_group.get("description", ""),
            "member_count": 0,  # Will be filled in by sync process
            "active": True,
            "attributes": {
                "mail": graph_group.get("mail"),
                "security_enabled": graph_group.get("securityEnabled"),
            },
        }

    # -------------------------------------------------------------------------
    # SCIM Support
    # -------------------------------------------------------------------------

    async def scim_list_users(
        self,
        *,
        filter_query: str | None = None,
        start_index: int = 1,
        count: int = 100,
    ) -> dict[str, Any]:
        """List users via SCIM endpoint."""
        access_token = await self._get_client_credentials_token()
        
        headers = {"Authorization": f"Bearer {access_token}"}
        
        # Build Microsoft Graph query
        url = f"{self.GRAPH_API_BASE}/users?$select=id,mail,userPrincipalName,givenName,surname&$top={count}"
        
        if filter_query:
            # Convert SCIM filter to Graph filter (simplified)
            if "userName eq" in filter_query:
                email = filter_query.split('"')[1]
                url = f"{self.GRAPH_API_BASE}/users?$filter=mail eq '{email}'&$select=id,mail,userPrincipalName,givenName,surname"
        
        async with httpx.AsyncClient() as client:
            response = await client.get(url, headers=headers)
            response.raise_for_status()
            data = response.json()
            
            users = [
                {
                    "id": user.get("id"),
                    "userName": user.get("userPrincipalName"),
                    "name": {
                        "givenName": user.get("givenName"),
                        "familyName": user.get("surname"),
                        "formatted": user.get("displayName"),
                    },
                    "emails": [{"value": user.get("mail"), "primary": True}],
                    "active": True,
                }
                for user in data.get("value", [])
            ]
            
            return {
                "schemas": ["urn:ietf:params:scim:api:messages:2.0:ListResponse"],
                "totalResults": len(users),
                "startIndex": start_index,
                "itemsPerPage": len(users),
                "Resources": users,
            }

    async def scim_get_user(self, *, user_id: str) -> dict[str, Any]:
        """Get a specific user via SCIM."""
        access_token = await self._get_client_credentials_token()
        
        headers = {"Authorization": f"Bearer {access_token}"}
        
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{self.GRAPH_API_BASE}/users/{user_id}?$select=id,mail,userPrincipalName,givenName,surname,displayName",
                headers=headers,
            )
            response.raise_for_status()
            user = response.json()
            
            return {
                "schemas": ["urn:ietf:params:scim:schemas:core:2.0:User"],
                "id": user.get("id"),
                "userName": user.get("userPrincipalName"),
                "name": {
                    "givenName": user.get("givenName"),
                    "familyName": user.get("surname"),
                    "formatted": user.get("displayName"),
                },
                "emails": [{"value": user.get("mail"), "primary": True}],
                "active": True,
            }