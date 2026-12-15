# ERP Agentic Commerce Monorepo

Monorepo uniting the **ERP FastAPI Backend** (`backend/`), **Next.js Admin & AI Assistant UI** (`frontend/`), and **Agentic Commerce MCP Server** (`mcp-server/`).

## Architecture

- **`backend/`** — FastAPI ERP & Inventory/Invoicing API (`http://127.0.0.1:8000`)
  - Products with `sku`, `barcode`, and Shopify ID mappings (`shopify_product_id`, `shopify_variant_id`, `shopify_inventory_item_id`)
  - Invoices with Shopify Draft Order / Order tracking (`shopify_draft_order_id`, `shopify_order_id`, `checkout_url`, `source`) and automatic stock restoration on cancellation
  - Commerce Bridge endpoints: `/inventory`, `/inventory/{sku}/reserve`, `/customer/profile`, `/webhooks/shopify`
  - AI Chat (`/api/chat`) wired to live MCP Server tools via Gemini function calling & offline fallback
- **`mcp-server/`** — FastMCP Bridge Server (`http://127.0.0.1:8001/mcp`)
  - Resource: `erp://inventory/warehouse-stock`
  - Catalog Sync: `sync_erp_to_shopify`, `sync_shopify_to_erp`, `reconcile_shopify_orders`, `configure_auto_sync`
  - Semantic Merchandising (RAG): `semantic_product_search`
  - Shopping Cart & Checkout: `add_to_cart`, `view_cart`, `update_cart_item`, `remove_from_cart`, `clear_cart`, `checkout_cart`, `get_customer_profile`, `execute_preconfigured_order`
  - Webhooks & Auto-Sync: `POST /webhooks/shopify` (HMAC-SHA256 verified) + configurable background polling (`AUTO_SYNC_ENABLED` / `AUTO_SYNC_INTERVAL_SECONDS`)
- **`frontend/`** — Next.js App Router UI (`http://localhost:3000`)

## Setup & Running Locally

### 1. Apply Database Migrations (`backend/`)
```powershell
cd D:\ERP-Agentic-Commerce\backend
alembic upgrade head
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

### 2. Configure & Start MCP Server (`mcp-server/`)
Copy `mcp-server/.env.example` to `mcp-server/.env`, generate a strong shared service key (`ERP_SERVICE_API_KEY` in `backend/.env` matching `ERP_API_KEY` in `mcp-server/.env`), and set `SHOPIFY_*` and `AUTO_SYNC_ENABLED=true`:
```powershell
cd D:\ERP-Agentic-Commerce\mcp-server
python server.py
```

### 3. Start Frontend (`frontend/`)
```powershell
cd D:\ERP-Agentic-Commerce\frontend
npm run dev
```

### Shopify Webhooks (Optional for Instant Real-Time Sync)
- Point Shopify Admin webhooks (`products/create`, `products/update`, `products/delete`, `inventory_levels/update`, `orders/create`, `orders/paid`, `orders/cancelled`, `draft_orders/delete`) to `https://<your-public-tunnel>/webhooks/shopify`.
- When running strictly on `localhost` without a tunnel, leave `AUTO_SYNC_ENABLED=true` so background polling syncs Shopify products and orders automatically on the configured interval (`AUTO_SYNC_INTERVAL_SECONDS=30`).

