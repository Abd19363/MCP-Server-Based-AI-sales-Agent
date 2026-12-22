from decimal import Decimal

from sqlalchemy.orm import Session

from app.models.product import Product
from app.schemas.product import ProductCreate, ProductUpdate


def calculate_sale_price(
    retail_price: Decimal,
    discount: Decimal
) -> Decimal:

    discount_amount = (
        retail_price * discount / Decimal("100")
    )

    sale_price = retail_price - discount_amount

    return sale_price.quantize(Decimal("0.01"))


def create_product(
    db: Session,
    product_data: ProductCreate
) -> Product:

    sale_price = calculate_sale_price(
        product_data.retail_price,
        product_data.discount
    )

    product = Product(
        name=product_data.name,
        category=product_data.category,
        description=product_data.description,
        quantity=product_data.quantity,
        purchase_price=product_data.purchase_price,
        retail_price=product_data.retail_price,
        discount=product_data.discount,
        sale_price=sale_price,
        supplier_id=product_data.supplier_id,
        barcode=product_data.barcode,
        sku=product_data.sku,
        shopify_product_id=product_data.shopify_product_id,
        shopify_variant_id=product_data.shopify_variant_id,
        shopify_inventory_item_id=product_data.shopify_inventory_item_id,
    )

    db.add(product)
    db.commit()
    db.refresh(product)

    return product


def get_products(
    db: Session
) -> list[Product]:

    return (
        db.query(Product)
        .filter(Product.is_archived.is_(False))
        .order_by(Product.id)
        .all()
    )


def get_product(
    db: Session,
    product_id: int
) -> Product | None:

    return (
        db.query(Product)
        .filter(Product.id == product_id, Product.is_archived.is_(False))
        .first()
    )


def update_product(
    db: Session,
    product: Product,
    product_data: ProductUpdate
) -> Product:

    update_data = product_data.model_dump(
        exclude_unset=True
    )

    for field, value in update_data.items():
        setattr(product, field, value)

    retail_price = product.retail_price
    discount = product.discount

    product.sale_price = calculate_sale_price(
        retail_price,
        discount
    )

    db.commit()
    db.refresh(product)

    return product


def delete_product(
    db: Session,
    product: Product
) -> None:
    from app.models.invoice_item import InvoiceItem

    has_invoices = (
        db.query(InvoiceItem)
        .filter(InvoiceItem.product_id == product.id)
        .first()
        is not None
    )
    if has_invoices:
        product.is_archived = True
        db.commit()
        return

    db.delete(product)
    db.commit()
