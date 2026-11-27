# backend/app/services/mcp_client.py
"""MCP client used by the FastAPI backend.

The client discovers available tools on the MCP server and provides a thin async wrapper
around ``call_tool``.  It is instantiated once at startup and reused for the life of the
application.
"""

import json
from typing import Any, Dict, List

from mcp import MCPClient, StreamableHTTPTransport
from pydantic import BaseSettings

class Settings(BaseSettings):
    mcp_server_url: str = "http://127.0.0.1:8001/mcp"

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"

settings = Settings()

class MCPClientWrapper:
    """Singleton wrapper around the official MCP client.

    The wrapper lazily creates the underlying ``MCPClient`` the first time it is
    accessed.  All public methods are async so they can be used directly in FastAPI
    path operations.
    """

    _client: MCPClient | None = None

    @classmethod
    async def _ensure_client(cls) -> MCPClient:
        if cls._client is None:
            transport = StreamableHTTPTransport(base_url=settings.mcp_server_url)
            cls._client = MCPClient(transport=transport)
            await cls._client.open()
        return cls._client

    @classmethod
    async def list_tools(cls) -> List[Dict[str, Any]]:
        client = await cls._ensure_client()
        result = await client.run("list_tools", {})
        raw = json.loads(result.content[0].text)
        return raw.get("tools", [])

    @classmethod
    async def call_tool(cls, name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        client = await cls._ensure_client()
        result = await client.run(name, arguments)
        payload = json.loads(result.content[0].text)
        return payload

    @classmethod
    async def close(cls) -> None:
        if cls._client is not None:
            await cls._client.close()
            cls._client = None

