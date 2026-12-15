from decimal import Decimal

from pydantic import BaseModel, Field, ConfigDict


class ProductCreate(BaseModel):

    name: str = Field(
        min_length=1,
        max_length=150
    )

    category: str | None = Field(
        default=None,
        max_length=100
    )

    description: str | None = Field(
        default=None,
        max_length=500
    )

    quantity: int = Field(
        default=0,
        ge=0
    )

    purchase_price: Decimal = Field(
        ge=0
    )

    retail_price: Decimal = Field(
        ge=0
    )

    discount: Decimal = Field(
        default=Decimal("0"),
        ge=0,
        le=100
    )

    sale_price: Decimal = Field(
        ge=0
    )

    supplier_id: int | None = None

    barcode: str | None = Field(default=None, max_length=100)
    sku: str | None = Field(default=None, max_length=100)
    shopify_product_id: int | None = None
    shopify_variant_id: int | None = None
    shopify_inventory_item_id: int | None = None


class ProductUpdate(BaseModel):

    name: str | None = Field(
        default=None,
        min_length=1,
        max_length=150
    )

    category: str | None = Field(
        default=None,
        max_length=100
    )

    description: str | None = Field(
        default=None,
        max_length=500
    )

    quantity: int | None = Field(
        default=None,
        ge=0
    )

    purchase_price: Decimal | None = Field(
        default=None,
        ge=0
    )

    retail_price: Decimal | None = Field(
        default=None,
        ge=0
    )

    discount: Decimal | None = Field(
        default=None,
        ge=0,
        le=100
    )

    sale_price: Decimal | None = Field(
        default=None,
        ge=0
    )

    supplier_id: int | None = None

    barcode: str | None = Field(default=None, max_length=100)
    sku: str | None = Field(default=None, max_length=100)
    shopify_product_id: int | None = None
    shopify_variant_id: int | None = None
    shopify_inventory_item_id: int | None = None


class ProductResponse(BaseModel):

    id: int
    name: str
    category: str | None = None
    description: str | None = None

    quantity: int

    purchase_price: Decimal
    retail_price: Decimal
    discount: Decimal
    sale_price: Decimal

    supplier_id: int | None = None
    barcode: str | None = None
    sku: str | None = None
    shopify_product_id: int | None = None
    shopify_variant_id: int | None = None
    shopify_inventory_item_id: int | None = None

    thumbnail_url: str | None = None

    model_config = ConfigDict(
        from_attributes=True
    )
