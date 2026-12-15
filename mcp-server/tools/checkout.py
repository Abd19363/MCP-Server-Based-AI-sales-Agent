"""Preconfigured Conversational Checkout MCP Tools."""

from typing import Any, Dict, List, Optional

try:
    from mcp.server.mcpserver import MCPServer as FastMCP
except ImportError:
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError:
        from mcp.server import FastMCP

from services.erp_client import erp_client, ERPClientError, ERPNotFoundError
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
            "billing/shipping metadata, creates a Shopify Draft Order invoice URL, "
            "creates an ERP invoice (or reserves starter-kit stock), and deducts ERP warehouse stock."
        ),
    )(execute_preconfigured_order)


async def get_customer_profile(customer_query: Optional[str] = None) -> Dict[str, Any]:
    """Fetch preconfigured customer profile from the ERP backend."""
    try:
        profile = await erp_client.get_customer_profile(customer_query=customer_query)
        return {"success": True, "profile": profile}
    except ERPClientError as exc:
        return {"success": False, "error": str(exc)}


def _match_erp_record(
    warehouse_stock: Dict[str, Dict[str, Any]],
    *,
    sku: Optional[str],
    variant_id: int,
    variant_title: Optional[str],
    shopify_product_id: Optional[int],
) -> Optional[Dict[str, Any]]:
    """Find matching ERP warehouse stock entry by SKU, Shopify ID, or name."""
    if sku and sku in warehouse_stock:
        return warehouse_stock[sku]

    sku_lower = (sku or "").strip().lower()
    title_lower = (variant_title or "").strip().lower()

    for key, entry in warehouse_stock.items():
        if entry.get("shopify_variant_id") == variant_id:
            return entry
        if shopify_product_id is not None and entry.get("shopify_product_id") == shopify_product_id:
            return entry
        if sku_lower and (key.lower() == sku_lower or (entry.get("sku") or "").strip().lower() == sku_lower):
            return entry

    if title_lower and title_lower != "default title":
        for entry in warehouse_stock.values():
            if (entry.get("name") or "").strip().lower() == title_lower:
                return entry
    return None


