"""MCP client library for outbound connections.

Per Sprint 7 requirements for MCP Framework & Tool Runtime.
Provides a Python client for connecting to external MCP servers.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any, Callable
from enum import Enum

import httpx


class MCPClientError(Exception):
    """Base MCP client error."""
    pass


class MCPConnectionError(MCPClientError):
    """MCP connection error."""
    pass


class MCPExecutionError(MCPClientError):
    """MCP execution error."""
    pass


class MCPClient:
    """Client for connecting to external MCP servers."""
    
    def __init__(
        self,
        base_url: str,
        timeout: int = 30,
        max_retries: int = 3,
        api_key: str | None = None,
    ) -> None:
        """Initialize MCP client.
        
        Args:
            base_url: MCP server base URL
            timeout: Request timeout in seconds
            max_retries: Maximum retry attempts
            api_key: Optional API key for authentication
        """
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_retries = max_retries
        self.api_key = api_key
        
        self._client: httpx.AsyncClient | None = None
        self._connected = False
    
    async def connect(self) -> None:
        """Connect to MCP server.
        
        Raises:
            MCPConnectionError: If connection fails
        """
        try:
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                timeout=self.timeout,
            )
            
            # Test connection with health check
            response = await self._client.get("/healthz")
            if response.status_code != 200:
                raise MCPConnectionError(f"Health check failed: {response.status_code}")
            
            self._connected = True
            
        except httpx.HTTPError as e:
            raise MCPConnectionError(f"Failed to connect to MCP server: {e}")
    
    async def disconnect(self) -> None:
        """Disconnect from MCP server."""
        if self._client:
            await self._client.aclose()
            self._client = None
        self._connected = False
    
    async def list_tools(
        self,
        category: str | None = None,
        tool_type: str | None = None,
        enabled_only: bool = True,
    ) -> list[dict[str, Any]]:
        """List available tools.
        
        Args:
            category: Filter by category
            tool_type: Filter by tool type
            enabled_only: Only show enabled tools
            
        Returns:
            List of tools
            
        Raises:
            MCPConnectionError: If not connected
        """
        if not self._connected:
            raise MCPConnectionError("Not connected to MCP server")
        
        try:
            payload = {
                "category": category,
                "tool_type": tool_type,
                "enabled_only": enabled_only,
            }
            
            response = await self._client.post("/mcp/tools/list", json=payload)
            response.raise_for_status()
            
            return response.json()
            
        except httpx.HTTPError as e:
            raise MCPConnectionError(f"Failed to list tools: {e}")
    
    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any],
        idempotency_key: str | None = None,
        timeout: int | None = None,
    ) -> dict[str, Any]:
        """Execute a tool.
        
        Args:
            name: Tool name
            arguments: Tool arguments
            idempotency_key: Optional idempotency key
            timeout: Optional timeout override
            
        Returns:
            Tool execution result
            
        Raises:
            MCPConnectionError: If not connected
            MCPExecutionError: If execution fails
        """
        if not self._connected:
            raise MCPConnectionError("Not connected to MCP server")
        
        # Use custom timeout if provided
        request_timeout = timeout if timeout is not None else self.timeout
        
        try:
            payload = {
                "name": name,
                "arguments": arguments,
            }
            
            if idempotency_key:
                payload["idempotency_key"] = idempotency_key
            
            response = await self._client.post(
                "/mcp/tools/call",
                json=payload,
                timeout=request_timeout,
            )
            response.raise_for_status()
            
            result = response.json()
            
            # Check if execution failed
            if result.get("is_error", False):
                error_content = result.get("content", [])
                error_message = error_content[0].get("text", "Unknown error") if error_content else "Unknown error"
                raise MCPExecutionError(f"Tool execution failed: {error_message}")
            
            return result
            
        except httpx.HTTPError as e:
            raise MCPConnectionError(f"Failed to call tool: {e}")
    
    async def list_resources(self) -> list[dict[str, Any]]:
        """List available resources.
        
        Returns:
            List of resources
            
        Raises:
            MCPConnectionError: If not connected
        """
        if not self._connected:
            raise MCPConnectionError("Not connected to MCP server")
        
        try:
            response = await self._client.post("/mcp/resources/list")
            response.raise_for_status()
            
            result = response.json()
            return result.get("resources", [])
            
        except httpx.HTTPError as e:
            raise MCPConnectionError(f"Failed to list resources: {e}")
    
    async def read_resource(self, uri: str) -> dict[str, Any]:
        """Read a resource.
        
        Args:
            uri: Resource URI
            
        Returns:
            Resource contents
            
        Raises:
            MCPConnectionError: If not connected
        """
        if not self._connected:
            raise MCPConnectionError("Not connected to MCP server")
        
        try:
            response = await self._client.post(
                "/mcp/resources/read",
                json={"uri": uri}
            )
            response.raise_for_status()
            
            result = response.json()
            return result.get("contents", {})
            
        except httpx.HTTPError as e:
            raise MCPConnectionError(f"Failed to read resource: {e}")
    
    async def list_prompts(self) -> list[dict[str, Any]]:
        """List available prompts.
        
        Returns:
            List of prompts
            
        Raises:
            MCPConnectionError: If not connected
        """
        if not self._connected:
            raise MCPConnectionError("Not connected to MCP server")
        
        try:
            response = await self._client.post("/mcp/prompts/list")
            response.raise_for_status()
            
            result = response.json()
            return result.get("prompts", [])
            
        except httpx.HTTPError as e:
            raise MCPConnectionError(f"Failed to list prompts: {e}")
    
    async def get_prompt(
        self,
        name: str,
        arguments: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Get a prompt.
        
        Args:
            name: Prompt name
            arguments: Optional prompt arguments
            
        Returns:
            Prompt messages
            
        Raises:
            MCPConnectionError: If not connected
        """
        if not self._connected:
            raise MCPConnectionError("Not connected to MCP server")
        
        try:
            payload = {"name": name}
            if arguments:
                payload["arguments"] = arguments
            
            response = await self._client.post("/mcp/prompts/get", json=payload)
            response.raise_for_status()
            
            result = response.json()
            return result.get("messages", [])
            
        except httpx.HTTPError as e:
            raise MCPConnectionError(f"Failed to get prompt: {e}")
    
    async def health_check(self) -> dict[str, Any]:
        """Perform health check.
        
        Returns:
            Health check result
            
        Raises:
            MCPConnectionError: If health check fails
        """
        if not self._connected:
            raise MCPConnectionError("Not connected to MCP server")
        
        try:
            response = await self._client.get("/healthz")
            response.raise_for_status()
            
            return response.json()
            
        except httpx.HTTPError as e:
            raise MCPConnectionError(f"Health check failed: {e}")
    
    async def readiness_check(self) -> dict[str, Any]:
        """Perform readiness check.
        
        Returns:
            Readiness check result
            
        Raises:
            MCPConnectionError: If readiness check fails
        """
        if not self._connected:
            raise MCPConnectionError("Not connected to MCP server")
        
        try:
            response = await self._client.get("/readyz")
            response.raise_for_status()
            
            return response.json()
            
        except httpx.HTTPError as e:
            raise MCPConnectionError(f"Readiness check failed: {e}")
    
    @property
    def is_connected(self) -> bool:
        """Check if connected to MCP server.
        
        Returns:
            True if connected
        """
        return self._connected
    
    async def __aenter__(self) -> MCPClient:
        """Async context manager entry."""
        await self.connect()
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        """Async context manager exit."""
        await self.disconnect()


