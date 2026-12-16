# Agentic Commerce ERP & MCP Platform

An AI-powered **Enterprise Resource Planning (ERP)**, **Inventory & Invoicing**, and **Agentic Commerce** monorepo that connects a Next.js merchant dashboard, a FastAPI ERP backend, a Neon PostgreSQL database, a FastMCP server, Google Gemini AI, and a live Shopify store.

---

## 1. Project Overview

### Introduction
Traditional ERP systems manage internal inventory, suppliers, and invoicing in isolation from online storefronts and conversational AI agents. As a result, merchants often face manual data entry, delayed stock updates, and fragmented reporting when selling across both in-house billing workflows and online channels like Shopify. This project solves that problem by uniting a full-featured Inventory and Invoicing ERP system with a **Model Context Protocol (MCP)** server and **Shopify Admin** synchronization—allowing both human merchants and AI assistants to inspect live inventory, synchronize product catalogs, process orders, and generate invoices from a single source of truth.

### Objectives
- **Unified Commerce Operations:** Maintain consistent product catalogs, stock levels, pricing, and invoice records across the internal ERP and the connected Shopify store.
- **Agentic Tool Exposure:** Expose core ERP and Shopify capabilities as standardized **MCP tools** so AI agents and MCP clients can safely query and act on live business data.
- **Conversational Business Intelligence:** Allow merchants to ask natural-language questions about stock, pricing, invoices, suppliers, customers, and sales performance while keeping latency and API costs low through semantic caching.
- **Real-Time & Resilient Synchronization:** Combine instant HMAC-verified Shopify webhooks with toggleable background polling so updates remain reliable both locally and in production.

### Key Features
- **Inventory & Catalog Management:** Complete product lifecycle management with `sku`, `barcode`, pricing tiers (`purchase_price`, `retail_price`, `discount`, `sale_price`), multi-image upload, soft-archiving (`is_archived`) to preserve historical invoice integrity, and persistent ERP ↔ Shopify ID mappings (`shopify_product_id`, `shopify_variant_id`, `shopify_inventory_item_id`).
- **Invoicing & Billing:** Transactional invoice creation with automatic stock validation and deduction, automatic stock restoration upon cancellation, PDF invoice export, and Shopify Draft Order / Order tracking.
- **Bidirectional Shopify Integration:** Real-time webhook processing (`products/*`, `inventory_levels/update`, `orders/*`, `draft_orders/delete`), on-demand **Sync Shopify Catalog Now**, and configurable background polling.
- **AI Assistant & Semantic Cache:** Google Gemini LLM integration paired with a deterministic local NLP fallback, a 2-tier semantic cache (`sentence-transformers/all-MiniLM-L6-v2` 384-dimensional embeddings + normalized hash), automatic database-state cache invalidation, and an Admin **MCP Server Audit Log** page with per-entry deletion.
- **MCP Server (`FastMCP`):** Exposes ERP, Shopify, catalog sync, semantic search, shopping cart, and preconfigured checkout tools over MCP (`http://127.0.0.1:8001/mcp`) and `/chat`.

### Project Scope
The repository is organized as a monorepo containing three coordinated applications that work together:
1. **`frontend/`** — The Next.js App Router web application used by merchants and administrators for daily inventory, invoicing, reporting, AI chat, and audit monitoring.
2. **`backend/`** — The FastAPI ERP server responsible for authentication, business logic, Neon PostgreSQL persistence, Shopify synchronization and webhooks, and AI chat orchestration.
3. **`mcp-server/`** — The standalone FastMCP bridge server that wraps ERP REST endpoints and Shopify Admin APIs into structured, schema-validated MCP tools.

---

## 2. Technology Stack

Each layer of the platform was chosen to balance developer productivity, type safety, async performance, and production deployability. The frontend leverages Next.js and React for fast client/server rendering and modular UI components, while the backend and MCP server use Python's async ecosystem (`FastAPI`, `FastMCP`, `httpx`) to handle concurrent API, database, and AI workloads cleanly. Neon provides serverless PostgreSQL persistence, while local SQLite and JSONL files power low-latency semantic caching and real-time audit logging.

