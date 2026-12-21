from decimal import Decimal
import os

import requests
from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Request,
    status,
    UploadFile,
    File,
    Form,
)
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core.dependencies import require_admin
from app.database import get_db
from app.models.invoice_item import InvoiceItem
from app.models.user import User
from app.schemas.product import (
    ProductCreate,
    ProductUpdate,
    ProductResponse,
)
from app.services import (
    product_service,
    supplier_service,
    product_image_service,
)


router = APIRouter(
    prefix="/products",
    tags=["Products"]
)


def _mcp_base_url() -> str:
    raw = (os.getenv("MCP_SERVER_URL") or os.getenv("MCP_SERVICE_URL") or "").strip()
    if not raw:
        return ""
    if raw.endswith("/mcp"):
        return raw[:-4].rstrip("/")
    return raw.rstrip("/")


def _send_mcp_product_event(
    event: str,
    product_id: int,
    shopify_product_id: str | None = None,
) -> None:
    """Best-effort notification to MCP server when an ERP product changes."""
    base = _mcp_base_url()
    if not base:
        return
    try:
        payload = {"event": event, "product_id": product_id}
        if shopify_product_id:
            payload["shopify_product_id"] = str(shopify_product_id)
        requests.post(
            f"{base}/internal/erp-event",
            json=payload,
            timeout=3,
        )
    except Exception:
        pass


def _schedule_shopify_sync(
    background_tasks: BackgroundTasks,
    request: Request,
    event: str,
    product_id: int,
    shopify_product_id: str | None = None,
) -> None:
    """Trigger background ERP -> Shopify sync unless the write came from Shopify sync."""
    if os.getenv("TESTING") == "True":
        return
    if (request.headers.get("X-Sync-Origin") or "").strip().lower() == "shopify":
        return
    if not _mcp_base_url():
        return
    background_tasks.add_task(_send_mcp_product_event, event, product_id, shopify_product_id)


def _build_product_response(db: Session, product) -> dict:
    thumbnail_url = product_image_service.get_thumbnail_url(db, product.id)
    return {
        "id": product.id,
        "name": product.name,
        "description": product.description,
        "category": product.category,
        "quantity": product.quantity,
        "purchase_price": product.purchase_price,
        "retail_price": product.retail_price,
        "discount": product.discount,
        "sale_price": product.sale_price,
        "supplier_id": product.supplier_id,
        "barcode": getattr(product, "barcode", None),
        "sku": getattr(product, "sku", None),
        "shopify_product_id": getattr(product, "shopify_product_id", None),
        "shopify_variant_id": getattr(product, "shopify_variant_id", None),
        "shopify_inventory_item_id": getattr(product, "shopify_inventory_item_id", None),
        "thumbnail_url": thumbnail_url,
    }


def _validate_product_fields(
    *,
    quantity: int | None,
    purchase_price: Decimal | None,
    retail_price: Decimal | None,
    discount: Decimal | None,
    sale_price: Decimal | None,
    supplier_id: int | None,
    db: Session,
) -> None:
    if supplier_id is not None and not supplier_service.get_supplier(db, supplier_id):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Supplier not found")
    if quantity is not None and quantity < 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Quantity cannot be negative")
    if purchase_price is not None and purchase_price < 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Purchase price cannot be negative")
    if retail_price is not None and retail_price < 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Retail price cannot be negative")
    if discount is not None and (discount < 0 or discount > 100):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Discount must be between 0 and 100")
    if sale_price is not None and sale_price < 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Sale price cannot be negative")


