"""add commerce bridge fields to products, invoices, and customer_profiles

Revision ID: c1f2e3d4a5b6
Revises: a8bc076760ca
Create Date: 2026-12-11 18:45:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "c1f2e3d4a5b6"
down_revision: Union[str, Sequence[str], None] = "a8bc076760ca"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add SKU/Shopify tracking columns and customer_profiles table."""
    op.add_column("products", sa.Column("sku", sa.String(length=100), nullable=True))
    op.add_column("products", sa.Column("shopify_product_id", sa.BigInteger(), nullable=True))
    op.add_column("products", sa.Column("shopify_variant_id", sa.BigInteger(), nullable=True))
    op.add_column("products", sa.Column("shopify_inventory_item_id", sa.BigInteger(), nullable=True))

    op.create_index("ix_products_sku", "products", ["sku"], unique=False)
    op.create_index("ix_products_shopify_product_id", "products", ["shopify_product_id"], unique=False)
    op.create_index("ix_products_shopify_variant_id", "products", ["shopify_variant_id"], unique=False)

    op.add_column("invoices", sa.Column("shopify_draft_order_id", sa.BigInteger(), nullable=True))
    op.add_column("invoices", sa.Column("shopify_order_id", sa.BigInteger(), nullable=True))
    op.add_column("invoices", sa.Column("checkout_url", sa.String(length=500), nullable=True))
    op.add_column(
        "invoices",
        sa.Column("source", sa.String(length=50), server_default="erp", nullable=False),
    )

    op.create_index("ix_invoices_shopify_draft_order_id", "invoices", ["shopify_draft_order_id"], unique=False)
    op.create_index("ix_invoices_shopify_order_id", "invoices", ["shopify_order_id"], unique=False)

    op.create_table(
        "customer_profiles",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("customer_id", sa.String(length=50), nullable=False),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("address1", sa.String(length=255), nullable=False),
        sa.Column("city", sa.String(length=100), nullable=False),
        sa.Column("province", sa.String(length=50), nullable=False),
        sa.Column("zip", sa.String(length=30), nullable=False),
        sa.Column("country", sa.String(length=50), nullable=False),
        sa.Column("is_default", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("customer_id"),
    )
    op.create_index("ix_customer_profiles_id", "customer_profiles", ["id"], unique=False)
    op.create_index("ix_customer_profiles_customer_id", "customer_profiles", ["customer_id"], unique=True)
    op.create_index("ix_customer_profiles_email", "customer_profiles", ["email"], unique=False)


def downgrade() -> None:
    """Revert commerce bridge columns and customer_profiles table."""
    op.drop_index("ix_customer_profiles_email", table_name="customer_profiles")
    op.drop_index("ix_customer_profiles_customer_id", table_name="customer_profiles")
    op.drop_index("ix_customer_profiles_id", table_name="customer_profiles")
    op.drop_table("customer_profiles")

    op.drop_index("ix_invoices_shopify_order_id", table_name="invoices")
    op.drop_index("ix_invoices_shopify_draft_order_id", table_name="invoices")
    op.drop_column("invoices", "source")
    op.drop_column("invoices", "checkout_url")
    op.drop_column("invoices", "shopify_order_id")
    op.drop_column("invoices", "shopify_draft_order_id")

    op.drop_index("ix_products_shopify_variant_id", table_name="products")
    op.drop_index("ix_products_shopify_product_id", table_name="products")
    op.drop_index("ix_products_sku", table_name="products")
    op.drop_column("products", "shopify_inventory_item_id")
    op.drop_column("products", "shopify_variant_id")
    op.drop_column("products", "shopify_product_id")
    op.drop_column("products", "sku")
