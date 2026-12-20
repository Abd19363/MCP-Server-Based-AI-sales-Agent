"""Customer-facing Shopify AI Sales Agent service.

Strictly isolated from internal ERP tables, stock quantities, purchase costs,
suppliers, invoices, analytics, and administrative tools.
"""

import asyncio
from dataclasses import dataclass
import json
import os
import re
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import requests

from app.services import gemini_service


ALLOWED_PRODUCT_FIELDS = (
    "image",
    "name",
    "category",
    "retail_price",
    "discount_percentage",
    "sale_price",
    "available",
)


@dataclass(frozen=True)
class StorefrontConfig:
    shop: str
    client_id: str
    client_secret: str
    api_version: str = "2025-01"


def _normalize_shop_domain(value: str | None) -> str:
    raw = (value or "").strip().lower()
    if not raw:
        return ""
    if "://" in raw:
        return (urlparse(raw).hostname or "").lower()
    return raw.split("/")[0].strip().lower()


def _get_storefront_config() -> StorefrontConfig:
    return StorefrontConfig(
        shop=_normalize_shop_domain(os.getenv("SHOPIFY_SHOP")),
        client_id=(os.getenv("SHOPIFY_CLIENT_ID") or "").strip(),
        client_secret=(os.getenv("SHOPIFY_CLIENT_SECRET") or "").strip(),
        api_version=(os.getenv("SHOPIFY_API_VERSION") or "2025-01").strip(),
    )


async def _get_shopify_access_token(cfg: StorefrontConfig) -> str:
    """Acquire a Shopify Admin API access token using client credentials."""
    static_token = (os.getenv("SHOPIFY_ACCESS_TOKEN") or "").strip()
    if static_token:
        return static_token

    if not cfg.shop or not cfg.client_id or not cfg.client_secret:
        raise RuntimeError("Shopify storefront credentials are not configured")

    url = f"https://{cfg.shop}/admin/oauth/access_token"
    def _post_token():
        resp = requests.post(
            url,
            data={
                "grant_type": "client_credentials",
                "client_id": cfg.client_id,
                "client_secret": cfg.client_secret,
            },
            timeout=15.0,
        )
        resp.raise_for_status()
        return resp.json()

    data = await asyncio.to_thread(_post_token)
    token = (data.get("access_token") or "").strip()
    if not token:
        raise RuntimeError("Shopify token response missing access_token")
    return token


def sanitize_shopify_product(raw_product: Dict[str, Any]) -> Dict[str, Any]:
    """Map a raw Shopify product to the strict customer-visible allowlist."""
    variants = raw_product.get("variants") or []
    first_variant = variants[0] if variants else {}

    def _to_float(val: Any) -> Optional[float]:
        if val is None or val == "":
            return None
        try:
            return float(val)
        except (TypeError, ValueError):
            return None

    sale_price = _to_float(first_variant.get("price"))
    compare_at = _to_float(first_variant.get("compare_at_price"))

    if compare_at is not None and sale_price is not None and compare_at > sale_price:
        retail_price = compare_at
        discount_pct = round(((compare_at - sale_price) / compare_at) * 100, 1)
    else:
        retail_price = sale_price
        discount_pct = 0.0

    # Public availability only (never expose numeric inventory_quantity)
    available = any(
        (v.get("inventory_policy") == "continue")
        or (
            isinstance(v.get("inventory_quantity"), (int, float))
            and v.get("inventory_quantity", 0) > 0
        )
        or (v.get("available") is True)
        for v in variants
    ) if variants else (raw_product.get("status") == "active")

    images = raw_product.get("images") or []
    image_src = ""
    if raw_product.get("image") and isinstance(raw_product.get("image"), dict):
        image_src = raw_product["image"].get("src") or ""
    elif images and isinstance(images[0], dict):
        image_src = images[0].get("src") or ""

    return {
        "image": image_src,
        "name": str(raw_product.get("title") or "").strip(),
        "category": str(raw_product.get("product_type") or "General").strip() or "General",
        "retail_price": retail_price,
        "discount_percentage": discount_pct,
        "sale_price": sale_price,
        "available": bool(available),
    }


