"""Alembic environment.

Reads APP_DB_URL_SYNC from the app's settings, imports all models so
autogenerate sees them, and applies migrations to the head.
"""

from __future__ import annotations

import sys
from logging.config import fileConfig
from pathlib import Path

from alembic import context

# Make src/ importable.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from docintel_api.kernel.settings import get_settings  # noqa: E402

config = context.config

# Configure logging from alembic.ini.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Inject URL from app settings (overrides the empty alembic.ini value).
settings = get_settings()
if settings.db_url_sync is None:
    raise RuntimeError("APP_DB_URL_SYNC must be set for Alembic")
config.set_main_option("sqlalchemy.url", str(settings.db_url_sync))

# Importing modules registers models with Base.metadata (Sprint 1).
from docintel_api import modules  # noqa: E402,F401

from docintel_api.kernel.db.base import Base  # noqa: E402

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode (emit SQL only)."""
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations against a live DB connection."""
    from sqlalchemy import engine_from_config, pool

    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            compare_server_default=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()