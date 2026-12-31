"""HTTP endpoints for the AI assistant sidebar (/studio-agent/*).

Conversation history lives on the server. The client may send its whole
message list (the AI SDK default), but only its newest user message is used,
so a client cannot rewrite what the model saw earlier.
"""

import logging
import re
from contextlib import AsyncExitStack
from dataclasses import dataclass, replace
from uuid import UUID
try:
    from ..performance import finish_before_cancel, run_blocking
except ImportError:  # pragma: no cover
    from performance import finish_before_cancel, run_blocking
from functools import cached_property
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field, ValidationError
from pydantic_ai.messages import ModelMessage, ModelMessagesTypeAdapter, ModelRequest, ModelResponse, TextPart, ToolCallPart, ToolReturnPart, UserPromptPart
from pydantic_ai.ui.vercel_ai import VercelAIAdapter
from pydantic_ai.ui.vercel_ai.request_types import TextUIPart, UIMessage
from pydantic_ai.ui.vercel_ai.response_types import DoneChunk, FinishChunk, StartChunk, TextDeltaChunk, TextEndChunk, TextStartChunk
from pydantic_ai.ui.vercel_ai.response_types import ToolInputAvailableChunk, ToolOutputAvailableChunk

try:
    from .. import account_service, agent_service, app_config, studio_actions, studio_agent, studio_conversations, studio_director, conversation_view, studio_gateway
    from ..app_config import get_state_store
    from ..studio_references import new_brief, select_images
    from ..runtime_state import uploaded_references
    from ..studio_director_identity import DirectorIdentity, public_messages
    from ..deps import get_current_user, require_super_admin
    from ..schemas import (
        DirectorModelChoice,
        StudioAgentInstructionsPublic,
        StudioAgentInstructionsUpdate,
        StudioAgentSettingsPublic,
        StudioAgentSettingsUpdate,
        UserRecord,
    )
    from ..security_utils import BoundedFailureLimiter
    from ..settings_service import (
        clear_custom_studio_agent_instructions,
        effective_studio_agent_config,
        fetch_deepseek_models,
        save_custom_studio_agent_instructions,
        studio_agent_instructions_public,
        studio_agent_settings_public,
        update_studio_agent_settings,
    )
except ImportError:  # pragma: no cover - flat layout fallback (uvicorn main:app)
    import account_service
    import agent_service
    import app_config
    import studio_actions
    import studio_agent
    import studio_conversations
    import studio_director
    import conversation_view
    import studio_gateway
    from app_config import get_state_store
    from studio_references import new_brief, select_images
    from runtime_state import uploaded_references
    from studio_director_identity import DirectorIdentity, public_messages
    from deps import get_current_user, require_super_admin
    from schemas import (
        DirectorModelChoice,
        StudioAgentInstructionsPublic,
        StudioAgentInstructionsUpdate,
        StudioAgentSettingsPublic,
        StudioAgentSettingsUpdate,
        UserRecord,
    )
    from security_utils import BoundedFailureLimiter
    from settings_service import (
        clear_custom_studio_agent_instructions,
        effective_studio_agent_config,
        fetch_deepseek_models,
        save_custom_studio_agent_instructions,
        studio_agent_instructions_public,
        studio_agent_settings_public,
        update_studio_agent_settings,
    )

logger = logging.getLogger("dreamina_backend")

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
STOP_RETRIES_COMMAND = re.compile(
    r"(?:AI\s*导演[\s，,：:]*)?(?:请|麻烦)?\s*(?:你|帮我)?\s*(?:先|马上|立即|立刻)?\s*"
    r"(?:停止|暂停|停掉|关闭|取消|不要|不用|别)\s*(?:(?:继续|尝试|再|所有|全部|这批|当前的?)\s*)*"
    r"(?:自动\s*跟进|(?:自动\s*)?(?:重试|(?:重新|再次|再)\s*提交)"
    r"(?:\s*(?:所有|失败的?|这批|这些|当前的?))?\s*(?:任务|镜头|参考图)?)"
    r"\s*(?:了|吧)?[\s。！!.]*",
    re.IGNORECASE,
)
STOP_RETRIES_REPLY = "已停止当前对话中 {count} 个方案的自动重试。已提交的任务会继续处理。"
_STOP_ONE_TARGET = r"(?:任务|视频|方案)\s*((?:act|agent)-[a-zA-Z0-9_-]+)"
_STOP_ONE_VERB = r"(?:请(?:帮我)?|帮我)?\s*(?:停止|关闭|暂停|取消|停掉)"
STOP_ONE_RETRY_COMMAND = re.compile(
    rf"(?:{_STOP_ONE_VERB}\s*{_STOP_ONE_TARGET}\s*的?|{_STOP_ONE_TARGET}[\s，,：:]*{_STOP_ONE_VERB})"
    r"\s*自动\s*(?:跟进|重试|重新提交)[\s。！!.]*"
)

