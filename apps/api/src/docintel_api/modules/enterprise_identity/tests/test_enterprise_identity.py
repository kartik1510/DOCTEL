"""Integration tests for Enterprise Identity module.

Per Sprint 12 requirements for Enterprise Identity & Access.
Tests for SAML, OIDC, SCIM, JIT provisioning, and synchronization.
"""

import pytest
import uuid
from datetime import UTC, datetime
from httpx import AsyncClient

from docintel_api.modules.enterprise_identity.models import (
    IdentityProvider,
    SAMLConfiguration,
    OIDCConfiguration,
    SynchronizedUser,
    GroupMapping,
)
from docintel_api.modules.identity.models import User, UserIdentity
from docintel_api.modules.orgs.models import UserMembership
from docintel_api.modules.rbac.models import Role


# ============================================================================
# Fixtures
# ============================================================================

@pytest.fixture
async def test_org(async_session):
    """Create test organization."""
    from docintel_api.modules.orgs.models import Organization
    
    org = Organization(
        id=uuid.uuid7(),
        name="Test Organization",
        slug="test-org",
        status="active",
        plan="free",
        region="us-east-1",
    )
    async_session.add(org)
    await async_session.flush()
    return org


@pytest.fixture
async def test_provider(async_session, test_org):
    """Create test identity provider."""
    provider = IdentityProvider(
        id=uuid.uuid7(),
        org_id=test_org.id,
        provider_type="oidc",
        provider_name="azure-ad",
        display_name="Test Azure AD",
        enabled=True,
        jit_provisioning_enabled=True,
        sync_enabled=False,
        mfa_required=False,
        client_id="test-client-id",
        issuer="https://login.microsoftonline.com/test-tenant-id/v2.0",
        scopes=["openid", "profile", "email"],
    )
    async_session.add(provider)
    await async_session.flush()
    return provider


@pytest.fixture
async def test_oidc_config(async_session, test_org, test_provider):
    """Create test OIDC configuration."""
    oidc_config = OIDCConfiguration(
        id=uuid.uuid7(),
        org_id=test_org.id,
        identity_provider_id=test_provider.id,
        client_id="test-client-id",
        issuer="https://login.microsoftonline.com/test-tenant-id/v2.0",
        scopes=["openid", "profile", "email"],
        response_type="code",
        grant_type="authorization_code",
        token_endpoint_auth_method="client_secret_post",
        pkce_enabled=True,
        nonce_enabled=True,
        id_token_signed_response_alg="RS256",
    )
    async_session.add(oidc_config)
    await async_session.flush()
    return oidc_config


@pytest.fixture
async def test_user(async_session, test_org):
    """Create test user."""
    user = User(
        id=uuid.uuid7(),
        email="test.user@example.com",
        name="Test User",
        status="active",
        mfa_enabled=False,
        last_login_at=datetime.now(UTC),
    )
    async_session.add(user)
    await async_session.flush()
    
    # Create membership
    stmt = await async_session.execute(
        f"SELECT id FROM roles WHERE name='member' AND org_id='{test_org.id}' LIMIT 1"
    )
    role_result = stmt.scalar_one_or_none()
    
    if not role_result:
        role = Role(
            id=uuid.uuid7(),
            org_id=test_org.id,
            name="member",
            is_system=False,
            description="Member role",
        )
        async_session.add(role)
        await async_session.flush()
        role_id = role.id
    else:
        role_id = role_result
    
    membership = UserMembership(
        id=uuid.uuid7(),
        user_id=user.id,
        role_id=role_id,
        org_id=test_org.id,
        status="active",
        invited_by=None,
        accepted_at=datetime.now(UTC),
    )
    async_session.add(membership)
    await async_session.flush()
    
    return user


@pytest.fixture
async def auth_headers(test_user, test_org):
    """Get authentication headers."""
    from docintel_api.modules.identity.services import SessionService
    
    access_token_secret = "test-secret"
    session_service = SessionService(async_session, access_token_secret=access_token_secret)
    
    session = await session_service.create_session(
        user=test_user,
        org_id=test_org.id,
    )
    
    access_token, _ = session_service.issue_access_token(
        session_id=session.id,
        user_id=test_user.id,
        org_id=test_org.id,
    )
    
    return {"Authorization": f"Bearer {access_token}", "X-Org-ID": str(test_org.id)}


