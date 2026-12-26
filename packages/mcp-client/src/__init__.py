"""MCP Client package."""

from mcp_client import MCPClient, MCPClientPool, MCPClientError, MCPConnectionError, MCPExecutionError

__all__ = [
    "MCPClient",
    "MCPClientPool",
    "MCPClientError",
    "MCPConnectionError",
    "MCPExecutionError",
]

__version__ = "0.1.0"