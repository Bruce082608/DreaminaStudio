"""HTTP endpoints for the AI assistant sidebar (/studio-agent/*).

Conversation history lives on the server. The client may send its whole
message list (the AI SDK default), but only its newest user message is used,
so a client cannot rewrite what the model saw earlier.
"""

import re
from functools import cached_property
from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import TypeAdapter, ValidationError
from pydantic_ai.messages import ModelMessage, ModelMessagesTypeAdapter, ModelRequest, UserPromptPart
from pydantic_ai.ui.vercel_ai import VercelAIAdapter
from pydantic_ai.ui.vercel_ai.request_types import TextUIPart, UIMessage

try:
    from .. import app_config, studio_agent
    from ..app_config import get_state_store
    from ..deps import get_current_user, require_admin
    from ..schemas import StudioAgentSettingsPublic, StudioAgentSettingsUpdate, UserRecord
    from ..security_utils import BoundedFailureLimiter
    from ..settings_service import (
        effective_studio_agent_config,
        fetch_deepseek_models,
        studio_agent_settings_public,
        update_studio_agent_settings,
    )
except ImportError:  # pragma: no cover - flat layout fallback (uvicorn main:app)
    import app_config
    import studio_agent
    from app_config import get_state_store
    from deps import get_current_user, require_admin
    from schemas import StudioAgentSettingsPublic, StudioAgentSettingsUpdate, UserRecord
    from security_utils import BoundedFailureLimiter
    from settings_service import (
        effective_studio_agent_config,
        fetch_deepseek_models,
        studio_agent_settings_public,
        update_studio_agent_settings,
    )

router = APIRouter(prefix="/studio-agent", tags=["studio-agent"])
admin_router = APIRouter(prefix="/admin/studio-agent", tags=["studio-agent"])

SDK_VERSION = 6
CONVERSATION_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
DEFAULT_CONVERSATION_TITLE = "新对话"
MAX_USER_MESSAGE_CHARS = 4000

message_limiter = BoundedFailureLimiter(
    window_seconds=3600,
    max_attempts=app_config.STUDIO_AGENT_MAX_MESSAGES_PER_HOUR,
)
# Single-process deployment: an in-memory set is enough to stop two streams
# writing the same conversation at once.
active_conversations: set[str] = set()
_ui_messages_adapter = TypeAdapter(List[UIMessage])


def latest_user_text(messages: List[UIMessage]) -> str:
    if not messages or messages[-1].role != "user":
        return ""
    return "\n".join(
        part.text for part in messages[-1].parts if isinstance(part, TextUIPart)
    ).strip()


class StudioChatAdapter(VercelAIAdapter[studio_agent.StudioAgentDeps, str]):
    """Vercel AI adapter that keeps only the newest user message from the client."""

    @cached_property
    def messages(self) -> List[ModelMessage]:
        text = latest_user_text(self.run_input.messages)
        if not text:
            return []
        return [ModelRequest(parts=[UserPromptPart(content=text)])]


def load_history(conversation: Dict[str, Any]) -> List[ModelMessage]:
    return list(ModelMessagesTypeAdapter.validate_json(conversation.get("messages") or "[]"))


def ensure_enabled() -> None:
    if not effective_studio_agent_config().enabled:
        raise HTTPException(status_code=503, detail="AI 导演暂未开放")


def get_owned_conversation(conversation_id: str, user: UserRecord) -> Dict[str, Any]:
    conversation = get_state_store().get_studio_conversation(conversation_id)
    if not conversation or conversation["userId"] != user.id:
        raise HTTPException(status_code=404, detail="对话不存在")
    return conversation


