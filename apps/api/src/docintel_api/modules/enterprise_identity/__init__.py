"""Enterprise Identity module initialization.

Per Sprint 12 requirements for Enterprise Identity & Access.
"""

from .models import (
    GroupMapping,
    IdentityProvider,
    OIDCConfiguration,
    SAMLConfiguration,
    SCIMEndpoint,
    SynchronizedGroup,
    SynchronizedUser,
    SynchronizationJob,
)
from .schemas import (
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
    SCIMEndpointCreate,
    SCIMEndpointResponse,
    SCIMEndpointUpdate,
    SynchronizedGroupResponse,
    SynchronizedUserResponse,
    SynchronizationJobResponse,
    SyncTriggerRequest,
)
from .services import (
    EnterpriseAuthenticationService,
    GroupMappingService,
    IdentityProviderService,
    SynchronizationService,
)

__all__ = [
    # Models
    "IdentityProvider",
    "SAMLConfiguration",
    "OIDCConfiguration",
    "SCIMEndpoint",
    "SynchronizedUser",
    "SynchronizedGroup",
    "GroupMapping",
    "SynchronizationJob",
    # Schemas
    "IdentityProviderCreate",
    "IdentityProviderUpdate",
    "IdentityProviderResponse",
    "IdentityProviderListResponse",
    "SAMLConfigurationCreate",
    "SAMLConfigurationUpdate",
    "SAMLConfigurationResponse",
    "OIDCConfigurationCreate",
    "OIDCConfigurationUpdate",
    "OIDCConfigurationResponse",
    "SCIMEndpointCreate",
    "SCIMEndpointUpdate",
    "SCIMEndpointResponse",
    "SynchronizedUserResponse",
    "SynchronizedGroupResponse",
    "GroupMappingCreate",
    "GroupMappingUpdate",
    "GroupMappingResponse",
    "SynchronizationJobResponse",
    "SyncTriggerRequest",
    "OIDCAuthRequest",
    "OIDCAuthResponse",
    "AvailableProvidersResponse",
    "AuthProviderInfo",
    # Services
    "IdentityProviderService",
    "EnterpriseAuthenticationService",
    "SynchronizationService",
    "GroupMappingService",
]