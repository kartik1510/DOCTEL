"""Repair document.workspace tenant integrity + enforce it at the DB layer.

**Why this migration exists**

A dev-DB report (2026-07-28) flagged 54 documents whose `workspace_id`
referenced a workspace owned by a different organization, plus 9
documents with `workspace_id IS NULL`. Tracing the source:

* No Alembic migration, API seed script, or pytest fixture inserts
  Document rows; the seed script is an explicit no-op.
* The persistent bind-backed Postgres volume at
  ``$DOCINTEL_DATA_ROOT/postgres`` retains history across rebuilds.
* The web client caches the active workspace UUID in
  ``localStorage`` and falls back to a stored value during early QA
  sessions. Older QA sessions therefore uploaded under org X while
  submitting org Y's ``Default`` workspace UUID — the API accepted
  the value because the FK only validated existence, not org ownership.

This migration does four things:

1. **Backfills NULL ``workspace_id`` and cross-org ``workspace_id``
   rows** by reassigning each bad row to its document's org `Default`
   workspace (creating one if missing).
2. **Adds ``NOT NULL`` on ``documents.workspace_id``** so the column
   can never go back to NULL after this fix.
3. **Tightens the FK from ``SET NULL`` to ``RESTRICT``** on
   ``documents.workspace_id``, so deleting a workspace is now blocked
   while documents still reference it (preserves the invariant that
   every Document points to a real Workspace in the same org).
4. **Installs a BEFORE INSERT/UPDATE trigger**
   ``trg_documents_workspace_integrity`` that rejects any future
   ``INSERT`` or ``UPDATE OF workspace_id, org_id`` whose
   ``workspace_id`` does not point at a workspace owned by the
   document's ``org_id``. The trigger is the storage-layer backstop
   for the application-layer check in
   ``DocumentService._assert_workspace_in_org``.

The migration is **idempotent**: it is safe to re-run, and the
trigger is created with ``OR REPLACE``. The DOWN migration removes
the trigger, restores ``SET NULL`` + ``NULL``-allowed, and does not
attempt to re-create the historical bad rows (those remain after the
upgrade so an operator can inspect them in audit if needed; the
DOWN migration simply removes the new safety net).

Per sprint 12 / sprint 13 tenant-integrity hardening, see
``docs/tenant-integrity-2026-07-28/integrity-report.md``.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = "0020_doc_workspace_integrity"
down_revision: Union[str, None] = "0019_embedding_dim_1024"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Trigger function source. Lives in the migration so we don't depend
# on a kernel module being importable when Alembic runs.
_TRIGGER_FN_DDL = """
CREATE OR REPLACE FUNCTION documents_workspace_integrity_check()
RETURNS TRIGGER AS $$
DECLARE
    v_workspace_org_id uuid;
BEGIN
    -- The trigger fires on INSERT and UPDATE OF workspace_id, org_id.
    -- We deliberately do NOT reject workspace NULL here because that is
    -- still allowed for the brief window during the backfill below;
    -- the subsequent ALTER COLUMN ... SET NOT NULL closes that window.
    IF NEW.workspace_id IS NULL THEN
        RETURN NEW;
    END IF;

    SELECT org_id INTO v_workspace_org_id
    FROM workspaces
    WHERE id = NEW.workspace_id
      AND deleted_at IS NULL;

    IF v_workspace_org_id IS NULL THEN
        RAISE EXCEPTION
            'documents_workspace_integrity: workspace % does not exist',
            NEW.workspace_id
            USING ERRCODE = 'foreign_key_violation';
    END IF;

    IF v_workspace_org_id <> NEW.org_id THEN
        RAISE EXCEPTION
            'documents_workspace_integrity: workspace % belongs to org %, document belongs to org %',
            NEW.workspace_id, v_workspace_org_id, NEW.org_id
            USING ERRCODE = 'foreign_key_violation';
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""


