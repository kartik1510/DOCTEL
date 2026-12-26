"""DocIntel — Mock connector server.

Serves canned HTTP responses for local connector development. Returns
the same payload shape as the canned ``mock-connectors.yaml`` OpenAPI
spec, but avoids the upstream ``stoplight/prism`` 5.x runtime crash
(``TypeError: Cannot read properties of undefined (reading 'isPrimary')``
in ``createMultiProcessPrism``) which left the previous container
unusable from day one.

This server is intentionally minimal:

* Reads the OpenAPI spec at startup.
* Returns the ``example`` payload for whichever path+method matches.
* Path templating (``/x/{id}/y``) is matched with a regex so the
  canned examples stay aligned with the spec.
* Unknown routes return 404 with a JSON body that names the missing
  path so it's obvious in logs.

The server speaks plain HTTP on the port given by ``PORT`` (default
4010) and bind address ``HOST`` (default ``0.0.0.0``). It does not
emulate OAuth or webhooks — the upstream spec explicitly disclaims
both.
"""

from __future__ import annotations

import json
import os
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import yaml


def _load_spec(spec_path: Path) -> dict[str, Any]:
    """Read the OpenAPI document, failing fast if it's missing or invalid.

    The spec is YAML (the Prism-compatible upstream form); ``yaml.safe_load``
    returns the same dict for a JSON file, so both work without branching.
    """
    try:
        raw = spec_path.read_text(encoding="utf-8")
    except FileNotFoundError:
        print(f"[mock-connectors] OpenAPI spec not found at {spec_path}", file=sys.stderr)
        raise SystemExit(2)
    try:
        parsed = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        print(f"[mock-connectors] failed to parse {spec_path}: {exc}", file=sys.stderr)
        raise SystemExit(2)
    if not isinstance(parsed, dict):
        print(f"[mock-connectors] {spec_path} is not a mapping", file=sys.stderr)
        raise SystemExit(2)
    return parsed


def _build_routes(spec: dict[str, Any]) -> list[tuple[re.Pattern[str], str, str, dict[str, Any]]]:
    """Compile the OpenAPI document into handler tuples.

    Each entry is ``(path_regex, method, example_key, example_payload)``,
    where ``example_key`` is what the upstream connector client expected
    to see (the ``operationId``) so logs and debuggers can match the
    canned response to the right upstream API call.
    """
    routes: list[tuple[re.Pattern[str], str, str, dict[str, Any]]] = []
    for path, methods in spec.get("paths", {}).items():
        # Translate OpenAPI path templates (``/x/{id}/y``) into a regex.
        regex = re.compile("^" + re.sub(r"\{[^/]+\}", r"[^/]+", path) + "$")
        for method, operation in methods.items():
            if method.lower() not in {"get", "post", "put", "patch", "delete"}:
                continue
            if not isinstance(operation, dict):
                continue
            responses = operation.get("responses", {}) or {}
            success = responses.get("200") or responses.get("201") or responses.get("default")
            if not isinstance(success, dict):
                continue
            content = success.get("content", {}) or {}
            json_content = content.get("application/json", {}) or {}
            example = json_content.get("example")
            if example is None:
                # Some examples live directly under the response — keep both shapes working.
                example = success.get("example")
            if example is None:
                # Last-ditch: pick the first schema's example.
                schemas = json_content.get("schema", {}) or {}
                example = schemas.get("example", {})
            routes.append(
                (
                    regex,
                    method.upper(),
                    operation.get("operationId", f"{method.upper()} {path}"),
                    example if isinstance(example, (dict, list)) else {},
                )
            )
    return routes


class _MockHandler(BaseHTTPRequestHandler):
    routes: list[tuple[re.Pattern[str], str, str, dict[str, Any]]] = []

    def _send_json(self, status: int, payload: Any) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        # CORS is permissive on purpose — this is local dev only.
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, PATCH, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self) -> None:  # noqa: N802 — http.server naming.
        self._send_json(204, {})

    def _handle(self, method: str) -> None:
        for regex, expected_method, example_key, example in self.routes:
            if expected_method != method:
                continue
            if regex.match(self.path):
                # ``example`` may be a list (e.g. /github/repos) — keep
                # the upstream shape verbatim.
                self._send_json(200, example)
                return
        # Fall through: tell the caller (and the log) what was missing.
        self._send_json(
            404,
            {
                "error": "not_found",
                "message": f"No canned example for {method} {self.path}",
                "available": [
                    f"{method} {regex.pattern}" for regex, m, _, _ in self.routes if m == method
                ],
            },
        )

    def do_GET(self) -> None:  # noqa: N802
        self._handle("GET")

    def do_POST(self) -> None:  # noqa: N802
        self._handle("POST")

    def do_PUT(self) -> None:  # noqa: N802
        self._handle("PUT")

    def do_PATCH(self) -> None:  # noqa: N802
        self._handle("PATCH")

    def do_DELETE(self) -> None:  # noqa: N802
        self._handle("DELETE")

    def log_message(self, format: str, *args: Any) -> None:
        # Quieter than the default — keep access logs visible but compact.
        sys.stderr.write("[mock-connectors] %s - %s\n" % (self.address_string(), format % args))


def main() -> None:
    spec_path = Path(os.environ.get("MOCK_CONNECTORS_SPEC", "/tmp/connectors/openapi.yaml"))
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "4010"))
    spec = _load_spec(spec_path)
    routes = _build_routes(spec)
    _MockHandler.routes = routes
    server = ThreadingHTTPServer((host, port), _MockHandler)
    print(f"[mock-connectors] serving {len(routes)} routes from {spec_path} on {host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("[mock-connectors] shutting down", file=sys.stderr)
        server.server_close()


if __name__ == "__main__":
    main()
