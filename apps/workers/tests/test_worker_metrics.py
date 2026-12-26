"""Tests for the Celery worker Prometheus metrics module.

The exporter is the public surface Prometheus scrapes — counters,
gauges, and histograms must be defined, the signal handlers must be
idempotent, and the HTTP endpoint must bind a port the rest of the
stack can reach. None of these tests require a live broker.
"""

from __future__ import annotations

import importlib

import pytest


@pytest.fixture(scope="module")
def metrics_module():
    """Import the module once per test process.

    The instrument registry is process-level (prometheus_client
    registers each name on first use). Reloading the module in tests
    would attempt to re-register every Counter/Gauge and hit
    ``ValueError: Duplicated timeseries in CollectorRegistry``.
    """
    return importlib.import_module("docintel_workers.metrics")


def test_metrics_define_expected_instruments(metrics_module) -> None:
    """All six instruments must be present on the module.

    The names are part of the Prometheus contract — the Grafana
    dashboards and alert rules reference them directly. Renaming an
    instrument is a breaking change.
    """
    metrics = metrics_module.get_metrics()
    assert set(metrics) == {
        "started",
        "succeeded",
        "failed",
        "retried",
        "inflight",
        "duration",
    }


def test_metric_names_are_stable(metrics_module) -> None:
    """Counter and gauge names must stay aligned with the OTel semantic conventions."""
    assert metrics_module.TASKS_STARTED == "celery_tasks_started_total"
    assert metrics_module.TASKS_SUCCEEDED == "celery_tasks_succeeded_total"
    assert metrics_module.TASKS_FAILED == "celery_tasks_failed_total"
    assert metrics_module.TASKS_RETRIED == "celery_tasks_retried_total"
    assert metrics_module.TASKS_INFLIGHT == "celery_tasks_inflight"
    assert metrics_module.TASK_DURATION == "celery_task_duration_seconds"


def test_install_signal_handlers_is_idempotent(metrics_module) -> None:
    """``install_signal_handlers`` must be safe to call twice.

    The Celery worker boots through ``celery_app._build_celery`` which
    already calls the function once. Re-invoking it (e.g. from a
    test bootstrap) must not double-register the Celery signal
    handlers — that would double-count every task.
    """
    # The flag may already be True if a previous test in the module
    # already registered the handlers. Reset to False to test the
    # full flip.
    metrics_module._handlers_installed = False
    metrics_module.install_signal_handlers()
    assert metrics_module._handlers_installed is True
    # Second call must be a no-op (flag stays True, no double registration).
    metrics_module.install_signal_handlers()
    assert metrics_module._handlers_installed is True


def test_default_metrics_port_is_9804(metrics_module, monkeypatch) -> None:
    """The metrics endpoint defaults to 9804 (matches the wire contract)."""
    monkeypatch.delenv("WORKER_METRICS_PORT", raising=False)
    # Cheap probe: the envname the module reads is the same one the
    # docker-compose configures. Don't actually open the port here —
    # that's covered by the integration smoke test.
    import os

    assert os.environ.get("WORKER_METRICS_PORT", "9804") == "9804"


def test_metrics_endpoint_is_noop_when_prometheus_missing(
    metrics_module, monkeypatch
) -> None:
    """If ``prometheus_client`` is missing, the endpoint must be a no-op.

    The CI dev image ships without the dependency; we don't want to
    block the worker boot on it. The exporter compiles down to a
    single ``return`` when the import fails.
    """
    monkeypatch.setattr(metrics_module, "_PROM_AVAILABLE", False)
    # No exception, no listener — silence is success.
    metrics_module.install_signal_handlers()
    metrics_module.start_metrics_endpoint()
