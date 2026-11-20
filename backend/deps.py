"""FastAPI dependency helpers for authentication and authorization."""
import logging
from typing import Optional

from fastapi import Depends, Header, HTTPException

try:
    from .auth import parse_auth_token_payload
    from .app_config import get_state_store
    from .roles import is_admin_role, is_super_admin_role
    from .state_store import RecordNotFoundError
    from .schemas import UserRecord
except ImportError:  # pragma: no cover - flat layout fallback
    from auth import parse_auth_token_payload
    from app_config import get_state_store
    from roles import is_admin_role, is_super_admin_role
    from state_store import RecordNotFoundError
    from schemas import UserRecord

logger = logging.getLogger("dreamina_backend")

def get_current_user(authorization: Optional[str] = Header(default=None)) -> UserRecord:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing authentication token")

    token = authorization.removeprefix("Bearer ").strip()
    token_payload = parse_auth_token_payload(token)

    try:
        user = UserRecord(**get_state_store().get_user(email=token_payload["email"]))
    except RecordNotFoundError as exc:
        raise HTTPException(status_code=401, detail="User is not active") from exc
    if user.status != "active":
        raise HTTPException(status_code=401, detail="User is not active")

    expected_version = int(getattr(user, "tokenVersion", 0) or 0)
    if int(token_payload.get("tv", 0)) != expected_version:
        raise HTTPException(status_code=401, detail="Session has been revoked")

    return user

def require_admin(current_user: UserRecord = Depends(get_current_user)) -> UserRecord:
    if not is_admin_role(current_user.role):
        raise HTTPException(status_code=403, detail="Admin access required")
    return current_user


def require_super_admin(current_user: UserRecord = Depends(get_current_user)) -> UserRecord:
    if not is_super_admin_role(current_user.role):
        raise HTTPException(status_code=403, detail="仅超级管理员可执行此操作")
    return current_user
