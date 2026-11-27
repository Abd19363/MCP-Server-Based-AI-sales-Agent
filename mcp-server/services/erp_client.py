"""HTTP Client for communicating with the existing ERP REST API."""

from typing import Any, Dict, List, Optional, Union
import httpx

from config import settings


class ERPClientError(Exception):
    """Base exception for ERP client errors."""
    pass


class ERPConnectionError(ERPClientError):
    """Raised when the ERP backend is unreachable or connection fails."""
    pass


class ERPNotFoundError(ERPClientError):
    """Raised when a requested ERP resource (product, invoice, supplier) is not found."""
    pass


class ERPAPIError(ERPClientError):
    """Raised when the ERP backend returns an unexpected HTTP error."""
    def __init__(self, status_code: int, detail: str):
        self.status_code = status_code
        self.detail = detail
        super().__init__(f"ERP API Error {status_code}: {detail}")


class ERPClient:
    """Asynchronous HTTP client for the existing Inventory-Invoicing ERP REST API."""

    def __init__(self, base_url: Optional[str] = None):
        self.base_url = (base_url or settings.erp_base_url).rstrip("/")
        self._client: Optional[httpx.AsyncClient] = None

    async def get_client(self) -> httpx.AsyncClient:
        """Get or initialize the underlying httpx.AsyncClient session."""
        if self._client is None or self._client.is_closed:
            headers = {
                "Accept": "application/json",
            }
            if settings.erp_api_key:
                headers["Authorization"] = f"Bearer {settings.erp_api_key}"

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
    ) -> Union[Dict[str, Any], List[Any]]:
        """Send an asynchronous HTTP request to the ERP backend."""
        client = await self.get_client()
        try:
            response = await client.request(
                method, endpoint, params=params, json=json, data=data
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
                    payload = exc.response.json()
                    detail = payload.get("detail", detail)
                except Exception:
                    pass
                raise ERPNotFoundError(f"Endpoint '{endpoint}': {detail}") from exc

            detail = exc.response.text
            try:
                payload = exc.response.json()
                detail = payload.get("detail", detail)
            except Exception:
                pass
            raise ERPAPIError(exc.response.status_code, str(detail)) from exc
        except Exception as exc:
            raise ERPClientError(f"Unexpected error communicating with ERP: {str(exc)}") from exc

    async def get(
        self, endpoint: str, params: Optional[Dict[str, Any]] = None
    ) -> Union[Dict[str, Any], List[Any]]:
        """Send an asynchronous GET request to the ERP backend."""
        return await self._request("GET", endpoint, params=params)

    async def post(
        self,
        endpoint: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        json: Optional[Dict[str, Any]] = None,
        data: Optional[Dict[str, Any]] = None,
    ) -> Union[Dict[str, Any], List[Any]]:
        """Send an asynchronous POST request to the ERP backend."""
        return await self._request("POST", endpoint, params=params, json=json, data=data)

    async def put(
        self,
        endpoint: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        json: Optional[Dict[str, Any]] = None,
        data: Optional[Dict[str, Any]] = None,
    ) -> Union[Dict[str, Any], List[Any]]:
        """Send an asynchronous PUT request to the ERP backend."""
        return await self._request("PUT", endpoint, params=params, json=json, data=data)

    # --------------------------------------------------------------------------
    # Products & Inventory
    # --------------------------------------------------------------------------

    async def get_products(self) -> List[Dict[str, Any]]:
        """Retrieve all products from the ERP backend."""
        data = await self.get("/products")
        if isinstance(data, list):
            return data
        return []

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

        res = await self.post("/products", data=form_data)
        return res if isinstance(res, dict) else {}

    async def update_product(
        self,
        product_id: int,
        *,
        name: Optional[str] = None,
        quantity: Optional[int] = None,
        retail_price: Optional[float] = None,
        sale_price: Optional[float] = None,
        category: Optional[str] = None,
        description: Optional[str] = None,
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
        if category is not None:
            form_data["category"] = category[:100]
        if description is not None:
            form_data["description"] = description[:500]

        res = await self.put(f"/products/{product_id}", data=form_data)
        return res if isinstance(res, dict) else {}

    # --------------------------------------------------------------------------
    # Invoices & Billing
    # --------------------------------------------------------------------------

    async def get_invoices(self) -> List[Dict[str, Any]]:
        """Retrieve all invoices from the ERP backend."""
        data = await self.get("/invoices")
        if isinstance(data, list):
            return data
        return []

    async def get_invoice(self, invoice_id: int) -> Dict[str, Any]:
        """Retrieve a specific invoice by ID."""
        data = await self.get(f"/invoices/{invoice_id}")
        if isinstance(data, dict):
            return data
        raise ERPNotFoundError(f"Invoice #{invoice_id} not found")

    def get_invoice_pdf_url(self, invoice_id: int) -> str:
        """Construct the direct URL to stream/download an invoice PDF."""
        return f"{self.base_url}/invoices/{invoice_id}/pdf"

    # --------------------------------------------------------------------------
    # Suppliers
    # --------------------------------------------------------------------------

    async def get_suppliers(self) -> List[Dict[str, Any]]:
        """Retrieve all registered suppliers from the ERP backend."""
        data = await self.get("/suppliers")
        if isinstance(data, list):
            return data
        return []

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
        """Retrieve normalized warehouse stock keyed by SKU.

        Tries `GET /inventory` first; if the connected ERP backend does not
        expose `/inventory` (404), falls back to `GET /products` and normalizes
        each record.
        """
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
                    }
                return normalized
        except ERPNotFoundError:
            pass

        products = await self.get_products()
        normalized = {}
        for p in products:
            pid = p.get("id")
            sku = str(p.get("sku") or f"ERP-{pid}")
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
            }
        return normalized

    async def get_customer_profile(
        self, customer_query: Optional[str] = None
    ) -> Dict[str, Any]:
        """Retrieve preconfigured customer profile for conversational checkout.

        Tries `GET /customer/profile` first; if unavailable (404), builds a
        profile from recent ERP invoices (if any) merged with configured
        default shipping coordinates.
        """
        try:
            data = await self.get("/customer/profile")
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

    async def reserve_stock(
        self, sku_or_id: Union[str, int], qty: int = 1
    ) -> Dict[str, Any]:
        """Lock/deduct warehouse stock for an SKU or product ID.

        Tries `POST /inventory/{sku}/reserve` first; if unavailable (404),
        deducts `quantity` via `PUT /products/{product_id}` on the ERP backend.
        """
        if qty <= 0:
            raise ERPAPIError(400, "Reservation quantity must be positive.")

        try:
            res = await self.post(
                f"/inventory/{sku_or_id}/reserve", params={"qty": qty}
            )
            if isinstance(res, dict):
                return res
        except ERPNotFoundError:
            pass

        # Fallback to /products/{product_id}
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
        if isinstance(data, dict):
            return data
        return {"status": "ok"}

    async def close(self) -> None:
        """Close the underlying HTTP client session."""
        if self._client and not self._client.is_closed:
            await self._client.aclose()


# Shared singleton instance
erp_client = ERPClient()
