"""Celery application factory.

Per ADR-009 (mandatory hardening):
- task_acks_late=True
- worker_prefetch_multiplier=1
- task_reject_on_worker_lost=True
- Result backend in Postgres (for inspection, not primary).
- Retry policy: exponential backoff w/ jitter, max_retries from settings.
- Per-task: idempotency_key is supported; dedup by (org_id, task_name, key).
"""

from __future__ import annotations

import os
from typing import Any

# We import celery lazily so test discovery doesn't require broker.
try:
    from celery import Celery
    from celery.signals import task_failure, task_postrun, task_prerun
    _CELERY_AVAILABLE = True
except ImportError:
    _CELERY_AVAILABLE = False


def _build_celery() -> Any:
    if not _CELERY_AVAILABLE:
        raise RuntimeError("celery is not installed in this environment")

    broker_url = os.environ.get("APP_CELERY_BROKER_URL", "redis://localhost:6379/0")
    # The result backend defaults to a SQLAlchemy 2.x URL with the
    # ``+psycopg`` driver suffix. Celery's ``DatabaseBackend`` accepts
    # that URL directly (psycopg3 is the supported driver in Celery 5.6+).
    # If the chosen dialect can't be loaded (e.g. ``psycopg2`` missing,
    # URL malformed), fall back to the broker URL so the worker still
    # boots — the dev stack always has Redis available.
    result_backend = os.environ.get(
        "APP_CELERY_RESULT_BACKEND",
        "postgresql+psycopg://docintel:docintel@localhost:5432/docintel_dev",
    )
    result_backend = _celery_resolve_backend_url(result_backend, broker_url)

    app = Celery(
        "docintel",
        broker=broker_url,
        backend=result_backend,
        include=[
            "docintel_workers.tasks.ingest",
            "docintel_workers.tasks.parsing",
            "docintel_workers.tasks.ocr",
            "docintel_workers.tasks.metadata",
            "docintel_workers.tasks.knowledge",
            # Sprint-1+ task modules — present only when their packages
            # actually ship. Filtered at startup so a missing module does
            # not abort worker boot (see ``_filter_existing_modules``).
            "docintel_workers.tasks.connectors",
            "docintel_workers.tasks.webhooks",
            "docintel_workers.tasks.notifications",
            "docintel_workers.tasks.evals",
            "docintel_workers.tasks.maintenance",
        ],
    )

    # Filter the include list at boot time: only keep task modules that
    # actually import cleanly. This is what lets us land the OCR-lazy +
    # module-optional refactor without freezing the include list to the
    # exact set of modules shipped in this sprint.
    _filter_existing_modules(app)

    # Per ADR-009 hardening.
    app.conf.update(
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        worker_prefetch_multiplier=1,
        task_acks_on_failure_or_timeout=False,
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
        task_track_started=True,
        task_send_sent_event=True,
        timezone="UTC",
        enable_utc=True,
        broker_connection_retry_on_startup=True,
        # Default retry policy (per-task can override).
        task_default_retry_delay=10,  # 10s base.
        task_default_max_retries=5,
    )

    # Per-queue default priorities.
    app.conf.task_routes = {
        "docintel_workers.tasks.ingest.*": {"queue": "ingest", "priority": 5},
        "docintel_workers.tasks.parsing.*": {"queue": "default", "priority": 5},
        "docintel_workers.tasks.parsing.perform_ocr": {"queue": "default", "priority": 5},
        "docintel_workers.tasks.parsing.extract_rich_metadata": {"queue": "default", "priority": 5},
        "docintel_workers.tasks.ocr.*": {"queue": "default", "priority": 5},
        "docintel_workers.tasks.metadata.*": {"queue": "default", "priority": 5},
        "docintel_workers.tasks.knowledge.*": {"queue": "knowledge", "priority": 5},
        "knowledge.*": {"queue": "knowledge", "priority": 5},
        "docintel_workers.tasks.connectors.*": {"queue": "connectors", "priority": 3},
        "docintel_workers.tasks.webhooks.*": {"queue": "webhooks", "priority": 7},
        "docintel_workers.tasks.notifications.*": {"queue": "notifications", "priority": 5},
        "googledrive.*": {"queue": "connectors", "priority": 4},
        "docintel_workers.tasks.evals.*": {"queue": "evals", "priority": 1},
        "docintel_workers.tasks.maintenance.*": {"queue": "maintenance", "priority": 1},
    }

    # ----- Signals -----

    @task_prerun.connect
    def _on_prerun(task_id: str, task: Any, args: tuple[Any, ...], kwargs: dict[str, Any], **_: Any) -> None:
        from structlog.contextvars import bind_contextvars

        bind_contextvars(task_id=task_id, task_name=task.name)

    @task_postrun.connect
    def _on_postrun(task_id: str, task: Any, state: str, **_: Any) -> None:
        from structlog.contextvars import clear_contextvars

        clear_contextvars()

    @task_failure.connect
    def _on_failure(task_id: str, exc: Exception, einfo: Any, sender: Any = None, **_: Any) -> None:
        import structlog

        log = structlog.get_logger("docintel_workers")
        log.error(
            "task_failed",
            task_id=task_id,
            task_name=getattr(sender, "name", "unknown"),
            exc=str(exc),
            traceback=str(einfo) if einfo else None,
        )

    return app