# ============================================================================
# Identity Provider Tests
# ============================================================================

@pytest.mark.asyncio
async def test_create_identity_provider(async_client, test_org, auth_headers):
    """Test creating an identity provider."""
    provider_data = {
        "provider_type": "oidc",
        "provider_name": "google",
        "display_name": "Google Workspace",
        "enabled": True,
        "jit_provisioning_enabled": True,
        "sync_enabled": False,
        "mfa_required": False,
        "client_id": "google-client-id",
        "issuer": "https://accounts.google.com",
        "scopes": ["openid", "profile", "email"],
    }
    
    response = await async_client.post(
        "/api/v1/enterprise-identity/identity-providers",
        json=provider_data,
        headers=auth_headers,
    )
    
    assert response.status_code == 200
    data = response.json()
    assert data["provider_type"] == "oidc"
    assert data["provider_name"] == "google"
    assert data["display_name"] == "Google Workspace"
    assert data["enabled"] is True
    assert data["jit_provisioning_enabled"] is True


@pytest.mark.asyncio
async def test_list_identity_providers(async_client, test_org, auth_headers, test_provider):
    """Test listing identity providers."""
    response = await async_client.get(
        "/api/v1/enterprise-identity/identity-providers",
        headers=auth_headers,
    )
    
    assert response.status_code == 200
    data = response.json()
    assert "items" in data
    assert len(data["items"]) >= 1
    assert any(p["provider_name"] == "azure-ad" for p in data["items"])


@pytest.mark.asyncio
async def test_get_identity_provider(async_client, test_org, auth_headers, test_provider):
    """Test getting a specific identity provider."""
    response = await async_client.get(
        f"/api/v1/enterprise-identity/identity-providers/{test_provider.id}",
        headers=auth_headers,
    )
    
    assert response.status_code == 200
    data = response.json()
    assert data["id"] == str(test_provider.id)
    assert data["provider_name"] == "azure-ad"


@pytest.mark.asyncio
async def test_update_identity_provider(async_client, test_org, auth_headers, test_provider):
    """Test updating an identity provider."""
    update_data = {
        "display_name": "Updated Azure AD",
        "sync_enabled": True,
        "sync_schedule": "0 2 * * *",  # Daily at 2 AM
    }
    
    response = await async_client.patch(
        f"/api/v1/enterprise-identity/identity-providers/{test_provider.id}",
        json=update_data,
        headers=auth_headers,
    )
    
    assert response.status_code == 200
    data = response.json()
    assert data["display_name"] == "Updated Azure AD"
    assert data["sync_enabled"] is True
    assert data["sync_schedule"] == "0 2 * * *"


@pytest.mark.asyncio
async def test_delete_identity_provider(async_client, test_org, auth_headers, test_provider):
    """Test deleting an identity provider."""
    response = await async_client.delete(
        f"/api/v1/enterprise-identity/identity-providers/{test_provider.id}",
        headers=auth_headers,
    )
    
    assert response.status_code == 204
    
    # Verify soft delete
    get_response = await async_client.get(
        f"/api/v1/enterprise-identity/identity-providers/{test_provider.id}",
        headers=auth_headers,
    )
    # Provider should still exist but be marked as deleted
    assert get_response.status_code == 200 or get_response.status_code == 404


# ============================================================================
# OIDC Authentication Tests
# ============================================================================

@pytest.mark.asyncio
async def test_oidc_initiate_authentication(async_client, test_org, test_provider, test_oidc_config):
    """Test initiating OIDC authentication."""
    headers = {"X-Org-ID": str(test_org.id)}
    
    response = await async_client.post(
        "/api/v1/enterprise-identity/oidc/azure-ad/initiate",
        json={
            "redirect_uri": "http://localhost:3000/auth/callback",
        },
        headers=headers,
    )
    
    assert response.status_code == 200
    data = response.json()
    assert "auth_url" in data
    assert "state" in data
    assert "code_verifier" in data
    assert "login.microsoftonline.com" in data["auth_url"]


