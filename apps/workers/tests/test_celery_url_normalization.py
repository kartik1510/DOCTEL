"""Tests for Celery backend URL resolution.

The worker boot process must pick a result backend the local Celery
stack can actually use. ``postgresql+psycopg://...`` is the right URL
on hosts that ship psycopg3 (the supported driver in Celery 5.6+);
URLs that target a missing driver or a malformed prefix must fall
back to the broker URL (``redis://...``) so the worker still boots.

The previous implementation translated the URL to Celery's legacy
``db+postgresql://...`` form and probed ``from celery.backends.database
import backend`` — both of those steps fail on modern Celery, so the
fallback triggered every time and Postgres never actually served
results. The new ``_celery_resolve_backend_url`` rewrites the URL
into Celery's ``db+postgresql://...`` form and probes by
*constructing* a real ``DatabaseBackend``.
"""

from __future__ import annotations

import pytest

from docintel_workers.celery_app import _celery_resolve_backend_url


@pytest.mark.parametrize(
    "raw, expected",
    [
        # Non-SQLAlchemy URLs (Redis, RabbitMQ, ...) pass through verbatim.
        ("redis://localhost:6379/0", "redis://localhost:6379/0"),
        ("", ""),
    ],
)
def test_resolve_backend_url_passthrough(raw: str, expected: str) -> None:
    """Non-SQLAlchemy URLs are returned unchanged — no probe needed."""
    assert _celery_resolve_backend_url(raw, "redis://localhost:6379/0") == expected


def test_resolve_backend_url_translates_psycopg_to_db_postgres() -> None:
    """A SQLAlchemy 2.x URL becomes Celery's ``db+postgresql+psycopg://`` form.

    Celery's ``by_url`` parser handles the routing as long as the
    scheme is ``db+postgresql+psycopg://...``. The driver marker
    (``+psycopg``) is preserved so the DatabaseBackend selects the
    psycopg3 DBAPI rather than the default psycopg2 (which is not
    installed on the modern worker image).
    """
    url = "postgresql+psycopg://docintel:docintel@localhost:5432/docintel_dev"
    fallback = "redis://localhost:6379/0"
    resolved = _celery_resolve_backend_url(url, fallback)
    assert resolved.startswith("db+postgresql+psycopg://"), (
        f"Expected db+postgresql+psycopg:// URL, got {resolved!r}"
    )


def test_resolve_backend_url_falls_back_on_unparseable_url() -> None:
    """A SQLAlchemy URL with a missing driver falls back to the broker.

    The probe constructs a real ``DatabaseBackend`` against the
    normalised URL. If construction fails (no driver installed, no
    DB reachable, malformed URL) the resolver falls back to the
    broker URL instead of crashing worker boot.
    """
    # ``psycopg2`` is not installed in the test environment — the
    # ``DatabaseBackend`` constructor will fail to load the dialect
    # and the resolver must fall back to the broker.
    url = "postgresql+psycopg2://docintel:docintel@localhost:5432/docintel_dev"
    fallback = "redis://localhost:6379/0"
    assert _celery_resolve_backend_url(url, fallback) == fallback
