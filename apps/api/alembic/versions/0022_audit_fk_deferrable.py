"""Make audit_log.actor_id FK DEFERRABLE INITIALLY DEFERRED.

The audit_log.actor_id FK to users.id is checked at INSERT time. The
signup/dev-login flow creates a user, then writes the audit row from a
fresh session — the FK fails because the user is only visible in the
parent transaction. (The 2026-07-30 fix at the call site passes the
request session; this migration is a safety net so any future caller
that forgets to do that still gets a useful error rather than a silent
drop.)

INITIALLY DEFERRED means the constraint is only checked at COMMIT, so
both rows are inserted in the same statement and the FK is satisfied.
"""

from __future__ import annotations

from alembic import op


# revision identifiers, used by Alembic.
revision: str = "0022_audit_fk_deferrable"
down_revision: str = "0021_indexing_states"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Drop and recreate as DEFERRABLE INITIALLY DEFERRED.
    op.drop_constraint(
        "fk_audit_log_actor_id_users", "audit_log", type_="foreignkey"
    )
    op.create_foreign_key(
        "fk_audit_log_actor_id_users",
        "audit_log",
        "users",
        ["actor_id"],
        ["id"],
        ondelete="SET NULL",
        deferrable=True,
        initially="DEFERRED",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_audit_log_actor_id_users", "audit_log", type_="foreignkey"
    )
    op.create_foreign_key(
        "fk_audit_log_actor_id_users",
        "audit_log",
        "users",
        ["actor_id"],
        ["id"],
        ondelete="SET NULL",
    )