message_limiter = BoundedFailureLimiter(
    window_seconds=3600,
    max_attempts=app_config.STUDIO_AGENT_MAX_MESSAGES_PER_HOUR,
)
action_limiter = BoundedFailureLimiter(window_seconds=3600, max_attempts=120)
# Single-process deployment: an in-memory set is enough to stop two writers
# (a chat stream, or the director following up on a plan) at once.
active_conversations = studio_agent.active_conversations
load_history = studio_agent.load_history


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
    previews = metadata.get("references") if isinstance(metadata, dict) else None
    if raw is None and not previews:
        return []
    if not isinstance(raw, list) or not all(isinstance(item, str) and item.strip() for item in raw):
        raise HTTPException(status_code=400, detail="参考素材格式无效")
    if previews and (not isinstance(previews, list) or
                     [item.get("id") if isinstance(item, dict) else None for item in previews] != raw):
        raise HTTPException(status_code=400, detail="预览和实际提交的参考素材不一致，请重新选择")
    return list(dict.fromkeys(item.strip() for item in raw))


def attachment_lines(reference_ids: List[str], user: UserRecord) -> List[str]:
    if len(reference_ids) > MAX_ATTACHMENTS_PER_MESSAGE:
        raise HTTPException(status_code=400, detail=f"每条消息最多附带 {MAX_ATTACHMENTS_PER_MESSAGE} 个参考素材")
    lines = []
    for position, reference_id in enumerate(reference_ids, 1):
        reference = uploaded_references.get(reference_id)
        if not reference or reference.userId != user.id:
            raise HTTPException(status_code=400, detail=f"第 {position} 个参考素材不存在或已被清理，请重新上传")
        if (reference.mediaType or "image") == "image" and not agent_service.reference_file_available(reference):
            raise HTTPException(status_code=400, detail=f"参考图「{reference.name}」文件缺失或不完整，请重新上传")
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
    messageId: Optional[str] = None
    reasoningEffort: Optional[Literal["low", "high", "max"]] = None
    videoMode: Optional[studio_agent.DirectorVideoMode] = None
    modelChoice: Optional[DirectorModelChoice] = None
    executionMode: Optional[studio_agent.DirectorExecutionMode] = None
    # Old clients never disclosed that a successfully rendered clip could
    # trigger a new paid production. This opt-in belongs to this turn only.
    qualityPolicy: Optional[Literal["director-v1"]] = None


def ensure_enabled() -> None:
    if not effective_studio_agent_config().enabled:
        raise HTTPException(status_code=503, detail="AI 导演暂未开放")


@router.get("/models")
def model_availability(current_user: UserRecord = Depends(get_current_user)) -> Dict[str, bool]:
    ensure_enabled()
    access = studio_gateway.load_settings().access_for(current_user)
    if access == "setup_required":
        return {"uncensoredEnabled": False, "uncensoredEligible": False, "uncensoredSetupRequired": True}
    return {"uncensoredEnabled": access != "closed", "uncensoredEligible": access == "available"}


def get_owned_conversation(conversation_id: str, user: UserRecord) -> Dict[str, Any]:
    conversation = get_state_store().get_studio_conversation(conversation_id)
    if not conversation or conversation["userId"] != user.id:
        raise HTTPException(status_code=404, detail="对话不存在")
    return conversation