async def execute_order_lines(
    line_items: List[Dict[str, Any]],
    customer_query: Optional[str] = None,
) -> Dict[str, Any]:
    """Create a multi-item or single-item Shopify Draft Order and sync ERP stock/invoice."""
    if not line_items:
        return {"success": False, "error": "Order must contain at least one item."}

    for li in line_items:
        if int(li.get("quantity", 0)) <= 0:
            return {"success": False, "error": "Quantity must be at least 1 for every item."}

    try:
        profile = await erp_client.get_customer_profile(customer_query=customer_query)
    except ERPClientError as exc:
        return {"success": False, "error": f"Failed to retrieve customer profile: {exc}"}

    client = ShopifyClient()
    draft_order_id: Optional[int] = None

    try:
        warehouse_stock = await erp_client.get_warehouse_stock()
        resolved_items: List[Dict[str, Any]] = []

        for li in line_items:
            vid = int(li["variant_id"])
            qty = int(li["quantity"])
            resolved_sku = li.get("sku")
            variant_title = li.get("name")
            shopify_product_id = None

            if not resolved_sku or variant_title is None:
                v_res = await client.get(f"/variants/{vid}.json")
                variant = v_res.get("variant") or {}
                resolved_sku = resolved_sku or variant.get("sku") or variant.get("title")
                variant_title = variant_title or variant.get("title")
                shopify_product_id = variant.get("product_id")

            if not resolved_sku:
                return {
                    "success": False,
                    "error": f"Could not resolve an ERP SKU for Shopify variant_id={vid}.",
                }

            matched_erp = _match_erp_record(
                warehouse_stock,
                sku=resolved_sku,
                variant_id=vid,
                variant_title=variant_title,
                shopify_product_id=shopify_product_id,
            )
            if matched_erp and int(matched_erp.get("stock", 0)) < qty:
                return {
                    "success": False,
                    "error": (
                        f"Insufficient ERP stock for '{matched_erp.get('name', resolved_sku)}' "
                        f"(requested {qty}, available {matched_erp.get('stock', 0)})."
                    ),
                }

            erp_key = (matched_erp.get("sku") if matched_erp else None) or resolved_sku
            erp_pid = matched_erp.get("product_id") if matched_erp else li.get("erp_product_id")

            resolved_items.append(
                {
                    "variant_id": vid,
                    "quantity": qty,
                    "sku": resolved_sku,
                    "erp_key": erp_key,
                    "erp_product_id": erp_pid,
                    "variant_title": variant_title,
                }
            )

        draft_payload = {
            "draft_order": {
                "line_items": [
                    {"variant_id": item["variant_id"], "quantity": item["quantity"]}
                    for item in resolved_items
                ],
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

        erp_invoice: Optional[Dict[str, Any]] = None
        reservations: List[Dict[str, Any]] = []
        can_create_invoice = all(item.get("erp_product_id") is not None for item in resolved_items)

        try:
            if can_create_invoice:
                try:
                    erp_invoice = await erp_client.create_invoice(
                        customer_name=profile.get("name") or profile.get("email") or "Valued Customer",
                        customer_email=profile.get("email"),
                        items=[
                            {
                                "product_id": int(item["erp_product_id"]),
                                "quantity": item["quantity"],
                            }
                            for item in resolved_items
                        ],
                        status="unpaid",
                        shopify_draft_order_id=draft_order_id,
                        checkout_url=invoice_url,
                        source="mcp_checkout",
                        deduct_stock=True,
                    )
                except ERPNotFoundError:
                    can_create_invoice = False

            if not can_create_invoice:
                for item in resolved_items:
                    res = await erp_client.reserve_stock(item["erp_key"], qty=item["quantity"])
                    reservations.append(res)
        except ERPClientError as exc:
            if draft_order_id is not None:
                try:
                    if hasattr(client, "delete"):
                        await client.delete(f"/draft_orders/{draft_order_id}.json")
                    else:
                        await client.request("DELETE", f"/draft_orders/{draft_order_id}.json")
                except Exception:
                    pass
            return {
                "success": False,
                "error": f"ERP invoice/stock reservation failed (Draft Order rolled back): {exc}",
            }

        first_item = resolved_items[0]
        single_reservation = (
            reservations[0]
            if len(reservations) == 1
            else (
                {"status": "invoiced", "erp_invoice_id": erp_invoice.get("id")}
                if erp_invoice
                else {"reservations": reservations}
            )
        )

        return {
            "success": True,
            "draft_order_id": draft_order_id,
            "draft_order_name": draft_order.get("name"),
            "invoice_url": invoice_url,
            "checkout_url": invoice_url,
            "status": draft_order.get("status"),
            "total_price": draft_order.get("total_price"),
            "erp_invoice_id": erp_invoice.get("id") if erp_invoice else None,
            "erp_invoice_status": erp_invoice.get("status") if erp_invoice else None,
            "erp_invoice": erp_invoice,
            "variant_id": first_item["variant_id"],
            "variant_title": first_item["variant_title"],
            "quantity": sum(i["quantity"] for i in resolved_items),
            "items": resolved_items,
            "erp_reservation": single_reservation,
            "customer": profile,
        }
    except Exception as exc:
        return {"success": False, "error": f"Preconfigured checkout failed: {exc}"}
    finally:
        await client.close()


async def execute_preconfigured_order(
    variant_id: int,
    quantity: int = 1,
    sku: Optional[str] = None,
    customer_query: Optional[str] = None,
) -> Dict[str, Any]:
    """Create a Shopify Draft Order using preconfigured ERP customer metadata and reserve/invoice stock."""
    return await execute_order_lines(
        [{"variant_id": variant_id, "quantity": quantity, "sku": sku}],
        customer_query=customer_query,
    )