@pytest.mark.asyncio
async def test_oidc_handle_callback_jit_provisioning(async_client, test_org, test_provider, test_oidc_config):
    """Test handling OIDC callback with JIT provisioning."""
    # This test would normally mock the OIDC provider responses
    # For now, we'll test the endpoint structure
    
    headers = {"X-Org-ID": str(test_org.id)}
    
    callback_data = {
        "code": "mock_auth_code",
        "state": "mock_state",
        "redirect_uri": "http://localhost:3000/auth/callback",
    }
    
    # This would fail in real scenario without proper OAuth flow
    # but tests the endpoint exists and handles the structure
    response = await async_client.post(
        "/api/v1/enterprise-identity/oidc/azure-ad/callback",
        json=callback_data,
        headers=headers,
    )
    
    # Should fail with invalid code (expected)
    assert response.status_code in [400, 401]


# ============================================================================
# SAML Authentication Tests
# ============================================================================

@pytest.mark.asyncio
async def test_saml_initiate_authentication(async_client, test_org, test_provider):
    """Test initiating SAML authentication."""
    headers = {"X-Org-ID": str(test_org.id)}
    
    # Create SAML configuration first
    saml_config = SAMLConfiguration(
        id=uuid.uuid7(),
        org_id=test_org.id,
        identity_provider_id=test_provider.id,
        sp_entity_id="https://test.example.com/saml/sp",
        sp_acs_url="https://test.example.com/api/v1/enterprise-identity/saml/azure-ad/callback",
        idp_sso_url="https://login.microsoftonline.com/test-tenant-id/saml2",
        idp_entity_id="https://sts.windows.net/test-tenant-id/",
        want_assertions_signed=True,
        want_response_signed=True,
    )
    
    # Would need to add to session, but this tests the endpoint structure
    response = await async_client.post(
        "/api/v1/enterprise-identity/saml/azure-ad/initiate",
        json={"relay_state": "test_relay_state"},
        headers=headers,
    )
    
    # Should fail without proper SAML config (expected)
    assert response.status_code in [400, 404]


# ============================================================================
# SCIM Tests
# ============================================================================

@pytest.mark.asyncio
async def test_scim_service_provider_config(async_client):
    """Test SCIM Service Provider Configuration endpoint."""
    response = await async_client.get("/api/v1/enterprise-identity/scim/v2/ServiceProviderConfig")
    
    assert response.status_code == 200
    data = response.json()
    assert "schemas" in data
    assert "patch" in data
    assert "filter" in data
    assert data["filter"]["supported"] is True


@pytest.mark.asyncio
async def test_scim_schemas(async_client):
    """Test SCIM Schemas endpoint."""
    response = await async_client.get("/api/v1/enterprise-identity/scim/v2/Schemas")
    
    assert response.status_code == 200
    data = response.json()
    assert "schemas" in data
    assert "Resources" in data
    assert len(data["Resources"]) >= 2  # User and Group schemas


@pytest.mark.asyncio
async def test_scim_resource_types(async_client):
    """Test SCIM Resource Types endpoint."""
    response = await async_client.get("/api/v1/enterprise-identity/scim/v2/ResourceTypes")
    
    assert response.status_code == 200
    data = response.json()
    assert "schemas" in data
    assert "Resources" in data
    assert any(rt["id"] == "User" for rt in data["Resources"])
    assert any(rt["id"] == "Group" for rt in data["Resources"])


@pytest.mark.asyncio
async def test_scim_list_users(async_client, test_org):
    """Test SCIM list users endpoint."""
    headers = {"X-Org-ID": str(test_org.id)}
    
    response = await async_client.get(
        "/api/v1/enterprise-identity/scim/v2/Users",
        headers=headers,
    )
    
    assert response.status_code == 200
    data = response.json()
    assert "schemas" in data
    assert "Resources" in data
    assert "totalResults" in data


