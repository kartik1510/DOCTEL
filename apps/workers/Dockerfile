# DocIntel Workers — production Dockerfile
# Implements MTS §10 (Deployment) — Celery worker + beat images with multi-queue support.
# Build arguments for versioning and reproducibility
# NOTE: Only ARG instructions are permitted before the first FROM.
# LABEL and other instructions are placed after the runtime FROM below.
ARG VERSION=1.0.0
ARG BUILD_DATE
ARG VCS_REF
ARG REPO_NAME=docintel/workers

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
# shared_types must be the full package because the workers' path dep
# `../../packages/shared_types/python` resolves to it during `poetry install`.
# apps/api/src must be present before any `poetry install` runs so the
# `docintel-api` path dep can be built (it scans the source dir for
# Python modules). apps/workers/src must be present too — the workers
# pyproject.toml declares `packages = [{include = "docintel_workers", from = "src"}]`,
# so poetry's PEP 517 backend rejects the install if the source dir is empty.
COPY apps/api/pyproject.toml apps/api/poetry.lock* apps/api/README.md ./apps/api/
COPY apps/workers/pyproject.toml apps/workers/poetry.lock* apps/workers/README.md ./apps/workers/
COPY packages/shared_types/python ./packages/shared_types/python
COPY apps/api/src ./apps/api/src
COPY apps/workers/src ./apps/workers/src

# Install API dependencies (workers imports docintel_api).
# Container images always want the `ocr` extra (paddlepaddle/paddleocr) so
# the image is self-contained — local dev venvs opt in via
# `make install-ocr` (see docs/operations/ocr-optional.md).
WORKDIR /app/apps/api
RUN poetry check --lock && \
    poetry install --only main --extras ocr --no-interaction --no-root && \
    rm -rf $POETRY_CACHE_DIR

# Install Workers dependencies into a *separate* per-project venv (so the
# dep layer caches independently and workers' `poetry install` works
# without needing the API source). The runtime stage then merges the two
# venvs into a single /app/.venv (see below). The workers' `ocr` extra
# transitively pulls `docintel-api[ocr]` — installing the extra on both
# sides keeps the dep resolver happy.
WORKDIR /app/apps/workers
RUN poetry check --lock && \
    poetry install --only main --extras ocr --no-interaction --no-root && \
    rm -rf $POETRY_CACHE_DIR

# Copy source code with explicit layer ordering
# (apps/workers/src was already copied above — the `poetry install` step
# requires the source tree to build the `docintel-workers` path-dep. This
# copy is kept for backwards compatibility and idempotence.)
COPY packages/shared_types/python /app/packages/shared_types/python

# Final installation with verification — installs the workers project itself
# into the workers venv so docintel_workers is importable during the merge.
WORKDIR /app/apps/workers
RUN poetry install --only main --extras ocr --no-interaction && \
    rm -rf $POETRY_CACHE_DIR