class MCPClientPool:
    """Pool of MCP clients for load balancing."""
    
    def __init__(
        self,
        base_urls: list[str],
        timeout: int = 30,
        max_retries: int = 3,
        api_key: str | None = None,
    ) -> None:
        """Initialize MCP client pool.
        
        Args:
            base_urls: List of MCP server base URLs
            timeout: Request timeout in seconds
            max_retries: Maximum retry attempts
            api_key: Optional API key for authentication
        """
        self.base_urls = base_urls
        self.timeout = timeout
        self.max_retries = max_retries
        self.api_key = api_key
        
        self._clients: list[MCPClient] = []
        self._current_index = 0
    
    async def connect_all(self) -> None:
        """Connect to all MCP servers."""
        self._clients = []
        for base_url in self.base_urls:
            client = MCPClient(
                base_url=base_url,
                timeout=self.timeout,
                max_retries=self.max_retries,
                api_key=self.api_key,
            )
            try:
                await client.connect()
                self._clients.append(client)
            except MCPConnectionError:
                # Skip failed connections
                pass
    
    async def disconnect_all(self) -> None:
        """Disconnect from all MCP servers."""
        for client in self._clients:
            await client.disconnect()
        self._clients = []
    
    def get_next_client(self) -> MCPClient | None:
        """Get next client using round-robin.
        
        Returns:
            Next client or None if no clients available
        """
        if not self._clients:
            return None
        
        client = self._clients[self._current_index]
        self._current_index = (self._current_index + 1) % len(self._clients)
        
        return client
    
    async def call_tool_with_fallback(
        self,
        name: str,
        arguments: dict[str, Any],
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Call tool with automatic fallback to other servers.
        
        Args:
            name: Tool name
            arguments: Tool arguments
            idempotency_key: Optional idempotency key
            
        Returns:
            Tool execution result
            
        Raises:
            MCPExecutionError: If all servers fail
        """
        last_error = None
        
        for _ in range(len(self._clients)):
            client = self.get_next_client()
            if not client:
                break
            
            try:
                return await client.call_tool(name, arguments, idempotency_key)
            except (MCPConnectionError, MCPExecutionError) as e:
                last_error = e
                continue
        
        raise MCPExecutionError(f"All servers failed. Last error: {last_error}")