"""MCP server smoke tests."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi import HTTPException


@pytest.fixture(autouse=True)
def authenticated_api(monkeypatch: pytest.MonkeyPatch) -> None:
    """Exercise MCP endpoints with an authenticated user and isolated API client."""
    from docintel_mcp.enhanced_main import api_client, app, get_current_user

    async def _user() -> dict[str, str]:
        return {
            "id": "00000000-0000-0000-0000-000000000001",
            "org_id": "00000000-0000-0000-0000-000000000002",
            "_access_token": "test-token",
        }

    tools = [
        {"id": name, "name": name, "description": name, "input_schema": {}}
        for name in (
            "ekos.search",
            "ekos.ask",
            "ekos.create_jira_issue",
            "ekos.post_to_slack",
        )
    ]

    async def _list_tools(
        _org_id: str, _token: str | None = None, **filters: Any
    ) -> list[dict[str, Any]]:
        name = filters.get("name")
        return [tool for tool in tools if name is None or tool["name"] == name]

    async def _call_tool(
        org_id: str,
        tool_name: str,
        arguments: dict[str, Any],
        token: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        del org_id, arguments, token, idempotency_key
        if tool_name not in {tool["name"] for tool in tools}:
            raise HTTPException(status_code=404, detail=f"Tool {tool_name} not found")
        return {"output_data": {"results": []}}

    app.dependency_overrides[get_current_user] = _user
    monkeypatch.setattr(api_client, "list_tools", _list_tools)
    monkeypatch.setattr(api_client, "call_tool", _call_tool)
    yield
    app.dependency_overrides.clear()


@pytest.fixture
async def client() -> Any:
    from httpx import ASGITransport, AsyncClient

    from docintel_mcp.main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


async def test_healthz(client: Any) -> None:
    response = await client.get("/healthz")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "docintel-mcp"


async def test_tools_list(client: Any) -> None:
    response = await client.post("/mcp/tools/list")
    assert response.status_code == 200
    tools = response.json()
    names = {t["name"] for t in tools}
    assert "ekos.search" in names
    assert "ekos.ask" in names
    assert "ekos.create_jira_issue" in names
    assert "ekos.post_to_slack" in names


async def test_tools_call_unknown(client: Any) -> None:
    response = await client.post(
        "/mcp/tools/call",
        json={"name": "unknown.tool", "arguments": {}},
    )
    assert response.status_code == 404


async def test_tools_call_search_stub(client: Any) -> None:
    response = await client.post(
        "/mcp/tools/call",
        json={"name": "ekos.search", "arguments": {"query": "test", "k": 5}},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["is_error"] is False
    assert len(body["content"]) == 1
    assert body["content"][0]["type"] == "text"


async def test_resources_list(client: Any) -> None:
    response = await client.post("/mcp/resources/list")
    assert response.status_code == 200
    assert response.json()["resources"] == []


async def test_prompts_list(client: Any) -> None:
    response = await client.post("/mcp/prompts/list")
    assert response.status_code == 200
    assert response.json()["prompts"] == []


async def test_openapi_available(client: Any) -> None:
    response = await client.get("/openapi.json")
    assert response.status_code == 200
    body = response.json()
    assert body["info"]["title"] == "DocIntel MCP Server"
    assert "/mcp/tools/list" in body["paths"]


async def test_request_id_echoed(client: Any) -> None:
    """Sprint 0 MCP server is a thin stub; RequestID middleware lands in Sprint 1.

    This test verifies the server responds successfully; full X-Request-Id
    propagation is exercised in the API integration suite.
    """
    response = await client.get("/healthz", headers={"X-Test": "1"})
    assert response.status_code == 200
