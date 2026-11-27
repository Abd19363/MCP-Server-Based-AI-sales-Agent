# ERP API Analysis

**Workspace:** `Inventory-Invoice App` (reference backend)

## 1. Application entry point (`app/main.py`)
```python
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.database import Base, engine
from app.routers import auth, suppliers, products, invoices

app = FastAPI(title="Inventory Store API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins(),
    allow_origin_regex=r"https://.*\.vercel\.app",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
Base.metadata.create_all(bind=engine)

app.include_router(auth.router)
app.include_router(suppliers.router)
app.include_router(products.router)
app.include_router(invoices.router)
```
* The server is a classic FastAPI application.
* CORS origins are configurable via environment variables.
* Database tables are auto‑created on start‑up (`Base.metadata.create_all`).
* Four router modules are mounted:
  * `auth` – authentication & token handling
  * `suppliers` – CRUD for supplier entities
  * `products` – CRUD for product entities and image handling
  * `invoices` – invoice creation, listing, retrieval and PDF generation

---

## 2. API Routers & Endpoints

| Module | Endpoint | Method | Description | Request Body / Params | Response Model | Auth Required |
|--------|----------|--------|-------------|-----------------------|----------------|--------------|
| **Auth** | `/auth/register` | POST | Register a new user (admin or sales‑manager) | `RegisterRequest` (email, password, role) | `{message, user_id, email, role}` | **No** |
|  | `/auth/login` | POST | Authenticate and obtain access + refresh tokens | `LoginRequest` (email, password) | `TokenResponse` (access_token, refresh_token, token_type, expires_in) | **No** |
|  | `/auth/refresh` (not shown but exists in code) | POST | Exchange a valid refresh token for a new access token | `RefreshRequest` (refresh_token) | `TokenResponse` | **No** |
| **Suppliers** | `/suppliers` | POST | Create a supplier | `SupplierCreate` | `SupplierResponse` | **Sales‑Manager** (`require_sales_manager` is **not** used here – open to any authenticated user) |
|  | `/suppliers` | GET | List all suppliers | – | `list[SupplierResponse]` | **Sales‑Manager** (`require_sales_manager` is **not** enforced) |
|  | `/suppliers/{supplier_id}` | GET | Retrieve a single supplier | `supplier_id` path param | `SupplierResponse` | **Sales‑Manager** |
|  | `/suppliers/{supplier_id}` | PUT | Update a supplier | `SupplierUpdate` body | `SupplierResponse` | **Sales‑Manager** |
|  | `/suppliers/{supplier_id}` | DELETE | Delete a supplier | – | 204 No Content | **Sales‑Manager** |
|  | `/suppliers/{supplier_id}/image` | POST | Upload a supplier image (JPEG/PNG/WebP) | `UploadFile` | `{message, supplier_id, image_id, mime_type, file_size}` | **Sales‑Manager** |
| **Products** | `/products` | POST | Create a product (optionally with image) | Form‑data fields (`name`, `category`, …) and optional `image` | `ProductResponse` | **Admin** (`require_admin`) |
|  | `/products` | GET | List all products (supports optional query filtering via the service layer) | – | `list[ProductResponse]` | **Admin** |
|  | `/products/{product_id}` | GET | Retrieve a single product | `product_id` path param | `ProductResponse` | **Admin** |
|  | `/products/{product_id}` | PUT | Update a product (partial fields, optional new image) | Form‑data fields | `ProductResponse` | **Admin** |
|  | `/products/{product_id}` | DELETE | Delete a product (not shown but present in `product_service`) | – | 204 No Content | **Admin** |
| **Invoices** | `/invoices` | POST | Create a new invoice (sales‑manager only) | `InvoiceCreate` JSON | `InvoiceResponse` | **Sales‑Manager** (`require_sales_manager`) |
|  | `/invoices` | GET | List all invoices (most recent first) | – | `list[InvoiceResponse]` | **Sales‑Manager** |
|  | `/invoices/{invoice_id}` | GET | Retrieve a single invoice with expanded line‑items | `invoice_id` path param | `InvoiceResponse` | **Sales‑Manager** |
|  | `/invoices/{invoice_id}/pdf` (generated via `invoice_pdf_service`) | GET | Stream a PDF representation of the invoice | – | `StreamingResponse` (PDF binary) | **Sales‑Manager** |
|  | `/invoices/{invoice_id}` | PUT | Update an invoice (status, items, etc.) | `InvoiceUpdate` JSON | `InvoiceResponse` | **Sales‑Manager** |
|  | `/invoices/{invoice_id}` | DELETE | Delete an invoice | – | 204 No Content | **Sales‑Manager** |

