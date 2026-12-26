"""Enterprise Identity & Access - SAML, OIDC, SCIM, JIT Provisioning.

Sprint 12. Creates:
- identity_providers (SAML/OIDC configuration)
- saml_configurations (SAML-specific settings)
- oidc_configurations (OIDC-specific settings)
- scim_endpoints (SCIM endpoint management)
- synchronized_users (track synced users)
- synchronized_groups (track synced groups)
- group_mappings (external groups to RBAC roles)
- synchronization_jobs (track sync operations)

Per Sprint 12 requirements for Enterprise Identity & Access.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0008_enterprise_identity"
down_revision: str | None = "0007_google_drive_mcp_connector"
branch_labels: str | None = None
depends_on: str | None = None

# Multi-tenant tables (have org_id + RLS).
_ENTERPRISE_IDENTITY_RLS_TABLES = (
    "identity_providers",
    "saml_configurations",
    "oidc_configurations",
    "scim_endpoints",
    "synchronized_users",
    "synchronized_groups",
    "group_mappings",
    "synchronization_jobs",
)


def upgrade() -> None:
    # ----------------------------------------------------------------------
    # Identity Providers (org-scoped)
    # ----------------------------------------------------------------------
    op.create_table(
        "identity_providers",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column("provider_type", sa.String(32), nullable=False),  # saml | oidc
        sa.Column("provider_name", sa.String(64), nullable=False),  # azure-ad | okta | google
        sa.Column("display_name", sa.String(255), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("sso_url", sa.String(2048), nullable=True),
        sa.Column("slo_url", sa.String(2048), nullable=True),
        sa.Column("certificate", sa.Text(), nullable=True),
        sa.Column("client_id", sa.String(512), nullable=True),
        sa.Column("client_secret_encrypted", sa.String(512), nullable=True),
        sa.Column("issuer", sa.String(512), nullable=True),
        sa.Column("discovery_url", sa.String(2048), nullable=True),
        sa.Column("scopes", postgresql.ARRAY(sa.String()), nullable=True),
        sa.Column("jwks_uri", sa.String(2048), nullable=True),
        sa.Column("metadata_url", sa.String(2048), nullable=True),
        sa.Column("attribute_mapping", postgresql.JSONB, nullable=True, server_default=sa.text("'{}'::jsonb")),
        sa.Column("jit_provisioning_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("sync_enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("sync_schedule", sa.String(64), nullable=True),  # cron expression
        sa.Column("mfa_required", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("org_id", "provider_name", name="identity_providers_org_provider_uniq"),
    )
    op.create_index("ix_identity_providers_type", "identity_providers", ["provider_type"])
    op.create_index("ix_identity_providers_enabled", "identity_providers", ["enabled"])

    # ----------------------------------------------------------------------
    # SAML Configurations (org-scoped)
    # ----------------------------------------------------------------------
    op.create_table(
        "saml_configurations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column("identity_provider_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("sp_entity_id", sa.String(512), nullable=False),
        sa.Column("sp_acs_url", sa.String(2048), nullable=False),
        sa.Column("sp_slo_url", sa.String(2048), nullable=True),
        sa.Column("idp_entity_id", sa.String(512), nullable=True),
        sa.Column("idp_sso_url", sa.String(2048), nullable=True),
        sa.Column("idp_slo_url", sa.String(2048), nullable=True),
        sa.Column("idp_x509_cert", sa.Text(), nullable=True),
        sa.Column("name_id_format", sa.String(128), nullable=True, server_default=sa.text("'urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress'")),
        sa.Column("want_assertions_signed", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("want_assertions_encrypted", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("want_response_signed", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("sign_metadata", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("sign_assertion", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("signature_algorithm", sa.String(64), nullable=True, server_default=sa.text("'RSA-SHA256'")),
        sa.Column("digest_algorithm", sa.String(64), nullable=True, server_default=sa.text("'SHA256'")),
        sa.Column("encryption_algorithm", sa.String(64), nullable=True),
        sa.Column("key_transport_algorithm", sa.String(64), nullable=True),
        sa.Column("allowed_clock_skew_seconds", sa.Integer(), nullable=False, server_default=sa.text("60")),
        sa.Column("allowed_audiences", postgresql.ARRAY(sa.String()), nullable=True),
        sa.Column("sp_private_key", sa.Text(), nullable=True),
        sa.Column("sp_certificate", sa.Text(), nullable=True),
        sa.Column("attribute_mapping", postgresql.JSONB, nullable=True, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["identity_provider_id"], ["identity_providers.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("identity_provider_id", name="saml_configurations_idp_uniq"),
    )
    # NB: org_id has ``index=True`` above, which auto-creates
    # ``ix_saml_configurations_org_id``; no separate create_index needed.

    # ----------------------------------------------------------------------
    # OIDC Configurations (org-scoped)
    # ----------------------------------------------------------------------
    op.create_table(
        "oidc_configurations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column("identity_provider_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("client_id", sa.String(512), nullable=False),
        sa.Column("client_secret_encrypted", sa.String(512), nullable=True),
        sa.Column("issuer", sa.String(512), nullable=False),
        sa.Column("authorization_endpoint", sa.String(2048), nullable=True),
        sa.Column("token_endpoint", sa.String(2048), nullable=True),
        sa.Column("userinfo_endpoint", sa.String(2048), nullable=True),
        sa.Column("jwks_uri", sa.String(2048), nullable=True),
        sa.Column("end_session_endpoint", sa.String(2048), nullable=True),
        sa.Column("scopes", postgresql.ARRAY(sa.String()), nullable=False),
        sa.Column("response_type", sa.String(64), nullable=False, server_default=sa.text("'code'")),
        sa.Column("response_mode", sa.String(64), nullable=True),
        sa.Column("grant_type", sa.String(64), nullable=False, server_default=sa.text("'authorization_code'")),
        sa.Column("token_endpoint_auth_method", sa.String(64), nullable=False, server_default=sa.text("'client_secret_post'")),
        sa.Column("pkce_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("nonce_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("code_challenge_method", sa.String(64), nullable=True, server_default=sa.text("'S256'")),
        sa.Column("id_token_signed_response_alg", sa.String(64), nullable=False, server_default=sa.text("'RS256'")),
        sa.Column("id_token_encrypted_response_alg", sa.String(64), nullable=True),
        sa.Column("id_token_encrypted_response_enc", sa.String(64), nullable=True),
        sa.Column("userinfo_signed_response_alg", sa.String(64), nullable=True),
        sa.Column("userinfo_encrypted_response_alg", sa.String(64), nullable=True),
        sa.Column("userinfo_encrypted_response_enc", sa.String(64), nullable=True),
        sa.Column("request_object_signing_alg", sa.String(64), nullable=True),
        sa.Column("claim_mapping", postgresql.JSONB, nullable=True, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["identity_provider_id"], ["identity_providers.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("identity_provider_id", name="oidc_configurations_idp_uniq"),
    )
    # NB: org_id has ``index=True`` above, which auto-creates
    # ``ix_oidc_configurations_org_id``; no separate create_index needed.

    # ----------------------------------------------------------------------
    # SCIM Endpoints (org-scoped)
    # ----------------------------------------------------------------------
    op.create_table(
        "scim_endpoints",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column("identity_provider_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("endpoint_type", sa.String(32), nullable=False),  # users | groups
        sa.Column("base_url", sa.String(2048), nullable=False),
        sa.Column("auth_type", sa.String(32), nullable=False, server_default=sa.text("'bearer'")),  # bearer | basic
        sa.Column("auth_token_encrypted", sa.String(512), nullable=True),
        sa.Column("auth_username", sa.String(255), nullable=True),
        sa.Column("auth_password_encrypted", sa.String(512), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("sync_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("sync_schedule", sa.String(64), nullable=True),
        sa.Column("last_sync_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sync_status", sa.String(32), nullable=True),  # success | error | in_progress
        sa.Column("sync_error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["identity_provider_id"], ["identity_providers.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("identity_provider_id", "endpoint_type", name="scim_endpoints_idp_type_uniq"),
    )
    op.create_index("ix_scim_endpoints_enabled", "scim_endpoints", ["enabled"])

    # ----------------------------------------------------------------------
    # Synchronized Users (org-scoped)
    # ----------------------------------------------------------------------
    op.create_table(
        "synchronized_users",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column("identity_provider_id", postgresql.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=True, index=True),
        sa.Column("external_id", sa.String(512), nullable=False),
        sa.Column("external_username", sa.String(255), nullable=True),
        sa.Column("external_email", sa.String(320), nullable=True),
        sa.Column("display_name", sa.String(255), nullable=True),
        sa.Column("first_name", sa.String(255), nullable=True),
        sa.Column("last_name", sa.String(255), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("attributes", postgresql.JSONB, nullable=True, server_default=sa.text("'{}'::jsonb")),
        sa.Column("groups", postgresql.ARRAY(sa.String()), nullable=True),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sync_status", sa.String(32), nullable=True),  # synced | error | deleted
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["identity_provider_id"], ["identity_providers.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
        sa.UniqueConstraint("identity_provider_id", "external_id", name="synced_users_idp_external_uniq"),
    )
    op.create_index("ix_synced_users_active", "synchronized_users", ["active"])
    op.create_index("ix_synced_users_external_email", "synchronized_users", ["external_email"])

    # ----------------------------------------------------------------------
    # Synchronized Groups (org-scoped)
    # ----------------------------------------------------------------------
    op.create_table(
        "synchronized_groups",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column("identity_provider_id", postgresql.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column("external_id", sa.String(512), nullable=False),
        sa.Column("external_name", sa.String(255), nullable=False),
        sa.Column("external_display_name", sa.String(255), nullable=True),
        sa.Column("external_description", sa.Text(), nullable=True),
        sa.Column("member_count", sa.Integer(), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("attributes", postgresql.JSONB, nullable=True, server_default=sa.text("'{}'::jsonb")),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sync_status", sa.String(32), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["identity_provider_id"], ["identity_providers.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("identity_provider_id", "external_id", name="synced_groups_idp_external_uniq"),
    )
    op.create_index("ix_synced_groups_active", "synchronized_groups", ["active"])

    # ----------------------------------------------------------------------
    # Group Mappings (org-scoped)
    # ----------------------------------------------------------------------
    op.create_table(
        "group_mappings",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column("identity_provider_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("external_group_id", sa.String(512), nullable=False),
        sa.Column("external_group_name", sa.String(255), nullable=False),
        sa.Column("role_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("mapping_type", sa.String(32), nullable=False, server_default=sa.text("'direct'")),  # direct | attribute | rule
        sa.Column("mapping_rule", postgresql.JSONB, nullable=True, server_default=sa.text("'{}'::jsonb")),
        sa.Column("priority", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["identity_provider_id"], ["identity_providers.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["role_id"], ["roles.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("identity_provider_id", "external_group_id", name="group_mappings_idp_group_uniq"),
    )
    op.create_index("ix_group_mappings_enabled", "group_mappings", ["enabled"])
    op.create_index("ix_group_mappings_priority", "group_mappings", ["priority"])

    # ----------------------------------------------------------------------
    # Synchronization Jobs (org-scoped)
    # ----------------------------------------------------------------------
    op.create_table(
        "synchronization_jobs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column("identity_provider_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("sync_type", sa.String(32), nullable=False),  # users | groups | full | delta
        sa.Column("status", sa.String(32), nullable=False),  # pending | running | completed | failed
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("total_records", sa.Integer(), nullable=True),
        sa.Column("processed_records", sa.Integer(), nullable=True),
        sa.Column("failed_records", sa.Integer(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("error_details", postgresql.JSONB, nullable=True, server_default=sa.text("'{}'::jsonb")),
        sa.Column("delta_token", sa.String(512), nullable=True),  # For incremental sync
        sa.Column("next_delta_token", sa.String(512), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["identity_provider_id"], ["identity_providers.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_sync_jobs_status", "synchronization_jobs", ["status"])
    op.create_index("ix_sync_jobs_started_at", "synchronization_jobs", ["started_at"])

    # ----------------------------------------------------------------------
    # Apply RLS Policies for Multi-tenant Tables
    # ----------------------------------------------------------------------
    for table in _ENTERPRISE_IDENTITY_RLS_TABLES:
        # Enable RLS on all multi-tenant tables
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
        
        # Create policy for tenant isolation
        op.execute(f"""
            CREATE POLICY {table}_tenant_isolation ON {table}
            USING (org_id = current_setting('app.tenant_id', true)::uuid)
            WITH CHECK (org_id = current_setting('app.tenant_id', true)::uuid);
        """)

        # Create policy for superuser/admin bypass
        op.execute(f"""
            CREATE POLICY {table}_admin_bypass ON {table}
            USING (current_setting('app.is_superuser', true) = 'true'
                   OR current_setting('app.is_tenant_admin', true) = 'true');
        """)

    # ----------------------------------------------------------------------
    # Create Indexes for Performance
    # ----------------------------------------------------------------------
    op.create_index("ix_identity_providers_org_enabled", "identity_providers", ["org_id", "enabled"])
    op.create_index("ix_synced_users_idp_active", "synchronized_users", ["identity_provider_id", "active"])
    op.create_index("ix_synced_groups_idp_active", "synchronized_groups", ["identity_provider_id", "active"])
    op.create_index("ix_sync_jobs_idp_status", "synchronization_jobs", ["identity_provider_id", "status"])

def downgrade() -> None:
    # ----------------------------------------------------------------------
    # Drop RLS Policies
    # ----------------------------------------------------------------------
    for table in _ENTERPRISE_IDENTITY_RLS_TABLES:
        op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation ON {table};")
        op.execute(f"DROP POLICY IF EXISTS {table}_admin_bypass ON {table};")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")

    # ----------------------------------------------------------------------
    # Drop Indexes
    # ----------------------------------------------------------------------
    op.drop_index("ix_sync_jobs_idp_status", table_name="synchronization_jobs")
    op.drop_index("ix_synced_groups_idp_active", table_name="synchronized_groups")
    op.drop_index("ix_synced_users_idp_active", table_name="synchronized_users")
    op.drop_index("ix_identity_providers_org_enabled", table_name="identity_providers")
    op.drop_index("ix_group_mappings_priority", table_name="group_mappings")
    op.drop_index("ix_group_mappings_enabled", table_name="group_mappings")
    op.drop_index("ix_synced_groups_active", table_name="synchronized_groups")
    op.drop_index("ix_synced_users_active", table_name="synchronized_users")
    op.drop_index("ix_synced_users_external_email", table_name="synchronized_users")
    op.drop_index("ix_sync_jobs_started_at", table_name="synchronization_jobs")
    op.drop_index("ix_sync_jobs_status", table_name="synchronization_jobs")
    op.drop_index("ix_scim_endpoints_enabled", table_name="scim_endpoints")
    op.drop_index("ix_oidc_configurations_org_id", table_name="oidc_configurations")
    op.drop_index("ix_saml_configurations_org_id", table_name="saml_configurations")
    op.drop_index("ix_identity_providers_enabled", table_name="identity_providers")
    op.drop_index("ix_identity_providers_type", table_name="identity_providers")

    # ----------------------------------------------------------------------
    # Drop Tables (in reverse order due to foreign key dependencies)
    # ----------------------------------------------------------------------
    op.drop_table("synchronization_jobs")
    op.drop_table("group_mappings")
    op.drop_table("synchronized_groups")
    op.drop_table("synchronized_users")
    op.drop_table("scim_endpoints")
    op.drop_table("oidc_configurations")
    op.drop_table("saml_configurations")
    op.drop_table("identity_providers")