@router.post("/chat")
async def chat(request: Request, current_user: UserRecord = Depends(get_current_user)) -> Response:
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
    if len(user_text) > MAX_USER_MESSAGE_CHARS:
        raise HTTPException(status_code=400, detail=f"单条消息不能超过 {MAX_USER_MESSAGE_CHARS} 字")
    reference_ids = latest_attachment_ids(run_input.messages)
    if not reference_ids:
        named = STOP_ONE_RETRY_COMMAND.fullmatch(user_text)
        if named or STOP_RETRIES_COMMAND.fullmatch(user_text):
            target = (named[1] or named[2]) if named else ""
            return await finish_before_cancel(stop_retries_from_chat(
                adapter, conversation_id, current_user, user_text, target=target,
            ))

    ensure_enabled()
    store = get_state_store()
    task_target = None
    if studio_agent.DirectorIntent.from_message(user_text, has_images=bool(reference_ids)).needs_task_target():
        task_target = await run_blocking(
            "director_target_snapshot", studio_agent.studio_follow_up_scope.capture_task_target,
            store, current_user.id, conversation_id, user_text,
        )
    follow_up_scope = None
    if "超分" in user_text or "转正片" in user_text:
        follow_up_scope = await run_blocking(
            "director_conversion_snapshot", studio_agent.studio_follow_up_scope.capture_scope,
            store, current_user.id, conversation_id, user_text,
        )
    attachments = await run_blocking("director_attachments", attachment_lines, reference_ids, current_user) if reference_ids else []
    if not user_text and not attachments:
        raise HTTPException(status_code=400, detail="请输入消息内容")
    adapter.prompt_text = compose_user_prompt(user_text, attachments)

    try:
        conversation = await run_blocking(
            "director_conversation_load", store.get_studio_conversation,
            conversation_id, reject_retired_for=current_user.id,
        )
        turn = studio_agent.DirectorTurn.from_chat(
            run_input.messages[-1].id, user_text, reference_ids, transport_id=options.messageId or "",
        )
    except studio_agent.DirectorConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    if conversation is not None:
        if conversation["userId"] != current_user.id:
            raise HTTPException(status_code=404, detail="对话不存在")
        if conversation_id not in active_conversations:
            try:
                recovered = await run_blocking(
                    "director_receipt", recover_submission, current_user, conversation, turn, adapter.prompt_text,
                )
            except studio_agent.DirectorConflict as exc:
                raise HTTPException(409, str(exc)) from exc
            if recovered:
                return text_reply(adapter, "recovered", *recovered)
        if conversation["messageCount"] >= app_config.STUDIO_AGENT_MAX_STORED_MESSAGES:
            raise HTTPException(status_code=409, detail="这个对话已经很长了，请新建对话继续")

    allowed, retry_after = message_limiter.is_allowed(current_user.id)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="发送太频繁，请稍后再试",
            headers={"Retry-After": str(retry_after)},
        )
    if conversation_id in active_conversations:
        if studio_director.is_working(conversation_id):
            raise HTTPException(status_code=409, detail="AI 导演正在根据生成结果处理方案，请稍候再发消息")
        raise HTTPException(status_code=409, detail="上一条消息还在回复中，请稍候")
    reasoning_effort = options.reasoningEffort or (conversation or {}).get("reasoningEffort", "high")
    video_mode = options.videoMode or (conversation or {}).get("videoMode", "preset")
    model_choice = options.modelChoice or (conversation or {}).get("modelChoice", "normal")
    # Legacy clients cannot display the spending mode. A saved auto setting
    # from another client is not consent to spend on this message.
    requested_execution_mode = options.executionMode
    if requested_execution_mode is None and (conversation or {}).get("executionMode") == "auto":
        requested_execution_mode = "confirm"
    execution_mode: studio_agent.DirectorExecutionMode = requested_execution_mode or "confirm"

    resources = AsyncExitStack()
    active_conversations.add(conversation_id)
    try:
        model = await resources.enter_async_context(studio_agent.select_model(current_user, model_choice))
        if conversation is None:
            try:
                conversation = store.create_studio_conversation(
                    conversation_id=conversation_id,
                    user_id=current_user.id,
                    title=DEFAULT_CONVERSATION_TITLE,
                    require_new=True,
                )
            except studio_agent.DirectorConflict as exc:
                raise HTTPException(409, str(exc)) from exc
            if conversation["userId"] != current_user.id:
                raise HTTPException(status_code=404, detail="对话不存在")
            try:
                await studio_conversations.prune_conversations(current_user)
            except Exception:
                logger.exception("Could not trim old AI director conversations for user %s", current_user.id)
        stored_user = await run_blocking('director_account_settings', store.get_user, user_id=current_user.id)
        director_defaults = account_service.load_settings(stored_user).directorDefaults.model_dump(exclude_defaults=True)
        history = await run_blocking('director_history_load', load_history, conversation)
        await run_blocking('director_compact', studio_agent.compact_history, history + adapter.messages, model_choice)
        try:
            saved = await run_blocking(
                "director_options_save", store.set_studio_conversation_options,
                conversation_id=conversation_id, user_id=current_user.id, expected=conversation,
                reasoning_effort=reasoning_effort, video_mode=video_mode, model_choice=model_choice,
                execution_mode=requested_execution_mode,
            )
        except studio_agent.DirectorConflict as exc:
            raise HTTPException(409, str(exc)) from exc
        if not saved:
            raise HTTPException(409, "该对话已删除，请新建对话后再发送。")
    except BaseException:
        active_conversations.discard(conversation_id)
        await resources.aclose()
        raise
    message_limiter.record_failure(current_user.id)

    title = None
    if conversation["title"] == DEFAULT_CONVERSATION_TITLE:
        title = (user_text.splitlines() or ["参考素材"])[0][:40] or DEFAULT_CONVERSATION_TITLE

    async def save_result(result: Any) -> None:
        studio_agent.record_request_estimates(result.new_messages(), model)
        await run_blocking(
            "director_history_save", store.append_studio_conversation_messages,
            conversation_id=conversation_id, user_id=current_user.id, title=title,
            director_request_id=turn.request_id, expected_created_at=conversation["createdAt"],
            messages=ModelMessagesTypeAdapter.dump_python(result.all_messages()[len(history):], mode="json"),
        )

    try:
        identity = DirectorIdentity(history)
        images = select_images(user_text, attachments, history, (
            (agent_service.asset_stem(ref.name), ref.id) for ref in uploaded_references.values()
            if ref.userId == current_user.id and ref.inLibrary and (ref.mediaType or "image") == "image"
        ))
        if attachments or images.required or images.excluded:
            logger.info("Director %s references: attachments=%d required_images=%d excluded_images=%d vision=%s",
                        conversation_id, len(attachments), len(images.required), len(images.excluded), model.images)
        stream = adapter.run_stream(
            message_history=history,
            conversation_id=conversation_id,
            deps=studio_agent.StudioAgentDeps(
                follow_up_scope=follow_up_scope,
                user=current_user, conversation_id=conversation_id, director_defaults=director_defaults,
                video_mode=video_mode, execution_mode=execution_mode,
                managed_production=execution_mode == "auto" and options.qualityPolicy == "director-v1",
                images=images, current_brief=user_text, new_brief=new_brief(user_text, attachments),
                intent=studio_agent.DirectorIntent.from_message(
                    user_text, has_images=bool(images.required),
                    quality_first=execution_mode == "auto" and options.qualityPolicy == "director-v1",
                    answering=any(isinstance(part, ToolReturnPart) and part.tool_name == "ask_clarification"
                                  for message in history[-2:] for part in message.parts),
                ),
                turn=replace(turn, conversation_id=conversation_id, conversation_created_at=conversation["createdAt"],
                             conversation_updated_at=conversation["updatedAt"], execution_mode=execution_mode,
                             target=task_target),
            ),
            model=model,
            model_settings=model.reply_settings(reasoning_effort),
            usage_limits=studio_agent.usage_limits_for(reasoning_effort),
            on_complete=save_result,
        )
    except BaseException:
        active_conversations.discard(conversation_id)
        await resources.aclose()
        raise

    async def release_when_done():
        try:
            async for event in identity.stream(stream):
                yield event
        finally:
            active_conversations.discard(conversation_id)
            await resources.aclose()

    return adapter.streaming_response(release_when_done())


