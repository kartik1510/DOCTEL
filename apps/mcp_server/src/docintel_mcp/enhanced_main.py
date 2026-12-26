"""Enhanced MCP server with full tool runtime support.

Per Sprint 7 requirements for MCP Framework & Tool Runtime.
Connects to API monolith for tool management and execution.
"""

from __future__ import annotations

import os
import time
from typing import Any

import httpx
from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import ORJSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from docintel_mcp import __version__

# Configuration
API_BASE_URL = os.getenv("API_BASE_URL", "http://localhost:8000")
API_TIMEOUT = int(os.getenv("API_TIMEOUT", "30"))

app = FastAPI(
    title="DocIntel MCP Server",
    version=__version__,
    description="Inbound MCP server with full tool runtime support. Implements the Model Context Protocol over HTTP.",
    default_response_class=ORJSONResponse,
    openapi_url="/openapi.json",
    docs_url="/docs",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Security
security = HTTPBearer(auto_error=False)


# ============================================================================
# Authentication
# ============================================================================


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
) -> dict[str, Any] | None:
    """Get current user from JWT token.

    Args:
        credentials: HTTP Bearer credentials

    Returns:
        User data or None
    """
    if not credentials:
        return None

    try:
        async with httpx.AsyncClient(timeout=API_TIMEOUT) as client:
            response = await client.get(
                f"{API_BASE_URL}/auth/me",
                headers={"Authorization": f"Bearer {credentials.credentials}"},
            )

            if response.status_code == 200:
                user = response.json()
                user["_access_token"] = credentials.credentials
                return user
            return None
    except Exception:
        return None


# ============================================================================
# Schemas
# ============================================================================


class ToolSchema(BaseModel):
    """MCP tool schema."""

    name: str
    description: str
    input_schema: dict[str, Any] = Field(default_factory=dict)


class ToolsCallRequest(BaseModel):
    """MCP tool call request."""

    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str | None = None


class ToolsCallResponse(BaseModel):
    """MCP tool call response."""

    content: list[dict[str, Any]] = Field(default_factory=list)
    is_error: bool = False


class ToolListRequest(BaseModel):
    """Tool list request with optional filtering."""

    category: str | None = None
    tool_type: str | None = None
    enabled_only: bool = True


# ============================================================================
# API Client
# ============================================================================


