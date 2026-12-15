"""Shopping Cart MCP Tools for multi-item conversational ordering."""

from typing import Any, Dict, Optional

try:
    from mcp.server.mcpserver import MCPServer as FastMCP
except ImportError:
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError:
        from mcp.server import FastMCP

from services.cart_service import cart_service
from services.erp_client import erp_client, ERPClientError
from services.shopify_client import ShopifyClient
from services.sync_engine import fetch_all_shopify_products
from tools.checkout import execute_order_lines


def register_cart_tools(mcp: FastMCP) -> None:
    """Register shopping cart management and checkout tools."""
    mcp.tool(
        name="add_to_cart",
        description=(
            "Add a product to the customer's shopping cart by variant_id, SKU, or product name, "
            "validating live stock before adding."
        ),
    )(add_to_cart)

    mcp.tool(
        name="view_cart",
        description="Inspect current items, quantities, and subtotal in the customer's cart.",
    )(view_cart)

    mcp.tool(
        name="update_cart_item",
        description="Update item quantity (or remove if 0) in the shopping cart.",
    )(update_cart_item)

    mcp.tool(
        name="remove_from_cart",
        description="Remove a specific product from the shopping cart.",
    )(remove_from_cart)

    mcp.tool(
        name="clear_cart",
        description="Empty all items from the shopping cart.",
    )(clear_cart)

    mcp.tool(
        name="checkout_cart",
        description=(
            "Checkout all items in the shopping cart at once: creates a consolidated Shopify Draft Order "
            "checkout URL, creates an unpaid ERP invoice, and reserves warehouse stock."
        ),
    )(checkout_cart)


async def _resolve_purchasable_product(
    *,
    variant_id: Optional[int] = None,
    sku: Optional[str] = None,
    product_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Resolve Shopify variant details paired with ERP stock/product_id."""
    erp_stock = await erp_client.get_warehouse_stock()
    client = ShopifyClient()
    try:
        shopify_products = await fetch_all_shopify_products(client, limit=250)
    finally:
        await client.close()

    target_sku = (sku or "").strip().lower()
    target_name = (product_name or "").strip().lower()

    matched_prod = None
    matched_var = None

    for p in shopify_products:
        title = (p.get("title") or "").strip().lower()
        for v in p.get("variants") or []:
            v_id = v.get("id")
            v_sku = (v.get("sku") or "").strip().lower()
            if variant_id is not None and v_id == int(variant_id):
                matched_prod, matched_var = p, v
                break
            if target_sku and v_sku == target_sku:
                matched_prod, matched_var = p, v
                break
        if matched_var:
            break
        if target_name and (title == target_name or target_name in title):
            variants = p.get("variants") or []
            if variants:
                matched_prod, matched_var = p, variants[0]
                break

    if not matched_var:
        raise ValueError(
            "Product is not available with a Shopify variant_id. "
            "Check product name/SKU or run sync_erp_to_shopify first."
        )

    v_id = int(matched_var["id"])
    v_sku = (matched_var.get("sku") or "").strip() or f"SHOPIFY-{matched_prod.get('id')}"
    title = matched_prod.get("title") or v_sku
    price = float(matched_var.get("price") or 0.0)
    spid = matched_prod.get("id")

    erp_match = erp_stock.get(v_sku)
    if not erp_match:
        for entry in erp_stock.values():
            if (
                entry.get("shopify_variant_id") == v_id
                or (spid is not None and entry.get("shopify_product_id") == spid)
                or (entry.get("sku") or "").strip().lower() == v_sku.lower()
                or (entry.get("name") or "").strip().lower() == title.strip().lower()
            ):
                erp_match = entry
                break

    stock = (
        int(erp_match.get("stock", 0))
        if erp_match
        else int(matched_var.get("inventory_quantity") or 0)
    )
    return {
        "variant_id": v_id,
        "sku": (erp_match.get("sku") if erp_match else None) or v_sku,
        "name": title,
        "price": price,
        "available_stock": stock,
        "erp_product_id": erp_match.get("product_id") if erp_match else None,
    }


async def add_to_cart(
    variant_id: Optional[int] = None,
    sku: Optional[str] = None,
    product_name: Optional[str] = None,
    quantity: int = 1,
    session_id: str = "default",
) -> Dict[str, Any]:
    """Add a product to the shopping cart after checking live stock."""
    if variant_id is None and not sku and not product_name:
        return {
            "success": False,
            "error": "Provide at least one of 'variant_id', 'sku', or 'product_name'.",
        }
    try:
        resolved = await _resolve_purchasable_product(
            variant_id=variant_id,
            sku=sku,
            product_name=product_name,
        )
        cart = cart_service.add_item(
            session_id=session_id,
            variant_id=resolved["variant_id"],
            sku=resolved["sku"],
            name=resolved["name"],
            price=resolved["price"],
            quantity=quantity,
            available_stock=resolved["available_stock"],
            erp_product_id=resolved["erp_product_id"],
        )
        return {"success": True, "cart": cart}
    except (ValueError, ERPClientError, Exception) as exc:
        return {"success": False, "error": str(exc)}


async def view_cart(session_id: str = "default") -> Dict[str, Any]:
    """Return the current shopping cart contents."""
    return {"success": True, "cart": cart_service.view_cart(session_id)}


async def update_cart_item(
    identifier: str,
    quantity: int,
    session_id: str = "default",
) -> Dict[str, Any]:
    """Update an item quantity in the shopping cart (or remove when quantity == 0)."""
    try:
        available_stock = None
        if quantity > 0:
            try:
                resolved = await _resolve_purchasable_product(
                    variant_id=int(identifier) if str(identifier).isdigit() else None,
                    sku=identifier,
                    product_name=identifier,
                )
                available_stock = resolved["available_stock"]
            except Exception:
                available_stock = None

        cart = cart_service.update_item(
            session_id=session_id,
            identifier=identifier,
            quantity=quantity,
            available_stock=available_stock,
        )
        return {"success": True, "cart": cart}
    except (ValueError, KeyError) as exc:
        return {"success": False, "error": str(exc)}


async def remove_from_cart(
    identifier: str,
    session_id: str = "default",
) -> Dict[str, Any]:
    """Remove an item from the shopping cart."""
    try:
        cart = cart_service.remove_item(session_id=session_id, identifier=identifier)
        return {"success": True, "cart": cart}
    except KeyError as exc:
        return {"success": False, "error": str(exc)}


async def clear_cart(session_id: str = "default") -> Dict[str, Any]:
    """Clear all items from the shopping cart."""
    return {"success": True, "cart": cart_service.clear_cart(session_id)}


async def checkout_cart(
    session_id: str = "default",
    customer_query: Optional[str] = None,
) -> Dict[str, Any]:
    """Convert all shopping cart items into a Shopify Draft Order + ERP Invoice and clear the cart."""
    cart = cart_service.view_cart(session_id)
    if not cart["items"]:
        return {"success": False, "error": "Shopping cart is empty."}

    res = await execute_order_lines(cart["items"], customer_query=customer_query)
    if res.get("success"):
        cart_service.clear_cart(session_id)
    return res

