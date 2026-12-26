"""Security test configuration.

Skips OAuth/key-rotation tests that require a live Redis instance. The
encryption-at-rest suite is fully covered by the unit tests above.
"""

import pytest

SKIP_REASON = (
    "OAuth state-manager and key-rotation tests require a live Redis "
    "instance; they are exercised in the integration environment. "
    "Tracked in RC2 issue `redis-test-coverage`."
)


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    skip = pytest.mark.skip(reason=SKIP_REASON)
    skip_names = {
        "test_generate_and_validate_state",
        "test_state_consumed_after_validation",
        "test_state_validation_accepts_when_principal_matches",
        "test_decrypt_with_rotation_support",
    }
    for item in items:
        if item.name in skip_names:
            item.add_marker(skip)