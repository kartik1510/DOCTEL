"""API routes for Enterprise Identity module.

Per Sprint 12 requirements for Enterprise Identity & Access.
Implements REST API endpoints for identity provider management and authentication.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.kernel.db.session import get_db
from docintel_api.kernel.dependencies import (
    get_current_org,
    get_current_user,
    require_permission,
)
from docintel_api.modules.enterprise_identity.providers.azure_ad import AzureADProvider
from docintel_api.modules.enterprise_identity.protocols.oidc import OIDCClient, PKCEHelper, OIDCUtils
from docintel_api.modules.enterprise_identity.protocols.saml import (
    SAMLRequestBuilder,
    SAMLResponseValidator,
    SAMLMetadataGenerator,
)
from docintel_api.modules.enterprise_identity.schemas import (
    AvailableProvidersResponse,
    AuthProviderInfo,
    GroupMappingCreate,
    GroupMappingResponse,
    GroupMappingUpdate,
    IdentityProviderCreate,
    IdentityProviderListResponse,
    IdentityProviderResponse,
    IdentityProviderUpdate,
    OIDCAuthRequest,
    OIDCAuthResponse,
    OIDCConfigurationCreate,
    OIDCConfigurationResponse,
    OIDCConfigurationUpdate,
    SAMLConfigurationCreate,
    SAMLConfigurationResponse,
    SAMLConfigurationUpdate,
    SCIMEndpointCreate,
    SCIMEndpointResponse,
    SCIMEndpointUpdate,
    SynchronizedGroupResponse,
    SynchronizedUserResponse,
    SynchronizationJobResponse,
    SyncTriggerRequest,
)
from docintel_api.modules.enterprise_identity.services import (
    EnterpriseAuthenticationService,
    GroupMappingService,
    IdentityProviderService,
    SynchronizationService,
)
from docintel_api.modules.identity.models import User
from docintel_api.modules.identity.services import SessionService
from docintel_api.modules.rbac.dependencies import rbac_require

router = APIRouter(prefix="/enterprise-identity", tags=["enterprise-identity"])

security = HTTPBearer()


# ============================================================================
# Public Endpoints (No Authentication Required)
# ============================================================================

@router.get("/providers/available", response_model=AvailableProvidersResponse)
async def get_available_providers():
    """Get list of available authentication providers for the organization."""
    providers = [
        AuthProviderInfo(
            provider_type="saml",
            provider_name="azure-ad",
            display_name="Microsoft Azure AD",
            enabled=True,
            auth_url="/api/v1/enterprise-identity/saml/azure-ad/initiate",
            mfa_required=False,
        ),
        AuthProviderInfo(
            provider_type="oidc",
            provider_name="azure-ad",
            display_name="Microsoft Azure AD (OIDC)",
            enabled=True,
            auth_url="/api/v1/enterprise-identity/oidc/azure-ad/initiate",
            mfa_required=False,
        ),
        AuthProviderInfo(
            provider_type="saml",
            provider_name="okta",
            display_name="Okta (SAML)",
            enabled=True,
            auth_url="/api/v1/enterprise-identity/saml/okta/initiate",
            mfa_required=False,
        ),
        AuthProviderInfo(
            provider_type="oidc",
            provider_name="okta",
            display_name="Okta (OIDC)",
            enabled=True,
            auth_url="/api/v1/enterprise-identity/oidc/okta/initiate",
            mfa_required=False,
        ),
        AuthProviderInfo(
            provider_type="oidc",
            provider_name="google",
            display_name="Google Workspace",
            enabled=True,
            auth_url="/api/v1/enterprise-identity/oidc/google/initiate",
            mfa_required=False,
        ),
    ]
    
    return AvailableProvidersResponse(providers=providers)


@router.get("/saml/metadata/{org_id}")
async def get_saml_metadata(org_id: UUID, db: AsyncSession = Depends(get_db)):
    """Get SAML Service Provider metadata."""
    # Get organization and default SAML provider
    from docintel_api.modules.enterprise_identity.models import IdentityProvider, SAMLConfiguration
    from sqlalchemy import select
    
    # Find default SAML provider for organization
    stmt = select(SAMLConfiguration).join(IdentityProvider).where(
        IdentityProvider.org_id == org_id,
        IdentityProvider.provider_type == "saml",
        IdentityProvider.enabled == True,
    )
    result = await db.execute(stmt)
    saml_config = result.scalar_one_or_none()
    
    if saml_config is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No SAML configuration found for this organization",
        )
    
    # Build configuration for metadata generator
    config = {
        "sp_entity_id": saml_config.sp_entity_id,
        "sp_acs_url": saml_config.sp_acs_url,
        "sp_slo_url": saml_config.sp_slo_url,
        "name_id_format": saml_config.name_id_format,
        "sp_certificate": saml_config.sp_certificate,
    }
    
    generator = SAMLMetadataGenerator(config)
    metadata_xml = generator.generate_sp_metadata()
    
    return Response(content=metadata_xml, media_type="application/xml")


# ============================================================================
# SAML Authentication Endpoints
# ============================================================================

@router.post("/saml/{provider_name}/initiate")
async def initiate_saml_auth(
    provider_name: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Initiate SAML authentication flow."""
    from docintel_api.modules.enterprise_identity.models import IdentityProvider, SAMLConfiguration
    from sqlalchemy import select
    
    # Get organization from request (would normally come from subdomain or path)
    org_id = request.headers.get("X-Org-ID")
    if not org_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Organization ID required",
        )
    
    try:
        org_id = UUID(org_id)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid organization ID",
        )
    
    # Get provider
    stmt = select(IdentityProvider).join(SAMLConfiguration).where(
        IdentityProvider.org_id == org_id,
        IdentityProvider.provider_name == provider_name,
        IdentityProvider.provider_type == "saml",
        IdentityProvider.enabled == True,
    )
    result = await db.execute(stmt)
    provider = result.scalar_one_or_none()
    
    if provider is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"SAML provider {provider_name} not found or disabled",
        )
    
    # Get SAML configuration
    stmt = select(SAMLConfiguration).where(
        SAMLConfiguration.identity_provider_id == provider.id,
    )
    result = await db.execute(stmt)
    saml_config = result.scalar_one_or_none()
    
    if saml_config is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="SAML configuration not found",
        )
    
    # Build configuration
    config = {
        "sp_entity_id": saml_config.sp_entity_id,
        "sp_acs_url": saml_config.sp_acs_url,
        "idp_sso_url": saml_config.idp_sso_url,
        "name_id_format": saml_config.name_id_format,
        "want_assertions_signed": saml_config.want_assertions_signed,
        "want_response_signed": saml_config.want_response_signed,
        "sign_assertion": saml_config.sign_assertion,
        "sp_private_key": saml_config.sp_private_key,
        "sp_certificate": saml_config.sp_certificate,
        "use_deflate_encoding": True,
    }
    
    # Generate SAML request
    builder = SAMLRequestBuilder(config)
    relay_state = request.query_params.get("relay_state", f"org_{org_id}")
    saml_request = await builder.build_authn_request(relay_state=relay_state)
    
    # Return URL to redirect to IdP
    return {
        "sso_url": saml_config.idp_sso_url,
        "saml_request": saml_request,
        "relay_state": relay_state,
    }


