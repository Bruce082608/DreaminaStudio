"""The AI director's optional DeepSeek model through the configured gateway."""

import re
from typing import Literal

from fastapi import HTTPException
from httpx2 import AsyncClient
from openai import APIConnectionError, APIStatusError, AsyncOpenAI
from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic_ai.models.openai import OpenAIChatModel, OpenAIResponsesModel
from pydantic_ai.providers.deepseek import DeepSeekProvider

try:
    from . import studio_context
    from .app_config import get_state_store
    from .billing_service import user_has_paid_director_tier
    from .roles import is_admin_role
    from .schemas import UserRecord
    from .settings_service import validate_deepseek_api_key
except ImportError:  # pragma: no cover - flat layout fallback
    import studio_context
    from app_config import get_state_store
    from billing_service import user_has_paid_director_tier
    from roles import is_admin_role
    from schemas import UserRecord
    from settings_service import validate_deepseek_api_key


BASE_URL = "https://ai.lcodex.cc/v1"
DEFAULT_MODEL = "deepseek-v4-pro"
METADATA_KEY = "studio-agent-gateway-v1"
MODEL_PATTERN = re.compile(r"^[A-Za-z0-9@][A-Za-z0-9._:/@+-]{0,159}$")
GatewayProtocol = Literal["responses", "chat_completions"]
GatewayAccess = Literal["available", "setup_required", "closed", "payment_required"]
PROTOCOL_LABELS = {"responses": "Responses", "chat_completions": "Chat Completions"}
PROBE_TOOL = "check_connection"
PROBE_PROMPT = f"Call the {PROBE_TOOL} tool."
PROBE_FUNCTION = {
    "name": PROBE_TOOL,
    "description": "Confirm connectivity",
    "parameters": {"type": "object", "properties": {}},
    "strict": False,
}


class GatewaySettings(BaseModel):
    enabled: bool = False
    model: str = DEFAULT_MODEL
    apiKey: str = Field(default="", repr=False)
    protocol: GatewayProtocol = "responses"

    @property
    def context_window(self) -> int:
        if self.model == "deepseek-v4.1-flash-1017-cyber" and self.protocol == "responses":
            return studio_context.GATEWAY_VERIFIED_WINDOW_TOKENS
        return studio_context.GATEWAY_DEFAULT_WINDOW_TOKENS

    def access_for(self, user: UserRecord) -> GatewayAccess:
        configured = bool(self.apiKey and self.model)
        if is_admin_role(user.role):
            return "available" if configured else "setup_required"
        if not self.enabled or not configured:
            return "closed"
        return "available" if user_has_paid_director_tier(user.id) else "payment_required"

    def public(self) -> dict:
        return {
            "enabled": self.enabled,
            "model": self.model,
            "apiKeySet": bool(self.apiKey),
            "baseUrl": BASE_URL,
            "protocol": PROTOCOL_LABELS[self.protocol] if self.apiKey else None,
        }


class GatewayKey(BaseModel):
    model_config = ConfigDict(extra="forbid")

    apiKey: str = Field(default="", repr=False)

    @field_validator("apiKey")
    @classmethod
    def trim_key(cls, value: str) -> str:
        return value.strip()

    def resolve_key(self, saved: GatewaySettings) -> str:
        return validate_deepseek_api_key(self.apiKey) if self.apiKey else saved.apiKey


class GatewayCredentials(GatewayKey):
    model: str = DEFAULT_MODEL

    @field_validator("model")
    @classmethod
    def trim_model(cls, value: str) -> str:
        return value.strip()

    def connection(self, saved: GatewaySettings) -> GatewaySettings:
        if self.model and not MODEL_PATTERN.fullmatch(self.model):
            raise HTTPException(status_code=400, detail="无审查模型 ID 格式无效")
        return saved.model_copy(update={
            "model": self.model,
            "apiKey": self.resolve_key(saved),
        })


