"""Sales Reporting & Business Analytics MCP Tool implementation."""

from typing import Any, Dict, List, Optional
try:
    from mcp.server.mcpserver import MCPServer as FastMCP
except ImportError:
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError:
        from mcp.server import FastMCP

from services.erp_client import erp_client, ERPClientError
from tools.schemas import AnalyticsAction


def register_analytics_tools(mcp: FastMCP) -> None:
    """Register analytics tools with the FastMCP instance."""
    mcp.tool(
        name="sales_analytics_tool",
        description=(
            "Calculate sales revenue overviews, payment breakdowns, and top-performing products from ERP invoices. "
            "Supports actions: 'get_sales_summary', 'get_top_selling_products'."
        ),
    )(sales_analytics_tool)


async def sales_analytics_tool(
    action: str,
    limit: int = 5,
) -> Dict[str, Any]:
    """Perform sales and business analytics on the ERP dataset.

    Args:
        action: Action to perform ('get_sales_summary', 'get_top_selling_products').
        limit: Number of top products to return for 'get_top_selling_products' (default: 5).
    """
    try:
        action_norm = action.strip().lower()

        # -------------------------------------------------------------
        # Action: get_sales_summary
        # -------------------------------------------------------------
        if action_norm == AnalyticsAction.GET_SALES_SUMMARY:
            invoices = await erp_client.get_invoices()

            total_invoices = len(invoices)
            total_revenue = 0.0
            paid_count = 0
            paid_revenue = 0.0
            unpaid_count = 0
            unpaid_revenue = 0.0

            for inv in invoices:
                amt = float(inv.get("total_amount", 0))
                status = (inv.get("status") or "").strip().lower()
                total_revenue += amt

                if status == "paid":
                    paid_count += 1
                    paid_revenue += amt
                else:
                    unpaid_count += 1
                    unpaid_revenue += amt

            avg_value = (total_revenue / total_invoices) if total_invoices > 0 else 0.0

            metrics = {
                "total_invoices": total_invoices,
                "total_revenue": round(total_revenue, 2),
                "average_invoice_value": round(avg_value, 2),
                "paid_invoices_count": paid_count,
                "paid_revenue": round(paid_revenue, 2),
                "unpaid_invoices_count": unpaid_count,
                "unpaid_revenue": round(unpaid_revenue, 2),
            }

            return {
                "success": True,
                "action": action_norm,
                "metrics": metrics,
                **metrics,
            }

        # -------------------------------------------------------------
        # Action: get_top_selling_products
        # -------------------------------------------------------------
        elif action_norm == AnalyticsAction.GET_TOP_SELLING_PRODUCTS:
            invoices = await erp_client.get_invoices()
            product_sales: Dict[str, Dict[str, Any]] = {}

            for inv in invoices:
                items = inv.get("items") or []
                for item in items:
                    p_name = item.get("product_name") or f"Product #{item.get('product_id', 'Unknown')}"
                    qty = int(item.get("quantity", 0))
                    total = float(item.get("subtotal", item.get("total_price", 0)))

                    if p_name not in product_sales:
                        product_sales[p_name] = {
                            "product_name": p_name,
                            "units_sold": 0,
                            "revenue_generated": 0.0,
                        }

                    product_sales[p_name]["units_sold"] += qty
                    product_sales[p_name]["revenue_generated"] = round(
                        product_sales[p_name]["revenue_generated"] + total, 2
                    )

            sorted_prods = sorted(
                product_sales.values(),
                key=lambda x: x["units_sold"],
                reverse=True,
            )

            return {
                "success": True,
                "action": action_norm,
                "limit": limit,
                "top_products": sorted_prods[:limit],
            }

        else:
            valid_actions = [a.value for a in AnalyticsAction]
            return {
                "success": False,
                "error": f"Invalid action '{action}'. Supported actions: {valid_actions}",
            }

    except ERPClientError as exc:
        return {
            "success": False,
            "error": str(exc),
        }