| Layer | Technologies |
| :--- | :--- |
| **Frontend** | Next.js (App Router), React, Tailwind CSS, Redux Toolkit, React Query, Vitest |
| **Backend** | Python 3.11+, FastAPI, Uvicorn, SQLAlchemy ORM, Alembic, Pydantic, ReportLab / WeasyPrint (Invoice PDFs), Pytest, Playwright (E2E) |
| **Database & Cache** | Neon PostgreSQL (primary relational store), SQLite (`logs/query_cache.db` for semantic vector cache), JSONL (`logs/ai_audit.log` for audit telemetry) |
| **AI & Embeddings** | Google Gemini (`google-genai` / `gemini-2.5-flash` / `gemini-1.5-flash`), `sentence-transformers/all-MiniLM-L6-v2` (384-dim local embeddings) |
| **MCP Layer** | Model Context Protocol (`FastMCP` / `mcp` Python SDK), `httpx` async clients, `@modelcontextprotocol/inspector` |
| **E-Commerce** | Shopify Admin REST & GraphQL APIs, Shopify Webhooks (HMAC-SHA256 verified) |
| **Deployment & Tooling** | Vercel (Frontend), Railway (Backend & MCP Server), Neon (PostgreSQL), ngrok (local HTTPS webhook tunneling) |

---

## 3. System Architecture

![System Architecture Diagram](docs/images/system-architecture.jpg)

The system follows a decoupled, service-oriented monorepo architecture where the **Next.js Frontend** acts as the presentation layer, the **ERP FastAPI Backend** serves as the central transactional and orchestration hub, and the **FastMCP Server** provides an agent-friendly tool interface over both the ERP and Shopify.

### Core Components
1. **Vercel Frontend (`frontend/`):** Hosts the merchant dashboard (Inventory, Invoicing, Reports, Settings, AI Assistant chat modal, and Admin Audit Log). It communicates exclusively with the FastAPI backend over HTTPS using JWT Bearer tokens.
2. **ERP FastAPI Backend (`backend/`):** Owns all core business rules, database transactions, user authentication, PDF generation, Shopify webhook ingestion, catalog sync orchestration, and the `/api/chat` gateway.
3. **FastMCP Server (`mcp-server/`):** Runs as a dedicated MCP service exposing structured commerce, ERP, analytics, sync, semantic search, cart, and checkout tools to AI assistants and external MCP clients.
4. **Neon PostgreSQL:** Acts as the durable relational source of truth for users, refresh tokens, products, product images, suppliers, invoices, invoice items, and customer profiles.
5. **Shopify Admin:** Serves as the external e-commerce storefront and catalog, exchanging product, inventory, and order state with the ERP and MCP server.
6. **Gemini AI:** Provides natural-language reasoning and tool/context interpretation when merchants interact with the AI Assistant.

### Communication & Data Flow
- **Client → Backend:** The browser sends authenticated HTTPS REST requests (`Authorization: Bearer <token>`) to FastAPI endpoints.
- **Backend → Database:** FastAPI uses SQLAlchemy ORM sessions over SSL (`DATABASE_URL`) to read and write transactional data in Neon PostgreSQL.
- **Backend ↔ MCP Server:** The backend and MCP server communicate over HTTP/MCP using a shared service key (`ERP_SERVICE_API_KEY` / `ERP_API_KEY`), allowing MCP tools to call protected ERP endpoints securely.
- **Backend / MCP Server ↔ Shopify Admin:** Outbound HTTPS requests update and fetch Shopify products, variants, inventory levels, and draft orders; inbound `POST /webhooks/shopify` events push real-time Shopify changes back into the ERP after HMAC-SHA256 verification.
- **Backend → Gemini AI:** On cache-miss queries, FastAPI sends live active ERP context and MCP tool schemas to Gemini over HTTPS and returns the formatted response to the user.

---

## 4. System Design

![System Design Diagram](docs/images/system-design.jpg)

