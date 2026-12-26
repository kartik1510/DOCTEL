"""Add password authentication columns to users.

Adds:
- ``users.password_hash`` — argon2id hash of the user's password (nullable;
  OAuth-only users have no password). Format produced by ``argon2-cffi``'s
  ``PasswordHasher`` so verification is parameterised by the stored hash.
- ``users.failed_login_attempts`` — running counter of consecutive failed
  password attempts, reset on success.
- ``users.locked_until`` — optional timestamp; while non-null and in the
  future, logins for this email are refused (defence against brute force).

Also captures ``ip`` and ``user_agent`` on ``sessions`` even when the
session-creating call doesn't pass them explicitly (Sprint 1 bug; the
columns existed but were never populated).
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = "0024_password_auth"
down_revision: str = "0023_tool_manifest_columns"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ----------------------------------------------------------------------
    # users: password_hash + lockout fields
    # ----------------------------------------------------------------------
    op.execute(
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS "
        "password_hash VARCHAR(512)"
    )
    op.execute(
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS "
        "failed_login_attempts INTEGER NOT NULL DEFAULT 0"
    )
    op.execute(
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS "
        "locked_until TIMESTAMPTZ"
    )

    # ----------------------------------------------------------------------
    # sessions: ip/user_agent indexes (cheap; they're already nullable)
    # ----------------------------------------------------------------------
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_sessions_user_id_active "
        "ON sessions (user_id) WHERE revoked_at IS NULL"
    )


def downgrade() -> None:
    op.drop_index("ix_sessions_user_id_active", table_name="sessions")
    op.execute("ALTER TABLE users DROP COLUMN IF EXISTS locked_until")
    op.execute("ALTER TABLE users DROP COLUMN IF EXISTS failed_login_attempts")
    op.execute("ALTER TABLE users DROP COLUMN IF EXISTS password_hash")