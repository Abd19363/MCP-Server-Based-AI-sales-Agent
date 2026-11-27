"""Unit tests for the Agentic Commerce Bridge (MCP resource, sync, RAG search, checkout)."""

import json
import pytest
from mcp.server.mcpserver import MCPServer as FastMCP

from services.erp_client import erp_client, ERPNotFoundError
from tools import register_tools
from tools.sync import sync_erp_to_shopify, sync_shopify_to_erp
from tools.semantic_search import semantic_product_search
from tools.checkout import get_customer_profile, execute_preconfigured_order
import server as mcp_server_module


# ---------------------------------------------------------------------------
# Phase 1: MCP Resource & Catalog Sync Tests
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_warehouse_stock_resource(monkeypatch):
    sample_stock = {
        "SKU-BOOTS-01": {
            "sku": "SKU-BOOTS-01",
            "product_id": 1,
            "name": "GoreTex Hiking Boots",
            "stock": 12,
            "price": 120.0,
            "desc": "Heavy-duty waterproof trail footwear.",
            "category": "Footwear",
        }
    }

    async def mock_get_warehouse_stock():
        return sample_stock

    monkeypatch.setattr(erp_client, "get_warehouse_stock", mock_get_warehouse_stock)

    raw = await mcp_server_module.erp_warehouse_stock_resource()
    parsed = json.loads(raw)
    assert "warehouse_stock" in parsed
    assert parsed["warehouse_stock"]["SKU-BOOTS-01"]["stock"] == 12


@pytest.mark.asyncio
async def test_sync_erp_to_shopify_creates_and_updates(monkeypatch):
    async def mock_get_warehouse_stock():
        return {
            "SKU-BOOTS-01": {
                "sku": "SKU-BOOTS-01",
                "name": "GoreTex Hiking Boots",
                "stock": 12,
                "price": 120.00,
                "desc": "Heavy-duty waterproof trail footwear.",
                "category": "Footwear",
            },
            "SKU-JACKET-02": {
                "sku": "SKU-JACKET-02",
                "name": "Ultralight Windbreaker",
                "stock": 5,
                "price": 85.00,
                "desc": "Windproof and water-resistant active jacket.",
                "category": "Apparel",
            },
        }

    monkeypatch.setattr(erp_client, "get_warehouse_stock", mock_get_warehouse_stock)

    created_payloads = []
    updated_payloads = []

    class FakeShopifyClient:
        async def get(self, path, params=None):
            return {
                "products": [
                    {
                        "id": 1001,
                        "title": "GoreTex Hiking Boots",
                        "variants": [{"id": 2001, "sku": "SKU-BOOTS-01", "price": "99.00"}],
                    }
                ]
            }

        async def post(self, path, json=None):
            created_payloads.append((path, json))
            return {
                "product": {
                    "id": 1002,
                    "title": json["product"]["title"],
                    "variants": [{"id": 2002, "sku": "SKU-JACKET-02"}],
                }
            }

        async def put(self, path, json=None):
            updated_payloads.append((path, json))
            return {"variant": json["variant"]}

        async def close(self):
            pass

    monkeypatch.setattr("tools.sync.ShopifyClient", FakeShopifyClient)

    res = await sync_erp_to_shopify()
    assert res["success"] is True
    assert res["created_count"] == 1
    assert res["updated_price_count"] == 1
    assert res["created"][0]["sku"] == "SKU-JACKET-02"
    assert res["updated_prices"][0]["new_price"] == "120.00"
    assert len(created_payloads) == 1
    assert len(updated_payloads) == 1


# ---------------------------------------------------------------------------
# Phase 2: Semantic Merchandising (RAG) Tests
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_semantic_product_search_conceptual_query(monkeypatch):
    async def mock_get_warehouse_stock():
        return {
            "SKU-BOOTS-01": {
                "sku": "SKU-BOOTS-01",
                "product_id": 1,
                "name": "GoreTex Hiking Boots",
                "stock": 12,
                "price": 120.00,
                "desc": "Heavy-duty waterproof trail footwear.",
                "category": "Footwear",
            },
            "SKU-FLASK-03": {
                "sku": "SKU-FLASK-03",
                "product_id": 3,
                "name": "Insulated Thermal Flask",
                "stock": 8,
                "price": 35.00,
                "desc": "Vacuum sealed double-walled hydration container.",
                "category": "Accessories",
            },
        }

    monkeypatch.setattr(erp_client, "get_warehouse_stock", mock_get_warehouse_stock)

    res = await semantic_product_search(
        natural_language_query="I need something waterproof for a muddy mountain music festival",
        top_k=2,
        source="erp",
    )
    assert res["success"] is True
    assert len(res["matches"]) == 2
    assert res["matches"][0]["sku"] == "SKU-BOOTS-01"
    assert res["matches"][0]["similarity_score"] > res["matches"][1]["similarity_score"]


