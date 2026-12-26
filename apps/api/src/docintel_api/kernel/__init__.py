"""Kernel — cross-cutting infra primitives.

Provides:
- settings (env-driven pydantic config)
- log (structured JSON)
- errors (AppError hierarchy → RFC 7807)
- audit (immutable log emitter)
- security (JWT + permission decorator)
- middleware (request-id, idempotency, rate-limit)
- telemetry (OpenTelemetry setup)
- health (liveness, readiness, deep health)
- db (SQLAlchemy session + tenant GUC)
- redis (cache + queue + pubsub client)
- s3 (boto3 client + presigning)

Per MTS §3.1 (kernel module), §6 (engineering rules), and §8 (observability).
"""

# Patch the stdlib `uuid` module with our uuid7 implementation (RFC 9562).
# This lets us write `default=uuid.uuid7` in model definitions cleanly.
from docintel_api.kernel.util import uuid7 as _uuid7_patch

_uuid7_patch.monkeypatch_uuid_module()

from docintel_api.kernel.settings import Settings, get_settings

__all__ = ["Settings", "get_settings"]


def get_kernel_summary() -> dict[str, str]:
    """Lightweight summary used by /healthz — returns sub-package versions."""
    return {
        "kernel": "1.0.0",
        "spec": "MTS v1.0",
    }