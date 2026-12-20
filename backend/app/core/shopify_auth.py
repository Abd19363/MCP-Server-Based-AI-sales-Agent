"""Shopify Embedded App ID Token (Session Token) verification."""

from dataclasses import dataclass
import os
from urllib.parse import urlparse

from fastapi import Depends, Header, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials
from jose import JWTError, jwt
from sqlalchemy.orm import Session

from app.core.dependencies import (
    _service_principal_if_authorized,
    security_scheme,
)
from app.core.security import ALGORITHM, SECRET_KEY
from app.database import get_db
from app.models.user import User


@dataclass(frozen=True)
class ShopifySessionPrincipal:
    """Represents a verified Shopify embedded-app user (non-ERP)."""

    shop: str
    sub: str
    dest: str
    iss: str
    auth_type: str = "shopify"


def _normalize_shop_domain(value: str | None) -> str:
    """Extract and normalize a Shopify shop hostname from a domain or URL."""
    raw = (value or "").strip().lower()
    if not raw:
        return ""
    if "://" in raw:
        parsed = urlparse(raw)
        return (parsed.hostname or "").lower()
    return raw.split("/")[0].strip().lower()


def verify_shopify_id_token(token: str) -> ShopifySessionPrincipal:
    """Verify a Shopify App Bridge HS256 ID token against configured credentials."""
    client_id = (os.getenv("SHOPIFY_CLIENT_ID") or "").strip()
    client_secret = (os.getenv("SHOPIFY_CLIENT_SECRET") or "").strip()
    expected_shop = _normalize_shop_domain(os.getenv("SHOPIFY_SHOP"))

    if not client_id or not client_secret or not expected_shop:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Shopify authentication is not configured",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        payload = jwt.decode(
            token,
            client_secret,
            algorithms=["HS256"],
            audience=client_id,
            options={
                "verify_signature": True,
                "verify_exp": True,
                "verify_nbf": True,
                "verify_aud": True,
                "require_exp": True,
            },
        )
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired Shopify ID token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    dest = str(payload.get("dest") or "").strip()
    iss = str(payload.get("iss") or "").strip()
    sub = str(payload.get("sub") or "").strip()

    dest_shop = _normalize_shop_domain(dest)
    iss_shop = _normalize_shop_domain(iss)

    if not dest_shop or not iss_shop or dest_shop != expected_shop or iss_shop != expected_shop:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Shopify token shop mismatch",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return ShopifySessionPrincipal(
        shop=dest_shop,
        sub=sub,
        dest=dest,
        iss=iss,
    )


def get_chat_principal(
    credentials: HTTPAuthorizationCredentials | None = Depends(security_scheme),
    x_service_api_key: str | None = Header(default=None, alias="X-Service-Api-Key"),
    db: Session = Depends(get_db),
) -> User | ShopifySessionPrincipal:
    """Authenticate either an internal service, an ERP JWT user, or a Shopify embedded user."""
    bearer_token = credentials.credentials if credentials else None

    service_user = _service_principal_if_authorized(bearer_token, x_service_api_key)
    if service_user is not None:
        return service_user

    if not bearer_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # 1. Try existing ERP JWT authentication
    try:
        payload = jwt.decode(bearer_token, SECRET_KEY, algorithms=[ALGORITHM])
        user_id_str = payload.get("sub")
        if user_id_str is not None:
            user_id = int(user_id_str)
            user = db.query(User).filter(User.id == user_id).first()
            if user:
                if not user.is_active:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="User account is inactive",
                    )
                return user
    except (JWTError, ValueError):
        pass

    # 2. Try Shopify App Bridge ID token authentication
    return verify_shopify_id_token(bearer_token)