async def stop_retries_from_chat(
    adapter: StudioChatAdapter, conversation_id: str, user: UserRecord, user_text: str, *, target: str = "",
) -> Response:
    store = get_state_store()
    conversation = await run_blocking("director_stop_context", store.get_studio_conversation_metadata, conversation_id)
    if conversation and conversation["userId"] != user.id:
        raise HTTPException(status_code=404, detail="对话不存在")
    count = 0
    if target.startswith("act-"):
        action = await run_blocking("director_stop_action", studio_actions.get_owned_action, target, user)
        if not conversation or action["conversationId"] != conversation_id:
            raise HTTPException(404, "当前对话中没有这个方案")
        await studio_actions.set_autopilot(target, user, False)
        reply = f"已停止方案 {target} 的自动跟进。已提交的任务会继续处理。"
    elif target:
        # Only standalone videos qualify. Never turn an in-plan shot ID into
        # permission to stop an entire plan or another conversation.
        try:
            await run_blocking("director_stop_video", studio_agent.run_retries.set_enabled, target, user, False)
        except HTTPException as exc:
            if exc.status_code == 403:
                raise HTTPException(404, "生成任务不存在") from exc
            raise
        reply = f"已停止任务 {target} 的自动重试。已提交的任务会继续处理。"
    else:
        count = await studio_actions.stop_conversation_retries(conversation_id, user) if conversation else 0
        reply = STOP_RETRIES_REPLY.format(count=count) if count else "当前对话没有需要停止的自动重试。"
    if conversation and (target or count):
        messages = [
            ModelRequest(parts=[UserPromptPart(content=user_text)]),
            ModelResponse(parts=[TextPart(content=reply)]),
        ]
        await run_blocking(
            "director_history_save", store.append_studio_conversation_messages,
            conversation_id=conversation_id, user_id=user.id,
            messages=ModelMessagesTypeAdapter.dump_python(messages, mode="json"),
        )

    return text_reply(adapter, "stop-retries", reply)


def recover_submission(user: UserRecord, conversation: dict, turn: studio_agent.DirectorTurn, prompt: str):
    """Rebuild a dropped card from current server state, without calling the model."""
    store = get_state_store()
    cid = conversation["id"]
    receipt = store.find_director_submission(user.id, cid, turn)
    if not receipt:
        return None
    view = None
    if receipt["actionId"]:
        action = studio_actions.get_owned_action(receipt["actionId"], user)
        if action["conversationId"] != cid or action["payload"].get("historyScrubbed"):
            raise studio_agent.DirectorConflict("原方案的对话记录已清理，请查看任务历史。")
        view = studio_actions.action_view(action, user, include_takes=False)
    if receipt["retryShot"] and not receipt["runId"]:
        prefix = f"第 {receipt['retryShot']} 镜的这次重试"
        if receipt["retryPending"]:
            reply = prefix + "正在等待提交，请在方案卡片查看进度。"
        else:
            reply = prefix + "未提交，未扣费。请在方案卡片上确认后再试。"
    else:
        original = "任务 " + receipt["runId"] if receipt["runId"] else "方案 " + receipt["actionId"]
        reply = f"本轮创作请求已受理，未重复扣费。请核对原{original}。"
        if view and view["status"] == "pending":
            reply += "请在方案卡片上确认后再生成。"
        else:
            reply += "如需再做一份，请在原任务完成后发送新消息。"
    call_id = "recover-" + receipt["requestId"]
    history = None
    if not receipt["responseSaved"]:
        messages: list[ModelMessage] = [ModelRequest(parts=[UserPromptPart(content=prompt)])]
        if view:
            messages.extend([
                ModelResponse(parts=[ToolCallPart(tool_name="propose_production_plan", args={}, tool_call_id=call_id)]),
                ModelRequest(parts=[ToolReturnPart(tool_name="propose_production_plan", content=view, tool_call_id=call_id)]),
            ])
        messages.append(ModelResponse(parts=[TextPart(content=reply)]))
        history = ModelMessagesTypeAdapter.dump_python(messages, mode="json")
    store.acknowledge_director_replay(
        user.id, cid, conversation["createdAt"], turn, receipt, history=history,
        action_revision=view["updatedAt"] if view else None,
    )
    return reply, view, call_id


def text_reply(adapter: StudioChatAdapter, part_id: str, reply: str,
               view: Optional[dict] = None, call_id: str = "") -> Response:
    async def stream():
        yield StartChunk()
        if view:
            yield ToolInputAvailableChunk(tool_call_id=call_id, tool_name="propose_production_plan", input={})
            yield ToolOutputAvailableChunk(tool_call_id=call_id, output=view)
        yield TextStartChunk(id=part_id)
        yield TextDeltaChunk(id=part_id, delta=reply)
        yield TextEndChunk(id=part_id)
        yield FinishChunk(finish_reason="stop")
        yield DoneChunk()

    return adapter.streaming_response(stream())


@router.get("/conversations")
def list_conversations(current_user: UserRecord = Depends(get_current_user)) -> List[Dict[str, Any]]:
    ensure_enabled()
    return [
        {key: value for key, value in conversation.items() if key != "userId"}
        for conversation in get_state_store().list_studio_conversations(user_id=current_user.id, limit=None)
    ]


class ConversationUpdate(BaseModel):
    title: Optional[str] = Field(None, max_length=80)
    pinned: Optional[bool] = None


@router.patch("/conversations/{conversation_id}")
async def update_conversation(
    conversation_id: str, update: ConversationUpdate, current_user: UserRecord = Depends(get_current_user),
) -> Dict[str, Any]:
    ensure_enabled()
    title = update.title.strip() if update.title is not None else None
    if title == "" or (title is None and update.pinned is None):
        raise HTTPException(status_code=422, detail="请提供会话名称或置顶状态")
    if (current_user.id, conversation_id) in studio_conversations.deleting_conversations:
        raise HTTPException(status_code=409, detail="对话正在删除")
    result = get_state_store().update_studio_conversation(
        conversation_id=conversation_id, user_id=current_user.id, title=title, pinned=update.pinned,
    )
    if result is None:
        raise HTTPException(status_code=404, detail="对话不存在")
    return result


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: str, current_user: UserRecord = Depends(get_current_user),
                     limit: Optional[int] = Query(None,ge=1,le=100), before: Optional[int] = Query(None,ge=0),
                     version: Optional[float] = None) -> Dict[str, Any]:
    ensure_enabled()
    if isinstance(limit, int):
        view = conversation_view.page(conversation_id, current_user.id, limit=limit, before=before, version=version)
    else:
        conversation = get_owned_conversation(conversation_id, current_user)
        view = {
            "id": conversation["id"],
            "title": conversation["title"],
            "updatedAt": conversation["updatedAt"],
            "messages": public_messages(load_history(conversation), sdk_version=SDK_VERSION),
            "reasoningEffort": conversation["reasoningEffort"],
            "videoMode": conversation["videoMode"],
            "modelChoice": conversation["modelChoice"],
            "executionMode": conversation.get("executionMode"),
            "contextUsage": studio_agent.context_usage(conversation["messages"], conversation["modelChoice"]),
        }
    plans = get_state_store().list_studio_actions(
        user_id=current_user.id, conversation_id=conversation_id,
        kind=studio_actions.KIND_PLAN, newest_first=True, limit=1,
    )
    plan = plans[0] if plans else None
    view["latestPlan"] = {
        "actionId": plan["id"], "kind": plan["kind"], "title": plan["payload"].get("title", ""),
        "status": plan["status"], "createdAt": plan["createdAt"], "updatedAt": plan["updatedAt"],
    } if plan else None
    return view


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
    conversation = store.get_studio_conversation_metadata(conversation_id)
    if not conversation or conversation["userId"] != current_user.id:
        # Not sent yet (a new conversation) or not this user's: nothing to follow.
        return {"exists": False, "messageCount": 0, "updatedAt": None, "directorWorking": False, "following": False,
                "contextUsage": studio_agent.context_usage("[]")}
    following = any(
        studio_actions.autopilot_enabled(action["payload"])
        and (action["status"] == studio_actions.STATUS_RUNNING or bool(action["payload"].get("events")))
        for action in store.list_studio_actions(
            user_id=current_user.id,
            kind=studio_actions.KIND_PLAN,
            statuses=[studio_actions.STATUS_RUNNING, studio_actions.STATUS_PARTIAL],
            conversation_id=conversation_id,
        )
    )
    conversation, ui_count, context_usage = conversation_view.ensure_view(conversation_id,current_user.id)
    return {
        "exists": True,
        "uiMessageCount": ui_count,
        "messageCount": conversation["messageCount"],
        "updatedAt": conversation["updatedAt"],
        "videoMode": conversation["videoMode"],
        "modelChoice": conversation["modelChoice"],
        "executionMode": conversation.get("executionMode"),
        "directorWorking": studio_director.is_working(conversation_id),
        "following": following,
        "contextUsage": context_usage,
    }


@router.post("/conversations/{conversation_id}/stop-retries")
async def stop_conversation_retries(
    conversation_id: str,
    current_user: UserRecord = Depends(get_current_user),
) -> Dict[str, Any]:
    conversation = get_state_store().get_studio_conversation_metadata(conversation_id)
    if not conversation or conversation["userId"] != current_user.id:
        raise HTTPException(status_code=404, detail="对话不存在")
    count = await studio_actions.stop_conversation_retries(conversation_id, current_user)
    return {
        "stoppedPlans": count,
        "message": STOP_RETRIES_REPLY.format(count=count) if count else "当前对话没有需要停止的自动重试。",
    }