class GatewayUpdate(GatewayCredentials):
    enabled: bool = False
    clearApiKey: bool = False


def load_settings() -> GatewaySettings:
    return GatewaySettings.model_validate(get_state_store().get_metadata(METADATA_KEY) or {})


def available_settings(user: UserRecord) -> GatewaySettings:
    settings = load_settings()
    access = settings.access_for(user)
    if access == "payment_required":
        raise HTTPException(status_code=403, detail="由于成本原因，无审查模型的使用仅开放给plus充值档位及以上用户。")
    if access == "setup_required":
        raise HTTPException(status_code=503, detail="请先在管理后台配置无审查模型")
    if access == "closed":
        raise HTTPException(status_code=503, detail="无审查模型暂未开放，请切换到正常模型")
    return settings


def client_for(api_key: str, *, timeout: float = 300.0, max_retries: int = 2) -> AsyncOpenAI:
    return AsyncOpenAI(
        base_url=BASE_URL,
        api_key=api_key,
        timeout=timeout,
        max_retries=max_retries,
        http_client=AsyncClient(follow_redirects=False),
    )


def model_for(settings: GatewaySettings, client: AsyncOpenAI) -> OpenAIChatModel | OpenAIResponsesModel:
    provider = DeepSeekProvider(openai_client=client)
    if settings.protocol == "chat_completions":
        return OpenAIChatModel(settings.model, provider=provider)
    return OpenAIResponsesModel(settings.model, provider=provider)


async def probe_responses(client: AsyncOpenAI, model: str) -> bool:
    stream = await client.responses.create(
        model=model, max_output_tokens=256, input=PROBE_PROMPT, store=False,
        reasoning={"effort": "none"}, stream=True,
        tools=[{"type": "function", **PROBE_FUNCTION}],
        tool_choice={"type": "function", "name": PROBE_TOOL},
    )
    tool_seen = False
    async with stream:
        async for event in stream:
            if event.type == "response.output_item.done":
                item = event.item
                tool_seen |= item.type == "function_call" and item.name == PROBE_TOOL
            elif event.type == "response.completed":
                return event.response.status == "completed" and (tool_seen or any(
                    item.type == "function_call" and item.name == PROBE_TOOL for item in (event.response.output or [])
                ))
    return False


async def probe_chat_completions(client: AsyncOpenAI, model: str) -> bool:
    stream = await client.chat.completions.create(
        model=model, max_tokens=256, stream=True, messages=[{"role": "user", "content": PROBE_PROMPT}],
        extra_body={"thinking": {"type": "disabled"}},
        tools=[{"type": "function", "function": PROBE_FUNCTION}],
        tool_choice={"type": "function", "function": {"name": PROBE_TOOL}},
    )
    names: dict[int, str] = {}
    finished = False
    async with stream:
        async for chunk in stream:
            for choice in chunk.choices:
                finished = finished or choice.finish_reason in {"tool_calls", "stop"}
                for call in choice.delta.tool_calls or []:
                    if call.function and call.function.name:
                        names[call.index] = names.get(call.index, "") + call.function.name
    return finished and PROBE_TOOL in names.values()


async def fetch_model_ids(client: AsyncOpenAI) -> list[str]:
    catalog = await client.get("/models", cast_to=object)
    if not isinstance(catalog, dict):
        raise ValueError("Invalid model catalog")
    entries = [(catalog.get("data"), "id"), (catalog.get("models"), "slug")]
    if not any(isinstance(items, list) for items, _ in entries):
        raise ValueError("Missing model catalog")
    ids = set()
    for items, field in entries:
        if not isinstance(items, list):
            continue
        for item in items:
            model_id = item.get(field) if isinstance(item, dict) else None
            if isinstance(model_id, str) and MODEL_PATTERN.fullmatch(model_id) and client.api_key not in model_id:
                ids.add(model_id)
    return sorted(ids, key=str.casefold)


