# ERP MCP Server

A lightweight **FastMCP** server that wraps the existing Inventory‑Invoicing ERP FastAPI backend and exposes its functionality over the Model Context Protocol (MCP). The server provides read‑only tools for inventory, invoices, suppliers, customers, and sales analytics.

---

## 📋 Overview & User Flow
1. **Start the ERP backend** – a FastAPI service that holds the real business data (products, invoices, etc.).
2. **Configure the MCP server** – tell it where the ERP API lives and which host/port it should listen on (via a `.env` file).
3. **Launch the MCP server** – it registers a set of MCP tools that proxy calls to the ERP backend.
4. **Consume the tools** – either via the provided `test_client.py`, the CLI wrapper, or any MCP‑compatible client.

The flow is deliberately simple: the MCP server never touches the ERP database directly; it only forwards HTTP requests.

---

## 🛠 Prerequisites
- **Python 3.11+**
- **Virtual environment** (recommended)
- The **ERP FastAPI backend** should be available locally (default `http://localhost:8000`).

---

## ⚙️ Setup
```powershell
# 1️⃣ Clone the repo (if you haven't already)
git clone <repo‑url>
cd ERP-MCP-Server

# 2️⃣ Create and activate a virtual environment
python -m venv .venv
.\.venv\Scripts\Activate

# 3️⃣ Install Python dependencies
pip install -r requirements.txt
```

### Configuration
Copy the example environment file and adjust values as needed:
```powershell
copy .env.example .env
# Then edit .env (e.g., with Notepad) to match your setup
```
The relevant variables are:
```
MCP_HOST=127.0.0.1          # IP address the MCP server will bind to
MCP_PORT=8001               # Port for the MCP server (must be free)
ERP_BASE_URL=http://localhost:8000  # URL of the existing ERP FastAPI backend
ERP_API_KEY=                # Optional JWT/API key for the ERP backend
```

---

## 🚀 Running the System
### 1️⃣ Start the ERP backend
If you already have the Inventory‑Invoicing app running, skip this step. Otherwise, a minimal stub is provided in `services/erp_stub.py`:
```powershell
uvicorn services.erp_stub:app --reload
```
The stub listens on `http://localhost:8000`.

### 2️⃣ Launch the MCP server
```powershell
python server.py
```
You should see something like:
```
INFO:     Uvicorn running on http://127.0.0.1:8001 (Press CTRL+C to quit)
```
The MCP endpoint is now available at `http://127.0.0.1:8001/mcp`.

### 3️⃣ Verify with the test client
```powershell
python test_client.py
```
The script calls each tool (`inventory_tool`, `invoice_tool`, `supplier_tool`, `customer_tool`, `sales_analytics_tool`) and prints the JSON payloads.

---

## 💻 CLI Wrapper (optional)
A tiny command‑line helper lives in `scripts/cli.py`:
```bash
python scripts/cli.py inventory_tool '{"action":"list_products"}'
```
It forwards the JSON payload to the MCP server and prints the response.

---

## 🧪 Testing
A pytest‑asyncio test suite lives under `tests/`. It spins up the MCP server, mocks the ERP HTTP client, and asserts that each tool:
- Returns a `{"success": true}` payload when the mocked endpoint succeeds.
- Calls the **correct ERP endpoint** (logged in the test output).

Run the suite with:
```powershell
pytest
```
The logs show which tool was invoked and which ERP endpoint was hit.

---

## 🐳 Docker
A Dockerfile is included for containerised deployment:
```bash
docker build -t erp-mcp .
# Run, feeding the .env file into the container
docker run -d -p 8001:8001 --env-file .env erp-mcp
```
The container starts the MCP server automatically.

---

## 📚 Extending the Server
- **Add new read‑only tools**: create a module in `tools/`, expose actions via the `@mcp.tool` decorator, and call the appropriate method on `erp_client`.
- **Write‑only or mutating actions**: only add after Phase 4 approval and once the ERP backend exposes corresponding endpoints.
- **Custom authentication**: modify `services/erp_client.py` to implement the ERP’s auth flow (e.g., OAuth login) and store the token.

---

## 📜 License
[MIT License](LICENSE)
