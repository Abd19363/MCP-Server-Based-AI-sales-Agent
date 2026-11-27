"""Preconfigured Conversational Checkout MCP Tools."""

from typing import Any, Dict, Optional
try:
    from mcp.server.mcpserver import MCPServer as FastMCP
except ImportError:
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError:
        from mcp.server import FastMCP

from services.erp_client import erp_client, ERPClientError
from services.shopify_client import ShopifyClient


def register_checkout_tools(mcp: FastMCP) -> None:
    """Register customer profile and preconfigured checkout tools."""
    mcp.tool(
        name="get_customer_profile",
        description=(
            "Retrieve the customer's preconfigured ERP profile including saved "
            "customer_id, email, and shipping_address coordinates."
        ),
    )(get_customer_profile)

    mcp.tool(
        name="execute_preconfigured_order",
        description=(
            "Execute a frictionless preconfigured checkout: polls the customer's ERP "
            "billing/shipping metadata, creates a Shopify Draft Order invoice URL, and "
            "locks/deducts the corresponding warehouse stock on the ERP backend."
        ),
    )(execute_preconfigured_order)


async def get_customer_profile(customer_query: Optional[str] = None) -> Dict[str, Any]:
    """Fetch preconfigured customer profile from the ERP backend."""
    try:
        profile = await erp_client.get_customer_profile(customer_query=customer_query)
        return {"success": True, "profile": profile}
    except ERPClientError as exc:
        return {"success": False, "error": str(exc)}


async def execute_preconfigured_order(
    variant_id: int,
    quantity: int = 1,
    sku: Optional[str] = None,
    customer_query: Optional[str] = None,
) -> Dict[str, Any]:
    """Create a Shopify Draft Order using preconfigured ERP customer metadata and reserve ERP stock.

    Args:
        variant_id: Shopify variant ID to purchase.
        quantity: Number of units to order (must be >= 1).
        sku: Optional ERP SKU/product identifier; resolved from Shopify variant if omitted.
        customer_query: Optional customer name or email to select a specific ERP profile.
    """
    if quantity <= 0:
        return {"success": False, "error": "Quantity must be at least 1."}

    # 1. Poll preconfigured customer profile from ERP
    try:
        profile = await erp_client.get_customer_profile(customer_query=customer_query)
    except ERPClientError as exc:
        return {"success": False, "error": f"Failed to retrieve customer profile: {exc}"}

    client = ShopifyClient()
    draft_order_id: Optional[int] = None

    try:
        # 2. Resolve SKU from Shopify variant if not explicitly supplied
        resolved_sku = sku
        variant_title = None
        if not resolved_sku:
            v_res = await client.get(f"/variants/{variant_id}.json")
            variant = v_res.get("variant") or {}
            resolved_sku = variant.get("sku") or variant.get("title")
            variant_title = variant.get("title")

        if not resolved_sku:
            return {
                "success": False,
                "error": f"Could not resolve an ERP SKU for Shopify variant_id={variant_id}.",
            }

        # 3. Pre-check ERP stock before creating the Shopify Draft Order
        warehouse_stock = await erp_client.get_warehouse_stock()
        matched_erp = warehouse_stock.get(resolved_sku)
        if matched_erp and int(matched_erp.get("stock", 0)) < quantity:
            return {
                "success": False,
                "error": (
                    f"Insufficient ERP stock for '{resolved_sku}' "
                    f"(requested {quantity}, available {matched_erp.get('stock', 0)})."
                ),
            }

        # 4. Create Shopify Draft Order with preconfigured customer email & shipping address
        draft_payload = {
            "draft_order": {
                "line_items": [{"variant_id": variant_id, "quantity": quantity}],
                "email": profile.get("email"),
                "shipping_address": profile.get("shipping_address"),
                "use_customer_default_address": False,
                "note": f"Preconfigured order for {profile.get('customer_id', 'CUST')}",
            }
        }
        draft_res = await client.post("/draft_orders.json", json=draft_payload)
        draft_order = draft_res.get("draft_order") or {}
        draft_order_id = draft_order.get("id")
        invoice_url = draft_order.get("invoice_url")

        # 5. Lock / deduct warehouse allocation on the ERP backend
        try:
            reservation = await erp_client.reserve_stock(resolved_sku, qty=quantity)
        except ERPClientError as exc:
            # Roll back the Draft Order if ERP stock reservation fails
            if draft_order_id is not None:
                try:
                    await client.request("DELETE", f"/draft_orders/{draft_order_id}.json")
                except Exception:
                    pass
            return {
                "success": False,
                "error": f"ERP stock reservation failed (Draft Order rolled back): {exc}",
            }

        return {
            "success": True,
            "draft_order_id": draft_order_id,
            "draft_order_name": draft_order.get("name"),
            "invoice_url": invoice_url,
            "checkout_url": invoice_url,
            "status": draft_order.get("status"),
            "total_price": draft_order.get("total_price"),
            "variant_id": variant_id,
            "variant_title": variant_title,
            "quantity": quantity,
            "erp_reservation": reservation,
            "customer": profile,
        }
    except Exception as exc:
        return {"success": False, "error": f"Preconfigured checkout failed: {exc}"}
    finally:
        await client.close()