@router.delete("/conversations/{conversation_id}")
async def delete_conversation(conversation_id: str, current_user: UserRecord = Depends(get_current_user)) -> Dict[str, bool]:
    ensure_enabled()
    get_owned_conversation(conversation_id, current_user)
    if not await studio_conversations.delete_conversation(conversation_id, current_user):
        raise HTTPException(status_code=409, detail="对话正在删除")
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


class ManagedProduction(BaseModel, extra="forbid"):
    requestId: UUID = Field(description="网页填入的本轮唯一编号")
    brief: str = Field(min_length=1, max_length=MAX_USER_MESSAGE_CHARS, description="网页填入的用户原话")
    referenceIds: List[str] = Field(default_factory=list, max_length=MAX_ATTACHMENTS_PER_MESSAGE,
                                     description="网页按原顺序填入的参考素材")
    title: str = Field(min_length=1, max_length=60)
    summary: str = Field(min_length=1, max_length=2000)
    direction: studio_agent.studio_quality.Direction
    shots: List[studio_actions.PlanShotInput] = Field(min_length=1, max_length=studio_actions.MAX_PLAN_SHOTS)
    reference_images: List[studio_actions.ReferenceImageInput] = Field(default_factory=list, max_length=20)
    total_duration: Optional[studio_agent.studio_plan_preferences.TotalDuration] = None
    preset_overrides: List[studio_agent.studio_plan_preferences.PresetOverride] = Field(default_factory=list, max_length=30)


@dataclass
class _LocalDirectorContext:
    deps: studio_agent.StudioAgentDeps
    messages: List[ModelMessage]


async def _accept_managed_production(data: ManagedProduction, user: UserRecord):
    # A browser turn gets one durable plan. The local model supplies creative
    # decisions only. Reuse the Director's intent, references, presets, receipts,
    # pricing, submission and automatic follow-up, including after a page close.
    cid = "local-" + str(data.requestId)
    text = data.brief.strip()
    intent = studio_agent.DirectorIntent.from_message(text, has_images=bool(data.referenceIds), quality_first=True)
    if not intent.create or intent.question or intent.stopped or intent.draft:
        raise HTTPException(409, "本轮未明确要求开始生成，未提交。请勿用其他方式代为下单。")
    if any(marker in text for marker in (ATTACHMENT_MARKER, studio_actions.NOTICE_MARKER, studio_actions.NOTICE_DETAILS_MARKER)):
        raise HTTPException(422, "请通过附件选择参考素材，正文不能包含系统标记")
    if not all(s.task_type in studio_actions.TASK_TYPE_LABELS and studio_actions.task_media_kind(s.task_type) == "video"
               for s in data.shots):
        raise HTTPException(422, "导演托管用于视频分镜，待生成参考图请放入 reference_images")
    if cid in active_conversations:
        raise HTTPException(409, "原制作方案正在接收，请查看导演记录，不要重复提交")
    active_conversations.add(cid)
    try:
        store = get_state_store()
        turn = studio_agent.DirectorTurn.from_chat(str(data.requestId), text, data.referenceIds)
        conversation = store.get_studio_conversation(cid, reject_retired_for=user.id)
        if conversation and conversation["userId"] != user.id:
            raise HTTPException(404, "对话不存在")
        if conversation and (prior := store.find_director_submission(user.id, cid, turn)):
            action = studio_actions.get_owned_action(prior["actionId"], user)
            return {**studio_actions.action_view(action, user, include_takes=False), "replayed": True}
        if conversation and conversation["messageCount"]:
            raise HTTPException(409, "该制作对话已存在，请核对之前的任务")
        lines = await run_blocking("managed_assets", attachment_lines, data.referenceIds, user)
        images = select_images(text, lines, [], (
            (agent_service.asset_stem(ref.name), ref.id) for ref in uploaded_references.values()
            if ref.userId == user.id and ref.inLibrary and (ref.mediaType or "image") == "image"
        ))
        account = await run_blocking("managed_account", store.get_user, user_id=user.id)
        defaults = account_service.load_settings(account).directorDefaults.model_dump(exclude_defaults=True)
        if not conversation:
            conversation = store.create_studio_conversation(conversation_id=cid, user_id=user.id,
                title=("本机 · " + data.title)[:60], require_new=True)
            store.set_studio_conversation_options(conversation_id=cid, user_id=user.id, expected=conversation,
                execution_mode="auto", reasoning_effort="high", model_choice="normal")
            conversation = store.get_studio_conversation(cid)
        if not conversation or conversation["executionMode"] != "auto":
            raise HTTPException(409, "全托管已关闭，未提交")
        turn = replace(turn, conversation_id=cid, execution_mode="auto",
                       conversation_created_at=conversation["createdAt"], conversation_updated_at=conversation["updatedAt"])
        deps = studio_agent.StudioAgentDeps(user=user, conversation_id=cid, director_defaults=defaults,
            execution_mode="auto", managed_production=True, images=images, current_brief=text, intent=intent, turn=turn)
        prompt = compose_user_prompt(text, lines)
        messages = [ModelRequest(parts=[UserPromptPart(content=prompt)])]
        result = await studio_agent.propose_production_plan(
            _LocalDirectorContext(deps, messages), title=data.title, summary=data.summary, shots=data.shots,
            reference_images=data.reference_images, direction=data.direction, total_duration=data.total_duration,
            preset_overrides=data.preset_overrides,
        )
        if result.get("actionId"):
            call_id = "local-" + turn.request_id
            messages.extend([
                ModelResponse(parts=[ToolCallPart(tool_name="propose_production_plan", args={}, tool_call_id=call_id)]),
                ModelRequest(parts=[ToolReturnPart(tool_name="propose_production_plan", content=result, tool_call_id=call_id)]),
                ModelResponse(parts=[TextPart(content="本机方案已交给导演后台制作，将逐镜验收并检查整片衔接。"
                    if result.get("autoExecuted") else result.get("autoExecuteError") or "方案已保存，请查看卡片。")]),
            ])
            await run_blocking("managed_save", store.append_studio_conversation_messages,
                conversation_id=cid, user_id=user.id, title=None, director_request_id=turn.request_id,
                expected_created_at=conversation["createdAt"],
                messages=ModelMessagesTypeAdapter.dump_python(messages, mode="json"))
        return result
    except (studio_agent.DirectorConflict, studio_agent.DirectorReplay) as exc:
        raise HTTPException(409, "原方案已变化或已提交，请核对导演记录。") from exc
    finally:
        active_conversations.discard(cid)


