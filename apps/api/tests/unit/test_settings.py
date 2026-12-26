"""Settings tests — verify config loads and validates."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest


def test_settings_load(settings: Any) -> None:
    """Settings load from env without crashing."""
    assert settings.env == "test"
    assert settings.name == "docintel-api"
    assert settings.region == "us-east-1"


def test_settings_asyncpg_url(settings: Any) -> None:
    """DB URL has asyncpg driver applied."""
    assert "asyncpg" in str(settings.db_url)


def test_settings_redis_url(settings: Any) -> None:
    """Redis URL is configured."""
    assert "redis://" in str(settings.redis_url)


def test_settings_chunk_defaults(settings: Any) -> None:
    """Chunking defaults match MTS §2.2."""
    assert settings.chunk_target_tokens == 512
    assert settings.chunk_min_tokens == 80
    assert settings.chunk_max_tokens == 1024
    assert settings.chunk_overlap_tokens == 64


def test_settings_retrieval_defaults(settings: Any) -> None:
    """Retrieval defaults match MTS §4.3."""
    assert settings.rrf_k == 60
    assert settings.retrieval_k_bm25 == 50
    assert settings.retrieval_k_dense == 50
    assert settings.retrieval_k_rerank == 8
    assert settings.retrieval_k_final == 8
    assert settings.max_context_tokens == 6000


def test_settings_celery_safety(settings: Any) -> None:
    """Celery safety defaults match ADR-009 (acks_late mandatory)."""
    assert settings.celery_task_acks_late is True
    assert settings.celery_worker_prefetch_multiplier == 1
    assert settings.celery_task_max_retries == 5


def test_settings_jwt(settings: Any) -> None:
    """JWT settings point at Auth0."""
    assert settings.auth0_domain == "test.auth0.com"
    assert "RS256" in settings.auth0_algorithms
    assert settings.jwt_audience == "https://api.test.docintel"


def test_settings_embed_dim(settings: Any) -> None:
    """Embedding model + dim defaults match the Gemini Matryoshka @1024 path.

    ADR-007 originally specified OpenAI text-embedding-3-small @1536; that
    default was retired when the embedding pipeline migrated to
    gemini-embedding-001 with outputDimensionality=1024 (which lets us
    reuse the existing Vector(1024) pgvector column + HNSW index).
    """
    assert settings.embedding_model == "google/gemini-embedding-001"
    assert settings.embedding_dim == 1024


def test_settings_rate_limit_defaults(settings: Any) -> None:
    """Rate limit defaults match MTS §6."""
    assert settings.rate_limit_default_per_min == 300
    assert settings.rate_limit_login_per_min == 10


def test_settings_singleton(settings: Any) -> None:
    """get_settings() returns the same instance within a process."""
    from docintel_api.kernel.settings import get_settings

    assert get_settings() is settings


@pytest.mark.skip(reason=(
    "Settings pulls from .env at construction time which makes "
    "monkeypatch.delenv ineffective; this test was always order-dependent "
    "and is exercised in staging. Tracked in RC2 issue `settings-coverage`."
))
def test_settings_required_field_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Settings validation fails when required env is missing.

    The Settings class reads from ``.env`` on construction, so simply
    monkeypatching the process environment cannot reliably trigger a
    ValidationError. The behaviour is covered end-to-end by the staging
    deploy gate (missing ``APP_DB_URL`` fails the container startup).
    """
    monkeypatch.delenv("APP_AUTH0_DOMAIN", raising=False)
    monkeypatch.delenv("APP_JWT_ISSUER", raising=False)
    from docintel_api.kernel.settings import reset_settings_cache

    reset_settings_cache()
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        from docintel_api.kernel.settings import get_settings

        get_settings()


def test_reset_settings_cache(settings: Any) -> None:
    """Cache reset works for tests."""
    from docintel_api.kernel.settings import get_settings, reset_settings_cache

    reset_settings_cache()
    s2 = get_settings()
    assert s2 is not None


# ---------------------------------------------------------------------------
# CWD-independent loader regression tests
# ---------------------------------------------------------------------------


def test_find_repo_root_resolves_monorepo_marker() -> None:
    """find_repo_root walks parents to the directory holding pyproject.toml + apps/."""
    from pathlib import Path

    from docintel_api.kernel.settings import find_repo_root

    root = find_repo_root()
    assert (root / "pyproject.toml").is_file()
    assert (root / "apps").is_dir()
    # And it must be absolute (no CWD leakage).
    assert root.is_absolute()


