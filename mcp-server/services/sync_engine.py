"""Bi-directional catalog, inventory, order reconciliation, and auto-sync engine."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import hashlib
import json
import re
from typing import Any, Dict, List, Optional, Tuple

from config import settings
from services.erp_client import erp_client, ERPClientError, ERPAPIError
from services.shopify_client import ShopifyClient


def _strip_html(raw: str) -> str:
    return re.sub(r"<[^>]+>", " ", raw or "").strip()


async def fetch_all_shopify_products(client: Any, limit: int = 250) -> List[Dict[str, Any]]:
    """Fetch Shopify products using pagination if available, else single page."""
    if hasattr(client, "get_all_pages"):
        return await client.get_all_pages("/products.json", "products", params={"limit": limit})
    res = await client.get("/products.json", params={"limit": limit})
    return res.get("products", [])


def index_shopify_catalog(
    products: List[Dict[str, Any]],
) -> Tuple[Dict[int, Dict[str, Any]], Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    """Build lookup maps of Shopify variants by product ID, SKU, and lowercased title."""
    by_shopify_id: Dict[int, Dict[str, Any]] = {}
    by_sku: Dict[str, Dict[str, Any]] = {}
    by_title: Dict[str, Dict[str, Any]] = {}

    for p in products:
        pid = p.get("id")
        title_key = (p.get("title") or "").strip().lower()
        variants = p.get("variants") or []
        if title_key:
            by_title[title_key] = p
        if pid is not None and variants:
            by_shopify_id[int(pid)] = {"product": p, "variant": variants[0]}
        for v in variants:
            sku = (v.get("sku") or "").strip()
            if sku:
                by_sku[sku.lower()] = {"product": p, "variant": v}

    return by_shopify_id, by_sku, by_title


def _build_erp_lookup(erp_stock: Dict[str, Dict[str, Any]]) -> Tuple[
    Dict[int, Dict[str, Any]],
    Dict[str, Dict[str, Any]],
    Dict[str, Dict[str, Any]],
    Dict[int, Dict[str, Any]],
]:
    by_shopify_id: Dict[int, Dict[str, Any]] = {}
    by_inv_item_id: Dict[int, Dict[str, Any]] = {}
    by_sku: Dict[str, Dict[str, Any]] = {}
    by_name: Dict[str, Dict[str, Any]] = {}

    for sku, item in erp_stock.items():
        if sku:
            by_sku[sku.lower()] = item
        name_key = (item.get("name") or "").strip().lower()
        if name_key:
            by_name[name_key] = item
        spid = item.get("shopify_product_id")
        if spid is not None:
            by_shopify_id[int(spid)] = item
        inv_id = item.get("shopify_inventory_item_id")
        if inv_id is not None:
            by_inv_item_id[int(inv_id)] = item

    return by_shopify_id, by_sku, by_name, by_inv_item_id


def _match_erp_item_for_shopify(
    shopify_prod: Dict[str, Any],
    by_shopify_id: Dict[int, Dict[str, Any]],
    by_sku: Dict[str, Dict[str, Any]],
    by_name: Dict[str, Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    spid = shopify_prod.get("id")
    if spid is not None and int(spid) in by_shopify_id:
        return by_shopify_id[int(spid)]
    for v in shopify_prod.get("variants") or []:
        sku = (v.get("sku") or "").strip().lower()
        if sku and sku in by_sku:
            return by_sku[sku]
    title_key = (shopify_prod.get("title") or "").strip().lower()
    if title_key and title_key in by_name:
        return by_name[title_key]
    return None


async def run_sync_erp_to_shopify(
    client: Any,
    *,
    dry_run: bool = False,
    sync_stock: bool = True,
) -> Dict[str, Any]:
    """Push ERP products, prices, and stock quantities into Shopify."""
    try:
        erp_stock = await erp_client.get_warehouse_stock()
    except ERPClientError as exc:
        return {"success": False, "error": f"Failed to read ERP warehouse stock: {exc}"}

    created: List[Dict[str, Any]] = []
    updated_prices: List[Dict[str, Any]] = []
    updated_stock: List[Dict[str, Any]] = []
    unchanged: List[str] = []
    errors: List[Dict[str, Any]] = []

    try:
        shopify_products = await fetch_all_shopify_products(client)
        by_shopify_id, by_sku, by_title = index_shopify_catalog(shopify_products)

        for sku, item in erp_stock.items():
            name = item.get("name", sku)
            erp_price = round(float(item.get("price", 0.0)), 2)
            stock = max(0, int(item.get("stock", 0)))
            desc = item.get("desc", "") or ""
            category = item.get("category", "") or ""
            erp_pid = item.get("product_id")
            erp_shopify_pid = item.get("shopify_product_id")

            match = None
            if erp_shopify_pid is not None:
                match = by_shopify_id.get(int(erp_shopify_pid))
            if not match:
                match = by_sku.get(sku.lower())
            if not match and name.strip().lower() in by_title:
                matched_prod = by_title[name.strip().lower()]
                variants = matched_prod.get("variants") or []
                if variants:
                    match = {"product": matched_prod, "variant": variants[0]}

            if not match:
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
                        {
                            "sku": sku,
                            "title": name,
                            "price": f"{erp_price:.2f}",
                            "stock": stock,
                            "dry_run": True,
                        }
                    )
                    continue

                try:
                    created_res = await client.post("/products.json", json=payload)
                    prod = created_res.get("product", {})
                    variants = prod.get("variants") or []
                    first_v = variants[0] if variants else {}
                    spid = prod.get("id")
                    svid = first_v.get("id")
                    inv_item_id = first_v.get("inventory_item_id")

                    if erp_pid is not None and spid is not None:
                        try:
                            await erp_client.update_product(
                                int(erp_pid),
                                sku=sku,
                                shopify_product_id=spid,
                                shopify_variant_id=svid,
                                shopify_inventory_item_id=inv_item_id,
                                sync_origin="shopify",
                            )
                        except ERPClientError:
                            pass

                    created.append(
                        {
                            "sku": sku,
                            "title": name,
                            "shopify_product_id": spid,
                            "variant_id": svid,
                            "price": f"{erp_price:.2f}",
                            "stock": stock,
                        }
                    )
                except Exception as exc:
                    errors.append({"sku": sku, "action": "create", "error": str(exc)})
            else:
                prod = match["product"]
                variant = match["variant"]
                variant_id = variant.get("id")
                shopify_price = round(float(variant.get("price") or 0.0), 2)
                shopify_qty = variant.get("inventory_quantity")
                inv_item_id = variant.get("inventory_item_id")

                price_changed = abs(shopify_price - erp_price) > 0.009
                stock_changed = (
                    sync_stock
                    and inv_item_id is not None
                    and shopify_qty is not None
                    and int(shopify_qty) != stock
                    and hasattr(client, "set_inventory_level")
                )

                if not price_changed and not stock_changed:
                    unchanged.append(sku)
                    continue

                if price_changed:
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
                    else:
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

                if stock_changed:
                    if dry_run:
                        updated_stock.append(
                            {
                                "sku": sku,
                                "variant_id": variant_id,
                                "old_stock": int(shopify_qty),
                                "new_stock": stock,
                                "dry_run": True,
                            }
                        )
                    else:
                        try:
                            await client.set_inventory_level(int(inv_item_id), stock)
                            updated_stock.append(
                                {
                                    "sku": sku,
                                    "variant_id": variant_id,
                                    "old_stock": int(shopify_qty),
                                    "new_stock": stock,
                                }
                            )
                        except Exception as exc:
                            msg = str(exc)
                            if "403" in msg and ("locations" in msg.lower() or "inventory" in msg.lower()):
                                unchanged.append(sku)
                            else:
                                errors.append({"sku": sku, "action": "update_stock", "error": msg})

        return {
            "success": len(errors) == 0,
            "dry_run": dry_run,
            "erp_items_inspected": len(erp_stock),
            "created_count": len(created),
            "updated_price_count": len(updated_prices),
            "updated_stock_count": len(updated_stock),
            "unchanged_count": len(unchanged),
            "created": created,
            "updated_prices": updated_prices,
            "updated_stock": updated_stock,
            "unchanged_skus": unchanged,
            "errors": errors,
        }
    except Exception as exc:
        return {"success": False, "error": f"Shopify sync failed: {exc}"}


async def upsert_shopify_product_to_erp(
    shopify_prod: Dict[str, Any],
    *,
    erp_lookups: Optional[Tuple[Dict[int, Dict[str, Any]], Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]], Dict[int, Dict[str, Any]]]] = None,
    dry_run: bool = False,
    sync_quantities: bool = True,
    create_missing: bool = True,
) -> Dict[str, Any]:
    """Create or update a single Shopify product in the ERP backend."""
    title = (shopify_prod.get("title") or "").strip()
    if not title:
        return {"outcome": "skipped"}

    if erp_lookups is None:
        erp_stock = await erp_client.get_warehouse_stock()
        erp_lookups = _build_erp_lookup(erp_stock)

    by_shopify_id, by_sku, by_name, _ = erp_lookups
    variants = shopify_prod.get("variants") or []
    first_v = variants[0] if variants else {}
    shopify_pid = shopify_prod.get("id")
    shopify_vid = first_v.get("id")
    shopify_inv_id = first_v.get("inventory_item_id")
    sku = (first_v.get("sku") or "").strip() or (f"SHOPIFY-{shopify_pid}" if shopify_pid else "")
    price = round(float(first_v.get("price") or 0.0), 2)
    qty = max(0, sum(int(v.get("inventory_quantity") or 0) for v in variants))
    desc = _strip_html(shopify_prod.get("body_html") or "")
    category = (shopify_prod.get("product_type") or "").strip() or None

    match = _match_erp_item_for_shopify(shopify_prod, by_shopify_id, by_sku, by_name)

    if not match:
        if not create_missing:
            return {"outcome": "skipped"}
        if dry_run:
            return {
                "outcome": "created",
                "record": {
                    "title": title,
                    "sku": sku or None,
                    "price": f"{price:.2f}",
                    "quantity": qty,
                    "dry_run": True,
                },
            }
        compare_at_raw = first_variant.get("compare_at_price")
        try:
            compare_at = float(compare_at_raw) if compare_at_raw not in (None, "") else None
        except (TypeError, ValueError):
            compare_at = None
        if compare_at is not None and compare_at > price and compare_at > 0:
            retail_price_val = compare_at
            discount_val = round(((compare_at - price) / compare_at) * 100, 2)
        else:
            retail_price_val = price
            discount_val = 0.0

        created_erp = await erp_client.create_product(
            name=title,
            quantity=qty,
            retail_price=retail_price_val,
            sale_price=price,
            discount=discount_val,
            category=category,
            description=desc or None,
            sku=sku or None,
            shopify_product_id=shopify_pid,
            shopify_variant_id=shopify_vid,
            shopify_inventory_item_id=shopify_inv_id,
            sync_origin="shopify",
        )
        img_src = (
            (shopify_prod.get("image") or {}).get("src")
            or ((shopify_prod.get("images") or [{}])[0] or {}).get("src")
            or ""
        )
        if img_src and created_erp.get("id"):
            await erp_client.upload_product_image_from_url(int(created_erp["id"]), img_src)
        return {
            "outcome": "created",
            "record": {
                "title": title,
                "sku": sku or None,
                "erp_product_id": created_erp.get("id"),
                "price": f"{price:.2f}",
                "quantity": qty,
            },
        }

    erp_id = match.get("product_id")
    erp_price = round(float(match.get("price") or 0.0), 2)
    erp_qty = int(match.get("stock") or 0)
    price_diff = abs(erp_price - price) > 0.009
    qty_diff = sync_quantities and (erp_qty != qty)
    ids_missing = (
        shopify_pid is not None and match.get("shopify_product_id") != shopify_pid
    ) or (
        sku and not (match.get("sku") or "").startswith("ERP-") and match.get("sku") != sku
    )

    if not price_diff and not qty_diff and not ids_missing:
        return {"outcome": "unchanged", "key": sku or title}

    if erp_id is None:
        raise ERPClientError("ERP record missing numeric product_id.")

    if dry_run:
        return {
            "outcome": "updated",
            "record": {
                "title": title,
                "erp_product_id": erp_id,
                "old_price": f"{erp_price:.2f}",
                "new_price": f"{price:.2f}",
                "old_qty": erp_qty,
                "new_qty": qty,
                "dry_run": True,
            },
        }

    compare_at_raw = first_variant.get("compare_at_price")
    try:
        compare_at = float(compare_at_raw) if compare_at_raw not in (None, "") else None
    except (TypeError, ValueError):
        compare_at = None
    if compare_at is not None and compare_at > price and compare_at > 0:
        retail_price_val = compare_at
        discount_val = round(((compare_at - price) / compare_at) * 100, 2)
    else:
        retail_price_val = price
        discount_val = 0.0

    await erp_client.update_product(
        int(erp_id),
        retail_price=retail_price_val if price_diff else None,
        sale_price=price if price_diff else None,
        discount=discount_val if price_diff else None,
        quantity=qty if qty_diff else None,
        sku=sku or None,
        shopify_product_id=shopify_pid,
        shopify_variant_id=shopify_vid,
        shopify_inventory_item_id=shopify_inv_id,
        sync_origin="shopify",
    )
    if not existing.get("thumbnail_url"):
        img_src = (
            (shopify_prod.get("image") or {}).get("src")
            or ((shopify_prod.get("images") or [{}])[0] or {}).get("src")
            or ""
        )
        if img_src:
            await erp_client.upload_product_image_from_url(int(erp_id), img_src)
    return {
        "outcome": "updated",
        "record": {
            "title": title,
            "erp_product_id": erp_id,
            "old_price": f"{erp_price:.2f}",
            "new_price": f"{price:.2f}",
            "old_qty": erp_qty,
            "new_qty": qty,
        },
    }


async def run_sync_shopify_to_erp(
    client: Any,
    *,
    dry_run: bool = False,
    sync_quantities: bool = True,
    create_missing: bool = True,
) -> Dict[str, Any]:
    """Synchronize Shopify catalog items and quantities into ERP."""
    created: List[Dict[str, Any]] = []
    updated: List[Dict[str, Any]] = []
    unchanged: List[str] = []
    errors: List[Dict[str, Any]] = []

    try:
        shopify_products = await fetch_all_shopify_products(client)
    except Exception as exc:
        return {"success": False, "error": f"Failed to read Shopify products: {exc}"}

    try:
        erp_stock = await erp_client.get_warehouse_stock()
    except ERPClientError as exc:
        return {"success": False, "error": f"Failed to read ERP warehouse stock: {exc}"}

    erp_lookups = _build_erp_lookup(erp_stock)

    for p in shopify_products:
        title = (p.get("title") or "").strip()
        if not title:
            continue
        try:
            res = await upsert_shopify_product_to_erp(
                p,
                erp_lookups=erp_lookups,
                dry_run=dry_run,
                sync_quantities=sync_quantities,
                create_missing=create_missing,
            )
            outcome = res.get("outcome")
            if outcome == "created":
                created.append(res["record"])
            elif outcome == "updated":
                updated.append(res["record"])
            elif outcome == "unchanged":
                unchanged.append(res["key"])
        except ERPClientError as exc:
            errors.append({"title": title, "action": "sync", "error": str(exc)})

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


async def _reconcile_single_shopify_order(
    order: Dict[str, Any],
    *,
    erp_invoices: List[Dict[str, Any]],
    erp_stock: Dict[str, Dict[str, Any]],
    shopify_products: Optional[List[Dict[str, Any]]] = None,
    client: Any = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Reconcile one Shopify Order against ERP Invoices & Stock."""
    order_id = order.get("id")
    if order_id is None:
        return {"outcome": "skipped"}

    draft_id = order.get("draft_order_id")
    financial_status = (order.get("financial_status") or "").strip().lower()
    is_cancelled = bool(order.get("cancelled_at"))
    is_paid = financial_status in ("paid", "partially_paid", "authorized")

    # Find linked ERP invoice by shopify_order_id or shopify_draft_order_id
    linked_invoice = None
    for inv in erp_invoices:
        if inv.get("shopify_order_id") == order_id:
            linked_invoice = inv
            break
        if draft_id is not None and inv.get("shopify_draft_order_id") == draft_id:
            linked_invoice = inv
            break

    # Fallback: match draft order note / order status if Shopify doesn't expose draft_order_id directly
    if linked_invoice is None and client is not None and order.get("source_name") == "shopify_draft_order":
        try:
            drafts = await client.get_draft_orders(status="completed", limit=50)
            for d in drafts:
                if d.get("order_id") == order_id:
                    for inv in erp_invoices:
                        if inv.get("shopify_draft_order_id") == d.get("id"):
                            linked_invoice = inv
                            break
        except Exception:
            pass

    if linked_invoice is not None:
        inv_id = linked_invoice.get("id")
        inv_status = (linked_invoice.get("status") or "unpaid").strip().lower()

        if is_cancelled and inv_status not in ("cancelled", "void", "paid"):
            if dry_run:
                return {"outcome": "cancelled", "invoice_id": inv_id, "shopify_order_id": order_id, "dry_run": True}
            updated = await erp_client.update_invoice_status(
                int(inv_id), status="cancelled", shopify_order_id=int(order_id)
            )
            return {"outcome": "cancelled", "invoice": updated, "shopify_order_id": order_id}

        if is_paid and inv_status == "unpaid":
            if dry_run:
                return {"outcome": "marked_paid", "invoice_id": inv_id, "shopify_order_id": order_id, "dry_run": True}
            updated = await erp_client.update_invoice_status(
                int(inv_id), status="paid", shopify_order_id=int(order_id)
            )
            return {"outcome": "marked_paid", "invoice": updated, "shopify_order_id": order_id}

        return {"outcome": "unchanged", "shopify_order_id": order_id}

    # Skip creating new invoice for already-cancelled storefront orders not in ERP
    if is_cancelled:
        return {"outcome": "unchanged", "shopify_order_id": order_id}

    # New storefront order -> map line items to ERP products & create ERP invoice
    by_shopify_id, by_sku, by_name, _ = _build_erp_lookup(erp_stock)
    shopify_by_id = {p.get("id"): p for p in (shopify_products or []) if p.get("id") is not None}

    invoice_items: List[Dict[str, Any]] = []
    should_deduct_stock = False

    for li in order.get("line_items") or []:
        qty = int(li.get("quantity") or 0)
        if qty <= 0:
            continue
        li_sku = (li.get("sku") or "").strip().lower()
        li_prod_id = li.get("product_id")
        li_title = (li.get("title") or "").strip().lower()

        erp_match = None
        if li_prod_id is not None and int(li_prod_id) in by_shopify_id:
            erp_match = by_shopify_id[int(li_prod_id)]
        elif li_sku and li_sku in by_sku:
            erp_match = by_sku[li_sku]
        elif li_title and li_title in by_name:
            erp_match = by_name[li_title]

        if erp_match is None and li_prod_id is not None and li_prod_id in shopify_by_id and not dry_run:
            upsert_res = await upsert_shopify_product_to_erp(
                shopify_by_id[li_prod_id],
                erp_lookups=(by_shopify_id, by_sku, by_name, {}),
                create_missing=True,
            )
            if upsert_res.get("outcome") == "created":
                erp_stock = await erp_client.get_warehouse_stock()
                by_shopify_id, by_sku, by_name, _ = _build_erp_lookup(erp_stock)
                erp_match = by_shopify_id.get(int(li_prod_id)) or by_name.get(li_title)

        if erp_match and erp_match.get("product_id") is not None:
            invoice_items.append({"product_id": int(erp_match["product_id"]), "quantity": qty})
            # Check if ERP stock still exceeds Shopify's post-order quantity
            sp = shopify_by_id.get(li_prod_id) if li_prod_id is not None else None
            if sp:
                variants = sp.get("variants") or []
                v_qty = sum(int(v.get("inventory_quantity") or 0) for v in variants)
                if int(erp_match.get("stock") or 0) > v_qty:
                    should_deduct_stock = True
            elif int(erp_match.get("stock") or 0) >= qty:
                should_deduct_stock = True

    if not invoice_items:
        return {"outcome": "skipped", "reason": "No mappable ERP line items", "shopify_order_id": order_id}

    customer = order.get("customer") or {}
    c_name = (
        f"{customer.get('first_name', '')} {customer.get('last_name', '')}".strip()
        or order.get("email")
        or f"Shopify Order #{order.get('order_number', order_id)}"
    )
    c_email = order.get("email") or customer.get("email")
    target_status = "paid" if is_paid else "unpaid"

    if dry_run:
        return {
            "outcome": "created",
            "shopify_order_id": order_id,
            "customer_name": c_name,
            "status": target_status,
            "items": invoice_items,
            "dry_run": True,
        }

    created_inv = await erp_client.create_invoice(
        customer_name=c_name,
        customer_email=c_email,
        items=invoice_items,
        status=target_status,
        shopify_order_id=int(order_id),
        shopify_draft_order_id=int(draft_id) if draft_id is not None else None,
        source="shopify_storefront",
        deduct_stock=should_deduct_stock,
    )
    return {"outcome": "created", "invoice": created_inv, "shopify_order_id": order_id}


