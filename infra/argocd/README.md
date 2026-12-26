# DocIntel — Argo CD Applications

Per MTS §10 (Deployment) and ADR-0014/0015.

## Sprint 0 status

Skeleton only. Applications defined as we onboard charts in Sprint 11+.

## Applications (planned)

```
infra/argocd/
├── apps/
│   ├── api.yaml                 # → infra/helm/api
│   ├── worker.yaml              # → infra/helm/worker
│   ├── beat.yaml                # → infra/helm/beat
│   ├── mcp-server.yaml          # → infra/helm/mcp-server
│   ├── web.yaml                 # → infra/helm/web
│   ├── monitoring.yaml          # → infra/helm/{prometheus,grafana,loki,tempo}
│   └── langfuse.yaml            # → infra/helm/langfuse
├── app-projects/
│   ├── docintel-prod.yaml
│   └── docintel-staging.yaml
└── README.md
```

## Conventions

- One Argo CD Application per service.
- Sync policy: `automated` for dev, `prune: false` for prod.
- Flagger `Canary` resources for progressive delivery on prod.