from decimal import Decimal

from sqlalchemy.orm import Session

from app.models.invoice import Invoice
from app.models.invoice_item import InvoiceItem
from app.models.product import Product
from app.schemas.invoice import InvoiceCreate, InvoiceUpdate


def _restore_invoice_stock(db: Session, invoice: Invoice) -> None:
    """Restore ERP stock quantities for all line items on an invoice."""
    for item in invoice.items:
        product = (
            db.query(Product)
            .filter(Product.id == item.product_id)
            .first()
        )
        if product:
            product.quantity += item.quantity


def create_invoice(
    db: Session,
    invoice_data: InvoiceCreate
) -> Invoice:

    # Idempotency check for Shopify-linked orders/draft orders
    shopify_order_id = getattr(invoice_data, "shopify_order_id", None)
    if shopify_order_id is not None:
        existing = (
            db.query(Invoice)
            .filter(Invoice.shopify_order_id == shopify_order_id)
            .first()
        )
        if existing:
            return existing

    shopify_draft_order_id = getattr(invoice_data, "shopify_draft_order_id", None)
    if shopify_draft_order_id is not None:
        existing_draft = (
            db.query(Invoice)
            .filter(Invoice.shopify_draft_order_id == shopify_draft_order_id)
            .first()
        )
        if existing_draft:
            return existing_draft

    deduct_stock = getattr(invoice_data, "deduct_stock", True)
    total_amount = Decimal("0.00")
    invoice_items = []

    try:
        for item_data in invoice_data.items:
            product = (
                db.query(Product)
                .filter(Product.id == item_data.product_id)
                .first()
            )
            if not product:
                raise ValueError(f"Product {item_data.product_id} not found")

            if deduct_stock and product.quantity < item_data.quantity:
                raise ValueError(
                    f"Insufficient stock for product '{product.name}'. "
                    f"Available: {product.quantity}, requested: {item_data.quantity}"
                )

            unit_price = Decimal(str(product.sale_price))
            subtotal = unit_price * item_data.quantity
            total_amount += subtotal

            invoice_items.append({
                "product": product,
                "quantity": item_data.quantity,
                "unit_price": unit_price,
                "subtotal": subtotal,
            })

        invoice = Invoice(
            customer_name=invoice_data.customer_name,
            customer_email=invoice_data.customer_email,
            total_amount=total_amount,
            status=getattr(invoice_data, "status", "unpaid") or "unpaid",
            shopify_draft_order_id=shopify_draft_order_id,
            shopify_order_id=shopify_order_id,
            checkout_url=getattr(invoice_data, "checkout_url", None),
            source=getattr(invoice_data, "source", "erp") or "erp",
        )
        db.add(invoice)

        for item in invoice_items:
            product = item["product"]
            invoice_item = InvoiceItem(
                invoice=invoice,
                product_id=product.id,
                quantity=item["quantity"],
                unit_price=item["unit_price"],
                subtotal=item["subtotal"],
            )
            db.add(invoice_item)
            if deduct_stock:
                product.quantity -= item["quantity"]

        db.commit()
        db.refresh(invoice)
        return invoice

    except ValueError:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise


def update_invoice(
    db: Session,
    invoice: Invoice,
    invoice_data: InvoiceUpdate | InvoiceCreate
) -> Invoice:

    current_status = (getattr(invoice, "status", "unpaid") or "unpaid").lower()
    if current_status in ("paid", "cancelled", "void"):
        raise PermissionError(
            f"{current_status.capitalize()} invoices are read-only and cannot be modified."
        )

    try:
        items_list = getattr(invoice_data, "items", None) or []
        new_status = (getattr(invoice_data, "status", None) or "").strip().lower() or None

        # Status / metadata-only update
        if not items_list:
            if new_status and new_status != current_status:
                if new_status in ("cancelled", "void"):
                    _restore_invoice_stock(db, invoice)
                invoice.status = new_status

            if getattr(invoice_data, "customer_name", None):
                invoice.customer_name = invoice_data.customer_name

            if getattr(invoice_data, "customer_email", None) is not None:
                invoice.customer_email = invoice_data.customer_email

            if getattr(invoice_data, "shopify_draft_order_id", None) is not None:
                invoice.shopify_draft_order_id = invoice_data.shopify_draft_order_id

            if getattr(invoice_data, "shopify_order_id", None) is not None:
                invoice.shopify_order_id = invoice_data.shopify_order_id

            if getattr(invoice_data, "checkout_url", None) is not None:
                invoice.checkout_url = invoice_data.checkout_url

            db.commit()
            db.refresh(invoice)
            return invoice

        # Item replacement: restore old stock first, validate & apply new items
        _restore_invoice_stock(db, invoice)

        total_amount = Decimal("0.00")
        new_items = []

        for item_data in items_list:
            product = (
                db.query(Product)
                .filter(Product.id == item_data.product_id)
                .first()
            )
            if not product:
                raise ValueError(f"Product {item_data.product_id} not found")

            if product.quantity < item_data.quantity:
                raise ValueError(
                    f"Insufficient stock for product '{product.name}'. "
                    f"Available: {product.quantity}, requested: {item_data.quantity}"
                )

            unit_price = Decimal(str(product.sale_price))
            subtotal = unit_price * item_data.quantity
            total_amount += subtotal

            new_items.append({
                "product": product,
                "quantity": item_data.quantity,
                "unit_price": unit_price,
                "subtotal": subtotal,
            })

        if getattr(invoice_data, "customer_name", None):
            invoice.customer_name = invoice_data.customer_name

        if getattr(invoice_data, "customer_email", None) is not None:
            invoice.customer_email = invoice_data.customer_email

        if new_status:
            invoice.status = new_status

        if getattr(invoice_data, "shopify_draft_order_id", None) is not None:
            invoice.shopify_draft_order_id = invoice_data.shopify_draft_order_id

        if getattr(invoice_data, "shopify_order_id", None) is not None:
            invoice.shopify_order_id = invoice_data.shopify_order_id

        if getattr(invoice_data, "checkout_url", None) is not None:
            invoice.checkout_url = invoice_data.checkout_url

        invoice.total_amount = total_amount

        for old_item in list(invoice.items):
            db.delete(old_item)
        db.flush()

        for item in new_items:
            product = item["product"]
            invoice_item = InvoiceItem(
                invoice=invoice,
                product_id=product.id,
                quantity=item["quantity"],
                unit_price=item["unit_price"],
                subtotal=item["subtotal"],
            )
            db.add(invoice_item)
            product.quantity -= item["quantity"]

        if invoice.status in ("cancelled", "void"):
            _restore_invoice_stock(db, invoice)

        db.commit()
        db.refresh(invoice)
        return invoice

    except (ValueError, PermissionError):
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise
