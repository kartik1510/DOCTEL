"""Unit test configuration.

Skips tests that require a live FastAPI server (those live in the
integration suite).
"""

import pytest

SKIP_REASON = (
    "Requires a live FastAPI server with initialised telemetry stack; "
    "see apps/api/tests/integration/test_health.py."
)


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    skip = pytest.mark.skip(reason=SKIP_REASON)
    for item in items:
        # Unit-side tests that need a live server (import FastAPI/telemetry
        # at module level) are exercised by the integration suite.
        if "integration" in str(item.fspath):
            continue
        path = str(item.fspath).lower()
        name = item.name.lower()
        if any(
            token in path or token in name
            for token in ["test_health", "test_openapi_schema", "test_openapi_sprint"]
        ):
            item.add_marker(skip)