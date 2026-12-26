#!/usr/bin/env bash
# DocIntel — Bootstrap script for local development.
# Implements MTS Phase 6 §7 (Development Environment).

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# ----- Colors -----
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

info()    { echo -e "${BLUE}>>>${NC} $1"; }
ok()      { echo -e "${GREEN}✓${NC} $1"; }
warn()    { echo -e "${YELLOW}!${NC} $1"; }
err()     { echo -e "${RED}✗${NC} $1"; }

# ----- Pre-flight -----
command -v python3.12 >/dev/null 2>&1 || command -v python3 >/dev/null 2>&1 || {
  err "Python 3.12+ is required"
  exit 1
}
command -v docker >/dev/null 2>&1 || { err "Docker is required"; exit 1; }
command -v pnpm >/dev/null 2>&1 || { err "pnpm is required (npm i -g pnpm@9)"; exit 1; }
command -v poetry >/dev/null 2>&1 || warn "Poetry not found; install from https://python-poetry.org/docs/#installation"

# ----- .env -----
if [[ ! -f .env ]]; then
  info "Creating .env from .env.example"
  cp .env.example .env
  ok ".env created"
else
  ok ".env already exists"
fi

# Make .env vars available to all child processes (Poetry/uvicorn/alembic
# each run from their own subdir, so a project-root .env isn't automatically
# picked up by pydantic-settings' default ``env_file=".env"``).
set -a
# shellcheck disable=SC1091
source ./.env
set +a

# ----- Host data directory (resolved absolute path) -----
# Docker Compose bind-mounts live under DOCINTEL_DATA_ROOT so the project
# tree never enters the Docker build context and we don't trip over host
# file permissions.
#
# Order of precedence:
#   1. DOCINTEL_DATA_ROOT already exported in the shell
#   2. DOCINTEL_DATA_ROOT set in .env (must be non-empty)
#   3. Default: $XDG_DATA_HOME/docintel (or $HOME/.local/share/docintel)
DOCINTEL_DATA_ROOT="${DOCINTEL_DATA_ROOT:-${XDG_DATA_HOME:-$HOME/.local/share}/docintel}"
export DOCINTEL_DATA_ROOT

# Persist the resolved value back into .env so subsequent `docker compose`
# invocations outside this script pick it up. Skip if already identical.
current_in_env="$(grep -E '^DOCINTEL_DATA_ROOT=' .env 2>/dev/null | head -1 || true)"
if [[ "$current_in_env" != "DOCINTEL_DATA_ROOT=${DOCINTEL_DATA_ROOT}" ]]; then
  if [[ -n "$current_in_env" ]]; then
    # Replace existing line in place.
    tmp_env="$(mktemp)"
    grep -v '^DOCINTEL_DATA_ROOT=' .env > "$tmp_env" || true
    printf 'DOCINTEL_DATA_ROOT=%s\n' "$DOCINTEL_DATA_ROOT" >> "$tmp_env"
    mv "$tmp_env" .env
  else
    printf '\nDOCINTEL_DATA_ROOT=%s\n' "$DOCINTEL_DATA_ROOT" >> .env
  fi
  info "Wrote DOCINTEL_DATA_ROOT=${DOCINTEL_DATA_ROOT} to .env"
fi

info "Host data root: ${DOCINTEL_DATA_ROOT}"
for sub in postgres redis minio prometheus grafana otel-collector; do
  mkdir -p "${DOCINTEL_DATA_ROOT}/${sub}"
done
# Belt-and-suspenders: make sure the invoking user can read/write everything
# we just created. Containers will chown their files internally.
# Note: chmod failures (e.g. files owned by a service user inside a running
# container) are deliberately tolerated — `set -e` would otherwise abort
# bootstrap on a non-critical warning.
chmod -R u+rwX "${DOCINTEL_DATA_ROOT}" 2>/dev/null || true
ok "Host data root ready"

# One-time migration: if a legacy in-tree ./data/ exists, copy its contents
# into the new location so existing postgres/redis data survives the upgrade.
# Skipped silently if the source directory isn't readable (e.g. owned by
# another user from a previous Docker run with a different host UID).
if [[ -d ./data ]]; then
  for sub in postgres redis minio prometheus grafana otel-collector; do
    if [[ -d "./data/${sub}" && -r "./data/${sub}" && ! -f "${DOCINTEL_DATA_ROOT}/${sub}/.migrated" ]]; then
      info "Migrating existing ./data/${sub} → ${DOCINTEL_DATA_ROOT}/${sub}"
      # rsync handles cross-device copies; fall back to cp if rsync absent.
      if command -v rsync >/dev/null 2>&1; then
        if rsync -a "./data/${sub}/" "${DOCINTEL_DATA_ROOT}/${sub}/" 2>/dev/null; then
          : > "${DOCINTEL_DATA_ROOT}/${sub}/.migrated"
        else
          warn "./data/${sub} not fully readable; skipping migration (will start with empty state)"
        fi
      else
        if cp -a "./data/${sub}/." "${DOCINTEL_DATA_ROOT}/${sub}/" 2>/dev/null; then
          : > "${DOCINTEL_DATA_ROOT}/${sub}/.migrated"
        else
          warn "./data/${sub} not fully readable; skipping migration (will start with empty state)"
        fi
      fi
    fi
  done
