"""Agent settings, notification settings and submission control persistence."""
import hashlib
import json
import logging
import os
import re
import time
from dataclasses import dataclass
from typing import Any, List, Optional
from urllib.parse import urlsplit

import httpx
from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from pydantic import ValidationError

try:
    from . import app_config
    from .app_config import get_state_store
    from .dreamina_capabilities import DEFAULT_MODELS, TEXT2VIDEO_MODELS, is_external_provider_model, task_models
    from .model_availability import generation_is_available, load_model_availability
    from .file_utils import atomic_write_json, quarantine_corrupt_json
    from .roles import is_admin_role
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
    from dreamina_capabilities import DEFAULT_MODELS, TEXT2VIDEO_MODELS, is_external_provider_model, task_models
    from model_availability import generation_is_available, load_model_availability
    from file_utils import atomic_write_json, quarantine_corrupt_json
    from roles import is_admin_role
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


def configured_default_video_model() -> str:
    configured = load_agent_settings().jimengModel.strip()
    model = app_config.JIMENG_MODEL_ALIASES.get(configured, configured)
    return model if model in TEXT2VIDEO_MODELS else DEFAULT_MODELS["text2video"]


def default_generation_model(task_type: str, availability=None) -> str:
    fallback = DEFAULT_MODELS.get(task_type, "")
    if task_type not in {"text2video", "image2video", "frames2video", "multimodal2video"}:
        return fallback
    settings = availability if availability is not None else load_model_availability()
    models = task_models(task_type)
    preferred = configured_default_video_model()
    # Never fall back to a per-video external provider model: they cost
    # several times more and the local lane is admin-only.
    jimeng_models = sorted(model for model in models if not is_external_provider_model(model))
    return next((
        model for model in (preferred, fallback, *jimeng_models)
        if model in models and generation_is_available(task_type, model, settings)
    ), preferred)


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
    if is_admin_role(current_user.role):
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


# ------------------------------------------------------------------
# AI assistant (studio agent) settings
# ------------------------------------------------------------------

STUDIO_AGENT_SETTINGS_METADATA_KEY = "studio-agent-settings-v1"
DEEPSEEK_MODEL_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,80}$")
DEEPSEEK_API_KEY_PATTERN = re.compile(r"^[\x21-\x7e]{8,512}$")


@dataclass(frozen=True)
class StudioAgentConfig:
    """What the assistant actually uses: admin-saved values win over the environment."""

    enabled: bool
    api_key: str
    api_key_source: str
    base_url: str
    model: str
    reasoning_effort: str = "off"

    @property
    def thinking(self) -> bool:
        return self.reasoning_effort != "off"


def load_studio_agent_settings() -> StudioAgentSettings:
    stored = get_state_store().get_metadata(STUDIO_AGENT_SETTINGS_METADATA_KEY)
    if not stored:
        return StudioAgentSettings()
    try:
        return StudioAgentSettings(**stored)
    except ValidationError:
        logger.exception("Invalid studio agent settings metadata; using environment defaults")
        return StudioAgentSettings()


def save_studio_agent_settings(settings: StudioAgentSettings) -> None:
    get_state_store().set_metadata(STUDIO_AGENT_SETTINGS_METADATA_KEY, jsonable_encoder(settings))


def effective_studio_agent_config(settings: Optional[StudioAgentSettings] = None) -> StudioAgentConfig:
    settings = settings or load_studio_agent_settings()
    if settings.deepseekApiKey:
        api_key, source = settings.deepseekApiKey, "admin"
    elif app_config.DEEPSEEK_API_KEY:
        api_key, source = app_config.DEEPSEEK_API_KEY, "environment"
    else:
        api_key, source = "", "none"
    return StudioAgentConfig(
        enabled=app_config.STUDIO_AGENT_ENABLED if settings.enabled is None else settings.enabled,
        api_key=api_key,
        api_key_source=source,
        base_url=settings.deepseekBaseUrl or app_config.DEEPSEEK_BASE_URL,
        model=settings.deepseekModel or app_config.DEEPSEEK_MODEL,
        reasoning_effort=settings.reasoningEffort or app_config.DEEPSEEK_REASONING_EFFORT,
    )


def studio_agent_settings_public(settings: Optional[StudioAgentSettings] = None) -> StudioAgentSettingsPublic:
    settings = settings or load_studio_agent_settings()
    config = effective_studio_agent_config(settings)
    return StudioAgentSettingsPublic(
        enabled=config.enabled,
        apiKeySet=bool(config.api_key),
        # Only a short hint is ever returned; the key itself is write-only.
        apiKeyHint=config.api_key[-4:] if len(config.api_key) >= 12 else None,
        apiKeySource=config.api_key_source,
        deepseekBaseUrl=config.base_url,
        deepseekModel=config.model,
        reasoningEffort=config.reasoning_effort,
        updatedAt=settings.updatedAt,
    )


def validate_deepseek_base_url(value: str) -> str:
    normalized = (value or "").strip().rstrip("/") or "https://api.deepseek.com"
    try:
        parsed = urlsplit(normalized)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="DeepSeek 接口地址格式无效") from exc
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise HTTPException(status_code=400, detail="DeepSeek 接口地址必须是不含账号和参数的 https 地址")
    if parsed.hostname.lower() not in app_config.DEEPSEEK_ALLOWED_HOSTS:
        allowed = "、".join(sorted(app_config.DEEPSEEK_ALLOWED_HOSTS))
        raise HTTPException(status_code=400, detail=f"DeepSeek 接口地址只允许以下域名：{allowed}")
    return normalized


def validate_deepseek_model(value: str) -> str:
    normalized = (value or "").strip()
    if not DEEPSEEK_MODEL_PATTERN.fullmatch(normalized):
        raise HTTPException(status_code=400, detail="DeepSeek 模型名称格式无效")
    return normalized