@router.post("/managed-plans")
async def direct_production(payload: ManagedProduction, current_user: UserRecord = Depends(get_current_user)):
    """接收本机 Agent 的导演方案。后台自动补图、拍摄、逐镜验收、质量重拍、整片联审并交付。"""
    ensure_enabled()
    check_action_rate(current_user)
    return await finish_before_cancel(_accept_managed_production(payload, current_user))


@router.get("/actions/{action_id}")
def get_action(action_id: str, current_user: UserRecord = Depends(get_current_user)) -> Dict[str, Any]:
    ensure_enabled()
    action = studio_actions.get_owned_action(action_id, current_user)
    return studio_actions.action_view(action, current_user)


class ActionApproval(BaseModel):
    phase: Optional[Literal["references", "video"]] = None
    expectedCredits: Optional[int] = Field(None, ge=0)
    expectedUpdatedAt: Optional[float] = Field(None, ge=0, allow_inf_nan=False)
    reviewRetries: Optional[int] = Field(None, ge=0, le=2)


@router.post("/actions/{action_id}/approve")
async def approve_action(
    action_id: str,
    approval: Optional[ActionApproval] = None,
    current_user: UserRecord = Depends(get_current_user),
) -> Dict[str, Any]:
    ensure_enabled()
    check_action_rate(current_user)
    return await studio_actions.approve(
        action_id, current_user,
        phase=approval.phase if approval else None,
        expected_credits=approval.expectedCredits if approval else None,
        expected_updated_at=approval.expectedUpdatedAt if approval else None,
        review_retries=approval.reviewRetries if approval else None,
    )


@router.post("/actions/{action_id}/shots/{index}/edit")
async def edit_shot(
    action_id: str, index: int, payload: studio_actions.ShotEdit,
    current_user: UserRecord = Depends(get_current_user),
) -> Dict[str, Any]:
    ensure_enabled()
    check_action_rate(current_user)
    return await studio_actions.edit_plan_shot(action_id, index, current_user, payload)


class TakeRequest(BaseModel):
    kind: Literal["video", "frame"]
    expectedCredits: int = Field(ge=0)
    expectedUpdatedAt: Optional[float] = Field(None, ge=0, allow_inf_nan=False)
    nonce: str = Field(pattern=r"^[a-zA-Z0-9-]{8,48}$")


@router.get("/actions/{action_id}/shots/{index}/takes/quote")
def quote_take(
    action_id: str, index: int, kind: Literal["video", "frame"],
    current_user: UserRecord = Depends(get_current_user),
) -> Dict[str, Any]:
    ensure_enabled()
    return studio_actions.quote_take(action_id, index, kind, current_user)


@router.post("/actions/{action_id}/shots/{index}/takes")
async def generate_take(
    action_id: str, index: int, payload: TakeRequest, current_user: UserRecord = Depends(get_current_user),
) -> Dict[str, Any]:
    ensure_enabled()
    check_action_rate(current_user)
    return await studio_actions.generate_take(
        action_id, index, payload.kind, payload.expectedCredits, payload.nonce, current_user,
        expected_updated_at=payload.expectedUpdatedAt,
    )


class TakeSelection(BaseModel):
    runId: str = Field(min_length=1, max_length=100)
    expectedUpdatedAt: Optional[float] = Field(None, ge=0, allow_inf_nan=False)


@router.post("/actions/{action_id}/shots/{index}/takes/select")
async def select_take(
    action_id: str, index: int, payload: TakeSelection, current_user: UserRecord = Depends(get_current_user),
) -> Dict[str, Any]:
    ensure_enabled()
    check_action_rate(current_user)
    return await studio_actions.select_take(
        action_id, index, payload.runId, current_user, expected_updated_at=payload.expectedUpdatedAt,
    )