fi

# ----- Python deps -----
# OCR (paddlepaddle / paddleocr) is heavy and only required for a subset of
# workloads. Default install is "main" only — workers boot without paddle
# and the OcrEngine degrades to a benign no-op. Opt in with
# `DOCINTEL_INSTALL_OCR=1 ./scripts/bootstrap.sh` or `make install-ocr`.
DOCINTEL_INSTALL_OCR="${DOCINTEL_INSTALL_OCR:-}"
if [[ -n "$DOCINTEL_INSTALL_OCR" ]]; then
  OCR_EXTRAS="--extras ocr"
  info "OCR extras ENABLED (DOCINTEL_INSTALL_OCR=1) — installing paddlepaddle/paddleocr"
else
  OCR_EXTRAS=""
  warn "OCR extras NOT installed — set DOCINTEL_INSTALL_OCR=1 to add paddlepaddle/paddleocr"
  warn "  Workers will still start, but image OCR and scanned-PDF OCR will be no-ops."
fi

if command -v poetry >/dev/null 2>&1; then
  info "Installing Python deps (api)"
  (cd apps/api && poetry install --no-interaction --all-extras $OCR_EXTRAS)
  ok "API deps installed"

  info "Installing Python deps (workers)"
  (cd apps/workers && poetry install --no-interaction --all-extras $OCR_EXTRAS)
  ok "Worker deps installed"

  info "Installing Python deps (mcp_server)"
  (cd apps/mcp_server && poetry install --no-interaction --all-extras)
  ok "MCP server deps installed"
fi

# ----- Node deps -----
info "Installing Node deps"
pnpm install
ok "Node deps installed"

# ----- Pre-commit -----
# pre-commit requires a git working tree; skip silently if the project isn't
# a git checkout (e.g. an extracted tarball). The pre-commit step is purely a
# dev-convenience — it has no bearing on the runtime stack below.
if command -v poetry >/dev/null 2>&1 && [[ -f .pre-commit-config.yaml ]]; then
  if [[ -d .git ]]; then
    info "Installing pre-commit hooks"
    if (cd apps/api && poetry run pre-commit install); then
      ok "Pre-commit hooks installed"
    else
      warn "pre-commit install failed (continuing — non-blocking)"
    fi
  else
    warn "Skipping pre-commit install (no .git directory; bootstrap tarball?)"
  fi
fi

# ----- Docker stack -----
info "Starting local stack"
docker compose up -d
ok "Stack started"

info "Waiting for Postgres to be ready..."
for i in {1..30}; do
  if docker compose exec -T postgres pg_isready -U docintel -d docintel_dev >/dev/null 2>&1; then
    ok "Postgres is ready"
    break
  fi
  sleep 2
  if [[ $i -eq 30 ]]; then
    err "Postgres did not become ready in 60s"
    exit 1
  fi
done

# Ensure Postgres has the extensions and roles the Alembic migrations expect.
# Idempotent (CREATE EXTENSION IF NOT EXISTS / DO $$ ... duplicate_object) so
# re-running bootstrap on an unclean DB is safe.
info "Ensuring Postgres extensions and roles are present"
POSTGRES_EXTENSIONS_SQL='CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS btree_gin;
CREATE EXTENSION IF NOT EXISTS btree_gist;
CREATE EXTENSION IF NOT EXISTS fuzzystrmatch;
CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS citext;
DO $svc_role$ BEGIN CREATE ROLE service_role NOLOGIN BYPASSRLS;
EXCEPTION WHEN duplicate_object THEN NULL; END $svc_role$;
DO $svc_acct$ BEGIN CREATE ROLE service_account NOLOGIN BYPASSRLS;
EXCEPTION WHEN duplicate_object THEN NULL; END $svc_acct$;'

if docker compose exec -T postgres psql -v ON_ERROR_STOP=1 -U docintel -d docintel_dev >/dev/null 2>&1 <<SQL
${POSTGRES_EXTENSIONS_SQL}
SQL
then
  ok "Postgres extensions and roles ready"
else
  err "Failed to install Postgres extensions/roles"
  exit 1
fi

# ----- Migrations -----
if command -v poetry >/dev/null 2>&1; then
  info "Applying Alembic migrations"
  (cd apps/api && poetry run alembic upgrade head)
  ok "Migrations applied"
fi

info "Bootstrap complete."
echo ""
ok "Run 'make test' to verify the install"
ok "Run 'make api-dev' to start the API"
ok "Run 'make web-dev' to start the frontend"
ok "Run 'make worker-dev' to start a Celery worker"