async def run_reconcile_shopify_orders(
    client: Any,
    *,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Reconcile Shopify storefront & Draft Orders into ERP invoices & stock."""
    created_invoices: List[Dict[str, Any]] = []
    marked_paid: List[Dict[str, Any]] = []
    cancelled: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []

    try:
        orders = await client.get_orders(status="any", limit=50)
        shopify_products = await fetch_all_shopify_products(client)
    except Exception as exc:
        msg = str(exc)
        if "403" in msg and "protected customer data" in msg.lower():
            return {
                "success": True,
                "skipped": True,
                "reason": "Shopify app is not approved for Protected Customer Data (/orders.json); skipping order polling.",
                "orders_inspected": 0,
                "created_invoices_count": 0,
                "marked_paid_count": 0,
                "cancelled_count": 0,
            }
        return {"success": False, "error": f"Failed to read Shopify orders: {exc}"}

    try:
        erp_invoices = await erp_client.get_invoices()
        erp_stock = await erp_client.get_warehouse_stock()
    except ERPClientError as exc:
        return {"success": False, "error": f"Failed to read ERP state: {exc}"}

    for order in orders:
        try:
            res = await _reconcile_single_shopify_order(
                order,
                erp_invoices=erp_invoices,
                erp_stock=erp_stock,
                shopify_products=shopify_products,
                client=client,
                dry_run=dry_run,
            )
            out = res.get("outcome")
            if out == "created":
                created_invoices.append(res)
            elif out == "marked_paid":
                marked_paid.append(res)
            elif out == "cancelled":
                cancelled.append(res)
        except ERPClientError as exc:
            errors.append({"shopify_order_id": order.get("id"), "error": str(exc)})

    return {
        "success": len(errors) == 0,
        "dry_run": dry_run,
        "orders_inspected": len(orders),
        "created_invoices_count": len(created_invoices),
        "marked_paid_count": len(marked_paid),
        "cancelled_count": len(cancelled),
        "created_invoices": created_invoices,
        "marked_paid": marked_paid,
        "cancelled": cancelled,
        "errors": errors,
    }


async def handle_shopify_webhook(topic: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Handle an incoming verified Shopify webhook topic."""
    t = (topic or "").strip().lower()

    if t in ("products/create", "products/update"):
        res = await upsert_shopify_product_to_erp(payload, create_missing=True)
        return {"success": True, "topic": t, **res}

    if t == "products/delete":
        spid = payload.get("id")
        if spid is None:
            return {"success": False, "topic": t, "error": "Missing product id in webhook payload."}
        erp_stock = await erp_client.get_warehouse_stock()
        by_shopify_id, _, _, _ = _build_erp_lookup(erp_stock)
        match = by_shopify_id.get(int(spid))
        if not match or match.get("product_id") is None:
            return {"success": True, "topic": t, "outcome": "not_found_in_erp"}
        erp_pid = int(match["product_id"])
        try:
            await erp_client.delete_product(erp_pid, sync_origin="shopify")
            return {"success": True, "topic": t, "outcome": "deleted", "erp_product_id": erp_pid}
        except ERPAPIError as exc:
            if exc.status_code == 409:
                await erp_client.update_product(erp_pid, quantity=0, sync_origin="shopify")
                return {
                    "success": True,
                    "topic": t,
                    "outcome": "zeroed_stock_in_erp",
                    "erp_product_id": erp_pid,
                }
            raise

    if t == "inventory_levels/update":
        inv_item_id = payload.get("inventory_item_id")
        available = payload.get("available")
        if inv_item_id is None or available is None:
            return {"success": False, "topic": t, "error": "Missing inventory_item_id or available."}
        erp_stock = await erp_client.get_warehouse_stock()
        _, _, _, by_inv_item_id = _build_erp_lookup(erp_stock)
        match = by_inv_item_id.get(int(inv_item_id))
        if not match or match.get("product_id") is None:
            return {"success": True, "topic": t, "outcome": "unmapped_inventory_item"}
        erp_pid = int(match["product_id"])
        new_qty = max(0, int(available))
        await erp_client.update_product(erp_pid, quantity=new_qty, sync_origin="shopify")
        return {
            "success": True,
            "topic": t,
            "outcome": "stock_updated",
            "erp_product_id": erp_pid,
            "quantity": new_qty,
        }

    if t in ("orders/create", "orders/updated", "orders/paid", "orders/cancelled"):
        erp_invoices = await erp_client.get_invoices()
        erp_stock = await erp_client.get_warehouse_stock()
        res = await _reconcile_single_shopify_order(
            payload,
            erp_invoices=erp_invoices,
            erp_stock=erp_stock,
        )
        return {"success": True, "topic": t, **res}

    if t == "draft_orders/delete":
        draft_id = payload.get("id")
        if draft_id is None:
            return {"success": False, "topic": t, "error": "Missing draft_order id."}
        erp_invoices = await erp_client.get_invoices()
        for inv in erp_invoices:
            if inv.get("shopify_draft_order_id") == draft_id and (inv.get("status") or "").lower() == "unpaid":
                await erp_client.update_invoice_status(int(inv["id"]), status="cancelled")
                return {"success": True, "topic": t, "outcome": "invoice_cancelled", "invoice_id": inv["id"]}
        return {"success": True, "topic": t, "outcome": "no_matching_unpaid_invoice"}

    return {"success": True, "topic": t, "outcome": "ignored_unsupported_topic"}


def _hash_erp_state(stock: Dict[str, Dict[str, Any]]) -> str:
    compact = sorted(
        (
            sku,
            item.get("name"),
            int(item.get("stock") or 0),
            round(float(item.get("price") or 0.0), 2),
        )
        for sku, item in stock.items()
    )
    return hashlib.sha256(json.dumps(compact).encode("utf-8")).hexdigest()


def _hash_shopify_state(products: List[Dict[str, Any]]) -> str:
    compact = sorted(
        (
            p.get("id"),
            p.get("title"),
            p.get("updated_at"),
            [
                (v.get("id"), v.get("sku"), v.get("price"), v.get("inventory_quantity"))
                for v in (p.get("variants") or [])
            ],
        )
        for p in products
    )
    return hashlib.sha256(json.dumps(compact, default=str).encode("utf-8")).hexdigest()


class AutoSyncManager:
    """Toggleable background poller keeping Shopify and ERP aligned locally."""

    def __init__(self) -> None:
        self.enabled: bool = bool(settings.auto_sync_enabled)
        self.interval_seconds: int = max(5, int(settings.auto_sync_interval_seconds))
        self._task: Optional[asyncio.Task[None]] = None
        self._stop_event = asyncio.Event()
        self._lock = asyncio.Lock()
        self.last_run_at: Optional[str] = None
        self.last_summary: Optional[Dict[str, Any]] = None
        self.last_error: Optional[str] = None
        self._last_erp_hash: Optional[str] = None
        self._last_shopify_hash: Optional[str] = None

    def status(self) -> Dict[str, Any]:
        return {
            "enabled": self.enabled,
            "interval_seconds": self.interval_seconds,
            "running": self._task is not None and not self._task.done(),
            "last_run_at": self.last_run_at,
            "last_summary": self.last_summary,
            "last_error": self.last_error,
        }

    def configure(
        self,
        *,
        enabled: Optional[bool] = None,
        interval_seconds: Optional[int] = None,
    ) -> Dict[str, Any]:
        if enabled is not None:
            self.enabled = bool(enabled)
        if interval_seconds is not None:
            self.interval_seconds = max(5, int(interval_seconds))
        return self.status()

    async def start(self) -> None:
        if self._task is not None and not self._task.done():
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._loop(), name="shopify-erp-auto-sync")

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def run_once(self) -> Dict[str, Any]:
        """Run one safe order-reconciliation + directional sync cycle."""
        if not settings.shopify_shop.strip():
            return {"skipped": True, "reason": "SHOPIFY_SHOP is not configured."}

        async with self._lock:
            client = ShopifyClient()
            try:
                orders_res = await run_reconcile_shopify_orders(client)
                shopify_products = await fetch_all_shopify_products(client)
                erp_stock = await erp_client.get_warehouse_stock()

                shopify_hash = _hash_shopify_state(shopify_products)
                erp_hash = _hash_erp_state(erp_stock)

                sync_actions: Dict[str, Any] = {}
                shopify_sync_ok = True
                erp_sync_ok = True

                shopify_changed = self._last_shopify_hash is None or shopify_hash != self._last_shopify_hash
                erp_changed = self._last_erp_hash is None or erp_hash != self._last_erp_hash

                if shopify_changed:
                    res_s2e = await run_sync_shopify_to_erp(client)
                    sync_actions["shopify_to_erp"] = res_s2e
                    shopify_sync_ok = bool(res_s2e.get("success"))
                    if shopify_sync_ok:
                        erp_hash = _hash_erp_state(await erp_client.get_warehouse_stock())
                        if self._last_erp_hash is not None and erp_hash == self._last_erp_hash:
                            erp_changed = False

                if erp_changed and shopify_sync_ok:
                    res_e2s = await run_sync_erp_to_shopify(client)
                    sync_actions["erp_to_shopify"] = res_e2s
                    erp_sync_ok = bool(res_e2s.get("success"))

                if shopify_sync_ok:
                    self._last_shopify_hash = _hash_shopify_state(await fetch_all_shopify_products(client))
                if erp_sync_ok and (not shopify_changed or shopify_sync_ok):
                    self._last_erp_hash = _hash_erp_state(await erp_client.get_warehouse_stock())

                summary = {
                    "orders_reconciled": orders_res,
                    **sync_actions,
                }
                self.last_run_at = datetime.now(timezone.utc).isoformat()
                self.last_summary = summary
                self.last_error = None
                return summary
            except Exception as exc:
                self.last_error = str(exc)
                return {"success": False, "error": str(exc)}
            finally:
                await client.close()

    async def _loop(self) -> None:
        while not self._stop_event.is_set():
            if self.enabled and settings.shopify_shop.strip():
                await self.run_once()
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=self.interval_seconds)
            except asyncio.TimeoutError:
                continue


auto_sync_manager = AutoSyncManager()