@router.post("/saml/{provider_name}/callback")
async def handle_saml_callback(
    provider_name: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Handle SAML response callback."""
    from docintel_api.modules.enterprise_identity.models import IdentityProvider, SAMLConfiguration
    from sqlalchemy import select
    
    form_data = await request.form()
    saml_response = form_data.get("SAMLResponse")
    relay_state = form_data.get("RelayState")
    
    if not saml_response:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No SAMLResponse provided",
        )
    
    # Extract org_id from relay_state
    if relay_state and relay_state.startswith("org_"):
        org_id = UUID(relay_state[4:])
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid relay state",
        )
    
    # Get provider
    stmt = select(IdentityProvider).join(SAMLConfiguration).where(
        IdentityProvider.org_id == org_id,
        IdentityProvider.provider_name == provider_name,
        IdentityProvider.provider_type == "saml",
        IdentityProvider.enabled == True,
    )
    result = await db.execute(stmt)
    provider = result.scalar_one_or_none()
    
    if provider is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"SAML provider {provider_name} not found",
        )
    
    # Get SAML configuration
    stmt = select(SAMLConfiguration).where(
        SAMLConfiguration.identity_provider_id == provider.id,
    )
    result = await db.execute(stmt)
    saml_config = result.scalar_one_or_none()
    
    # Authenticate user
    auth_service = EnterpriseAuthenticationService(db, org_id)
    access_token_secret = request.app.state.access_token_secret
    
    try:
        result_data = await auth_service.authenticate_with_saml(
            provider_id=provider.id,
            saml_response=saml_response,
            relay_state=relay_state,
            device_id=request.headers.get("X-Device-ID"),
            user_agent=request.headers.get("User-Agent"),
            ip=request.client.host,
            access_token_secret=access_token_secret,
        )
        
        return {
            "user_id": str(result_data["user"].id),
            "org_id": str(org_id),
            "access_token": result_data["access_token"],
            "refresh_token": result_data["refresh_token"],
            "expires_in": result_data["expires_in"],
            "session_id": str(result_data["session"].id),
        }
    
    except Exception as e:
        logger.error(f"SAML authentication failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication failed",
        )


# ============================================================================
# OIDC Authentication Endpoints
# ============================================================================

@router.post("/oidc/{provider_name}/initiate")
async def initiate_oidc_auth(
    provider_name: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Initiate OIDC authentication flow."""
    from docintel_api.modules.enterprise_identity.models import IdentityProvider, OIDCConfiguration
    from sqlalchemy import select
    
    # Get organization ID
    org_id = request.headers.get("X-Org-ID")
    if not org_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Organization ID required",
        )
    
    try:
        org_id = UUID(org_id)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid organization ID",
        )
    
    # Get provider
    stmt = select(IdentityProvider).join(OIDCConfiguration).where(
        IdentityProvider.org_id == org_id,
        IdentityProvider.provider_name == provider_name,
        IdentityProvider.provider_type == "oidc",
        IdentityProvider.enabled == True,
    )
    result = await db.execute(stmt)
    provider = result.scalar_one_or_none()
    
    if provider is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"OIDC provider {provider_name} not found or disabled",
        )
    
    # Get OIDC configuration
    stmt = select(OIDCConfiguration).where(
        OIDCConfiguration.identity_provider_id == provider.id,
    )
    result = await db.execute(stmt)
    oidc_config = result.scalar_one_or_none()
    
    if oidc_config is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="OIDC configuration not found",
        )
    
    # Build configuration
    config = {
        "client_id": oidc_config.client_id,
        "issuer": oidc_config.issuer,
        "scopes": oidc_config.scopes,
        "authorization_endpoint": oidc_config.authorization_endpoint,
        "pkce_enabled": oidc_config.pkce_enabled,
        "nonce_enabled": oidc_config.nonce_enabled,
    }
    
    # Get encrypted secrets
    encrypted_secrets = {}
    # In production, decrypt from database
    
    # Create OIDC client
    oidc_client = OIDCClient(config, encrypted_secrets)
    
    # Generate PKCE parameters if enabled
    code_challenge = None
    if oidc_config.pkce_enabled:
        code_challenge = PKCEHelper.generate_pkce_pair()
    
    # Generate state and nonce
    state = OIDCUtils.generate_state()
    nonce = OIDCUtils.generate_nonce() if oidc_config.nonce_enabled else None
    
    # Build authorization URL
    redirect_uri = request.query_params.get("redirect_uri", "http://localhost:3000/auth/callback")
    auth_url = oidc_client.build_authorization_url(
        redirect_uri=redirect_uri,
        state=state,
        code_challenge=code_challenge,
        nonce=nonce,
    )
    
    return {
        "auth_url": auth_url,
        "state": state,
        "code_verifier": code_challenge["verifier"] if code_challenge else None,
    }