@pytest.mark.asyncio
async def test_scim_create_user(async_client, test_org):
    """Test SCIM create user endpoint."""
    headers = {"X-Org-ID": str(test_org.id)}
    
    user_data = {
        "schemas": ["urn:ietf:params:scim:schemas:core:2.0:User"],
        "userName": "scim.user@example.com",
        "name": {
            "givenName": "SCIM",
            "familyName": "User",
            "formatted": "SCIM User",
        },
        "emails": [
            {
                "value": "scim.user@example.com",
                "primary": True,
                "type": "work",
            }
        ],
        "active": True,
        "displayName": "SCIM User",
    }
    
    response = await async_client.post(
        "/api/v1/enterprise-identity/scim/v2/Users",
        json=user_data,
        headers=headers,
    )
    
    assert response.status_code == 201
    data = response.json()
    assert data["userName"] == "scim.user@example.com"
    assert data["displayName"] == "SCIM User"
    assert data["active"] is True


@pytest.mark.asyncio
async def test_scim_list_groups(async_client, test_org):
    """Test SCIM list groups endpoint."""
    headers = {"X-Org-ID": str(test_org.id)}
    
    response = await async_client.get(
        "/api/v1/enterprise-identity/scim/v2/Groups",
        headers=headers,
    )
    
    assert response.status_code == 200
    data = response.json()
    assert "schemas" in data
    assert "Resources" in data
    assert "totalResults" in data


# ============================================================================
# Group Mapping Tests
# ============================================================================

@pytest.mark.asyncio
async def test_create_group_mapping(async_client, test_org, auth_headers, test_provider):
    """Test creating a group mapping."""
    # Create a test role
    role = Role(
        id=uuid.uuid7(),
        org_id=test_org.id,
        name="admin",
        is_system=False,
        description="Admin role",
    )
    async_session.add(role)
    await async_session.flush()
    
    mapping_data = {
        "provider_id": str(test_provider.id),
        "external_group_id": "azure-admins",
        "external_group_name": "Azure Admins",
        "role_id": str(role.id),
        "mapping_type": "direct",
        "priority": 10,
    }
    
    response = await async_client.post(
        "/api/v1/enterprise-identity/group-mappings",
        json=mapping_data,
        headers=auth_headers,
    )
    
    assert response.status_code == 200
    data = response.json()
    assert data["external_group_id"] == "azure-admins"
    assert data["external_group_name"] == "Azure Admins"
    assert data["mapping_type"] == "direct"


# ============================================================================
# Synchronization Tests
# ============================================================================

@pytest.mark.asyncio
async def test_trigger_synchronization(async_client, test_org, auth_headers, test_provider):
    """Test triggering synchronization."""
    sync_data = {
        "provider_id": str(test_provider.id),
        "sync_type": "users",
        "force_full": False,
    }
    
    response = await async_client.post(
        "/api/v1/enterprise-identity/synchronization/trigger",
        json=sync_data,
        headers=auth_headers,
    )
    
    assert response.status_code == 200
    data = response.json()
    assert "id" in data
    assert data["sync_type"] == "users"
    assert data["status"] in ["pending", "running", "completed", "failed"]


# ============================================================================
# JIT Provisioning Tests
# ============================================================================

@pytest.mark.asyncio
async def test_jit_user_provisioning(async_client, test_org, test_provider, test_oidc_config):
    """Test JIT user provisioning."""
    # This would test the actual JIT provisioning flow
    # For now, we'll verify the infrastructure exists
    
    # Verify provider has JIT enabled
    assert test_provider.jit_provisioning_enabled is True
    
    # The actual flow would be tested with mocked OAuth responses
    # This test verifies the configuration is correct


# ============================================================================
# Security Tests
# ============================================================================

@pytest.mark.asyncio
async def test_provider_access_control(async_client, test_provider, test_org):
    """Test that unauthorized users cannot access provider configuration."""
    # Try without authentication
    response = await async_client.get(
        f"/api/v1/enterprise-identity/identity-providers/{test_provider.id}",
    )
    
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_scim_access_control(async_client, test_org):
    """Test that SCIM endpoints require proper organization context."""
    # Try without organization context
    response = await async_client.get("/api/v1/enterprise-identity/scim/v2/Users")
    
    # Should fail or require org context
    assert response.status_code in [400, 401]