The internal design enforces clear separation of concerns across routing, business logic, persistence, external integrations, and AI orchestration so each subsystem can be tested and evolved independently.

### Component Design
- **Router–Service–Model Pattern (`backend/app/`):**
  - `routers/` (`auth.py`, `products.py`, `invoices.py`, `suppliers.py`, `admin.py`, `chat.py`, `commerce.py`) handle HTTP request parsing, dependency injection, and response serialization.
  - `services/` (`product_service.py`, `invoice_service.py`, `shopify_sync_service.py`, `ai_audit_service.py`, `gemini_service.py`, `mcp_client.py`) encapsulate all business rules, price calculations, stock updates, and third-party API calls.
  - `models/` & `schemas/` define SQLAlchemy ORM tables and Pydantic validation schemas.
- **Modular MCP Tools (`mcp-server/tools/`):** Each domain (`inventory.py`, `invoices.py`, `suppliers.py`, `customers.py`, `analytics.py`, `shopify.py`, `sync.py`, `semantic_search.py`, `cart.py`, `checkout.py`) registers typed tools with FastMCP and delegates HTTP calls to async `erp_client.py` and `shopify_client.py`.

### Database Design
Database schema evolution is managed through Alembic migrations (`backend/alembic/versions/`):
- `users` & `refresh_tokens`: Store user credentials, roles (`admin`, `staff`), and timezone-aware refresh tokens for session renewal.
- `products` & `product_images`: Store product details, `sku`, `barcode`, `quantity`, pricing fields, `is_archived` (so deleted products with invoice history are hidden without breaking past invoices), and Shopify identifiers (`shopify_product_id`, `shopify_variant_id`, `shopify_inventory_item_id`).
- `suppliers` & `supplier_images`: Maintain vendor records and supplier-product associations.
- `invoices` & `invoice_items`: Record customer billing details, payment statuses (`paid`, `unpaid`), line items, and Shopify order/draft-order references.
- `customer_profiles`: Store saved customer shipping and payment preferences for preconfigured agentic checkout.

### Authentication & Authorization
- **Merchant Auth:** Users authenticate via `/auth/login` to receive a short-lived JWT access token and a database-backed refresh token.
- **Role-Based Access Control:** Privileged endpoints—such as `GET /admin/audit-log` and `DELETE /admin/audit-log/{entry_id}`—require `require_admin` (`verify_admin_user`) so only administrators can inspect or delete audit records.
- **Service & Webhook Security:** Service-to-service requests from the MCP server validate `ERP_SERVICE_API_KEY`, while Shopify webhook payloads are verified using HMAC-SHA256 signatures against `SHOPIFY_WEBHOOK_SECRET`.

### AI Assistant Workflow
1. A merchant enters a natural-language question (for example, `"show all products"` or `"list unpaid invoices"`) in the AI Assistant UI, which sends `POST /api/chat`.
2. The backend classifies the query intent (`INVENTORY_QUERY`, `PRICE_QUERY`, `INVOICE_QUERY`, `CUSTOMER_QUERY`, `SUPPLIER_QUERY`, `ANALYTICS_QUERY`, `COMMERCE_SYNC`, `SEMANTIC_SEARCH`, `COMMERCE_CHECKOUT`) and maps it to the corresponding MCP tool.
3. Before consulting the cache, the backend computes a lightweight live database state signature (`_compute_data_version`) across active products, stock totals, prices, invoices, and suppliers, and calls `ai_audit_service.ensure_fresh_cache(...)`. If any underlying ERP data has changed, stale cache entries are cleared automatically.
4. For eligible read queries, **Tier 1** (normalized hash) and **Tier 2** (384-dim cosine similarity $\ge 0.72$ with numeric and intent guards) check `logs/query_cache.db`.
5. On a cache `MISS`, the backend invokes **Gemini AI** (or falls back to the deterministic **Local NLP Query Engine**, `smart_local_query_engine`, which strictly queries non-archived products via `_active_products_query`).
6. The fresh answer is stored in `query_cache.db` and an audit record (timestamp, query, action, `mcp_tool`, engine, tokens, cost, latency, `HIT`/`MISS`) is written to `logs/ai_audit.log`.

