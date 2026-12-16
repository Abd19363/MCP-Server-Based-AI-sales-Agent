"""Supplier and Vendor MCP Tool implementation."""

from typing import Any, Dict, List, Optional
try:
    from mcp.server.mcpserver import MCPServer as FastMCP
except ImportError:
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError:
        from mcp.server import FastMCP

from services.erp_client import erp_client, ERPClientError
from tools.schemas import SupplierAction


def register_supplier_tools(mcp: FastMCP) -> None:
    """Register supplier tools with the FastMCP instance."""
    mcp.tool(
        name="supplier_tool",
        description=(
            "Query and inspect suppliers and their associated product catalog from the ERP system. "
            "Supports actions: 'list_suppliers', 'get_supplier', 'get_supplier_products'."
        ),
    )(supplier_tool)


async def supplier_tool(
    action: str,
    supplier_id: Optional[int] = None,
    search: Optional[str] = None,
) -> Dict[str, Any]:
    """Perform supplier operations on the ERP backend.

    Args:
        action: Action to perform ('list_suppliers', 'get_supplier', 'get_supplier_products').
        supplier_id: Integer ID of supplier (required for 'get_supplier' and 'get_supplier_products').
        search: Search keyword matching supplier name, email, or phone.
    """
    try:
        action_norm = action.strip().lower()

        # -------------------------------------------------------------
        # Action: get_supplier
        # -------------------------------------------------------------
        if action_norm == SupplierAction.GET_SUPPLIER:
            if supplier_id is None:
                return {
                    "success": False,
                    "error": "Argument 'supplier_id' is required for action 'get_supplier'.",
                }
            supplier = await erp_client.get_supplier(supplier_id)
            return {
                "success": True,
                "action": action_norm,
                "supplier": supplier,
            }

        # -------------------------------------------------------------
        # Action: get_supplier_products
        # -------------------------------------------------------------
        elif action_norm == SupplierAction.GET_SUPPLIER_PRODUCTS:
            if supplier_id is None:
                return {
                    "success": False,
                    "error": "Argument 'supplier_id' is required for action 'get_supplier_products'.",
                }
            supplier = await erp_client.get_supplier(supplier_id)
            products = await erp_client.get_products()
            sup_name_lower = (supplier.get("name") or "").strip().lower()

            supplier_products = [
                p
                for p in products
                if (p.get("supplier_name") or "").strip().lower() == sup_name_lower
            ]

            return {
                "success": True,
                "action": action_norm,
                "supplier_id": supplier_id,
                "supplier_name": supplier.get("name"),
                "total_products": len(supplier_products),
                "products": supplier_products,
            }

        # -------------------------------------------------------------
        # Action: list_suppliers (Default / Fallback)
        # -------------------------------------------------------------
        elif action_norm == SupplierAction.LIST_SUPPLIERS:
            suppliers = await erp_client.get_suppliers()

            if search:
                query_lower = search.strip().lower()
                suppliers = [
                    s
                    for s in suppliers
                    if query_lower in (s.get("name") or "").lower()
                    or query_lower in (s.get("email") or "").lower()
                    or query_lower in (s.get("phone") or "").lower()
                ]

            return {
                "success": True,
                "action": action_norm,
                "count": len(suppliers),
                "suppliers": suppliers,
            }

        else:
            valid_actions = [a.value for a in SupplierAction]
            return {
                "success": False,
                "error": f"Invalid action '{action}'. Supported actions: {valid_actions}",
            }

    except ERPClientError as exc:
        return {
            "success": False,
            "error": str(exc),
        }
