"""Invoicing and Commercial Records MCP Tool implementation."""

from typing import Any, Dict, Optional
from mcp.server.mcpserver import MCPServer as FastMCP

from services.erp_client import erp_client, ERPClientError
from tools.schemas import InvoiceAction


def register_invoice_tools(mcp: FastMCP) -> None:
    """Register the top-level ``invoice_tool`` with the MCP instance.

    Call this during server startup after creating the ``FastMCP`` object.
    """
    # Decorate the already-defined ``invoice_tool`` with the MCP tool registry.
    mcp.tool(
        name="invoice_tool",
        description=(
            "Query and inspect sales invoices, payment statuses, and line-item details from the ERP system. "
            "Supports actions: 'list_invoices', 'get_invoice', 'get_invoice_pdf_url', 'filter_by_status'."
        ),
    )(invoice_tool)


async def invoice_tool(
    action: str,
    invoice_id: Optional[int] = None,
    status: Optional[str] = None,
    customer_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Perform invoice operations on the ERP backend.

    Args:
        action: Action to perform ('list_invoices', 'get_invoice', 'get_invoice_pdf_url', 'filter_by_status').
        invoice_id: Integer ID of invoice (required for 'get_invoice' and 'get_invoice_pdf_url').
        status: Payment status filter ('paid' or 'unpaid').
        customer_name: Optional customer name keyword to filter by.
    """
    try:
        action_norm = action.strip().lower()

        # -------------------------------------------------------------
        # Action: get_invoice
        # -------------------------------------------------------------
        if action_norm == InvoiceAction.GET_INVOICE:
            if invoice_id is None:
                return {"success": False, "error": "Argument 'invoice_id' is required for action 'get_invoice'."}
            invoice = await erp_client.get_invoice(invoice_id)
            return {"success": True, "action": action_norm, "invoice": invoice}

        # -------------------------------------------------------------
        # Action: get_invoice_pdf_url
        # -------------------------------------------------------------
        elif action_norm == InvoiceAction.GET_INVOICE_PDF_URL:
            if invoice_id is None:
                return {"success": False, "error": "Argument 'invoice_id' is required for action 'get_invoice_pdf_url'."}
            invoice = await erp_client.get_invoice(invoice_id)
            pdf_url = erp_client.get_invoice_pdf_url(invoice_id)
            return {
                "success": True,
                "action": action_norm,
                "invoice_id": invoice_id,
                "customer_name": invoice.get("customer_name"),
                "status": invoice.get("status"),
                "total_amount": invoice.get("total_amount"),
                "pdf_url": pdf_url,
            }

        # -------------------------------------------------------------
        # Action: unpaid_invoices (shortcut for filter_by_status='unpaid')
        # -------------------------------------------------------------
        elif action_norm == InvoiceAction.UNPAID_INVOICES:
            invoices = await erp_client.get_invoices()
            filtered = [inv for inv in invoices if (inv.get("status") or inv.get("payment_status") or "").strip().lower() == "unpaid"]
            total_val = sum(float(inv.get("total_amount", 0)) for inv in filtered)
            return {
                "success": True,
                "action": action_norm,
                "status": "unpaid",
                "count": len(filtered),
                "total_value": round(total_val, 2),
                "invoices": filtered,
            }

        # -------------------------------------------------------------
        # Action: filter_by_status
        # -------------------------------------------------------------
        elif action_norm == InvoiceAction.FILTER_BY_STATUS:
            if not status:
                return {"success": False, "error": "Argument 'status' (e.g., 'paid' or 'unpaid') is required for action 'filter_by_status'."}
            target_status = status.strip().lower()
            invoices = await erp_client.get_invoices()
            filtered = [inv for inv in invoices if (inv.get("status") or inv.get("payment_status") or "").strip().lower() == target_status]
            if not filtered:
                return {"success": False, "action": action_norm, "error": f"No invoices found with status '{target_status}'."}
            total_val = sum(float(inv.get("total_amount", 0)) for inv in filtered)
            return {
                "success": True,
                "action": action_norm,
                "status": target_status,
                "count": len(filtered),
                "total_value": round(total_val, 2),
                "invoices": filtered,
            }

        # -------------------------------------------------------------
        # Action: list_invoices (Default / Fallback)
        # -------------------------------------------------------------
        elif action_norm == InvoiceAction.LIST_INVOICES:
            invoices = await erp_client.get_invoices()

            if status:
                target_status = status.strip().lower()
                invoices = [inv for inv in invoices if (inv.get("status") or "").strip().lower() == target_status]

            if customer_name:
                name_query = customer_name.strip().lower()
                invoices = [inv for inv in invoices if name_query in (inv.get("customer_name") or "").lower()]

            total_amount_sum = sum(float(inv.get("total_amount", 0)) for inv in invoices)
            return {
                "success": True,
                "action": action_norm,
                "count": len(invoices),
                "total_amount_sum": round(total_amount_sum, 2),
                "invoices": invoices,
            }

        else:
            valid_actions = [a.value for a in InvoiceAction]
            return {"success": False, "error": f"Invalid action '{action}'. Supported actions: {valid_actions}"}

    except ERPClientError as exc:
        return {"success": False, "error": str(exc)}