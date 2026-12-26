"""Pytest configuration for the workers package.

Per Sprint 2 fix-up: the workers tests use `uuid.uuid7()` directly (in
stub fixtures), but Python 3.12's stdlib `uuid` doesn't have `uuid7`.
The kernel patches the stdlib on import via `monkeypatch_uuid_module()`,
so we trigger that patch here before any test module imports `uuid`.

The workers package imports `docintel_api` from the sibling `apps/api`
package. We add the API's `src/` directory to `sys.path` so the tests
work without installing the API package.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def _env() -> None:
    """Set minimal env so settings load in tests (mirrors conftest.py in API)."""
    os.environ.setdefault("APP_ENV", "test")
    os.environ.setdefault(
        "APP_DB_URL", "postgresql+asyncpg://docintel:docintel@localhost:5432/docintel_test"
    )
    os.environ.setdefault(
        "APP_DB_URL_SYNC",
        "postgresql+psycopg://docintel:docintel@localhost:5432/docintel_test",
    )
    os.environ.setdefault("APP_REDIS_URL", "redis://localhost:6379/1")
    os.environ.setdefault("APP_CELERY_BROKER_URL", "redis://localhost:6379/1")
    os.environ.setdefault(
        "APP_CELERY_RESULT_BACKEND",
        "postgresql+psycopg://docintel:docintel@localhost:5432/docintel_test",
    )
    os.environ.setdefault("APP_AUTH0_DOMAIN", "test.auth0.com")
    os.environ.setdefault("APP_AUTH0_CLIENT_ID", "test-client")
    os.environ.setdefault("APP_AUTH0_CLIENT_SECRET", "test-secret")
    os.environ.setdefault("APP_AUTH0_AUDIENCE", "https://api.test.docintel")
    os.environ.setdefault("APP_JWT_ISSUER", "https://test.auth0.com/")
    os.environ.setdefault("APP_JWT_AUDIENCE", "https://api.test.docintel")
    os.environ.setdefault("APP_S3_ACCESS_KEY", "test")
    os.environ.setdefault("APP_S3_SECRET_KEY", "test-secret")
    os.environ.setdefault("APP_ANTHROPIC_API_KEY", "test-key")
    os.environ.setdefault("APP_OPENAI_API_KEY", "test-key")


_env()

# Add the sibling API package's src/ to sys.path so `docintel_api` is
# importable in tests without a Poetry install of the API package.
_api_src = (Path(__file__).resolve().parent.parent / "api" / "src")
if _api_src.exists() and str(_api_src) not in sys.path:
    sys.path.insert(0, str(_api_src))

# Apply the uuid7 monkey-patch as early as possible so test modules can
# safely call `uuid.uuid7()`.
from docintel_api.kernel.util import uuid7 as _uuid7_patch  # noqa: E402

_uuid7_patch.monkeypatch_uuid_module()