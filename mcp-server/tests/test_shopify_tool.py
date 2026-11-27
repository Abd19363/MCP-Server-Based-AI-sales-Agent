"""Unit tests for the Shopify MCP tool."""

import pytest
from tools.shopify import shopify_tool
from server import dispatch_tool_query


@pytest.mark.asyncio
async def test_shopify_tool_list_products():
    """Verify listing products from the live connected Shopify store."""
    res = await shopify_tool(action="list_products", limit=5)
    assert res["success"] is True
    assert res["action"] == "list_products"
    assert "products" in res
    assert isinstance(res["products"], list)
    assert len(res["products"]) > 0

    first = res["products"][0]
    assert "id" in first
    assert "title" in first
    assert "variants" in first
    assert "total_inventory" in first


@pytest.mark.asyncio
async def test_shopify_tool_search_products():
    """Verify searching products by keyword in Shopify."""
    res = await shopify_tool(action="search_products", search="Clock")
    assert res["success"] is True
    assert res["action"] == "search_products"
    assert res["total_matches"] >= 1
    found_titles = [p["title"] for p in res["products"]]
    assert any("Clock" in t for t in found_titles)


@pytest.mark.asyncio
async def test_shopify_tool_check_stock():
    """Verify stock checking action across Shopify products."""
    res = await shopify_tool(action="check_stock", threshold=100)
    assert res["success"] is True
    assert res["action"] == "check_stock"
    assert "items" in res
    assert isinstance(res["items"], list)


@pytest.mark.asyncio
async def test_shopify_tool_invalid_action():
    """Verify error handling when an unsupported action is supplied."""
    res = await shopify_tool(action="invalid_action_xyz")
    assert res["success"] is False
    assert "Invalid action" in res["error"]


@pytest.mark.asyncio
async def test_server_dispatch_shopify_queries():
    """Verify server.py dispatch_tool_query routes natural language queries to shopify_tool."""
    res_list = await dispatch_tool_query("Show me products in my Shopify store")
    assert res_list["success"] is True
    assert res_list["action"] == "list_products"

    res_search = await dispatch_tool_query("Search for Clock on Shopify")
    assert res_search["success"] is True
    assert res_search["action"] == "search_products"

