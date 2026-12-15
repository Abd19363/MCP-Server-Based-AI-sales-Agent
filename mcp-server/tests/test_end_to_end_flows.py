"""Comprehensive tests for bi-directional sync, webhooks, cart, checkout, and invoice reconciliation."""

import base64
import hashlib
import hmac
import json
import pytest
from starlette.testclient import TestClient

from config import settings
from services.cart_service import cart_service
from services.erp_client import erp_client, ERPAPIError
from services.shopify_client import verify_shopify_webhook_hmac
from services.sync_engine import auto_sync_manager
from tools import (
    register_tools,
    sync_erp_to_shopify,
    sync_shopify_to_erp,
    reconcile_shopify_orders,
    configure_auto_sync,
    add_to_cart,
    view_cart,
    update_cart_item,
    remove_from_cart,
    clear_cart,
    checkout_cart,
    execute_preconfigured_order,
)
from tools.analytics import sales_analytics_tool
from tools.invoices import invoice_tool
from mcp.server.mcpserver import MCPServer as FastMCP
import server as mcp_server_module


def _sign_webhook(body_bytes: bytes, secret: str) -> str:
    digest = hmac.new(secret.encode("utf-8"), body_bytes, hashlib.sha256).digest()
    return base64.b64encode(digest).decode("utf-8")


# ---------------------------------------------------------------------------
# 1. Bug Fixes Verification (Invoice Filter & Analytics Subtotal)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_invoice_filter_by_status_works(monkeypatch):
    async def mock_get_invoices():
        return [
            {"id": 1, "customer_name": "Ali", "status": "paid", "total_amount": 100.0},
            {"id": 2, "customer_name": "Sara", "status": "unpaid", "total_amount": 50.0},
        ]

    monkeypatch.setattr(erp_client, "get_invoices", mock_get_invoices)
    res = await invoice_tool(action="filter_by_status", status="paid")
    assert res["success"] is True
    assert res["count"] == 1
    assert res["invoices"][0]["id"] == 1


@pytest.mark.asyncio
async def test_sales_analytics_uses_erp_subtotal(monkeypatch):
    async def mock_get_invoices():
        return [
            {
                "id": 1,
                "status": "paid",
                "total_amount": 240.0,
                "items": [{"product_id": 5, "product_name": "Boots", "quantity": 2, "subtotal": 240.0}],
            }
        ]

    monkeypatch.setattr(erp_client, "get_invoices", mock_get_invoices)
    res = await sales_analytics_tool(action="get_top_selling_products")
    assert res["success"] is True
    assert res["top_products"][0]["product_name"] == "Boots"
    assert res["top_products"][0]["revenue_generated"] == 240.0


# ---------------------------------------------------------------------------
# 2. Bi-Directional Stock + Price Sync & ID Persistence
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_sync_erp_to_shopify_updates_price_and_stock(monkeypatch):
    async def mock_get_warehouse_stock():
        return {
            "SKU-BOOTS-01": {
                "sku": "SKU-BOOTS-01",
                "product_id": 1,
                "name": "GoreTex Hiking Boots",
                "stock": 15,
                "price": 135.0,
                "desc": "Waterproof boots",
                "category": "Footwear",
            }
        }

    monkeypatch.setattr(erp_client, "get_warehouse_stock", mock_get_warehouse_stock)

    put_calls = []
    stock_calls = []

    class FakeShopify:
        async def get(self, path, params=None):
            return {
                "products": [
                    {
                        "id": 1001,
                        "title": "GoreTex Hiking Boots",
                        "variants": [
                            {
                                "id": 2001,
                                "sku": "SKU-BOOTS-01",
                                "price": "120.00",
                                "inventory_quantity": 9,
                                "inventory_item_id": 3001,
                            }
                        ],
                    }
                ]
            }

        async def put(self, path, json=None):
            put_calls.append((path, json))
            return {}

        async def set_inventory_level(self, inventory_item_id, available, location_id=None):
            stock_calls.append((inventory_item_id, available))
            return {}

        async def close(self):
            pass

    monkeypatch.setattr("tools.sync.ShopifyClient", FakeShopify)

    res = await sync_erp_to_shopify()
    assert res["success"] is True
    assert res["updated_price_count"] == 1
    assert res["updated_stock_count"] == 1
    assert put_calls[0][1]["variant"]["price"] == "135.00"
    assert stock_calls == [(3001, 15)]


