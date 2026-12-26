"""Regression tests pinning the docker-compose.yml infrastructure shape.

The Antigravity audit flagged several infrastructure findings that
have since landed fixes. These tests inspect the live compose file
and assert the wiring matches what the audit asked for:

* Langfuse must have ``SALT`` and ``ENCRYPTION_KEY`` set so the
  Next.js prepare-server step stops raising
  ``Invalid environment variables: SALT``.
* Langfuse healthcheck must not rely on ``curl`` (the langfuse image
  does not ship it).
* OpenTelemetry Collector must expose port 13133 (the ``health_check``
  extension's HTTP endpoint).
* OpenTelemetry Collector must not use a curl-based healthcheck
  (the contrib image is distroless).
* PostgreSQL exporter must be a service in the compose file so the
  Prometheus postgres scrape target can find it.
* Mock-connectors must not depend on ``stoplight/prism`` (the
  5.15.10 image crashes on startup with the ``isPrimary`` bug).
"""

from __future__ import annotations

from pathlib import Path

import yaml

COMPOSE_PATH = Path(__file__).parent.parent / "docker-compose.yml"


def _load_compose() -> dict:
    """Parse the YAML compose file; tests assume it's valid YAML."""
    return yaml.safe_load(COMPOSE_PATH.read_text(encoding="utf-8"))


def test_langfuse_has_salt_env_var() -> None:
    """Langfuse refuses to boot without ``SALT`` — the env must be set."""
    compose = _load_compose()
    env = compose["services"]["langfuse"]["environment"]
    assert "SALT" in env, "Langfuse SALT env var is missing — service returns 500 on every request"
    assert len(env["SALT"]) >= 32, "Langfuse SALT must be at least 32 hex chars (per Langfuse docs)"


def test_langfuse_has_encryption_key_env_var() -> None:
    """Langfuse encrypts API keys at rest with ``ENCRYPTION_KEY``."""
    compose = _load_compose()
    env = compose["services"]["langfuse"]["environment"]
    assert "ENCRYPTION_KEY" in env, (
        "Langfuse ENCRYPTION_KEY env var is missing — API-key storage at rest will be unavailable"
    )


def test_langfuse_healthcheck_does_not_use_curl() -> None:
    """The langfuse image ships with Node only — no curl binary."""
    compose = _load_compose()
    healthcheck = compose["services"]["langfuse"].get("healthcheck", {})
    test = healthcheck.get("test", [])
    assert "curl" not in test, (
        "Langfuse healthcheck uses curl but the langfuse image "
        "does not ship it — the healthcheck will always fail"
    )


def test_otel_collector_exposes_health_endpoint() -> None:
    """Port 13133 must be exposed so Prometheus / k8s can probe /status."""
    compose = _load_compose()
    ports = compose["services"]["otel-collector"].get("ports", [])
    port_strs = [str(p) for p in ports]
    assert any("13133" in p for p in port_strs), (
        "OpenTelemetry Collector must expose port 13133 for the "
        "health_check extension endpoint"
    )


def test_otel_collector_healthcheck_does_not_use_curl() -> None:
    """The contrib image is distroless — no curl, no wget, no shell."""
    compose = _load_compose()
    healthcheck = compose["services"]["otel-collector"].get("healthcheck", {})
    test = healthcheck.get("test", [])
    assert "curl" not in test, (
        "OpenTelemetry Collector healthcheck uses curl inside a "
        "distroless image — the healthcheck will always fail"
    )
    assert "wget" not in test, "OpenTelemetry Collector healthcheck uses wget but the contrib image is distroless"


def test_postgres_exporter_service_is_defined() -> None:
    """The Prometheus postgres scrape target needs a real service."""
    compose = _load_compose()
    assert "postgres-exporter" in compose["services"], (
        "postgres-exporter service is missing — Prometheus cannot "
        "scrape Postgres metrics for the postgres job"
    )
    exporter = compose["services"]["postgres-exporter"]
    assert "DATA_SOURCE_NAME" in exporter.get("environment", {}), (
        "postgres-exporter requires a DATA_SOURCE_NAME env var"
    )


def test_mock_connectors_does_not_use_prism() -> None:
    """The Prism 5.15.10 image crashes on startup — verify it's gone."""
    compose = _load_compose()
    img = compose["services"]["mock-connectors"].get("image", "")
    assert "prism" not in img.lower(), (
        "mock-connectors still uses stoplight/prism which crashes "
        "with 'isPrimary' bug; replace with a working mock backend"
    )


def test_worker_metrics_port_is_configured() -> None:
    """The worker must enable the Prometheus metrics endpoint."""
    compose = _load_compose()
    env = compose["services"]["worker"].get("environment", {})
    assert env.get("APP_TELEMETRY_ENABLED") == "true", (
        "Worker APP_TELEMETRY_ENABLED must be true to expose the "
        "Prometheus /metrics endpoint"
    )
    assert env.get("WORKER_METRICS_PORT") == "9804", (
        "Worker metrics port must be 9804 to match the Prometheus scrape target"
    )
