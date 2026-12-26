"""Add missing search index metadata column.

The ORM and indexing lifecycle use ``search_indexes.index_metadata``, but the
column was never added by the knowledge migration.  This prevented every
newly uploaded document from completing indexing.
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0018_search_index_metadata"
down_revision: Union[str, None] = "0017_drive_rls_unique"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE search_indexes "
        "ADD COLUMN IF NOT EXISTS index_metadata JSONB "
        "NOT NULL DEFAULT '{}'::jsonb"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE search_indexes DROP COLUMN IF EXISTS index_metadata")
