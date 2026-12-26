# DocIntel — AGENTS.md

The operating manual for engineers working on this codebase. Companion to the Master Technical Specification (MTS).

## What this is

DocIntel is an enterprise knowledge layer for software engineering teams. The Master Technical Specification (MTS) in `/phases/phase-9-MTS.md` is the source of truth. This file is the day-to-day operating manual.

## TL;DR — how to do anything

| Task | Command |
|---|---|
| Bootstrap from zero | `./scripts/bootstrap.sh` |
| Bring up local stack | `make up` |
| Run API locally | `make api-dev` |
| Run web locally | `make web-dev` |
| Run worker locally | `make worker-dev` |
| Run all tests | `make test` |
| Lint + typecheck | `make lint` |
| Format code | `make fmt` |
| Generate a DB migration | `make db-revision m="add users"` |
| Generate OpenAPI | `make openapi` |
| CI pipeline locally | `make ci` |

## Architecture (one-paragraph mental model)

A single FastAPI monolith (`apps/api`) with 16 bounded-context modules + a cross-cutting `kernel`. Heavy async work runs in `apps/workers` (Celery on Redis, KEDA-scaled). The frontend is `apps/web` (Next.js 14 App Router). The inbound MCP server lives in `apps/mcp_server`. All five deployable units share Postgres + Redis + S3. Every multi-tenant table has `org_id` + RLS; every connection sets `app.tenant_id`.

## Engineering rules (MTS §6)

1. **No secret in code, env files, container images, or logs.** Ever.
2. **No DB write without `org_id` + RLS assertion.** The kernel refuses a connection if GUC cannot be set.
3. **No public method without permission check.** Use `rbac.require(...)`.
4. **No raw prompts/completions in logs.** PII scrubber applied at log boundary.
5. **All writes accept `Idempotency-Key`** for 24h dedup.
6. **Every async path goes through Celery** with `acks_late=True`.
7. **All public routes emit OTel spans** with `request_id` propagated.
8. **Every state-changing action writes to `audit_log`.**
9. **Errors map to RFC 7807** at the API boundary; workers log + DLQ.
10. **LLM calls go through the AI facade** with Langfuse capture.

## Module conventions (MTS §3, §6.1)

- Module path: `apps/api/src/docintel_api/modules/<module>/{routes,services,models,schemas,tests}/`
- One folder per bounded context.
- Public service functions exposed via `services/<service>.py`.
- Routes never import other modules' DB models — they go through the module's public service interface.

## Pull request checklist

- [ ] No secrets in code (gitleaks passes)
- [ ] Tests added/updated
- [ ] OpenAPI updated (if route added/changed)
- [ ] No DB write without `org_id` + RLS
- [ ] All async paths via Celery
- [ ] OTel spans added
- [ ] Errors map to RFC 7807
- [ ] Idempotency-Key supported
- [ ] Permission check on every protected resource
- [ ] Audit emit on state change
- [ ] Coverage ≥ 80% on changed services

## Where to find what

| Topic | Where |
|---|---|
| Product scope | `/phases/phase-2-definition.md` |
| Tech decisions | `/docs/adr/` |
| Database schema | `/phases/phase-4-database.md` |
| Workflows | `/phases/phase-5-workflows.md` |
| API contracts | `/phases/phase-7-api.md` |
| AI internals | `/phases/phase-8-ai.md` |
| Master spec | `/phases/phase-9-MTS.md` |
| Runbooks | `/docs/runbooks/` |
| Threat model | `/docs/security/` |

## When you get stuck

1. Read the relevant MTS section first.
2. Check `docs/adr/` for the why behind the decision.
3. Find a similar module and copy the pattern.
4. If you think the design is wrong, **stop**, write up the issue, propose the smallest fix, and wait for review. Do not silently change the design.

## How to add a dependency

- **Python**: `cd apps/api && poetry add <package>`. Then update root `pyproject.toml` if it's a workspace-wide tool.
- **Node**: `cd apps/web && pnpm add <package>`.

Every dependency must be justified in the PR description (why is it needed? what's the alternative?).

## How to write an ADR

```bash
# Create docs/adr/NNNN-title.md using the template at docs/adr/0000-template.md
```

ADRs are immutable once merged. Update them with new ADRs that supersede.