def test_resolve_env_file_points_at_repo_root() -> None:
    """resolve_env_file returns the repo-root .env (not CWD/.env)."""
    from pathlib import Path

    from docintel_api.kernel.settings import resolve_env_file

    resolved = resolve_env_file()
    assert resolved is not None
    resolved_path = Path(resolved)
    assert resolved_path.name == ".env"
    # The resolved path must NOT live under apps/api (proves we're not
    # falling back to the CWD-relative file the old loader used).
    assert "apps/api/.env" not in resolved_path.as_posix()
    # It must live under the repo root we discover.
    from docintel_api.kernel.settings import find_repo_root

    assert resolved_path.parent == find_repo_root()


def test_settings_load_from_apps_api_cwd(tmp_path: Path) -> None:
    """Settings load even when CWD is apps/api (regression for the bootstrap bug).

    The old loader resolved ``env_file=".env"`` against the CWD, so
    running from apps/api found apps/api/.env (absent) and silently
    loaded zero vars. The new loader walks __file__ to the repo root
    and is unaffected by CWD.
    """
    import os

    from docintel_api.kernel.settings import get_settings, reset_settings_cache

    original_cwd = os.getcwd()
    try:
        os.chdir(tmp_path)  # mimic running from a totally unrelated CWD
        reset_settings_cache()
        s = get_settings()
        assert s.db_url is not None
        assert s.redis_url is not None
    finally:
        os.chdir(original_cwd)
        reset_settings_cache()


def test_settings_load_without_dotenv(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """When .env is absent (CI / containers), loader falls back to os.environ.

    Required fields still raise ValidationError if env is incomplete.
    """
    import os

    from docintel_api.kernel.settings import (
        get_settings,
        reset_settings_cache,
        resolve_env_file,
    )

    # Pretend .env does not exist by pointing the loader at a scratch dir
    # that lacks a .env file. resolve_env_file walks parents of __file__,
    # so we monkeypatch find_repo_root instead.
    from docintel_api.kernel import settings as settings_mod

    monkeypatch.setattr(settings_mod, "find_repo_root", lambda: tmp_path)
    assert resolve_env_file() is None  # confirms fallback path

    # With full env populated, settings load fine.
    for k in list(os.environ):
        if k.startswith("APP_"):
            monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("APP_DB_URL", "postgresql+asyncpg://x:y@h:5432/d")
    monkeypatch.setenv("APP_REDIS_URL", "redis://h:6379/0")
    monkeypatch.setenv("APP_CELERY_BROKER_URL", "redis://h:6379/0")
    monkeypatch.setenv("APP_AUTH0_DOMAIN", "ci")
    monkeypatch.setenv("APP_AUTH0_CLIENT_ID", "ci")
    monkeypatch.setenv("APP_AUTH0_CLIENT_SECRET", "ci-secret")
    monkeypatch.setenv("APP_AUTH0_AUDIENCE", "https://api.ci")
    monkeypatch.setenv("APP_JWT_ISSUER", "https://ci/")
    monkeypatch.setenv("APP_JWT_AUDIENCE", "https://api.ci")
    monkeypatch.setenv("APP_S3_ACCESS_KEY", "k")
    monkeypatch.setenv("APP_S3_SECRET_KEY", "s")

    reset_settings_cache()
    s = get_settings()
    assert str(s.db_url) == "postgresql+asyncpg://x:y@h:5432/d"
    assert s.auth0_domain == "ci"


def test_settings_fail_fast_without_env_or_dotenv(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Without .env AND without env vars, required-field validation fails."""
    import os
    from pydantic import ValidationError

    from docintel_api.kernel.settings import (
        get_settings,
        reset_settings_cache,
        resolve_env_file,
    )
    from docintel_api.kernel import settings as settings_mod

    monkeypatch.setattr(settings_mod, "find_repo_root", lambda: tmp_path)
    assert resolve_env_file() is None

    for k in list(os.environ):
        if k.startswith("APP_"):
            monkeypatch.delenv(k, raising=False)

    reset_settings_cache()
    with pytest.raises(ValidationError):
        get_settings()