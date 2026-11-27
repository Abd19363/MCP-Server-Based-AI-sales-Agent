"""ERP MCP Server entry point.

Implements an independent FastMCP server exposing existing ERP functionality
over Streamable HTTP transport.
"""

import json
import re
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from config import settings
try:
    from mcp.server.mcpserver import MCPServer as FastMCP
except ImportError:
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError:
        from mcp.server import FastMCP
from services.erp_client import erp_client
from tools import (
    register_tools,
    sync_erp_to_shopify,
    sync_shopify_to_erp,
    semantic_product_search,
)
from tools.invoices import invoice_tool
from tools.inventory import inventory_tool
from tools.shopify import shopify_tool

# Initialize FastMCP Server
mcp = FastMCP(
    name="Inventory-Invoicing ERP MCP Server",
    instructions=(
        "MCP Server providing integration with the Inventory-Invoicing ERP application "
        "and Shopify Storefront. Supports catalog synchronization, semantic merchandising, "
        "and preconfigured conversational checkout."
    ),
)


# ----------------------------------------------------------------------
# MCP Resources (Phase 1: ERP Warehouse Data Stream)
# ----------------------------------------------------------------------
@mcp.resource(
    "erp://inventory/warehouse-stock",
    name="erp_warehouse_stock",
    description="Live ERP warehouse inventory data stream keyed by SKU for auditing and sync.",
    mime_type="application/json",
)
async def erp_warehouse_stock_resource() -> str:
    """Expose the internal ERP warehouse data stream via an MCP Resource."""
    stock = await erp_client.get_warehouse_stock()
    return json.dumps({"warehouse_stock": stock}, indent=2, default=str)


# Health-check tool – returns basic server status
@mcp.tool(name="health_check", description="Simple health check for the MCP server")
async def health_check() -> dict:
    """Return a tiny payload confirming the server is alive."""
    return {
        "status": "ok",
        "host": settings.mcp_host,
        "port": settings.mcp_port,
    }


# Audit log tool – placeholder implementation
@mcp.tool(name="get_audit_log", description="Return recent audit-log entries for the UI.")
async def get_audit_log(limit: int = 10) -> dict:
    """Placeholder – returns a static list of audit entries.
    Replace with a DB query later.
    """
    dummy = [
        {
            "timestamp": "2026-11-15T08:12:34Z",
            "user": "alice",
            "action": "view_product",
            "details": {"product_id": 3, "name": "Widget"},
        },
        {
            "timestamp": "2026-11-15T08:15:02Z",
            "user": "bob",
            "action": "create_invoice",
            "details": {"invoice_id": 12, "amount": 250.0},
        },
    ]
    return {"entries": dummy[:limit]}


# ----------------------------------------------------------------------
# Intent parser and dispatcher for chat endpoint
# ----------------------------------------------------------------------
async def dispatch_tool_query(msg: str) -> dict:
    """Detect whether query is for sync, semantic search, Shopify, inventory/stock, or invoices and invoke tool."""
    txt = msg.strip().lower()

    # 0. Catalog Sync & Semantic Search Intents
    if re.search(r'\b(sync|synchronize|synchronise|import)\b', txt) and "shopify" in txt and "erp" in txt:
        if re.search(r'shopify\s+to\s+erp|from\s+shopify', txt):
            return await sync_shopify_to_erp()
        return await sync_erp_to_shopify()
    if re.search(r'\b(sync|synchronize|synchronise)\b', txt) and "shopify" in txt:
        return await sync_erp_to_shopify()

    if re.search(r'\b(need something|looking for|recommend|waterproof|semantic)\b', txt):
        return await semantic_product_search(natural_language_query=msg)

    # 1. Shopify Store Intents
    is_shopify = bool(re.search(r'\b(shopify|store|online store|ecommerce)\b', txt))
    if is_shopify:
        if any(w in txt for w in ["low stock", "stock", "quantity", "inventory"]):
            m_lt = re.search(r'(?:less than|<|under|below|<=)\s*(\d+)', txt)
            threshold = int(m_lt.group(1)) if m_lt else 10
            return await shopify_tool(action="check_stock", threshold=threshold)

        # Explicit search for a specific item
        m_search = re.search(
            r'(?:find|search|lookup|about)\s+(?:for\s+|about\s+)?([a-zA-Z0-9\s]+?)(?:\s+(?:on|in|from)\s+shopify|\s*$)',
            txt,
        )
        if m_search:
            kw = m_search.group(1).strip()
            if kw and not any(kw == w or kw == f"me {w}" for w in ["products", "product", "items", "item", "all", "everything"]):
                return await shopify_tool(action="search_products", search=kw)

        return await shopify_tool(action="list_products")

    # 2. ERP Stock / Inventory Intents
    is_stock = bool(re.search(r'\b(stock|quantity|qty|units?|products?|items?)\b', txt))
    is_invoice = bool(re.search(r'\b(invoice|invoices|billed|paid|unpaid)\b', txt))

    if is_stock and not is_invoice:
        m_lt = re.search(r'(?:less than|<|under|below|smaller than|fewer than|<=)\s*(\d+)', txt)
        if m_lt:
            threshold = int(m_lt.group(1))
            return await inventory_tool(action="check_low_stock", threshold=threshold)
        if any(w in txt for w in ["low stock", "stock alert", "out of stock"]):
            return await inventory_tool(action="check_low_stock", threshold=10)
        return await inventory_tool(action="list_products")

    # 2. Invoice Intents
    if re.search(r"\bpaid\s+invoices?\b", txt) or (re.search(r"\bpaid\b", txt) and "invoice" in txt and "unpaid" not in txt):
        return await invoice_tool(action="filter_by_status", status="paid")
    if re.search(r"\bunpaid\s+invoices?\b", txt) or (re.search(r"\b(unpaid|pending|due)\b", txt) and "invoice" in txt):
        return await invoice_tool(action="filter_by_status", status="unpaid")
    m = re.search(r"invoices?\s+(?:for|of)\s+([a-zA-Z ]+)", txt)
    if m:
        return await invoice_tool(action="list_invoices", customer_name=m.group(1).strip())

    return await invoice_tool(action="list_invoices")


# Register a plain-text chat endpoint that forwards to the appropriate MCP tool
@mcp.custom_route("/chat", methods=["POST"])
async def chat_endpoint(request: Request) -> Response:
    """Receive a JSON {"message": "..."} and invoke the appropriate MCP tool.
    The response is the raw JSON result from the tool.
    """
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"success": False, "error": "Invalid JSON payload"}, status_code=400)

    user_msg = payload.get("message", "")
    try:
        result = await dispatch_tool_query(user_msg)
    except Exception as exc:
        return JSONResponse({"success": False, "error": str(exc)}, status_code=500)

    return JSONResponse(result)


# Register all tools with the MCP instance
register_tools(mcp)


if __name__ == "__main__":
    # Run the server using streamable HTTP transport
    mcp.run(
        transport="streamable-http",
        host=settings.mcp_host,
        port=settings.mcp_port,
    )