def gateway_status_error(exc: APIStatusError, operation: str) -> HTTPException:
    if exc.status_code in {401, 403}:
        detail = "网关鉴权失败，请检查 API Key 和分组权限"
    elif exc.status_code == 402:
        detail = "网关账户余额不足"
    else:
        detail = f"{operation}失败，网关返回 HTTP {exc.status_code}"
    return HTTPException(status_code=400, detail=detail)


async def discover_models(api_key: str) -> list[str]:
    if not api_key:
        raise HTTPException(status_code=400, detail="请先填写 API Key")
    try:
        async with client_for(api_key, timeout=15.0, max_retries=0) as client:
            return await fetch_model_ids(client)
    except APIConnectionError as exc:
        raise HTTPException(status_code=400, detail="无法连接网关，请检查服务器网络或稍后重试") from exc
    except APIStatusError as exc:
        raise gateway_status_error(exc, "读取模型列表") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="网关返回的模型列表格式无法识别") from exc


async def model_list_diagnostic(client: AsyncOpenAI, model: str) -> str:
    try:
        ids = await fetch_model_ids(client)
    except (APIConnectionError, APIStatusError, ValueError):
        return "Responses 和 Chat Completions 均无法调用，请核对服务商的分组、接口权限和模型 ID"
    if model in ids:
        return "模型存在于网关列表，但 Responses 和 Chat Completions 均无法调用，请核对服务商的分组接口权限"
    if not ids:
        return "当前密钥的网关模型列表为空，请在服务商控制台核对密钥所属分组"
    return "当前密钥的网关模型列表中没有这个模型 ID。请点击「读取可用模型」，选择网关返回的 ID"


async def verify_connection(settings: GatewaySettings) -> GatewayProtocol:
    if not settings.apiKey or not settings.model:
        raise HTTPException(status_code=400, detail="请先填写 API Key 和模型 ID")
    probes = {"responses": probe_responses, "chat_completions": probe_chat_completions}
    protocols = sorted(probes, key=lambda protocol: protocol != settings.protocol)
    invalid_streams = []
    try:
        async with client_for(settings.apiKey, timeout=20.0, max_retries=0) as client:
            for protocol in protocols:
                try:
                    if await probes[protocol](client, settings.model):
                        return protocol
                except APIStatusError as exc:
                    if exc.status_code not in {404, 405, 501}:
                        raise
                    continue
                except (RuntimeError, ValueError, TypeError, AttributeError, IndexError):
                    pass
                invalid_streams.append(PROTOCOL_LABELS[protocol])
            if invalid_streams:
                raise HTTPException(status_code=400, detail=f"{'、'.join(invalid_streams)} 未通过流式工具调用测试")
            raise HTTPException(status_code=400, detail=await model_list_diagnostic(client, settings.model))
    except APIConnectionError as exc:
        raise HTTPException(status_code=400, detail="无法连接无审查模型，请检查服务器网络或稍后重试") from exc
    except APIStatusError as exc:
        raise gateway_status_error(exc, "无审查模型连接测试") from exc


async def update_settings(payload: GatewayUpdate) -> GatewaySettings:
    store = get_state_store()
    stored = store.get_metadata(METADATA_KEY)
    current = GatewaySettings.model_validate(stored or {})
    next_settings = payload.connection(current)
    next_settings.enabled = payload.enabled and not payload.clearApiKey
    if payload.clearApiKey:
        next_settings.apiKey = ""
        next_settings.protocol = "responses"
    connection_changed = (next_settings.model, next_settings.apiKey) != (current.model, current.apiKey)
    if (next_settings.enabled and not current.enabled) or (next_settings.apiKey and connection_changed):
        next_settings.protocol = await verify_connection(next_settings)
    with store.transaction() as connection:
        if store.get_metadata(METADATA_KEY, connection=connection) != stored:
            raise HTTPException(status_code=409, detail="配置已被其他管理员更新，请刷新后重试")
        store.set_metadata(METADATA_KEY, next_settings.model_dump(), connection=connection)
    return next_settings
