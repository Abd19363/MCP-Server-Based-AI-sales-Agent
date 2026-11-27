"""MCP Tools registration package."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mcp.server.fastmcp import FastMCP

from .inventory import register_inventory_tools, inventory_tool
from .invoices import register_invoice_tools, invoice_tool
from .suppliers import register_supplier_tools
from .customers import register_customer_tools
from .analytics import register_analytics_tools
from .shopify import register_shopify_tools, shopify_tool
from .sync import register_sync_tools, sync_erp_to_shopify, sync_shopify_to_erp
from .semantic_search import register_semantic_search_tools, semantic_product_search
from .checkout import (
    register_checkout_tools,
    get_customer_profile,
    execute_preconfigured_order,
)


def register_tools(mcp: "FastMCP") -> None:
    """Register all approved ERP MCP tools with the FastMCP instance."""
    register_inventory_tools(mcp)
    register_invoice_tools(mcp)
    register_supplier_tools(mcp)
    register_customer_tools(mcp)
    register_analytics_tools(mcp)
    register_shopify_tools(mcp)
    register_sync_tools(mcp)
    register_semantic_search_tools(mcp)
    register_checkout_tools(mcp)


__all__ = [
    "register_tools",
    "register_shopify_tools",
    "shopify_tool",
    "inventory_tool",
    "invoice_tool",
    "sync_erp_to_shopify",
    "sync_shopify_to_erp",
    "semantic_product_search",
    "get_customer_profile",
    "execute_preconfigured_order",
]
