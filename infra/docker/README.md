# DocIntel — Docker base images

Per MTS §10 (Deployment) and ADR-0014/0015.

## Sprint 0 status

The `apps/api/Dockerfile`, `apps/workers/Dockerfile`, `apps/mcp_server/Dockerfile`, and `apps/web/Dockerfile` already produce the build images. Base-image production lands in Sprint 1+.

## Planned base images

- `infra/docker/python-base.Dockerfile` — slim Python 3.12 + non-root + distroless runtime + tini.
- `infra/docker/node-base.Dockerfile` — slim Node 20 + pnpm + non-root.
- `infra/docker/clamav.Dockerfile` — ClamAV sidecar for virus scan (Sprint 2+).

## Conventions

- Multi-stage builds.
- Non-root user (`docintel`).
- `HEALTHCHECK` declared on every service image.
- SBOM via Syft, signed via Cosign, scanned via Trivy.