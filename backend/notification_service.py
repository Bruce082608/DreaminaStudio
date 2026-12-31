"""Notification fan-out: in-app records, admin alerts and QQ bot delivery."""
import asyncio
import hashlib
import logging
import time
from typing import Any, Dict, Optional
from urllib.parse import quote

import httpx

try:
    from .app_config import (
        QQ_BOT_API_BASE,
        QQ_BOT_TOKEN_URL,
        QQ_NOTIFICATION_MAX_ATTEMPTS,
        get_state_store,
    )
    from .event_bus import user_topic
    from .roles import is_admin_role
    from .runtime_state import event_bus
    from .schemas import NotificationSettings
    from .settings_service import load_notification_settings, notification_id_for
except ImportError:  # pragma: no cover - flat layout fallback
    from app_config import (
        QQ_BOT_API_BASE,
        QQ_BOT_TOKEN_URL,
        QQ_NOTIFICATION_MAX_ATTEMPTS,
        get_state_store,
    )
    from event_bus import user_topic
    from roles import is_admin_role
    from runtime_state import event_bus
    from schemas import NotificationSettings
    from settings_service import load_notification_settings, notification_id_for

logger = logging.getLogger("dreamina_backend")


def publish_account_change(user_id: str) -> None:
    """Ask only the affected account to refresh. Never include private details."""
    try:
        event_bus.publish(user_topic(user_id), {"type": "account_changed"})
    except Exception:
        logger.warning("Could not signal an account refresh", exc_info=True)


def publish_site_control(control: Dict[str, Any]) -> None:
    """Update already open pages without sending another inbox message."""
    try:
        for topic in event_bus.topics():
            if topic.startswith("user:"):
                event_bus.publish(topic, {"type": "site_control", "control": control})
    except Exception:
        logger.warning("Could not signal the site controls update", exc_info=True)


def publish_notification_event(notification: Dict[str, Any]) -> None:
    """Fan a freshly persisted notification out to the recipient's streams."""
    try:
        recipient = str(notification.get("recipientUserId") or "")
        if not recipient:
            return
        event_bus.publish(
            user_topic(recipient),
            {"type": "notification", "notification": dict(notification)},
        )
    except Exception:
        logger.warning("Failed to publish notification event", exc_info=True)


_qq_access_token_cache: Dict[str, Any] = {
    "credentialKey": None,
    "accessToken": None,
    "expiresAt": 0.0,
}

def validate_qq_notification_settings(settings: NotificationSettings) -> None:
    if not settings.qqBotEnabled:
        return
    if not settings.qqBotAppId:
        raise ValueError("请填写 QQ 机器人 AppID")
    if not settings.qqBotClientSecret:
        raise ValueError("请填写 QQ 机器人 ClientSecret")
    if not settings.qqBotGroupOpenId:
        raise ValueError("请填写接收通知的 QQ 群 OpenID")


async def get_qq_bot_access_token(
    settings: NotificationSettings,
    *,
    force_refresh: bool = False,
) -> str:
    validate_qq_notification_settings(settings)
    credential_key = hashlib.sha256(
        f"{settings.qqBotAppId}:{settings.qqBotClientSecret}".encode("utf-8")
    ).hexdigest()
    if (
        not force_refresh
        and _qq_access_token_cache["credentialKey"] == credential_key
        and _qq_access_token_cache["accessToken"]
        and float(_qq_access_token_cache["expiresAt"] or 0) > time.time() + 60
    ):
        return str(_qq_access_token_cache["accessToken"])

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.post(
                QQ_BOT_TOKEN_URL,
                json={
                    "appId": settings.qqBotAppId,
                    "clientSecret": settings.qqBotClientSecret,
                },
                headers={"Content-Type": "application/json"},
            )
    except httpx.TimeoutException as exc:
        raise RuntimeError("QQ 机器人鉴权超时") from exc
    except httpx.HTTPError as exc:
        raise RuntimeError("无法连接 QQ 机器人鉴权服务") from exc

    if response.status_code >= 400:
        raise RuntimeError(f"QQ 机器人鉴权失败，HTTP {response.status_code}")
    try:
        payload = response.json()
        access_token = str(payload.get("access_token") or "").strip()
        expires_in = max(int(payload.get("expires_in") or 0), 1)
    except (ValueError, TypeError, AttributeError) as exc:
        raise RuntimeError("QQ 机器人鉴权返回格式无效") from exc
    if not access_token:
        error_message = str(payload.get("message") or payload.get("msg") or "未返回 AccessToken")
        raise RuntimeError(f"QQ 机器人鉴权失败：{error_message}")
    _qq_access_token_cache.update(
        {
            "credentialKey": credential_key,
            "accessToken": access_token,
            "expiresAt": time.time() + expires_in,
        }
    )
    return access_token


