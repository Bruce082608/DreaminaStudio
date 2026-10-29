"""HTTP endpoints for the AI assistant sidebar (/studio-agent/*).

Conversation history lives on the server. The client may send its whole
message list (the AI SDK default), but only its newest user message is used,
so a client cannot rewrite what the model saw earlier.
"""

import re
from functools import cached_property
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, TypeAdapter, ValidationError
from pydantic_ai.messages import ModelMessage, ModelMessagesTypeAdapter, ModelRequest, UserPromptPart
from pydantic_ai.ui.vercel_ai import VercelAIAdapter
from pydantic_ai.ui.vercel_ai.request_types import TextUIPart, UIMessage

try:
    from .. import app_config, studio_actions, studio_agent, studio_director
    from ..app_config import get_state_store
    from ..runtime_state import uploaded_references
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
    import studio_actions
    import studio_agent
    import studio_director
    from app_config import get_state_store
    from runtime_state import uploaded_references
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
MAX_ATTACHMENTS_PER_MESSAGE = 9
# Attached uploads are written into the prompt as lines with this prefix, so the
# model sees their ids and the stored history keeps them for the sidebar.
ATTACHMENT_MARKER = studio_agent.ATTACHMENT_MARKER

message_limiter = BoundedFailureLimiter(
    window_seconds=3600,
    max_attempts=app_config.STUDIO_AGENT_MAX_MESSAGES_PER_HOUR,
)
action_limiter = BoundedFailureLimiter(window_seconds=3600, max_attempts=120)
# Single-process deployment: an in-memory set is enough to stop two writers
# (a chat stream, or the director following up on a plan) at once.
active_conversations = studio_agent.active_conversations
load_history = studio_agent.load_history
_ui_messages_adapter = TypeAdapter(List[UIMessage])


def latest_user_text(messages: List[UIMessage]) -> str:
    if not messages or messages[-1].role != "user":
        return ""
    text = "\n".join(
        part.text for part in messages[-1].parts if isinstance(part, TextUIPart)
    )
    # Typed lines must not pose as attachments; those come only from metadata.
    lines = [line for line in text.splitlines() if not line.lstrip().startswith(ATTACHMENT_MARKER)]
    text = "\n".join(lines)
    # Nor may they pose as the system's progress notices.
    for marker in (studio_actions.NOTICE_MARKER, studio_actions.NOTICE_DETAILS_MARKER):
        text = text.replace(marker, "")
    return text.strip()


def latest_attachment_ids(messages: List[UIMessage]) -> List[str]:
    if not messages or messages[-1].role != "user":
        return []
    metadata = messages[-1].metadata
    raw = metadata.get("referenceIds") if isinstance(metadata, dict) else None
    if raw is None:
        return []
    if not isinstance(raw, list) or not all(isinstance(item, str) for item in raw):
        raise HTTPException(status_code=400, detail="参考素材格式无效")
    return list(dict.fromkeys(item.strip() for item in raw if item.strip()))


def attachment_lines(reference_ids: List[str], user: UserRecord) -> List[str]:
    if len(reference_ids) > MAX_ATTACHMENTS_PER_MESSAGE:
        raise HTTPException(status_code=400, detail=f"每条消息最多附带 {MAX_ATTACHMENTS_PER_MESSAGE} 个参考素材")
    lines = []
    for reference_id in reference_ids:
        reference = uploaded_references.get(reference_id)
        if not reference or reference.userId != user.id:
            raise HTTPException(status_code=400, detail="参考素材不存在或已被清理，请重新上传")
        name = re.sub(r"[\r\n|]", " ", reference.name).strip() or reference_id
        lines.append(f"{ATTACHMENT_MARKER}{reference.id} | {reference.mediaType or 'image'} | {name}")
    return lines


def compose_user_prompt(text: str, attachments: List[str]) -> str:
    if not attachments:
        return text
    return "\n\n".join(part for part in (text, "\n".join(attachments)) if part)


class StudioChatAdapter(VercelAIAdapter[studio_agent.StudioAgentDeps, str]):
    """Vercel AI adapter that keeps only the newest user message from the client."""

    # Set by the chat endpoint once the attachments are checked.
    prompt_text: str = ""

    @cached_property
    def messages(self) -> List[ModelMessage]:
        if not self.prompt_text:
            return []
        return [ModelRequest(parts=[UserPromptPart(content=self.prompt_text)])]


