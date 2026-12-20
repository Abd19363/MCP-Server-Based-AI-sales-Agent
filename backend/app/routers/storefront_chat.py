"""Public customer-facing Shopify storefront AI Sales Agent router."""

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from app.services.storefront_ai_service import handle_storefront_chat

router = APIRouter(prefix="/api/storefront", tags=["Storefront AI"])


class StorefrontChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=1000)


@router.post("/chat", response_model=dict)
async def storefront_chat_endpoint(payload: StorefrontChatRequest):
    """Handle public customer shopping queries using only allowlisted Shopify product data."""
    try:
        return await handle_storefront_chat(payload.message)
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        )
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unable to retrieve storefront products right now.",
        )