# Merge the workers' venv into the API venv so the runtime stage can ship
# a single /app/.venv with both dep trees. The API venv already has the
# `docintel_api` package (editable path dep), so we just add the workers'
# site-packages on top. Done by copying rather than `pip install --no-deps`
# to preserve the dist-info metadata the venv uses for entry-points.
RUN cp -an /app/apps/workers/.venv/lib/python3.12/site-packages/. \
           /app/apps/api/.venv/lib/python3.12/site-packages/ && \
    # Copy entry-point shims (`celery`, etc.) instead of symlinking — the
    # runtime stage only ships the API .venv, so symlinks pointing back at
    # `/app/apps/workers/.venv/...` would be broken. Copying the real
    # binaries preserves the dist-info shebang (`#!python`) which the API
    # venv's python already satisfies.
    for bin in /app/apps/workers/.venv/bin/*; do \
      [ -e "$bin" ] || continue; \
      name=$(basename "$bin"); \
      [ -e "/app/apps/api/.venv/bin/$name" ] || cp -a "$bin" "/app/apps/api/.venv/bin/$name"; \
    done

# ----- Runtime stage -----
FROM python:3.12-slim AS runtime

# Re-declare ARGs in this stage — they do not persist across FROM boundaries.
# Required so the LABEL block below can interpolate the build-time values.
ARG VERSION
ARG BUILD_DATE
ARG VCS_REF
ARG REPO_NAME=docintel/workers

# Metadata labels (image OCI annotations)
LABEL org.opencontainers.image.title="DocIntel Workers" \
      org.opencontainers.image.description="Enterprise document intelligence async workers" \
      org.opencontainers.image.version=$VERSION \
      org.opencontainers.image.created=$BUILD_DATE \
      org.opencontainers.image.revision=$VCS_REF \
      org.opencontainers.image.authors="DocIntel Team" \
      org.opencontainers.image.vendor="DocIntel" \
      org.opencontainers.image.url="https://github.com/docintel/workers" \
      org.opencontainers.image.source="https://github.com/docintel/workers" \
      org.opencontainers.image.licenses="MIT"

# Security and performance environment variables
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONHASHSEED=random \
    PYTHONIOENCODING=UTF-8 \
    PYTHONPATH=/app \
    APP_ENV=production \
    # NOTE: broker / result backend env vars are deliberately NOT hard-coded
    # here. Local `make worker-dev` runs the worker on the host loopback, so
    # `localhost` works there, but in-container workers need the in-network
    # `redis://redis:6379/0`. The `APP_CELERY_*` variables (read by the
    # worker code at startup) are injected via `docker-compose.yml` /
    # `.env` instead.
    WORKER_CONCURRENCY=4 \
    WORKER_PREFETCH_MULTIPLIER=4 \
    WORKER_MAX_TASKS_PER_CHILD=1000 \
    WORKER_TASK_TIME_LIMIT=3600 \
    WORKER_TASK_SOFT_TIME_LIMIT=3000

# Create non-root user with specific UID/GID for consistent permissions
RUN groupadd -r -g 1001 docintel && \
    useradd -r -u 1001 -g docintel -m -s /sbin/nologin -c "DocIntel Workers" docintel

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

# Rewrite shim shebangs so `celery` (and any other entry-point) finds the
# python interpreter inside this image. The API venv was generated at
# /app/apps/api/.venv whose shims hard-code that absolute path; this image
# ships the venv at /app/.venv, so the original shebang is broken. Rewriting
# in-place is safe because the venv is read-only-by-convention at runtime.
# Done on the runtime python (not the python:3.12-slim one) so the binary
# links to the right libc.
RUN sed -i 's|^#!.*/app/apps/api/.venv/bin/python|#!/app/.venv/bin/python|' /app/.venv/bin/* 2>/dev/null || true

# Create necessary directories with proper permissions
RUN mkdir -p /app/tmp /app/logs /app/worker_data && \
    chown -R docintel:docintel /app/tmp /app/logs /app/worker_data

# Set PATH and security contexts
ENV PATH="/app/.venv/bin:${PATH}"
ENV PYTHONUNBUFFERED=1

# Switch to non-root user
USER docintel

# Expose monitoring port
EXPOSE 9804

# Worker health is checked through Celery's control channel. This verifies that
# the process is alive, connected to the broker, and able to answer commands;
# no HTTP server is started by the worker image.
HEALTHCHECK --interval=30s --timeout=10s --start-period=40s --retries=3 \
    CMD celery -A docintel_workers.celery_app inspect ping --destination "celery@$(hostname)" --timeout 5 >/dev/null || exit 1

# Signal handling and graceful shutdown
STOPSIGNAL SIGTERM

# Use tini for proper signal handling and zombie process reaping
ENTRYPOINT ["/usr/bin/tini", "--", "python", "-m", "celery"]

# Production-optimized Celery worker configuration
# Command can be overridden for different worker types (default, heavy, scheduled)
CMD ["-A", "docintel_workers.celery_app", \
     "worker", \
     "--loglevel=info", \
     "--concurrency=4", \
     "--prefetch-multiplier=1", \
     "--max-tasks-per-child=1000", \
     "--time-limit=3600", \
     "--soft-time-limit=3000", \
     "-Q", "default,ingest,knowledge,connectors,webhooks,notifications,evals,maintenance", \
     "--hostname=celery@%h", \
     "--pidfile=/tmp/worker.pid"]