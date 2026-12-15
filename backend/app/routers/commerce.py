"""Agentic Commerce Bridge endpoints on the ERP backend.

Provides:
- `/inventory` and `/inventory/{sku}/reserve` (matching the Commerce Bridge contract)
- `/customer/profile` (GET/PUT/POST) backed by `customer_profiles`
- `/webhooks/shopify` forwarding to the MCP Server webhook handler
"""

import os
from typing import Any, Dict

import requests
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy.orm import Session

from app.core.dependencies import require_sales_manager
from app.database import get_db
from app.models.customer_profile import CustomerProfile
from app.models.product import Product
from app.models.user import User
from app.schemas.customer import CustomerProfileResponse, CustomerProfileUpsert

router = APIRouter(tags=["Commerce Bridge"])


def _default_profile_dict() -> Dict[str, Any]:
    return {
        "customer_id": os.getenv("DEFAULT_CUSTOMER_ID", "CUST-9921"),
        "name": os.getenv("DEFAULT_CUSTOMER_NAME", "Student Tester"),
        "email": os.getenv("DEFAULT_CUSTOMER_EMAIL", "student.tester@example.com"),
        "shipping_address": {
            "address1": os.getenv("DEFAULT_SHIPPING_ADDRESS1", "123 Agentic Way"),
            "city": os.getenv("DEFAULT_SHIPPING_CITY", "San Francisco"),
            "province": os.getenv("DEFAULT_SHIPPING_PROVINCE", "CA"),
            "zip": os.getenv("DEFAULT_SHIPPING_ZIP", "94103"),
            "country": os.getenv("DEFAULT_SHIPPING_COUNTRY", "US"),
        },
        "is_default": True,
    }


def _profile_to_dict(p: CustomerProfile) -> Dict[str, Any]:
    return {
        "customer_id": p.customer_id,
        "name": p.name,
        "email": p.email,
        "shipping_address": {
            "address1": p.address1,
            "city": p.city,
            "province": p.province,
            "zip": p.zip,
            "country": p.country,
        },
        "is_default": p.is_default,
    }


def _resolve_product_by_identifier(db: Session, sku_or_id: str) -> Product | None:
    """Resolve an ERP Product by SKU, barcode, ERP-<id>, numeric ID, or exact name."""
    raw = (sku_or_id or "").strip()
    if not raw:
        return None

    # Exact SKU / barcode match (case-insensitive)
    products = db.query(Product).all()
    raw_lower = raw.lower()
    for p in products:
        if (p.sku or "").strip().lower() == raw_lower:
            return p
        if (p.barcode or "").strip().lower() == raw_lower:
            return p

    # ERP-<id> or numeric id
    pid: int | None = None
    if raw.isdigit():
        pid = int(raw)
    elif raw.upper().startswith("ERP-") and raw[4:].isdigit():
        pid = int(raw[4:])
    if pid is not None:
        return db.query(Product).filter(Product.id == pid).first()

    # Exact title match fallback
    for p in products:
        if (p.name or "").strip().lower() == raw_lower:
            return p
    return None


@router.get("/inventory")
def get_warehouse_inventory(db: Session = Depends(get_db)) -> Dict[str, Dict[str, Any]]:
    """Expose ERP products keyed by SKU for MCP Resource & Commerce Bridge sync."""
    products = db.query(Product).order_by(Product.id).all()
    inventory: Dict[str, Dict[str, Any]] = {}
    for p in products:
        sku = (p.sku or p.barcode or f"ERP-{p.id}").strip()
        inventory[sku] = {
            "sku": sku,
            "product_id": p.id,
            "name": p.name,
            "stock": int(p.quantity),
            "price": float(p.sale_price),
            "retail_price": float(p.retail_price),
            "desc": p.description or "",
            "category": p.category or "",
            "shopify_product_id": p.shopify_product_id,
            "shopify_variant_id": p.shopify_variant_id,
            "shopify_inventory_item_id": p.shopify_inventory_item_id,
        }
    return inventory


@router.post("/inventory/{sku}/reserve")
def reserve_inventory_stock(
    sku: str,
    qty: int = Query(1, gt=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_sales_manager),
) -> Dict[str, Any]:
    """Atomically validate and deduct warehouse stock for a product identifier."""
    product = _resolve_product_by_identifier(db, sku)
    if not product or product.quantity < qty:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Inventory mismatch or out of stock.",
        )

    product.quantity -= qty
    db.commit()
    db.refresh(product)
    return {
        "status": "reserved",
        "sku": product.sku or sku,
        "product_id": product.id,
        "remaining": product.quantity,
    }


