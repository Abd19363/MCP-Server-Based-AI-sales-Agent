"""Catalog Synchronization, Order Reconciliation, and Auto-Sync Control MCP Tools."""

from typing import Any, Dict, Optional

try:
    from mcp.server.mcpserver import MCPServer as FastMCP
except ImportError:
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError:
        from mcp.server import FastMCP

from services.shopify_client import ShopifyClient
from services.sync_engine import (
    auto_sync_manager,
    run_reconcile_shopify_orders,
    run_sync_erp_to_shopify,
    run_sync_shopify_to_erp,
)


def register_sync_tools(mcp: FastMCP) -> None:
    """Register catalog synchronization, order reconciliation, and auto-sync control tools."""
    mcp.tool(
        name="sync_erp_to_shopify",
        description=(
            "Inspect the ERP warehouse stock data stream, compare it against the live Shopify "
            "product catalog, add missing listings, and update mismatched prices and stock quantities."
        ),
    )(sync_erp_to_shopify)

    mcp.tool(
        name="sync_shopify_to_erp",
        description=(
            "Inspect the live Shopify product catalog, compare it against ERP warehouse inventory, "
            "and create missing products or update mismatched prices and stock quantities in the ERP."
        ),
    )(sync_shopify_to_erp)

    mcp.tool(
        name="reconcile_shopify_orders",
        description=(
            "Reconcile Shopify orders and draft orders against ERP invoices: marks paid Draft Orders "
            "as paid in ERP, creates ERP invoices for direct storefront orders, and restores stock on cancellations."
        ),
    )(reconcile_shopify_orders)

    mcp.tool(
        name="configure_auto_sync",
        description=(
            "Inspect or toggle the background Shopify <-> ERP polling sync interval at runtime."
        ),
    )(configure_auto_sync)


async def sync_erp_to_shopify(
    dry_run: bool = False,
    sync_stock: bool = True,
) -> Dict[str, Any]:
    """Synchronize ERP warehouse catalog items, prices, and stock to Shopify."""
    client = ShopifyClient()
    try:
        return await run_sync_erp_to_shopify(client, dry_run=dry_run, sync_stock=sync_stock)
    finally:
        await client.close()


async def sync_shopify_to_erp(
    dry_run: bool = False,
    sync_quantities: bool = True,
) -> Dict[str, Any]:
    """Synchronize products from the connected Shopify store into the ERP backend."""
    client = ShopifyClient()
    try:
        return await run_sync_shopify_to_erp(
            client, dry_run=dry_run, sync_quantities=sync_quantities
        )
    finally:
        await client.close()


async def reconcile_shopify_orders(dry_run: bool = False) -> Dict[str, Any]:
    """Reconcile Shopify orders (storefront + paid/cancelled Draft Orders) with ERP invoices."""
    client = ShopifyClient()
    try:
        return await run_reconcile_shopify_orders(client, dry_run=dry_run)
    finally:
        await client.close()


async def configure_auto_sync(
    enabled: Optional[bool] = None,
    interval_seconds: Optional[int] = None,
    run_now: bool = False,
) -> Dict[str, Any]:
    """Inspect, configure, or trigger the background polling worker."""
    status = auto_sync_manager.configure(
        enabled=enabled,
        interval_seconds=interval_seconds,
    )
    if run_now:
        run_res = await auto_sync_manager.run_once()
        status = {**auto_sync_manager.status(), "run_result": run_res}
    return {"success": True, **status}