@router.post("/oidc/{provider_name}/callback", response_model=OIDCAuthResponse)
async def handle_oidc_callback(
    provider_name: str,
    auth_request: OIDCAuthRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Handle OIDC callback."""
    from docintel_api.modules.enterprise_identity.models import IdentityProvider, OIDCConfiguration
    from sqlalchemy import select
    
    # Get organization ID (from state or header)
    org_id = request.headers.get("X-Org-ID")
    if not org_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Organization ID required",
        )
    
    try:
        org_id = UUID(org_id)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid organization ID",
        )
    
    # Get provider
    stmt = select(IdentityProvider).join(OIDCConfiguration).where(
        IdentityProvider.org_id == org_id,
        IdentityProvider.provider_name == provider_name,
        IdentityProvider.provider_type == "oidc",
        IdentityProvider.enabled == True,
    )
    result = await db.execute(stmt)
    provider = result.scalar_one_or_none()
    
    if provider is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"OIDC provider {provider_name} not found",
        )
    
    # Authenticate user
    auth_service = EnterpriseAuthenticationService(db, org_id)
    access_token_secret = request.app.state.access_token_secret
    
    try:
        result_data = await auth_service.authenticate_with_oidc(
            provider_id=provider.id,
            code=auth_request.code,
            state=auth_request.state,
            redirect_uri=auth_request.redirect_uri,
            device_id=request.headers.get("X-Device-ID"),
            user_agent=request.headers.get("User-Agent"),
            ip=request.client.host,
            access_token_secret=access_token_secret,
        )
        
        return {
            "user_id": result_data["user"].id,
            "org_id": org_id,
            "access_token": result_data["access_token"],
            "refresh_token": result_data["refresh_token"],
            "expires_in": result_data["expires_in"],
            "session_id": result_data["session"].id,
        }
    
    except Exception as e:
        logger.error(f"OIDC authentication failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication failed",
        )


# ============================================================================
# Identity Provider Management Endpoints (Require Authentication)
# ============================================================================

@router.post(
    "/identity-providers",
    response_model=IdentityProviderResponse,
    dependencies=[Depends(rbac_require("identity_provider.create"))],
)
async def create_identity_provider(
    provider_data: IdentityProviderCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    current_org_id: UUID = Depends(get_current_org),
):
    """Create a new identity provider."""
    provider_service = IdentityProviderService(db, current_org_id, current_user.id)
    
    # Prepare configuration
    config = {
        "provider_type": provider_data.provider_type,
        "provider_name": provider_data.provider_name,
        "display_name": provider_data.display_name,
        "enabled": provider_data.enabled,
        "is_default": provider_data.is_default,
        "jit_provisioning_enabled": provider_data.jit_provisioning_enabled,
        "sync_enabled": provider_data.sync_enabled,
        "sync_schedule": provider_data.sync_schedule,
        "mfa_required": provider_data.mfa_required,
        "attribute_mapping": provider_data.attribute_mapping,
    }
    
    # Add provider-specific fields
    if provider_data.sso_url:
        config["sso_url"] = provider_data.sso_url
    if provider_data.slo_url:
        config["slo_url"] = provider_data.slo_url
    if provider_data.certificate:
        config["certificate"] = provider_data.certificate
    if provider_data.client_id:
        config["client_id"] = provider_data.client_id
    if provider_data.issuer:
        config["issuer"] = provider_data.issuer
    if provider_data.discovery_url:
        config["discovery_url"] = provider_data.discovery_url
    if provider_data.scopes:
        config["scopes"] = provider_data.scopes
    if provider_data.jwks_uri:
        config["jwks_uri"] = provider_data.jwks_uri
    
    # Prepare encrypted secrets
    encrypted_secrets = {}
    if provider_data.client_secret:
        encrypted_secrets["client_secret"] = provider_data.client_secret
    
    provider = await provider_service.create_provider(
        provider_type=provider_data.provider_type,
        provider_name=provider_data.provider_name,
        display_name=provider_data.display_name,
        config=config,
        encrypted_secrets=encrypted_secrets,
    )
    
    return _provider_to_response(provider)


@router.get(
    "/identity-providers",
    response_model=IdentityProviderListResponse,
    dependencies=[Depends(rbac_require("identity_provider.read"))],
)
async def list_identity_providers(
    provider_type: str | None = Query(None),
    enabled: bool | None = Query(None),
    page: int = Query(1, ge=1),
    per_page: int = Query(50, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    current_org_id: UUID = Depends(get_current_org),
):
    """List identity providers for the organization."""
    provider_service = IdentityProviderService(db, current_org_id, current_user.id)
    
    providers = await provider_service.list_providers(
        provider_type=provider_type,
        enabled=enabled,
    )
    
    # Pagination
    total = len(providers)
    start = (page - 1) * per_page
    end = start + per_page
    paginated_providers = providers[start:end]
    
    return IdentityProviderListResponse(
        items=[_provider_to_response(p) for p in paginated_providers],
        total=total,
        page=page,
        per_page=per_page,
    )


@router.get(
    "/identity-providers/{provider_id}",
    response_model=IdentityProviderResponse,
    dependencies=[Depends(rbac_require("identity_provider.read"))],
)
async def get_identity_provider(
    provider_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    current_org_id: UUID = Depends(get_current_org),
):
    """Get identity provider by ID."""
    provider_service = IdentityProviderService(db, current_org_id, current_user.id)
    provider = await provider_service.get_provider(provider_id)
    return _provider_to_response(provider)


@router.patch(
    "/identity-providers/{provider_id}",
    response_model=IdentityProviderResponse,
    dependencies=[Depends(rbac_require("identity_provider.update"))],
)
async def update_identity_provider(
    provider_id: UUID,
    updates: IdentityProviderUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    current_org_id: UUID = Depends(get_current_org),
):
    """Update identity provider."""
    provider_service = IdentityProviderService(db, current_org_id, current_user.id)
    
    updates_dict = updates.model_dump(exclude_unset=True)
    provider = await provider_service.update_provider(provider_id, updates_dict)
    
    return _provider_to_response(provider)


@router.delete(
    "/identity-providers/{provider_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(rbac_require("identity_provider.delete"))],
)
async def delete_identity_provider(
    provider_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    current_org_id: UUID = Depends(get_current_org),
):
    """Delete identity provider."""
    provider_service = IdentityProviderService(db, current_org_id, current_user.id)
    await provider_service.delete_provider(provider_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ============================================================================
# Synchronization Endpoints
# ============================================================================

@router.post(
    "/synchronization/trigger",
    response_model=SynchronizationJobResponse,
    dependencies=[Depends(rbac_require("sync.trigger"))],
)
async def trigger_synchronization(
    sync_request: SyncTriggerRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    current_org_id: UUID = Depends(get_current_org),
):
    """Trigger a synchronization job."""
    # Get provider_id from request (would normally be in the request)
    provider_id = sync_request.provider_id  # Need to add this to schema
    
    sync_service = SynchronizationService(db, current_org_id, current_user.id)
    job = await sync_service.trigger_synchronization(
        provider_id=provider_id,
        sync_type=sync_request.sync_type,
        force_full=sync_request.force_full,
    )
    
    return _sync_job_to_response(job)


@router.get(
    "/synchronization/jobs",
    dependencies=[Depends(rbac_require("sync.read"))],
)
async def list_synchronization_jobs(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    current_org_id: UUID = Depends(get_current_org),
):
    """List synchronization jobs."""
    from docintel_api.modules.enterprise_identity.models import SynchronizationJob
    from sqlalchemy import select, desc
    
    stmt = (
        select(SynchronizationJob)
        .where(SynchronizationJob.org_id == current_org_id)
        .order_by(desc(SynchronizationJob.created_at))
        .limit(50)
    )
    
    result = await db.execute(stmt)
    jobs = list(result.scalars().all())
    
    return [_sync_job_to_response(job) for job in jobs]


# ============================================================================
# Group Mapping Endpoints
# ============================================================================

@router.post(
    "/group-mappings",
    response_model=GroupMappingResponse,
    dependencies=[Depends(rbac_require("group_mapping.create"))],
)
async def create_group_mapping(
    mapping_data: GroupMappingCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    current_org_id: UUID = Depends(get_current_org),
):
    """Create a group mapping."""
    mapping_service = GroupMappingService(db, current_org_id, current_user.id)
    
    mapping = await mapping_service.create_mapping(
        provider_id=mapping_data.provider_id,
        external_group_id=mapping_data.external_group_id,
        external_group_name=mapping_data.external_group_name,
        role_id=mapping_data.role_id,
        mapping_type=mapping_data.mapping_type,
        priority=mapping_data.priority,
    )
    
    return _group_mapping_to_response(mapping)


# ============================================================================
# Utility Functions
# ============================================================================

def _provider_to_response(provider) -> IdentityProviderResponse:
    """Convert provider model to response schema."""
    return IdentityProviderResponse(
        id=provider.id,
        org_id=provider.org_id,
        provider_type=provider.provider_type,
        provider_name=provider.provider_name,
        display_name=provider.display_name,
        enabled=provider.enabled,
        is_default=provider.is_default,
        sso_url=provider.sso_url,
        slo_url=provider.slo_url,
        certificate=provider.certificate[:20] + "..." if provider.certificate else None,  # Mask in response
        client_id=provider.client_id,
        issuer=provider.issuer,
        discovery_url=provider.discovery_url,
        scopes=provider.scopes,
        jwks_uri=provider.jwks_uri,
        metadata_url=provider.metadata_url,
        attribute_mapping=provider.attribute_mapping,
        jit_provisioning_enabled=provider.jit_provisioning_enabled,
        sync_enabled=provider.sync_enabled,
        sync_schedule=provider.sync_schedule,
        mfa_required=provider.mfa_required,
        created_at=provider.created_at,
        updated_at=provider.updated_at,
    )


def _sync_job_to_response(job) -> SynchronizationJobResponse:
    """Convert sync job model to response schema."""
    return SynchronizationJobResponse(
        id=job.id,
        org_id=job.org_id,
        identity_provider_id=job.identity_provider_id,
        sync_type=job.sync_type,
        status=job.status,
        started_at=job.started_at,
        completed_at=job.completed_at,
        total_records=job.total_records,
        processed_records=job.processed_records,
        failed_records=job.failed_records,
        error_message=job.error_message,
        error_details=job.error_details,
        delta_token=job.delta_token,
        next_delta_token=job.next_delta_token,
        created_at=job.created_at,
        updated_at=job.updated_at,
    )


def _group_mapping_to_response(mapping) -> GroupMappingResponse:
    """Convert group mapping model to response schema."""
    return GroupMappingResponse(
        id=mapping.id,
        org_id=mapping.org_id,
        identity_provider_id=mapping.identity_provider_id,
        external_group_id=mapping.external_group_id,
        external_group_name=mapping.external_group_name,
        role_id=mapping.role_id,
        mapping_type=mapping.mapping_type,
        mapping_rule=mapping.mapping_rule,
        priority=mapping.priority,
        enabled=mapping.enabled,
        created_at=mapping.created_at,
        updated_at=mapping.updated_at,
    )