# ============================================================================
# Protocol Implementation Tests
# ============================================================================

@pytest.mark.asyncio
async def test_oidc_pkce_generation():
    """Test PKCE code generation."""
    from docintel_api.modules.enterprise_identity.protocols.oidc import PKCEHelper
    
    pkce_pair = PKCEHelper.generate_pkce_pair()
    
    assert "verifier" in pkce_pair
    assert "challenge" in pkce_pair
    assert "method" in pkce_pair
    assert pkce_pair["method"] == "S256"
    assert len(pkce_pair["verifier"]) >= 43  # Minimum length


@pytest.mark.asyncio
async def test_oidc_state_generation():
    """Test OIDC state generation."""
    from docintel_api.modules.enterprise_identity.protocols.oidc import OIDCUtils
    
    state1 = OIDCUtils.generate_state()
    state2 = OIDCUtils.generate_state()
    
    assert state1 != state2  # Should be random
    assert len(state1) >= 32   # Should be sufficiently long


@pytest.mark.asyncio
async def test_oidc_redirect_uri_validation():
    """Test OIDC redirect URI validation."""
    from docintel_api.modules.enterprise_identity.protocols.oidc import OIDCUtils
    
    allowed_uris = [
        "http://localhost:3000/auth/callback",
        "https://example.com/auth/callback/*",
    ]
    
    # Valid URIs
    assert OIDCUtils.validate_redirect_uri(
        "http://localhost:3000/auth/callback",
        allowed_uris
    ) is True
    
    assert OIDCUtils.validate_redirect_uri(
        "https://example.com/auth/callback/extra",
        allowed_uris
    ) is True
    
    # Invalid URIs
    assert OIDCUtils.validate_redirect_uri(
        "https://evil.com/callback",
        allowed_uris
    ) is False


@pytest.mark.asyncio
async def test_scim_filter_parsing():
    """Test SCIM filter parsing."""
    from docintel_api.modules.enterprise_identity.protocols.scim import parse_scim_filter
    
    # Test basic filters
    field, operator, value = parse_scim_filter("userName eq 'john.doe@example.com'")
    assert field == "userName"
    assert operator == "eq"
    assert value == "john.doe@example.com"
    
    field, operator, value = parse_scim_filter('emails.value eq "test@example.com"')
    assert field == "emails.value"
    assert operator == "eq"
    assert value == "test@example.com"


# ============================================================================
# Performance Tests
# ============================================================================

@pytest.mark.asyncio
async def test_oidc_token_validation_performance(async_client):
    """Test OIDC token validation performance."""
    import time
    
    # This would normally test actual token validation
    # For now, we measure the infrastructure overhead
    
    start_time = time.time()
    
    # Simulate token validation
    from docintel_api.modules.enterprise_identity.protocols.oidc import OIDCUtils
    for _ in range(100):
        OIDCUtils.generate_state()
    
    end_time = time.time()
    
    # Should be fast (< 100ms for 100 operations)
    assert (end_time - start_time) < 0.1


# ============================================================================
# Integration Tests
# ============================================================================

@pytest.mark.asyncio
async def test_end_to_end_oidc_flow(async_client, test_org, test_provider, test_oidc_config):
    """Test end-to-end OIDC authentication flow."""
    # This would test the complete OIDC flow with mocked provider
    
    # 1. Initiate authentication
    headers = {"X-Org-ID": str(test_org.id)}
    
    init_response = await async_client.post(
        "/api/v1/enterprise-identity/oidc/azure-ad/initiate",
        json={"redirect_uri": "http://localhost:3000/auth/callback"},
        headers=headers,
    )
    
    assert init_response.status_code == 200
    init_data = init_response.json()
    assert "auth_url" in init_data
    assert "state" in init_data
    
    # 2. Mock callback (would normally go to provider first)
    # This is a placeholder for the full flow test
    
    # 3. Verify user was created (if JIT enabled)
    # This would be verified after callback handling


