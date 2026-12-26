"""Enterprise Identity service layer.

Per Sprint 12 requirements for Enterprise Identity & Access.
Implements business logic for identity provider management, authentication, and synchronization.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.kernel.audit import emit as audit_emit
from docintel_api.kernel.crypto import encrypt_field, decrypt_field
from docintel_api.kernel.db.tenant import tenant_context_async, TenantContext
from docintel_api.kernel.errors import AlreadyExists, Conflict, NotFound, PermissionDenied
from docintel_api.kernel.log import get_logger
from docintel_api.modules.enterprise_identity.models import (
    GroupMapping,
    IdentityProvider,
    OIDCConfiguration,
    SAMLConfiguration,
    SynchronizedGroup,
    SynchronizedUser,
    SynchronizationJob,
    SCIMEndpoint,
)
from docintel_api.modules.identity.models import User, UserIdentity
from docintel_api.modules.identity.services import SessionService
from docintel_api.modules.orgs.models import Organization, UserMembership
from docintel_api.modules.rbac.models import Role
from docintel_api.modules.rbac.services import RBACService

logger = get_logger(__name__)


class IdentityProviderService:
    """Service for managing identity providers."""

    def __init__(self, session: AsyncSession, org_id: uuid.UUID, actor_id: uuid.UUID) -> None:
        """Initialize identity provider service.
        
        Args:
            session: Database session
            org_id: Organization ID
            actor_id: User ID performing the action
        """
        self.session = session
        self.org_id = org_id
        self.actor_id = actor_id

    async def create_provider(
        self,
        *,
        provider_type: str,
        provider_name: str,
        display_name: str,
        config: dict[str, Any],
        encrypted_secrets: dict[str, str] | None = None,
    ) -> IdentityProvider:
        """Create a new identity provider.
        
        Args:
            provider_type: Type of provider (saml, oidc)
            provider_name: Name of provider (azure-ad, okta, google)
            display_name: Display name for UI
            config: Provider configuration
            encrypted_secrets: Encrypted secrets
            
        Returns:
            Created identity provider
            
        Raises:
            AlreadyExists: If provider already exists for this org
        """
        # Check if provider already exists
        stmt = select(IdentityProvider).where(
            IdentityProvider.org_id == self.org_id,
            IdentityProvider.provider_name == provider_name,
        )
        result = await self.session.execute(stmt)
        if result.scalar_one_or_none():
            raise AlreadyExists(f"Provider {provider_name} already exists for this organization")
        
        # Encrypt sensitive fields
        secrets = encrypted_secrets or {}
        encrypted_secrets_data = {}
        for key, value in secrets.items():
            if value:
                encrypted_secrets_data[f"{key}_encrypted"] = encrypt_field(value)
        
        # Create provider
        provider = IdentityProvider(
            id=uuid.uuid7(),
            org_id=self.org_id,
            provider_type=provider_type,
            provider_name=provider_name,
            display_name=display_name,
            **config,
            **encrypted_secrets_data,
        )
        
        self.session.add(provider)
        await self.session.flush()
        
        # Audit log
        async with tenant_context_async(
            TenantContext(org_id=self.org_id, user_id=self.actor_id, actor_type="user")
        ):
            await audit_emit(
                action="identity_provider.create",
                actor_id=self.actor_id,
                actor_type="user",
                resource_type="identity_provider",
                resource_id=provider.id,
                detail={
                    "provider_type": provider_type,
                    "provider_name": provider_name,
                },
            )
        
        logger.info(f"Created identity provider {provider.id} ({provider_name}) for org {self.org_id}")
        return provider

    async def get_provider(self, provider_id: uuid.UUID) -> IdentityProvider:
        """Get identity provider by ID.
        
        Args:
            provider_id: Provider ID
            
        Returns:
            Identity provider
            
        Raises:
            NotFound: If provider not found
        """
        stmt = select(IdentityProvider).where(
            IdentityProvider.id == provider_id,
            IdentityProvider.org_id == self.org_id,
        )
        result = await self.session.execute(stmt)
        provider = result.scalar_one_or_none()
        
        if provider is None:
            raise NotFound(f"Identity provider {provider_id} not found")
        
        return provider

    async def list_providers(
        self,
        *,
        provider_type: str | None = None,
        enabled: bool | None = None,
    ) -> list[IdentityProvider]:
        """List identity providers for the organization.
        
        Args:
            provider_type: Filter by provider type
            enabled: Filter by enabled status
            
        Returns:
            List of identity providers
        """
        stmt = select(IdentityProvider).where(IdentityProvider.org_id == self.org_id)
        
        if provider_type:
            stmt = stmt.where(IdentityProvider.provider_type == provider_type)
        
        if enabled is not None:
            stmt = stmt.where(IdentityProvider.enabled == enabled)
        
        stmt = stmt.order_by(IdentityProvider.created_at.desc())
        
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def update_provider(
        self,
        provider_id: uuid.UUID,
        updates: dict[str, Any],
    ) -> IdentityProvider:
        """Update identity provider.
        
        Args:
            provider_id: Provider ID
            updates: Fields to update
            
        Returns:
            Updated identity provider
            
        Raises:
            NotFound: If provider not found
        """
        provider = await self.get_provider(provider_id)
        
        # Encrypt sensitive fields if provided
        if "client_secret" in updates:
            updates["client_secret_encrypted"] = encrypt_field(updates.pop("client_secret"))
        
        if "auth_token" in updates:
            updates["auth_token_encrypted"] = encrypt_field(updates.pop("auth_token"))
        
        # Update fields
        for key, value in updates.items():
            if hasattr(provider, key) and value is not None:
                setattr(provider, key, value)
        
        provider.updated_at = datetime.now(UTC)
        await self.session.flush()
        
        # Audit log
        async with tenant_context_async(
            TenantContext(org_id=self.org_id, user_id=self.actor_id, actor_type="user")
        ):
            await audit_emit(
                action="identity_provider.update",
                actor_id=self.actor_id,
                actor_type="user",
                resource_type="identity_provider",
                resource_id=provider.id,
                detail={"updated_fields": list(updates.keys())},
            )
        
        return provider

    async def delete_provider(self, provider_id: uuid.UUID) -> None:
        """Delete identity provider.
        
        Args:
            provider_id: Provider ID
            
        Raises:
            NotFound: If provider not found
        """
        provider = await self.get_provider(provider_id)
        
        # Soft delete
        provider.deleted_at = datetime.now(UTC)
        provider.updated_at = datetime.now(UTC)
        
        await self.session.flush()
        
        # Audit log
        async with tenant_context_async(
            TenantContext(org_id=self.org_id, user_id=self.actor_id, actor_type="user")
        ):
            await audit_emit(
                action="identity_provider.delete",
                actor_id=self.actor_id,
                actor_type="user",
                resource_type="identity_provider",
                resource_id=provider.id,
            )
        
        logger.info(f"Deleted identity provider {provider_id} for org {self.org_id}")


class EnterpriseAuthenticationService:
    """Service for enterprise authentication operations."""

    def __init__(self, session: AsyncSession, org_id: uuid.UUID) -> None:
        """Initialize authentication service.
        
        Args:
            session: Database session
            org_id: Organization ID
        """
        self.session = session
        self.org_id = org_id

    async def authenticate_with_saml(
        self,
        *,
        provider_id: uuid.UUID,
        saml_response: str,
        relay_state: str | None = None,
        device_id: str | None = None,
        user_agent: str | None = None,
        ip: str | None = None,
        access_token_secret: str,
    ) -> dict[str, Any]:
        """Authenticate user via SAML.
        
        Args:
            provider_id: Identity provider ID
            saml_response: SAML response from IdP
            relay_state: Optional relay state
            device_id: Device identifier
            user_agent: User agent string
            ip: Client IP address
            access_token_secret: Secret for access token signing
            
        Returns:
            Dictionary containing user, session, tokens
        """
        from docintel_api.modules.enterprise_identity.protocols.saml import SAMLResponseValidator
        
        # Get provider configuration
        provider = await self._get_provider(provider_id)
        
        # Get SAML configuration
        saml_config = await self._get_saml_config(provider_id)
        
        # Build config dict for validator
        config = {
            "sp_entity_id": saml_config.sp_entity_id,
            "sp_acs_url": saml_config.sp_acs_url,
            "want_assertions_signed": saml_config.want_assertions_signed,
            "want_response_signed": saml_config.want_response_signed,
            "allowed_clock_skew_seconds": saml_config.allowed_clock_skew_seconds,
            "allowed_audiences": saml_config.allowed_audiences,
            "idp_x509_cert": saml_config.idp_x509_cert,
        }
        
        # Validate SAML response
        validator = SAMLResponseValidator(config)
        user_info = await validator.validate_response(saml_response=saml_response)
        
        # Process user (JIT provisioning if enabled)
        user = await self._process_user(
            provider=provider,
            external_user_info=user_info,
        )
        
        # Create session
        session_service = SessionService(self.session, access_token_secret=access_token_secret)
        session = await session_service.create_session(
            user=user,
            org_id=self.org_id,
            device_id=device_id,
            user_agent=user_agent,
            ip=ip,
        )
        
        # Issue tokens
        access_token, expires_in = session_service.issue_access_token(
            session_id=session.id,
            user_id=user.id,
            org_id=self.org_id,
        )
        
        refresh_token = session._refresh_token  # type: ignore
        
        # Audit log
        async with tenant_context_async(
            TenantContext(org_id=self.org_id, user_id=user.id, actor_type="user")
        ):
            await audit_emit(
                action="user.enterprise_login",
                actor_id=user.id,
                actor_type="user",
                resource_type="session",
                resource_id=session.id,
                detail={
                    "provider": provider.provider_name,
                    "provider_type": "saml",
                },
            )
        
        return {
            "user": user,
            "session": session,
            "access_token": access_token,
            "refresh_token": refresh_token,
            "expires_in": expires_in,
        }

    async def authenticate_with_oidc(
        self,
        *,
        provider_id: uuid.UUID,
        code: str,
        state: str,
        redirect_uri: str,
        device_id: str | None = None,
        user_agent: str | None = None,
        ip: str | None = None,
        access_token_secret: str,
    ) -> dict[str, Any]:
        """Authenticate user via OIDC.
        
        Args:
            provider_id: Identity provider ID
            code: Authorization code from provider
            state: State parameter
            redirect_uri: Redirect URI
            device_id: Device identifier
            user_agent: User agent string
            ip: Client IP address
            access_token_secret: Secret for access token signing
            
        Returns:
            Dictionary containing user, session, tokens
        """
        from docintel_api.modules.enterprise_identity.protocols.oidc import OIDCClient
        
        # Get provider configuration
        provider = await self._get_provider(provider_id)
        
        # Get OIDC configuration
        oidc_config = await self._get_oidc_config(provider_id)
        
        # Build config dict
        config = {
            "client_id": oidc_config.client_id,
            "issuer": oidc_config.issuer,
            "scopes": oidc_config.scopes,
            "authorization_endpoint": oidc_config.authorization_endpoint,
            "token_endpoint": oidc_config.token_endpoint,
            "userinfo_endpoint": oidc_config.userinfo_endpoint,
            "jwks_uri": oidc_config.jwks_uri,
            "end_session_endpoint": oidc_config.end_session_endpoint,
            "response_type": oidc_config.response_type,
            "response_mode": oidc_config.response_mode,
            "grant_type": oidc_config.grant_type,
            "token_endpoint_auth_method": oidc_config.token_endpoint_auth_method,
            "pkce_enabled": oidc_config.pkce_enabled,
            "nonce_enabled": oidc_config.nonce_enabled,
            "code_challenge_method": oidc_config.code_challenge_method,
            "id_token_signed_response_alg": oidc_config.id_token_signed_response_alg,
        }
        
        # Get encrypted secrets
        encrypted_secrets = {
            "client_secret": decrypt_field(oidc_config.client_secret_encrypted),
        }
        
        # Create OIDC client
        oidc_client = OIDCClient(config, encrypted_secrets)
        
        # Exchange code for tokens
        tokens = await oidc_client.exchange_code_for_token(
            code=code,
            redirect_uri=redirect_uri,
            state=state,
        )
        
        # Validate ID token
        id_token = tokens.get("id_token")
        if id_token:
            claims = await oidc_client.validate_id_token(
                id_token=id_token,
                nonce=state,
            )
        
        # Get user info
        user_info = await oidc_client.get_userinfo(access_token=tokens.get("access_token", ""))
        
        # Process user (JIT provisioning if enabled)
        user = await self._process_user(
            provider=provider,
            external_user_info=user_info,
        )
        
        # Create session
        session_service = SessionService(self.session, access_token_secret=access_token_secret)
        session = await session_service.create_session(
            user=user,
            org_id=self.org_id,
            device_id=device_id,
            user_agent=user_agent,
            ip=ip,
        )
        
        # Issue tokens
        access_token, expires_in = session_service.issue_access_token(
            session_id=session.id,
            user_id=user.id,
            org_id=self.org_id,
        )
        
        refresh_token = session._refresh_token  # type: ignore
        
        # Audit log
        async with tenant_context_async(
            TenantContext(org_id=self.org_id, user_id=user.id, actor_type="user")
        ):
            await audit_emit(
                action="user.enterprise_login",
                actor_id=user.id,
                actor_type="user",
                resource_type="session",
                resource_id=session.id,
                detail={
                    "provider": provider.provider_name,
                    "provider_type": "oidc",
                },
            )
        
        return {
            "user": user,
            "session": session,
            "access_token": access_token,
            "refresh_token": refresh_token,
            "expires_in": expires_in,
        }

    async def _get_provider(self, provider_id: uuid.UUID) -> IdentityProvider:
        """Get identity provider."""
        stmt = select(IdentityProvider).where(
            IdentityProvider.id == provider_id,
            IdentityProvider.org_id == self.org_id,
            IdentityProvider.enabled == True,
        )
        result = await self.session.execute(stmt)
        provider = result.scalar_one_or_none()
        
        if provider is None:
            raise NotFound(f"Identity provider {provider_id} not found or disabled")
        
        return provider

    async def _get_saml_config(self, provider_id: uuid.UUID) -> SAMLConfiguration:
        """Get SAML configuration."""
        stmt = select(SAMLConfiguration).where(
            SAMLConfiguration.identity_provider_id == provider_id,
        )
        result = await self.session.execute(stmt)
        saml_config = result.scalar_one_or_none()
        
        if saml_config is None:
            raise NotFound(f"SAML configuration for provider {provider_id} not found")
        
        return saml_config

    async def _get_oidc_config(self, provider_id: uuid.UUID) -> OIDCConfiguration:
        """Get OIDC configuration."""
        stmt = select(OIDCConfiguration).where(
            OIDCConfiguration.identity_provider_id == provider_id,
        )
        result = await self.session.execute(stmt)
        oidc_config = result.scalar_one_or_none()
        
        if oidc_config is None:
            raise NotFound(f"OIDC configuration for provider {provider_id} not found")
        
        return oidc_config

    async def _process_user(
        self,
        provider: IdentityProvider,
        external_user_info: dict[str, Any],
    ) -> User:
        """Process user from external provider (JIT provisioning).
        
        Args:
            provider: Identity provider
            external_user_info: User information from provider
            
        Returns:
            User object
        """
        email = external_user_info.get("external_email") or external_user_info.get("email")
        external_id = external_user_info.get("external_id") or external_user_info.get("sub")
        
        if not email:
            raise Conflict("No email address provided by identity provider")
        
        # Find existing user
        stmt = select(User).where(User.email == email.lower())
        result = await self.session.execute(stmt)
        user = result.scalar_one_or_none()
        
        if user is None:
            # JIT provisioning
            if not provider.jit_provisioning_enabled:
                raise PermissionDenied("User not found and JIT provisioning is disabled")
            
            user = await self._jit_provision_user(
                provider=provider,
                external_user_info=external_user_info,
            )
        
        # Update user info
        if external_user_info.get("display_name"):
            user.name = external_user_info["display_name"]
        
        # Update last login
        user.last_login_at = datetime.now(UTC)
        
        await self.session.flush()
        
        return user

    async def _jit_provision_user(
        self,
        provider: IdentityProvider,
        external_user_info: dict[str, Any],
    ) -> User:
        """Just-in-time provision a new user.
        
        Args:
            provider: Identity provider
            external_user_info: User information from provider
            
        Returns:
            Provisioned user
        """
        email = external_user_info.get("external_email") or external_user_info.get("email")
        external_id = external_user_info.get("external_id") or external_user_info.get("sub")
        
        # Create user
        user = User(
            id=uuid.uuid7(),
            email=email.lower(),
            name=external_user_info.get("display_name", email.split("@")[0]),
            status="active",
            last_login_at=datetime.now(UTC),
        )
        self.session.add(user)
        await self.session.flush()
        
        # Create user identity
        user_identity = UserIdentity(
            id=uuid.uuid7(),
            user_id=user.id,
            provider=provider.provider_name,
            external_id=external_id,
            email_at_link=email,
        )
        self.session.add(user_identity)
        await self.session.flush()
        
        # Create synchronized user record
        sync_user = SynchronizedUser(
            id=uuid.uuid7(),
            org_id=self.org_id,
            identity_provider_id=provider.id,
            user_id=user.id,
            external_id=external_id,
            external_username=external_user_info.get("external_username"),
            external_email=email,
            display_name=external_user_info.get("display_name"),
            first_name=external_user_info.get("first_name"),
            last_name=external_user_info.get("last_name"),
            active=True,
            attributes=external_user_info.get("attributes", {}),
            groups=external_user_info.get("groups", []),
            last_synced_at=datetime.now(UTC),
            sync_status="synced",
        )
        self.session.add(sync_user)
        await self.session.flush()
        
        # Create or update membership
        await self._ensure_membership(user)
        
        # Audit log
        async with tenant_context_async(
            TenantContext(org_id=self.org_id, user_id=user.id, actor_type="user")
        ):
            await audit_emit(
                action="user.jit_provisioned",
                actor_id=user.id,
                actor_type="user",
                resource_type="user",
                resource_id=user.id,
                detail={
                    "provider": provider.provider_name,
                    "external_id": external_id,
                },
            )
        
        logger.info(f"JIT provisioned user {user.id} from provider {provider.provider_name}")
        return user

    async def _ensure_membership(self, user: User) -> UserMembership:
        """Ensure user has membership in the organization.
        
        Args:
            user: User object
            
        Returns:
            User membership
        """
        # Check for existing membership
        stmt = select(UserMembership).where(
            UserMembership.user_id == user.id,
            UserMembership.org_id == self.org_id,
        )
        result = await self.session.execute(stmt)
        membership = result.scalar_one_or_none()
        
        if membership is None:
            # Get default role for new members
            rbac = RBACService(self.session)
            default_role = await rbac.get_or_create_role(
                name="member",
                is_system=True,
                description="Default member role",
            )
            
            # Create membership
            membership = UserMembership(
                id=uuid.uuid7(),
                user_id=user.id,
                role_id=default_role.id,
                org_id=self.org_id,
                status="active",
                invited_by=None,
                accepted_at=datetime.now(UTC),
            )
            self.session.add(membership)
            await self.session.flush()
        
        return membership


class SynchronizationService:
    """Service for user/group synchronization."""

    def __init__(self, session: AsyncSession, org_id: uuid.UUID, actor_id: uuid.UUID) -> None:
        """Initialize synchronization service.
        
        Args:
            session: Database session
            org_id: Organization ID
            actor_id: User ID performing the action
        """
        self.session = session
        self.org_id = org_id
        self.actor_id = actor_id

    async def trigger_synchronization(
        self,
        provider_id: uuid.UUID,
        sync_type: str,
        force_full: bool = False,
    ) -> SynchronizationJob:
        """Trigger a synchronization job.
        
        Args:
            provider_id: Identity provider ID
            sync_type: Type of synchronization (users, groups, full, delta)
            force_full: Force full sync regardless of schedule
            
        Returns:
            Synchronization job
        """
        # Get provider
        stmt = select(IdentityProvider).where(
            IdentityProvider.id == provider_id,
            IdentityProvider.org_id == self.org_id,
        )
        result = await self.session.execute(stmt)
        provider = result.scalar_one_or_none()
        
        if provider is None:
            raise NotFound(f"Identity provider {provider_id} not found")
        
        if not provider.sync_enabled:
            raise Conflict("Synchronization is disabled for this provider")
        
        # Create sync job
        job = SynchronizationJob(
            id=uuid.uuid7(),
            org_id=self.org_id,
            identity_provider_id=provider_id,
            sync_type=sync_type,
            status="pending",
        )
        self.session.add(job)
        await self.session.flush()
        
        # Enqueue async task (would use Celery in production)
        # For now, run synchronously
        await self._run_synchronization(job, force_full=force_full)
        
        return job

    async def _run_synchronization(
        self,
        job: SynchronizationJob,
        force_full: bool = False,
    ) -> None:
        """Run the synchronization job.
        
        Args:
            job: Synchronization job
            force_full: Force full sync
        """
        try:
            # Update job status
            job.status = "running"
            job.started_at = datetime.now(UTC)
            await self.session.flush()
            
            # Get provider
            stmt = select(IdentityProvider).where(
                IdentityProvider.id == job.identity_provider_id,
            )
            result = await self.session.execute(stmt)
            provider = result.scalar_one_or_none()
            
            if provider is None:
                raise NotFound(f"Identity provider {job.identity_provider_id} not found")
            
            # Perform sync based on type
            if job.sync_type in ["users", "full"]:
                await self._sync_users(provider, job, force_full)
            
            if job.sync_type in ["groups", "full"]:
                await self._sync_groups(provider, job, force_full)
            
            # Update job status
            job.status = "completed"
            job.completed_at = datetime.now(UTC)
            await self.session.flush()
            
        except Exception as e:
            logger.error(f"Synchronization job {job.id} failed: {e}")
            job.status = "failed"
            job.completed_at = datetime.now(UTC)
            job.error_message = str(e)
            await self.session.flush()

    async def _sync_users(
        self,
        provider: IdentityProvider,
        job: SynchronizationJob,
        force_full: bool,
    ) -> None:
        """Synchronize users from provider.
        
        Args:
            provider: Identity provider
            job: Synchronization job
            force_full: Force full sync
        """
        # This would call provider-specific sync logic
        # For now, implement placeholder
        job.total_records = 0
        job.processed_records = 0
        job.failed_records = 0
        logger.info(f"User sync for provider {provider.id} (placeholder)")

    async def _sync_groups(
        self,
        provider: IdentityProvider,
        job: SynchronizationJob,
        force_full: bool,
    ) -> None:
        """Synchronize groups from provider.
        
        Args:
            provider: Identity provider
            job: Synchronization job
            force_full: Force full sync
        """
        # This would call provider-specific sync logic
        # For now, implement placeholder
        logger.info(f"Group sync for provider {provider.id} (placeholder)")


class GroupMappingService:
    """Service for managing group-to-role mappings."""

    def __init__(self, session: AsyncSession, org_id: uuid.UUID, actor_id: uuid.UUID) -> None:
        """Initialize group mapping service.
        
        Args:
            session: Database session
            org_id: Organization ID
            actor_id: User ID performing the action
        """
        self.session = session
        self.org_id = org_id
        self.actor_id = actor_id

    async def create_mapping(
        self,
        *,
        provider_id: uuid.UUID,
        external_group_id: str,
        external_group_name: str,
        role_id: uuid.UUID,
        mapping_type: str = "direct",
        priority: int = 0,
    ) -> GroupMapping:
        """Create a group mapping.
        
        Args:
            provider_id: Identity provider ID
            external_group_id: External group ID
            external_group_name: External group name
            role_id: Internal role ID to map to
            mapping_type: Type of mapping
            priority: Priority for rule evaluation
            
        Returns:
            Created group mapping
        """
        # Validate role exists and belongs to org
        stmt = select(Role).where(
            Role.id == role_id,
            (Role.org_id == self.org_id) | (Role.org_id.is_(None)),  # System roles
        )
        result = await self.session.execute(stmt)
        role = result.scalar_one_or_none()
        
        if role is None:
            raise NotFound(f"Role {role_id} not found")
        
        # Check for existing mapping
        stmt = select(GroupMapping).where(
            GroupMapping.org_id == self.org_id,
            GroupMapping.identity_provider_id == provider_id,
            GroupMapping.external_group_id == external_group_id,
        )
        result = await self.session.execute(stmt)
        if result.scalar_one_or_none():
            raise AlreadyExists(f"Mapping for group {external_group_id} already exists")
        
        # Create mapping
        mapping = GroupMapping(
            id=uuid.uuid7(),
            org_id=self.org_id,
            identity_provider_id=provider_id,
            external_group_id=external_group_id,
            external_group_name=external_group_name,
            role_id=role_id,
            mapping_type=mapping_type,
            priority=priority,
            enabled=True,
        )
        self.session.add(mapping)
        await self.session.flush()
        
        # Audit log
        async with tenant_context_async(
            TenantContext(org_id=self.org_id, user_id=self.actor_id, actor_type="user")
        ):
            await audit_emit(
                action="group_mapping.create",
                actor_id=self.actor_id,
                actor_type="user",
                resource_type="group_mapping",
                resource_id=mapping.id,
                detail={
                    "external_group_id": external_group_id,
                    "role_id": str(role_id),
                },
            )
        
        return mapping

    async def get_user_roles_by_groups(
        self,
        *,
        provider_id: uuid.UUID,
        user_groups: list[str],
    ) -> list[uuid.UUID]:
        """Get role IDs for a user based on their groups.
        
        Args:
            provider_id: Identity provider ID
            user_groups: List of external group names/IDs
            
        Returns:
            List of role IDs
        """
        stmt = select(GroupMapping).where(
            GroupMapping.org_id == self.org_id,
            GroupMapping.identity_provider_id == provider_id,
            GroupMapping.enabled == True,
        )
        
        # Filter by user groups
        if user_groups:
            stmt = stmt.where(
                (GroupMapping.external_group_id.in_(user_groups)) |
                (GroupMapping.external_group_name.in_(user_groups))
            )
        
        stmt = stmt.order_by(GroupMapping.priority.desc())
        
        result = await self.session.execute(stmt)
        mappings = list(result.scalars().all())
        
        # Collect unique role IDs
        role_ids = {mapping.role_id for mapping in mappings}
        return list(role_ids)


__all__ = [
    "IdentityProviderService",
    "EnterpriseAuthenticationService",
    "SynchronizationService",
    "GroupMappingService",
]