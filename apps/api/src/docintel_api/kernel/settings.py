"""Settings — typed config from env vars via pydantic-settings.

Per MTS §6.5: all non-secret config from env. Secrets from AWS Secrets Manager
(production) or env (dev). This module only loads env; secret materialisation
happens in the providers (kernel/s3, kernel/security).

CWD-independent env loading
----------------------------
This module locates the repository root at construction time and feeds its
absolute ``.env`` path to pydantic-settings. The loader does **not** rely on
the current working directory: it walks parents of ``__file__`` looking for
the markers ``pyproject.toml`` + ``apps/``. This is robust across every
invocation context documented in MTS §7 (Development Environment):

  * Run from repo root                 — fine
  * ``cd apps/api && ...``             — fine (was the broken case)
  * ``cd apps/workers && ...``         — fine
  * ``cd apps/mcp_server && ...``      — fine
  * Docker container runtime           — fine (build copies pyproject.toml)
  * GitHub Actions                     — fine (env vars set by workflow)
  * Unit tests                         — fine (.env absent → env-var fallback)
  * Alembic                            — fine
  * Celery workers                     — fine
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import (
    Field,
    PostgresDsn,
    RedisDsn,
    SecretStr,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

# ---------------------------------------------------------------------------
# Repository-root discovery
# ---------------------------------------------------------------------------
#
# A "repo root" is identified by the co-occurrence of two markers:
#   * ``pyproject.toml`` — the Python monorepo root manifest
#   * ``apps/``         — the bounded contexts directory
#
# These survive every layout the codebase is shipped in (source checkout,
# editable install, Docker build with only src/ copied, shallow source dump
# without .git). Walking parents of __file__ — not the CWD — is what makes
# this independent of where the developer happened to invoke the command.

_REPO_ROOT_MARKERS: tuple[str, ...] = ("pyproject.toml", "apps")
_MAX_WALK_DEPTH: int = 8  # hard cap so a misconfigured fs cannot spin


def find_repo_root(start: Path | None = None) -> Path:
    """Locate the DocIntel repo root.

    Walks up from ``start`` (default: this file's directory) until it
    finds a directory containing both ``pyproject.toml`` and ``apps``.
    Returns the absolute path of that directory.

    Raises ``FileNotFoundError`` if no such directory is found within
    ``_MAX_WALK_DEPTH`` levels.
    """
    cur = (start or Path(__file__).resolve()).parent
    for _ in range(_MAX_WALK_DEPTH):
        if all((cur / marker).exists() for marker in _REPO_ROOT_MARKERS):
            return cur
        parent = cur.parent
        if parent == cur:  # reached filesystem root
            break
        cur = parent
    raise FileNotFoundError(
        "DocIntel repo root not found: walked up from "
        f"{start or Path(__file__).resolve()} looking for a directory "
        f"containing all of {_REPO_ROOT_MARKERS!r}."
    )


def resolve_env_file() -> str | None:
    """Return absolute path to the repo-root ``.env`` or ``None`` if absent.

    Returns ``None`` when the repo root itself cannot be located or when
    the file does not exist. Callers should fall back to ``os.environ``
    in that case (CI, production containers, ephemeral test envs).
    """
    try:
        env_path = find_repo_root() / ".env"
    except FileNotFoundError:
        return None
    return str(env_path.resolve()) if env_path.is_file() else None


def resolve_secrets_file() -> str | None:
    """Return absolute path to the user-level secrets file, if it exists
    AND is readable by the current process.

    The file lives outside the project tree (under ``$XDG_CONFIG_HOME``,
    defaulting to ``~/.config/docintel/secrets.env``) so that real
    credentials never enter the working tree — even if the project's
    ``.env`` is later checked in by mistake. The format mirrors the
    project's ``.env`` (``KEY=value`` per line, ``#`` comments), and the
    loader treats it as a strictly-precedes source: anything declared
    here wins over the project ``.env`` for the same key.

    Returns ``None`` when no secrets file exists at either location OR
    when the file is not readable by the current process. The unreadable
    case arises in Docker when the host user-level secrets file is mode
    600 and the container's runtime user is a different uid than the
    host owner. We skip rather than crash so the container can still
    boot with the project ``.env`` placeholders.
    """
    import os

    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    candidate = Path(base) / "docintel" / "secrets.env"
    if not candidate.is_file():
        return None
    try:
        # Probe readability so a permission-denied mount doesn't crash
        # the API at boot. Crash on read errors inside Settings instead.
        with candidate.open("rb") as _probe:
            _probe.read(1)
    except OSError:
        return None
    return str(candidate.resolve())


# ---------------------------------------------------------------------------
# Settings model
# ---------------------------------------------------------------------------


class Settings(BaseSettings):
    """Application settings loaded from environment.

    All fields are required unless defaulted. Raises ``ValidationError`` at boot
    if any required field is missing — fail fast over silent misconfig.

    Note: ``env_file`` is intentionally *not* set in ``SettingsConfigDict``.
    The base class default (``".env"``) is CWD-relative and is the source of
    the bootstrap bug. ``get_settings()`` passes the resolved absolute path
    via the ``_env_file`` constructor argument on each instantiation.
    """

    model_config = SettingsConfigDict(
        env_file=None,
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        env_prefix="APP_",
    )

    # ----- Application -----
    env: Literal["development", "test", "staging", "production"] = "development"
    name: str = "docintel-api"
    version: str = "0.1.0"
    region: str = "us-east-1"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    # ----- Database -----
    db_url: PostgresDsn
    db_url_sync: PostgresDsn | None = None
    db_pool_size: int = 10
    db_pool_max_overflow: int = 20
    db_pool_timeout: int = 30
    db_echo: bool = False
    db_pool_pre_ping: bool = True

    # ----- Redis -----
    redis_url: RedisDsn
    redis_max_connections: int = 50
    redis_socket_timeout: int = 5

    # ----- Celery -----
    celery_broker_url: RedisDsn
    celery_result_backend: PostgresDsn | None = None
    celery_task_acks_late: bool = True
    celery_worker_prefetch_multiplier: int = 1
    celery_task_max_retries: int = 5

    # ----- S3 / object storage -----
    s3_endpoint_url: str | None = None
    # When the API runs in Docker but the browser (consumer of presigned URLs)
    # runs on the host, the *internal* `s3_endpoint_url` (`http://minio:9000`)
    # is unreachable from the browser. Set this to a host-reachable URL
    # (`http://localhost:9000`) so presigned URLs the browser receives point
    # somewhere it can connect. Falls back to `s3_endpoint_url` if unset.
    s3_public_endpoint_url: str | None = None
    s3_region: str = "us-east-1"
    s3_access_key: SecretStr
    s3_secret_key: SecretStr
    s3_bucket_raw: str = "ekos-raw"
    s3_bucket_parsed: str = "ekos-parsed"
    s3_bucket_previews: str = "ekos-previews"
    s3_bucket_archive: str = "ekos-archive"
    s3_force_path_style: bool = False

    # ----- Auth (Auth0) -----
    auth0_domain: str
    auth0_client_id: str
    auth0_client_secret: SecretStr
    auth0_audience: str
    auth0_algorithms: list[str] = Field(default_factory=lambda: ["RS256"])
    jwt_issuer: str
    jwt_audience: str

    # ----- Access tokens (opaque HMAC) -----
    # Secret used to sign and verify the dev-mode opaque access tokens
    # issued by SessionService.issue_access_token. Production deployments
    # must override this with a value from a secret manager. The middleware
    # reads this to verify tokens presented in the Authorization header.
    access_token_secret: str = "dev-access-token-secret-change-me"

    # ----- Encryption (Security) -----
    encryption_key: SecretStr | None = None  # For OAuth token encryption, use Fernet-compatible key

    # ----- AI providers -----
    #
    # Google AI Studio (Gemini) is the DEFAULT production LLM provider. The
    # provider abstraction in `modules.ai.llm_gateway` is preserved, so any of
    # the providers below can be selected per-request; NVIDIA is retained only
    # as an optional backup.
    #
    # Chat traffic goes through Gemini's OpenAI-compatible surface so the
    # existing `openai` SDK can be reused (no extra dependency). Token
    # counting and embeddings use the native REST surface.
    google_api_key: SecretStr | None = None
    google_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    google_chat_model: str = "gemini-flash-latest"
    # Caps how many tokens Gemini 3.x spends on internal reasoning before it
    # emits an answer. Those tokens count against `max_tokens`, so an
    # uncapped budget can consume the whole allowance and return an empty
    # completion. Gemini 3.x rejects a zero budget, so "low" is the floor.
    google_reasoning_effort: str = "low"

    anthropic_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None
    cohere_api_key: SecretStr | None = None
    # NVIDIA NIM — optional backup provider, no longer the default.
    nvidia_api_key: SecretStr | None = None
    nvidia_base_url: str = "https://integrate.api.nvidia.com/v1"
    nvidia_chat_model: str = "openai/gpt-oss-120b"

    # ----- Google OAuth (Drive connector) -----
    google_client_id: str | None = None
    google_client_secret: SecretStr | None = None
    google_oauth_redirect_uri: str = "http://localhost:3000/googledrive/callback"
    # Scopes required:
    #   - drive.readonly / drive.metadata.readonly  → the actual file access
    #   - openid / userinfo.email / userinfo.profile → required so the access
    #     token is *authorized* to call
    #     https://www.googleapis.com/oauth2/v3/userinfo in the callback.
    #     Without ``openid`` (or one of the ``userinfo.*`` scopes) Google
    #     returns 401 Unauthorized from the userinfo endpoint, which is
    #     exactly the symptom we saw on the OAuth callback.
    google_oauth_scopes: list[str] = Field(
        default_factory=lambda: [
            "openid",
            "https://www.googleapis.com/auth/userinfo.email",
            "https://www.googleapis.com/auth/userinfo.profile",
            "https://www.googleapis.com/auth/drive.readonly",
            "https://www.googleapis.com/auth/drive.metadata.readonly",
        ]
    )

    # ----- Embedding -----
    # `google/gemini-embedding-001` is the production embedding model, matching
    # the Gemini chat provider so the whole AI path needs exactly one
    # credential.
    #
    # It natively emits 3072 dimensions but supports Matryoshka truncation via
    # `outputDimensionality`; we request 1024 so the existing
    # `Vector(1024)` column and its HNSW index are reused unchanged — no
    # schema migration was required for the NVIDIA → Gemini move.
    #
    # Truncated vectors come back UN-normalised (L2 ~0.62), unlike the full
    # 3072-d output. `GeminiEmbeddingProvider` re-normalises them, which the
    # cosine HNSW index and the `is_normalized` column both assume.
    #
    # `embedding_dim` MUST stay in lockstep with the `Vector(dim=...)` column
    # on `embeddings.embedding_vector` and the HNSW index built over it. A
    # mismatch does not fail loudly — it silently corrupts similarity search.
    embedding_model: str = "google/gemini-embedding-001"
    embedding_dim: int = 1024
    embedding_batch_max: int = 2048
    embedding_batch_target: int = 512
    embedding_concurrency: int = 4

    # ----- LLMs -----
    chat_model: str = "google/gemini-flash-latest"
    cheap_model: str = "google/gemini-flash-lite-latest"
    rerank_model: str = "cohere/rerank-3.5"

    # ----- OCR -----
    ocr_primary: str = "paddleocr"
    ocr_fallback: str = "textract"
    ocr_language: str = "en"

    # ----- Chunking -----
    chunk_target_tokens: int = 512
    chunk_min_tokens: int = 80
    chunk_max_tokens: int = 1024
    chunk_overlap_tokens: int = 64

    # ----- Retrieval -----
    rrf_k: int = 60
    retrieval_k_bm25: int = 50
    retrieval_k_dense: int = 50
    retrieval_k_rerank: int = 8
    retrieval_k_final: int = 8
    max_context_tokens: int = 6000
    cache_ttl_days: int = 7

    # ----- Email -----
    resend_api_key: SecretStr | None = None
    resend_from: str = "noreply@docintel.dev"

    # ----- Langfuse -----
    langfuse_host: str = "http://localhost:3000"
    langfuse_public_key: str | None = None
    langfuse_secret_key: SecretStr | None = None

    # ----- OpenTelemetry -----
    otel_exporter_otlp_endpoint: str | None = None
    otel_service_name: str = "docintel-api"
    telemetry_enabled: bool = False

    # ----- Rate limits -----
    rate_limit_default_per_min: int = 300
    rate_limit_login_per_min: int = 10

    # ----- CORS -----
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])

    # ----- Run context -----
    instance_id: str | None = None  # populated at startup (k8s pod name)

    @field_validator("db_url", mode="before")
    @classmethod
    def _ensure_asyncpg(cls, v: str) -> str:
        """Ensure DB URL uses asyncpg driver for SQLAlchemy async."""
        if isinstance(v, str) and v.startswith("postgresql://"):
            return v.replace("postgresql://", "postgresql+asyncpg://", 1)
        if isinstance(v, str) and v.startswith("postgres://"):
            return v.replace("postgres://", "postgresql+asyncpg://", 1)
        return v

    @field_validator("celery_broker_url", mode="before")
    @classmethod
    def _ensure_redis_scheme(cls, v: str) -> str:
        if isinstance(v, str) and not v.startswith(("redis://", "rediss://")):
            return f"redis://{v}"
        return v

    @model_validator(mode="after")
    def _require_encryption_key_in_non_dev(self) -> Settings:
        """Fail closed when ``APP_ENCRYPTION_KEY`` is missing outside dev/test.

        In ``development`` / ``test`` we let ``EncryptionManager`` derive a
        process-local key so CI / unit suites can boot without a secret.
        In ``staging`` / ``production`` a fresh Fernet key on every boot
        would silently invalidate every OAuth token we ever encrypted,
        so we refuse to start instead.

        The same ``APP_ENCRYPTION_KEY`` must be set on every API and
        worker pod — workers read it from ``Settings`` too, so updating
        one env var in the deploy config keeps them in sync.
        """
        if self.env in ("staging", "production") and not self.encryption_key:
            raise ValueError(
                "APP_ENCRYPTION_KEY is required when APP_ENV is "
                f"{self.env!r}; refusing to boot without a stable key "
                "(a fresh key would invalidate previously-encrypted "
                "OAuth tokens).",
            )
        if self.env in ("staging", "production") and (
            self.access_token_secret == "dev-access-token-secret-change-me"
        ):
            raise ValueError(
                "APP_ACCESS_TOKEN_SECRET must be overridden when APP_ENV is "
                f"{self.env!r}; refusing to boot with the development signing secret.",
            )
        # ---- Sprint 11+ hardening ----------------------------------------
        # Secret length: 32 bytes (256 bits) is the minimum for HMAC-SHA256
        # signing. Refuse to boot below that in any non-test environment so
        # we can't accidentally ship a short secret.
        if self.env not in ("test",) and len(self.access_token_secret) < 32:
            raise ValueError(
                "APP_ACCESS_TOKEN_SECRET must be at least 32 characters; "
                "got "
                f"{len(self.access_token_secret)}. Refusing to boot.",
            )
        # CORS allowlist sanity: in production we refuse wildcard origins
        # outright. ``*`` with ``allow_credentials=True`` is rejected by
        # Starlette at runtime; we catch it here so the failure is on
        # startup, not on the first cross-origin request.
        if self.env in ("staging", "production"):
            for origin in self.cors_origins:
                if origin.strip() == "*":
                    raise ValueError(
                        "APP_CORS_ORIGINS must not contain '*' in "
                        f"{self.env!r}; configure an explicit allowlist."
                    )
                if origin.startswith("http://") and not origin.startswith(
                    "http://localhost"
                ) and not origin.startswith("http://127."):
                    raise ValueError(
                        f"APP_CORS_ORIGINS entry {origin!r} uses insecure HTTP; "
                        "production must use HTTPS origins."
                    )
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Cached settings accessor — one instance per process.

    Resolves the repo-root ``.env`` and feeds its absolute path to
    pydantic-settings so the loader is independent of the current
    working directory. If the file is absent (CI / production / tests
    setting env vars directly), falls back to ``os.environ``; required
    fields still fail fast via ``ValidationError`` if env is incomplete.

    Tests can clear this cache via :func:`reset_settings_cache` to
    force a fresh ``Settings`` build after monkeypatching env.
    """
    env_file = resolve_env_file()
    secrets_file = resolve_secrets_file()
    # pydantic-settings accepts a list of env_file paths; later files
    # override earlier ones, so the user-level secrets file wins over
    # the project .env. Either may be absent (CI / production).
    files = [p for p in (env_file, secrets_file) if p is not None]
    if files:
        return Settings(_env_file=files)  # type: ignore[call-arg]
    return Settings()  # type: ignore[call-arg]


def reset_settings_cache() -> None:
    """Clear cached settings. Used by tests only."""
    get_settings.cache_clear()
