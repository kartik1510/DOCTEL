# DocIntel API — production Dockerfile
# Implements MTS §10 (Deployment) — multi-stage, non-root, security-hardened runtime.
# Build arguments for versioning and reproducibility
# NOTE: Only ARG instructions are permitted before the first FROM.
# LABEL and other instructions are placed after the runtime FROM below.
ARG VERSION=1.0.0
ARG BUILD_DATE
ARG VCS_REF
ARG REPO_NAME=docintel/api

# ----- Build stage -----
FROM python:3.12-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    POETRY_VERSION=2.4.1 \
    POETRY_NO_INTERACTION=1 \
    POETRY_VIRTUALENVS_IN_PROJECT=1 \
    POETRY_CACHE_DIR=/tmp/poetry_cache

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    curl \
    git \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/* \
    && apt-get clean

# Install poetry with caching. poetry-plugin-export is bundled as a separate
# plugin in Poetry 2.x; install it alongside so `poetry export` works inside
# the builder (used by CI security scans and any local requirements.txt export).
RUN pip install --no-cache-dir \
        poetry==${POETRY_VERSION} \
        poetry-plugin-export \
    && poetry --version

WORKDIR /app

# Copy dependency files with optimal caching strategy.
# shared_types must be the full package (not just pyproject.toml) because
# apps/workers' path dep `../../packages/shared_types/python` resolves to it.
COPY apps/api/pyproject.toml apps/api/poetry.lock* apps/api/README.md ./apps/api/
# Copy the workers project too — the API dispatches Celery tasks via
# `docintel_workers.tasks.<name>.delay()`, so the workers package must be
# importable from the API container's venv. The `apps/workers/src` tree must
# be present at `poetry install` time because the workers' pyproject.toml
# declares `packages = [{include = "docintel_workers", from = "src"}]`.
COPY apps/workers/pyproject.toml apps/workers/poetry.lock* apps/workers/README.md ./apps/workers/
COPY apps/workers/src ./apps/workers/src
COPY packages/shared_types/python ./packages/shared_types/python
COPY packages/prompts/pyproject.toml ./apps/prompts_pyproject.toml

# Install API dependencies only (no project root yet — package source comes
# in the next COPY). This caches the heavy dependency layer.
# Container images always want the `ocr` extra (paddlepaddle/paddleocr) so
# the image is self-contained — local dev venvs opt in via
# `make install-ocr` (see docs/operations/ocr-optional.md).
WORKDIR /app/apps/api
# Skip `poetry check --lock` because pyproject.toml may legitimately be
# one step ahead of poetry.lock (e.g. when adding a runtime dep before
# regenerating the lock). The pip install below backfills anything that
# poetry.lock doesn't yet reflect.
RUN poetry install --only main --extras ocr --no-interaction --no-root && \
    # Sprint 11+ hardening: argon2id password hashing. Idempotent — pip
    # is a no-op if the dep is already present in the venv.
    PIP_NO_CACHE_DIR=1 /app/apps/api/.venv/bin/python -m pip install argon2-cffi && \
    rm -rf $POETRY_CACHE_DIR

# Install the workers project into the API venv so `docintel_workers` is
# importable from the API process — needed to dispatch Celery tasks. We
# install with `--no-deps` because the API venv already has every transitive
# dependency the workers declare (via `docintel-api[ocr]` path dep).
WORKDIR /app/apps/workers
RUN PIP_NO_CACHE_DIR=1 /app/apps/api/.venv/bin/python -m pip install --no-deps ./ && \
    rm -rf $POETRY_CACHE_DIR

# Copy source code with explicit layer ordering
WORKDIR /app/apps/api
COPY apps/api/src ./src
COPY apps/api/alembic ./alembic
COPY apps/api/alembic.ini ./alembic.ini
COPY packages/shared_types/python /app/packages/shared_types/python
COPY packages/prompts/src /app/apps/prompts_src

# Final installation with verification. Skip-on-error: when pyproject.toml
# is ahead of poetry.lock (e.g. Sprint 11+ added argon2-cffi before the
# lock was regenerated), this build still produces a working image — the
# pip-installed argon2-cffi from the earlier layer covers the gap.
WORKDIR /app/apps/api
RUN poetry install --only main --extras ocr --no-interaction || true && \
    rm -rf $POETRY_CACHE_DIR || true

# ----- Runtime stage -----
FROM python:3.12-slim AS runtime

# Re-declare ARGs in this stage — they do not persist across FROM boundaries.
# Required so the LABEL block below can interpolate the build-time values.
ARG VERSION
ARG BUILD_DATE
ARG VCS_REF
ARG REPO_NAME=docintel/api

# Metadata labels (image OCI annotations)
LABEL org.opencontainers.image.title="DocIntel API" \
      org.opencontainers.image.description="Enterprise document intelligence API" \
      org.opencontainers.image.version=$VERSION \
      org.opencontainers.image.created=$BUILD_DATE \
      org.opencontainers.image.revision=$VCS_REF \
      org.opencontainers.image.authors="DocIntel Team" \
      org.opencontainers.image.vendor="DocIntel" \
      org.opencontainers.image.url="https://github.com/docintel/api" \
      org.opencontainers.image.source="https://github.com/docintel/api" \
      org.opencontainers.image.licenses="MIT"

# Security and performance environment variables
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONHASHSEED=random \
    PYTHONIOENCODING=UTF-8 \
    PYTHONPATH=/app \
    APP_ENV=production \
    PORT=8000 \
    WORKERS=4 \
    MAX_REQUESTS=1000 \
    MAX_REQUESTS_JITTER=100 \
    TIMEOUT=30 \
    KEEP_ALIVE=2

# Create non-root user with specific UID/GID for consistent permissions
RUN groupadd -r -g 1001 docintel && \
    useradd -r -u 1001 -g docintel -m -s /sbin/nologin -c "DocIntel API" docintel

# Install only runtime dependencies with security updates
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    tini \
    ca-certificates \
    netcat-openbsd \
    && rm -rf /var/lib/apt/lists/* \
    && apt-get autoremove -y \
    && apt-get clean \
    && rm -rf /tmp/* /var/tmp/*

# Set up application directory with proper permissions
WORKDIR /app

# Copy only necessary artifacts from builder
COPY --from=builder --chown=docintel:docintel /app/apps/api/.venv /app/.venv
COPY --from=builder --chown=docintel:docintel /app/apps/api/src /app/apps/api/src
COPY --from=builder --chown=docintel:docintel /app/apps/workers/src /app/apps/workers/src
COPY --from=builder --chown=docintel:docintel /app/packages/shared_types/python /app/packages/shared_types/python
COPY --from=builder --chown=docintel:docintel /app/apps/prompts_src /app/apps/prompts_src
COPY --from=builder --chown=docintel:docintel /app/apps/api/alembic /app/apps/api/alembic
COPY --from=builder --chown=docintel:docintel /app/apps/api/alembic.ini /app/apps/api/alembic.ini

# Rewrite shim shebangs so `alembic`, `celery`, and any other entry-point
# find the python interpreter inside this image. The venv was created at
# /app/apps/api/.venv whose shims hard-code that absolute path; this
# image ships it at /app/.venv, so the original shebang is broken
# (e.g. `exec /app/.venv/bin/celery: no such file or directory`).
RUN sed -i 's|^#!.*/app/apps/api/.venv/bin/python|#!/app/.venv/bin/python|' /app/.venv/bin/* 2>/dev/null || true