# ---------------------------------------------------------------------------
# 3. Shopify Webhooks (HMAC + Products/Inventory/Orders -> ERP)
# ---------------------------------------------------------------------------
def test_shopify_webhook_hmac_rejects_invalid_signature(monkeypatch):
    monkeypatch.setattr(settings, "shopify_webhook_secret", "test_webhook_secret")
    app = mcp_server_module.create_app()
    client = TestClient(app)

    resp = client.post(
        "/webhooks/shopify",
        content=b'{"id": 123}',
        headers={
            "X-Shopify-Topic": "products/create",
            "X-Shopify-Hmac-Sha256": "bad-signature",
        },
    )
    assert resp.status_code == 401


def test_shopify_webhook_products_create_adds_to_erp(monkeypatch):
    secret = "test_webhook_secret"
    monkeypatch.setattr(settings, "shopify_webhook_secret", secret)

    created_products = []

    async def mock_stock():
        return {}

    async def mock_create_product(**kwargs):
        created_products.append(kwargs)
        return {"id": 50, **kwargs}

    monkeypatch.setattr(erp_client, "get_warehouse_stock", mock_stock)
    monkeypatch.setattr(erp_client, "create_product", mock_create_product)

    payload = {
        "id": 9001,
        "title": "Mountain Tent",
        "body_html": "<p>2-person storm tent</p>",
        "product_type": "Camping",
        "variants": [
            {
                "id": 9101,
                "sku": "SKU-TENT-01",
                "price": "199.99",
                "inventory_quantity": 6,
                "inventory_item_id": 9201,
            }
        ],
    }
    raw = json.dumps(payload).encode("utf-8")
    sig = _sign_webhook(raw, secret)

    app = mcp_server_module.create_app()
    client = TestClient(app)
    resp = client.post(
        "/webhooks/shopify",
        content=raw,
        headers={
            "X-Shopify-Topic": "products/create",
            "X-Shopify-Hmac-Sha256": sig,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    assert body["outcome"] == "created"
    assert created_products[0]["name"] == "Mountain Tent"
    assert created_products[0]["sku"] == "SKU-TENT-01"
    assert created_products[0]["shopify_product_id"] == 9001
    assert created_products[0]["quantity"] == 6


def test_shopify_webhook_inventory_and_paid_order(monkeypatch):
    secret = "test_webhook_secret"
    monkeypatch.setattr(settings, "shopify_webhook_secret", secret)

    updated_products = []
    updated_invoices = []

    async def mock_stock():
        return {
            "SKU-TENT-01": {
                "sku": "SKU-TENT-01",
                "product_id": 50,
                "name": "Mountain Tent",
                "stock": 6,
                "shopify_product_id": 9001,
                "shopify_inventory_item_id": 9201,
            }
        }

    async def mock_update_product(product_id, **kwargs):
        updated_products.append((product_id, kwargs))
        return {"id": product_id, **kwargs}

    async def mock_invoices():
        return [
            {
                "id": 77,
                "status": "unpaid",
                "shopify_draft_order_id": 4444,
                "shopify_order_id": None,
            }
        ]

    async def mock_update_inv(invoice_id, **kwargs):
        updated_invoices.append((invoice_id, kwargs))
        return {"id": invoice_id, **kwargs}

    monkeypatch.setattr(erp_client, "get_warehouse_stock", mock_stock)
    monkeypatch.setattr(erp_client, "update_product", mock_update_product)
    monkeypatch.setattr(erp_client, "get_invoices", mock_invoices)
    monkeypatch.setattr(erp_client, "update_invoice_status", mock_update_inv)

    app = mcp_server_module.create_app()
    client = TestClient(app)

    # 1. Inventory level update webhook
    inv_raw = json.dumps({"inventory_item_id": 9201, "available": 4}).encode("utf-8")
    r1 = client.post(
        "/webhooks/shopify",
        content=inv_raw,
        headers={
            "X-Shopify-Topic": "inventory_levels/update",
            "X-Shopify-Hmac-Sha256": _sign_webhook(inv_raw, secret),
        },
    )
    assert r1.status_code == 200
    assert updated_products == [(50, {"quantity": 4, "sync_origin": "shopify"})]

    # 2. Order paid webhook marks existing Draft Order ERP Invoice as paid
    order_raw = json.dumps(
        {"id": 8888, "draft_order_id": 4444, "financial_status": "paid"}
    ).encode("utf-8")
    r2 = client.post(
        "/webhooks/shopify",
        content=order_raw,
        headers={
            "X-Shopify-Topic": "orders/paid",
            "X-Shopify-Hmac-Sha256": _sign_webhook(order_raw, secret),
        },
    )
    assert r2.status_code == 200
    assert r2.json()["outcome"] == "marked_paid"
    assert updated_invoices == [(77, {"status": "paid", "shopify_order_id": 8888})]


# ---------------------------------------------------------------------------
# 4. Storefront Order Reconciliation & No Double Stock Deduction
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_reconcile_storefront_order_creates_erp_invoice(monkeypatch):
    class FakeShopify:
        async def get_orders(self, status="any", limit=50, updated_at_min=None):
            return [
                {
                    "id": 7001,
                    "order_number": 1001,
                    "financial_status": "paid",
                    "email": "buyer@example.com",
                    "customer": {"first_name": "Amina", "last_name": "Khan"},
                    "line_items": [{"product_id": 1001, "sku": "SKU-BOOTS-01", "title": "Boots", "quantity": 2}],
                }
            ]

        async def get(self, path, params=None):
            # Post-order Shopify stock is already 8 while ERP is still 10 -> deduct_stock=True
            return {
                "products": [
                    {
                        "id": 1001,
                        "title": "GoreTex Hiking Boots",
                        "variants": [{"id": 2001, "sku": "SKU-BOOTS-01", "inventory_quantity": 8}],
                    }
                ]
            }

        async def close(self):
            pass

    async def mock_invoices():
        return []

    async def mock_stock():
        return {
            "SKU-BOOTS-01": {
                "sku": "SKU-BOOTS-01",
                "product_id": 10,
                "name": "GoreTex Hiking Boots",
                "shopify_product_id": 1001,
                "stock": 10,
            }
        }

    created_invoices = []

    async def mock_create_invoice(**kwargs):
        created_invoices.append(kwargs)
        return {"id": 99, **kwargs}

    monkeypatch.setattr("tools.sync.ShopifyClient", FakeShopify)
    monkeypatch.setattr(erp_client, "get_invoices", mock_invoices)
    monkeypatch.setattr(erp_client, "get_warehouse_stock", mock_stock)
    monkeypatch.setattr(erp_client, "create_invoice", mock_create_invoice)

    res = await reconcile_shopify_orders()
    assert res["success"] is True
    assert res["created_invoices_count"] == 1
    assert created_invoices[0]["status"] == "paid"
    assert created_invoices[0]["deduct_stock"] is True
    assert created_invoices[0]["shopify_order_id"] == 7001
    assert created_invoices[0]["items"] == [{"product_id": 10, "quantity": 2}]


# ---------------------------------------------------------------------------
# 5. Shopping Cart & Multi-Item Checkout + ERP Invoice Creation
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_cart_and_checkout_creates_erp_invoice_and_draft_order(monkeypatch):
    cart_service.clear_cart("sess-test")

    class FakeCartShopify:
        async def get(self, path, params=None):
            if path == "/products.json":
                return {
                    "products": [
                        {
                            "id": 1001,
                            "title": "GoreTex Hiking Boots",
                            "variants": [{"id": 2001, "sku": "SKU-BOOTS-01", "price": "120.00", "inventory_quantity": 10}],
                        },
                        {
                            "id": 1002,
                            "title": "Windbreaker",
                            "variants": [{"id": 2002, "sku": "SKU-JACKET-02", "price": "85.00", "inventory_quantity": 5}],
                        },
                    ]
                }
            return {}

        async def post(self, path, json=None):
            assert path == "/draft_orders.json"
            assert len(json["draft_order"]["line_items"]) == 2
            return {
                "draft_order": {
                    "id": 5555,
                    "name": "#D5555",
                    "status": "open",
                    "total_price": "325.00",
                    "invoice_url": "https://test.myshopify.com/invoices/5555",
                }
            }

        async def close(self):
            pass

    async def mock_stock():
        return {
            "SKU-BOOTS-01": {"sku": "SKU-BOOTS-01", "product_id": 1, "name": "GoreTex Hiking Boots", "stock": 10},
            "SKU-JACKET-02": {"sku": "SKU-JACKET-02", "product_id": 2, "name": "Windbreaker", "stock": 5},
        }

    async def mock_profile(customer_query=None):
        return {
            "customer_id": "CUST-9921",
            "name": "Student Tester",
            "email": "student@example.com",
            "shipping_address": {"address1": "123 Way", "city": "SF", "province": "CA", "zip": "94103", "country": "US"},
        }

    created_invoices = []

    async def mock_create_invoice(**kwargs):
        created_invoices.append(kwargs)
        return {"id": 321, "status": kwargs["status"]}

    monkeypatch.setattr("tools.cart.ShopifyClient", FakeCartShopify)
    monkeypatch.setattr("tools.checkout.ShopifyClient", FakeCartShopify)
    monkeypatch.setattr(erp_client, "get_warehouse_stock", mock_stock)
    monkeypatch.setattr(erp_client, "get_customer_profile", mock_profile)
    monkeypatch.setattr(erp_client, "create_invoice", mock_create_invoice)

    # Stock guard prevents exceeding available units
    too_many = await add_to_cart(sku="SKU-JACKET-02", quantity=99, session_id="sess-test")
    assert too_many["success"] is False

    r1 = await add_to_cart(sku="SKU-BOOTS-01", quantity=2, session_id="sess-test")
    r2 = await add_to_cart(sku="SKU-JACKET-02", quantity=1, session_id="sess-test")
    assert r1["success"] is True and r2["success"] is True

    v = await view_cart(session_id="sess-test")
    assert v["cart"]["total_items"] == 3
    assert v["cart"]["subtotal"] == 325.0

    res = await checkout_cart(session_id="sess-test")
    assert res["success"] is True
    assert res["erp_invoice_id"] == 321
    assert res["erp_invoice_status"] == "unpaid"
    assert res["invoice_url"].endswith("/5555")
    assert created_invoices[0]["shopify_draft_order_id"] == 5555
    assert created_invoices[0]["deduct_stock"] is True

    # Cart cleared after successful checkout
    after = await view_cart(session_id="sess-test")
    assert after["cart"]["total_items"] == 0


@pytest.mark.asyncio
async def test_checkout_rolls_back_draft_order_when_erp_invoice_fails(monkeypatch):
    deleted_paths = []

    class FakeFailShopify:
        async def get(self, path, params=None):
            return {"variant": {"id": 2001, "sku": "SKU-BOOTS-01", "title": "Boots"}}

        async def post(self, path, json=None):
            return {
                "draft_order": {
                    "id": 9999,
                    "invoice_url": "https://test.myshopify.com/invoices/9999",
                }
            }

        async def delete(self, path):
            deleted_paths.append(path)
            return {}

        async def close(self):
            pass

    async def mock_profile(customer_query=None):
        return {"customer_id": "C1", "name": "Test", "email": "t@e.com", "shipping_address": {}}

    async def mock_stock():
        return {"SKU-BOOTS-01": {"sku": "SKU-BOOTS-01", "product_id": 1, "name": "Boots", "stock": 5}}

    async def mock_fail_invoice(**kwargs):
        raise ERPAPIError(401, "Admin auth expired")

    monkeypatch.setattr("tools.checkout.ShopifyClient", FakeFailShopify)
    monkeypatch.setattr(erp_client, "get_customer_profile", mock_profile)
    monkeypatch.setattr(erp_client, "get_warehouse_stock", mock_stock)
    monkeypatch.setattr(erp_client, "create_invoice", mock_fail_invoice)

    res = await execute_preconfigured_order(variant_id=2001, quantity=1)
    assert res["success"] is False
    assert "rolled back" in res["error"].lower()
    assert deleted_paths == ["/draft_orders/9999.json"]


# ---------------------------------------------------------------------------
# 6. Auto-Sync Polling Configuration & Tool Registration
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_configure_auto_sync_and_tool_registration():
    res = await configure_auto_sync(enabled=False, interval_seconds=45)
    assert res["success"] is True
    assert res["enabled"] is False
    assert res["interval_seconds"] == 45

    mcp = FastMCP(name="Test", instructions="Test")
    register_tools(mcp)
    names = {t.name for t in await mcp.list_tools()}
    for expected in (
        "sync_erp_to_shopify",
        "sync_shopify_to_erp",
        "reconcile_shopify_orders",
        "configure_auto_sync",
        "semantic_product_search",
        "get_customer_profile",
        "execute_preconfigured_order",
        "add_to_cart",
        "view_cart",
        "update_cart_item",
        "remove_from_cart",
        "clear_cart",
        "checkout_cart",
    ):
        assert expected in names


def test_http_tools_bridge_exposes_schemas_and_executes_tool():
    app = mcp_server_module.create_app()
    client = TestClient(app)

    r_list = client.get("/api/tools")
    assert r_list.status_code == 200
    tools = {t["name"]: t for t in r_list.json()["tools"]}
    assert "execute_preconfigured_order" in tools
    assert "variant_id" in tools["execute_preconfigured_order"]["input_schema"]["properties"]

    r_call = client.post("/api/tools/view_cart", json={"session_id": "http-test"})
    assert r_call.status_code == 200
    assert r_call.json()["success"] is True
    assert r_call.json()["cart"]["session_id"] == "http-test"


@pytest.mark.asyncio
async def test_auto_sync_retries_when_erp_fails_and_skips_403_orders(monkeypatch):
    from services.sync_engine import AutoSyncManager

    manager = AutoSyncManager()
    monkeypatch.setattr(settings, "shopify_shop", "test-shop")

    fail_first = True

    class FakeAutoShopify:
        async def get_orders(self, status="any", limit=50, updated_at_min=None):
            raise RuntimeError(
                'Shopify API error 403 for GET /orders.json: {"errors":"[API] This app is not approved to access REST endpoints with protected customer data."}'
            )

        async def get(self, path, params=None):
            return {
                "products": [
                    {
                        "id": 1001,
                        "title": "Ceiling Fan",
                        "updated_at": "2026-12-11T00:00:00Z",
                        "variants": [{"id": 2001, "sku": "ERP-5", "price": "120.00", "inventory_quantity": 20}],
                    }
                ]
            }

        async def close(self):
            pass

    async def mock_stock():
        return {"ERP-5": {"sku": "ERP-5", "product_id": 5, "name": "Ceiling Fan", "stock": 8, "price": 120.0}}

    async def mock_invoices():
        return []

    async def mock_update(pid, **kwargs):
        if fail_first:
            raise ERPAPIError(401, "Not authenticated")
        return {"id": pid, **kwargs}

    monkeypatch.setattr("services.sync_engine.ShopifyClient", FakeAutoShopify)
    monkeypatch.setattr(erp_client, "get_warehouse_stock", mock_stock)
    monkeypatch.setattr(erp_client, "get_invoices", mock_invoices)
    monkeypatch.setattr(erp_client, "update_product", mock_update)

    # First run: ERP update returns 401 -> _last_shopify_hash must NOT advance
    res1 = await manager.run_once()
    assert res1["orders_reconciled"]["skipped"] is True
    assert res1["shopify_to_erp"]["success"] is False
    assert manager._last_shopify_hash is None

    # Second run: auth fixed -> retries automatically and advances hash
    fail_first = False
    res2 = await manager.run_once()
    assert res2["shopify_to_erp"]["success"] is True
    assert res2["shopify_to_erp"]["updated_count"] == 1
    assert manager._last_shopify_hash is not None