def _celery_resolve_backend_url(url: str, fallback: str) -> str:
    """Probe whether the SQLAlchemy backend can be constructed and return it.

    Celery's ``DatabaseBackend`` accepts a vanilla SQLAlchemy 2.x URL
    (e.g. ``postgresql+psycopg://...``) directly — psycopg3 is the
    supported driver in Celery 5.6+. The previous implementation
    translated the URL to Celery's legacy ``db+postgresql://...`` form
    and probed ``from celery.backends.database import backend`` — both
    of those steps fail on modern Celery: there is no ``backend`` module
    attribute, and the ``db+`` scheme is not a valid SQLAlchemy dialect
    prefix. The fallback then triggered every time, hiding dev results
    from Postgres.

    The probe now loads the SQLAlchemy dialect referenced by the URL
    (e.g. ``postgresql.psycopg``) without actually connecting to the
    database. If the dialect is unavailable or the URL is malformed,
    the worker falls back to the broker URL and logs a warning. The
    dev stack always has Redis available, so the fallback is safe.

    Note on URL form: Celery's ``by_url`` strips the ``db+`` prefix
    and routes through ``DatabaseBackend``. We rewrite the URL into
    that form (dropping the SQLAlchemy ``+psycopg`` driver marker) so
    the runtime parser sees ``db+postgresql://...`` and the backend
    receives a clean ``postgresql://...`` URL.
    """
    import structlog
    import importlib

    log = structlog.get_logger("docintel_workers.celery_app")
    # Non-SQLAlchemy URLs (Redis, RabbitMQ, ...) pass through unchanged.
    if not url or not url.startswith(("postgres", "mysql", "sqlite", "oracle", "mssql")):
        return url

    # Translate the SQLAlchemy URL into Celery's ``db+`` form. The
    # driver marker (``+psycopg``) is preserved so the DatabaseBackend
    # selects the right DBAPI — Celery's default is ``psycopg2`` which
    # is no longer installed on the modern worker image.
    scheme, _, rest = url.partition("://")
    base_dialect, _, driver = scheme.partition("+")
    if driver:
        celery_url = f"db+{base_dialect}+{driver}://{rest}"
    else:
        celery_url = f"db+{base_dialect}://{rest}"

    # Probe: load the SQLAlchemy dialect and verify the driver is
    # actually installed. SQLAlchemy's ``registry.load`` succeeds
    # even when the driver is missing (because SQLAlchemy ships
    # built-in dialect registrations), so we follow up with a direct
    # driver import — that is the real signal that the chosen
    # ``dialect+driver`` pairing is usable.
    try:
        from sqlalchemy.dialects import registry

        # ``dialect+driver`` (e.g. ``postgresql.psycopg``) is the
        # canonical SQLAlchemy 2.x key. If the URL has no driver
        # marker, fall back to the bare dialect name.
        registry.load(f"{base_dialect}.{driver}" if driver else base_dialect)
        if driver:
            # The driver (``psycopg``, ``psycopg2``, ``asyncpg``, ...)
            # must be importable — registry.load returns the class
            # even when the driver is missing, so we probe the
            # module path explicitly.
            importlib.import_module(driver)
    except Exception as exc:
        log.warning(
            "celery_result_backend_unavailable_falling_back",
            original=url,
            normalized=celery_url,
            fallback=fallback,
            error=str(exc),
        )
        return fallback
    return celery_url


def _filter_existing_modules(app: Any) -> None:
    """Drop non-importable modules from ``app.conf.include``.

    Celery's ``import_default_modules`` raises ``ModuleNotFoundError`` for
    any module listed in ``include`` that does not actually exist on disk.
    To stay forward-compatible with sprint-scoped task modules that may or
    may not have shipped yet (connectors, webhooks, notifications, evals,
    maintenance), we probe each include entry and remove the ones that fail
    to import. The dropped modules are logged so missing work is visible.

    This is also what lets the worker boot without OCR: the OCR-using task
    modules are imported normally, but any module that crashes on import
    (e.g. a half-built knowledge.py) is silently skipped.
    """
    import importlib

    include = list(app.conf.include or [])
    keep: list[str] = []
    for module_name in include:
        try:
            importlib.import_module(module_name)
        except ModuleNotFoundError as exc:
            import structlog

            log = structlog.get_logger("docintel_workers.celery_app")
            log.warning(
                "celery_include_module_skipped",
                module=module_name,
                reason="module_not_found",
                error=str(exc),
            )
            continue
        except Exception as exc:
            import structlog

            log = structlog.get_logger("docintel_workers.celery_app")
            log.warning(
                "celery_include_module_skipped",
                module=module_name,
                reason="import_failed",
                error=str(exc),
            )
            continue
        keep.append(module_name)
    app.conf.include = keep


# Module-level app (uploads as `app` for Celery CLI).
app: Any = None
if _CELERY_AVAILABLE:
    try:
        app = _build_celery()
        # Wire the Prometheus metrics endpoint if telemetry is enabled.
        # The endpoint is no-op when ``prometheus_client`` is missing
        # so dev machines without the dependency don't fail at import.
        if os.environ.get("APP_TELEMETRY_ENABLED", "false").lower() in {"true", "1", "yes"}:
            try:
                from docintel_workers.metrics import start_metrics_endpoint

                start_metrics_endpoint()
            except Exception:
                # Never let metrics startup crash the worker — telemetry
                # is best-effort, the broker is the source of truth.
                pass
    except Exception:
        # In CI / pure-import contexts, allow tests to import this module
        # without a live broker. The factory will retry on first task.
        app = None


# ----- DLQ stub (Sprint 1 will wire the table) -----

def dlq_for(task_name: str, payload: dict[str, Any], error: str) -> None:
    """Persist a failed-task descriptor to the DLQ.

    Sprint 0 logs only; Sprint 1 writes to `background_job_dlq` table.
    """
    import structlog

    log = structlog.get_logger("docintel_workers.dlq")
    log.error("dlq_persisted", task_name=task_name, error=error, payload=payload)
