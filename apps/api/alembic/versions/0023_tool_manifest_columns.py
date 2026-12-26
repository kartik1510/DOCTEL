"""Add tool_name + is_active to tool_manifests.

The MCP service layer (`tool_registry.py`) and the public schemas
(`ToolManifestCreate` / `ToolManifestResponse`) reference
``tool_name`` and ``is_active`` columns, but the SQLAlchemy model only
declared ``tool_id`` (a UUID FK). Every GET on /mcp/manifests and /mcp/
manifests/{tool_name} therefore raised an ``AttributeError`` and
surfaced as a 500. This migration adds the missing columns so the
service queries resolve cleanly.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = "0023_tool_manifest_columns"
down_revision: str = "0022_audit_fk_deferrable"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE tool_manifests ADD COLUMN IF NOT EXISTS tool_name VARCHAR(128) NOT NULL DEFAULT ''")
    op.execute("ALTER TABLE tool_manifests ADD COLUMN IF NOT EXISTS schema_version VARCHAR(32) NOT NULL DEFAULT '1.0.0'")
    op.execute("ALTER TABLE tool_manifests ADD COLUMN IF NOT EXISTS published_at TIMESTAMPTZ")
    op.execute("ALTER TABLE tool_manifests ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT TRUE")


def downgrade() -> None:
    op.drop_column("tool_manifests", "is_active")
    op.drop_column("tool_manifests", "published_at")
    op.drop_column("tool_manifests", "schema_version")
    op.drop_column("tool_manifests", "tool_name")
