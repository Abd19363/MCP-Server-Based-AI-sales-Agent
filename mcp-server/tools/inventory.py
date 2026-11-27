"""Inventory and Product MCP Tool implementation."""

from typing import Any, Dict, List, Optional
try:
    from mcp.server.mcpserver import MCPServer as FastMCP
except ImportError:
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError:
        from mcp.server import FastMCP

from services.erp_client import erp_client, ERPClientError
from tools.schemas import InventoryAction


def register_inventory_tools(mcp: FastMCP) -> None:
    """Register inventory tools with the FastMCP instance."""
    mcp.tool(
        name="inventory_tool",
        description=(
            "Query and inspect products and inventory from the ERP system. "
            "Supports actions: 'list_products', 'get_product', 'check_low_stock', 'search_products'."
        ),
    )(inventory_tool)


async def inventory_tool(
    action: str,
    product_id: Optional[int] = None,
    category: Optional[str] = None,
    search: Optional[str] = None,
    threshold: int = 5,
) -> Dict[str, Any]:
    """Perform inventory operations on the ERP backend.

    Args:
        action: Action to perform ('list_products', 'get_product', 'check_low_stock', 'search_products').
        product_id: Integer ID of product (required for 'get_product').
        category: Optional category name to filter by.
        search: Search query keyword matching product name or description.
        threshold: Quantity threshold for 'check_low_stock' (defaults to 5).
    """
    try:
        action_norm = action.strip().lower()

        # -------------------------------------------------------------
        # Action: get_product
        # -------------------------------------------------------------
        if action_norm == InventoryAction.GET_PRODUCT:
            if product_id is None:
                return {
                    "success": False,
                    "error": "Argument 'product_id' is required for action 'get_product'.",
                }
            product = await erp_client.get_product(product_id)
            return {
                "success": True,
                "action": action_norm,
                "product": product,
            }

        # -------------------------------------------------------------
        # Action: check_low_stock
        # -------------------------------------------------------------
        elif action_norm == InventoryAction.CHECK_LOW_STOCK:
            products = await erp_client.get_products()
            low_stock_items = [
                p for p in products if int(p.get("quantity", 0)) <= threshold
            ]
            return {
                "success": True,
                "action": action_norm,
                "threshold": threshold,
                "total_matching": len(low_stock_items),
                "items": low_stock_items,
            }

        # -------------------------------------------------------------
        # Action: search_products
        # -------------------------------------------------------------
        elif action_norm == InventoryAction.SEARCH_PRODUCTS:
            if not search:
                return {
                    "success": False,
                    "error": "Argument 'search' is required for action 'search_products'.",
                }
            query_lower = search.strip().lower()
            products = await erp_client.get_products()
            matches = [
                p
                for p in products
                if query_lower in (p.get("name") or "").lower()
                or query_lower in (p.get("category") or "").lower()
                or query_lower in (p.get("description") or "").lower()
            ]
            return {
                "success": True,
                "action": action_norm,
                "query": search,
                "total_matches": len(matches),
                "products": matches,
            }

        # -------------------------------------------------------------
        # Action: list_products (Default / Fallback)
        # -------------------------------------------------------------
        elif action_norm == InventoryAction.LIST_PRODUCTS:
            products = await erp_client.get_products()

            if category:
                cat_norm = category.strip().lower()
                products = [
                    p
                    for p in products
                    if (p.get("category") or "").strip().lower() == cat_norm
                ]

            if search:
                query_lower = search.strip().lower()
                products = [
                    p
                    for p in products
                    if query_lower in (p.get("name") or "").lower()
                    or query_lower in (p.get("description") or "").lower()
                ]

            return {
                "success": True,
                "action": action_norm,
                "count": len(products),
                "products": products,
            }

        else:
            valid_actions = [a.value for a in InventoryAction]
            return {
                "success": False,
                "error": f"Invalid action '{action}'. Supported actions: {valid_actions}",
            }

    except ERPClientError as exc:
        return {
            "success": False,
            "error": str(exc),
        }
