"""Tests for the mock-connectors dev server.

The mock-connectors container ships canned HTTP responses for local
connector development. The previous implementation used
``stoplight/prism:5.15.10`` which crashed on startup with
``TypeError: Cannot read properties of undefined (reading
'isPrimary')`` in ``createMultiProcessPrism``. The replacement is a
small Python ``http.server`` that reads the same OpenAPI spec and
returns the same canned examples.

These tests pin the route-discovery logic so a future spec edit
that breaks parsing (e.g. a non-mapping root, malformed YAML) fails
fast at the test layer instead of crashing the container.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest
import yaml


SERVER_PATH = Path(__file__).parent / "server.py"
SPEC_PATH = Path(__file__).parent.parent / "mock-connectors.yaml"


def _load_server_module():
    """Load ``server.py`` by file path so the test directory need not be a package."""
    spec = importlib.util.spec_from_file_location("mock_connectors_server", SERVER_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["mock_connectors_server"] = module
    spec.loader.exec_module(module)
    return module


def test_load_spec_parses_yaml() -> None:
    """The local OpenAPI spec is YAML and must load cleanly."""
    server = _load_server_module()
    spec = server._load_spec(SPEC_PATH)
    assert spec["openapi"].startswith("3."), "Expected an OpenAPI 3.x spec"
    assert "paths" in spec


def test_build_routes_discovers_all_paths() -> None:
    """Every path in the spec must produce a route entry."""
    server = _load_server_module()
    spec = server._load_spec(SPEC_PATH)
    paths = spec["paths"]
    routes = server._build_routes(spec)
    # Each path × method (only the success-200 ones are reachable).
    expected_minimum = len(paths)  # at least one method per path
    assert len(routes) >= expected_minimum, (
        f"Expected at least {expected_minimum} routes, got {len(routes)}"
    )


def test_build_routes_extracts_examples() -> None:
    """Each route must carry a non-empty ``example`` payload to return."""
    server = _load_server_module()
    spec = server._load_spec(SPEC_PATH)
    routes = server._build_routes(spec)
    for _regex, method, example_key, example in routes:
        assert method in {"GET", "POST", "PUT", "PATCH", "DELETE"}
        assert example_key, "operationId must be present for traceability"
        assert example != {}, (
            f"Route {example_key} has no example payload — "
            "the canned response would be an empty object"
        )


def test_build_routes_supports_path_templates() -> None:
    """Templated paths (``/x/{id}/y``) must compile to a regex literal."""
    server = _load_server_module()
    spec = {
        "paths": {
            "/items/{id}": {
                "get": {
                    "operationId": "getItem",
                    "responses": {
                        "200": {
                            "content": {
                                "application/json": {"example": {"id": "abc"}},
                            },
                        },
                    },
                },
            },
        },
    }
    routes = server._build_routes(spec)
    assert len(routes) == 1
    regex, method, example_key, example = routes[0]
    assert method == "GET"
    assert regex.match("/items/abc")
    assert regex.match("/items/deadbeef-1234")
    assert not regex.match("/items/abc/extra")
    assert example == {"id": "abc"}


def test_unknown_endpoint_does_not_match_known_route() -> None:
    """A request for an unknown path must not match any known route."""
    server = _load_server_module()
    spec = {
        "paths": {
            "/health": {
                "get": {
                    "operationId": "health",
                    "responses": {
                        "200": {
                            "content": {
                                "application/json": {"example": {"status": "healthy"}},
                            },
                        },
                    },
                },
            },
        },
    }
    routes = server._build_routes(spec)
    # The lookup-without-server approach: iterate the routes and
    # confirm no path matches the unknown request. Covering the actual
    # HTTP response would require a real socket and lives in the
    # end-to-end smoke test.
    matched = any(r.match("/nope") for r, _, _, _ in routes)
    assert not matched, "Unknown path /nope unexpectedly matched a route regex"


def test_invalid_spec_exits_with_status_2() -> None:
    """A non-mapping root spec must abort the worker with exit code 2."""
    server = _load_server_module()
    bad_path = Path("/tmp/_mock_connectors_bad.yaml")
    bad_path.write_text("- just\n- a\n- list\n", encoding="utf-8")
    try:
        with pytest.raises(SystemExit) as exc_info:
            server._load_spec(bad_path)
        assert exc_info.value.code == 2
    finally:
        bad_path.unlink(missing_ok=True)


def test_yaml_spec_is_json_serializable() -> None:
    """The spec must round-trip through JSON for the network layer."""
    spec = yaml.safe_load(SPEC_PATH.read_text(encoding="utf-8"))
    # Canned examples are returned as JSON to the connector client; if
    # the spec contains a non-serializable type, the serving layer
    # would crash on the first request.
    json.dumps(spec)
