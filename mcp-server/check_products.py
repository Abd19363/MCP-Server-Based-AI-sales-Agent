"""Quick script to manually inspect products directly from the connected Shopify store."""

import asyncio
from services.shopify_client import ShopifyClient


async def main():
    client = ShopifyClient()
    try:
        data = await client.fetch_sample_products(limit=50)
        products = data.get("products", [])
        print("\n" + "=" * 50)
        print(f" Total Products in Shopify Store: {len(products)}")
        print("=" * 50 + "\n")
        for i, p in enumerate(products, 1):
            variants = p.get("variants", [])
            price = variants[0].get("price") if variants else "N/A"
            sku = variants[0].get("sku") if variants else "N/A"
            print(f"{i}. {p.get('title')}")
            print(f"   - Product ID : {p.get('id')}")
            print(f"   - Price      : ${price}")
            print(f"   - SKU        : {sku or 'None'}")
            print("-" * 50)
    finally:
        await client.close()


if __name__ == "__main__":
    asyncio.run(main())