---

## 5. Development Procedure

![Development Procedure Flowchart](docs/images/development-flowchart.png)

Rather than building everything at once, the platform was developed incrementally from a standalone ERP application into a full Agentic Commerce monorepo—validating each layer before adding the next:

1. **Phase 1 — Core ERP Foundation:** Built the FastAPI backend, PostgreSQL schema with Alembic migrations, JWT authentication, and Next.js Inventory, Invoicing, and Reports UI.
2. **Phase 2 — AI Assistant & Audit Telemetry:** Added `/api/chat`, Gemini integration, deterministic local NLP fallback, `all-MiniLM-L6-v2` semantic caching, and the Admin MCP Server Audit Log UI.
3. **Phase 3 — Standalone FastMCP Server:** Created `mcp-server/` wrapping ERP REST APIs into modular MCP tools (`inventory_tool`, `invoice_tool`, `supplier_tool`, `customer_tool`, `sales_analytics_tool`) and verified tool discovery and execution with MCP Inspector.
4. **Phase 4 — Shopify Storefront & Bidirectional Sync:** Configured the Shopify Dev Dashboard app, Admin API client, ERP ↔ Shopify product/variant mapping, image sync, manual sync endpoint, background polling, and webhook handlers (`orders/*`, `products/*`, `inventory_levels/update`).
5. **Phase 5 — Agentic Commerce Flows:** Implemented semantic merchandising (`semantic_product_search`), cart management tools (`add_to_cart`, `view_cart`, `checkout_cart`), and preconfigured customer checkout (`get_customer_profile`, `execute_preconfigured_order`).
6. **Phase 6 — Monorepo Consolidation, Bug Fixes & Verification:** Unified `backend/`, `frontend/`, and `mcp-server/` into `ERP-Agentic-Commerce`, resolved catalog sync 404s, invoice product search overlap, audit-log entry deletion, and stale AI cache/archived-product filtering, and verified all flows with `pytest` and `vitest`.

---

## 6. Shopify Integration

Shopify integration turns the internal ERP into an omnichannel backend so product updates, stock changes, and customer orders stay synchronized automatically without manual re-entry.

### App Creation & Authentication
- A custom app was created in the **Shopify Dev Dashboard** with Admin API permissions covering products, inventory levels, orders, and draft orders.
- Store credentials (`SHOPIFY_STORE_DOMAIN`, `SHOPIFY_ACCESS_TOKEN`, `SHOPIFY_WEBHOOK_SECRET`) are managed strictly through environment variables so secrets are never committed to source control.

### Product Synchronization
- **Persistent ID Mapping:** Instead of relying solely on SKUs (which may be missing or edited), products store `shopify_product_id`, `shopify_variant_id`, and `shopify_inventory_item_id` to maintain a reliable 1-to-1 link between ERP and Shopify.
- **Non-Destructive Sync Logic:** Failed, incomplete, or empty Shopify API responses never delete, hide, or deactivate existing ERP products. Existing ERP product images, inventory quantities, and pricing are preserved, and repeated sync runs update existing records without creating duplicates.
- **On-Demand & Scheduled Sync:** Merchants can trigger **Sync Shopify Catalog Now** directly from the Inventory page, or rely on toggleable background polling (`AUTO_SYNC_ENABLED`, `AUTO_SYNC_INTERVAL_SECONDS`) when running without public webhooks.

### Webhooks, Inventory & Order Integration
- **Signature Verification:** All inbound events at `POST /webhooks/shopify` are verified against `X-Shopify-Hmac-Sha256` before processing.
- **Catalog & Stock Webhooks:** `products/create`, `products/update`, `products/delete`, and `inventory_levels/update` synchronize product details and stock counts from Shopify into the ERP.
- **Order & Invoice Webhooks:** `orders/create`, `orders/paid`, `orders/cancelled`, and `draft_orders/delete` create or update ERP invoices immediately, deduct inventory on purchase, and restore stock when an order is cancelled.

