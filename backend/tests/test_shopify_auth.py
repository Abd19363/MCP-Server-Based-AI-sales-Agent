"""Focused tests for Shopify App Bridge ID token authentication and /api/chat protection."""

from datetime import datetime, timedelta, timezone
from jose import jwt
import pytest

from app.core.security import create_access_token
from app.core.shopify_auth import ShopifySessionPrincipal, verify_shopify_id_token


SHOPIFY_CLIENT_ID = "test_shopify_client_id"
SHOPIFY_CLIENT_SECRET = "test_shopify_client_secret_value"
SHOPIFY_SHOP = "my-dev-store.myshopify.com"


def _make_shopify_token(
    *,
    secret: str = SHOPIFY_CLIENT_SECRET,
    aud: str = SHOPIFY_CLIENT_ID,
    shop: str = SHOPIFY_SHOP,
    exp_delta: timedelta = timedelta(minutes=5),
    nbf_delta: timedelta = timedelta(seconds=-5),
) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "iss": f"https://{shop}/admin",
        "dest": f"https://{shop}",
        "aud": aud,
        "sub": "1234567890",
        "exp": int((now + exp_delta).timestamp()),
        "nbf": int((now + nbf_delta).timestamp()),
        "iat": int(now.timestamp()),
    }
    return jwt.encode(payload, secret, algorithm="HS256")


@pytest.fixture
def shopify_env(monkeypatch):
    monkeypatch.setenv("SHOPIFY_CLIENT_ID", SHOPIFY_CLIENT_ID)
    monkeypatch.setenv("SHOPIFY_CLIENT_SECRET", SHOPIFY_CLIENT_SECRET)
    monkeypatch.setenv("SHOPIFY_SHOP", SHOPIFY_SHOP)


def test_valid_shopify_id_token(shopify_env):
    token = _make_shopify_token()
    principal = verify_shopify_id_token(token)
    assert isinstance(principal, ShopifySessionPrincipal)
    assert principal.shop == SHOPIFY_SHOP
    assert principal.sub == "1234567890"
    assert principal.auth_type == "shopify"


def test_invalid_signature_rejected(shopify_env):
    token = _make_shopify_token(secret="wrong_secret")
    with pytest.raises(Exception) as exc_info:
        verify_shopify_id_token(token)
    assert exc_info.value.status_code == 401


def test_expired_token_rejected(shopify_env):
    token = _make_shopify_token(exp_delta=timedelta(minutes=-5))
    with pytest.raises(Exception) as exc_info:
        verify_shopify_id_token(token)
    assert exc_info.value.status_code == 401


def test_incorrect_audience_rejected(shopify_env):
    token = _make_shopify_token(aud="wrong_client_id")
    with pytest.raises(Exception) as exc_info:
        verify_shopify_id_token(token)
    assert exc_info.value.status_code == 401


def test_incorrect_shop_domain_rejected(shopify_env):
    token = _make_shopify_token(shop="evil-store.myshopify.com")
    with pytest.raises(Exception) as exc_info:
        verify_shopify_id_token(token)
    assert exc_info.value.status_code == 401


def test_chat_missing_authorization_rejected(client, shopify_env):
    resp = client.post("/api/chat", json={"message": "hello"})
    assert resp.status_code == 401


def test_chat_valid_erp_jwt_accepted(client, admin_token, shopify_env):
    resp = client.post(
        "/api/chat",
        json={"message": ""},
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert resp.status_code == 200


def test_chat_valid_shopify_token_accepted(client, shopify_env):
    shopify_token = _make_shopify_token()
    resp = client.post(
        "/api/chat",
        json={"message": ""},
        headers={"Authorization": f"Bearer {shopify_token}"},
    )
    assert resp.status_code == 200
