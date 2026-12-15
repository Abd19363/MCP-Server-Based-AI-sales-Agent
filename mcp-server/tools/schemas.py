"""Pydantic schemas and action enumerations for ERP MCP Tools."""

from enum import Enum


class InventoryAction(str, Enum):
    """Allowed actions for the inventory tool."""

    LIST_PRODUCTS = "list_products"
    GET_PRODUCT = "get_product"
    CHECK_LOW_STOCK = "check_low_stock"
    SEARCH_PRODUCTS = "search_products"


class InvoiceAction(str, Enum):
    """Allowed actions for the invoice tool."""

    LIST_INVOICES = "list_invoices"
    GET_INVOICE = "get_invoice"
    GET_INVOICE_PDF_URL = "get_invoice_pdf_url"
    UNPAID_INVOICES = "unpaid_invoices"
    FILTER_BY_STATUS = "filter_by_status"
    CREATE_INVOICE = "create_invoice"
    MARK_PAID = "mark_paid"
    UPDATE_STATUS = "update_status"


class SupplierAction(str, Enum):
    """Allowed actions for the supplier tool."""

    LIST_SUPPLIERS = "list_suppliers"
    GET_SUPPLIER = "get_supplier"
    GET_SUPPLIER_PRODUCTS = "get_supplier_products"


class CustomerAction(str, Enum):
    """Allowed actions for the customer tool."""

    LIST_CUSTOMERS = "list_customers"
    GET_CUSTOMER_HISTORY = "get_customer_history"


class AnalyticsAction(str, Enum):
    """Allowed actions for the sales analytics tool."""

    GET_SALES_SUMMARY = "get_sales_summary"
    GET_TOP_SELLING_PRODUCTS = "get_top_selling_products"


class ShopifyAction(str, Enum):
    """Allowed actions for the Shopify store tool."""

    LIST_PRODUCTS = "list_products"
    GET_PRODUCT = "get_product"
    SEARCH_PRODUCTS = "search_products"
    CHECK_STOCK = "check_stock"
