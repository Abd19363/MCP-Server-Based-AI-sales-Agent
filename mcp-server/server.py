"""ERP MCP Server entry point.

Implements an independent FastMCP server exposing ERP & Shopify Agentic Commerce
capabilities over Streamable HTTP transport (`/mcp`), plus Shopify webhook
endpoints (`/webhooks/shopify`), internal ERP sync hooks, and HTTP tool routes.
"""

from contextlib import asynccontextmanager
import json
import re
import os
from typing import Any, Dict

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
import uvicorn

from config import settings

try:
    from mcp.server.mcpserver import MCPServer as FastMCP
except ImportError:
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError:
        from mcp.server import FastMCP

from services.erp_client import erp_client
from services.shopify_client import ShopifyClient, verify_shopify_webhook_hmac
from services.sync_engine import auto_sync_manager, handle_shopify_webhook
from tools import (
    register_tools,
    sync_erp_to_shopify,
    sync_shopify_to_erp,
    reconcile_shopify_orders,
    configure_auto_sync,
    semantic_product_search,
    get_customer_profile,
    execute_preconfigured_order,
    add_to_cart,
    view_cart,
    clear_cart,
    checkout_cart,
)
from tools.invoices import invoice_tool
from tools.inventory import inventory_tool
from tools.shopify import shopify_tool