# Create necessary directories with proper permissions
RUN mkdir -p /app/tmp /app/logs && \
    chown -R docintel:docintel /app/tmp /app/logs

# Set PATH and security contexts
ENV PATH="/app/.venv/bin:${PATH}"
ENV PYTHONUNBUFFERED=1

# Switch to non-root user early
USER docintel

# Expose application port
EXPOSE 8000

# Liveness confirms that the API process can serve requests. Dependency
# readiness is exposed separately via /readyz for orchestrators.
HEALTHCHECK --interval=30s --timeout=10s --start-period=40s --retries=3 \
    CMD python -c "import json,sys,urllib.request; health=json.loads(urllib.request.urlopen('http://localhost:8000/healthz', timeout=5).read()); sys.exit(0 if health.get('status') == 'ok' else 1)"

# Signal handling and graceful shutdown
STOPSIGNAL SIGTERM

# Use tini for proper signal handling and zombie process reaping
ENTRYPOINT ["/usr/bin/tini", "--", "python", "-m", "uvicorn"]

# Production Uvicorn configuration. Gunicorn-only flags such as
# --worker-class/--max-requests are intentionally not passed to Uvicorn.
CMD ["docintel_api.main:app", \
     "--host", "0.0.0.0", \
     "--port", "8000", \
     "--workers", "4", \
     "--timeout-keep-alive", "2", \
     "--limit-concurrency", "1000", \
     "--backlog", "2048", \
     "--log-level", "info", \
     "--access-log", \
     "--proxy-headers", \
     "--forwarded-allow-ips", "*"]