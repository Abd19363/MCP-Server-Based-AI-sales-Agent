"""Focused tests for the customer-facing Shopify storefront AI Sales Agent."""

import pytest

from app.services.storefront_ai_service import (
    ALLOWED_PRODUCT_FIELDS,
    sanitize_shopify_product,
)


SAMPLE_SHOPIFY_PRODUCTS = [
    {
        "id": 999001,
        "title": "Arctic Breeze Desk Fan",
        "product_type": "Cooling",
        "status": "active",
        "vendor": "Secret Supplier Co",
        "image": {"src": "https://cdn.shopify.com/fan.jpg"},
        "variants": [
            {
                "id": 888001,
                "price": "29.99",
                "compare_at_price": "39.99",
                "inventory_quantity": 42,
                "cost": "10.00",
                "sku": "INTERNAL-FAN-01",
            }
        ],
    },
    {
        "id": 999002,
        "title": "Winter Wool Scarf",
        "product_type": "Apparel",
        "status": "active",
        "vendor": "Hidden Vendor",
        "image": {"src": "https://cdn.shopify.com/scarf.jpg"},
        "variants": [
            {
                "id": 888002,
                "price": "19.99",
                "compare_at_price": None,
                "inventory_quantity": 0,
                "cost": "5.00",
            }
        ],
    },
]


def test_sanitize_shopify_product_strict_allowlist():
    sanitized = sanitize_shopify_product(SAMPLE_SHOPIFY_PRODUCTS[0])
    assert set(sanitized.keys()) == set(ALLOWED_PRODUCT_FIELDS)
    assert sanitized["name"] == "Arctic Breeze Desk Fan"
    assert sanitized["category"] == "Cooling"
    assert sanitized["retail_price"] == 39.99
    assert sanitized["sale_price"] == 29.99
    assert sanitized["discount_percentage"] == 25.0
    assert sanitized["available"] is True
    assert sanitized["image"] == "https://cdn.shopify.com/fan.jpg"

    # Ensure sensitive internal fields are never present
    for forbidden in ("id", "inventory_quantity", "cost", "vendor", "sku", "variants"):
        assert forbidden not in sanitized


def test_storefront_chat_returns_allowlisted_products(client, monkeypatch):
    async def mock_fetch(limit: int = 50):
        return [sanitize_shopify_product(p) for p in SAMPLE_SHOPIFY_PRODUCTS]

    monkeypatch.setattr(
        "app.services.storefront_ai_service.fetch_public_shopify_products",
        mock_fetch,
    )
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    resp = client.post(
        "/api/storefront/chat",
        json={"message": "Show discounted products"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "reply" in data
    assert len(data["products"]) == 1
    product = data["products"][0]
    assert product["name"] == "Arctic Breeze Desk Fan"
    assert set(product.keys()) == set(ALLOWED_PRODUCT_FIELDS)
    assert "42" not in data["reply"]
    assert "Secret Supplier" not in data["reply"]


def test_existing_admin_chat_still_requires_auth(client):
    resp = client.post("/api/chat", json={"message": "hello"})
    assert resp.status_code == 401