@router.post(
    "",
    response_model=ProductResponse,
    status_code=status.HTTP_201_CREATED
)
async def create_product(
    request: Request,
    background_tasks: BackgroundTasks,
    name: str = Form(...),
    category: str | None = Form(None),
    description: str | None = Form(None),
    quantity: int = Form(0),
    purchase_price: Decimal = Form(...),
    retail_price: Decimal = Form(...),
    discount: Decimal = Form(0),
    sale_price: Decimal = Form(...),
    supplier_id: int | None = Form(None),
    barcode: str | None = Form(None),
    sku: str | None = Form(None),
    shopify_product_id: int | None = Form(None),
    shopify_variant_id: int | None = Form(None),
    shopify_inventory_item_id: int | None = Form(None),
    image: UploadFile | None = File(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    _validate_product_fields(
        quantity=quantity,
        purchase_price=purchase_price,
        retail_price=retail_price,
        discount=discount,
        sale_price=sale_price,
        supplier_id=supplier_id,
        db=db,
    )

    product_data = ProductCreate(
        name=name,
        category=category,
        description=description,
        quantity=quantity,
        purchase_price=purchase_price,
        retail_price=retail_price,
        discount=discount,
        sale_price=sale_price,
        supplier_id=supplier_id,
        barcode=barcode,
        sku=sku,
        shopify_product_id=shopify_product_id,
        shopify_variant_id=shopify_variant_id,
        shopify_inventory_item_id=shopify_inventory_item_id,
    )
    product = product_service.create_product(db, product_data)

    if image:
        if image.content_type not in ("image/jpeg", "image/png", "image/webp"):
            product_service.delete_product(db, product)
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Only JPEG, PNG and WebP images are allowed",
            )
        image_data = await image.read()
        try:
            product_image_service.save_product_image(
                db=db,
                product_id=product.id,
                image_data=image_data,
                mime_type=image.content_type,
            )
        except ValueError as e:
            product_service.delete_product(db, product)
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

    _schedule_shopify_sync(background_tasks, request, "product.created", product.id)
    return _build_product_response(db, product)


@router.get(
    "",
    response_model=list[ProductResponse]
)
def get_products(
    db: Session = Depends(get_db),
):
    products = product_service.get_products(db)
    return [_build_product_response(db, product) for product in products]


@router.get(
    "/{product_id}",
    response_model=ProductResponse
)
def get_product(
    product_id: int,
    db: Session = Depends(get_db),
):
    product = product_service.get_product(db, product_id)
    if not product:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")
    return _build_product_response(db, product)


@router.put(
    "/{product_id}",
    response_model=ProductResponse
)
async def update_product(
    product_id: int,
    request: Request,
    background_tasks: BackgroundTasks,
    name: str | None = Form(None),
    category: str | None = Form(None),
    description: str | None = Form(None),
    quantity: int | None = Form(None),
    purchase_price: Decimal | None = Form(None),
    retail_price: Decimal | None = Form(None),
    discount: Decimal | None = Form(None),
    sale_price: Decimal | None = Form(None),
    supplier_id: int | None = Form(None),
    barcode: str | None = Form(None),
    sku: str | None = Form(None),
    shopify_product_id: int | None = Form(None),
    shopify_variant_id: int | None = Form(None),
    shopify_inventory_item_id: int | None = Form(None),
    image: UploadFile | None = File(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    product = product_service.get_product(db, product_id)
    if not product:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")

    _validate_product_fields(
        quantity=quantity,
        purchase_price=purchase_price,
        retail_price=retail_price,
        discount=discount,
        sale_price=sale_price,
        supplier_id=supplier_id,
        db=db,
    )

    update_kwargs = {}
    candidate_fields = {
        "name": name,
        "category": category,
        "description": description,
        "quantity": quantity,
        "purchase_price": purchase_price,
        "retail_price": retail_price,
        "discount": discount,
        "sale_price": sale_price,
        "supplier_id": supplier_id,
        "barcode": barcode,
        "sku": sku,
        "shopify_product_id": shopify_product_id,
        "shopify_variant_id": shopify_variant_id,
        "shopify_inventory_item_id": shopify_inventory_item_id,
    }
    for key, val in candidate_fields.items():
        if val is not None:
            update_kwargs[key] = val

    product_data = ProductUpdate(**update_kwargs)
    product = product_service.update_product(db, product, product_data)

    if image:
        if image.content_type not in ("image/jpeg", "image/png", "image/webp"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Only JPEG, PNG and WebP images are allowed",
            )
        image_data = await image.read()
        try:
            product_image_service.save_product_image(
                db=db,
                product_id=product.id,
                image_data=image_data,
                mime_type=image.content_type,
            )
        except ValueError as e:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

    _schedule_shopify_sync(background_tasks, request, "product.updated", product.id)
    return _build_product_response(db, product)


@router.delete(
    "/{product_id}",
    status_code=status.HTTP_204_NO_CONTENT
)
def delete_product(
    product_id: int,
    request: Request,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    product = product_service.get_product(db, product_id)
    if not product:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")

    has_invoices = (
        db.query(InvoiceItem)
        .filter(InvoiceItem.product_id == product_id)
        .first()
        is not None
    )
    if has_invoices:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot delete product referenced by existing invoices; set quantity to 0 instead.",
        )

    shopify_product_id = getattr(product, "shopify_product_id", None)
    product_service.delete_product(db, product)
    _schedule_shopify_sync(
        background_tasks,
        request,
        "product.deleted",
        product_id,
        shopify_product_id=shopify_product_id,
    )
    return None


@router.post(
    "/{product_id}/images",
    status_code=status.HTTP_201_CREATED
)
async def upload_product_image(
    product_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    product = product_service.get_product(db, product_id)
    if not product:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")

    if file.content_type not in ("image/jpeg", "image/png", "image/webp"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only JPEG, PNG and WebP images are allowed",
        )

    image_data = await file.read()
    try:
        full_image, thumbnail_image = product_image_service.save_product_image(
            db=db,
            product_id=product_id,
            image_data=image_data,
            mime_type=file.content_type,
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

    return {
        "message": "Product image uploaded successfully",
        "product_id": product_id,
        "full_image_url": f"/products/{product_id}/images/{full_image.id}",
        "thumbnail_url": f"/products/{product_id}/images/{thumbnail_image.id}",
        "full_image_id": full_image.id,
        "thumbnail_image_id": thumbnail_image.id,
        "full_image_size": full_image.file_size,
        "thumbnail_image_size": thumbnail_image.file_size,
        "mime_type": full_image.mime_type,
    }


@router.get("/{product_id}/images/{image_id}")
def get_product_image(
    product_id: int,
    image_id: int,
    db: Session = Depends(get_db),
):
    image = product_image_service.get_product_image(db, product_id, image_id)
    if not image:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product image not found")
    return Response(content=image.data, media_type=image.mime_type)
