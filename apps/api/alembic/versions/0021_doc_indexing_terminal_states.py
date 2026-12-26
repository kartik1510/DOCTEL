"""Add 'indexing' and 'index_failed' to documents.status CHECK.

The QA pass on 2026-07-28 showed that extract_metadata marks documents
``ready`` *before* parsing/chunking/indexing run, so a document could show
"ready" while search returned zero chunks. This migration widens the
allowed status set so the indexing pipeline can transition
``metadata_extracted → indexing → ready`` and so a failed indexing
attempt can transition to ``index_failed`` (which is not "failed" —
``failed`` is reserved for scanner/parser errors; ``index_failed`` is
recoverable by clicking Reindex).
"""

from __future__ import annotations

from alembic import op


# revision identifiers, used by Alembic.
revision: str = "0021_indexing_states"
down_revision: str = "0020_doc_workspace_integrity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint(
        "ck_documents_status_valid", "documents", type_="check"
    )
    op.create_check_constraint(
        "ck_documents_status_valid",
        "documents",
        "status IN ('pending_upload', 'queued', 'scanning', "
        "'metadata_extracted', 'ready', 'indexing', 'index_failed', "
        "'failed', 'quarantined')",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_documents_status_valid", "documents", type_="check"
    )
    op.create_check_constraint(
        "ck_documents_status_valid",
        "documents",
        "status IN ('pending_upload', 'queued', 'scanning', "
        "'metadata_extracted', 'ready', 'failed', 'quarantined')",
    )
