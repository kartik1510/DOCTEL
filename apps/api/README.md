# DocIntel API

FastAPI monolith implementing the EKOS for Engineering platform. Implements **MTS §2.2** (Service responsibilities) and **MTS §3** (Module Catalog).

## Sprint Status

- **Sprint 0 (this commit):** Foundation only — kernel infra, settings, logging, OpenTelemetry, error model, health endpoints, middleware, base models, Alembic, FastAPI bootstrap.
- **Sprint 1+:** Module-by-module per MTS §3 dependency order.

## Why this exists

Single deployable FastAPI app with 16 bounded-context modules + a cross-cutting `kernel`. Per MTS §1.3 and §6, this is the *core* of the modular monolith. Heavy async work runs in `apps/workers`; this app stays slim and synchronous-friendly.

## Layout

```
apps/api/
├── src/docintel_api/
│   ├── main.py                # FastAPI bootstrap
│   ├── kernel/                # cross-cutting infra (MTS §3.1)
│   │   ├── settings.py        # pydantic-settings config
│   │   ├── log.py             # structured JSON logging
│   │   ├── errors.py          # AppError hierarchy → RFC 7807
│   │   ├── audit.py           # audit emitter
│   │   ├── security.py        # JWT verification, permission decorator
│   │   ├── middleware.py      # request ID, idempotency, rate-limit
│   │   ├── telemetry.py       # OTel setup
│   │   ├── health.py          # /healthz, /readyz, /health
│   │   ├── db/                # SQLAlchemy + Alembic
│   │   ├── redis/             # Redis client
│   │   └── s3/                # boto3 client
│   └── modules/               # bounded contexts (16 — see MTS §3)
├── tests/
│   ├── unit/
│   ├── integration/
│   └── security/
├── alembic/                   # DB migrations
└── pyproject.toml
```

## Which MTS section this implements

- **MTS §2.2** — service responsibilities.
- **MTS §3** — module catalog.
- **MTS §6** — engineering rules (logging, error handling, idempotency).
- **MTS §7** — testing strategy.
- **MTS §8** — observability.
- **Phase 6 §7** — dev environment.

## Running locally

```bash
cd apps/api
poetry install
poetry run uvicorn docintel_api.main:app --reload --port 8000
```

Or with the full Docker stack from the repo root:

```bash
make up
make api-dev  # if running outside docker
```

## Tests

```bash
make test-unit          # unit only
make test-integration   # requires docker-compose stack up
make test-security      # cross-tenant, RBAC
```

## Future sprints

- Sprint 1 — Identity, Orgs, RBAC, Audit modules.
- Sprint 2 — Documents + Ingest (local upload).
- Sprint 3 — Search foundation.
- Sprint 4 — Chat surface.