"""Personal centre: saved preferences, sign-in history, usage figures and the
optional notifications those preferences control (task results, recharge
results and low balance). Admin announcements and service notices always
arrive; only the categories in ``NotificationPreferences`` can be turned off.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Mapping, Optional

from fastapi import Request
from pydantic import ValidationError

try:
    from . import app_config
    from .auth import request_client_ip
    from .deps import revalidate_session
    from .notification_service import publish_notification_event
    from .schemas import (
        AccountSettings,
        AccountSettingsUpdate,
        AccountUsage,
        CreationDefaults,
        DirectorDefaults,
        LoginEvent,
        NotificationPreferences,
        StorageUsage,
        UsageCounts,
        UserRecord,
    )
    from .settings_service import notification_id_for
    from .state_store import PLAN_RUN_KEY
except ImportError:  # pragma: no cover - flat layout fallback
    import app_config
    from auth import request_client_ip
    from deps import revalidate_session
    from notification_service import publish_notification_event
    from schemas import (
        AccountSettings,
        AccountSettingsUpdate,
        AccountUsage,
        CreationDefaults,
        DirectorDefaults,
        LoginEvent,
        NotificationPreferences,
        StorageUsage,
        UsageCounts,
        UserRecord,
    )
    from settings_service import notification_id_for
    from state_store import PLAN_RUN_KEY

logger = logging.getLogger("dreamina_backend")

# Month boundaries follow China Standard Time, which every user sees.
CHINA_TIME = timezone(timedelta(hours=8))
IDEA_PREVIEW_CHARS = 40


# ---------- settings ----------

def load_settings(user: Mapping[str, Any]) -> AccountSettings:
    """Stored settings with defaults filled in. A malformed section falls back
    to its defaults instead of failing the whole read."""
    raw = user.get("settings") if isinstance(user.get("settings"), Mapping) else {}
    sections: Dict[str, Any] = {}
    for key, model in (
        ("creationDefaults", CreationDefaults),
        ("directorDefaults", DirectorDefaults),
        ("notifications", NotificationPreferences),
    ):
        try:
            sections[key] = model.model_validate(raw.get(key) or {})
        except ValidationError:
            sections[key] = model()
    try:
        threshold = AccountSettings(lowBalanceThreshold=raw.get("lowBalanceThreshold", 100)).lowBalanceThreshold
    except ValidationError:
        threshold = AccountSettings().lowBalanceThreshold
    return AccountSettings(**sections, lowBalanceThreshold=threshold)


def save_settings(
    user: UserRecord, update: AccountSettingsUpdate, *, merge_defaults: bool = False,
) -> AccountSettings:
    store = app_config.get_state_store()
    with store.transaction() as connection:
        revalidate_session(store, user, connection)
        data = load_settings(store.get_user(user_id=user.id, connection=connection)).model_dump()
        # Merge only explicit fields against the latest committed values.
        # The HTTP forms replace complete creation/director presets. Director
        # tools edit individual fields, including explicit nulls that clear a choice.
        for key, value in update.model_dump(exclude_unset=True).items():
            if value is None:
                continue
            if isinstance(value, dict) and (key == "notifications" or merge_defaults):
                data[key].update(value)
            else:
                data[key] = value
        settings = AccountSettings.model_validate(data)
        store.update_user_metadata(user.id, changes={"settings": settings.model_dump()}, connection=connection)
    return settings


def mark_notification_read(user: UserRecord, notification_id: str) -> Dict[str, Any]:
    store = app_config.get_state_store()
    with store.transaction() as connection:
        revalidate_session(store, user, connection)
        return store.mark_notification_read(notification_id, recipient_user_id=user.id, connection=connection)


def mark_all_notifications_read(user: UserRecord) -> int:
    store = app_config.get_state_store()
    with store.transaction() as connection:
        revalidate_session(store, user, connection)
        return store.mark_all_notifications_read(recipient_user_id=user.id, connection=connection)


def notifications_enabled(user: Mapping[str, Any], category: str) -> bool:
    return bool(getattr(load_settings(user).notifications, category, True))


# ---------- sign-in history ----------

def record_login(user_id: str, request: Request, method: str, logged_in_at: float) -> None:
    """Best effort: a history write must never block signing in."""
    try:
        app_config.get_state_store().record_login_event(
            user_id,
            method=method,
            ip=request_client_ip(request) or "",
            user_agent=request.headers.get("user-agent", ""),
            logged_in_at=logged_in_at,
        )
    except Exception:
        logger.warning("Could not record sign-in for user %s", user_id, exc_info=True)


def list_logins(user_id: str, limit: int = 10) -> list[LoginEvent]:
    return [LoginEvent(**event) for event in app_config.get_state_store().list_login_events(user_id, limit)]


# ---------- usage ----------

def month_start(now: Optional[float] = None) -> float:
    current = datetime.fromtimestamp(now if now is not None else time.time(), CHINA_TIME)
    return current.replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp()


def account_usage(user_id: str, now: Optional[float] = None) -> AccountUsage:
    store = app_config.get_state_store()
    since = month_start(now)
    usage = store.get_creation_usage(user_id, since)
    uploads = store.get_upload_usage(user_id)
    return AccountUsage(
        monthStart=since,
        month=UsageCounts(**usage["month"]),
        total=UsageCounts(**usage["total"]),
        storage=StorageUsage(
            libraryBytes=uploads["libraryBytes"],
            libraryCount=uploads["libraryCount"],
            libraryLimitBytes=app_config.MAX_LIBRARY_BYTES_PER_USER,
            libraryLimitCount=app_config.MAX_LIBRARY_ASSETS_PER_USER,
        ),
    )


# ---------- notifications ----------

def _idea_preview(payload: Mapping[str, Any]) -> str:
    idea = " ".join(str(payload.get("idea") or "").split())
    if len(idea) > IDEA_PREVIEW_CHARS:
        idea = idea[:IDEA_PREVIEW_CHARS].rstrip() + "…"
    return idea


def _is_director_run(payload: Mapping[str, Any]) -> bool:
    # AI 导演 shots report progress in the director conversation instead.
    return bool(PLAN_RUN_KEY.fullmatch(str(payload.get("idempotencyKey") or "")))


def _create(store: Any, connection: Any, notification: Dict[str, Any]) -> Dict[str, Any]:
    notification["id"] = notification_id_for(notification["eventKey"])
    notification.setdefault("createdAt", time.time())
    return store.create_notification(notification, connection=connection)


def _task_notification(payload: Mapping[str, Any], outcome: str) -> Dict[str, Any]:
    media = "图片" if payload.get("mediaType") == "image" else "视频"
    idea = _idea_preview(payload)
    if outcome == "completed":
        title = f"{media}生成完成"
        message = f"「{idea}」已生成，可在创作台查看。" if idea else f"你的{media}已生成，可在创作台查看。"
    else:
        title = f"{media}生成失败"
        message = (f"「{idea}」未能生成，可在创作台查看原因并重试。" if idea
                   else f"你的{media}未能生成，可在创作台查看原因并重试。")
    return {
        "eventKey": f"run:{payload['id']}:{outcome}",
        "recipientUserId": payload["userId"],
        "type": f"task_{outcome}",
        "severity": "success" if outcome == "completed" else "warning",
        "title": title,
        "message": message,
        "actionPath": "#/create",
        "entityId": payload["id"],
    }


def stored_run_status(connection: Any, run_id: str) -> Optional[str]:
    row = connection.execute("SELECT status FROM agent_runs WHERE id = ?", (run_id,)).fetchone()
    return row["status"] if row else None


def run_transition_notification(
    store: Any, connection: Any, payload: Mapping[str, Any], previous_status: Optional[str],
) -> Optional[Dict[str, Any]]:
    """Create the task notice for a run that just finished, inside the caller's
    transaction. Returns it so the caller can publish it after commit. Never
    raises: a notice must not stop the run itself from being saved.

    A failure that the workspace will retry automatically stays silent; the
    notice is sent when the retries stop (see ``notify_retries_stopped``).
    """
    try:
        return _run_transition_notification(store, connection, payload, previous_status)
    except Exception:
        logger.warning("Could not create the task notice for run %s", payload.get("id"), exc_info=True)
        return None


def _run_transition_notification(
    store: Any, connection: Any, payload: Mapping[str, Any], previous_status: Optional[str],
) -> Optional[Dict[str, Any]]:
    status = payload.get("status")
    if status == previous_status or status not in {"completed", "failed"}:
        return None
    if previous_status is None or _is_director_run(payload) or payload.get("stage") == "cancelled":
        return None
    if status == "failed" and connection.execute(
        "SELECT 1 FROM agent_run_auto_retries WHERE run_id = ? AND enabled = 1", (payload["id"],),
    ).fetchone():
        return None
    user = store.get_user(user_id=payload["userId"], connection=connection)
    category = "taskCompleted" if status == "completed" else "taskFailed"
    if not notifications_enabled(user, category):
        return None
    return _create(store, connection, _task_notification(payload, status))


def publish_created(notification: Optional[Dict[str, Any]]) -> None:
    if notification:
        publish_notification_event(notification)


def notify_retries_stopped(payload: Mapping[str, Any]) -> None:
    """Automatic retries gave up on a failed workspace run."""
    if payload.get("status") != "failed" or _is_director_run(payload):
        return
    try:
        store = app_config.get_state_store()
        with store.transaction() as connection:
            user = store.get_user(user_id=payload["userId"], connection=connection)
            if not notifications_enabled(user, "taskFailed"):
                return
            created = _create(store, connection, _task_notification(payload, "failed"))
        publish_notification_event(created)
    except Exception:
        logger.warning("Could not send the failure notice for run %s", payload.get("id"), exc_info=True)


def notify_low_balance(user_id: str, *, balance_before: int, balance_after: int, transaction_id: str) -> None:
    """Notify once when a debit takes the balance below the user's threshold."""
    try:
        store = app_config.get_state_store()
        with store.transaction() as connection:
            user = store.get_user(user_id=user_id, connection=connection)
            settings = load_settings(user)
            threshold = settings.lowBalanceThreshold
            if not settings.notifications.lowBalance or threshold <= 0:
                return
            if not balance_before >= threshold > balance_after:
                return
            created = _create(store, connection, {
                "eventKey": f"low-balance:{user_id}:{transaction_id}",
                "recipientUserId": user_id,
                "type": "low_balance",
                "severity": "warning",
                "title": "积分余额不足",
                "message": f"当前剩余 {max(balance_after, 0)} 积分，已低于你设置的 {threshold} 积分提醒线。",
                "actionPath": "#/credits",
                "entityId": transaction_id,
            })
        publish_notification_event(created)
    except Exception:
        logger.warning("Could not send the low balance notice for user %s", user_id, exc_info=True)
