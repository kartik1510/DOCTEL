"""Regression tests for the local OpenTelemetry Collector config.

The Antigravity audit flagged that the collector's healthcheck used
``curl`` inside a distroless image and that the ``health_check``
extension was never enabled, so the health endpoint on TCP/13133
silently failed. These tests pin the relevant fields so any future
config edit that regresses those will fail CI.
"""

from __future__ import annotations

from pathlib import Path

import yaml


CONFIG_PATH = Path(__file__).parent / "otel-collector-config.yaml"


def _load_config() -> dict:
    """Parse the YAML config; tests assume the file is valid YAML."""
    return yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))


def test_health_check_extension_is_enabled() -> None:
    """The ``health_check`` extension must be present in the config.

    Without it, the collector never listens on TCP/13133 and the
    external liveness probe (Prometheus blackbox, k8s readiness)
    gets a connection refused error.
    """
    config = _load_config()
    assert "health_check" in config.get("extensions", {}), (
        "health_check extension is missing — Prometheus blackbox / "
        "k8s readiness probes cannot scrape /status"
    )


def test_health_check_extension_is_listed_in_service() -> None:
    """The extension must be wired into ``service.extensions``."""
    config = _load_config()
    service = config.get("service", {})
    extensions = service.get("extensions", [])
    assert "health_check" in extensions, (
        "service.extensions does not include health_check — the "
        "extension is defined but never started"
    )


def test_health_check_endpoint_is_bound_on_13133() -> None:
    """The health endpoint must bind to localhost:13133 (the otel default)."""
    config = _load_config()
    health_check = config["extensions"]["health_check"]
    endpoint = health_check.get("endpoint", "")
    assert "13133" in endpoint, (
        f"health_check endpoint is {endpoint!r}, expected 13133 for "
        "compatibility with docker-compose port mapping"
    )


def test_otlp_receivers_are_defined() -> None:
    """The OTLP gRPC and HTTP receivers must still be present."""
    config = _load_config()
    receivers = config.get("receivers", {}).get("otlp", {}).get("protocols", {})
    assert "grpc" in receivers, "OTLP gRPC receiver missing"
    assert "http" in receivers, "OTLP HTTP receiver missing"
    assert "4317" in receivers["grpc"]["endpoint"]
    assert "4318" in receivers["http"]["endpoint"]


def test_all_pipelines_include_otlp_receiver() -> None:
    """Traces, metrics, and logs must all consume the OTLP receiver."""
    config = _load_config()
    pipelines = config.get("service", {}).get("pipelines", {})
    for name in ("traces", "metrics", "logs"):
        assert "otlp" in pipelines.get(name, {}).get("receivers", []), (
            f"pipeline {name!r} does not include the OTLP receiver"
        )