@router.post("/chat")
async def chat(request: Request, current_user: UserRecord = Depends(get_current_user)) -> Response:
    ensure_enabled()
    try:
        adapter = await StudioChatAdapter.from_request(
            request,
            agent=studio_agent.studio_agent,
            sdk_version=SDK_VERSION,
            allowed_file_url_schemes=frozenset(),
        )
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail="请求格式无效") from exc

    run_input = adapter.run_input
    if run_input.trigger != "submit-message":
        raise HTTPException(status_code=400, detail="暂不支持重新生成回复")
    conversation_id = (run_input.id or "").strip()
    if not CONVERSATION_ID_PATTERN.fullmatch(conversation_id):
        raise HTTPException(status_code=400, detail="对话 id 无效")
    user_text = latest_user_text(run_input.messages)
    if not user_text:
        raise HTTPException(status_code=400, detail="请输入消息内容")
    if len(user_text) > MAX_USER_MESSAGE_CHARS:
        raise HTTPException(status_code=400, detail=f"单条消息不能超过 {MAX_USER_MESSAGE_CHARS} 字")

    store = get_state_store()
    conversation = store.get_studio_conversation(conversation_id)
    if conversation is not None:
        if conversation["userId"] != current_user.id:
            raise HTTPException(status_code=404, detail="对话不存在")
        if conversation["messageCount"] >= app_config.STUDIO_AGENT_MAX_STORED_MESSAGES:
            raise HTTPException(status_code=409, detail="这个对话已经很长了，请新建对话继续")

    allowed, retry_after = message_limiter.is_allowed(current_user.id)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="发送太频繁，请稍后再试",
            headers={"Retry-After": str(retry_after)},
        )
    model = studio_agent.build_model()
    if conversation_id in active_conversations:
        raise HTTPException(status_code=409, detail="上一条消息还在回复中，请稍候")

    if conversation is None:
        conversation = store.create_studio_conversation(
            conversation_id=conversation_id,
            user_id=current_user.id,
            title=DEFAULT_CONVERSATION_TITLE,
        )
        if conversation["userId"] != current_user.id:
            # Another user created this id between the read and the insert.
            raise HTTPException(status_code=404, detail="对话不存在")
    history = load_history(conversation)
    active_conversations.add(conversation_id)
    message_limiter.record_failure(current_user.id)

    title = None
    if conversation["title"] == DEFAULT_CONVERSATION_TITLE:
        title = user_text.splitlines()[0][:40] or DEFAULT_CONVERSATION_TITLE

    def save_result(result: Any) -> None:
        messages = result.all_messages()
        store.save_studio_conversation_messages(
            conversation_id=conversation_id,
            user_id=current_user.id,
            messages_json=ModelMessagesTypeAdapter.dump_json(messages).decode("utf-8"),
            message_count=len(messages),
            title=title,
        )

    try:
        stream = adapter.run_stream(
            message_history=history,
            conversation_id=conversation_id,
            deps=studio_agent.StudioAgentDeps(user=current_user),
            model=model,
            usage_limits=studio_agent.USAGE_LIMITS,
            on_complete=save_result,
        )
    except BaseException:
        active_conversations.discard(conversation_id)
        raise

    async def release_when_done():
        try:
            async for event in stream:
                yield event
        finally:
            active_conversations.discard(conversation_id)

    return adapter.streaming_response(release_when_done())


@router.get("/conversations")
def list_conversations(current_user: UserRecord = Depends(get_current_user)) -> List[Dict[str, Any]]:
    ensure_enabled()
    return [
        {key: value for key, value in conversation.items() if key != "userId"}
        for conversation in get_state_store().list_studio_conversations(user_id=current_user.id)
    ]


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: str, current_user: UserRecord = Depends(get_current_user)) -> Dict[str, Any]:
    ensure_enabled()
    conversation = get_owned_conversation(conversation_id, current_user)
    ui_messages = VercelAIAdapter.dump_messages(load_history(conversation), sdk_version=SDK_VERSION)
    return {
        "id": conversation["id"],
        "title": conversation["title"],
        "updatedAt": conversation["updatedAt"],
        "messages": _ui_messages_adapter.dump_python(ui_messages, mode="json", by_alias=True),
    }


@router.delete("/conversations/{conversation_id}")
def delete_conversation(conversation_id: str, current_user: UserRecord = Depends(get_current_user)) -> Dict[str, bool]:
    ensure_enabled()
    get_owned_conversation(conversation_id, current_user)
    get_state_store().delete_studio_conversation(conversation_id=conversation_id, user_id=current_user.id)
    return {"deleted": True}


# ------------------------------------------------------------------
# Admin configuration (the API key is write-only)
# ------------------------------------------------------------------

@admin_router.get("/config", response_model=StudioAgentSettingsPublic)
def get_studio_agent_config(_: UserRecord = Depends(require_admin)):
    return studio_agent_settings_public()


@admin_router.put("/config", response_model=StudioAgentSettingsPublic)
async def put_studio_agent_config(
    payload: StudioAgentSettingsUpdate,
    _: UserRecord = Depends(require_admin),
):
    return await update_studio_agent_settings(payload)


@admin_router.post("/config/test")
async def test_studio_agent_config(_: UserRecord = Depends(require_admin)) -> Dict[str, Any]:
    config = effective_studio_agent_config()
    if not config.api_key:
        raise HTTPException(status_code=400, detail="还没有配置 DeepSeek API Key")
    models = await fetch_deepseek_models(config.base_url, config.api_key)
    return {"ok": config.model in models, "model": config.model, "models": models}
