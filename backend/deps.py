"""FastAPI dependency helpers for authentication and authorization."""
import asyncio
import logging
import sqlite3
import time
from contextlib import aclosing
from typing import AsyncGenerator, Callable, Optional

from fastapi import Depends, Header, HTTPException, Request

try:
    from . import app_config
    from .auth import parse_auth_token_payload
    from .app_config import get_state_store
    from .roles import is_admin_role, is_super_admin_role
    from .state_store import RecordNotFoundError, StateStore
    from .schemas import UserRecord
except ImportError:  # pragma: no cover - flat layout fallback
    import app_config
    from auth import parse_auth_token_payload
    from app_config import get_state_store
    from roles import is_admin_role, is_super_admin_role
    from state_store import RecordNotFoundError, StateStore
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
    if request is not None and hasattr(request, "state"):
        request.state.session_expires_at = token_payload["exp"]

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


def revalidate_session(
    store: StateStore, user: UserRecord, connection: Optional[sqlite3.Connection] = None,
) -> UserRecord:
    """Recheck delayed work against the session that authorized it."""
    try:
        current = UserRecord(**store.get_user(user_id=user.id, connection=connection))
    except RecordNotFoundError as exc:
        raise HTTPException(status_code=401, detail="账号不可用，请重新登录") from exc
    if current.status != "active" or current.tokenVersion != user.tokenVersion or current.email != user.email:
        raise HTTPException(status_code=401, detail="登录已失效，请重新登录")
    if current.role != user.role:
        raise HTTPException(status_code=403, detail="账号权限已变更，请重新登录后再操作")
    return current


def revalidate_admin(
    store: StateStore, user: UserRecord, connection: sqlite3.Connection, *, super_admin: bool = False,
) -> UserRecord:
    """Run under the same write lock as the sensitive mutation."""
    current = revalidate_session(store, user, connection)
    if not is_admin_role(current.role) or (super_admin and not is_super_admin_role(current.role)):
        raise HTTPException(status_code=403, detail="管理员权限不足")
    return current


async def session_events(
    request: Request, user: UserRecord, events: AsyncGenerator[str, None],
    *, authorize: Optional[Callable[[UserRecord], None]] = None,
    on_verified: Optional[Callable[[UserRecord], None]] = None,
) -> AsyncGenerator[str, None]:
    """Recheck before the first snapshot and after committed permission changes.

    Do not put a revocation behind queued data or depend on a notification
    getting through a full subscriber queue. Idle heartbeats need no DB read.
    """
    expires = getattr(getattr(request, "state", None), "session_expires_at", None)
    store = get_state_store()
    checked = None
    async with aclosing(events):
        async for chunk in events:
            if expires is not None and time.time() >= expires:
                return
            revision = store.session_revision(user.id)
            if checked is not revision:
                try:
                    row = await asyncio.to_thread(store.get_user, user_id=user.id)
                except RecordNotFoundError:
                    return
                if (row["status"] != "active" or row["role"] != user.role or row["email"] != user.email
                        or int(row.get("tokenVersion") or 0) != user.tokenVersion
                        or store.session_revision(user.id) is not revision
                        or (expires is not None and time.time() >= expires)):
                    return
                checked = revision
                if on_verified is not None:
                    on_verified(UserRecord(**row))
            if authorize is not None:
                try:
                    authorize(user)
                except HTTPException:
                    return
            yield chunk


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
