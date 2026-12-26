"""Health endpoint tests — Sprint 0 smoke tests."""

from __future__ import annotations

from typing import Any


async def test_healthz_returns_200(http_client: Any) -> None:
    """Liveness endpoint always returns 200 when process is up."""
    response = await http_client.get("/healthz")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


async def test_root_returns_metadata(http_client: Any) -> None:
    """Root endpoint returns service metadata."""
    response = await http_client.get("/")
    assert response.status_code == 200
    body = response.json()
    assert body["service"] == "docintel-api"
    assert "version" in body
    assert "env" in body
    assert body["docs"] == "/docs"
    assert body["openapi"] == "/openapi.json"


async def test_openapi_schema_available(http_client: Any) -> None:
    """OpenAPI schema is exposed."""
    response = await http_client.get("/openapi.json")
    assert response.status_code == 200
    body = response.json()
    assert body["info"]["title"] == "DocIntel API"
    assert "/healthz" in body["paths"]
    assert "/readyz" in body["paths"]


async def test_request_id_echoed(http_client: Any) -> None:
    """X-Request-Id is echoed in the response."""
    response = await http_client.get("/healthz", headers={"X-Request-Id": "test-req-id-12345"})
    assert response.headers["X-Request-Id"] == "test-req-id-12345"


async def test_request_id_generated_when_absent(http_client: Any) -> None:
    """If client omits X-Request-Id, server generates one."""
    response = await http_client.get("/healthz")
    assert "X-Request-Id" in response.headers
    assert len(response.headers["X-Request-Id"]) > 0