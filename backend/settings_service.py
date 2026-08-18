"""Agent settings, notification settings and submission control persistence."""
import hashlib
import json
import logging
import os
from typing import Any, Optional

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from pydantic import ValidationError

try:
    from . import app_config
    from .app_config import get_state_store
    from .file_utils import atomic_write_json, quarantine_corrupt_json
    from .security_utils import parse_bool
    from .schemas import *  # noqa: F401,F403
    from .schemas import (
        AgentSettings,
        NotificationSettings,
        NotificationSettingsPublic,
        SubmissionControlPublic,
    )
except ImportError:  # pragma: no cover - flat layout fallback
    import app_config
    from app_config import get_state_store
    from file_utils import atomic_write_json, quarantine_corrupt_json
    from security_utils import parse_bool
    from schemas import *  # noqa: F401,F403
    from schemas import (
        AgentSettings,
        NotificationSettings,
        NotificationSettingsPublic,
        SubmissionControlPublic,
    )

logger = logging.getLogger("dreamina_backend")

def load_agent_settings() -> AgentSettings:
    app_config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not app_config.SETTINGS_FILE.exists():
        return AgentSettings()

    try:
        with app_config.SETTINGS_FILE.open("r", encoding="utf-8-sig") as file:
            settings = AgentSettings(**json.load(file))
    except (OSError, json.JSONDecodeError, TypeError, ValidationError) as error:
        quarantine_corrupt_json(app_config.SETTINGS_FILE, error)
        return AgentSettings()
    return settings

def save_agent_settings(settings: AgentSettings) -> None:
    payload = jsonable_encoder(settings)
    atomic_write_json(app_config.SETTINGS_FILE, payload)


def load_notification_settings() -> NotificationSettings:
    app_config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    settings = NotificationSettings()
    if app_config.NOTIFICATION_SETTINGS_FILE.exists():
        try:
            with app_config.NOTIFICATION_SETTINGS_FILE.open("r", encoding="utf-8-sig") as file:
                settings = NotificationSettings(**json.load(file))
        except (OSError, json.JSONDecodeError, TypeError, ValidationError) as error:
            quarantine_corrupt_json(app_config.NOTIFICATION_SETTINGS_FILE, error)

    environment_values = {
        "qqBotAppId": (os.getenv("DREAMINA_QQ_BOT_APP_ID") or "").strip(),
        "qqBotClientSecret": (os.getenv("DREAMINA_QQ_BOT_CLIENT_SECRET") or "").strip(),
        "qqBotGroupOpenId": (os.getenv("DREAMINA_QQ_BOT_GROUP_OPEN_ID") or "").strip(),
    }
    for field_name, value in environment_values.items():
        if value:
            setattr(settings, field_name, value)
    enabled_value = os.getenv("DREAMINA_QQ_BOT_ENABLED")
    if enabled_value is not None and enabled_value.strip():
        settings.qqBotEnabled = parse_bool(enabled_value, default=settings.qqBotEnabled)
    return settings


def save_notification_settings(settings: NotificationSettings) -> None:
    atomic_write_json(app_config.NOTIFICATION_SETTINGS_FILE, jsonable_encoder(settings))


def notification_settings_public(settings: NotificationSettings) -> NotificationSettingsPublic:
    return NotificationSettingsPublic(
        qqBotEnabled=settings.qqBotEnabled,
        qqBotAppId=settings.qqBotAppId,
        qqBotClientSecretSet=bool(settings.qqBotClientSecret),
        qqBotGroupOpenId=settings.qqBotGroupOpenId,
        updatedAt=settings.updatedAt,
    )


def notification_id_for(event_key: str) -> str:
    digest = hashlib.sha256(event_key.encode("utf-8")).hexdigest()[:24]
    return f"notification-{digest}"


def load_submission_control(*, connection: Any = None) -> SubmissionControlPublic:
    stored = get_state_store().get_metadata(
        SUBMISSION_CONTROL_METADATA_KEY,
        connection=connection,
    )
    try:
        control = SubmissionControlPublic(**stored) if stored else SubmissionControlPublic()
    except ValidationError:
        logger.exception("Invalid submission control metadata; using the safe default")
        control = SubmissionControlPublic()

    return control


def assert_task_submission_allowed(
    current_user: UserRecord,
) -> None:
    control = load_submission_control()
    if current_user.role == "admin":
        return
    if control.paused:
        raise HTTPException(
            status_code=503,
            detail=control.message,
            headers={"Retry-After": "300"},
        )


def mask_notification_email(email: str) -> str:
    local, separator, domain = email.partition("@")
    if not separator:
        return "***"
    prefix = local[:2] if len(local) > 2 else local[:1]
    return f"{prefix}***@{domain}"