# Initialize FastMCP Server
mcp = FastMCP(
    name="Inventory-Invoicing ERP MCP Server",
    instructions=(
        "MCP Server providing integration with the Inventory-Invoicing ERP application "
        "and Shopify Storefront. Supports bi-directional catalog synchronization, webhooks, "
        "semantic merchandising, shopping cart management, and preconfigured conversational checkout."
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


@mcp.tool(name="health_check", description="Health and auto-sync status check for the MCP server.")
async def health_check() -> dict:
    """Return server health and background auto-sync status."""
    return {
        "status": "ok",
        "host": settings.mcp_host,
        "port": settings.mcp_port,
        "auto_sync": auto_sync_manager.status(),
    }


def _unwrap_mcp_result(raw_result: Any) -> Any:
    """Normalize FastMCP `call_tool` result objects into JSON-serializable dicts."""
    if isinstance(raw_result, dict):
        return raw_result
    content = getattr(raw_result, "content", None)
    if content and isinstance(content, list):
        first = content[0]
        text = getattr(first, "text", None)
        if text:
            try:
                return json.loads(text)
            except Exception:
                return {"text": text}
    return {"result": str(raw_result)}


# ----------------------------------------------------------------------
# Intent parser & dispatcher for `/chat` endpoint
# ----------------------------------------------------------------------
async def _resolve_item_for_chat(query_text: str) -> Dict[str, Any] | None:
    """Resolve natural-language item reference to a Shopify-ready match via semantic search."""
    search_res = await semantic_product_search(natural_language_query=query_text, top_k=3, source="all")
    matches = search_res.get("matches") or []
    for m in matches:
        if m.get("variant_id") is not None:
            return m
    return matches[0] if matches else None


async def dispatch_tool_query(msg: str) -> dict:
    """Route natural-language messages across sync, cart, checkout, semantic search, ERP & Shopify tools."""
    txt = msg.strip().lower()

    # 0A. Order reconciliation & Auto-Sync control
    if re.search(r'\breconcile\b.*\border', txt) or "sync orders" in txt:
        return await reconcile_shopify_orders()
    if "auto sync status" in txt or "auto-sync status" in txt:
        return await configure_auto_sync()

    # 0B. Bi-Directional Catalog Sync
    if re.search(r'\b(sync|synchronize|synchronise|import)\b', txt) and "shopify" in txt:
        if re.search(r'shopify\s+to\s+erp|from\s+shopify', txt):
            return await sync_shopify_to_erp()
        return await sync_erp_to_shopify()

    # 0C. Shopping Cart Flows
    if re.search(r'\b(view|show|check|what.?s in)\b.*\bcart\b', txt) or txt == "cart":
        return await view_cart()
    if re.search(r'\b(clear|empty)\b.*\bcart\b', txt):
        return await clear_cart()
    if re.search(r'\bcheckout\s+(?:my\s+)?cart\b', txt):
        return await checkout_cart()

    m_cart_add = re.search(r'\badd\s+(?:(\d+)\s+)?(.+?)\s+to\s+(?:my\s+)?cart\b', txt)
    if m_cart_add:
        qty = int(m_cart_add.group(1) or 1)
        item_phrase = m_cart_add.group(2).strip()
        resolved = await _resolve_item_for_chat(item_phrase)
        if not resolved:
            return {"success": False, "error": f"Could not find a product matching '{item_phrase}'."}
        return await add_to_cart(
            variant_id=resolved.get("variant_id"),
            sku=resolved.get("sku"),
            product_name=resolved.get("name"),
            quantity=qty,
        )

    # 0D. Customer Profile
    if re.search(r'\b(my\s+profile|customer\s+profile|shipping\s+address|delivery\s+address)\b', txt):
        return await get_customer_profile()

    # 0E. Direct Conversational Checkout / Purchase
    m_buy = re.search(
        r'\b(?:buy|purchase|order|checkout)\s+(?:(\d+)\s+)?(?:units?\s+of\s+)?(.+?)$',
        txt,
    )
    if m_buy and "invoice" not in txt and "history" not in txt:
        qty = int(m_buy.group(1) or 1)
        item_phrase = re.sub(r'\b(please|now|for me|immediately)\b', '', m_buy.group(2)).strip()
        if item_phrase:
            resolved = await _resolve_item_for_chat(item_phrase)
            if not resolved:
                return {"success": False, "error": f"No product found matching '{item_phrase}'."}
            if resolved.get("variant_id") is None:
                return {
                    "success": False,
                    "error": (
                        f"'{resolved.get('name')}' exists in ERP but is not synced to Shopify yet. "
                        "Run sync_erp_to_shopify first."
                    ),
                }
            return await execute_preconfigured_order(
                variant_id=int(resolved["variant_id"]),
                quantity=qty,
                sku=resolved.get("sku"),
            )

    # 0F. Semantic Product Discovery
    if re.search(r'\b(need something|looking for|recommend|waterproof|semantic|suggest|find me)\b', txt):
        return await semantic_product_search(natural_language_query=msg)

    # 1. Shopify Store Intents
    is_shopify = bool(re.search(r'\b(shopify|store|online store|ecommerce)\b', txt))
    if is_shopify:
        if any(w in txt for w in ["low stock", "stock", "quantity", "inventory"]):
            m_lt = re.search(r'(?:less than|<|under|below|<=)\s*(\d+)', txt)
            threshold = int(m_lt.group(1)) if m_lt else 10
            return await shopify_tool(action="check_stock", threshold=threshold)

        m_search = re.search(
            r'(?:find|search|lookup|about)\s+(?:for\s+|about\s+)?([a-zA-Z0-9\s]+?)(?:\s+(?:on|in|from)\s+shopify|\s*$)',
            txt,
        )
        if m_search:
            kw = m_search.group(1).strip()
            if kw and not any(
                kw == w or kw == f"me {w}" for w in ["products", "product", "items", "item", "all", "everything"]
            ):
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

    # 3. Invoice Intents
    if re.search(r"\bpaid\s+invoices?\b", txt) or (re.search(r"\bpaid\b", txt) and "invoice" in txt and "unpaid" not in txt):
        return await invoice_tool(action="filter_by_status", status="paid")
    if re.search(r"\bunpaid\s+invoices?\b", txt) or (re.search(r"\b(unpaid|pending|due)\b", txt) and "invoice" in txt):
        return await invoice_tool(action="filter_by_status", status="unpaid")
    m = re.search(r"invoices?\s+(?:for|of)\s+([a-zA-Z ]+)", txt)
    if m:
        return await invoice_tool(action="list_invoices", customer_name=m.group(1).strip())

    return await invoice_tool(action="list_invoices")


# ----------------------------------------------------------------------
# Custom HTTP Endpoints (Health, Webhooks, Internal Sync, Tool Bridge, Chat)
# ----------------------------------------------------------------------
@mcp.custom_route("/health", methods=["GET"])
async def http_health(request: Request) -> Response:
    return JSONResponse(await health_check())


@mcp.custom_route("/chat", methods=["POST"])
async def chat_endpoint(request: Request) -> Response:
    """Receive JSON {"message": "..."} and invoke the matching MCP tool."""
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


@mcp.custom_route("/api/tools", methods=["GET"])
async def list_tools_http(request: Request) -> Response:
    """Expose registered MCP tool schemas over HTTP JSON for the ERP backend LLM."""
    tools = await mcp.list_tools()
    serialized = []
    for t in tools:
        schema = (
            t.input_schema
            if hasattr(t, "input_schema")
            else getattr(t, "inputSchema", {"type": "object", "properties": {}})
        )
        serialized.append(
            {
                "name": t.name,
                "description": t.description or "",
                "input_schema": schema,
            }
        )
    return JSONResponse({"tools": serialized})


@mcp.custom_route("/api/tools/{tool_name}", methods=["POST"])
async def call_tool_http(request: Request) -> Response:
    """Invoke a registered MCP tool over HTTP JSON."""
    tool_name = request.path_params.get("tool_name", "")
    try:
        args = await request.json()
        if not isinstance(args, dict):
            args = {}
    except Exception:
        args = {}

    try:
        raw_res = await mcp.call_tool(tool_name, args)
        return JSONResponse(_unwrap_mcp_result(raw_res))
    except Exception as exc:
        return JSONResponse({"success": False, "error": str(exc)}, status_code=400)


@mcp.custom_route("/webhooks/shopify", methods=["POST"])
@mcp.custom_route("/webhooks/shopify/{topic:path}", methods=["POST"])
async def shopify_webhook_endpoint(request: Request) -> Response:
    """Receive and verify Shopify webhooks (`products/*`, `inventory_levels/update`, `orders/*`)."""
    raw_body = await request.body()
    secret = (settings.shopify_webhook_secret or settings.shopify_client_secret).strip()
    hmac_header = request.headers.get("X-Shopify-Hmac-Sha256")

    if secret and not verify_shopify_webhook_hmac(raw_body, hmac_header, secret=secret):
        return JSONResponse(
            {"success": False, "error": "Invalid Shopify webhook HMAC signature."},
            status_code=401,
        )

    topic = (
        request.headers.get("X-Shopify-Topic")
        or request.path_params.get("topic")
        or ""
    ).strip()

    try:
        payload = json.loads(raw_body.decode("utf-8")) if raw_body else {}
    except Exception:
        return JSONResponse({"success": False, "error": "Invalid JSON webhook payload."}, status_code=400)

    try:
        result = await handle_shopify_webhook(topic, payload)
        return JSONResponse(result)
    except Exception as exc:
        return JSONResponse({"success": False, "error": str(exc)}, status_code=500)


@mcp.custom_route("/internal/erp-event", methods=["POST"])
async def internal_erp_event(request: Request) -> Response:
    """Handle change notifications pushed from ERP backend on product CRUD."""
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"success": False, "error": "Invalid JSON payload"}, status_code=400)

    event = (payload.get("event") or "").strip().lower()
    if event in ("product.created", "product.updated"):
        if settings.shopify_shop.strip():
            result = await sync_erp_to_shopify(sync_stock=True)
            return JSONResponse({"success": True, "event": event, "sync_result": result})
        return JSONResponse({"success": True, "event": event, "skipped": "SHOPIFY_SHOP not set"})

    if event == "product.deleted":
        shopify_product_id = str(payload.get("shopify_product_id") or "").strip()
        if settings.shopify_shop.strip() and shopify_product_id:
            try:
                client = ShopifyClient()
                try:
                    await client.delete(f"products/{shopify_product_id}.json")
                finally:
                    await client.close()
                return JSONResponse({"success": True, "event": event, "deleted_shopify_product_id": shopify_product_id})
            except Exception as exc:
                return JSONResponse({"success": False, "event": event, "error": str(exc)}, status_code=502)
        return JSONResponse({"success": True, "event": event, "skipped": "Missing SHOPIFY_SHOP or shopify_product_id"})

    return JSONResponse({"success": True, "event": event, "acknowledged": True})