def validate_deepseek_api_key(value: str) -> str:
    normalized = (value or "").strip()
    if not DEEPSEEK_API_KEY_PATTERN.fullmatch(normalized):
        raise HTTPException(status_code=400, detail="DeepSeek API Key 格式无效")
    return normalized


async def fetch_deepseek_models(base_url: str, api_key: str) -> List[str]:
    """List the models the key can use; raises HTTPException with a readable reason."""
    try:
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=False) as client:
            response = await client.get(
                f"{base_url.rstrip('/')}/models",
                headers={"Authorization": f"Bearer {api_key}"},
            )
    except httpx.TimeoutException as exc:
        raise HTTPException(status_code=400, detail="连接 DeepSeek 超时，请稍后重试") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=400, detail="无法连接 DeepSeek，请检查服务器网络与接口地址") from exc
    if response.status_code in {401, 403}:
        raise HTTPException(status_code=400, detail="DeepSeek API Key 验证失败，请检查密钥是否正确")
    if response.status_code == 402:
        raise HTTPException(status_code=400, detail="DeepSeek 账户余额不足，请先充值")
    if response.status_code >= 400:
        raise HTTPException(status_code=400, detail=f"DeepSeek 验证失败，服务返回 HTTP {response.status_code}")
    try:
        model_ids = [str(item["id"]) for item in response.json().get("data", [])]
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        raise HTTPException(status_code=400, detail="DeepSeek 返回了无法识别的模型列表") from exc
    if not model_ids:
        raise HTTPException(status_code=400, detail="DeepSeek 没有返回可用模型")
    return model_ids


async def verify_deepseek_credentials(base_url: str, api_key: str, model: str) -> List[str]:
    model_ids = await fetch_deepseek_models(base_url, api_key)
    if model not in model_ids:
        raise HTTPException(
            status_code=400,
            detail=f"DeepSeek 模型 {model} 不可用，可用模型：{'、'.join(model_ids)}",
        )
    return model_ids


async def update_studio_agent_settings(payload: StudioAgentSettingsUpdate) -> StudioAgentSettingsPublic:
    """Validate and save the admin's settings. A changed key, URL or model is checked against DeepSeek first."""
    current = load_studio_agent_settings()
    current_config = effective_studio_agent_config(current)
    base_url = validate_deepseek_base_url(payload.deepseekBaseUrl)
    model = validate_deepseek_model(payload.deepseekModel)
    new_key = validate_deepseek_api_key(payload.deepseekApiKey) if payload.deepseekApiKey else None

    if new_key:
        stored_key = new_key
    elif payload.clearApiKey:
        stored_key = None
    else:
        stored_key = current.deepseekApiKey

    next_settings = StudioAgentSettings(
        enabled=payload.enabled,
        deepseekApiKey=stored_key,
        deepseekBaseUrl=base_url,
        deepseekModel=model,
        # The level only changes request options, so it needs no new key check.
        reasoningEffort=payload.reasoningEffort or current.reasoningEffort,
        updatedAt=time.time(),
    )
    next_config = effective_studio_agent_config(next_settings)
    if next_config.enabled and not next_config.api_key:
        raise HTTPException(status_code=400, detail="启用 AI 导演前请先填写 DeepSeek API Key")
    connection_changed = (
        next_config.api_key != current_config.api_key
        or base_url != current_config.base_url
        or model != current_config.model
    )
    if next_config.api_key and connection_changed:
        await verify_deepseek_credentials(base_url, next_config.api_key, model)
    save_studio_agent_settings(next_settings)
    return studio_agent_settings_public(next_settings)


# ------------------------------------------------------------------
# AI assistant (studio agent) system prompt
# ------------------------------------------------------------------

STUDIO_AGENT_INSTRUCTIONS_METADATA_KEY = "studio-agent-instructions-v1"


def instructions_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_custom_studio_agent_instructions() -> Optional[StudioAgentInstructionsStored]:
    """The admin's saved system prompt, or None to use the built-in default."""
    stored = get_state_store().get_metadata(STUDIO_AGENT_INSTRUCTIONS_METADATA_KEY)
    if not stored:
        return None
    try:
        custom = StudioAgentInstructionsStored(**stored)
    except (TypeError, ValidationError):
        logger.exception("Invalid studio agent instructions metadata; using the built-in prompt")
        return None
    return custom if custom.instructions.strip() else None


def save_custom_studio_agent_instructions(instructions: str, default_instructions: str) -> StudioAgentInstructionsStored:
    custom = StudioAgentInstructionsStored(
        instructions=instructions,
        defaultSha256=instructions_sha256(default_instructions),
        updatedAt=time.time(),
    )
    get_state_store().set_metadata(STUDIO_AGENT_INSTRUCTIONS_METADATA_KEY, jsonable_encoder(custom))
    return custom


def clear_custom_studio_agent_instructions() -> None:
    # An empty record means "use the default"; the store has no delete for metadata.
    get_state_store().set_metadata(STUDIO_AGENT_INSTRUCTIONS_METADATA_KEY, {})


def studio_agent_instructions_public(default_instructions: str) -> StudioAgentInstructionsPublic:
    custom = load_custom_studio_agent_instructions()
    if custom is None:
        return StudioAgentInstructionsPublic(
            instructions=default_instructions,
            defaultInstructions=default_instructions,
            isCustom=False,
        )
    return StudioAgentInstructionsPublic(
        instructions=custom.instructions,
        defaultInstructions=default_instructions,
        isCustom=True,
        defaultChangedSinceSave=bool(custom.defaultSha256)
        and custom.defaultSha256 != instructions_sha256(default_instructions),
        updatedAt=custom.updatedAt,
    )
