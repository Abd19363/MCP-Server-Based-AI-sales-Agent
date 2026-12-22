from sqlalchemy import BigInteger, Boolean, String, Integer, Numeric, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class Product(Base):

    __tablename__ = "products"

    id: Mapped[int] = mapped_column(
        primary_key=True,
        index=True
    )

    name: Mapped[str] = mapped_column(
        String(150),
        nullable=False
    )

    is_archived: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default="false",
        nullable=False,
    )

    category: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True
    )

    description: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True
    )

    quantity: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0
    )

    purchase_price: Mapped[float] = mapped_column(
        Numeric(12, 2),
        nullable=False
    )

    retail_price: Mapped[float] = mapped_column(
        Numeric(12, 2),
        nullable=False
    )

    discount: Mapped[float] = mapped_column(
        Numeric(5, 2),
        nullable=False,
        default=0
    )

    sale_price: Mapped[float] = mapped_column(
        Numeric(12, 2),
        nullable=False
    )

    supplier_id: Mapped[int | None] = mapped_column(
        ForeignKey("suppliers.id"),
        nullable=True
    )

    barcode: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True
    )

    sku: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
        index=True
    )

    shopify_product_id: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
        index=True
    )

    shopify_variant_id: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
        index=True
    )

    shopify_inventory_item_id: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True
    )

    supplier = relationship(
        "Supplier"
    )

    images = relationship(
        "ProductImage",
        back_populates="product",
        cascade="all, delete-orphan"
    )
