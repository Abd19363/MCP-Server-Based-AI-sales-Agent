"""Invoicing and Commercial Records MCP Tool implementation."""

from typing import Any, Dict, List, Optional

try:
    from mcp.server.mcpserver import MCPServer as FastMCP
except ImportError:
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError:
        from mcp.server import FastMCP

from services.erp_client import erp_client, ERPClientError
from tools.schemas import InvoiceAction


def register_invoice_tools(mcp: FastMCP) -> None:
    """Register the top-level ``invoice_tool`` with the MCP instance."""
    mcp.tool(
        name="invoice_tool",
        description=(
            "Query, create, and update sales invoices, payment statuses, and line items in the ERP system. "
            "Supports actions: 'list_invoices', 'get_invoice', 'get_invoice_pdf_url', "
            "'unpaid_invoices', 'filter_by_status', 'create_invoice', 'mark_paid', 'update_status'."
        ),
    )(invoice_tool)


async def invoice_tool(
    action: str,
    invoice_id: Optional[int] = None,
    status: Optional[str] = None,
    customer_name: Optional[str] = None,
    customer_email: Optional[str] = None,
    items: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Perform invoice operations on the ERP backend.

    Args:
        action: Action to perform ('list_invoices', 'get_invoice', 'get_invoice_pdf_url',
                'unpaid_invoices', 'filter_by_status', 'create_invoice', 'mark_paid', 'update_status').
        invoice_id: Integer ID of invoice (required for single-invoice actions).
        status: Payment status filter or target status ('paid', 'unpaid', 'cancelled').
        customer_name: Customer name for filtering or creating an invoice.
        customer_email: Optional customer email when creating an invoice.
        items: List of line items `[{'product_id': int, 'quantity': int}]` for 'create_invoice'.
    """
    try:
        action_norm = action.strip().lower()

        if action_norm == InvoiceAction.GET_INVOICE:
            if invoice_id is None:
                return {"success": False, "error": "Argument 'invoice_id' is required for action 'get_invoice'."}
            invoice = await erp_client.get_invoice(invoice_id)
            return {"success": True, "action": action_norm, "invoice": invoice}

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

        elif action_norm == InvoiceAction.CREATE_INVOICE:
            if not customer_name or not items:
                return {
                    "success": False,
                    "error": "Arguments 'customer_name' and non-empty 'items' are required for 'create_invoice'.",
                }
            invoice = await erp_client.create_invoice(
                customer_name=customer_name,
                customer_email=customer_email,
                items=items,
                status=status or "unpaid",
                source="erp",
            )
            return {"success": True, "action": action_norm, "invoice": invoice}

        elif action_norm in (InvoiceAction.MARK_PAID, InvoiceAction.UPDATE_STATUS):
            if invoice_id is None:
                return {"success": False, "error": f"Argument 'invoice_id' is required for '{action_norm}'."}
            target_status = "paid" if action_norm == InvoiceAction.MARK_PAID else (status or "").strip().lower()
            if not target_status:
                return {"success": False, "error": "Argument 'status' is required for 'update_status'."}
            updated = await erp_client.update_invoice_status(invoice_id, status=target_status)
            return {"success": True, "action": action_norm, "invoice": updated}

        elif action_norm == InvoiceAction.UNPAID_INVOICES:
            invoices = await erp_client.get_invoices()
            filtered = [
                inv
                for inv in invoices
                if (inv.get("status") or inv.get("payment_status") or "").strip().lower() == "unpaid"
            ]
            total_val = sum(float(inv.get("total_amount", 0)) for inv in filtered)
            return {
                "success": True,
                "action": action_norm,
                "status": "unpaid",
                "count": len(filtered),
                "total_value": round(total_val, 2),
                "invoices": filtered,
            }

        elif action_norm == InvoiceAction.FILTER_BY_STATUS:
            if not status:
                return {
                    "success": False,
                    "error": "Argument 'status' (e.g., 'paid' or 'unpaid') is required for action 'filter_by_status'.",
                }
            target_status = status.strip().lower()
            invoices = await erp_client.get_invoices()
            filtered = [
                inv
                for inv in invoices
                if (inv.get("status") or inv.get("payment_status") or "").strip().lower() == target_status
            ]
            if not filtered:
                return {
                    "success": False,
                    "action": action_norm,
                    "error": f"No invoices found with status '{target_status}'.",
                }
            total_val = sum(float(inv.get("total_amount", 0)) for inv in filtered)
            return {
                "success": True,
                "action": action_norm,
                "status": target_status,
                "count": len(filtered),
                "total_value": round(total_val, 2),
                "invoices": filtered,
            }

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
