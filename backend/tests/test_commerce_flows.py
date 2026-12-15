"""Tests for ERP backend Commerce Bridge endpoints, invoice cancellation, and chat bridge."""

from app.services.mcp_client import MCPClientWrapper


def _create_product(client, admin_headers, *, name="Trail Boots", sku="SKU-BOOTS-01", qty="10", price="120.00"):
    resp = client.post(
        "/products",
        headers=admin_headers,
        data={
            "name": name,
            "category": "Footwear",
            "description": "Waterproof mountain boots",
            "quantity": qty,
            "purchase_price": "70.00",
            "retail_price": price,
            "discount": "0",
            "sale_price": price,
            "sku": sku,
            "shopify_product_id": "1001",
            "shopify_variant_id": "2001",
            "shopify_inventory_item_id": "3001",
        },
    )
    assert resp.status_code == 201
    return resp.json()


def test_inventory_stream_and_reserve_endpoint(client, admin_headers, sales_manager_headers):
    prod = _create_product(client, admin_headers)
    assert prod["sku"] == "SKU-BOOTS-01"
    assert prod["shopify_product_id"] == 1001

    inv_resp = client.get("/inventory")
    assert inv_resp.status_code == 200
    inv = inv_resp.json()
    assert "SKU-BOOTS-01" in inv
    assert inv["SKU-BOOTS-01"]["stock"] == 10
    assert inv["SKU-BOOTS-01"]["shopify_variant_id"] == 2001

    res = client.post("/inventory/SKU-BOOTS-01/reserve?qty=3", headers=sales_manager_headers)
    assert res.status_code == 200
    assert res.json()["remaining"] == 7

    bad = client.post("/inventory/SKU-BOOTS-01/reserve?qty=50", headers=sales_manager_headers)
    assert bad.status_code == 400


def test_customer_profile_get_and_upsert(client, sales_manager_headers):
    r_default = client.get("/customer/profile")
    assert r_default.status_code == 200
    data = r_default.json()
    assert data["customer_id"] == "CUST-9921"
    assert data["shipping_address"]["city"] == "San Francisco"

    r_upsert = client.put(
        "/customer/profile",
        headers=sales_manager_headers,
        json={
            "customer_id": "CUST-500",
            "name": "Zara Ali",
            "email": "zara@example.com",
            "shipping_address": {
                "address1": "42 Alpine Rd",
                "city": "Lahore",
                "province": "PB",
                "zip": "54000",
                "country": "PK",
            },
            "is_default": True,
        },
    )
    assert r_upsert.status_code == 200
    assert r_upsert.json()["email"] == "zara@example.com"

    r_get = client.get("/customer/profile?query=zara")
    assert r_get.status_code == 200
    assert r_get.json()["customer_id"] == "CUST-500"


def test_invoice_shopify_idempotency_cancellation_restores_stock(client, admin_headers, sales_manager_headers):
    prod = _create_product(client, admin_headers, qty="10")

    payload = {
        "customer_name": "Student Tester",
        "customer_email": "student@example.com",
        "status": "unpaid",
        "shopify_draft_order_id": 88801,
        "checkout_url": "https://shop.example.com/invoices/88801",
        "source": "mcp_checkout",
        "items": [{"product_id": prod["id"], "quantity": 4}],
    }
    r1 = client.post("/invoices", headers=sales_manager_headers, json=payload)
    assert r1.status_code == 201
    inv = r1.json()
    assert inv["shopify_draft_order_id"] == 88801
    assert client.get(f"/products/{prod['id']}").json()["quantity"] == 6

    # Duplicate post with same shopify_draft_order_id is idempotent (no double deduction)
    r_dup = client.post("/invoices", headers=sales_manager_headers, json=payload)
    assert r_dup.status_code == 201
    assert r_dup.json()["id"] == inv["id"]
    assert client.get(f"/products/{prod['id']}").json()["quantity"] == 6

    # Deleting a product referenced by an invoice returns 409 Conflict instead of crashing
    r_del = client.delete(f"/products/{prod['id']}", headers=admin_headers)
    assert r_del.status_code == 409

    # Cancelling invoice restores product stock atomically and prevents second cancellation
    r_cancel = client.put(f"/invoices/{inv['id']}", json={"status": "cancelled"})
    assert r_cancel.status_code == 200
    assert r_cancel.json()["status"] == "cancelled"
    assert client.get(f"/products/{prod['id']}").json()["quantity"] == 10

    r_second = client.put(f"/invoices/{inv['id']}", json={"status": "paid"})
    assert r_second.status_code == 403


def test_chat_commerce_formatting_with_mcp_bridge(client, monkeypatch):
    monkeypatch.setenv("TESTING", "False")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)

    monkeypatch.setattr(MCPClientWrapper, "is_available", classmethod(lambda cls, timeout=1.5: True))
    monkeypatch.setattr(
        MCPClientWrapper,
        "call_chat_sync",
        classmethod(
            lambda cls, message, timeout=25.0: {
                "success": True,
                "draft_order_name": "#D901",
                "total_price": "120.00",
                "erp_invoice_id": 15,
                "erp_invoice_status": "unpaid",
                "quantity": 1,
                "invoice_url": "https://test.myshopify.com/invoices/901",
            }
        ),
    )

    resp = client.post("/api/chat", json={"message": "Buy 1 Trail Boots"})
    assert resp.status_code == 200
    content = resp.json()["content"]
    assert "Complete Checkout on Shopify" in content
    assert "https://test.myshopify.com/invoices/901" in content
    assert "#15" in content


def test_service_api_key_authentication(client, monkeypatch):
    monkeypatch.setenv("ERP_SERVICE_API_KEY", "svc_test_secret_key_1234567890")

    # Wrong key is rejected
    bad_resp = client.post(
        "/products",
        headers={"X-Service-Api-Key": "wrong_key"},
        data={
            "name": "Unauthorized Item",
            "quantity": "1",
            "purchase_price": "10",
            "retail_price": "20",
            "discount": "0",
            "sale_price": "20",
        },
    )
    assert bad_resp.status_code == 401

    # Valid service key acts as service principal without tying to any human admin account
    good_resp = client.post(
        "/products",
        headers={"X-Service-Api-Key": "svc_test_secret_key_1234567890"},
        data={
            "name": "Service Synced Item",
            "quantity": "5",
            "purchase_price": "10",
            "retail_price": "20",
            "discount": "0",
            "sale_price": "20",
            "sku": "SKU-SVC-01",
        },
    )
    assert good_resp.status_code == 201
    assert good_resp.json()["sku"] == "SKU-SVC-01"

    me_resp = client.get(
        "/auth/me",
        headers={"Authorization": "Bearer svc_test_secret_key_1234567890"},
    )
    assert me_resp.status_code == 200
    assert me_resp.json()["role"] == "ADMIN"
    assert me_resp.json()["username"] == "mcp-service"

