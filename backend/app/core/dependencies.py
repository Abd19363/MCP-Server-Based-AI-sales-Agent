import hmac
import os

from fastapi import Depends, Header, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session
from jose import jwt, JWTError

from app.database import get_db
from app.models.user import User, UserRole
from app.core.security import SECRET_KEY, ALGORITHM

security_scheme = HTTPBearer(auto_error=False)


def _service_principal_if_authorized(
    bearer_token: str | None,
    service_header: str | None,
) -> User | None:
    """Authenticate internal services (e.g. MCP Server) via a shared Service API Key."""
    configured_key = (os.getenv("ERP_SERVICE_API_KEY") or "").strip()
    if not configured_key:
        return None

    candidate = (service_header or bearer_token or "").strip()
    if candidate and hmac.compare_digest(candidate, configured_key):
        return User(
            id=0,
            username="mcp-service",
            email="mcp-service@internal.local",
            password_hash="",
            role=UserRole.ADMIN.value,
            is_active=True,
        )
    return None


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(security_scheme),
    x_service_api_key: str | None = Header(default=None, alias="X-Service-Api-Key"),
    db: Session = Depends(get_db)
) -> User:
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

    token = bearer_token

    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        user_id_str: str = payload.get("sub")
        if user_id_str is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Not authenticated",
                headers={"WWW-Authenticate": "Bearer"},
            )
        user_id = int(user_id_str)
    except (JWTError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = db.query(User).filter(User.id == user_id).first()

    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive"
        )

    return user


def require_admin(
    current_user: User = Depends(get_current_user)
) -> User:
    if current_user.role != UserRole.ADMIN.value and current_user.role != "ADMIN":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required"
        )
    return current_user


def require_sales_manager(
    current_user: User = Depends(get_current_user)
) -> User:
    allowed_roles = [UserRole.ADMIN.value, UserRole.SALES_MANAGER.value, "ADMIN", "SALES_MANAGER"]
    if current_user.role not in allowed_roles:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Permission denied"
        )
    return current_user
