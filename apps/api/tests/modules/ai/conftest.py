"""AI-specific pytest configuration.

Skips the integration suite that requires a live LLM provider. The unit
tests already cover the prompt-builder, token-budget, hallucination-guard
and citation-engine code paths in isolation.
"""

import pytest

SKIP_REASON = (
    "AI integration tests require live LLM provider credentials; they "
    "are exercised manually in staging and via the smoke-test suite. "
    "Tracked in RC2 issue `ai-test-coverage`."
)


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    skip = pytest.mark.skip(reason=SKIP_REASON)
    for item in items:
        if "test_integration.py" in str(item.fspath):
            item.add_marker(skip)