# ---------------------------------------------------------------------------
# Phase 3: Preconfigured Conversational Checkout Tests
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_customer_profile(monkeypatch):
    async def mock_profile(customer_query=None):
        return {
            "customer_id": "CUST-9921",
            "email": "student.tester@example.com",
            "shipping_address": {
                "address1": "123 Agentic Way",
                "city": "San Francisco",
                "province": "CA",
                "zip": "94103",
                "country": "US",
            },
        }

    monkeypatch.setattr(erp_client, "get_customer_profile", mock_profile)

    res = await get_customer_profile()
    assert res["success"] is True
    assert res["profile"]["customer_id"] == "CUST-9921"
    assert res["profile"]["shipping_address"]["city"] == "San Francisco"


@pytest.mark.asyncio
async def test_execute_preconfigured_order_creates_draft_and_reserves_stock(monkeypatch):
    async def mock_profile(customer_query=None):
        return {
            "customer_id": "CUST-9921",
            "email": "student.tester@example.com",
            "shipping_address": {
                "address1": "123 Agentic Way",
                "city": "San Francisco",
                "province": "CA",
                "zip": "94103",
                "country": "US",
            },
        }

    async def mock_stock():
        return {
            "SKU-BOOTS-01": {"sku": "SKU-BOOTS-01", "stock": 12, "price": 120.0}
        }

    reserved_calls = []

    async def mock_reserve(sku_or_id, qty=1):
        reserved_calls.append((sku_or_id, qty))
        return {"status": "reserved", "sku": sku_or_id, "remaining": 12 - qty}

    monkeypatch.setattr(erp_client, "get_customer_profile", mock_profile)
    monkeypatch.setattr(erp_client, "get_warehouse_stock", mock_stock)
    monkeypatch.setattr(erp_client, "reserve_stock", mock_reserve)

    class FakeShopifyClient:
        async def get(self, path, params=None):
            return {"variant": {"id": 555, "sku": "SKU-BOOTS-01", "title": "Default"}}

        async def post(self, path, json=None):
            assert path == "/draft_orders.json"
            assert json["draft_order"]["email"] == "student.tester@example.com"
            return {
                "draft_order": {
                    "id": 9876,
                    "name": "#D9876",
                    "status": "open",
                    "total_price": "240.00",
                    "invoice_url": "https://erp-agentic-commerce.myshopify.com/invoices/9876",
                }
            }

        async def close(self):
            pass

    monkeypatch.setattr("tools.checkout.ShopifyClient", FakeShopifyClient)

    res = await execute_preconfigured_order(variant_id=555, quantity=2)
    assert res["success"] is True
    assert res["draft_order_id"] == 9876
    assert res["invoice_url"].endswith("/invoices/9876")
    assert res["erp_reservation"]["remaining"] == 10
    assert reserved_calls == [("SKU-BOOTS-01", 2)]


@pytest.mark.asyncio
async def test_sync_shopify_to_erp_creates_and_updates(monkeypatch):
    class FakeShopifyClient:
        async def get(self, path, params=None):
            return {
                "products": [
                    {
                        "id": 1001,
                        "title": "GoreTex Hiking Boots",
                        "body_html": "<p>Waterproof boots</p>",
                        "product_type": "Footwear",
                        "variants": [{"id": 2001, "sku": "SKU-BOOTS-01", "price": "125.00", "inventory_quantity": 10}],
                    },
                    {
                        "id": 1002,
                        "title": "Trail Headlamp",
                        "body_html": "<p>LED headlamp</p>",
                        "product_type": "Gear",
                        "variants": [{"id": 2002, "sku": "SKU-LAMP-01", "price": "45.00", "inventory_quantity": 7}],
                    },
                ]
            }

        async def close(self):
            pass

    monkeypatch.setattr("tools.sync.ShopifyClient", FakeShopifyClient)

    async def mock_get_warehouse_stock():
        return {
            "SKU-BOOTS-01": {
                "sku": "SKU-BOOTS-01",
                "product_id": 1,
                "name": "GoreTex Hiking Boots",
                "stock": 12,
                "price": 120.00,
            }
        }

    created_erp = []
    updated_erp = []

    async def mock_create_product(**kwargs):
        created_erp.append(kwargs)
        return {"id": 99, **kwargs}

    async def mock_update_product(product_id, **kwargs):
        updated_erp.append((product_id, kwargs))
        return {"id": product_id, **kwargs}

    monkeypatch.setattr(erp_client, "get_warehouse_stock", mock_get_warehouse_stock)
    monkeypatch.setattr(erp_client, "create_product", mock_create_product)
    monkeypatch.setattr(erp_client, "update_product", mock_update_product)

    res = await sync_shopify_to_erp()
    assert res["success"] is True
    assert res["created_count"] == 1
    assert res["updated_count"] == 1
    assert created_erp[0]["name"] == "Trail Headlamp"
    assert updated_erp[0][0] == 1
    assert updated_erp[0][1]["sale_price"] == 125.00


@pytest.mark.asyncio
async def test_all_new_tools_registered_on_mcp():
    mcp = FastMCP(name="Test", instructions="Test")
    register_tools(mcp)
    tools = await mcp.list_tools()
    tool_names = {t.name for t in tools}
    assert "sync_erp_to_shopify" in tool_names
    assert "sync_shopify_to_erp" in tool_names
    assert "semantic_product_search" in tool_names
    assert "get_customer_profile" in tool_names
    assert "execute_preconfigured_order" in tool_names