---

## 7. AI Assistant and MCP Implementation

The AI layer combines deterministic ERP reliability with natural-language flexibility, ensuring merchants get accurate answers whether Gemini is reachable or offline.

### Natural-Language Processing & Gemini
- Incoming queries are analyzed for domain intent and formatting preferences (compact Markdown tables, bullet points, numbered lists, or descriptive summaries).
- When `GEMINI_API_KEY` is configured, **Gemini AI** receives live active ERP context and MCP tool definitions to answer complex queries; if the external API is unavailable or rate-limited, the backend seamlessly falls back to `smart_local_query_engine`.

### FastMCP Tools
The MCP server exposes structured tools across ERP operations, Shopify management, catalog sync, semantic search, and checkout:
- **ERP & Analytics:** `inventory_tool`, `invoice_tool`, `supplier_tool`, `customer_tool`, `sales_analytics_tool`
- **Shopify & Sync:** `shopify_tool`, `sync_erp_to_shopify`, `sync_shopify_to_erp`, `reconcile_shopify_orders`, `configure_auto_sync`
- **Discovery & Checkout:** `semantic_product_search`, `add_to_cart`, `view_cart`, `update_cart_item`, `remove_from_cart`, `clear_cart`, `checkout_cart`, `get_customer_profile`, `execute_preconfigured_order`
- **Server Utilities:** `health_check`, `get_audit_log`
- **MCP Resource:** `erp://inventory/warehouse-stock`

### Semantic Caching & Freshness
- Every query is embedded locally using `sentence-transformers/all-MiniLM-L6-v2` (384 dimensions) and stored in `logs/query_cache.db`, eliminating repeated LLM latency and token cost for equivalent questions.
- To prevent stale answers after inventory or invoice updates, `ensure_fresh_cache(_compute_data_version(db))` checks a live database state fingerprint before every cache lookup and automatically clears outdated cache entries whenever products, stock, invoices, or suppliers change.

---

## 8. Challenges and Solutions

During development and integration, several real-world engineering blockers surfaced across MCP wrapping, AI caching, Shopify APIs, and local webhook delivery. Each issue was diagnosed and resolved as documented below:

| Challenge | Root Cause & Debugging | Resolution |
| :--- | :--- | :--- |
| **MCP integration with existing ERP** | Needed AI agents to access ERP workflows without rewriting the core FastAPI monolith. | Built a standalone `FastMCP` server (`mcp-server/`) wrapping ERP REST APIs with shared service authentication. |
| **Incorrect inventory query results & stale products** | `chat.py` queried `db.query(Product)` without filtering `is_archived == False`, and `query_cache.db` had no invalidation when products were removed or updated. | Added `_active_products_query(db)` filtering `Product.is_archived.is_(False)` and automatic DB-state version invalidation (`ensure_fresh_cache`) in `ai_audit_service.py`. |
| **Shopify authentication and app setup** | Initial token/scope mismatches blocked Admin API calls. | Configured the Shopify Dev Dashboard app with required product, inventory, and order scopes and verified credentials in `.env`. |
| **Shopify webhook registration errors** | Shopify rejected callbacks due to invalid HTTPS URLs or signature mismatches. | Corrected webhook callback URL configuration and implemented strict HMAC-SHA256 verification on `/webhooks/shopify`. |
| **Shopify protected customer data requirements** | Shopify restricts customer PII fields on order/customer webhooks without compliance declarations. | Implemented privacy webhook handling and compliance-safe customer payload handling. |
| **Product images not appearing in ERP** | Synced Shopify products lacked local ERP image records. | Integrated Shopify image URL/asset handling with `product_image_service.py` so synced products display images in the ERP Inventory UI. |
| **Shopify catalog synchronization returning 404** | Incorrect Shopify Admin API endpoint/version formatting caused 404 responses and risked clearing ERP items on empty results. | Fixed the Shopify API client request/URL handling, enforced ID-based ERP ↔ Shopify mapping, and guarded sync logic so failed or empty responses never delete or hide ERP products. |
| **Local webhook accessibility** | Shopify cannot send webhook `POST` requests directly to `http://localhost`. | Used **ngrok** during local development to expose the backend over a public HTTPS tunnel, alongside toggleable background polling (`AUTO_SYNC_ENABLED`). |

