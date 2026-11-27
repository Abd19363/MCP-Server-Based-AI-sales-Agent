"""Catalog Synchronization MCP Tools (ERP <-> Shopify)."""

import re
from typing import Any, Dict, List
try:
    from mcp.server.mcpserver import MCPServer as FastMCP
except ImportError:
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError:
        from mcp.server import FastMCP

from services.erp_client import erp_client, ERPClientError
from services.shopify_client import ShopifyClient


def register_sync_tools(mcp: FastMCP) -> None:
    """Register catalog synchronization tools with the FastMCP instance."""
    mcp.tool(
        name="sync_erp_to_shopify",
        description=(
            "Inspect the ERP warehouse stock data stream, compare it against the live Shopify "
            "product catalog, autonomously add missing product listings, and update mismatched "
            "variant price points."
        ),
    )(sync_erp_to_shopify)

    mcp.tool(
        name="sync_shopify_to_erp",
        description=(
            "Inspect the live Shopify product catalog, compare it against the ERP warehouse "
            "inventory, and create missing products or update mismatched prices/quantities in the ERP."
        ),
    )(sync_shopify_to_erp)


def _index_shopify_catalog(
    products: List[Dict[str, Any]],
) -> tuple[Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    """Build lookup maps of Shopify variants by SKU and products by lowercased title."""
    by_sku: Dict[str, Dict[str, Any]] = {}
    by_title: Dict[str, Dict[str, Any]] = {}

    for p in products:
        title_key = (p.get("title") or "").strip().lower()
        variants = p.get("variants") or []
        if title_key:
            by_title[title_key] = p
        for v in variants:
            sku = (v.get("sku") or "").strip()
            if sku:
                by_sku[sku.lower()] = {"product": p, "variant": v}

    return by_sku, by_title


async def sync_erp_to_shopify(dry_run: bool = False) -> Dict[str, Any]:
    """Synchronize ERP warehouse catalog items to the connected Shopify store.

    Args:
        dry_run: If True, report planned creations and price updates without mutating Shopify.
    """
    try:
        erp_stock = await erp_client.get_warehouse_stock()
    except ERPClientError as exc:
        return {"success": False, "error": f"Failed to read ERP warehouse stock: {exc}"}

    client = ShopifyClient()
    created: List[Dict[str, Any]] = []
    updated_prices: List[Dict[str, Any]] = []
    unchanged: List[str] = []
    errors: List[Dict[str, Any]] = []

    try:
        res = await client.get("/products.json", params={"limit": 250})
        shopify_products = res.get("products", [])
        by_sku, by_title = _index_shopify_catalog(shopify_products)

        for sku, item in erp_stock.items():
            name = item.get("name", sku)
            erp_price = round(float(item.get("price", 0.0)), 2)
            stock = int(item.get("stock", 0))
            desc = item.get("desc", "") or ""
            category = item.get("category", "") or ""

            match = by_sku.get(sku.lower())
            if not match and name.strip().lower() in by_title:
                matched_prod = by_title[name.strip().lower()]
                variants = matched_prod.get("variants") or []
                if variants:
                    match = {"product": matched_prod, "variant": variants[0]}

            if not match:
                # Missing listing -> create product on Shopify
                payload = {
                    "product": {
                        "title": name,
                        "body_html": desc,
                        "product_type": category,
                        "variants": [
                            {
                                "sku": sku,
                                "price": f"{erp_price:.2f}",
                                "inventory_management": "shopify",
                                "inventory_quantity": stock,
                            }
                        ],
                    }
                }
                if dry_run:
                    created.append(
                        {"sku": sku, "title": name, "price": f"{erp_price:.2f}", "dry_run": True}
                    )
                    continue

                try:
                    created_res = await client.post("/products.json", json=payload)
                    prod = created_res.get("product", {})
                    variants = prod.get("variants") or []
                    created.append(
                        {
                            "sku": sku,
                            "title": name,
                            "shopify_product_id": prod.get("id"),
                            "variant_id": variants[0].get("id") if variants else None,
                            "price": f"{erp_price:.2f}",
                        }
                    )
                except Exception as exc:
                    errors.append({"sku": sku, "action": "create", "error": str(exc)})
            else:
                variant = match["variant"]
                variant_id = variant.get("id")
                shopify_price = round(float(variant.get("price") or 0.0), 2)

                if abs(shopify_price - erp_price) > 0.009:
                    if dry_run:
                        updated_prices.append(
                            {
                                "sku": sku,
                                "variant_id": variant_id,
                                "old_price": f"{shopify_price:.2f}",
                                "new_price": f"{erp_price:.2f}",
                                "dry_run": True,
                            }
                        )
                        continue

                    try:
                        await client.put(
                            f"/variants/{variant_id}.json",
                            json={"variant": {"id": variant_id, "price": f"{erp_price:.2f}"}},
                        )
                        updated_prices.append(
                            {
                                "sku": sku,
                                "variant_id": variant_id,
                                "old_price": f"{shopify_price:.2f}",
                                "new_price": f"{erp_price:.2f}",
                            }
                        )
                    except Exception as exc:
                        errors.append({"sku": sku, "action": "update_price", "error": str(exc)})
                else:
                    unchanged.append(sku)

        return {
            "success": len(errors) == 0,
            "dry_run": dry_run,
            "erp_items_inspected": len(erp_stock),
            "created_count": len(created),
            "updated_price_count": len(updated_prices),
            "unchanged_count": len(unchanged),
            "created": created,
            "updated_prices": updated_prices,
            "unchanged_skus": unchanged,
            "errors": errors,
        }
    except Exception as exc:
        return {"success": False, "error": f"Shopify sync failed: {exc}"}
    finally:
        await client.close()


def _strip_html(raw: str) -> str:
    return re.sub(r"<[^>]+>", " ", raw or "").strip()


async def sync_shopify_to_erp(
    dry_run: bool = False,
    sync_quantities: bool = True,
) -> Dict[str, Any]:
    """Synchronize products from the connected Shopify store into the ERP backend.

    Args:
        dry_run: If True, report planned creations/updates without mutating the ERP.
        sync_quantities: If True, also update ERP stock quantity when it differs from Shopify.
    """
    client = ShopifyClient()
    created: List[Dict[str, Any]] = []
    updated: List[Dict[str, Any]] = []
    unchanged: List[str] = []
    errors: List[Dict[str, Any]] = []

    try:
        res = await client.get("/products.json", params={"limit": 250})
        shopify_products = res.get("products", [])
    except Exception as exc:
        return {"success": False, "error": f"Failed to read Shopify products: {exc}"}
    finally:
        await client.close()

    try:
        erp_stock = await erp_client.get_warehouse_stock()
    except ERPClientError as exc:
        return {"success": False, "error": f"Failed to read ERP warehouse stock: {exc}"}

    erp_by_sku = {sku.lower(): item for sku, item in erp_stock.items()}
    erp_by_name = {
        (item.get("name") or "").strip().lower(): item
        for item in erp_stock.values()
        if (item.get("name") or "").strip()
    }

    for p in shopify_products:
        title = (p.get("title") or "").strip()
        if not title:
            continue
        variants = p.get("variants") or []
        first_v = variants[0] if variants else {}
        sku = (first_v.get("sku") or "").strip()
        price = round(float(first_v.get("price") or 0.0), 2)
        qty = max(0, sum(int(v.get("inventory_quantity") or 0) for v in variants))
        desc = _strip_html(p.get("body_html") or "")
        category = (p.get("product_type") or "").strip() or None

        match = erp_by_sku.get(sku.lower()) if sku else None
        if not match:
            match = erp_by_name.get(title.lower())

        if not match:
            if dry_run:
                created.append(
                    {"title": title, "sku": sku or None, "price": f"{price:.2f}", "quantity": qty, "dry_run": True}
                )
                continue
            try:
                created_erp = await erp_client.create_product(
                    name=title,
                    quantity=qty,
                    retail_price=price,
                    sale_price=price,
                    category=category,
                    description=desc or None,
                )
                created.append(
                    {
                        "title": title,
                        "sku": sku or None,
                        "erp_product_id": created_erp.get("id"),
                        "price": f"{price:.2f}",
                        "quantity": qty,
                    }
                )
            except ERPClientError as exc:
                errors.append({"title": title, "action": "create", "error": str(exc)})
        else:
            erp_id = match.get("product_id")
            erp_price = round(float(match.get("price") or 0.0), 2)
            erp_qty = int(match.get("stock") or 0)
            price_diff = abs(erp_price - price) > 0.009
            qty_diff = sync_quantities and (erp_qty != qty)

            if not price_diff and not qty_diff:
                unchanged.append(sku or title)
                continue

            if erp_id is None:
                errors.append(
                    {"title": title, "action": "update", "error": "ERP record missing numeric product_id."}
                )
                continue

            if dry_run:
                updated.append(
                    {
                        "title": title,
                        "erp_product_id": erp_id,
                        "old_price": f"{erp_price:.2f}",
                        "new_price": f"{price:.2f}",
                        "old_qty": erp_qty,
                        "new_qty": qty,
                        "dry_run": True,
                    }
                )
                continue

            try:
                await erp_client.update_product(
                    erp_id,
                    retail_price=price if price_diff else None,
                    sale_price=price if price_diff else None,
                    quantity=qty if qty_diff else None,
                )
                updated.append(
                    {
                        "title": title,
                        "erp_product_id": erp_id,
                        "old_price": f"{erp_price:.2f}",
                        "new_price": f"{price:.2f}",
                        "old_qty": erp_qty,
                        "new_qty": qty,
                    }
                )
            except ERPClientError as exc:
                errors.append({"title": title, "action": "update", "error": str(exc)})

    return {
        "success": len(errors) == 0,
        "dry_run": dry_run,
        "shopify_products_inspected": len(shopify_products),
        "created_count": len(created),
        "updated_count": len(updated),
        "unchanged_count": len(unchanged),
        "created": created,
        "updated": updated,
        "unchanged": unchanged,
        "errors": errors,
    }