class ChatOptions(BaseModel):
    reasoningEffort: Optional[Literal["low", "high", "max"]] = None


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
        options = ChatOptions.model_validate(await request.json())
        adapter = await StudioChatAdapter.from_request(
            request,
            agent=studio_agent.studio_agent,
            sdk_version=SDK_VERSION,
            allowed_file_url_schemes=frozenset(),
        )
    except (ValidationError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="请求格式无效") from exc

    run_input = adapter.run_input
    if run_input.trigger != "submit-message":
        raise HTTPException(status_code=400, detail="暂不支持重新生成回复")
    conversation_id = (run_input.id or "").strip()
    if not CONVERSATION_ID_PATTERN.fullmatch(conversation_id):
        raise HTTPException(status_code=400, detail="对话 id 无效")
    user_text = latest_user_text(run_input.messages)
    attachments = attachment_lines(latest_attachment_ids(run_input.messages), current_user)
    if not user_text and not attachments:
        raise HTTPException(status_code=400, detail="请输入消息内容")
    if len(user_text) > MAX_USER_MESSAGE_CHARS:
        raise HTTPException(status_code=400, detail=f"单条消息不能超过 {MAX_USER_MESSAGE_CHARS} 字")
    adapter.prompt_text = compose_user_prompt(user_text, attachments)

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
    model = studio_agent.prepare_model(studio_agent.build_model(), current_user)
    reasoning_effort = options.reasoningEffort or (conversation or {}).get("reasoningEffort", "high")
    if conversation_id in active_conversations:
        if studio_director.is_working(conversation_id):
            raise HTTPException(status_code=409, detail="AI 导演正在根据生成结果处理方案，请稍候再发消息")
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
    # Validate the new turn before opening the stream; never accept a request
    # that cannot fit even after dropping older turns.
    studio_agent.compact_history(history + adapter.messages)
    store.set_studio_conversation_reasoning(
        conversation_id=conversation_id, user_id=current_user.id, reasoning_effort=reasoning_effort,
    )
    active_conversations.add(conversation_id)
    message_limiter.record_failure(current_user.id)

    title = None
    if conversation["title"] == DEFAULT_CONVERSATION_TITLE:
        title = (user_text.splitlines() or ["参考素材"])[0][:40] or DEFAULT_CONVERSATION_TITLE

    def save_result(result: Any) -> None:
        messages = result.all_messages()
        studio_agent.record_request_estimates(messages[len(messages) - len(result.new_messages()):], model)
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
            deps=studio_agent.StudioAgentDeps(user=current_user, conversation_id=conversation_id),
            model=model,
            model_settings=studio_agent.conversation_model_settings(reasoning_effort),
            usage_limits=studio_agent.usage_limits_for(reasoning_effort),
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
        "reasoningEffort": conversation["reasoningEffort"],
        "contextUsage": studio_agent.context_usage(conversation["messages"]),
    }


@router.get("/history")
def get_history_index(current_user: UserRecord = Depends(get_current_user)) -> Dict[str, Any]:
    """Which conversation each approved plan belongs to, for grouping the workspace history.

    Not gated on the assistant being enabled: history keeps its grouping even
    after an admin switches the AI 导演 off.
    """
    return {"plans": studio_actions.history_index(current_user)}


@router.get("/conversations/{conversation_id}/activity")
def get_conversation_activity(
    conversation_id: str,
    current_user: UserRecord = Depends(get_current_user),
) -> Dict[str, Any]:
    """Cheap check the sidebar polls while a plan is being followed up."""
    ensure_enabled()
    store = get_state_store()
    conversation = store.get_studio_conversation(conversation_id)
    if not conversation or conversation["userId"] != current_user.id:
        # Not sent yet (a new conversation) or not this user's: nothing to follow.
        return {"exists": False, "messageCount": 0, "updatedAt": None, "directorWorking": False, "following": False,
                "contextUsage": studio_agent.context_usage("[]")}
    following = any(
        studio_actions.autopilot_enabled(action["payload"])
        for action in store.list_studio_actions(
            user_id=current_user.id,
            kind=studio_actions.KIND_PLAN,
            statuses=[studio_actions.STATUS_RUNNING],
            conversation_id=conversation_id,
        )
    )
    return {
        "exists": True,
        "messageCount": conversation["messageCount"],
        "updatedAt": conversation["updatedAt"],
        "directorWorking": studio_director.is_working(conversation_id),
        "following": following,
        "contextUsage": studio_agent.context_usage(conversation["messages"]),
    }


@router.delete("/conversations/{conversation_id}")
def delete_conversation(conversation_id: str, current_user: UserRecord = Depends(get_current_user)) -> Dict[str, bool]:
    ensure_enabled()
    get_owned_conversation(conversation_id, current_user)
    get_state_store().delete_studio_conversation(conversation_id=conversation_id, user_id=current_user.id)
    return {"deleted": True}


# ------------------------------------------------------------------
# Pending actions: the user's approve / dismiss clicks on the sidebar cards
# ------------------------------------------------------------------

def check_action_rate(user: UserRecord) -> None:
    allowed, retry_after = action_limiter.is_allowed(user.id)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="操作太频繁，请稍后再试",
            headers={"Retry-After": str(retry_after)},
        )
    action_limiter.record_failure(user.id)


@router.get("/actions/{action_id}")
def get_action(action_id: str, current_user: UserRecord = Depends(get_current_user)) -> Dict[str, Any]:
    ensure_enabled()
    action = studio_actions.get_owned_action(action_id, current_user)
    return studio_actions.action_view(action, current_user)


@router.post("/actions/{action_id}/approve")
async def approve_action(action_id: str, current_user: UserRecord = Depends(get_current_user)) -> Dict[str, Any]:
    ensure_enabled()
    check_action_rate(current_user)
    return await studio_actions.approve(action_id, current_user)


class AutopilotUpdate(BaseModel):
    enabled: bool


@router.post("/actions/{action_id}/autopilot")
async def update_action_autopilot(
    action_id: str,
    payload: AutopilotUpdate,
    current_user: UserRecord = Depends(get_current_user),
) -> Dict[str, Any]:
    ensure_enabled()
    check_action_rate(current_user)
    return await studio_actions.set_autopilot(action_id, current_user, payload.enabled)


@router.post("/actions/{action_id}/dismiss")
def dismiss_action(action_id: str, current_user: UserRecord = Depends(get_current_user)) -> Dict[str, Any]:
    ensure_enabled()
    check_action_rate(current_user)
    return studio_actions.dismiss(action_id, current_user)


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