---

## 9. Testing and Validation

All critical backend, MCP, and frontend behaviors are backed by automated test suites so changes can be verified without risking live production data:

- **Backend Unit & API Tests (`backend/tests/`):**
  - `test_auth.py`, `test_products.py`, `test_invoices.py`, `test_suppliers.py`, `test_main.py` validate authentication, CRUD rules, and invoice calculations.
  - `test_commerce_flows.py` tests Shopify/ERP commerce bridge endpoints and webhook flows.
  - `test_admin_audit_delete.py` verifies admin-only audit log listing (`GET`), entry deletion (`DELETE`), `404` handling, and `401` enforcement.
  - `test_chat_active_products.py` verifies `"show all products"` excludes archived items and automatically invalidates stale semantic cache entries when products change.
- **End-to-End Tests (`backend/tests/e2e/`):** Page-object E2E tests (`test_e2e_auth.py`, `test_e2e_inventory.py`, `test_e2e_invoices.py`) validate full user journeys across login, inventory, and invoicing.
- **MCP Server Tests (`mcp-server/tests/`):** `test_tools.py`, `test_shopify_connection.py`, `test_shopify_tool.py`, `test_commerce_bridge.py`, and `test_end_to_end_flows.py` verify MCP tool contracts, Shopify connectivity, and cart/checkout flows, complemented by interactive testing with `@modelcontextprotocol/inspector`.
- **Frontend Tests (`frontend/`):** Vitest tests (`authService.test.js`, `inventoryService.test.js`, `invoicesService.test.js`, `ConfirmModal.test.jsx`, `Header.test.jsx`, `Sidebar.test.jsx`, `TotalPrice.test.jsx`) validate UI components and API service wrappers.

---

## 10. Deployment Procedure

In production, the platform separates the database, backend/MCP services, and frontend onto specialized managed hosts connected over HTTPS.

### 1. Database (Neon PostgreSQL)
1. Create a Neon project and copy the SSL-enabled PostgreSQL connection string (`DATABASE_URL`).
2. Apply all Alembic migrations against the production database:
   ```bash
   cd backend
   alembic upgrade head
   ```

### 2. Backend & MCP Server (Railway)
1. Deploy `backend/` as a Railway service with start command:
   ```bash
   uvicorn app.main:app --host 0.0.0.0 --port $PORT
   ```
2. Deploy `mcp-server/` as a companion Railway service (`python server.py`).
3. Configure production environment variables on Railway: `DATABASE_URL`, `SECRET_KEY`, `GEMINI_API_KEY`, `ERP_SERVICE_API_KEY` / `ERP_API_KEY`, `ERP_BASE_URL`, `SHOPIFY_STORE_DOMAIN`, `SHOPIFY_ACCESS_TOKEN`, `SHOPIFY_WEBHOOK_SECRET`, and `AUTO_SYNC_ENABLED`.

### 3. Frontend (Vercel)
1. Import the monorepo into Vercel and set the **Root Directory** to `frontend`.
2. Set `NEXT_PUBLIC_API_URL` (and any required frontend API variables) to the deployed Railway backend URL.
3. Deploy and verify login, Inventory, Invoicing, AI Assistant, and Admin Audit Log pages.

### 4. Shopify Production Webhooks
1. In Shopify Admin → **Settings → Notifications → Webhooks** (or Dev Dashboard), register HTTPS webhook endpoints pointing to `https://<your-railway-backend-domain>/webhooks/shopify` for:
   - `products/create`, `products/update`, `products/delete`
   - `inventory_levels/update`
   - `orders/create`, `orders/paid`, `orders/cancelled`
   - `draft_orders/delete`
2. Ensure the Shopify webhook signing secret matches `SHOPIFY_WEBHOOK_SECRET` in Railway.

