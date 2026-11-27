# test_client.py
import asyncio
from fastmcp import Client          # High‑level FastMCP client
from config import settings        # host/port config

# ----------------------------------------------------------------------
# Helper: call a tool and return the useful payload
# ----------------------------------------------------------------------
async def run_tool(client: Client, name: str, args: dict):
    """Call a tool via fastmcp.Client and return the data payload."""
    result = await client.call_tool(name, args)
    if getattr(result, "success", True):
        return getattr(result, "data", result)
    return {"error": getattr(result, "error", "unknown")}

async def main():
    # IMPORTANT: the FastMCP server expects the MCP endpoint at /mcp
    server_url = f"http://{settings.mcp_host}:{settings.mcp_port}/mcp"

    async with Client(server_url) as client:
        # ---- INVENTORY TOOL -------------------------------------------------
        inv = await run_tool(client, "inventory_tool", {"action": "list_products"})
        print("\n=== inventory_tool:list_products ===")
        print(inv)

        # ---- INVOICE TOOL ---------------------------------------------------
        inv_detail = await run_tool(
            client,
            "invoice_tool",
            {"action": "get_invoice", "invoice_id": 1},
        )
        print("\n=== invoice_tool:get_invoice (id=1) ===")
        print(inv_detail)

        # ---- SUPPLIER TOOL --------------------------------------------------
        supp = await run_tool(client, "supplier_tool", {"action": "list_suppliers"})
        print("\n=== supplier_tool:list_suppliers ===")
        print(supp)

        # ---- CUSTOMER TOOL --------------------------------------------------
        cust = await run_tool(client, "customer_tool", {"action": "list_customers"})
        print("\n=== customer_tool:list_customers ===")
        print(cust)

        # ---- ANALYTICS TOOL -------------------------------------------------
        analytics = await run_tool(
            client,
            "sales_analytics_tool",
            {"action": "get_sales_summary"},
        )
        print("\n=== sales_analytics_tool:get_sales_summary ===")
        print(analytics)

if __name__ == "__main__":
    asyncio.run(main())