class APIClient:
    """Client for communicating with API monolith."""

    def __init__(self) -> None:
        """Initialize API client."""
        self.base_url = API_BASE_URL
        self.timeout = API_TIMEOUT

    async def get_headers(self, token: str | None) -> dict[str, str]:
        """Get request headers with authentication.

        Args:
            token: JWT token

        Returns:
            Headers dictionary
        """
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return headers

    async def list_tools(
        self,
        org_id: str,
        token: str | None = None,
        **filters: Any,
    ) -> list[dict[str, Any]]:
        """List tools from API.

        Args:
            org_id: Organization ID
            token: JWT token
            **filters: Optional filters

        Returns:
            List of tools
        """
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            params = {
                "page": 1,
                "page_size": 1000,  # Get all tools
                **filters,
            }

            response = await client.get(
                f"{self.base_url}/mcp/tools",
                params=params,
                headers=await self.get_headers(token),
            )

            if response.status_code == 200:
                return response.json().get("tools", [])
            return []

    async def call_tool(
        self,
        org_id: str,
        tool_name: str,
        arguments: dict[str, Any],
        token: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Call a tool via API.

        Args:
            org_id: Organization ID
            tool_name: Tool name
            arguments: Tool arguments
            token: JWT token
            idempotency_key: Idempotency key

        Returns:
            Tool execution result
        """
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            payload = {
                "tool_name": tool_name,
                "input_data": arguments,
                "timeout_seconds": 30,
            }

            if idempotency_key:
                payload["idempotency_key"] = idempotency_key

            # Find tool ID first
            tools = await self.list_tools(org_id, token, name=tool_name)
            if not tools:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND, detail=f"Tool {tool_name} not found"
                )

            tool_id = tools[0]["id"]
            response = await client.post(
                f"{self.base_url}/mcp/tools/{tool_id}/execute",
                json=payload,
                headers=await self.get_headers(token),
            )

            if response.status_code == 200:
                return response.json()
            raise HTTPException(status_code=response.status_code, detail=response.text)


api_client = APIClient()


# ============================================================================
# Health Endpoints
# ============================================================================


@app.get("/healthz")
async def healthz() -> dict[str, Any]:
    """Liveness check."""
    return {"status": "ok", "service": "docintel-mcp", "version": __version__, "ts": time.time()}


@app.get("/readyz")
async def readyz() -> dict[str, Any]:
    """Readiness check - does the API monolith respond?"""
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            response = await client.get(f"{API_BASE_URL}/healthz")
            api_ok = response.status_code == 200
    except Exception:
        api_ok = False

    return {
        "status": "ok" if api_ok else "degraded",
        "checks": {
            "api_reachable": api_ok,
            "api_base_url": API_BASE_URL,
        },
    }


# ============================================================================
# MCP Endpoints
# ============================================================================


@app.post("/mcp/tools/list", response_model=list[ToolSchema])
async def tools_list(
    request: ToolListRequest = ToolListRequest(),
    current_user: dict[str, Any] | None = Depends(get_current_user),
) -> list[ToolSchema]:
    """List available tools.

    Args:
        request: Tool list request
        current_user: Current user data

    Returns:
        List of tools
    """
    if not current_user:
        return []

    org_id = current_user.get("org_id")
    token = current_user.get("_access_token")

    # Build filters
    filters = {}
    if request.category:
        filters["category"] = request.category
    if request.tool_type:
        filters["tool_type"] = request.tool_type
    if request.enabled_only:
        filters["enabled_only"] = True

    # Get tools from API
    tools_data = await api_client.list_tools(org_id, token, **filters)

    # Convert to MCP schema
    mcp_tools = []
    for tool in tools_data:
        mcp_tools.append(
            ToolSchema(
                name=tool["name"],
                description=tool["description"],
                input_schema=tool.get("input_schema", {}),
            )
        )

    return mcp_tools


@app.post("/mcp/tools/call", response_model=ToolsCallResponse)
async def tools_call(
    req: ToolsCallRequest,
    current_user: dict[str, Any] | None = Depends(get_current_user),
) -> ToolsCallResponse:
    """Execute a tool.

    Args:
        req: Tool call request
        current_user: Current user data

    Returns:
        Tool execution response
    """
    if not current_user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required"
        )

    org_id = current_user.get("org_id")
    token = current_user.get("_access_token")

    try:
        # Call tool via API
        result = await api_client.call_tool(
            org_id=org_id,
            tool_name=req.name,
            arguments=req.arguments,
            token=token,
            idempotency_key=req.idempotency_key,
        )

        # Format response for MCP
        return ToolsCallResponse(
            content=[
                {
                    "type": "text",
                    "text": str(result.get("output_data", result)),
                }
            ],
            is_error=False,
        )

    except HTTPException:
        raise
    except Exception as e:
        # Handle other errors
        return ToolsCallResponse(
            content=[
                {
                    "type": "text",
                    "text": f"Error executing tool {req.name}: {e!s}",
                }
            ],
            is_error=True,
        )


# ============================================================================
# Resources Endpoints (Placeholder for future sprints)
# ============================================================================


@app.post("/mcp/resources/list")
async def resources_list() -> dict[str, Any]:
    """List resources (Sprint 8+)."""
    return {"resources": []}


@app.post("/mcp/resources/read")
async def resources_read() -> dict[str, Any]:
    """Read a resource (Sprint 8+)."""
    return {"contents": []}


# ============================================================================
# Prompts Endpoints (Placeholder for future sprints)
# ============================================================================


@app.post("/mcp/prompts/list")
async def prompts_list() -> dict[str, Any]:
    """List prompts (Sprint 8+)."""
    return {"prompts": []}


@app.post("/mcp/prompts/get")
async def prompts_get() -> dict[str, Any]:
    """Get a prompt (Sprint 8+)."""
    return {"messages": []}


# ============================================================================
# Server Startup
# ============================================================================


@app.on_event("startup")
async def startup_event() -> None:
    """Handle server startup."""
    print(f"DocIntel MCP Server v{__version__} starting up")
    print(f"API Base URL: {API_BASE_URL}")


@app.on_event("shutdown")
async def shutdown_event() -> None:
    """Handle server shutdown."""
    print("DocIntel MCP Server shutting down")
