"""Shopify REST Admin API client for ERP-MCP-Server.

Provides:
- Client-credentials grant token acquisition & caching (plus static Admin token support).
- Async HTTP wrappers (GET, POST, PUT, DELETE) with 429 rate-limit handling and empty-body safety.
- Cursor-based pagination for Shopify list endpoints.
- Inventory location/level helpers, order/draft-order queries, and webhook management/HMAC verification.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import re
import time
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlparse

import httpx

from config import settings

# Internal token cache
_token_cache: Dict[str, Any] = {
    "access_token": None,
    "expires_at": 0.0,
}

_NEXT_LINK_RE = re.compile(r'<([^>]+)>;\s*rel="next"')


def _log_debug(message: str) -> None:
    """Safe debug logger guaranteeing credentials are never printed."""
    print(f"[ShopifyClient] {message}")


def verify_shopify_webhook_hmac(
    raw_body: bytes,
    hmac_header: Optional[str],
    secret: Optional[str] = None,
) -> bool:
    """Verify Shopify `X-Shopify-Hmac-Sha256` webhook signature in constant time."""
    signing_secret = (
        secret
        or settings.shopify_webhook_secret
        or settings.shopify_client_secret
    ).strip()
    if not signing_secret or not hmac_header:
        return False

    digest = hmac.new(
        signing_secret.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).digest()
    computed = base64.b64encode(digest).decode("utf-8")
    return hmac.compare_digest(computed, hmac_header.strip())


async def _fetch_access_token() -> str:
    """Obtain an Admin API access token via Shopify client-credentials grant."""
    shop = settings.shopify_shop
    if not shop:
        raise RuntimeError("SHOPIFY_SHOP is not configured in the environment.")

    url = f"https://{shop}.myshopify.com/admin/oauth/access_token"
    payload = {
        "client_id": settings.shopify_client_id,
        "client_secret": settings.shopify_client_secret,
        "grant_type": "client_credentials",
    }
    async with httpx.AsyncClient(timeout=15) as client:
        try:
            response = await client.post(url, 
            data=payload, 
            headers={"Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
            },
        )
        except httpx.RequestError as exc:
            raise RuntimeError(f"Network error while obtaining Shopify token: {exc}") from exc

    if response.status_code != 200:
        raise RuntimeError(
            f"Failed to obtain Shopify access token - status {response.status_code}: {response.text}"
        )

    data = response.json()
    token = data.get("access_token")
    expires_in = data.get("expires_in", 3600)
    if not token:
        raise RuntimeError("Shopify token response missing 'access_token' field.")

    _token_cache["access_token"] = token
    _token_cache["expires_at"] = time.time() + int(expires_in) - 30
    _log_debug(f"Obtained new Shopify token, expires in {expires_in}s")
    return token


async def _get_valid_token() -> str:
    """Return a static/cached access token or fetch a fresh one."""
    if settings.shopify_access_token.strip():
        return settings.shopify_access_token.strip()
    if _token_cache["access_token"] and time.time() < _token_cache["expires_at"]:
        return _token_cache["access_token"]
    return await _fetch_access_token()


class ShopifyClient:
    """Reusable async client for Shopify REST Admin API."""

    def __init__(self) -> None:
        shop = settings.shopify_shop
        version = settings.shopify_api_version
        if not shop:
            raise RuntimeError("SHOPIFY_SHOP is not set in environment.")
        self.base_url = f"https://{shop}.myshopify.com/admin/api/{version}"
        self._client: Optional[httpx.AsyncClient] = None
        self._primary_location_id: Optional[int] = None
        self._last_headers: Dict[str, str] = {}

    async def _ensure_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(timeout=15)
        return self._client

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        json: Optional[Dict[str, Any]] = None,
        _retries: int = 3,
    ) -> Dict[str, Any]:
        """Perform an HTTP request against the Shopify REST Admin API."""
        token = await _get_valid_token()
        url = self.base_url + path
        client = await self._ensure_client()
        headers = {"X-Shopify-Access-Token": token, "Accept": "application/json"}
        try:
            response = await client.request(method, url, headers=headers, params=params, json=json)
        except httpx.RequestError as exc:
            raise RuntimeError(f"Network error during Shopify {method} {path}: {exc}") from exc

        if response.status_code == 429 and _retries > 0:
            retry_after = float(response.headers.get("Retry-After", "1"))
            _log_debug(f"Shopify rate-limit hit, retrying after {retry_after}s")
            await asyncio.sleep(retry_after)
            return await self.request(
                method, path, params=params, json=json, _retries=_retries - 1
            )

        if not (200 <= response.status_code < 300):
            raise RuntimeError(
                f"Shopify API error {response.status_code} for {method} {path}: {response.text}"
            )

        self._last_headers = dict(response.headers)
        if response.status_code == 204 or not response.content or not response.text.strip():
            return {}
        return response.json()

    # Convenience wrappers ----------------------------------------------------
    async def get(self, path: str, *, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return await self.request("GET", path, params=params)

    async def post(self, path: str, *, json: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return await self.request("POST", path, json=json)

    async def put(self, path: str, *, json: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return await self.request("PUT", path, json=json)

    async def delete(self, path: str) -> Dict[str, Any]:
        return await self.request("DELETE", path)

    async def get_all_pages(
        self,
        path: str,
        resource_key: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        max_pages: int = 20,
    ) -> List[Dict[str, Any]]:
        """Fetch all cursor-paginated records across `Link` next headers."""
        all_items: List[Dict[str, Any]] = []
        current_params = dict(params or {"limit": 250})

        for _ in range(max_pages):
            res = await self.get(path, params=current_params)
            batch = res.get(resource_key, [])
            if isinstance(batch, list):
                all_items.extend(batch)

            link_header = self._last_headers.get("link") or self._last_headers.get("Link") or ""
            match = _NEXT_LINK_RE.search(link_header)
            if not match:
                break
            parsed = urlparse(match.group(1))
            page_info = parse_qs(parsed.query).get("page_info", [None])[0]
            if not page_info:
                break
            limit_val = current_params.get("limit", 250)
            current_params = {"limit": limit_val, "page_info": page_info}

        return all_items

    # Inventory Locations & Levels -------------------------------------------
    async def get_primary_location_id(self) -> Optional[int]:
        """Resolve and cache the active/primary Shopify inventory location ID."""
        if self._primary_location_id is not None:
            return self._primary_location_id

        res = await self.get("/locations.json")
        locations = res.get("locations") or []
        active = [loc for loc in locations if loc.get("active", True)]
        chosen = active[0] if active else (locations[0] if locations else None)
        if chosen and chosen.get("id") is not None:
            self._primary_location_id = int(chosen["id"])
        return self._primary_location_id

    async def set_inventory_level(
        self,
        inventory_item_id: int,
        available: int,
        location_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Set available inventory level on Shopify for an inventory item."""
        loc_id = location_id or await self.get_primary_location_id()
        if loc_id is None:
            raise RuntimeError("No Shopify fulfillment location found to update inventory.")
        return await self.post(
            "/inventory_levels/set.json",
            json={
                "location_id": int(loc_id),
                "inventory_item_id": int(inventory_item_id),
                "available": max(0, int(available)),
            },
        )

    # Orders, Draft Orders & Webhooks ----------------------------------------
    async def get_orders(
        self,
        *,
        status: str = "any",
        limit: int = 50,
        updated_at_min: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Retrieve Shopify orders."""
        params: Dict[str, Any] = {"status": status, "limit": limit}
        if updated_at_min:
            params["updated_at_min"] = updated_at_min
        res = await self.get("/orders.json", params=params)
        return res.get("orders", [])

    async def get_draft_orders(self, *, status: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
        """Retrieve Shopify draft orders."""
        params: Dict[str, Any] = {"limit": limit}
        if status:
            params["status"] = status
        res = await self.get("/draft_orders.json", params=params)
        return res.get("draft_orders", [])

    async def list_webhooks(self) -> List[Dict[str, Any]]:
        res = await self.get("/webhooks.json")
        return res.get("webhooks", [])

    async def create_webhook(self, topic: str, address: str) -> Dict[str, Any]:
        res = await self.post(
            "/webhooks.json",
            json={"webhook": {"topic": topic, "address": address, "format": "json"}},
        )
        return res.get("webhook", {})

    async def delete_webhook(self, webhook_id: int) -> Dict[str, Any]:
        return await self.delete(f"/webhooks/{webhook_id}.json")

    async def fetch_sample_products(self, limit: int = 10) -> Dict[str, Any]:
        """Retrieve a limited set of products for connectivity tests."""
        return await self.get("/products.json", params={"limit": limit})

    async def close(self) -> None:
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
            self._client = None


async def check_shopify_connectivity(limit: int = 10) -> Dict[str, Any]:
    client = ShopifyClient()
    try:
        return await client.fetch_sample_products(limit=limit)
    finally:
        await client.close()
