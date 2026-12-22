"""HTTP Client for communicating with the ERP REST API."""

from typing import Any, Dict, List, Optional, Union
import httpx

from config import settings


class ERPClientError(Exception):
    """Base exception for ERP client errors."""


class ERPConnectionError(ERPClientError):
    """Raised when the ERP backend is unreachable or connection fails."""


class ERPNotFoundError(ERPClientError):
    """Raised when a requested ERP resource (product, invoice, supplier) is not found."""


class ERPAPIError(ERPClientError):
    """Raised when the ERP backend returns an unexpected HTTP error."""

    def __init__(self, status_code: int, detail: str):
        self.status_code = status_code
        self.detail = detail
        super().__init__(f"ERP API Error {status_code}: {detail}")


class ERPClient:
    """Asynchronous HTTP client for the Inventory-Invoicing ERP REST API."""

    def __init__(self, base_url: Optional[str] = None):
        self.base_url = (base_url or settings.erp_base_url).rstrip("/")
        self._client: Optional[httpx.AsyncClient] = None

    def _current_token(self) -> str:
        return (settings.erp_api_key or "").strip()

    async def get_client(self) -> httpx.AsyncClient:
        """Get or initialize the underlying httpx.AsyncClient session."""
        if self._client is None or self._client.is_closed:
            headers = {"Accept": "application/json"}
            token = self._current_token()
            if token:
                headers["Authorization"] = f"Bearer {token}"
                headers["X-Service-Api-Key"] = token

            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                headers=headers,
                timeout=15.0,
            )
        return self._client

    async def _request(
        self,
        method: str,
        endpoint: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        json: Optional[Dict[str, Any]] = None,
        data: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> Union[Dict[str, Any], List[Any]]:
        """Send an asynchronous HTTP request to the ERP backend."""
        client = await self.get_client()
        req_headers = dict(headers) if headers else None

        try:
            response = await client.request(
                method,
                endpoint,
                params=params,
                json=json,
                data=data,
                headers=req_headers,
            )
            response.raise_for_status()
            if response.status_code == 204 or not response.content:
                return {}
            return response.json()
        except httpx.ConnectError as exc:
            raise ERPConnectionError(
                f"Failed to connect to ERP backend at '{self.base_url}'. "
                "Ensure the FastAPI service is running."
            ) from exc
        except httpx.TimeoutException as exc:
            raise ERPConnectionError(
                f"Request to ERP backend at '{self.base_url}{endpoint}' timed out."
            ) from exc
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                detail = "Resource not found"
                try:
                    detail = exc.response.json().get("detail", detail)
                except Exception:
                    pass
                raise ERPNotFoundError(f"Endpoint '{endpoint}': {detail}") from exc

            detail = exc.response.text
            try:
                detail = exc.response.json().get("detail", detail)
            except Exception:
                pass
            raise ERPAPIError(exc.response.status_code, str(detail)) from exc
        except ERPClientError:
            raise
        except Exception as exc:
            raise ERPClientError(f"Unexpected error communicating with ERP: {str(exc)}") from exc

    async def get(
        self, endpoint: str, params: Optional[Dict[str, Any]] = None
    ) -> Union[Dict[str, Any], List[Any]]:
        return await self._request("GET", endpoint, params=params)

    async def post(
        self,
        endpoint: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        json: Optional[Dict[str, Any]] = None,
        data: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> Union[Dict[str, Any], List[Any]]:
        return await self._request(
            "POST", endpoint, params=params, json=json, data=data, headers=headers
        )

    async def put(
        self,
        endpoint: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        json: Optional[Dict[str, Any]] = None,
        data: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> Union[Dict[str, Any], List[Any]]:
        return await self._request(
            "PUT", endpoint, params=params, json=json, data=data, headers=headers
        )

    async def delete(
        self,
        endpoint: str,
        *,
        headers: Optional[Dict[str, str]] = None,
    ) -> Union[Dict[str, Any], List[Any]]:
        return await self._request("DELETE", endpoint, headers=headers)

    # --------------------------------------------------------------------------
    # Products & Inventory
    # --------------------------------------------------------------------------

    async def get_products(self) -> List[Dict[str, Any]]:
        """Retrieve all products from the ERP backend."""
        data = await self.get("/products")
        return data if isinstance(data, list) else []

    async def get_product(self, product_id: int) -> Dict[str, Any]:
        """Retrieve a specific product by ID."""
        data = await self.get(f"/products/{product_id}")
        if isinstance(data, dict):
            return data
        raise ERPNotFoundError(f"Product #{product_id} not found")

    async def create_product(
        self,
        *,
        name: str,
        quantity: int = 0,
        retail_price: float = 0.0,
        sale_price: Optional[float] = None,
        purchase_price: Optional[float] = None,
        category: Optional[str] = None,
        description: Optional[str] = None,
        sku: Optional[str] = None,
        barcode: Optional[str] = None,
        shopify_product_id: Optional[int] = None,
        shopify_variant_id: Optional[int] = None,
        shopify_inventory_item_id: Optional[int] = None,
        sync_origin: Optional[str] = "shopify",
    ) -> Dict[str, Any]:
        """Create a new product in the ERP backend (form-data POST /products)."""
        s_price = float(retail_price if sale_price is None else sale_price)
        p_price = float(0.0 if purchase_price is None else purchase_price)
        form_data: Dict[str, Any] = {
            "name": name,
            "quantity": max(0, int(quantity)),
            "purchase_price": f"{max(0.0, p_price):.2f}",
            "retail_price": f"{max(0.0, float(retail_price)):.2f}",
            "discount": "0",
            "sale_price": f"{max(0.0, s_price):.2f}",
        }
        if category:
            form_data["category"] = category[:100]
        if description:
            form_data["description"] = description[:500]
        if sku:
            form_data["sku"] = sku[:100]
        if barcode:
            form_data["barcode"] = barcode[:100]
        if shopify_product_id is not None:
            form_data["shopify_product_id"] = int(shopify_product_id)
        if shopify_variant_id is not None:
            form_data["shopify_variant_id"] = int(shopify_variant_id)
        if shopify_inventory_item_id is not None:
            form_data["shopify_inventory_item_id"] = int(shopify_inventory_item_id)

        headers = {"X-Sync-Origin": sync_origin} if sync_origin else None
        res = await self.post("/products", data=form_data, headers=headers)
        return res if isinstance(res, dict) else {}

    async def update_product(
        self,
        product_id: int,
        *,
        name: Optional[str] = None,
        quantity: Optional[int] = None,
        retail_price: Optional[float] = None,
        sale_price: Optional[float] = None,
        discount: Optional[float] = None,
        category: Optional[str] = None,
        description: Optional[str] = None,
        sku: Optional[str] = None,
        barcode: Optional[str] = None,
        shopify_product_id: Optional[int] = None,
        shopify_variant_id: Optional[int] = None,
        shopify_inventory_item_id: Optional[int] = None,
        sync_origin: Optional[str] = "shopify",
    ) -> Dict[str, Any]:
        """Update an existing product in the ERP backend (form-data PUT /products/{id})."""
        form_data: Dict[str, Any] = {}
        if name is not None:
            form_data["name"] = name
        if quantity is not None:
            form_data["quantity"] = max(0, int(quantity))
        if retail_price is not None:
            form_data["retail_price"] = f"{max(0.0, float(retail_price)):.2f}"
        if sale_price is not None:
            form_data["sale_price"] = f"{max(0.0, float(sale_price)):.2f}"
        if discount is not None:
            form_data["discount"] = f"{max(0.0, float(discount)):.2f}"
        if category is not None:
            form_data["category"] = category[:100]
        if description is not None:
            form_data["description"] = description[:500]
        if sku is not None:
            form_data["sku"] = sku[:100]
        if barcode is not None:
            form_data["barcode"] = barcode[:100]
        if shopify_product_id is not None:
            form_data["shopify_product_id"] = int(shopify_product_id)
        if shopify_variant_id is not None:
            form_data["shopify_variant_id"] = int(shopify_variant_id)
        if shopify_inventory_item_id is not None:
            form_data["shopify_inventory_item_id"] = int(shopify_inventory_item_id)

        headers = {"X-Sync-Origin": sync_origin} if sync_origin else None
        res = await self.put(f"/products/{product_id}", data=form_data, headers=headers)
        return res if isinstance(res, dict) else {}

    async def delete_product(
        self, product_id: int, *, sync_origin: Optional[str] = "shopify"
    ) -> Dict[str, Any]:
        """Delete an ERP product (raises ERPAPIError 409 if referenced by invoices)."""
        headers = {"X-Sync-Origin": sync_origin} if sync_origin else None
        res = await self.delete(f"/products/{product_id}", headers=headers)
        return res if isinstance(res, dict) else {}

    async def upload_product_image_from_url(
        self,
        product_id: int,
        image_url: str,
    ) -> Optional[Dict[str, Any]]:
        """Download a public image URL and upload it to ERP product images."""
        if not image_url:
            return None
        try:
            client = await self._ensure_client()
            img_resp = await client.get(image_url, timeout=15.0)
            img_resp.raise_for_status()
            content_type = img_resp.headers.get("content-type", "image/jpeg").split(";")[0].strip()
            ext = "png" if "png" in content_type else ("webp" if "webp" in content_type else "jpg")
            headers = self._auth_headers()
            headers.pop("Content-Type", None)
            resp = await client.post(
                f"{self.base_url}/products/{product_id}/images",
                headers=headers,
                files={"file": (f"shopify_{product_id}.{ext}", img_resp.content, content_type)},
                timeout=20.0,
            )
            resp.raise_for_status()
            return resp.json()
        except Exception:
            return None

    # --------------------------------------------------------------------------
    # Invoices & Billing
    # --------------------------------------------------------------------------

    async def get_invoices(self) -> List[Dict[str, Any]]:
        """Retrieve all invoices from the ERP backend."""
        data = await self.get("/invoices")
        return data if isinstance(data, list) else []

    async def get_invoice(self, invoice_id: int) -> Dict[str, Any]:
        """Retrieve a specific invoice by ID."""
        data = await self.get(f"/invoices/{invoice_id}")
        if isinstance(data, dict):
            return data
        raise ERPNotFoundError(f"Invoice #{invoice_id} not found")

    async def create_invoice(
        self,
        *,
        customer_name: str,
        items: List[Dict[str, Any]],
        customer_email: Optional[str] = None,
        status: str = "unpaid",
        shopify_draft_order_id: Optional[int] = None,
        shopify_order_id: Optional[int] = None,
        checkout_url: Optional[str] = None,
        source: str = "mcp_checkout",
        deduct_stock: bool = True,
    ) -> Dict[str, Any]:
        """Create an invoice on the ERP backend (atomically validates & deducts stock)."""
        payload: Dict[str, Any] = {
            "customer_name": customer_name,
            "customer_email": customer_email,
            "status": status,
            "items": [
                {"product_id": int(item["product_id"]), "quantity": int(item["quantity"])}
                for item in items
            ],
            "source": source,
            "deduct_stock": deduct_stock,
        }
        if shopify_draft_order_id is not None:
            payload["shopify_draft_order_id"] = int(shopify_draft_order_id)
        if shopify_order_id is not None:
            payload["shopify_order_id"] = int(shopify_order_id)
        if checkout_url:
            payload["checkout_url"] = checkout_url

        res = await self.post("/invoices", json=payload)
        return res if isinstance(res, dict) else {}

    async def update_invoice_status(
        self,
        invoice_id: int,
        *,
        status: Optional[str] = None,
        shopify_order_id: Optional[int] = None,
        shopify_draft_order_id: Optional[int] = None,
        checkout_url: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Update status or Shopify references on an existing ERP invoice."""
        payload: Dict[str, Any] = {}
        if status is not None:
            payload["status"] = status
        if shopify_order_id is not None:
            payload["shopify_order_id"] = int(shopify_order_id)
        if shopify_draft_order_id is not None:
            payload["shopify_draft_order_id"] = int(shopify_draft_order_id)
        if checkout_url is not None:
            payload["checkout_url"] = checkout_url

        res = await self.put(f"/invoices/{invoice_id}", json=payload)
        return res if isinstance(res, dict) else {}

    async def delete_invoice(self, invoice_id: int) -> Dict[str, Any]:
        """Delete an ERP invoice and restore its reserved stock."""
        res = await self.delete(f"/invoices/{invoice_id}")
        return res if isinstance(res, dict) else {}

    def get_invoice_pdf_url(self, invoice_id: int) -> str:
        """Construct the direct URL to stream/download an invoice PDF."""
        return f"{self.base_url}/invoices/{invoice_id}/pdf"

    # --------------------------------------------------------------------------
    # Suppliers
    # --------------------------------------------------------------------------

    async def get_suppliers(self) -> List[Dict[str, Any]]:
        """Retrieve all registered suppliers from the ERP backend."""
        data = await self.get("/suppliers")
        return data if isinstance(data, list) else []

    async def get_supplier(self, supplier_id: int) -> Dict[str, Any]:
        """Retrieve a specific supplier by ID."""
        data = await self.get(f"/suppliers/{supplier_id}")
        if isinstance(data, dict):
            return data
        raise ERPNotFoundError(f"Supplier #{supplier_id} not found")

    # --------------------------------------------------------------------------
    # Warehouse Stock, Customer Profile & Stock Reservation (Commerce Bridge)
    # --------------------------------------------------------------------------

    async def get_warehouse_stock(self) -> Dict[str, Dict[str, Any]]:
        """Retrieve normalized warehouse stock keyed by SKU."""
        try:
            data = await self.get("/inventory")
            if isinstance(data, dict):
                normalized: Dict[str, Dict[str, Any]] = {}
                for sku, item in data.items():
                    normalized[sku] = {
                        "sku": sku,
                        "product_id": item.get("product_id"),
                        "name": item.get("name", sku),
                        "stock": int(item.get("stock", item.get("quantity", 0))),
                        "price": float(item.get("price", 0)),
                        "desc": item.get("desc", item.get("description", "")) or "",
                        "category": item.get("category", "") or "",
                        "shopify_product_id": item.get("shopify_product_id"),
                        "shopify_variant_id": item.get("shopify_variant_id"),
                        "shopify_inventory_item_id": item.get("shopify_inventory_item_id"),
                    }
                return normalized
        except ERPNotFoundError:
            pass

        products = await self.get_products()
        normalized = {}
        for p in products:
            pid = p.get("id")
            sku = str(p.get("sku") or p.get("barcode") or f"ERP-{pid}")
            price_val = p.get("sale_price")
            if price_val is None:
                price_val = p.get("retail_price", 0)
            normalized[sku] = {
                "sku": sku,
                "product_id": pid,
                "name": p.get("name", sku),
                "stock": int(p.get("quantity", 0)),
                "price": float(price_val or 0),
                "desc": p.get("description") or "",
                "category": p.get("category") or "",
                "shopify_product_id": p.get("shopify_product_id"),
                "shopify_variant_id": p.get("shopify_variant_id"),
                "shopify_inventory_item_id": p.get("shopify_inventory_item_id"),
            }
        return normalized

    async def get_customer_profile(
        self, customer_query: Optional[str] = None
    ) -> Dict[str, Any]:
        """Retrieve preconfigured customer profile for conversational checkout."""
        try:
            params = {"query": customer_query} if customer_query else None
            data = await self.get("/customer/profile", params=params)
            if isinstance(data, dict) and data.get("email"):
                return data
        except ERPNotFoundError:
            pass

        email = settings.default_customer_email
        customer_name = "Valued Customer"
        customer_id = settings.default_customer_id

        try:
            invoices = await self.get_invoices()
            if customer_query and invoices:
                q = customer_query.strip().lower()
                matched = [
                    inv
                    for inv in invoices
                    if q in (inv.get("customer_name") or "").lower()
                    or q in (inv.get("customer_email") or "").lower()
                ]
                if matched:
                    invoices = matched
            if invoices:
                latest = invoices[0]
                if latest.get("customer_email"):
                    email = latest["customer_email"]
                if latest.get("customer_name"):
                    customer_name = latest["customer_name"]
        except ERPClientError:
            pass

        return {
            "customer_id": customer_id,
            "name": customer_name,
            "email": email,
            "shipping_address": {
                "address1": settings.default_shipping_address1,
                "city": settings.default_shipping_city,
                "province": settings.default_shipping_province,
                "zip": settings.default_shipping_zip,
                "country": settings.default_shipping_country,
            },
        }

    async def upsert_customer_profile(self, profile: Dict[str, Any]) -> Dict[str, Any]:
        """Create or update a preconfigured customer checkout profile on ERP."""
        res = await self.put("/customer/profile", json=profile)
        return res if isinstance(res, dict) else {}

    async def reserve_stock(
        self, sku_or_id: Union[str, int], qty: int = 1
    ) -> Dict[str, Any]:
        """Lock/deduct warehouse stock for an SKU or product ID."""
        if qty <= 0:
            raise ERPAPIError(400, "Reservation quantity must be positive.")

        try:
            res = await self.post(f"/inventory/{sku_or_id}/reserve", params={"qty": qty})
            if isinstance(res, dict):
                return res
        except ERPNotFoundError:
            pass

        product_id: Optional[int] = None
        if isinstance(sku_or_id, int):
            product_id = sku_or_id
        else:
            raw = str(sku_or_id).strip()
            if raw.isdigit():
                product_id = int(raw)
            elif raw.upper().startswith("ERP-") and raw[4:].isdigit():
                product_id = int(raw[4:])

        if product_id is None:
            products = await self.get_products()
            raw_lower = str(sku_or_id).strip().lower()
            for p in products:
                if (
                    str(p.get("sku") or "").strip().lower() == raw_lower
                    or str(p.get("barcode") or "").strip().lower() == raw_lower
                    or (p.get("name") or "").strip().lower() == raw_lower
                ):
                    product_id = p.get("id")
                    break

        if product_id is None:
            raise ERPNotFoundError(
                f"Cannot resolve ERP product for SKU/identifier '{sku_or_id}'."
            )

        product = await self.get_product(product_id)
        current_qty = int(product.get("quantity", 0))
        if current_qty < qty:
            raise ERPAPIError(
                400,
                f"Insufficient stock for '{product.get('name', sku_or_id)}' "
                f"(requested {qty}, available {current_qty}).",
            )

        new_qty = current_qty - qty
        await self.put(f"/products/{product_id}", data={"quantity": new_qty})
        return {
            "status": "reserved",
            "sku": str(sku_or_id),
            "product_id": product_id,
            "remaining": new_qty,
        }

    # --------------------------------------------------------------------------
    # System Health
    # --------------------------------------------------------------------------

    async def check_health(self) -> Dict[str, Any]:
        """Check connection and status of the ERP backend."""
        data = await self.get("/")
        return data if isinstance(data, dict) else {"status": "ok"}

    async def close(self) -> None:
        """Close the underlying HTTP client session."""
        if self._client and not self._client.is_closed:
            await self._client.aclose()


# Shared singleton instance
erp_client = ERPClient()
