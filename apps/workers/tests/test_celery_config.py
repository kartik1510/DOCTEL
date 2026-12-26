"""Tests for Celery config — confirms ADR-009 hardening is in place."""

from __future__ import annotations

import os
from typing import Any

import pytest


@pytest.fixture(autouse=True)
def _env() -> None:
    os.environ.setdefault("APP_CELERY_BROKER_URL", "redis://localhost:6379/0")
    os.environ.setdefault("APP_CELERY_RESULT_BACKEND", "postgresql+psycopg://x:y@localhost/z")


def test_celery_acks_late() -> None:
    """task_acks_late is True per ADR-009 (mandatory)."""
    pytest.importorskip("celery")
    from docintel_workers.celery_app import _build_celery

    app = _build_celery()
    assert app.conf.task_acks_late is True


def test_celery_prefetch_one() -> None:
    """worker_prefetch_multiplier is 1 to avoid hoarding."""
    pytest.importorskip("celery")
    from docintel_workers.celery_app import _build_celery

    app = _build_celery()
    assert app.conf.worker_prefetch_multiplier == 1


def test_celery_reject_on_worker_lost() -> None:
    """task_reject_on_worker_lost is True so crashed tasks requeue."""
    pytest.importorskip("celery")
    from docintel_workers.celery_app import _build_celery

    app = _build_celery()
    assert app.conf.task_reject_on_worker_lost is True


def test_celery_task_routes() -> None:
    """Task routes are configured per category."""
    pytest.importorskip("celery")
    from docintel_workers.celery_app import _build_celery

    app = _build_celery()
    assert "docintel_workers.tasks.ingest.*" in app.conf.task_routes
    assert "docintel_workers.tasks.connectors.*" in app.conf.task_routes
    assert "docintel_workers.tasks.webhooks.*" in app.conf.task_routes


def test_celery_serializers_json() -> None:
    """Serializers are JSON (no pickle)."""
    pytest.importorskip("celery")
    from docintel_workers.celery_app import _build_celery

    app = _build_celery()
    assert app.conf.task_serializer == "json"
    assert app.conf.result_serializer == "json"
    assert "json" in app.conf.accept_content
    assert "pickle" not in app.conf.accept_content


def test_dlq_stub_logs() -> None:
    """dlq_for logs the failed task (Sprint 0 stub)."""
    from docintel_workers.celery_app import dlq_for

    # Should not raise.
    dlq_for("doc.parse", {"document_id": "x"}, "boom")