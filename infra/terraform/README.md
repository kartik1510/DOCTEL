# DocIntel — Terraform IaC

Per MTS §10 (Deployment) and ADR-0014/0015.

## Sprint 0 status

Skeleton only. Module layout is decided; concrete Terraform code lands in Sprint 11+ as we move toward staging.

## Module layout (planned)

```
infra/terraform/
├── modules/
│   ├── network/         # VPC, subnets, NAT, IGW
│   ├── eks/             # EKS cluster + node groups + Karpenter
│   ├── rds/             # RDS Multi-AZ Postgres + pgvector
│   ├── elasticache/     # Redis 7 cluster
│   ├── s3/              # S3 buckets + lifecycle
│   ├── kms/             # KMS CMKs per tenant tier
│   ├── secrets/         # Secrets Manager refs
│   ├── argocd/          # Argo CD apps
│   ├── flagger/         # Progressive delivery
│   ├── monitoring/      # Prometheus + Grafana + Loki + Tempo
│   └── langfuse/        # LLM tracing
└── envs/
    ├── dev/
    ├── staging/
    └── prod/
```

## Conventions

- Module versions pinned.
- Remote state in S3 + DynamoDB lock.
- `terraform plan` in CI on PR; `terraform apply` gated on merge to main.

## Sprint 0 TODO

- [ ] Implement `modules/network` (dev env).
- [ ] Implement `modules/rds` (dev env).
- [ ] Wire Argo CD bootstrap.