async def fetch_public_shopify_products(limit: int = 50) -> List[Dict[str, Any]]:
    """Fetch active products from Shopify and return only allowlisted public fields."""
    cfg = _get_storefront_config()
    token = await _get_shopify_access_token(cfg)
    url = f"https://{cfg.shop}/admin/api/{cfg.api_version}/products.json"
    params = {"status": "active", "limit": min(max(limit, 1), 250)}

    def _get_products():
        resp = requests.get(
            url,
            params=params,
            headers={"X-Shopify-Access-Token": token},
            timeout=20.0,
        )
        resp.raise_for_status()
        return resp.json().get("products") or []

    products = await asyncio.to_thread(_get_products)

    return [sanitize_shopify_product(p) for p in products if p.get("title")]


def _filter_products_for_query(
    products: List[Dict[str, Any]],
    query: str,
) -> List[Dict[str, Any]]:
    """Lightweight deterministic filtering for common shopping intents."""
    q = (query or "").strip().lower()
    if not q or any(k in q for k in ("all products", "show all", "everything", "catalog")):
        return products[:10]

    if any(k in q for k in ("discount", "sale", "deal", "offer", "promo", "cheaper")):
        discounted = [p for p in products if (p.get("discount_percentage") or 0) > 0]
        return discounted[:10] if discounted else products[:10]

    if any(k in q for k in ("available", "in stock", "ready")):
        avail = [p for p in products if p.get("available")]
        # Further narrow by keywords if present
        tokens = [t for t in re.findall(r"[a-z0-9]+", q) if t not in {"available", "in", "stock", "find", "show", "me", "the", "a", "an"}]
        if tokens:
            matched = [
                p for p in avail
                if any(t in p["name"].lower() or t in p["category"].lower() for t in tokens)
            ]
            if matched:
                return matched[:10]
        return avail[:10]

    tokens = [t for t in re.findall(r"[a-z0-9]+", q) if len(t) > 2]
    if tokens:
        matched = [
            p for p in products
            if any(t in p["name"].lower() or t in p["category"].lower() for t in tokens)
        ]
        if matched:
            return matched[:10]

    return products[:10]


async def handle_storefront_chat(message: str) -> Dict[str, Any]:
    """Process a customer storefront query using only public Shopify product data."""
    clean_message = (message or "").strip()
    if not clean_message:
        return {
            "reply": "Hi! I'm your AI shopping assistant. Ask me about our products, discounts, or what you're looking for today.",
            "products": [],
        }

    products = await fetch_public_shopify_products(limit=50)
    candidate_products = _filter_products_for_query(products, clean_message)

    if not products:
        return {
            "reply": "Our storefront catalog is currently empty. Please check back soon!",
            "products": [],
        }

    # Try Gemini for natural-language shopping recommendations grounded strictly in candidate_products
    reply = ""
    if (os.getenv("GEMINI_API_KEY") or "").strip():
        system_prompt = (
            "You are a helpful, friendly ecommerce AI Sales Agent for a Shopify store. "
            "You ONLY answer shopping questions using the provided JSON list of public products. "
            "NEVER invent products, prices, discounts, or availability. "
            "NEVER mention internal stock quantities, purchase costs, profit margins, suppliers, invoices, or ERP internals. "
            "Keep your response concise and helpful."
        )
        user_prompt = (
            f"Customer message: {clean_message}\n\n"
            f"Available public catalog:\n{json.dumps(candidate_products, ensure_ascii=False)}"
        )
        try:
            ai_result = gemini_service.generate_response_sync(
                query=user_prompt,
                system_instruction=system_prompt,
            )
            if isinstance(ai_result, dict) and ai_result.get("reply"):
                reply = str(ai_result["reply"]).strip()
            elif isinstance(ai_result, str) and ai_result.strip():
                reply = ai_result.strip()
        except Exception:
            reply = ""

    if not reply:
        if candidate_products:
            names = ", ".join(p["name"] for p in candidate_products[:3])
            reply = f"Here are some products from our store that match your request: {names}."
        else:
            reply = "I couldn't find an exact match, but here are some popular items from our store."

    return {
        "reply": reply,
        "products": candidate_products,
    }
