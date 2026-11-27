"""Test Shopify REST API connectivity for ERP-MCP-Server.

This script can be run via:
    pytest -q tests/test_shopify_connection.py
"""

import pytest
import warnings
from services.shopify_client import ShopifyClient


@pytest.mark.asyncio
async def test_shopify_connectivity_success():
    """Ensure we can fetch products from the Shopify development store.

    The test will fail if the credentials are missing, the token cannot be obtained,
    or the API returns an error status (such as missing scopes).
    """
    client = ShopifyClient()
    try:
        result = await client.fetch_sample_products(limit=5)
    finally:
        await client.close()

    assert isinstance(result, dict), "Response should be a dict"
    assert "products" in result, "Missing 'products' key in Shopify response"
    products = result["products"]
    assert isinstance(products, list), "'products' should be a list"

    if not products:
        warnings.warn(UserWarning("Shopify store returned no products – ensure the dev store has sample data."))
    else:
        first = products[0]
        for field in ["id", "title", "variants"]:
            assert field in first, f"Product missing expected field '{field}'"
        if first["variants"]:
            variant = first["variants"][0]
            for vfield in ["sku", "price"]:
                assert vfield in variant, f"Variant missing '{vfield}'"
