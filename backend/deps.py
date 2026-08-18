"""FastAPI dependency helpers for authentication and authorization."""
import logging
from typing import Optional

from fastapi import Depends, Header, HTTPException

try:
    from .auth import parse_auth_token
    from .billing_service import load_users
    from .schemas import UserRecord
except ImportError:  # pragma: no cover - flat layout fallback
    from auth import parse_auth_token
    from billing_service import load_users
    from schemas import UserRecord

logger = logging.getLogger("dreamina_backend")

def get_current_user(authorization: Optional[str] = Header(default=None)) -> UserRecord:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing authentication token")

    token = authorization.removeprefix("Bearer ").strip()
    email = parse_auth_token(token)

    user = load_users().get(email)
    if not user or user.status != "active":
        raise HTTPException(status_code=401, detail="User is not active")

    return user

def require_admin(current_user: UserRecord = Depends(get_current_user)) -> UserRecord:
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    return current_user