@router.get("/customer/profile", response_model=CustomerProfileResponse)
def get_customer_profile(
    query: str | None = Query(None, description="Optional customer_id, email, or name"),
    db: Session = Depends(get_db),
):
    """Retrieve saved customer shipping & billing coordinates for conversational checkout."""
    profiles = db.query(CustomerProfile).all()
    if query and profiles:
        q = query.strip().lower()
        for prof in profiles:
            if (
                q in prof.customer_id.lower()
                or q in prof.email.lower()
                or q in prof.name.lower()
            ):
                return _profile_to_dict(prof)

    default_prof = (
        db.query(CustomerProfile)
        .filter(CustomerProfile.is_default.is_(True))
        .first()
    )
    if default_prof:
        return _profile_to_dict(default_prof)

    if profiles:
        return _profile_to_dict(profiles[0])

    # Auto-seed static default profile so fresh databases match starter kit immediately
    defaults = _default_profile_dict()
    addr = defaults["shipping_address"]
    seeded = CustomerProfile(
        customer_id=defaults["customer_id"],
        name=defaults["name"],
        email=defaults["email"],
        address1=addr["address1"],
        city=addr["city"],
        province=addr["province"],
        zip=addr["zip"],
        country=addr["country"],
        is_default=True,
    )
    db.add(seeded)
    db.commit()
    db.refresh(seeded)
    return _profile_to_dict(seeded)


@router.put("/customer/profile", response_model=CustomerProfileResponse)
@router.post("/customer/profile", response_model=CustomerProfileResponse)
def upsert_customer_profile(
    payload: CustomerProfileUpsert,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_sales_manager),
):
    """Create or update a preconfigured customer checkout profile."""
    if payload.is_default:
        db.query(CustomerProfile).update({CustomerProfile.is_default: False})

    existing = (
        db.query(CustomerProfile)
        .filter(CustomerProfile.customer_id == payload.customer_id)
        .first()
    )
    if existing:
        existing.name = payload.name
        existing.email = payload.email
        existing.address1 = payload.shipping_address.address1
        existing.city = payload.shipping_address.city
        existing.province = payload.shipping_address.province
        existing.zip = payload.shipping_address.zip
        existing.country = payload.shipping_address.country
        existing.is_default = payload.is_default
        db.commit()
        db.refresh(existing)
        return _profile_to_dict(existing)

    created = CustomerProfile(
        customer_id=payload.customer_id,
        name=payload.name,
        email=payload.email,
        address1=payload.shipping_address.address1,
        city=payload.shipping_address.city,
        province=payload.shipping_address.province,
        zip=payload.shipping_address.zip,
        country=payload.shipping_address.country,
        is_default=payload.is_default,
    )
    db.add(created)
    db.commit()
    db.refresh(created)
    return _profile_to_dict(created)


def _mcp_webhook_target() -> str:
    raw = (os.getenv("MCP_SERVER_URL") or os.getenv("MCP_SERVICE_URL") or "http://127.0.0.1:8001/mcp").strip()
    base = raw[:-4].rstrip("/") if raw.endswith("/mcp") else raw.rstrip("/")
    return f"{base}/webhooks/shopify"


@router.post("/webhooks/shopify")
async def forward_shopify_webhook(request: Request):
    """Forward Shopify webhooks received on ERP port to the MCP bridge server."""
    raw_body = await request.body()
    headers = {
        "Content-Type": request.headers.get("Content-Type", "application/json"),
        "X-Shopify-Topic": request.headers.get("X-Shopify-Topic", ""),
        "X-Shopify-Hmac-Sha256": request.headers.get("X-Shopify-Hmac-Sha256", ""),
    }
    try:
        resp = requests.post(_mcp_webhook_target(), data=raw_body, headers=headers, timeout=15)
        return Response(
            content=resp.content,
            status_code=resp.status_code,
            media_type=resp.headers.get("content-type", "application/json"),
        )
    except requests.RequestException as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to forward Shopify webhook to MCP Server: {exc}",
        )
