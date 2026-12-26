"""Pydantic schemas for Enterprise Identity module.

Per Sprint 12 requirements for Enterprise Identity & Access.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field, field_validator


# ============================================================================
# Identity Provider Schemas
# ============================================================================

class IdentityProviderBase(BaseModel):
    """Base identity provider schema."""
    
    provider_type: Literal["saml", "oidc"] = Field(..., description="Provider protocol type")
    provider_name: Literal["azure-ad", "okta", "google"] = Field(..., description="Provider identifier")
    display_name: str = Field(..., max_length=255, description="Display name for UI")
    enabled: bool = Field(True, description="Whether provider is enabled")
    is_default: bool = Field(False, description="Whether this is the default provider")
    jit_provisioning_enabled: bool = Field(True, description="Enable JIT provisioning")
    sync_enabled: bool = Field(False, description="Enable user/group synchronization")
    sync_schedule: str | None = Field(None, max_length=64, description="Cron expression for sync")
    mfa_required: bool = Field(False, description="Require MFA from provider")
    attribute_mapping: dict[str, str] = Field(default_factory=dict, description="Attribute mapping rules")


class IdentityProviderCreate(IdentityProviderBase):
    """Schema for creating identity provider."""
    
    # SAML fields
    sso_url: str | None = Field(None, max_length=2048, description="SAML SSO endpoint")
    slo_url: str | None = Field(None, max_length=2048, description="SAML logout endpoint")
    certificate: str | None = Field(None, description="X.509 certificate for signature validation")
    
    # OIDC fields
    client_id: str | None = Field(None, max_length=512, description="OAuth client ID")
    client_secret: str | None = Field(None, max_length=512, description="OAuth client secret")
    issuer: str | None = Field(None, max_length=512, description="OIDC issuer URL")
    discovery_url: str | None = Field(None, max_length=2048, description="OIDC discovery URL")
    scopes: list[str] | None = Field(None, description="OIDC scopes")
    jwks_uri: str | None = Field(None, max_length=2048, description="JWKS endpoint")
    metadata_url: str | None = Field(None, max_length=2048, description="Metadata URL")


class IdentityProviderUpdate(BaseModel):
    """Schema for updating identity provider."""
    
    display_name: str | None = Field(None, max_length=255)
    enabled: bool | None = None
    is_default: bool | None = None
    jit_provisioning_enabled: bool | None = None
    sync_enabled: bool | None = None
    sync_schedule: str | None = None
    mfa_required: bool | None = None
    attribute_mapping: dict[str, str] | None = None
    
    # SAML fields
    sso_url: str | None = None
    slo_url: str | None = None
    certificate: str | None = None
    
    # OIDC fields
    client_id: str | None = None
    client_secret: str | None = None
    issuer: str | None = None
    discovery_url: str | None = None
    scopes: list[str] | None = None
    jwks_uri: str | None = None
    metadata_url: str | None = None


class IdentityProviderResponse(IdentityProviderBase):
    """Response schema for identity provider."""
    
    id: UUID
    org_id: UUID
    sso_url: str | None
    slo_url: str | None
    certificate: str | None  # Note: In production, mask this in responses
    client_id: str | None
    issuer: str | None
    discovery_url: str | None
    scopes: list[str] | None
    jwks_uri: str | None
    metadata_url: str | None
    created_at: datetime
    updated_at: datetime


class IdentityProviderListResponse(BaseModel):
    """Paginated response for identity providers."""
    
    items: list[IdentityProviderResponse]
    total: int
    page: int
    per_page: int


# ============================================================================
# SAML Configuration Schemas
# ============================================================================

class SAMLConfigurationBase(BaseModel):
    """Base SAML configuration schema."""
    
    sp_entity_id: str = Field(..., max_length=512, description="Service provider entity ID")
    sp_acs_url: str = Field(..., max_length=2048, description="Assertion Consumer Service URL")
    sp_slo_url: str | None = Field(None, max_length=2048, description="Single Logout Service URL")
    idp_entity_id: str | None = Field(None, max_length=512, description="Identity provider entity ID")
    idp_sso_url: str | None = Field(None, max_length=2048, description="IdP SSO endpoint")
    idp_slo_url: str | None = Field(None, max_length=2048, description="IdP SLO endpoint")
    idp_x509_cert: str | None = Field(None, description="IdP X.509 certificate")
    name_id_format: str = Field(
        "urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress",
        max_length=128,
        description="Name ID format"
    )


class SAMLSecuritySettings(BaseModel):
    """SAML security settings."""
    
    want_assertions_signed: bool = Field(True, description="Require signed assertions")
    want_assertions_encrypted: bool = Field(False, description="Require encrypted assertions")
    want_response_signed: bool = Field(True, description="Require signed response")
    sign_metadata: bool = Field(False, description="Sign metadata")
    sign_assertion: bool = Field(True, description="Sign assertions")
    signature_algorithm: str = Field("RSA-SHA256", description="Signature algorithm")
    digest_algorithm: str = Field("SHA256", description="Digest algorithm")
    encryption_algorithm: str | None = Field(None, description="Encryption algorithm")
    key_transport_algorithm: str | None = Field(None, description="Key transport algorithm")
    allowed_clock_skew_seconds: int = Field(60, ge=0, description="Allowed clock skew in seconds")
    allowed_audiences: list[str] | None = Field(None, description="Allowed audiences")


class SAMLKeyMaterial(BaseModel):
    """SAML key material for signing/encryption."""
    
    sp_private_key: str | None = Field(None, description="Service provider private key")
    sp_certificate: str | None = Field(None, description="Service provider certificate")


class SAMLConfigurationCreate(SAMLConfigurationBase):
    """Schema for creating SAML configuration."""
    
    security_settings: SAMLSecuritySettings = Field(default_factory=SAMLSecuritySettings)
    key_material: SAMLKeyMaterial | None = Field(None, description="Key material for signing/encryption")
    attribute_mapping: dict[str, str] = Field(default_factory=dict, description="Attribute mapping")


class SAMLConfigurationUpdate(BaseModel):
    """Schema for updating SAML configuration."""
    
    sp_entity_id: str | None = None
    sp_acs_url: str | None = None
    sp_slo_url: str | None = None
    idp_entity_id: str | None = None
    idp_sso_url: str | None = None
    idp_slo_url: str | None = None
    idp_x509_cert: str | None = None
    name_id_format: str | None = None
    security_settings: SAMLSecuritySettings | None = None
    key_material: SAMLKeyMaterial | None = None
    attribute_mapping: dict[str, str] | None = None


class SAMLConfigurationResponse(SAMLConfigurationBase):
    """Response schema for SAML configuration."""
    
    id: UUID
    org_id: UUID
    identity_provider_id: UUID
    want_assertions_signed: bool
    want_assertions_encrypted: bool
    want_response_signed: bool
    sign_metadata: bool
    sign_assertion: bool
    signature_algorithm: str | None
    digest_algorithm: str | None
    encryption_algorithm: str | None
    key_transport_algorithm: str | None
    allowed_clock_skew_seconds: int
    allowed_audiences: list[str] | None
    attribute_mapping: dict[str, str]
    created_at: datetime
    updated_at: datetime
    # Note: Key material excluded from response for security


# ============================================================================
# OIDC Configuration Schemas
# ============================================================================

class OIDCConfigurationBase(BaseModel):
    """Base OIDC configuration schema."""
    
    client_id: str = Field(..., max_length=512, description="OAuth client ID")
    issuer: str = Field(..., max_length=512, description="OIDC issuer URL")
    scopes: list[str] = Field(..., description="OIDC scopes (e.g., openid, email, profile)")


class OIDCEndpoints(BaseModel):
    """OIDC endpoint configuration."""
    
    authorization_endpoint: str | None = Field(None, max_length=2048)
    token_endpoint: str | None = Field(None, max_length=2048)
    userinfo_endpoint: str | None = Field(None, max_length=2048)
    jwks_uri: str | None = Field(None, max_length=2048)
    end_session_endpoint: str | None = Field(None, max_length=2048)


class OIDCFlowSettings(BaseModel):
    """OIDC flow configuration."""
    
    response_type: str = Field("code", description="OAuth response type")
    response_mode: str | None = Field(None, description="OAuth response mode")
    grant_type: str = Field("authorization_code", description="OAuth grant type")
    token_endpoint_auth_method: str = Field("client_secret_post", description="Token endpoint auth method")


class OIDCSecuritySettings(BaseModel):
    """OIDC security settings."""
    
    pkce_enabled: bool = Field(True, description="Enable PKCE")
    nonce_enabled: bool = Field(True, description="Enable nonce validation")
    code_challenge_method: str = Field("S256", description="PKCE code challenge method")


class OIDCTokenValidation(BaseModel):
    """OIDC token validation settings."""
    
    id_token_signed_response_alg: str = Field("RS256", description="ID token signature algorithm")
    id_token_encrypted_response_alg: str | None = Field(None, description="ID token encryption algorithm")
    id_token_encrypted_response_enc: str | None = Field(None, description="ID token encryption encoding")
    userinfo_signed_response_alg: str | None = Field(None, description="UserInfo signature algorithm")
    userinfo_encrypted_response_alg: str | None = Field(None, description="UserInfo encryption algorithm")
    userinfo_encrypted_response_enc: str | None = Field(None, description="UserInfo encryption encoding")
    request_object_signing_alg: str | None = Field(None, description="Request object signature algorithm")


class OIDCConfigurationCreate(OIDCConfigurationBase):
    """Schema for creating OIDC configuration."""
    
    client_secret: str = Field(..., max_length=512, description="OAuth client secret")
    endpoints: OIDCEndpoints = Field(default_factory=OIDCEndpoints)
    flow_settings: OIDCFlowSettings = Field(default_factory=OIDCFlowSettings)
    security_settings: OIDCSecuritySettings = Field(default_factory=OIDCSecuritySettings)
    token_validation: OIDCTokenValidation = Field(default_factory=OIDCTokenValidation)
    claim_mapping: dict[str, str] = Field(default_factory=dict, description="Claim mapping")


class OIDCConfigurationUpdate(BaseModel):
    """Schema for updating OIDC configuration."""
    
    client_id: str | None = None
    client_secret: str | None = None
    issuer: str | None = None
    scopes: list[str] | None = None
    endpoints: OIDCEndpoints | None = None
    flow_settings: OIDCFlowSettings | None = None
    security_settings: OIDCSecuritySettings | None = None
    token_validation: OIDCTokenValidation | None = None
    claim_mapping: dict[str, str] | None = None


class OIDCConfigurationResponse(OIDCConfigurationBase):
    """Response schema for OIDC configuration."""
    
    id: UUID
    org_id: UUID
    identity_provider_id: UUID
    authorization_endpoint: str | None
    token_endpoint: str | None
    userinfo_endpoint: str | None
    jwks_uri: str | None
    end_session_endpoint: str | None
    response_type: str
    response_mode: str | None
    grant_type: str
    token_endpoint_auth_method: str
    pkce_enabled: bool
    nonce_enabled: bool
    code_challenge_method: str | None
    id_token_signed_response_alg: str
    id_token_encrypted_response_alg: str | None
    id_token_encrypted_response_enc: str | None
    userinfo_signed_response_alg: str | None
    userinfo_encrypted_response_alg: str | None
    userinfo_encrypted_response_enc: str | None
    request_object_signing_alg: str | None
    claim_mapping: dict[str, str]
    created_at: datetime
    updated_at: datetime
    # Note: client_secret excluded from response


# ============================================================================
# SCIM Configuration Schemas
# ============================================================================

class SCIMEndpointBase(BaseModel):
    """Base SCIM endpoint schema."""
    
    endpoint_type: Literal["users", "groups"] = Field(..., description="SCIM endpoint type")
    base_url: str = Field(..., max_length=2048, description="SCIM base URL")
    enabled: bool = Field(True, description="Whether endpoint is enabled")
    sync_enabled: bool = Field(True, description="Enable synchronization")
    sync_schedule: str | None = Field(None, max_length=64, description="Cron expression for sync")


class SCIMAuthentication(BaseModel):
    """SCIM authentication configuration."""
    
    auth_type: Literal["bearer", "basic"] = Field("bearer", description="Authentication type")
    auth_token: str | None = Field(None, max_length=512, description="Bearer token")
    auth_username: str | None = Field(None, max_length=255, description="Basic auth username")
    auth_password: str | None = Field(None, max_length=512, description="Basic auth password")


class SCIMEndpointCreate(SCIMEndpointBase):
    """Schema for creating SCIM endpoint."""
    
    authentication: SCIMAuthentication = Field(default_factory=SCIMAuthentication)


class SCIMEndpointUpdate(BaseModel):
    """Schema for updating SCIM endpoint."""
    
    base_url: str | None = None
    enabled: bool | None = None
    sync_enabled: bool | None = None
    sync_schedule: str | None = None
    authentication: SCIMAuthentication | None = None


class SCIMEndpointResponse(SCIMEndpointBase):
    """Response schema for SCIM endpoint."""
    
    id: UUID
    org_id: UUID
    identity_provider_id: UUID
    auth_type: str
    last_sync_at: datetime | None
    sync_status: str | None
    sync_error_message: str | None
    created_at: datetime
    updated_at: datetime
    # Note: Auth credentials excluded from response


# ============================================================================
# Synchronization Schemas
# ============================================================================

class SynchronizedUserBase(BaseModel):
    """Base synchronized user schema."""
    
    external_id: str = Field(..., max_length=512, description="External user ID")
    external_username: str | None = Field(None, max_length=255, description="External username")
    external_email: EmailStr | None = Field(None, description="External email")
    display_name: str | None = Field(None, max_length=255, description="Display name")
    first_name: str | None = Field(None, max_length=255, description="First name")
    last_name: str | None = Field(None, max_length=255, description="Last name")
    active: bool = Field(True, description="User active status")
    attributes: dict[str, Any] = Field(default_factory=dict, description="Additional attributes")
    groups: list[str] | None = Field(None, description="User groups")


class SynchronizedUserResponse(SynchronizedUserBase):
    """Response schema for synchronized user."""
    
    id: UUID
    org_id: UUID
    identity_provider_id: UUID
    user_id: UUID | None
    last_synced_at: datetime | None
    sync_status: str | None
    created_at: datetime
    updated_at: datetime


class SynchronizedGroupBase(BaseModel):
    """Base synchronized group schema."""
    
    external_id: str = Field(..., max_length=512, description="External group ID")
    external_name: str = Field(..., max_length=255, description="External group name")
    external_display_name: str | None = Field(None, max_length=255, description="Display name")
    external_description: str | None = Field(None, description="Group description")
    member_count: int | None = Field(None, description="Number of members")
    active: bool = Field(True, description="Group active status")
    attributes: dict[str, Any] = Field(default_factory=dict, description="Additional attributes")


class SynchronizedGroupResponse(SynchronizedGroupBase):
    """Response schema for synchronized group."""
    
    id: UUID
    org_id: UUID
    identity_provider_id: UUID
    last_synced_at: datetime | None
    sync_status: str | None
    created_at: datetime
    updated_at: datetime


class GroupMappingBase(BaseModel):
    """Base group mapping schema."""
    
    external_group_id: str = Field(..., max_length=512, description="External group ID")
    external_group_name: str = Field(..., max_length=255, description="External group name")
    role_id: UUID = Field(..., description="Internal role ID to map to")
    mapping_type: Literal["direct", "attribute", "rule"] = Field("direct", description="Mapping type")
    mapping_rule: dict[str, Any] = Field(default_factory=dict, description="Mapping rules")
    priority: int = Field(0, description="Priority for rule evaluation")
    enabled: bool = Field(True, description="Whether mapping is enabled")


class GroupMappingCreate(GroupMappingBase):
    """Schema for creating group mapping."""
    pass


class GroupMappingUpdate(BaseModel):
    """Schema for updating group mapping."""
    
    role_id: UUID | None = None
    mapping_type: Literal["direct", "attribute", "rule"] | None = None
    mapping_rule: dict[str, Any] | None = None
    priority: int | None = None
    enabled: bool | None = None


class GroupMappingResponse(GroupMappingBase):
    """Response schema for group mapping."""
    
    id: UUID
    org_id: UUID
    identity_provider_id: UUID
    created_at: datetime
    updated_at: datetime


class SynchronizationJobBase(BaseModel):
    """Base synchronization job schema."""
    
    sync_type: Literal["users", "groups", "full", "delta"] = Field(..., description="Type of synchronization")


class SynchronizationJobResponse(SynchronizationJobBase):
    """Response schema for synchronization job."""
    
    id: UUID
    org_id: UUID
    identity_provider_id: UUID
    status: Literal["pending", "running", "completed", "failed"]
    started_at: datetime | None
    completed_at: datetime | None
    total_records: int | None
    processed_records: int | None
    failed_records: int | None
    error_message: str | None
    error_details: dict[str, Any]
    delta_token: str | None
    next_delta_token: str | None
    created_at: datetime
    updated_at: datetime


class SyncTriggerRequest(BaseModel):
    """Request schema to trigger synchronization."""
    
    sync_type: Literal["users", "groups", "full", "delta"] = Field(..., description="Type of sync")
    force_full: bool = Field(False, description="Force full sync regardless of schedule")


# ============================================================================
# Authentication Schemas
# ============================================================================

class SAMLAuthRequest(BaseModel):
    """SAML authentication request."""
    
    saml_request: str = Field(..., description="Encoded SAML request")
    relay_state: str | None = Field(None, description="Relay state parameter")


class SAMLAuthResponse(BaseModel):
    """SAML authentication response."""
    
    user_id: UUID
    org_id: UUID
    access_token: str
    refresh_token: str
    expires_in: int
    session_id: UUID


class OIDCAuthRequest(BaseModel):
    """OIDC authentication request."""
    
    code: str = Field(..., description="Authorization code")
    state: str = Field(..., description="State parameter for CSRF protection")
    redirect_uri: str = Field(..., description="Redirect URI")


class OIDCAuthResponse(BaseModel):
    """OIDC authentication response."""
    
    user_id: UUID
    org_id: UUID
    access_token: str
    refresh_token: str
    expires_in: int
    session_id: UUID


class AuthProviderInfo(BaseModel):
    """Information about authentication providers."""
    
    provider_type: Literal["saml", "oidc"]
    provider_name: Literal["azure-ad", "okta", "google"]
    display_name: str
    enabled: bool
    auth_url: str | None = None  # URL to initiate authentication
    mfa_required: bool


class AvailableProvidersResponse(BaseModel):
    """Response with available authentication providers."""
    
    providers: list[AuthProviderInfo]