"""Enterprise Identity models — Identity providers, SAML, OIDC, SCIM, synchronization.

Per Sprint 12 requirements for Enterprise Identity & Access.
Supports SAML 2.0, OpenID Connect, SCIM 2.0, JIT provisioning, and group sync.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from docintel_api.kernel.db.base import (
    Base,
    OrgScopedMixin,
    SoftDeleteMixin,
    TimestampMixin,
    UUIDv7PrimaryKeyMixin,
)


class IdentityProvider(Base, UUIDv7PrimaryKeyMixin, TimestampMixin, SoftDeleteMixin):
    """Enterprise identity provider configuration.

    Supports SAML 2.0 and OIDC providers including Azure AD, Okta, Google Workspace.
    """

    __tablename__ = "identity_providers"

    org_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    provider_type: Mapped[str] = mapped_column(
        String(32), nullable=False
    )  # saml | oidc
    provider_name: Mapped[str] = mapped_column(
        String(64), nullable=False
    )  # azure-ad | okta | google
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    enabled: Mapped[bool] = mapped_column(
        nullable=False, default=True, server_default=text("true")
    )
    is_default: Mapped[bool] = mapped_column(
        nullable=False, default=False, server_default=text("false")
    )

    # SAML fields
    sso_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    slo_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    certificate: Mapped[str | None] = mapped_column(String, nullable=True)

    # OIDC fields
    client_id: Mapped[str | None] = mapped_column(String(512), nullable=True)
    client_secret_encrypted: Mapped[str | None] = mapped_column(String(512), nullable=True)
    issuer: Mapped[str | None] = mapped_column(String(512), nullable=True)
    discovery_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    scopes: Mapped[list[str] | None] = mapped_column(ARRAY(String), nullable=True)
    jwks_uri: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    metadata_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)

    # Advanced features
    attribute_mapping: Mapped[dict] = mapped_column(
        JSONB, nullable=True, default=text("'{}'::jsonb"), server_default=text("'{}'::jsonb")
    )
    jit_provisioning_enabled: Mapped[bool] = mapped_column(
        nullable=False, default=True, server_default=text("true")
    )
    sync_enabled: Mapped[bool] = mapped_column(
        nullable=False, default=False, server_default=text("false")
    )
    sync_schedule: Mapped[str | None] = mapped_column(String(64), nullable=True)  # cron expression
    mfa_required: Mapped[bool] = mapped_column(
        nullable=False, default=False, server_default=text("false")
    )

    __table_args__ = (
        UniqueConstraint("org_id", "provider_name", name="identity_providers_org_provider_uniq"),
        Index("ix_identity_providers_type", "provider_type"),
        Index("ix_identity_providers_enabled", "enabled"),
        Index("ix_identity_providers_org_enabled", "org_id", "enabled"),
    )


class SAMLConfiguration(Base, UUIDv7PrimaryKeyMixin, TimestampMixin, SoftDeleteMixin):
    """SAML 2.0 specific configuration."""

    __tablename__ = "saml_configurations"

    org_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    identity_provider_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("identity_providers.id", ondelete="CASCADE"),
        nullable=False,
    )

    # Service Provider (SP) settings
    sp_entity_id: Mapped[str] = mapped_column(String(512), nullable=False)
    sp_acs_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    sp_slo_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)

    # Identity Provider (IdP) settings
    idp_entity_id: Mapped[str | None] = mapped_column(String(512), nullable=True)
    idp_sso_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    idp_slo_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    idp_x509_cert: Mapped[str | None] = mapped_column(String, nullable=True)

    # Name ID configuration
    name_id_format: Mapped[str | None] = mapped_column(
        String(128), nullable=True, server_default=text("'urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress'")
    )

    # Security settings
    want_assertions_signed: Mapped[bool] = mapped_column(
        nullable=False, default=True, server_default=text("true")
    )
    want_assertions_encrypted: Mapped[bool] = mapped_column(
        nullable=False, default=False, server_default=text("false")
    )
    want_response_signed: Mapped[bool] = mapped_column(
        nullable=False, default=True, server_default=text("true")
    )
    sign_metadata: Mapped[bool] = mapped_column(
        nullable=False, default=False, server_default=text("false")
    )
    sign_assertion: Mapped[bool] = mapped_column(
        nullable=False, default=True, server_default=text("true")
    )

    # Cryptographic algorithms
    signature_algorithm: Mapped[str | None] = mapped_column(
        String(64), nullable=True, server_default=text("'RSA-SHA256'")
    )
    digest_algorithm: Mapped[str | None] = mapped_column(
        String(64), nullable=True, server_default=text("'SHA256'")
    )
    encryption_algorithm: Mapped[str | None] = mapped_column(String(64), nullable=True)
    key_transport_algorithm: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # Validation settings
    allowed_clock_skew_seconds: Mapped[int] = mapped_column(
        nullable=False, default=60, server_default=text("60")
    )
    allowed_audiences: Mapped[list[str] | None] = mapped_column(ARRAY(String), nullable=True)

    # SP keys for signing/encryption
    sp_private_key: Mapped[str | None] = mapped_column(String, nullable=True)
    sp_certificate: Mapped[str | None] = mapped_column(String, nullable=True)

    # Attribute mapping
    attribute_mapping: Mapped[dict] = mapped_column(
        JSONB, nullable=True, default=text("'{}'::jsonb"), server_default=text("'{}'::jsonb")
    )

    __table_args__ = (
        UniqueConstraint("identity_provider_id", name="saml_configurations_idp_uniq"),
        Index("ix_saml_configurations_org_id", "org_id"),
    )


class OIDCConfiguration(Base, UUIDv7PrimaryKeyMixin, TimestampMixin, SoftDeleteMixin):
    """OpenID Connect specific configuration."""

    __tablename__ = "oidc_configurations"

    org_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    identity_provider_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("identity_providers.id", ondelete="CASCADE"),
        nullable=False,
    )

    # Client credentials
    client_id: Mapped[str] = mapped_column(String(512), nullable=False)
    client_secret_encrypted: Mapped[str | None] = mapped_column(String(512), nullable=True)

    # Provider endpoints
    issuer: Mapped[str] = mapped_column(String(512), nullable=False)
    authorization_endpoint: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    token_endpoint: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    userinfo_endpoint: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    jwks_uri: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    end_session_endpoint: Mapped[str | None] = mapped_column(String(2048), nullable=True)

    # OIDC scopes
    scopes: Mapped[list[str]] = mapped_column(ARRAY(String), nullable=False)

    # Flow configuration
    response_type: Mapped[str] = mapped_column(
        String(64), nullable=False, default="code", server_default=text("'code'")
    )
    response_mode: Mapped[str | None] = mapped_column(String(64), nullable=True)
    grant_type: Mapped[str] = mapped_column(
        String(64), nullable=False, default="authorization_code", server_default=text("'authorization_code'")
    )

    # Token endpoint auth
    token_endpoint_auth_method: Mapped[str] = mapped_column(
        String(64), nullable=False, default="client_secret_post", server_default=text("'client_secret_post'")
    )

    # PKCE
    pkce_enabled: Mapped[bool] = mapped_column(
        nullable=False, default=True, server_default=text("true")
    )
    nonce_enabled: Mapped[bool] = mapped_column(
        nullable=False, default=True, server_default=text("true")
    )
    code_challenge_method: Mapped[str | None] = mapped_column(
        String(64), nullable=True, server_default=text("'S256'")
    )

    # ID token validation
    id_token_signed_response_alg: Mapped[str] = mapped_column(
        String(64), nullable=False, default="RS256", server_default=text("'RS256'")
    )
    id_token_encrypted_response_alg: Mapped[str | None] = mapped_column(String(64), nullable=True)
    id_token_encrypted_response_enc: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # UserInfo endpoint
    userinfo_signed_response_alg: Mapped[str | None] = mapped_column(String(64), nullable=True)
    userinfo_encrypted_response_alg: Mapped[str | None] = mapped_column(String(64), nullable=True)
    userinfo_encrypted_response_enc: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # Request object signing
    request_object_signing_alg: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # Claim mapping
    claim_mapping: Mapped[dict] = mapped_column(
        JSONB, nullable=True, default=text("'{}'::jsonb"), server_default=text("'{}'::jsonb")
    )

    __table_args__ = (
        UniqueConstraint("identity_provider_id", name="oidc_configurations_idp_uniq"),
        Index("ix_oidc_configurations_org_id", "org_id"),
    )


class SCIMEndpoint(Base, UUIDv7PrimaryKeyMixin, TimestampMixin, SoftDeleteMixin):
    """SCIM 2.0 endpoint configuration for user/group synchronization."""

    __tablename__ = "scim_endpoints"

    org_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    identity_provider_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("identity_providers.id", ondelete="CASCADE"),
        nullable=False,
    )
    endpoint_type: Mapped[str] = mapped_column(
        String(32), nullable=False
    )  # users | groups
    base_url: Mapped[str] = mapped_column(String(2048), nullable=False)

    # Authentication
    auth_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="bearer", server_default=text("'bearer'")
    )  # bearer | basic
    auth_token_encrypted: Mapped[str | None] = mapped_column(String(512), nullable=True)
    auth_username: Mapped[str | None] = mapped_column(String(255), nullable=True)
    auth_password_encrypted: Mapped[str | None] = mapped_column(String(512), nullable=True)

    # Synchronization settings
    enabled: Mapped[bool] = mapped_column(
        nullable=False, default=True, server_default=text("true")
    )
    sync_enabled: Mapped[bool] = mapped_column(
        nullable=False, default=True, server_default=text("true")
    )
    sync_schedule: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sync_status: Mapped[str | None] = mapped_column(
        String(32), nullable=True
    )  # success | error | in_progress
    sync_error_message: Mapped[str | None] = mapped_column(String, nullable=True)

    __table_args__ = (
        UniqueConstraint("identity_provider_id", "endpoint_type", name="scim_endpoints_idp_type_uniq"),
        Index("ix_scim_endpoints_enabled", "enabled"),
    )


class SynchronizedUser(Base, UUIDv7PrimaryKeyMixin, TimestampMixin, SoftDeleteMixin):
    """Synchronized user from external identity provider."""

    __tablename__ = "synchronized_users"

    org_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    identity_provider_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("identity_providers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    external_id: Mapped[str] = mapped_column(String(512), nullable=False)
    external_username: Mapped[str | None] = mapped_column(String(255), nullable=True)
    external_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    display_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    first_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    last_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    active: Mapped[bool] = mapped_column(
        nullable=False, default=True, server_default=text("true")
    )
    attributes: Mapped[dict] = mapped_column(
        JSONB, nullable=True, default=text("'{}'::jsonb"), server_default=text("'{}'::jsonb")
    )
    groups: Mapped[list[str] | None] = mapped_column(ARRAY(String), nullable=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sync_status: Mapped[str | None] = mapped_column(
        String(32), nullable=True
    )  # synced | error | deleted

    __table_args__ = (
        UniqueConstraint("identity_provider_id", "external_id", name="synced_users_idp_external_uniq"),
        Index("ix_synced_users_active", "active"),
        Index("ix_synced_users_external_email", "external_email"),
        Index("ix_synced_users_idp_active", "identity_provider_id", "active"),
    )


class SynchronizedGroup(Base, UUIDv7PrimaryKeyMixin, TimestampMixin, SoftDeleteMixin):
    """Synchronized group from external identity provider."""

    __tablename__ = "synchronized_groups"

    org_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    identity_provider_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("identity_providers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    external_id: Mapped[str] = mapped_column(String(512), nullable=False)
    external_name: Mapped[str] = mapped_column(String(255), nullable=False)
    external_display_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    external_description: Mapped[str | None] = mapped_column(String, nullable=True)
    member_count: Mapped[int | None] = mapped_column(nullable=True)
    active: Mapped[bool] = mapped_column(
        nullable=False, default=True, server_default=text("true")
    )
    attributes: Mapped[dict] = mapped_column(
        JSONB, nullable=True, default=text("'{}'::jsonb"), server_default=text("'{}'::jsonb")
    )
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sync_status: Mapped[str | None] = mapped_column(String(32), nullable=True)

    __table_args__ = (
        UniqueConstraint("identity_provider_id", "external_id", name="synced_groups_idp_external_uniq"),
        Index("ix_synced_groups_active", "active"),
        Index("ix_synced_groups_idp_active", "identity_provider_id", "active"),
    )


class GroupMapping(Base, UUIDv7PrimaryKeyMixin, TimestampMixin, SoftDeleteMixin):
    """Mapping from external groups to internal RBAC roles."""

    __tablename__ = "group_mappings"

    org_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    identity_provider_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("identity_providers.id", ondelete="CASCADE"),
        nullable=False,
    )
    external_group_id: Mapped[str] = mapped_column(String(512), nullable=False)
    external_group_name: Mapped[str] = mapped_column(String(255), nullable=False)
    role_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("roles.id", ondelete="CASCADE"),
        nullable=False,
    )
    mapping_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="direct", server_default=text("'direct'")
    )  # direct | attribute | rule
    mapping_rule: Mapped[dict] = mapped_column(
        JSONB, nullable=True, default=text("'{}'::jsonb"), server_default=text("'{}'::jsonb")
    )
    priority: Mapped[int] = mapped_column(
        nullable=False, default=0, server_default=text("0")
    )
    enabled: Mapped[bool] = mapped_column(
        nullable=False, default=True, server_default=text("true")
    )

    __table_args__ = (
        UniqueConstraint("identity_provider_id", "external_group_id", name="group_mappings_idp_group_uniq"),
        Index("ix_group_mappings_enabled", "enabled"),
        Index("ix_group_mappings_priority", "priority"),
    )


class SynchronizationJob(Base, UUIDv7PrimaryKeyMixin, TimestampMixin):
    """Track synchronization jobs for monitoring and debugging."""

    __tablename__ = "synchronization_jobs"

    org_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    identity_provider_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("identity_providers.id", ondelete="CASCADE"),
        nullable=False,
    )
    sync_type: Mapped[str] = mapped_column(
        String(32), nullable=False
    )  # users | groups | full | delta
    status: Mapped[str] = mapped_column(
        String(32), nullable=False
    )  # pending | running | completed | failed
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    total_records: Mapped[int | None] = mapped_column(nullable=True)
    processed_records: Mapped[int | None] = mapped_column(nullable=True)
    failed_records: Mapped[int | None] = mapped_column(nullable=True)
    error_message: Mapped[str | None] = mapped_column(String, nullable=True)
    error_details: Mapped[dict] = mapped_column(
        JSONB, nullable=True, default=text("'{}'::jsonb"), server_default=text("'{}'::jsonb")
    )
    delta_token: Mapped[str | None] = mapped_column(String(512), nullable=True)  # For incremental sync
    next_delta_token: Mapped[str | None] = mapped_column(String(512), nullable=True)

    __table_args__ = (
        Index("ix_sync_jobs_status", "status"),
        Index("ix_sync_jobs_started_at", "started_at"),
        Index("ix_sync_jobs_idp_status", "identity_provider_id", "status"),
    )