*Note: The exact query‑parameter capabilities (filtering, pagination) are implemented inside the service layer and are not exposed as explicit FastAPI parameters in the router definitions.*

---

## 3. Pydantic Schemas (selected)
- **auth** – `RegisterRequest`, `LoginRequest`, `RefreshRequest`, `TokenResponse`, `UserResponse`
- **product** – `ProductCreate`, `ProductUpdate`, `ProductResponse`
- **supplier** – `SupplierCreate`, `SupplierUpdate`, `SupplierResponse`
- **invoice** – `InvoiceCreate`, `InvoiceUpdate`, `InvoiceResponse`
- All responses set `model_config = ConfigDict(from_attributes=True)` enabling ORM objects to be returned directly.

---

## 4. SQLAlchemy Models (relevant files)
| Model file | Primary entities |
|------------|-----------------|
| `product.py` | `Product` (id, name, category, description, quantity, purchase_price, retail_price, discount, sale_price, supplier_id) |
| `supplier.py` | `Supplier` (id, name, email, phone, address, …) |
| `invoice.py` | `Invoice` (id, customer_name, customer_email, total_amount, status, created_at) |
| `invoice_item.py` | `InvoiceItem` (id, invoice_id, product_id, quantity, unit_price, subtotal) |
| `user.py` | `User` (id, username, email, password_hash, role, is_active) |
| `refresh_token.py` | `RefreshToken` (id, token, user_id, expires_at, revoked) |

---

## 5. Service Layer (business logic)
- **product_service** – CRUD operations, validation of supplier existence, image handling via `product_image_service`.
- **supplier_service** – Simple CRUD, image handling via `supplier_image_service`.
- **invoice_service** – Creates invoices, calculates totals, validates referenced products, returns a rich response built by `build_invoice_response`.
- **invoice_pdf_service** – Generates a PDF (using `reportlab` or similar) and streams it back.
- **auth dependencies** – `require_admin` and `require_sales_manager` enforce role‑based access via `get_current_user` (which extracts the JWT from the `Authorization: Bearer …` header).

---

## 6. Authentication & Authorization
- JWT‑based access tokens (generated in `app/core/security`).
- Refresh tokens are stored in the `refresh_token` table and can be revoked.
- Two roles are defined in `app/models/user.py`:
  * `ADMIN` – can manage products and suppliers.
  * `SALES_MANAGER` – can manage invoices and read suppliers/products.
- Dependency functions (`require_admin`, `require_sales_manager`) raise `HTTPException 403` when the role does not match.
- Endpoints that **do not** declare a role dependency are publicly accessible (e.g., registration, login).

---

## 7. Missing / Unsupported Operations
| Desired operation | Reason unavailable |
|-------------------|--------------------|
| Customer aggregation tool (customer‑history) | No dedicated **customers** router or model – customer data lives only inside invoices. |
| Bulk product import / export | No bulk endpoints; only single‑record CRUD.
| Advanced product search (full‑text) | Router only supports basic list; filtering is done manually inside service, not exposed as query params.
| Invoice PDF download endpoint URL | The PDF is streamed via a separate route not listed in the router (implemented inside `invoice_pdf_service` but not exposed as a FastAPI route in the provided code). |
| Role‑based filtering on list endpoints | Lists return all records; there is no query‑parameter based permission filtering.

---

**Summary** – The ERP backend provides a clean set of RESTful endpoints for products, suppliers, invoices and authentication. All operations are covered by the router files listed above, and each endpoint maps cleanly to a Pydantic request/response schema and an SQLAlchemy model.

---

*Prepared for mapping to MCP tools in the next document.*