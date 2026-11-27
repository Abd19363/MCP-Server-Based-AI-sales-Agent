# Shopify REST Admin API Authentication and Connectivity Test Report

## 1. Overview
This report documents the authentication setup, REST client implementation, and live connectivity test between the **ERP-MCP Server** and the **Shopify development store** (`erp-agentic-commerce`) using the **Shopify REST Admin API**.

---

## 2. Configuration Approach
- **Environment Management:** Configuration is managed via Pydantic Settings in `config.py` using `.env` file support.
- **Isolation & Security:**
  - Credentials reside inside `D:\ERP-MCP Server\.env` (which is excluded from Git via `.gitignore`).
  - `.env.example` provides the schema without exposing real secrets.
  - No credentials, tokens, or client secrets are exposed in logs, frontend bundles, or Gemini requests.
- **Configured Variables:**
  - `SHOPIFY_SHOP`: `erp-agentic-commerce`
  - `SHOPIFY_CLIENT_ID`: App API Client ID
  - `SHOPIFY_CLIENT_SECRET`: App API Client Secret
  - `SHOPIFY_API_VERSION`: `2024-04`

---

## 3. Authentication Method
- **Grant Type:** Official **Shopify Client Credentials Grant** for custom/private apps installed within the organization.
- **Token Endpoint:**  
  `https://erp-agentic-commerce.myshopify.com/admin/oauth/access_token`
- **Payload:**
  ```json
  {
    "client_id": "<SHOPIFY_CLIENT_ID>",
    "client_secret": "<SHOPIFY_CLIENT_SECRET>",
    "grant_type": "client_credentials"
  }
  ```
- **Token Lifecycle & Caching:**
  - Stored in memory (`_token_cache`) with calculated expiration (`expires_in` - 30s buffer).
  - Automatically re-used while valid and refreshed transparently upon expiration without interrupting consumers.
  - Never written to persistent storage or disk.

---

## 4. REST API Client Architecture
- **Implementation File:** `D:\ERP-MCP Server\backend\app\services\shopify_client.py` (with import package wrapper at `D:\ERP-MCP Server\services\shopify_client.py`).
- **HTTP Engine:** `httpx.AsyncClient` with custom timeouts.
- **Base URL:**  
  `https://erp-agentic-commerce.myshopify.com/admin/api/2024-04`
- **Headers:**  
  - `X-Shopify-Access-Token: <token>`
  - `Accept: application/json`
- **Resilience:**
  - Rate-limiting (HTTP 429) backoff respecting Shopify's `Retry-After` header.
  - Safe diagnostic logging with credentials redacted.

---

## 5. Connectivity Test Execution & Results
- **Test File:** `D:\ERP-MCP Server\tests\test_shopify_connection.py`
- **Execution Command:**
  ```powershell
  pytest -q tests/test_shopify_connection.py
  ```
- **Endpoint Tested:**  
  `GET /products.json?limit=10`
- **Test Status:**  
  **`PASSED`** (1 test passed in 5.26s)

### Data Retrieved:
- **Total Products Found:** `4`
- **Retrieved Product Details:**
  1. **ID:** `15540943814906` | **Title:** `Air Conditioner` | **Price:** `$570.00`
  2. **ID:** `15540938998010` | **Title:** `Clock` | **Price:** `$8.99`
  3. **ID:** `15541043200250` | **Title:** `Fans` | **Price:** `$47.00`
  4. **ID:** `15541001289978` | **Title:** `Honda CD 70 Moterbike` | **Price:** `$850.00`

---

## 6. Permissions and Scopes Analysis
- **Active Approved Scope:** `read_products`
- **Scope Status:** Granted and verified by store merchant approval upon app installation.
- **Future Permissions Note:**
  - When extending the AI Assistant to real-time stock/inventory lookups or order inquiries, `read_inventory` and `read_orders` can be added to the app version scopes.

