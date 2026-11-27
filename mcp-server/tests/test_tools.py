import logging
import pytest
from mcp.server.mcpserver import MCPServer as FastMCP
from config import settings
from tools import register_tools

# Configure logging for the test suite
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

@pytest.fixture(scope="module")
def mcp_instance():
    """Create an MCPServer instance and register all tools.
    The instance is not started as a server – we call the tools via call_tool.
    """
    mcp = FastMCP(name="Test MCP Server", instructions="Test instance for unit tests")
    register_tools(mcp)
    return mcp

# Helper to record which ERP endpoint was called.
class CallRecorder:
    def __init__(self):
        self.calls = []

    def record(self, endpoint: str, *_, **__):
        self.calls.append(endpoint)
        # Return a generic payload appropriate for the tool under test
        if endpoint == "/products":
            return [{"id": 1, "name": "Test Product", "quantity": 10}]
        if endpoint.startswith("/products/"):
            return {"id": int(endpoint.split('/')[-1]), "name": "Test Product"}
        if endpoint == "/invoices":
            return [{"id": 1, "status": "paid", "total_amount": 100.0}]
        if endpoint.startswith("/invoices/"):
            return {"id": int(endpoint.split('/')[-1]), "status": "paid", "total_amount": 100.0}
        if endpoint == "/suppliers":
            return [{"id": 1, "name": "Acme Corp"}]
        if endpoint.startswith("/suppliers/"):
            return {"id": int(endpoint.split('/')[-1]), "name": "Acme Corp"}
        if endpoint == "/":
            return {"status": "ok"}
        return {}

# ---------------------------------------------------------------------------
# Inventory tool tests
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_inventory_list_products(mcp_instance, monkeypatch):
    recorder = CallRecorder()
    from services.erp_client import erp_client
    async def mock_get_products():
        return recorder.record("/products")
    monkeypatch.setattr(erp_client, "get_products", mock_get_products)

    result = await mcp_instance.call_tool("inventory_tool", {"action": "list_products"})
    payload = result.content[0].text if hasattr(result, "content") else result
    import json
    data = json.loads(payload) if isinstance(payload, str) else payload
    assert data["success"] is True
    assert "products" in data
    assert recorder.calls == ["/products"]
    logger.info("inventory_tool:list_products called /products endpoint")

@pytest.mark.asyncio
async def test_inventory_get_product(mcp_instance, monkeypatch):
    recorder = CallRecorder()
    from services.erp_client import erp_client
    async def mock_get_product(pid):
        return recorder.record(f"/products/{pid}")
    monkeypatch.setattr(erp_client, "get_product", mock_get_product)

    result = await mcp_instance.call_tool("inventory_tool", {"action": "get_product", "product_id": 42})
    payload = result.content[0].text if hasattr(result, "content") else result
    import json
    data = json.loads(payload) if isinstance(payload, str) else payload
    assert data["success"] is True
    assert data["product"]["id"] == 42
    assert recorder.calls == ["/products/42"]
    logger.info("inventory_tool:get_product called /products/42 endpoint")

# ---------------------------------------------------------------------------
# Invoice tool tests
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_invoice_get_invoice(mcp_instance, monkeypatch):
    recorder = CallRecorder()
    from services.erp_client import erp_client
    async def mock_get_invoice(iid):
        return recorder.record(f"/invoices/{iid}")
    monkeypatch.setattr(erp_client, "get_invoice", mock_get_invoice)

    result = await mcp_instance.call_tool("invoice_tool", {"action": "get_invoice", "invoice_id": 7})
    payload = result.content[0].text if hasattr(result, "content") else result
    import json
    data = json.loads(payload) if isinstance(payload, str) else payload
    assert data["success"] is True
    assert data["invoice"]["id"] == 7
    assert recorder.calls == ["/invoices/7"]
    logger.info("invoice_tool:get_invoice called /invoices/7 endpoint")

# ---------------------------------------------------------------------------
# Supplier tool tests
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_supplier_list_suppliers(mcp_instance, monkeypatch):
    recorder = CallRecorder()
    from services.erp_client import erp_client
    async def mock_get_suppliers():
        return recorder.record("/suppliers")
    monkeypatch.setattr(erp_client, "get_suppliers", mock_get_suppliers)

    result = await mcp_instance.call_tool("supplier_tool", {"action": "list_suppliers"})
    payload = result.content[0].text if hasattr(result, "content") else result
    import json
    data = json.loads(payload) if isinstance(payload, str) else payload
    assert data["success"] is True
    assert "suppliers" in data
    assert recorder.calls == ["/suppliers"]
    logger.info("supplier_tool:list_suppliers called /suppliers endpoint")

# ---------------------------------------------------------------------------
# Customer tool tests (aggregated from invoices)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_customer_list_customers(mcp_instance, monkeypatch):
    recorder = CallRecorder()
    from services.erp_client import erp_client
    async def mock_get_invoices():
        return recorder.record("/invoices")
    monkeypatch.setattr(erp_client, "get_invoices", mock_get_invoices)

    result = await mcp_instance.call_tool("customer_tool", {"action": "list_customers"})
    payload = result.content[0].text if hasattr(result, "content") else result
    import json
    data = json.loads(payload) if isinstance(payload, str) else payload
    assert data["success"] is True
    assert "customers" in data
    assert recorder.calls == ["/invoices"]
    logger.info("customer_tool:list_customers called /invoices endpoint (aggregation)")

# ---------------------------------------------------------------------------
# Analytics tool tests
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_analytics_sales_summary(mcp_instance, monkeypatch):
    recorder = CallRecorder()
    from services.erp_client import erp_client
    async def mock_get_invoices():
        return recorder.record("/invoices")
    monkeypatch.setattr(erp_client, "get_invoices", mock_get_invoices)

    result = await mcp_instance.call_tool("sales_analytics_tool", {"action": "get_sales_summary"})
    payload = result.content[0].text if hasattr(result, "content") else result
    import json
    data = json.loads(payload) if isinstance(payload, str) else payload
    assert data["success"] is True
    assert "metrics" in data
    assert recorder.calls == ["/invoices"]
    logger.info("sales_analytics_tool:get_sales_summary called /invoices endpoint")
