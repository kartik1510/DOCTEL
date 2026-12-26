"""Celery worker Prometheus metrics.

Exposes an HTTP endpoint on ``WORKER_METRICS_PORT`` (default 9804) that
serves the standard Celery worker counters in the Prometheus text
exposition format. The endpoint is consumed by the local Prometheus
(see ``infra/docker/prometheus.yml``) and by the on-prem scraper that
pages on ``celery_tasks_failed_total`` rate spikes.

Why a module instead of a sidecar:

* The Celery worker process already has every signal we need to count
  tasks — wiring counters in-process avoids the second-binary / RPC
  indirection that ``celery-exporter`` adds.
* The OTel collector already aggregates the OTel signals for traces
  and spans; Prometheus only owns the *runtime* counts (in-flight,
  succeeded, failed, retried) which are not exposed via OTel.
* The port is bound on the worker's loopback. The docker-compose
  ``worker`` service then exposes that port to the in-network
  Prometheus scrape target.

The endpoint is started from the worker entrypoint (see
``celery_app.start_metrics_endpoint``) only when ``APP_TELEMETRY_ENABLED``
is true so the unit tests don't open a TCP listener they don't need.
"""

from __future__ import annotations

import os
from typing import Any

# ``prometheus_client`` transitively pulls in ``http.server``; importing
# it lazily means tests that don't exercise metrics don't pay the cost.
try:
    from prometheus_client import (
        CONTENT_TYPE_LATEST,
        Counter,
        Gauge,
        Histogram,
        generate_latest,
        start_http_server,
    )
    _PROM_AVAILABLE = True
except ImportError:  # pragma: no cover — only seen on broken installs.
    _PROM_AVAILABLE = False


# ----- Metric definitions -----
# Keep names aligned with the OTel ``task_*`` semantic conventions so a
# future migration to a single backend stays mechanical.

TASKS_STARTED = "celery_tasks_started_total"
TASKS_SUCCEEDED = "celery_tasks_succeeded_total"
TASKS_FAILED = "celery_tasks_failed_total"
TASKS_RETRIED = "celery_tasks_retried_total"
TASKS_INFLIGHT = "celery_tasks_inflight"
TASK_DURATION = "celery_task_duration_seconds"


def _build_metrics() -> dict[str, Any]:
    """Initialise the metric instruments once per process.

    The instruments are eagerly created at module import (when
    ``prometheus_client`` is available) so the Celery signal handlers
    can reference them by name without re-registering. Re-registering
    the same metric name in the same process raises
    ``ValueError: Duplicated timeseries`` from the global registry.
    """
    if not _PROM_AVAILABLE:
        return {}
    return {
        "started": Counter(
            TASKS_STARTED,
            "Number of Celery tasks that have started executing.",
            ["task_name"],
        ),
        "succeeded": Counter(
            TASKS_SUCCEEDED,
            "Number of Celery tasks that completed successfully.",
            ["task_name"],
        ),
        "failed": Counter(
            TASKS_FAILED,
            "Number of Celery tasks that raised an exception.",
            ["task_name", "exception"],
        ),
        "retried": Counter(
            TASKS_RETRIED,
            "Number of Celery tasks that triggered a retry.",
            ["task_name"],
        ),
        "inflight": Gauge(
            TASKS_INFLIGHT,
            "Number of Celery tasks currently executing.",
            ["task_name"],
        ),
        "duration": Histogram(
            TASK_DURATION,
            "End-to-end latency of Celery task execution.",
            ["task_name"],
        ),
    }


# Module-level constant so tests can introspect the same dict the
# signal handlers use.
_metrics: dict[str, Any] = _build_metrics()


def get_metrics() -> dict[str, Any]:
    """Public accessor for the metric instruments.

    The Celery signal handlers attach at module import time; exposing
    the dict this way keeps the public surface small and lets tests
    inspect the live instruments without reaching into a private
    ``_``-named attribute.
    """
    return _metrics


# Module-level flag controls signal-handler registration. Eagerly
# initialised so tests can flip it back to ``False`` before invoking
# ``install_signal_handlers`` a second time.
_handlers_installed = False


def install_signal_handlers() -> None:
    """Hook the Celery signals that track task lifecycle.

    Idempotent: invoking twice is a no-op so the worker entrypoint can
    call this unconditionally without worrying about double registration.
    """
    global _handlers_installed
    if _handlers_installed or not _PROM_AVAILABLE:
        return

    from celery.signals import task_failure, task_postrun, task_prerun, task_retry

    metrics = _metrics

    @task_prerun.connect
    def _on_prerun(task_id: str, task: Any, **_: Any) -> None:
        name = task.name
        metrics["started"].labels(task_name=name).inc()
        metrics["inflight"].labels(task_name=name).inc()

    @task_postrun.connect
    def _on_postrun(task_id: str, task: Any, state: str, **_: Any) -> None:
        name = task.name
        metrics["inflight"].labels(task_name=name).dec()
        if state == "SUCCESS":
            metrics["succeeded"].labels(task_name=name).inc()

    @task_failure.connect
    def _on_failure(task_id: str, exception: BaseException, task: Any = None, **_: Any) -> None:
        name = getattr(task, "name", "unknown")
        metrics["failed"].labels(task_name=name, exception=type(exception).__name__).inc()

    @task_retry.connect
    def _on_retry(task_id: str, request: Any, **_: Any) -> None:
        name = getattr(request, "name", "unknown")
        metrics["retried"].labels(task_name=name).inc()

    _handlers_installed = True


def start_metrics_endpoint() -> None:
    """Start the Prometheus HTTP endpoint on the configured port.

    The port defaults to 9804 (matches the FastAPI metrics convention
    used elsewhere in the stack) and is overridable via
    ``WORKER_METRICS_PORT`` for minimal disruption during local dev.
    """
    if not _PROM_AVAILABLE:
        return
    install_signal_handlers()
    port = int(os.environ.get("WORKER_METRICS_PORT", "9804"))
    # ``start_http_server`` opens a daemon thread that serves
    # ``/metrics`` indefinitely. The Celery worker keeps the main
    # process alive, so we never explicitly tear the server down.
    start_http_server(port)
    # ``textfile`` collector isn't needed — we use the in-process
    # registry directly. The CONTENT_TYPE constant is exported so
    # external scrapers can introspect the format.
    _ = CONTENT_TYPE_LATEST
    _ = generate_latest  # noqa: F841 — kept for test introspection.
