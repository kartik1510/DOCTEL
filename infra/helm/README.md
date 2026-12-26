# DocIntel — Helm Charts

Per MTS §10 (Deployment) and ADR-0014.

## Sprint 0 status

Skeleton only. Charts land in Sprint 11+ as we move toward staging.

## Charts (planned)

```
infra/helm/
├── api/                 # FastAPI monolith deployment + service + ingress
├── worker/              # Celery worker deployment + HPA + KEDA
├── beat/                # Celery beat deployment + leader election
├── mcp-server/          # Inbound MCP server
├── web/                 # Next.js
├── redis/               # Sentinel/cluster (managed or self-host)
├── postgres/            # Optional self-host (managed preferred)
├── prometheus/          # Metrics
├── grafana/             # Dashboards
├── loki/                # Logs
└── tempo/               # Traces
```

## Conventions

- Each chart uses `values.yaml` for env-specific overrides.
- KEDA `ScaledObject` per worker queue (Celery Redis list).
- PodDisruptionBudget for HA.
- NetworkPolicy deny-all default + per-namespace allow.
- PodSecurityStandards: `restricted`.

## Sprint 0 TODO

- [ ] `api` chart with health probes, HPA, PDB.
- [ ] `worker` chart with KEDA on Celery queue.
- [ ] `beat` chart with leader election.