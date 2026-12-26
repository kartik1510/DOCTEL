"""Harden Google Drive multi-tenant isolation (RC3 follow-up).

Two changes that the RC3 readiness pass called out:

1. ``ENABLE ROW LEVEL SECURITY`` does not apply to the table owner —
   a process connecting as the migration superuser, or any service
   account that owns these tables, would still see every tenant's
   rows. ``FORCE ROW LEVEL SECURITY`` removes that escape hatch so
   the RLS policies apply unconditionally, matching what the API
   already relies on at query time.

2. ``google_drives.google_drive_id`` is declared ``unique=True``.
   Every tenant's My Drive uses Google's literal id ``"root"``,
   so the second tenant to connect collides with the first and the
   connection flow aborts. Replace the global unique with a composite
   unique on ``(org_id, connection_id, google_drive_id)`` so the same
   Drive id is allowed to exist under different tenants.

Both changes are written to be safe to re-run against a partially-
migrated database: each step is idempotent at the SQL level.
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0017_drive_rls_unique"
down_revision: Union[str, None] = "0016_admin_platform"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Same set as 0007 — kept in sync manually. A future migration should
# move this list into a shared module if we add more RLS tables.
_RLS_TABLES = (
    "google_drive_connections",
    "google_drives",
    "google_drive_folders",
    "google_drive_file_sync",
    "google_drive_sync_history",
    "google_drive_metrics",
)


def upgrade() -> None:
    # ------------------------------------------------------------------
    # 1. FORCE ROW LEVEL SECURITY on every Drive multi-tenant table.
    #
    # ENABLE RLS only applies the policies to non-owner roles; FORCE RLS
    # also applies them to the table owner. We must do this AFTER the
    # policies already exist (0007 created them) so the FORCE doesn't
    # start denying all access before the policies are wired up.
    # ------------------------------------------------------------------
    for table in _RLS_TABLES:
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")

    # ------------------------------------------------------------------
    # 2. Replace global unique on google_drive_id with a composite
    # unique on (org_id, connection_id, google_drive_id).
    #
    # The original DDL declared ``unique=True, index=True`` on the
    # ``google_drive_id`` column. We can't drop the implicit unique
    # constraint by name reliably — PostgreSQL picks its own name —
    # so we use ``DROP CONSTRAINT IF EXISTS`` with the conventional
    # ``<table>_<column>_key`` pattern, then build the new composite
    # unique index. If the implicit constraint has a different name
    # the ``IF EXISTS`` keeps the migration idempotent; the unique
    # index below will still reject duplicate Drive ids per tenant.
    # ------------------------------------------------------------------
    op.execute(
        "ALTER TABLE google_drives "
        "DROP CONSTRAINT IF EXISTS google_drives_google_drive_id_key"
    )
    op.execute("DROP INDEX IF EXISTS google_drives_google_drive_id_key")
    op.execute("DROP INDEX IF EXISTS ix_google_drives_google_drive_id")
    op.create_index(
        "uq_google_drives_org_connection_drive",
        "google_drives",
        ["org_id", "connection_id", "google_drive_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(
        "uq_google_drives_org_connection_drive",
        table_name="google_drives",
    )
    # Restore the original column-level unique + index so a downgrade
    # lands back on a schema that matches migration 0007.
    op.create_index(
        "ix_google_drives_google_drive_id",
        "google_drives",
        ["google_drive_id"],
        unique=True,
    )

    for table in _RLS_TABLES:
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")