@mcp.custom_route("/internal/auto-sync", methods=["GET", "POST"])
async def internal_auto_sync(request: Request) -> Response:
    """Inspect, configure, or immediately trigger background polling sync."""
    if request.method == "GET":
        return JSONResponse({"success": True, **auto_sync_manager.status()})

    try:
        payload = await request.json()
    except Exception:
        payload = {}

    res = await configure_auto_sync(
        enabled=payload.get("enabled"),
        interval_seconds=payload.get("interval_seconds"),
        run_now=bool(payload.get("run_now", False)),
    )
    return JSONResponse(res)


# Register all tools with the MCP instance
register_tools(mcp)


def create_app():
    """Build Starlette ASGI app combining MCP Streamable HTTP and background auto-sync."""
    try:
        starlette_app = mcp.streamable_http_app(host=settings.mcp_host)  # type: ignore[call-arg]
    except TypeError:
        starlette_app = mcp.streamable_http_app()
    orig_lifespan = starlette_app.router.lifespan_context

    @asynccontextmanager
    async def combined_lifespan(app_instance):
        async with orig_lifespan(app_instance):
            await auto_sync_manager.start()
            try:
                yield
            finally:
                await auto_sync_manager.stop()

    starlette_app.router.lifespan_context = combined_lifespan
    return starlette_app


app = create_app()


if __name__ == "__main__":
    uvicorn.run(
        app,
        host=settings.mcp_host,
        port=settings.mcp_port,
        log_level="info",
    )
