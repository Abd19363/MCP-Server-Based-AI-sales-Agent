"""Customer Relationship Intelligence MCP Tool implementation (Aggregated from Invoices)."""

from typing import Any, Dict, List, Optional
try:
    from mcp.server.mcpserver import MCPServer as FastMCP
except ImportError:
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError:
        from mcp.server import FastMCP

from services.erp_client import erp_client, ERPClientError
from tools.schemas import CustomerAction


def register_customer_tools(mcp: FastMCP) -> None:
    """Register customer tools with the FastMCP instance."""
    mcp.tool(
        name="customer_tool",
        description=(
            "Query customer profiles and order histories aggregated from ERP sales invoices. "
            "Supports actions: 'list_customers', 'get_customer_history'."
        ),
    )(customer_tool)


async def customer_tool(
    action: str,
    query: Optional[str] = None,
) -> Dict[str, Any]:
    """Perform customer intelligence operations on ERP invoice records.

    Args:
        action: Action to perform ('list_customers', 'get_customer_history').
        query: Customer name or email search term (required for 'get_customer_history', optional for 'list_customers').
    """
    try:
        action_norm = action.strip().lower()
        invoices = await erp_client.get_invoices()

        # -------------------------------------------------------------
        # Action: get_customer_history
        # -------------------------------------------------------------
        if action_norm == CustomerAction.GET_CUSTOMER_HISTORY:
            if not query:
                return {
                    "success": False,
                    "error": "Argument 'query' (customer name or email) is required for 'get_customer_history'.",
                }
            q_lower = query.strip().lower()
            customer_invoices = [
                inv
                for inv in invoices
                if q_lower in (inv.get("customer_name") or "").lower()
                or q_lower in (inv.get("customer_email") or "").lower()
            ]

            if not customer_invoices:
                return {
                    "success": True,
                    "action": action_norm,
                    "query": query,
                    "found": False,
                    "message": f"No invoices found for customer matching '{query}'.",
                    "invoices": [],
                }

            total_spent = sum(
                float(inv.get("total_amount", 0)) for inv in customer_invoices
            )
            first_cust = customer_invoices[0]

            return {
                "success": True,
                "action": action_norm,
                "found": True,
                "customer_name": first_cust.get("customer_name"),
                "customer_email": first_cust.get("customer_email"),
                "total_invoices": len(customer_invoices),
                "total_spent": round(total_spent, 2),
                "invoices": customer_invoices,
            }

        # -------------------------------------------------------------
        # Action: list_customers (Default / Aggregated)
        # -------------------------------------------------------------
        elif action_norm == CustomerAction.LIST_CUSTOMERS:
            customers_map: Dict[str, Dict[str, Any]] = {}

            for inv in invoices:
                raw_name = (inv.get("customer_name") or "Unknown").strip()
                raw_email = (inv.get("customer_email") or "").strip()
                key = f"{raw_name.lower()}:{raw_email.lower()}"

                amount = float(inv.get("total_amount", 0))
                created_at = inv.get("created_at", "")

                if key not in customers_map:
                    customers_map[key] = {
                        "customer_name": raw_name,
                        "customer_email": raw_email or None,
                        "total_orders": 0,
                        "total_spent": 0.0,
                        "last_order_date": created_at,
                    }

                record = customers_map[key]
                record["total_orders"] += 1
                record["total_spent"] = round(record["total_spent"] + amount, 2)
                if created_at > record["last_order_date"]:
                    record["last_order_date"] = created_at

                customer_list = list(customers_map.values())

            if query:
                q_lower = query.strip().lower()
                customer_list = [
                    c
                    for c in customer_list
                    if q_lower in c["customer_name"].lower()
                    or (c["customer_email"] and q_lower in c["customer_email"].lower())
                ]

            return {
                "success": True,
                "action": action_norm,
                "count": len(customer_list),
                "customers": customer_list,
            }

        else:
            valid_actions = [a.value for a in CustomerAction]
            return {
                "success": False,
                "error": f"Invalid action '{action}'. Supported actions: {valid_actions}",
            }

    except ERPClientError as exc:
        return {
            "success": False,
            "error": str(exc),
        }
