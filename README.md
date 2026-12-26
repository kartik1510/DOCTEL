# DocIntel — Enterprise Knowledge Operating System for Engineering Teams

> **Version:** 1.0 Release Candidate 1
> **Status:** Feature-complete. Open-source ready.
> **License:** Apache-2.0

DocIntel is an **enterprise-grade AI knowledge layer** for software engineering teams. It
unifies internal documents, code discussions, ticketing, and chat into a single, secure,
auditable RAG surface that engineering organizations can use to ship faster with less context
loss.

> Looking for the v1.0 documentation? See [`docs/rc1/`](./docs/rc1/).
> Source-of-truth technical specs live in [`phases/`](./phases/).

## What you get

* **AI chat with citations** — grounded answers over your org's documents, code, issues,
  Slack threads, and tickets.
* **MCP-native** — exposes its tools to Claude Desktop, IDE plugins, and any
  Model-Context-Protocol client.
* **5 first-class connectors** — GitHub, Google Drive, Slack, Jira, Confluence.
* **AI agent framework** — multi-step, policy-gated, approval-aware agent workflows.
* **Enterprise security** — SSO (OIDC, SAML), SCIM, RBAC, RLS, audit log, encryption at
  rest and in transit, customer-managed keys.
* **Operational excellence** — Helm chart, ArgoCD, Terraform, Prometheus, Grafana, Tempo,
  Loki, Langfuse.

## Quick links

| Document | Location |
|---|---|
| **Overview** | [`docs/rc1/README.md`](./docs/rc1/README.md) |
| Architecture | [`docs/rc1/architecture/system-architecture.md`](./docs/rc1/architecture/system-architecture.md) |
| System design | [`docs/rc1/architecture/system-design.md`](./docs/rc1/architecture/system-design.md) |
| API reference | [`docs/rc1/api/api-reference.md`](./docs/rc1/api/api-reference.md) |
| Deployment | [`docs/rc1/deployment.md`](./docs/rc1/deployment.md) |
| Contributing | [`docs/rc1/contributing.md`](./docs/rc1/contributing.md) |
| Security | [`docs/rc1/security.md`](./docs/rc1/security.md) |
| Changelog | [`docs/rc1/changelog.md`](./docs/rc1/changelog.md) |
| Release notes | [`docs/rc1/release-notes.md`](./docs/rc1/release-notes.md) |
| Roadmap | [`docs/rc1/roadmap.md`](./docs/rc1/roadmap.md) |
| Diagrams | [`docs/diagrams/`](./docs/diagrams/) |
| Onboarding | [`docs/onboarding/`](./docs/onboarding/) |
| Workflows | [`docs/workflows/`](./docs/workflows/) |
| Demo data | [`docs/demos/`](./docs/demos/) |
| ADRs | [`docs/adr/`](./docs/adr/) |

## Repository layout

```
docintel/
├── apps/
│   ├── api/             FastAPI modular monolith
│   ├── web/             Next.js 14 frontend
│   ├── workers/         Celery worker pool
│   └── mcp_server/      Inbound MCP server
├── packages/
│   ├── shared_types/    Cross-language DTOs
│   ├── sdk_python/      Python SDK
│   ├── sdk_ts/          TypeScript SDK
│   ├── prompts/         Versioned prompt templates
│   ├── eval/            Golden set + Ragas/DeepEval
│   └── mcp-client/      stdio ↔ HTTPS bridge
├── infra/
│   ├── terraform/       Cloud resources (env modules)
│   ├── helm/            K8s charts
│   ├── argocd/          GitOps apps
│   ├── docker/          Shared base images
│   ├── k8s/             Kustomize overlays
│   └── observability/   Grafana, Prometheus, OTel
├── docs/                All documentation
├── scripts/             Local bootstrap
├── .github/workflows/   CI pipelines
└── Makefile             Dev entrypoint
```

## Quick start

Everything runs in Docker. You need Docker and Docker Compose; no host Python or
Node toolchain is required to run the stack.

```bash
git clone https://github.com/docintel/docintel.git
cd docintel
cp .env.example .env      # defaults work out of the box for local dev
make up                   # builds + starts the full stack, applies migrations
```

`make up` brings up Postgres, Redis, MinIO, the API, the web app and the Celery
worker/beat, then runs `alembic upgrade head`. First run builds images and takes
a few minutes.

Open <http://localhost:3000> for the UI and <http://localhost:8000/docs> for the
API reference. Sign up with any email address — accounts are provisioned
automatically in local mode, and each new account gets its own organization and
a default workspace.

Optional: to enable AI answers and the Google Drive connector, add real
credentials to `~/.config/docintel/secrets.env` (see
[`docs/onboarding/quickstart.md`](./docs/onboarding/quickstart.md)). The app runs
without them; AI features report that no provider is configured rather than
failing.

Useful targets:

```bash
make ps                   # service status
make logs                 # tail logs for the whole stack
make down                 # stop the stack
make down-v               # stop and delete all local data
```

If you prefer to run the API or web app on the host against the containerised
infrastructure, use `make api-dev`, `make web-dev` and `make worker-dev`.

## Engineering principles

1. **Trust is the spine.** Every output carries provenance.
2. **Idempotency by default.** Every write accepts an `Idempotency-Key`.
3. **Failure is contained.** Modules fail closed; workers DLQ; tenants isolate.
4. **Pluggability where it matters.** LLM, embedding, vector, OCR, queue all behind ports.
5. **Observability is built-in.** OTel + structured logs + Langfuse on every code path.
6. **Async-first.** Heavy work runs in workers; API is fast and slim.
7. **Schema is the contract.** Pydantic + OpenAPI + Alembic migrations.

## Sprint status

| Sprint | Title | Status |
|---|---|---|
| 0–17 | Foundation → Feature-complete | Done |
| RC1 | Code Quality, Documentation & Product Polish | Done |
| GA | v1.0.0 | Planned 2026-Q3 |

## License

Apache-2.0. See [`LICENSE`](./LICENSE).