---

## 11. Installation and Local Setup

Follow the steps below to run the entire monorepo locally for development and testing.

### Prerequisites
- Python **3.11+**
- Node.js **20.19+** / **22+** (Note: `@modelcontextprotocol/inspector` requires Node `^22.23.4` or newer)
- PostgreSQL (local instance or Neon)
- Shopify Dev Store & Google Gemini API key

### Repository Structure
```text
ERP-Agentic-Commerce/
├── backend/        # FastAPI ERP backend, Alembic migrations, services, tests
├── frontend/       # Next.js App Router UI, components, Vitest suite
├── mcp-server/     # FastMCP server, commerce/ERP tools, Shopify client, tests
├── .env.example
└── README.md
```

### Environment Variables
Copy the `.env.example` templates and configure your local credentials:
- **Backend (`backend/.env`):** `DATABASE_URL`, `SECRET_KEY`, `GEMINI_API_KEY`, `ERP_SERVICE_API_KEY`, `SHOPIFY_STORE_DOMAIN`, `SHOPIFY_ACCESS_TOKEN`, `SHOPIFY_WEBHOOK_SECRET`
- **MCP Server (`mcp-server/.env`):** `ERP_BASE_URL=http://127.0.0.1:8000`, `ERP_API_KEY` (must match `ERP_SERVICE_API_KEY`), `SHOPIFY_STORE_DOMAIN`, `SHOPIFY_ACCESS_TOKEN`, `AUTO_SYNC_ENABLED=true`, `AUTO_SYNC_INTERVAL_SECONDS=30`
- **Frontend (`frontend/.env.local`):** `NEXT_PUBLIC_API_URL=http://127.0.0.1:8000`

### Local Run Commands (PowerShell)

**1. Start ERP Backend (`http://127.0.0.1:8000`)**
```powershell
Set-Location "D:\ERP-Agentic-Commerce\backend"
.\.venv\Scripts\Activate.ps1
alembic upgrade head
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

**2. Start MCP Server (`http://127.0.0.1:8001/mcp`)**
```powershell
Set-Location "D:\ERP-Agentic-Commerce\mcp-server"
.\.venv\Scripts\Activate.ps1
python server.py
```

**3. Start Frontend (`http://localhost:3000`)**
```powershell
Set-Location "D:\ERP-Agentic-Commerce\frontend"
npm install
npm run dev
```

**4. Run Tests**
```powershell
# Backend unit tests
Set-Location "D:\ERP-Agentic-Commerce\backend"
.\.venv\Scripts\python.exe -m pytest

# MCP Server tests
Set-Location "D:\ERP-Agentic-Commerce\mcp-server"
.\.venv\Scripts\python.exe -m pytest

# Frontend unit tests
Set-Location "D:\ERP-Agentic-Commerce\frontend"
npm test
```

---

## 12. Future Improvements and License

While the core ERP, MCP tool layer, AI Assistant, and Shopify synchronization are operational, several architectural enhancements can further improve multi-tenant scalability and automation:

### Remaining Work & Scalability
- **Multi-Warehouse & Multi-Store Support:** Extend Shopify location mapping to support multiple warehouses and regional storefronts.
- **Distributed Cache & Task Queue:** Migrate `logs/query_cache.db` and background polling to Redis / Celery or a managed vector store (such as `pgvector` in Neon) for horizontal scaling across multiple backend replicas.
- **Enhanced Audit Analytics:** Add exportable CSV/JSON audit reports and finer-grained role permissions in the Admin Portal.
- **Full Checkout Automation:** Expand payment-link generation and automated fulfillment reconciliation workflows.

### Contributing
1. Fork the repository and create a feature branch (`git checkout -b feature/your-feature`).
2. Ensure all backend (`pytest`), MCP (`pytest`), and frontend (`npm test`) checks pass, and verify `.gitignore` excludes `.env`, `logs/`, `.venv/`, `node_modules/`, and `*.db`.
3. Commit your changes and open a Pull Request.

### License
This project is licensed under the **MIT License**.