class AutopilotUpdate(BaseModel):
    enabled: bool
    expectedUpdatedAt: Optional[float] = Field(
        None, ge=0, allow_inf_nan=False,
        description="开启自动重试必须传入用户看到的方案 updatedAt。关闭时无需传入。",
    )


@router.post("/actions/{action_id}/autopilot")
async def update_action_autopilot(
    action_id: str,
    payload: AutopilotUpdate,
    current_user: UserRecord = Depends(get_current_user),
) -> Dict[str, Any]:
    if payload.enabled:
        ensure_enabled()
        check_action_rate(current_user)
        if payload.expectedUpdatedAt is None:
            raise HTTPException(status_code=409, detail="缺少方案版本，请刷新或更新客户端，核对方案后再开启自动重试")
    return await studio_actions.set_autopilot(
        action_id, current_user, payload.enabled, expected_updated_at=payload.expectedUpdatedAt,
    )


@router.post("/actions/{action_id}/dismiss")
def dismiss_action(action_id: str, current_user: UserRecord = Depends(get_current_user)) -> Dict[str, Any]:
    ensure_enabled()
    check_action_rate(current_user)
    return studio_actions.dismiss(action_id, current_user)


# ------------------------------------------------------------------
# Admin configuration (the API key is write-only)
# ------------------------------------------------------------------

@admin_router.get("/config", response_model=StudioAgentSettingsPublic)
def get_studio_agent_config(_: UserRecord = Depends(require_super_admin)):
    return studio_agent_settings_public()


@admin_router.put("/config", response_model=StudioAgentSettingsPublic)
async def put_studio_agent_config(
    payload: StudioAgentSettingsUpdate,
    _: UserRecord = Depends(require_super_admin),
):
    return await update_studio_agent_settings(payload)


@admin_router.post("/config/test")
async def test_studio_agent_config(_: UserRecord = Depends(require_super_admin)) -> Dict[str, Any]:
    config = effective_studio_agent_config()
    if not config.api_key:
        raise HTTPException(status_code=400, detail="还没有配置 DeepSeek API Key")
    models = await fetch_deepseek_models(config.base_url, config.api_key)
    return {"ok": config.model in models, "model": config.model, "models": models}


@admin_router.get("/gateway")
def get_gateway_settings(_: UserRecord = Depends(require_super_admin)) -> Dict[str, Any]:
    return studio_gateway.load_settings().public()


@admin_router.put("/gateway")
async def put_gateway_settings(request: Request, _: UserRecord = Depends(require_super_admin)) -> Dict[str, Any]:
    try:
        payload = studio_gateway.GatewayUpdate.model_validate(await request.json())
    except (ValidationError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="无审查模型配置格式无效") from exc
    return (await studio_gateway.update_settings(payload)).public()


@admin_router.post("/gateway/test")
async def test_gateway_settings(request: Request, _: UserRecord = Depends(require_super_admin)) -> Dict[str, Any]:
    settings = studio_gateway.load_settings()
    if await request.body():
        try:
            credentials = studio_gateway.GatewayCredentials.model_validate(await request.json())
        except (ValidationError, ValueError) as exc:
            raise HTTPException(status_code=422, detail="无审查模型配置格式无效") from exc
        settings = credentials.connection(settings)
    protocol = await studio_gateway.verify_connection(settings)
    return {"model": settings.model, "protocol": studio_gateway.PROTOCOL_LABELS[protocol]}


@admin_router.post("/gateway/models")
async def list_gateway_models(request: Request, _: UserRecord = Depends(require_super_admin)) -> Dict[str, Any]:
    try:
        credentials = studio_gateway.GatewayKey.model_validate(await request.json())
    except (ValidationError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="无审查模型配置格式无效") from exc
    api_key = credentials.resolve_key(studio_gateway.load_settings())
    return {"models": await studio_gateway.discover_models(api_key)}

# ------------------------------------------------------------------
# Admin: the AI 导演's system prompt
# ------------------------------------------------------------------

@admin_router.get("/instructions", response_model=StudioAgentInstructionsPublic)
def get_studio_agent_instructions(_: UserRecord = Depends(require_super_admin)):
    return studio_agent_instructions_public(studio_agent.DEFAULT_INSTRUCTIONS)


@admin_router.put("/instructions", response_model=StudioAgentInstructionsPublic)
def put_studio_agent_instructions(
    payload: StudioAgentInstructionsUpdate,
    admin: UserRecord = Depends(require_super_admin),
):
    default = studio_agent.DEFAULT_INSTRUCTIONS
    if payload.instructions == default:
        # Saving the default unchanged is the same as using it, and follows later updates.
        clear_custom_studio_agent_instructions()
    else:
        save_custom_studio_agent_instructions(payload.instructions, default)
    logger.info("Admin %s updated the studio agent instructions (%d chars)", admin.id, len(payload.instructions))
    return studio_agent_instructions_public(default)


@admin_router.delete("/instructions", response_model=StudioAgentInstructionsPublic)
def reset_studio_agent_instructions(admin: UserRecord = Depends(require_super_admin)):
    clear_custom_studio_agent_instructions()
    logger.info("Admin %s restored the built-in studio agent instructions", admin.id)
    return studio_agent_instructions_public(studio_agent.DEFAULT_INSTRUCTIONS)