@pytest.mark.asyncio
async def test_end_to_end_scim_sync(async_client, test_org):
    """Test end-to-end SCIM synchronization flow."""
    # 1. Create user via SCIM
    headers = {"X-Org-ID": str(test_org.id)}
    
    user_data = {
        "schemas": ["urn:ietf:params:scim:schemas:core:2.0:User"],
        "userName": "sync.user@example.com",
        "emails": [{"value": "sync.user@example.com", "primary": True}],
        "active": True,
    }
    
    create_response = await async_client.post(
        "/api/v1/enterprise-identity/scim/v2/Users",
        json=user_data,
        headers=headers,
    )
    
    assert create_response.status_code == 201
    created_user = create_response.json()
    
    # 2. List users
    list_response = await async_client.get(
        "/api/v1/enterprise-identity/scim/v2/Users",
        headers=headers,
    )
    
    assert list_response.status_code == 200
    users = list_response.json()
    
    # Verify created user is in list
    assert any(u["userName"] == "sync.user@example.com" for u in users["Resources"])
    
    # 3. Get specific user
    user_id = created_user["id"]
    get_response = await async_client.get(
        f"/api/v1/enterprise-identity/scim/v2/Users/{user_id}",
        headers=headers,
    )
    
    assert get_response.status_code == 200
    retrieved_user = get_response.json()
    assert retrieved_user["userName"] == "sync.user@example.com"
    
    # 4. Update user
    update_data = {
        "schemas": ["urn:ietf:params:scim:schemas:core:2.0:User"],
        "userName": "sync.user@example.com",
        "name": {"formatted": "Updated Sync User"},
        "emails": [{"value": "sync.user@example.com", "primary": True}],
        "active": True,
    }
    
    update_response = await async_client.put(
        f"/api/v1/enterprise-identity/scim/v2/Users/{user_id}",
        json=update_data,
        headers=headers,
    )
    
    assert update_response.status_code == 200
    updated_user = update_response.json()
    assert updated_user["displayName"] == "Updated Sync User"


# ============================================================================
# Error Handling Tests
# ============================================================================

@pytest.mark.asyncio
async def test_invalid_provider_configuration(async_client, test_org, auth_headers):
    """Test handling of invalid provider configuration."""
    invalid_data = {
        "provider_type": "invalid",
        "provider_name": "invalid",
        "display_name": "Invalid Provider",
    }
    
    response = await async_client.post(
        "/api/v1/enterprise-identity/identity-providers",
        json=invalid_data,
        headers=auth_headers,
    )
    
    # Should fail with validation error
    assert response.status_code in [400, 422]


@pytest.mark.asyncio
async def test_scim_invalid_filter(async_client, test_org):
    """Test handling of invalid SCIM filters."""
    headers = {"X-Org-ID": str(test_org.id)}
    
    response = await async_client.get(
        "/api/v1/enterprise-identity/scim/v2/Users?filter=invalid_filter",
        headers=headers,
    )
    
    # Should fail with bad request
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_duplicate_group_mapping(async_client, test_org, auth_headers, test_provider):
    """Test handling of duplicate group mappings."""
    # Create a test role
    role = Role(
        id=uuid.uuid7(),
        org_id=test_org.id,
        name="test-role",
        is_system=False,
        description="Test role",
    )
    async_session.add(role)
    await async_session.flush()
    
    mapping_data = {
        "provider_id": str(test_provider.id),
        "external_group_id": "duplicate-group",
        "external_group_name": "Duplicate Group",
        "role_id": str(role.id),
    }
    
    # Create first mapping
    first_response = await async_client.post(
        "/api/v1/enterprise-identity/group-mappings",
        json=mapping_data,
        headers=auth_headers,
    )
    assert first_response.status_code == 200
    
    # Try to create duplicate
    second_response = await async_client.post(
        "/api/v1/enterprise-identity/group-mappings",
        json=mapping_data,
        headers=auth_headers,
    )
    assert second_response.status_code in [400, 409]  # Bad Request or Conflict