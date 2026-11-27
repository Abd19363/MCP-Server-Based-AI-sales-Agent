"""Shopify Store MCP Tool implementation."""

from typing import Any, Dict, List, Optional
try:
    from mcp.server.mcpserver import MCPServer as FastMCP
except ImportError:
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError:
        from mcp.server import FastMCP

from services.shopify_client import ShopifyClient
from tools.schemas import ShopifyAction


def register_shopify_tools(mcp: FastMCP) -> None:
    """Register Shopify tools with the FastMCP instance."""
    mcp.tool(
        name="shopify_tool",
        description=(
            "Query and inspect live products, inventory, and variants from the connected Shopify store. "
            "Supports actions: 'list_products', 'get_product', 'search_products', 'check_stock'."
        ),
    )(shopify_tool)


def _format_product(p: Dict[str, Any]) -> Dict[str, Any]:
    """Helper to extract clean, relevant product fields."""
    variants = p.get("variants", [])
    formatted_variants = []
    total_inventory = 0
    for v in variants:
        qty = v.get("inventory_quantity") or 0
        total_inventory += qty
        formatted_variants.append({
            "variant_id": v.get("id"),
            "title": v.get("title"),
            "price": v.get("price"),
            "sku": v.get("sku"),
            "inventory_quantity": qty,
        })

    return {
        "id": p.get("id"),
        "title": p.get("title"),
        "vendor": p.get("vendor"),
        "product_type": p.get("product_type"),
        "status": p.get("status"),
        "total_inventory": total_inventory,
        "variants": formatted_variants,
    }


async def shopify_tool(
    action: str,
    product_id: Optional[int] = None,
    search: Optional[str] = None,
    threshold: int = 5,
    limit: int = 20,
) -> Dict[str, Any]:
    """Perform queries and inspections on the connected Shopify store.

    Args:
        action: Action to perform ('list_products', 'get_product', 'search_products', 'check_stock').
        product_id: Integer ID of product in Shopify (required for 'get_product' by ID).
        search: Keyword to search by product title, description, or SKU.
        threshold: Quantity threshold for 'check_stock' (defaults to 5).
        limit: Maximum number of products to retrieve (defaults to 20).
    """
    client = ShopifyClient()
    try:
        action_norm = action.strip().lower()

        # -------------------------------------------------------------
        # Action: get_product
        # -------------------------------------------------------------
        if action_norm == ShopifyAction.GET_PRODUCT:
            if product_id is not None:
                try:
                    res = await client.get(f"/products/{product_id}.json")
                    product = res.get("product")
                    if not product:
                        return {"success": False, "error": f"Product with ID {product_id} not found."}
                    return {
                        "success": True,
                        "action": action_norm,
                        "product": _format_product(product),
                    }
                except Exception as exc:
                    return {"success": False, "error": str(exc)}

            if search:
                res = await client.get("/products.json", params={"limit": 50})
                prods = res.get("products", [])
                q = search.strip().lower()
                matched = [p for p in prods if q in (p.get("title") or "").lower()]
                if not matched:
                    return {"success": False, "error": f"No product found matching '{search}'."}
                return {
                    "success": True,
                    "action": action_norm,
                    "product": _format_product(matched[0]),
                }

            return {
                "success": False,
                "error": "Argument 'product_id' or 'search' is required for action 'get_product'.",
            }

        # -------------------------------------------------------------
        # Action: search_products
        # -------------------------------------------------------------
        elif action_norm == ShopifyAction.SEARCH_PRODUCTS:
            if not search:
                return {
                    "success": False,
                    "error": "Argument 'search' is required for action 'search_products'.",
                }
            query_lower = search.strip().lower()
            res = await client.get("/products.json", params={"limit": 50})
            products = res.get("products", [])
            matches = []
            for p in products:
                title = (p.get("title") or "").lower()
                body = (p.get("body_html") or "").lower()
                skus = [str(v.get("sku") or "").lower() for v in p.get("variants", [])]
                if query_lower in title or query_lower in body or any(query_lower in s for s in skus):
                    matches.append(_format_product(p))

            return {
                "success": True,
                "action": action_norm,
                "query": search,
                "total_matches": len(matches),
                "products": matches,
            }

        # -------------------------------------------------------------
        # Action: check_stock
        # -------------------------------------------------------------
        elif action_norm == ShopifyAction.CHECK_STOCK:
            res = await client.get("/products.json", params={"limit": 50})
            products = res.get("products", [])
            stock_report = []
            for p in products:
                formatted = _format_product(p)
                # If threshold is given, check if any variant or total inventory <= threshold
                low_variants = [
                    v for v in formatted["variants"] if v["inventory_quantity"] <= threshold
                ]
                if low_variants:
                    stock_report.append({
                        "id": formatted["id"],
                        "title": formatted["title"],
                        "total_inventory": formatted["total_inventory"],
                        "low_variants": low_variants,
                    })

            return {
                "success": True,
                "action": action_norm,
                "threshold": threshold,
                "total_low_stock_products": len(stock_report),
                "items": stock_report,
            }

        # -------------------------------------------------------------
        # Action: list_products (Default)
        # -------------------------------------------------------------
        elif action_norm == ShopifyAction.LIST_PRODUCTS:
            res = await client.get("/products.json", params={"limit": limit})
            products = [_format_product(p) for p in res.get("products", [])]
            return {
                "success": True,
                "action": action_norm,
                "count": len(products),
                "products": products,
            }

        else:
            valid_actions = [a.value for a in ShopifyAction]
            return {
                "success": False,
                "error": f"Invalid action '{action}'. Supported actions: {valid_actions}",
            }

    except Exception as exc:
        return {
            "success": False,
            "error": f"Shopify API error: {str(exc)}",
        }
    finally:
        await client.close()
