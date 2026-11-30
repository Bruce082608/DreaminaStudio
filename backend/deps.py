"""FastAPI dependency helpers for authentication and authorization."""
import logging
import sqlite3
import time
from typing import Optional

from fastapi import Depends, Header, HTTPException, Request

try:
    from . import app_config
    from .auth import parse_auth_token_payload
    from .app_config import get_state_store
    from .roles import is_admin_role, is_super_admin_role
    from .state_store import RecordNotFoundError
    from .schemas import UserRecord
except ImportError:  # pragma: no cover - flat layout fallback
    import app_config
    from auth import parse_auth_token_payload
    from app_config import get_state_store
    from roles import is_admin_role, is_super_admin_role
    from state_store import RecordNotFoundError
    from schemas import UserRecord

logger = logging.getLogger("dreamina_backend")
ACTIVITY_WRITE_INTERVAL_SECONDS = 60
ACTIVITY_REQUEST_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def get_current_user(authorization: Optional[str] = Header(default=None), request: Request = None) -> UserRecord:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing authentication token")

    token = authorization.removeprefix("Bearer ").strip()
    token_payload = parse_auth_token_payload(token)
    store = get_state_store()

    try:
        user = UserRecord(**store.get_user(email=token_payload["email"]))
    except RecordNotFoundError as exc:
        raise HTTPException(status_code=401, detail="User is not active") from exc
    if user.status != "active":
        raise HTTPException(status_code=401, detail="User is not active")

    expected_version = int(getattr(user, "tokenVersion", 0) or 0)
    if int(token_payload.get("tv", 0)) != expected_version:
        raise HTTPException(status_code=401, detail="Session has been revoked")

    # Restoring a session and submitting actions are activity. Status/history
    # polling and notification streams can continue while a tab is idle.
    if request is not None and (
        request.method in ACTIVITY_REQUEST_METHODS or getattr(request.scope.get("route"), "path", None) == "/auth/me"
    ):
        observed_at = time.time()
        since = observed_at - ACTIVITY_WRITE_INTERVAL_SECONDS
        if (user.latest_activity_at or 0) <= since:
            try:
                if store.record_user_activity(
                    user.id, observed_at=observed_at, since=since, token_version=expected_version,
                ):
                    user.lastActiveAt = observed_at
            except sqlite3.Error:
                logger.warning("Could not record recent activity for user %s", user.id, exc_info=True)

    return user


def _require_admin_2fa_if_enforced(user: UserRecord) -> None:
    if app_config.REQUIRE_ADMIN_2FA and not get_state_store().has_user_totp(user.id):
        raise HTTPException(
            status_code=403,
            detail="管理员账户需先在个人中心开启两步验证（2FA）",
        )


def require_admin(current_user: UserRecord = Depends(get_current_user)) -> UserRecord:
    if not is_admin_role(current_user.role):
        raise HTTPException(status_code=403, detail="Admin access required")
    _require_admin_2fa_if_enforced(current_user)
    return current_user


def require_super_admin(current_user: UserRecord = Depends(get_current_user)) -> UserRecord:
    if not is_super_admin_role(current_user.role):
        raise HTTPException(status_code=403, detail="仅超级管理员可执行此操作")
    _require_admin_2fa_if_enforced(current_user)
    return current_user
