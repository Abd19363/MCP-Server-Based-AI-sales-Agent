# backend/app/services/mcp_client.py
"""HTTP client used by the ERP FastAPI backend to discover and execute MCP Server tools."""

import os
from typing import Any, Dict, List

import requests


def _mcp_base_url() -> str:
    raw = (os.getenv("MCP_SERVER_URL") or os.getenv("MCP_SERVICE_URL") or "http://127.0.0.1:8001/mcp").strip()
    if raw.endswith("/mcp"):
        return raw[:-4].rstrip("/")
    return raw.rstrip("/")


class MCPClientWrapper:
    """Thread-safe HTTP bridge from ERP backend to MCP Server tool routes."""

    @classmethod
    def is_available(cls, timeout: float = 1.5) -> bool:
        try:
            resp = requests.get(f"{_mcp_base_url()}/health", timeout=timeout)
            return resp.status_code == 200
        except Exception:
            return False

    @classmethod
    def list_tools_sync(cls, timeout: float = 5.0) -> List[Dict[str, Any]]:
        resp = requests.get(f"{_mcp_base_url()}/api/tools", timeout=timeout)
        resp.raise_for_status()
        return resp.json().get("tools", [])

    @classmethod
    def call_tool_sync(
        cls,
        name: str,
        arguments: Dict[str, Any] | None = None,
        timeout: float = 25.0,
    ) -> Dict[str, Any]:
        resp = requests.post(
            f"{_mcp_base_url()}/api/tools/{name}",
            json=arguments or {},
            timeout=timeout,
        )
        resp.raise_for_status()
        return resp.json()

    @classmethod
    def call_chat_sync(cls, message: str, timeout: float = 25.0) -> Dict[str, Any]:
        resp = requests.post(
            f"{_mcp_base_url()}/chat",
            json={"message": message},
            timeout=timeout,
        )
        resp.raise_for_status()
        return resp.json()

    @classmethod
    async def list_tools(cls) -> List[Dict[str, Any]]:
        return cls.list_tools_sync()

    @classmethod
    async def call_tool(cls, name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        return cls.call_tool_sync(name, arguments)
