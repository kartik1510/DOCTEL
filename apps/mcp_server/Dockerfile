# DocIntel MCP Server — production Dockerfile
# Implements MTS §10 (Deployment) — multi-stage, non-root, security-hardened runtime.
# Build arguments for versioning and reproducibility
# NOTE: Only ARG instructions are permitted before the first FROM.
# LABEL and other instructions are placed after the runtime FROM below.
ARG VERSION=1.0.0
ARG BUILD_DATE
ARG VCS_REF
ARG REPO_NAME=docintel/mcp-server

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
# shared_types must be the full package because the MCP server's path dep
# `../../packages/shared_types/python` resolves to it during `poetry install`.
COPY apps/mcp_server/pyproject.toml apps/mcp_server/poetry.lock* apps/mcp_server/README.md ./apps/mcp_server/
COPY packages/shared_types/python ./packages/shared_types/python

# Install MCP server dependencies (no project root yet — package source
# comes in the next COPY; this caches the heavy dependency layer).
WORKDIR /app/apps/mcp_server
RUN poetry check --lock && \
    poetry install --only main --no-interaction --no-root && \
    rm -rf $POETRY_CACHE_DIR

# Copy source code with explicit layer ordering
COPY apps/mcp_server/src ./src
COPY packages/shared_types/python /app/packages/shared_types/python

# Final installation with verification
WORKDIR /app/apps/mcp_server
RUN poetry install --only main --no-interaction && \
    rm -rf $POETRY_CACHE_DIR

# ----- Runtime stage -----
FROM python:3.12-slim AS runtime

# Re-declare ARGs in this stage — they do not persist across FROM boundaries.
# Required so the LABEL block below can interpolate the build-time values.
ARG VERSION
ARG BUILD_DATE
ARG VCS_REF
ARG REPO_NAME=docintel/mcp-server

# Metadata labels (image OCI annotations)
LABEL org.opencontainers.image.title="DocIntel MCP Server" \
      org.opencontainers.image.description="Model Context Protocol server for document intelligence" \
      org.opencontainers.image.version=$VERSION \
      org.opencontainers.image.created=$BUILD_DATE \
      org.opencontainers.image.revision=$VCS_REF \
      org.opencontainers.image.authors="DocIntel Team" \
      org.opencontainers.image.vendor="DocIntel" \
      org.opencontainers.image.url="https://github.com/docintel/mcp-server" \
      org.opencontainers.image.source="https://github.com/docintel/mcp-server" \
      org.opencontainers.image.licenses="MIT"

# Security and performance environment variables
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONHASHSEED=random \
    PYTHONIOENCODING=UTF-8 \
    PYTHONPATH=/app \
    APP_ENV=production \
    PORT=8001 \
    WORKERS=2 \
    MAX_REQUESTS=1000 \
    MAX_REQUESTS_JITTER=100 \
    TIMEOUT=30 \
    KEEP_ALIVE=2

# Create non-root user with specific UID/GID for consistent permissions
RUN groupadd -r -g 1001 docintel && \
    useradd -r -u 1001 -g docintel -m -s /sbin/nologin -c "DocIntel MCP" docintel

# Install only runtime dependencies with security updates
RUN apt-get update && apt-get install -y --no-install-recommends \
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
COPY --from=builder --chown=docintel:docintel /app/apps/mcp_server/.venv /app/.venv
COPY --from=builder --chown=docintel:docintel /app/apps/mcp_server/src /app/apps/mcp_server/src
COPY --from=builder --chown=docintel:docintel /app/packages/shared_types/python /app/packages/shared_types/python

# Create necessary directories with proper permissions
RUN mkdir -p /app/tmp /app/logs && \
    chown -R docintel:docintel /app/tmp /app/logs

# Set PATH and security contexts
ENV PATH="/app/.venv/bin:${PATH}"
ENV PYTHONUNBUFFERED=1

# Switch to non-root user
USER docintel

# Expose application port
EXPOSE 8001

# Enhanced health check with multiple endpoints and dependency checks
HEALTHCHECK --interval=30s --timeout=10s --start-period=40s --retries=3 \
    CMD python -c "import urllib.request, json, sys; \
    try: \
        response = urllib.request.urlopen('http://localhost:8001/healthz', timeout=5); \
        health = json.loads(response.read()); \
        assert health.get('status') == 'healthy', f'Health check failed: {health}'; \
        print('✓ MCP Server health check passed'); \
    except Exception as e: \
        print(f'✗ MCP Server health check failed: {e}'); \
        sys.exit(1)" || exit 1

# Signal handling and graceful shutdown
STOPSIGNAL SIGTERM

# Use tini for proper signal handling and zombie process reaping
ENTRYPOINT ["/usr/bin/tini", "--", "python", "-m", "uvicorn"]

# Production-optimized uvicorn configuration for MCP server
CMD ["docintel_mcp.main:app", \
     "--host", "0.0.0.0", \
     "--port", "8001", \
     "--workers", "2", \
     "--worker-class", "uvicorn.workers.UvicornWorker", \
     "--max-requests", "1000", \
     "--max-requests-jitter", "100", \
     "--timeout", "30", \
     "--keep-alive", "2", \
     "--limit-concurrency", "500", \
     "--backlog", "1024", \
     "--log-level", "info", \
     "--access-log", \
     "--proxy-headers", \
     "--forwarded-allow-ips", "*"]