def upgrade() -> None:
    # ------------------------------------------------------------------
    # 1. Backfill: ensure each affected org has a Default workspace, and
    #    reassign every bad document row to that workspace.
    # ------------------------------------------------------------------

    # 1a. For every org that has any document with NULL workspace_id OR a
    #     cross-org workspace reference, ensure a `Default` workspace
    #     exists. We use the SQL form so the migration is self-contained.
    op.execute(
        """
        INSERT INTO workspaces (
            id, org_id, name, slug, settings,
            created_at, updated_at
        )
        SELECT
            gen_random_uuid(),
            o.id,
            'Default',
            'default',
            '{}'::jsonb,
            now(),
            now()
        FROM organizations o
        WHERE o.deleted_at IS NULL
          AND NOT EXISTS (
              SELECT 1 FROM workspaces w
              WHERE w.org_id = o.id
                AND w.slug = 'default'
                AND w.deleted_at IS NULL
          )
          AND (
              EXISTS (
                  SELECT 1 FROM documents d
                  WHERE d.org_id = o.id
                    AND (
                        d.workspace_id IS NULL
                        OR NOT EXISTS (
                            SELECT 1 FROM workspaces w2
                            WHERE w2.id = d.workspace_id
                              AND w2.org_id = d.org_id
                        )
                    )
              )
              OR NOT EXISTS (
                  SELECT 1 FROM workspaces w
                  WHERE w.org_id = o.id
                    AND w.deleted_at IS NULL
              )
          )
        ON CONFLICT DO NOTHING;
        """
    )

    # 1b. Reassign all NULL workspace_id and cross-org workspace_id rows
    #     to the org's Default workspace.
    op.execute(
        """
        UPDATE documents d
        SET workspace_id = w.id,
            updated_at = now()
        FROM workspaces w
        WHERE w.org_id = d.org_id
          AND w.slug = 'default'
          AND w.deleted_at IS NULL
          AND (
              d.workspace_id IS NULL
              OR NOT EXISTS (
                  SELECT 1 FROM workspaces w2
                  WHERE w2.id = d.workspace_id
                    AND w2.org_id = d.org_id
                    AND w2.deleted_at IS NULL
              )
          );
        """
    )

    # 1c. Defensive cleanup: if a row still has a NULL workspace_id at
    #     this point (e.g. an org with no Default workspace AND no
    #     documents needing one — should be impossible given 1b's WHERE),
    #     fail loudly rather than silently leaving the bad row.
    #
    #     We use a CTE so the check runs in a single SQL statement (no
    #     Python-side bound connection needed for offline-mode review).
    op.execute(
        """
        DO $$
        DECLARE
            remaining_null   bigint;
            remaining_cross  bigint;
        BEGIN
            SELECT COUNT(*) INTO remaining_null
            FROM documents
            WHERE workspace_id IS NULL;

            IF remaining_null > 0 THEN
                RAISE EXCEPTION
                    '0020 backfill left % documents with NULL workspace_id', remaining_null;
            END IF;

            SELECT COUNT(*) INTO remaining_cross
            FROM documents d
            JOIN workspaces w ON w.id = d.workspace_id
            WHERE w.org_id <> d.org_id;

            IF remaining_cross > 0 THEN
                RAISE EXCEPTION
                    '0020 backfill left % documents pointing to a workspace in another org',
                    remaining_cross;
            END IF;
        END $$;
        """
    )

    # ------------------------------------------------------------------
    # 2. Install the integrity trigger BEFORE the NOT NULL change so the
    #    trigger exists for any concurrent INSERT during the migration.
    # ------------------------------------------------------------------
    op.execute(_TRIGGER_FN_DDL)
    op.execute("DROP TRIGGER IF EXISTS trg_documents_workspace_integrity ON documents;")
    op.execute(
        """
        CREATE TRIGGER trg_documents_workspace_integrity
        BEFORE INSERT OR UPDATE OF workspace_id, org_id ON documents
        FOR EACH ROW EXECUTE FUNCTION documents_workspace_integrity_check();
        """
    )

    # ------------------------------------------------------------------
    # 3. Tighten the FK to RESTRICT so a workspace cannot be deleted
    #    while documents still reference it. This preserves the invariant
    #    that every Document points to a real Workspace in the same org.
    # ------------------------------------------------------------------
    # The FK was created by the initial schema as
    # `fk_documents_workspace_id_workspaces`, but older/alternate builds may
    # carry SQLAlchemy's default `documents_workspace_id_fkey`. Look the name
    # up rather than guessing — hardcoding it made this migration abort before
    # any of the integrity work below could be applied.
    op.execute(
        """
        DO $$
        DECLARE
            fk_name text;
        BEGIN
            SELECT conname INTO fk_name
            FROM pg_constraint
            WHERE conrelid = 'documents'::regclass
              AND contype = 'f'
              AND conkey = ARRAY[(
                  SELECT attnum FROM pg_attribute
                  WHERE attrelid = 'documents'::regclass
                    AND attname = 'workspace_id'
              )]::smallint[];

            IF fk_name IS NOT NULL THEN
                EXECUTE format(
                    'ALTER TABLE documents DROP CONSTRAINT %I', fk_name
                );
            END IF;

            ALTER TABLE documents
                ADD CONSTRAINT fk_documents_workspace_id_workspaces
                FOREIGN KEY (workspace_id) REFERENCES workspaces(id)
                ON DELETE RESTRICT;
        END $$;
        """
    )

    # ------------------------------------------------------------------
    # 4. Make workspace_id NOT NULL — the trigger now guarantees every
    #    new row has one, and we have backfilled every existing row.
    # ------------------------------------------------------------------
    op.alter_column(
        "documents",
        "workspace_id",
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=False,
    )


def downgrade() -> None:
    # 1. Restore the column to NULL-allowed.
    op.alter_column(
        "documents",
        "workspace_id",
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=True,
    )

    # 2. Restore the FK to SET NULL (match the name installed by upgrade()).
    op.drop_constraint(
        "fk_documents_workspace_id_workspaces", "documents", type_="foreignkey"
    )
    op.create_foreign_key(
        "fk_documents_workspace_id_workspaces",
        "documents",
        "workspaces",
        ["workspace_id"],
        ["id"],
        ondelete="SET NULL",
    )

    # 3. Remove the trigger (keep the function in place — re-running
    #    upgrade will reinstall the trigger idempotently).
    op.execute("DROP TRIGGER IF EXISTS trg_documents_workspace_integrity ON documents;")