async def send_qq_group_message(
    content: str,
    *,
    settings: Optional[NotificationSettings] = None,
) -> Dict[str, Any]:
    active_settings = settings or load_notification_settings()
    validate_qq_notification_settings(active_settings)
    normalized_content = str(content or "").strip()
    if not normalized_content:
        raise ValueError("QQ 通知内容不能为空")
    access_token = await get_qq_bot_access_token(active_settings)
    group_open_id = quote(str(active_settings.qqBotGroupOpenId), safe="")
    endpoint = f"{QQ_BOT_API_BASE}/v2/groups/{group_open_id}/messages"

    async def post_message(token: str) -> httpx.Response:
        async with httpx.AsyncClient(timeout=15.0) as client:
            return await client.post(
                endpoint,
                headers={
                    "Authorization": f"QQBot {token}",
                    "Content-Type": "application/json",
                },
                json={"content": normalized_content[:1800], "msg_type": 0},
            )

    try:
        response = await post_message(access_token)
        if response.status_code in {401, 403}:
            access_token = await get_qq_bot_access_token(active_settings, force_refresh=True)
            response = await post_message(access_token)
    except httpx.TimeoutException as exc:
        raise RuntimeError("QQ 群通知发送超时") from exc
    except httpx.HTTPError as exc:
        raise RuntimeError("无法连接 QQ 群消息服务") from exc

    if response.status_code >= 400:
        try:
            error_payload = response.json()
            detail = error_payload.get("message") or error_payload.get("msg") or response.text
        except (ValueError, TypeError, AttributeError):
            detail = response.text
        raise RuntimeError(f"QQ 群通知发送失败，HTTP {response.status_code}：{str(detail)[:240]}")
    try:
        result = response.json()
    except ValueError:
        result = {"status": "sent"}
    return result if isinstance(result, dict) else {"status": "sent"}


async def process_qq_notification_deliveries() -> int:
    settings = load_notification_settings()
    if not settings.qqBotEnabled:
        return 0
    try:
        validate_qq_notification_settings(settings)
    except ValueError as exc:
        logger.warning("QQ notification delivery is enabled but incomplete: %s", exc)
        return 0
    processed = 0
    store = get_state_store()
    for delivery in store.list_due_notification_deliveries(channel="qq_group", limit=20):
        attempts = int(delivery["attempts"] or 0) + 1
        try:
            await send_qq_group_message(
                str(delivery["payload"].get("content") or ""),
                settings=settings,
            )
        except Exception as exc:
            retry_delay = min(10 * (3 ** max(attempts - 1, 0)), 3600)
            next_attempt = time.time() + retry_delay
            exhausted = attempts >= QQ_NOTIFICATION_MAX_ATTEMPTS
            store.update_notification_delivery(
                delivery["id"],
                status="exhausted" if exhausted else "failed",
                attempts=attempts,
                next_attempt_at=next_attempt,
                last_error=str(exc)[:500],
            )
            if exhausted:
                logger.error(
                    "QQ notification %s exhausted after %s attempt(s): %s",
                    delivery["id"],
                    attempts,
                    exc,
                )
            else:
                logger.warning(
                    "QQ notification %s failed; retrying in %s seconds: %s",
                    delivery["id"],
                    retry_delay,
                    exc,
                )
        else:
            store.update_notification_delivery(
                delivery["id"],
                status="sent",
                attempts=attempts,
                sent_at=time.time(),
            )
        processed += 1
    return processed


async def qq_notification_delivery_worker() -> None:
    while True:
        try:
            await process_qq_notification_deliveries()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("QQ notification delivery worker failed")
        await asyncio.sleep(2)



def notify_admins_provider_alert(event_key: str, title: str, message: str) -> None:
    """Best-effort urgent alert to administrators about a generation provider."""
    try:
        store = get_state_store()
        created_at = time.time()
        admin_users = [
            user for user in store.list_users(status="active", limit=500)
            if is_admin_role(user.get("role"))
        ]
        created_notifications = []
        with store.transaction() as connection:
            for admin_user in admin_users:
                admin_event_key = f"{event_key}:admin:{admin_user['id']}"
                created_notifications.append(store.create_notification(
                    {
                        "id": notification_id_for(admin_event_key),
                        "eventKey": admin_event_key,
                        "recipientUserId": admin_user["id"],
                        "type": "provider_alert",
                        "severity": "urgent",
                        "title": title,
                        "message": message,
                        "actionPath": "#/admin",
                        "entityId": event_key,
                        "createdAt": created_at,
                    },
                    connection=connection,
                ))
            qq_event_key = f"{event_key}:qq_group"
            store.enqueue_notification_delivery(
                {
                    "id": f"delivery-{hashlib.sha256(qq_event_key.encode('utf-8')).hexdigest()[:24]}",
                    "eventKey": qq_event_key,
                    "channel": "qq_group",
                    "payload": {"content": f"【Dreamina Studio 通道告警】\n{title}\n{message}"},
                    "createdAt": created_at,
                    "nextAttemptAt": created_at,
                },
                connection=connection,
            )
        for created in created_notifications:
            publish_notification_event(created)
    except Exception:
        logger.warning("Failed to create provider alert notification %s", event_key, exc_info=True)
