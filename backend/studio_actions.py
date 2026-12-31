"""Changes the AI assistant proposes, which only run after the user approves them.

The assistant's tools never spend credits or delete anything themselves. They
store a pending action (a generation plan, or a list of runs to cancel or
delete) and the sidebar shows it as a card. The user's click on that card calls
``approve`` through a normal HTTP endpoint, which re-checks ownership, run
state, submission status and balance at that moment.

A generation plan submits its shots through ``video_service.create_run``, so
quotas, pricing and charging are exactly the same as the workspace. Shots are
submitted while the user is under the active-run limit; a background loop
submits the rest as earlier shots finish and resumes plans after a restart.

When the plan requires new reference images, the first approval submits
only the image tasks. The dispatcher registers their results as references
for the video shots and returns the plan to pending for a second approval.

With auto-follow on (the default), the plan also queues events for the
assistant: a shot whose run failed, and finally "all shots succeeded". The
director (``studio_director``) wakes the assistant on those events; it can
report failures to the user. The server resubmits failed shots with the
approved prompt, at most MAX_AUTO_RETRIES times per round and within the
price the user approved. Full-auto plans may start another round after
the director picks a constrained technical note. Attempt IDs never reset.
Failed runs are refunded, so a retry spends no more than the approved plan.
"""

import asyncio
import copy
import hashlib
import json
import logging
import re
import secrets
import sqlite3
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import AsyncExitStack, ExitStack, asynccontextmanager, nullcontext
from functools import partial
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urlsplit
from weakref import WeakValueDictionary

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field, ValidationError

try:
    from . import agent_service, app_config, generation_timing, studio_media_review, studio_quality, video_service
    from .agent_service import load_agent_run_from_store
    from .app_config import get_state_store
    from .auth import normalize_output_relative_path, sign_output_url
    from .generation_providers import model_visible_to_user, provider_configured
    from .model_availability import generation_is_available, load_model_availability
    from .billing_service import calculate_generation_credit_cost, retry_refund_verified
    from .dreamina_capabilities import (
        MULTIFRAME_DEFAULT_SEGMENT_DURATION,
        TASK_TYPE_LABELS,
        task_media_kind,
        task_models,
        task_ratios,
        task_resolutions,
    )
    from .runtime_state import agent_runs, event_bus, uploaded_references
    from .schemas import DEFAULT_FRAME_IMAGE_MODEL, AgentCreatePayload, AgentRun, AgentRunAutoRetry, UserRecord
    from .state_store import PLAN_RUN_KEY, RecordNotFoundError
    from .studio_intent import DirectorConflict, DirectorTurn
    from .settings_service import assert_task_submission_allowed, default_generation_model
    from .generation_errors import (
        INPUT_CHANGE_KINDS, INPUT_CHANGE_NOTICE, failure_allows_auto_retry, failure_kind, hide_account_fault,
        public_generation_error, retry_blocking_failure, viewer_error,
    )
    from .performance import finish_before_cancel, run_blocking
    from .upload_service import disk_operation, fingerprint_video, register_generated_image, video_file_identity
except ImportError:  # pragma: no cover - flat layout fallback (uvicorn main:app)
    import agent_service
    import app_config
    import generation_timing
    import studio_media_review
    import studio_quality
    import video_service
    from agent_service import load_agent_run_from_store
    from app_config import get_state_store
    from auth import normalize_output_relative_path, sign_output_url
    from generation_providers import model_visible_to_user, provider_configured
    from model_availability import generation_is_available, load_model_availability
    from billing_service import calculate_generation_credit_cost, retry_refund_verified
    from dreamina_capabilities import (
        MULTIFRAME_DEFAULT_SEGMENT_DURATION,
        TASK_TYPE_LABELS,
        task_media_kind,
        task_models,
        task_ratios,
        task_resolutions,
    )
    from runtime_state import agent_runs, event_bus, uploaded_references
    from schemas import DEFAULT_FRAME_IMAGE_MODEL, AgentCreatePayload, AgentRun, AgentRunAutoRetry, UserRecord
    from state_store import PLAN_RUN_KEY, RecordNotFoundError
    from studio_intent import DirectorConflict, DirectorTurn
    from settings_service import assert_task_submission_allowed, default_generation_model
    from generation_errors import (
        INPUT_CHANGE_KINDS, INPUT_CHANGE_NOTICE, failure_allows_auto_retry, failure_kind, hide_account_fault,
        public_generation_error, retry_blocking_failure, viewer_error,
    )
    from performance import finish_before_cancel, run_blocking
    from upload_service import disk_operation, fingerprint_video, register_generated_image, video_file_identity

logger = logging.getLogger("dreamina_backend")

KIND_PLAN = "generation_plan"
KIND_CANCEL = "cancel_runs"
KIND_DELETE = "delete_runs"

STATUS_PENDING = "pending"
STATUS_RUNNING = "running"
# A plan stopped by something the user has to fix (balance,
# submissions closed). Approving it again continues with the waiting shots.
STATUS_PARTIAL = "partial"
STATUS_COMPLETED = "completed"
STATUS_FAILED = "failed"
STATUS_DISMISSED = "dismissed"
STATUS_SUPERSEDED = "superseded"

MAX_PLAN_SHOTS = 10
MAX_RUNS_PER_ACTION = 20
MAX_AUTO_RETRIES = 30
# The model selects a key, never a replacement prompt. These short production
# notes must not direct changes to the subject, story, composition or content.
TUNING_NOTES = {
    "detail": "保留画面细节层次，减少渲染伪影。",
    "space": "按原构图呈现空间层次和透视关系。",
    "motion": "按原节奏衔接动作，保持运动轨迹连贯。",
    "continuity": "保持相邻帧的纹理与光影过渡连贯。",
}
MAX_SHOT_HISTORY = 50
RETIRED_DAILY_QUOTA_ERROR = "过去 24 小时创建的生成任务已达上限"
ACTIVE_RUN_STATUSES = set(video_service.ACTIVE_RUN_STATUSES)
FINAL_RUN_STATUSES = {"completed", "failed", "cancelled"}
RUN_OUTCOMES = {"completed": "succeeded", "failed": "failed", "cancelled": "cancelled"}
MANUAL_SETTLEMENTS = {
    "manual_reconciliation": "提交响应不确定，需先确认原任务，避免重复扣费",
    "manual_refunded": "原任务已人工退款，自动重试已暂停。重新生成需要再次扣费",
}
REFUND_PENDING = "原任务生成失败，积分退款尚未完成，请等待退款后再继续生成"
RESELECT_TAKE = "选定的视频版本不可用，请在「比较版本」中采用其他视频，或恢复原文件后再试"
DISPATCH_INTERVAL_SECONDS = 10.0

# Messages the system writes into the conversation for the assistant start
# with this; the sidebar shows them as notices, up to the details marker.
NOTICE_MARKER = "〔生成进度〕"  # 〔生成进度〕
NOTICE_DETAILS_MARKER = "〔处理要求〕"  # 〔处理要求〕

EVENT_SHOT_FAILED = "shot_failed"
EVENT_ALL_SUCCEEDED = "all_succeeded"
PHASE_REFERENCES = "references"
PHASE_VIDEO = "video"

# Holders and waiters keep one lock per active plan alive. Completed or
# missing plans should not accumulate in memory for the process lifetime.
_plan_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
_review_tasks: set[tuple[str, str]] = set()
# Plans whose events the assistant is handling right now (single process).
director_busy: set[str] = set()
# A stop can arrive while the dispatcher holds the lock during admission.
_stopping_plans: Counter[str] = Counter()
_stopping_shots: Counter[Tuple[str, int]] = Counter()


class _RetryStopped(Exception):
    pass


class _OriginalRunChanged(Exception):
    pass


def plan_lock(action_id: str) -> asyncio.Lock:
    return _plan_locks.setdefault(action_id, asyncio.Lock())


def plan_is_busy(action_id: str) -> bool:
    """Periodic sweeps can revisit a busy plan without blocking unrelated work."""
    lock = _plan_locks.get(action_id)
    return lock is not None and lock.locked()


def autopilot_enabled(payload: Dict[str, Any]) -> bool:
    return bool((payload.get("autopilot") or {}).get("enabled"))


LIMITED_RETRY_NOTICE = "本次有预算或次数限制，自动重试已关闭。再次生成需要手动确认。"


def _delivery_only(payload: Dict[str, Any]) -> bool:
    return bool((payload.get("autopilot") or {}).get("deliveryOnly"))


def notifications_enabled(payload: Dict[str, Any]) -> bool:
    return autopilot_enabled(payload) or _delivery_only(payload)


def can_notify(action_id: str, payload: Dict[str, Any]) -> bool:
    return action_id not in _stopping_plans and notifications_enabled(payload)


def can_follow_up(action_id: str, payload: Dict[str, Any]) -> bool:
    return action_id not in _stopping_plans and autopilot_enabled(payload)


def _check_retry_admission(action_id: str, shot_index: int) -> None:
    if action_id in _stopping_plans or (action_id, shot_index) in _stopping_shots:
        raise _RetryStopped


def _video_shots(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    shots = payload["shots"]
    # Existing plans may have a manually saved order.
    order = payload.get("videoOrder")
    return [shots[index] for index in order] if order is not None else shots[payload.get("referenceCount", 0):]


def _round_retries(shot: Dict[str, Any]) -> int:
    """Keep cumulative counts and idempotency IDs monotonic across rounds."""
    return max(0, int(shot.get("autoRetries") or 0) - int(shot.get("roundStartRetries") or 0))


def _auto_retries_left(shot: Dict[str, Any]) -> int:
    if shot.get("autoRetryStopped"):
        return 0
    used = _round_retries(shot)
    pending = int(bool(shot.get("autoRetryPending")))
    return max(0, MAX_AUTO_RETRIES - used - pending)


def _phase_shots(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    if payload.get("phase") == PHASE_REFERENCES:
        return payload["shots"][:payload["referenceCount"]]
    return _video_shots(payload)


def batch_has_pending_results(payload: Dict[str, Any]) -> bool:
    """Do not start a follow-up until every shot in the current batch settles.

    Retries staged by the director belong to the next batch. They are only
    dispatched together after the director has processed the current results.
    """
    return any(
        (shot["status"] == "waiting" and not shot.get("retryStaged") and not shot.get("approvalRequired"))
        or shot.get("refundPending")
        or (shot.get("runId") and not shot.get("outcome"))
        for shot in _phase_shots(payload)
    )


def event_needs_retry(payload: Dict[str, Any], event: Dict[str, Any]) -> bool:
    if event["type"] != EVENT_SHOT_FAILED:
        return False
    index = int(event.get("shot", -1))
    if not 0 <= index < len(payload["shots"]):
        return False
    shot = payload["shots"][index]
    return (
        not shot.get("autoRetryStopped")
        and not shot.get("manualSettlement")
        and not shot.get("refundPending")
        and shot.get("runId") == event.get("runId")
        and _shot_state(shot) == "failed"
        and _round_retries(shot) < MAX_AUTO_RETRIES
        and failure_allows_auto_retry(shot.get("error"))
        and failure_allows_auto_retry(event.get("error"))
    )


def retry_limit_event(payload: Dict[str, Any], event: Dict[str, Any]) -> bool:
    """A final failure is still a director notice even though it cannot retry."""
    if event.get("type") != EVENT_SHOT_FAILED:
        return False
    index = event.get("shot")
    if not isinstance(index, int) or not 0 <= index < len(payload["shots"]):
        return False
    shot = payload["shots"][index]
    return bool(
        shot.get("runId") and shot["runId"] == event.get("runId")
        and shot.get("outcome") == "failed" and not shot.get("autoRetryStopped")
        and not shot.get("manualSettlement")
        and not shot.get("refundPending")
        and failure_allows_auto_retry(shot.get("error"))
        and failure_allows_auto_retry(event.get("error"))
        and _round_retries(shot) >= MAX_AUTO_RETRIES
    )


def director_events(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Per-shot dispatch handles intermediate failures itself. Report the
    exhausted shots promptly, including when another shot is still running."""
    events = payload.get("events") or []
    if _delivery_only(payload):
        return [event for event in events if event["type"] == EVENT_ALL_SUCCEEDED]
    if not payload.get("perShotRetries"):
        return [] if batch_has_pending_results(payload) else list(events)
    return [event for event in events
            if event["type"] == EVENT_ALL_SUCCEEDED or retry_limit_event(payload, event)]


def tuning_targets(action: Dict[str, Any], events: Sequence[Dict[str, Any]]) -> Dict[int, Dict[str, Any]]:
    """Phase-relative numbers only. Never re-open a plan paused for a different reason."""
    payload = action["payload"]
    if not (payload.get("autoExecute") and payload.get("perShotRetries")
            and can_follow_up(action["id"], payload)):
        return {}
    shots = _phase_shots(payload)
    if action["status"] == STATUS_PARTIAL and any(
        item.get("approvalRequired") or item["status"] in {"waiting", "failed"} for item in shots
    ):
        return {}
    failed = {event["shot"] for event in events if retry_limit_event(payload, event)}
    return {
        number: shot for number, shot in enumerate(shots, 1)
        if shot["index"] in failed and not shot.get("tuningPending")
        and not shot.get("approvalRequired") and failure_allows_auto_retry(shot.get("error"))
        and (action["id"], shot["index"]) not in _stopping_shots
    }


def _recover_retired_daily_quota(payload: Dict[str, Any]) -> bool:
    """Resume approved plans paused by the site quota removed in this release."""
    if payload.get("pauseReason") != RETIRED_DAILY_QUOTA_ERROR or not autopilot_enabled(payload):
        return False
    for shot in payload["shots"]:
        if not shot.get("autoRetryStopped") and not shot.get("runId") and shot.get("error") == RETIRED_DAILY_QUOTA_ERROR:
            # The old tool counted a retry before create_run accepted it. No
            # generation exists for this attempt, so restore that allowance.
            if int(shot.get("autoRetries") or 0) > 0:
                shot["autoRetries"] -= 1
                shot["autoRetryPending"] = True
            shot.update(status="waiting", error=None)
            shot["retryStaged"] = True
    payload["pauseReason"] = None
    payload["retiredDailyQuotaRecoveredAt"] = time.time()
    payload.pop("directorRetryAt", None)
    return True


def _recover_increased_retry_limit(payload: Dict[str, Any]) -> bool:
    """Resume an opted-in plan stopped only by a lower, retired retry cap."""
    match = re.fullmatch(
        r"镜头 [0-9、]+ 已用完 ([0-9]+) 次自动重试；未成功的镜头 [0-9、]+ 可以点「继续生成」手动重试",
        payload.get("pauseReason") or "",
    )
    if not match or not autopilot_enabled(payload):
        return False
    old_limit = int(match.group(1))
    if old_limit >= MAX_AUTO_RETRIES or not any(
        not shot.get("autoRetryStopped") and shot.get("outcome") == "failed" and shot.get("runId")
        and old_limit <= _round_retries(shot) < MAX_AUTO_RETRIES
        and failure_allows_auto_retry(shot.get("error"))
        for shot in payload["shots"]
    ):
        return False
    payload["pauseReason"] = None
    payload["retryLimitRecoveredAt"] = time.time()
    payload.pop("directorRetryAt", None)
    return True


class PlanShotInput(BaseModel, extra="forbid"):
    """One shot as the assistant describes it (tool argument)."""

    title: str = Field(default="", max_length=40, description="镜头标题，例如「开场：咖啡豆特写」")
    task_type: str = Field(description="任务类型，取值见 get_studio_options")
    prompt: str = Field(
        min_length=1,
        max_length=5000,
        description=(
            "这个镜头完整、独立的生成提示词：人物外观服装、场景背景、光线、动作、镜头运动、音效都要完整写出，"
            "不能引用或依赖其他镜头（禁止「同上」「与上一镜头一致」「延续上述场景」等）"
        ),
    )
    composition: str = Field(default="", max_length=300, description="可读的构图卡摘要：画面主体、景别、机位、摆位与镜头运动")
    cut: str = Field(default="", max_length=200, description="供人审核的衔接说明：怎么切到下一镜或如何收尾。这不是生成提示词")
    acceptance: str = Field(default="", max_length=600, description="本镜必拍的可见事件、人物动作、道具状态、开始和结束画面，用于验收")
    model: str = Field(default="", max_length=80, description="模型；留空用默认模型")
    resolution: str = Field(default="", max_length=16)
    duration: Optional[int] = Field(default=None, ge=1, le=60, description="视频时长（秒）")
    ratio: str = Field(default="", max_length=8, description="画幅，例如 16:9")
    generate_num: int = Field(default=1, ge=1, le=10, description="图片张数")
    image_ids: List[str] = Field(default_factory=list, max_length=50, description="参考图片 id；首尾帧按首帧、尾帧顺序填写两项")
    image_roles: List[str] = Field(
        default_factory=list,
        max_length=50,
        description="全能参考里每张图片的名称（与 image_ids 一一对应，提示词里用 @名称 引用）",
    )
    video_ids: List[str] = Field(default_factory=list, max_length=10)
    audio_ids: List[str] = Field(default_factory=list, max_length=10)
    transition_prompts: List[str] = Field(default_factory=list, max_length=19, description="智能多帧每段转场描述")
    transition_durations: List[float] = Field(default_factory=list, max_length=19, description="智能多帧每段转场秒数")


class ReferenceImageInput(BaseModel, extra="forbid"):
    key: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,31}$", description="素材代号，例如 cafe，在分镜的 image_ids 中写 asset:cafe")
    title: str = Field(min_length=1, max_length=40, description="素材名称，例如「咖啡馆背景」")
    prompt: str = Field(min_length=1, max_length=5000, description="一张参考图或首尾帧画面的完整生图提示词")
    model: str = Field(default="", max_length=80)
    resolution: str = Field(default="", max_length=16, description="生图分辨率，全托管未指定时优先使用适合模型的高清档")
    ratio: str = Field(default="", max_length=8)
    image_ids: List[str] = Field(default_factory=list, max_length=30, description="可选的已有参考图 id，有图用图生图，否则用文生图")


# Each shot is generated on its own, so a prompt that points at another shot
# leaves the generator without the details. Rejected so the model rewrites it.
CROSS_SHOT_REFERENCES = (
    "同上",
    "如上",
    "上述",
    "前述",
    "如前",
    "同前",
    "上一镜",
    "上个镜头",
    "上一个镜头",
    "前一镜",
    "前一个镜头",
    "前面的镜头",
    "之前的镜头",
    "上一段",
    "前一段",
    "上一场景",
    "上一个场景",
    "下一镜",
    "下一个镜头",
    "其他镜头",
    "其它镜头",
    "前面提到",
    "前文",
    "与前面",
    "和前面",
    "跟前面",
    "延续上",
    "承接上",
    "接上一",
    "保持一致",
    "与之前",
    "和之前",
    "同一场景",
    "相同场景",
    "同样的场景",
)


def cross_shot_reference(prompt: str) -> Optional[str]:
    compact = "".join(prompt.split())
    for phrase in CROSS_SHOT_REFERENCES:
        if phrase in compact:
            return phrase
    return None


def cross_shot_error(phrase: str) -> str:
    return (
        f"提示词里有「{phrase}」，引用了其他镜头。每个镜头单独生成、看不到其他镜头，"
        "请把人物外观、服装、场景、光线等完整写进这个镜头的提示词，不要依赖其他镜头"
    )


STYLE_SLOT = "{{画风预设}}"
STYLE_DECLARATION = re.compile(r"(?:画风|画面风格|视觉风格|渲染风格|美术风格)\s*(?:[:：]|采用|使用|设为|改为|为)")


def director_prompt(prompt: str, style: str) -> str:
    if not style.strip():
        if prompt.startswith(f"画风：{STYLE_SLOT}\n"):
            raise HTTPException(status_code=400, detail="当前没有画风预设，请移除占位行并直接描述画面")
        return prompt
    for header in (f"画风：{STYLE_SLOT}\n", f"画风：{style}\n"):
        if prompt.startswith(header) and (scene := prompt[len(header):].strip()):
            if STYLE_DECLARATION.search(scene) or STYLE_SLOT in scene:
                raise HTTPException(status_code=400, detail="已有画风预设，请删除镜头描述中重复指定的画风")
            return f"画风：{style}\n{scene}"
    # An existing complete prompt can already contain the exact style sentence.
    # Require word boundaries so e.g. a preset of “写实” cannot match “超写实主义”.
    left = r"(?<!\w)" if style[0].isalnum() else ""
    right = r"(?!\w)" if style[-1].isalnum() else ""
    other_content = prompt.replace(f"画风：{style}", "").replace(style, "")
    if (not STYLE_DECLARATION.search(other_content) and STYLE_SLOT not in other_content
            and re.search(left + re.escape(style) + right, prompt.strip())):
        return prompt
    raise HTTPException(status_code=400, detail=(
        "画风必须与个人中心预设逐字一致。请用「画风：{{画风预设}}」作为首行，"
        "换行后只写主体、动作、构图和光线等画面内容，删除自行改写的画风。"
    ))


def _new_action_id() -> str:
    return f"act-{secrets.token_hex(10)}"


def _reference_names(reference_ids: Sequence[str]) -> List[str]:
    names = []
    for reference_id in reference_ids:
        reference = uploaded_references.get(reference_id)
        names.append(reference.name if reference else reference_id)
    return names


def _default_ratio(task_type: str, ratio: str) -> str:
    if ratio:
        return ratio
    ratios = task_ratios(task_type)
    if not ratios:
        return ""
    return "16:9" if "16:9" in ratios else ratios[0]


def planned_video_duration(
    task_type: str, duration: int, transitions: Sequence[float], image_count: int,
) -> float:
    if task_type == "multiframe2video":
        return sum(transitions) if transitions else MULTIFRAME_DEFAULT_SEGMENT_DURATION * max(image_count - 1, 1)
    return duration


def _request_duration(request: Dict[str, Any]) -> float:
    return planned_video_duration(
        request.get("taskType", ""), request.get("duration") or 0,
        request.get("transitionDurations") or (), len(request.get("imageIds") or ()),
    )


def _shot_images(task_type: str, ids: Sequence[str], names: Sequence[str]) -> Dict[str, List[str]]:
    image_ids = [item.strip() for item in ids]
    if any(not item for item in image_ids):
        raise HTTPException(status_code=400, detail="image_ids 不能包含空的参考图 id，请按图片顺序填写")
    roles = [item.strip() for item in names]
    if len(roles) > len(image_ids):
        raise HTTPException(status_code=400, detail="参考图名称多于图片，请核对 image_ids 和 image_roles，不能遗漏参考图")
    if task_type == "multimodal2video" and image_ids:
        try:
            roles = agent_service.resolve_multimodal_image_roles(image_ids, roles)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    else:
        roles = []
    return {"imageIds": image_ids, "imageNames": _reference_names(image_ids), "imageRoles": roles}


def _request_signature(request: AgentCreatePayload, note: Optional[str] = None) -> str:
    """Pin the shot, including ordered ids, roles, script and settings, across restarts.

    Generated frame names resolve later and the user can move a run to another
    folder. Only the server's own exact trailing technical note may rotate.
    """
    fields = request.model_dump(mode="json", exclude={"imageNames", "folderKey"})
    if note in TUNING_NOTES:
        suffix = "\n" + TUNING_NOTES[note]
        if request.taskType == "multiframe2video" and len(request.imageIds) > 2:
            prompts = fields["transitionPrompts"]
            if prompts:
                prompts[0] = prompts[0].removesuffix(suffix)
        else:
            fields["idea"] = fields["idea"].removesuffix(suffix)
    return hashlib.sha256(json.dumps(fields, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _check_approved_request(shot: Dict[str, Any], request: AgentCreatePayload, *, tuning: Optional[str] = None) -> None:
    note = tuning if tuning and tuning != "original" else shot.get("limitTuning")
    if "approvedSignature" not in shot:
        # Older plans already contain a server-side request. Never reconstruct
        # their references from the current chat, a role name or an LLM reply.
        shot["approvedSignature"] = _request_signature(AgentCreatePayload(**shot["request"]), shot.get("limitTuning"))
    if _request_signature(request, note) != shot["approvedSignature"]:
        raise HTTPException(409, "参考图、角色顺序、提示词或参数与原方案不符，已阻止提交。请核对原方案。")


def check_image_mentions(payload: AgentCreatePayload, *, other_roles: Sequence[str] = ()) -> None:
    """A role in the script cannot borrow another shot's attachment."""
    prompt = payload.idea.replace(payload.directorStyle, "") if payload.directorStyle else payload.idea
    if "@" not in prompt:
        return
    slots = agent_service.build_reference_slots(payload.imageIds, payload.imageNames, payload.imageRoles)
    resolved = agent_service.resolve_reference_mentions(prompt, slots)
    for match in re.finditer(r"@(?:image_file_|图片?)([0-9]+)(?![a-zA-Z0-9_])", resolved):
        if len(match[1]) > 2 or not 1 <= int(match[1]) <= len(slots):
            raise HTTPException(status_code=400, detail=f"{match[0]} 没有对应的参考图，请核对本镜 image_ids 及顺序")
    # Match against the entire cast, so @主角助理 cannot accidentally bind to
    # a shorter @主角 in a shot where the assistant's image is missing.
    bound = {slot["label"] for slot in slots}
    known = bound | {role for role in other_roles if role and len(role) <= 80}
    if known - bound:
        names = "|".join(map(re.escape, sorted(known, key=len, reverse=True)))
        for match in re.finditer(rf"@(?!image_file_[0-9]+)({names})(?![a-zA-Z0-9_])", prompt):
            role = match[1]
            if role not in bound and not re.fullmatch(r"图片?[0-9]+", role):
                raise HTTPException(status_code=400, detail=f"本镜提到了 @{role}，请在本镜的 image_ids 和 image_roles 绑定对应参考图")


def build_shot_payload(shot: PlanShotInput, *, style: str = "") -> AgentCreatePayload:
    """Translate the assistant's shot into the workspace's run payload."""
    if shot.task_type not in TASK_TYPE_LABELS:
        raise HTTPException(status_code=400, detail=f"不支持的任务类型：{shot.task_type}")
    media = task_media_kind(shot.task_type)
    try:
        return AgentCreatePayload(
            taskType=shot.task_type,
            idea=shot.prompt,
            directorStyle=style,
            duration=shot.duration or 5,
            ratio=_default_ratio(shot.task_type, shot.ratio.strip()),
            jimengModel=shot.model.strip() or default_generation_model(shot.task_type),
            resolution=shot.resolution.strip() or ("720p" if media == "video" else ""),
            generateNum=shot.generate_num,
            **_shot_images(shot.task_type, shot.image_ids, shot.image_roles),
            videoIds=shot.video_ids,
            videoNames=_reference_names(shot.video_ids),
            audioIds=shot.audio_ids,
            audioNames=_reference_names(shot.audio_ids),
            transitionPrompts=shot.transition_prompts,
            transitionDurations=shot.transition_durations,
        )
    except ValidationError as exc:
        first = exc.errors()[0] if exc.errors() else {}
        field = ".".join(str(part) for part in first.get("loc", ()))
        raise HTTPException(status_code=400, detail=f"参数 {field} 无效：{first.get('msg', '')}") from exc


def price_shot(
    payload: AgentCreatePayload, user: UserRecord, *, pending_image_ids: Sequence[str] = (),
) -> int:
    """Run the same checks create_run does before charging, and return the price."""
    video_service.assert_reference_files(payload, user.id, pending_image_ids)
    request = video_service.build_generation_request(payload)
    video_service.assert_model_allowed_for_user(request.model, user)
    video_service.assert_model_available(request.task_type, request.model, user)
    if request.task_type == "multimodal2video" and payload.imageIds:
        try:
            agent_service.resolve_multimodal_image_roles(payload.imageIds, payload.imageRoles)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    elif payload.imageRoles:
        normalized = [role.strip().casefold() for role in payload.imageRoles if role.strip()]
        if len(set(normalized)) != len(normalized):
            raise HTTPException(status_code=400, detail="参考图名称不可重复")
    video_service.assert_provider_account_ready(request.task_type, request.model, user)
    return calculate_generation_credit_cost(request)


# ------------------------------------------------------------------
# Creating actions (called by the assistant's tools)
# ------------------------------------------------------------------

def _conversation_uses_uncensored(conversation_id: Optional[str], *, connection=None) -> bool:
    if not conversation_id:
        return False
    meta = get_state_store().get_studio_conversation_metadata(conversation_id, connection=connection)
    return bool(meta and meta.get("modelChoice") == "uncensored")


def _plan_disables_review(payload: Dict[str, Any], conversation_id: Optional[str] = None, *, connection=None) -> bool:
    if payload.get("managedQuality"):
        # Managed reviews use only the original conversation's own vision provider.
        return False
    if payload.get("reviewDisabled"):
        return True
    review = payload.get("review") or {}
    if review.get("enabled") is False and review.get("reason") == "uncensored":
        return True
    return _conversation_uses_uncensored(conversation_id, connection=connection)


def _managed_policy(shots, *, brief, direction=None, summary="", style="", gateway=False):
    videos = [s for s in shots if task_media_kind(s["request"]["taskType"]) == "video"]
    if not videos:
        return {}
    return {
        "managedQuality": {"version": 1, "gateway": gateway, "threshold": studio_quality.PASS_SCORE},
        "directorBook": studio_quality.archive(brief, direction, summary, style, videos),
        "review": {"enabled": True, "continuous": True},
    }


def propose_plan(
    user: UserRecord,
    conversation_id: str,
    title: str,
    summary: str,
    shots: List[PlanShotInput],
    *,
    autopilot: bool = True,
    auto_execute: bool = False,
    reference_images: Sequence[ReferenceImageInput] = (),
    style: str = "",
    frame_image_model: str = DEFAULT_FRAME_IMAGE_MODEL,
    director_turn: Optional[DirectorTurn] = None,
    max_credits: Optional[int] = None,
    delivery_only: bool = False,
    brief: str = "",
    direction: Optional[studio_quality.Direction] = None,
    managed_production: bool = False,
) -> Dict[str, Any]:
    """Validate and price a plan; store it as pending. Errors come back per shot."""
    if not shots:
        return {"error": "方案里至少需要一个镜头"}
    if len(shots) > MAX_PLAN_SHOTS:
        return {"error": f"一个方案最多 {MAX_PLAN_SHOTS} 个镜头，请拆成多个方案"}
    if auto_execute and managed_production and (conflicts := studio_quality.preflight(shots, brief)):
        return {"error": "开拍前自检发现冲突，请主动修正原方案再提交。", "shotErrors": conflicts}
    max_images = MAX_PLAN_SHOTS + sum(shot.task_type == "frames2video" for shot in shots)
    if len(reference_images) > max_images:
        return {"error": f"这个方案最多生成 {max_images} 张参考图"}
    reference_ids = {f"asset:{image.key}": f"ref-{secrets.token_hex(12)}" for image in reference_images}
    if len(reference_ids) != len(reference_images):
        return {"error": "待生成素材的代号不可重复"}
    if reference_ids:
        used_keys = {image_id.strip() for shot in shots for image_id in shot.image_ids}
        missing = reference_ids.keys() - used_keys
        if missing:
            return {"error": f"请在分镜的 image_ids 中使用每个待生成素材：{'、'.join(sorted(missing))}"}
        if any(not image.title.strip() for image in reference_images):
            return {"error": "每张待生成素材都需要填写名称"}

    frame_ratios: Dict[str, str] = {}
    for index, shot in enumerate(shots, 1):
        ratio = shot.ratio.strip()
        if shot.task_type != "frames2video":
            continue
        for image_id in map(str.strip, shot.image_ids):
            if image_id not in reference_ids:
                continue
            previous_ratio = frame_ratios.get(image_id)
            if previous_ratio and ratio and previous_ratio != ratio:
                return {
                    "error": "复用同一张首尾帧图片的分镜需要使用相同画幅",
                    "shotErrors": [{"shot": index, "error": f"{image_id} 已用于 {frame_ratios[image_id]} 画幅的分镜"}],
                }
            frame_ratios[image_id] = ratio or previous_ratio or ""

    availability = load_model_availability() if frame_ratios else None
    image_shots = []
    for image in reference_images:
        asset_id = f"asset:{image.key}"
        ratio = frame_ratios.get(asset_id, "")
        if ratio and image.ratio.strip() and image.ratio.strip() != ratio:
            return {
                "error": "待生成的首尾帧需要与分镜画幅一致",
                "shotErrors": [{"reference": len(image_shots) + 1, "error": f"「{image.title}」的画幅应为 {ratio}"}],
            }
        ratio = ratio or image.ratio.strip()
        task_type = "image2image" if image.image_ids else "text2image"
        model = image.model
        if asset_id in frame_ratios:
            candidates = (frame_image_model, default_generation_model(task_type), *task_models(task_type))
            model = next((candidate for candidate in dict.fromkeys(candidates)
                          if candidate in task_models(task_type)
                          and generation_is_available(task_type, candidate, availability)
                          and model_visible_to_user(candidate, user) and provider_configured(candidate)
                          and (not ratio or ratio in task_ratios(task_type, candidate))), "")
            if not model:
                return {"error": f"「{image.title}」没有可用且支持所选画幅的首尾帧生图模型"}
        image_shots.append(PlanShotInput(**image.model_dump(exclude={"key", "ratio", "model"}),
                                         ratio=ratio, task_type=task_type, model=model))
    pending_image_ids = tuple(reference_ids.values())

    stored_shots: List[Dict[str, Any]] = []
    shot_errors: List[Dict[str, Any]] = []
    plan_roles = list(dict.fromkeys(role.strip() for shot in shots for role in shot.image_roles))
    for index, shot in enumerate([*image_shots, *shots]):
        is_reference = index < len(image_shots)
        error_location = {"reference": index + 1} if is_reference else {"shot": index - len(image_shots) + 1}
        phrase = cross_shot_reference(shot.prompt.replace(style, "") if style else shot.prompt)
        if phrase:
            shot_errors.append({**error_location, "error": cross_shot_error(phrase)})
            continue
        try:
            if shot.task_type != "image_upscale":
                shot = shot.model_copy(update={
                    "prompt": director_prompt(shot.prompt, style),
                    "transition_prompts": [director_prompt(prompt, style) for prompt in shot.transition_prompts],
                })
            if (auto_execute and managed_production and max_credits is None and not shot.resolution.strip()
                    and shot.task_type in TASK_TYPE_LABELS and shot.task_type != "image_upscale"):
                model = shot.model.strip() or default_generation_model(shot.task_type)
                resolution = studio_quality.native_resolution(task_resolutions(shot.task_type, model), brief)
                if resolution:
                    shot = shot.model_copy(update={"resolution": resolution, "model": model})
            elif is_reference and not shot.resolution.strip():
                resolutions = task_resolutions(shot.task_type, shot.model.strip())
                if resolutions:
                    shot = shot.model_copy(update={"resolution": resolutions[0]})
            if reference_ids and not is_reference:
                if shot.task_type not in TASK_TYPE_LABELS or task_media_kind(shot.task_type) != "video":
                    raise HTTPException(status_code=400, detail="分镜阶段只能使用视频任务")
                shot = shot.model_copy(update={
                    "image_ids": [reference_ids.get(image_id.strip(), image_id) for image_id in shot.image_ids],
                })
            payload = build_shot_payload(shot, style=style)
            check_image_mentions(payload, other_roles=() if is_reference else plan_roles)
            credits = price_shot(
                payload, user, pending_image_ids=() if is_reference else pending_image_ids,
            )
        except HTTPException as exc:
            shot_errors.append({**error_location, "error": str(exc.detail)})
            continue
        stored_shots.append(
            {
                "index": index,
                "title": shot.title.strip() or f"镜头 {index + 1}",
                "request": jsonable_encoder(payload),
                "composition": shot.composition.strip(),
                "cut": shot.cut.strip(),
                "acceptance": shot.acceptance.strip(),
                "approvedPrompt": payload.idea,
                "approvedSignature": _request_signature(payload),
                "credits": credits,
                # The most a retry of this shot may cost without asking again.
                "approvedCredits": credits,
                "status": "waiting",
                "runId": None,
                "error": None,
                "attempt": 0,
                "autoRetries": 0,
                **({"generatedReferenceId": reference_ids[f"asset:{reference_images[index].key}"]} if is_reference else {}),
                **({"preferredFrameImageModel": frame_image_model}
                   if is_reference and f"asset:{reference_images[index].key}" in frame_ratios else {}),
            }
        )
    if shot_errors:
        error = "部分素材或镜头参数无效" if reference_ids else "部分镜头参数无效"
        return {"error": f"{error}，请修改后重新提交方案", "shotErrors": shot_errors}
    if max_credits is not None and sum(shot["credits"] for shot in stored_shots) > max_credits:
        return {"error": "方案总价超出预算或预算不明确，请先与用户确认。", "submitted": False}

    store = get_state_store()
    action_id = _new_action_id()
    first_batch = stored_shots[:len(image_shots)] if image_shots else stored_shots
    gateway = _conversation_uses_uncensored(conversation_id)
    managed = _managed_policy(stored_shots, brief=brief, direction=direction, summary=summary,
                              style=style, gateway=gateway) if auto_execute and managed_production else {}
    review_disabled = gateway and not managed
    action = store.create_studio_action(
        action_id=action_id,
        user_id=user.id,
        conversation_id=conversation_id,
        kind=KIND_PLAN,
        status=STATUS_PENDING,
        supersede_pending=True,
        director_turn=director_turn,
        payload={
            "title": title.strip()[:60] or "视频制作方案",
            "summary": summary.strip()[:2000],
            "shots": stored_shots,
            "totalCredits": sum(shot["credits"] for shot in first_batch),
            "autopilot": {"enabled": False, "deliveryOnly": True} if delivery_only else {"enabled": bool(autopilot)},
            **({"autoExecute": True} if auto_execute else {}),
            **managed,
            "events": [],
            **({"reviewDisabled": True, "review": {"enabled": False, "retakes": 0, "reason": "uncensored"}} if review_disabled else {}),
            **({"phase": PHASE_REFERENCES, "referenceCount": len(image_shots)} if image_shots else {}),
        },
    )
    return action_view(action, user, include_takes=False)


async def submit_director_single(
    request: AgentCreatePayload, user: UserRecord, conversation_id: str,
    *, director_turn: Optional[DirectorTurn] = None, max_credits: Optional[int] = None,
    delivery_only: bool = False, brief: str = "", managed_production: bool = False,
) -> Tuple[AgentRun, str]:
    """Give a direct full-auto task the same durable follow-up as one plan
    shot, without superseding drafts or moving the user's selected folder."""
    store = get_state_store()
    credits = await run_blocking("director_single_quote", price_shot, request, user)
    if max_credits is not None and credits > max_credits:
        raise HTTPException(409, "本次生成超出预算或预算不明确，请先与用户确认。")
    action_id = _new_action_id()
    title = TASK_TYPE_LABELS[request.taskType]
    shot = {
        "index": 0, "standalone": True, "title": title, "request": jsonable_encoder(request),
        "approvedPrompt": request.idea, "approvedSignature": _request_signature(request),
        "credits": credits, "approvedCredits": credits,
        "status": "waiting", "runId": None, "attempt": 0, "autoRetries": 0,
    }
    payload = {
        "title": title, "shots": [shot], "totalCredits": credits, "events": [],
        "autopilot": {"enabled": False, "deliveryOnly": True} if delivery_only else {"enabled": True},
        "autoExecute": True, "perShotRetries": True,
        **(_managed_policy([shot], brief=brief or request.idea, gateway=_conversation_uses_uncensored(conversation_id))
           if managed_production else {}),
    }
    # The charge, turn, action and run must become visible together. A crash
    # before admission must not leave an uncharged 'waiting' shot to dispatch.
    def attach(connection, run: AgentRun) -> None:
        shot.update(status="submitted", runId=run.id)
        store.create_studio_action(
            action_id=action_id, user_id=user.id, conversation_id=conversation_id,
            kind=KIND_PLAN, status=STATUS_RUNNING, payload=payload,
            director_turn=director_turn, connection=connection,
        )

    async with plan_lock(action_id):
        run = await video_service.create_run(
            request, user, idempotency_key=_idempotency_key(action_id, shot), max_credit_cost=credits,
            on_commit=attach,
        )
    return run, action_id


def propose_run_change(
    user: UserRecord,
    conversation_id: str,
    kind: str,
    run_ids: List[str],
) -> Dict[str, Any]:
    """Store a pending cancel/delete request for the user's own runs."""
    unique_ids = list(dict.fromkeys(item.strip() for item in run_ids if item.strip()))
    if not unique_ids:
        return {"error": "请指定要处理的任务"}
    if len(unique_ids) > MAX_RUNS_PER_ACTION:
        return {"error": f"一次最多处理 {MAX_RUNS_PER_ACTION} 个任务"}
    accepted: List[Dict[str, Any]] = []
    rejected: List[Dict[str, Any]] = []
    for run_id in unique_ids:
        run = _owned_run(run_id, user)
        if run is None:
            rejected.append({"runId": run_id, "error": "找不到这个任务"})
        elif kind == KIND_CANCEL and run.status != "queued":
            rejected.append({"runId": run_id, "error": "只有排队中的任务可以取消"})
        elif kind == KIND_DELETE and run.status in ACTIVE_RUN_STATUSES:
            rejected.append({"runId": run_id, "error": "进行中的任务不能删除，请先取消"})
        else:
            # Kept so the card can still name the run after it is deleted.
            accepted.append({
                "runId": run_id,
                "idea": (run.idea or "")[:80],
                "taskLabel": TASK_TYPE_LABELS.get(run.taskType, "生成任务"),
                "result": None,
                "error": None,
            })
    if not accepted:
        return {"error": "没有可以处理的任务", "rejected": rejected}
    action = get_state_store().create_studio_action(
        action_id=_new_action_id(),
        user_id=user.id,
        conversation_id=conversation_id,
        kind=kind,
        status=STATUS_PENDING,
        payload={"runs": accepted},
    )
    view = action_view(action, user)
    if rejected:
        view["rejected"] = rejected
    return view


# ------------------------------------------------------------------
# User decisions (HTTP endpoints)
# ------------------------------------------------------------------

def get_owned_action(action_id: str, user: UserRecord) -> Dict[str, Any]:
    action = get_state_store().get_studio_action(action_id)
    if not action or action["userId"] != user.id:
        raise HTTPException(status_code=404, detail="操作不存在")
    return action


def _check_plan_revision(action: Dict[str, Any], expected: Optional[float]) -> None:
    if expected is not None and expected != action["updatedAt"]:
        raise HTTPException(status_code=409, detail="方案已更新，请核对最新分镜和积分后再操作")


def _automatic_approval_allowed(action: Dict[str, Any]) -> bool:
    # The conversation can be switched to confirm while the model is responding
    # or the reference images are generating. Preserve legacy plans without a mode.
    meta = get_state_store().get_studio_conversation_metadata(action["conversationId"])
    return not action["payload"].get("historyScrubbed") and (
        not meta or (meta["userId"] == action["userId"] and meta.get("executionMode") != "confirm")
    )


def _refresh_quote(
    payload: Dict[str, Any], to_submit: List[Dict[str, Any]], user: UserRecord, *, legacy: bool = False,
) -> bool:
    """Reprice the whole outstanding batch before admitting any of its shots."""
    prices = []
    for shot in to_submit:
        request = AgentCreatePayload(**shot["request"])
        if legacy:
            # Older cards display model availability errors on the shot at dispatch.
            video_service.assert_reference_files(request, user.id)
            prices.append(calculate_generation_credit_cost(video_service.build_generation_request(request)))
        else:
            prices.append(price_shot(request, user))
    increased = any(price > shot["credits"] for shot, price in zip(to_submit, prices))
    for shot, price in zip(to_submit, prices):
        shot["credits"] = price
        if not increased:
            shot["approvedCredits"] = price
    payload["totalCredits"] = sum(shot["credits"] for shot in _phase_shots(payload))
    return increased


async def approve(
    action_id: str, user: UserRecord, *, phase: Optional[str] = None,
    expected_credits: Optional[int] = None, review_retries: Optional[int] = None,
    expected_updated_at: Optional[float] = None, automatic: bool = False,
) -> Dict[str, Any]:
    action = get_owned_action(action_id, user)
    store = get_state_store()
    if action["kind"] == KIND_PLAN:
        if action["status"] not in {STATUS_PENDING, STATUS_PARTIAL}:
            raise HTTPException(status_code=409, detail=_closed_message(action["status"]))
        assert_task_submission_allowed(user)
        async with plan_lock(action_id):
            action = get_owned_action(action_id, user)
            _check_plan_revision(action, expected_updated_at)
            if action["status"] not in {STATUS_PENDING, STATUS_PARTIAL}:
                raise HTTPException(status_code=409, detail=_closed_message(action["status"]))
            payload = action["payload"]
            if payload.get("phase") != phase:
                raise HTTPException(status_code=409, detail="方案阶段已更新，请查看当前卡片后再确认")
            # A quote from before manual settlement can have the same price.
            # Only a current card that already disclosed the refund can authorize a new charge.
            confirmed_refunds = {
                _selected_run_id(shot) for shot in _phase_shots(payload)
                if not automatic and expected_updated_at is not None and shot.get("manualSettlement") == "manual_refunded"
            }
            _discard_prepared_retries(action, only_exhausted=autopilot_enabled(payload))
            _withdraw_obsolete_retries(action, user)
            # The last worker sweep can predate a late provider result.
            _note_finished_runs(payload, user)
            if any(shot.get("manualSettlement") == "manual_reconciliation" for shot in _phase_shots(payload)):
                raise HTTPException(409, MANUAL_SETTLEMENTS["manual_reconciliation"])
            if any(shot.get("manualSettlement") == "manual_refunded" and _selected_run_id(shot) not in confirmed_refunds
                   for shot in _phase_shots(payload)):
                raise HTTPException(409, "原任务已人工退款，请刷新方案并确认本次重新生成的积分")
            if any(shot.get("refundPending") for shot in _phase_shots(payload)):
                raise HTTPException(409, REFUND_PENDING)
            if any(shot.get("reselectTake") for shot in _phase_shots(payload)):
                raise HTTPException(409, RESELECT_TAKE)
            to_submit = [shot for shot in _phase_shots(payload) if _needs_submission(shot)]
            legacy = not (phase or expected_credits is not None or any(shot.get("autoRetryPending") for shot in to_submit))
            if _refresh_quote(payload, to_submit, user, legacy=legacy):
                store.update_studio_action(action_id, payload=payload, expected_statuses=[action["status"]],
                                           expected_updated_at=action["updatedAt"])
                raise HTTPException(status_code=409, detail="生成所需积分已更新，请查看新价格后再确认")
            remaining = sum(shot["credits"] for shot in to_submit)
            if expected_credits is not None and remaining > expected_credits:
                store.update_studio_action(action_id, payload=payload, expected_updated_at=action["updatedAt"])
                raise HTTPException(status_code=409, detail="生成所需积分已更新，请查看新价格后再确认")
            if _plan_disables_review(payload, action.get("conversationId")):
                payload["reviewDisabled"] = True
                payload["review"] = {"enabled": False, "retakes": 0, "reason": "uncensored"}
            elif review_retries is not None and phase != PHASE_REFERENCES and not payload.get("managedQuality"):
                payload["review"] = {"enabled": True, "retakes": review_retries}
            if expected_credits is not None or payload.get("autoExecute"):
                payload["perShotRetries"] = True
            balance = video_service.get_balance(user)
            if balance < remaining:
                raise HTTPException(
                    status_code=402,
                    detail=f"积分不足，这个方案还需要 {remaining} 积分，当前余额 {balance} 积分",
                )
            # Continuing a paused plan resubmits every shot that has no result yet.
            restarting = {shot["index"] for shot in to_submit}
            payload["events"] = [event for event in payload.get("events", []) if event.get("shot") not in restarting]
            for shot in to_submit:
                shot.pop("approvalRequired", None)
                if shot.get("runId"):
                    if shot.get("outcome") == "failed":
                        shot["manualRetryPending"] = True
                    _start_new_attempt(shot, reason="用户点击「继续生成」")
                    shot.pop("qualityRetakes", None)
                else:
                    shot.update(status="waiting", error=None)
            payload["pauseReason"] = None
            # An approval authorizes the worker to submit after the browser
            # disconnects. Validate the original session before handing it off.
            approved_requests = [AgentCreatePayload(**shot["request"]) for shot in to_submit]
            with store.transaction() as connection:
                video_service.current_submission_user(store, user, connection)
                video_service.assert_references_current(store, user.id, approved_requests, connection)
                if automatic and not _automatic_approval_allowed(action):
                    raise HTTPException(409, "全托管已关闭，请手动确认方案")
                if not store.update_studio_action(
                    action_id, status=STATUS_RUNNING, payload=payload,
                    expected_statuses=[action["status"]], expected_updated_at=action["updatedAt"],
                    connection=connection,
                ):
                    raise HTTPException(status_code=409, detail="这个方案的状态刚刚变化了，请刷新后再试")
        await dispatch_plan(action_id)
    elif action["kind"] in {KIND_CANCEL, KIND_DELETE}:
        if action["status"] != STATUS_PENDING:
            raise HTTPException(status_code=409, detail=_closed_message(action["status"]))
        with store.transaction() as connection:
            video_service.current_submission_user(store, user, connection)
            if automatic and not _automatic_approval_allowed(action):
                raise HTTPException(409, "全托管已关闭，请手动确认操作")
            if not store.update_studio_action(
                action_id, status=STATUS_RUNNING, expected_statuses=[STATUS_PENDING], connection=connection,
            ):
                raise HTTPException(status_code=409, detail="这个操作的状态刚刚变化了，请刷新后再试")
        _execute_run_change(action, user)
    else:  # pragma: no cover - unknown kinds are never created
        raise HTTPException(status_code=400, detail="未知操作")
    return action_view(get_owned_action(action_id, user), user)



class ShotEdit(BaseModel):
    expectedUpdatedAt: Optional[float] = Field(None, ge=0, allow_inf_nan=False)
    title: Optional[str] = Field(default=None, min_length=1, max_length=40)
    prompt: Optional[str] = Field(default=None, min_length=1, max_length=5000)
    composition: Optional[str] = Field(default=None, max_length=300)
    cut: Optional[str] = Field(default=None, max_length=200)
    duration: Optional[int] = Field(default=None, ge=1, le=60)


class DirectorShotEdit(ShotEdit, extra="forbid"):
    """The tool can rebind a shot without resubmitting the whole plan."""

    image_ids: Optional[List[str]] = Field(None, max_length=50, description="改图时列出本镜完整的参考图 id，包含保留的旧图")
    image_roles: Optional[List[str]] = Field(None, max_length=50, description="全能参考的完整名称列表，与 image_ids 逐一对应")


def _editable_plan(action_id: str, user: UserRecord) -> Dict[str, Any]:
    action = get_owned_action(action_id, user)
    if (action["kind"] != KIND_PLAN or action["payload"].get("historyScrubbed")
            or action["status"] in {STATUS_DISMISSED, STATUS_SUPERSEDED, STATUS_FAILED}):
        raise HTTPException(status_code=409, detail="这个方案已关闭")
    return action


def _find_shot(payload: Dict[str, Any], index: int) -> Dict[str, Any]:
    shots = payload["shots"]
    if not 0 <= index < len(shots):
        raise HTTPException(status_code=404, detail="镜头不存在")
    return shots[index]


def _shot_is_active(shot: Dict[str, Any], user: UserRecord) -> bool:
    run = _owned_run(shot["runId"], user) if shot.get("runId") else None
    return bool(
        _has_prepared_retry(shot)
        or (run and (run.status in ACTIVE_RUN_STATUSES or run.stage == "manual_reconciliation" or _refund_pending(run)))
        or shot.get("reviewPending")
    )


def _pending_reference_names(payload: Dict[str, Any]) -> Dict[str, str]:
    if payload.get("phase") != PHASE_REFERENCES:
        return {}
    return {shot["generatedReferenceId"]: shot["title"] for shot in _phase_shots(payload)}


def _renew_generated_reference(payload: Dict[str, Any], shot: Dict[str, Any]) -> None:
    """An earlier, partially successful import may already own the old ID."""
    old_id = shot["generatedReferenceId"]
    new_id = f"ref-{secrets.token_hex(12)}"
    for dependent in _video_shots(payload):
        request = dependent["request"]
        if old_id not in request.get("imageIds", []):
            continue
        # Verify the previous binding before signing the one slot that changed.
        _check_approved_request(dependent, AgentCreatePayload(**request))
        request["imageIds"] = [new_id if key == old_id else key for key in request["imageIds"]]
        request["imageNames"] = _reference_names(request["imageIds"])
        dependent["approvedSignature"] = _request_signature(AgentCreatePayload(**request), dependent.get("limitTuning"))
    shot["generatedReferenceId"] = new_id


async def edit_plan_shot(
    action_id: str, index: int, user: UserRecord, edit: ShotEdit, *, director_style: Optional[str] = None,
    additional_images: Sequence[str] = (), director_turn: Optional[DirectorTurn] = None,
) -> Dict[str, Any]:
    async with plan_lock(action_id):
        action = _editable_plan(action_id, user)
        _check_plan_revision(action, edit.expectedUpdatedAt)
        payload = action["payload"]
        shot = _find_shot(payload, index)
        if _shot_is_active(shot, user) or action_id in director_busy:
            raise HTTPException(status_code=409, detail="请等这个镜头处理完再修改")
        if index < payload.get("referenceCount", 0) and payload.get("phase") == PHASE_VIDEO:
            raise HTTPException(status_code=409, detail="这张参考图已用于分镜")
        status = action["status"]
        request = dict(shot["request"])
        if isinstance(edit, DirectorShotEdit) or director_style is not None:
            if (status in {STATUS_RUNNING, STATUS_PARTIAL} or shot.get("attempt") or shot.get("runId")) and (
                request.get("imageIds") or shot.get("outcome") == "failed"
            ):
                raise HTTPException(409, "已提交的参考图或失败镜头只能按原方案重试，导演不能改稿或换图。可在方案卡片手动编辑。")
        if isinstance(edit, DirectorShotEdit) and (edit.image_ids is not None or edit.image_roles is not None):
            old_ids = request.get("imageIds") or []
            ids = edit.image_ids if edit.image_ids is not None else old_ids
            previous_roles = dict(zip(old_ids, request.get("imageRoles") or []))
            roles = edit.image_roles if edit.image_roles is not None else [previous_roles.get(key, "") for key in ids]
            images = _shot_images(request["taskType"], ids, roles)
            allowed_ids = old_ids + [key for key in additional_images if key not in old_ids]
            if (images["imageIds"] != allowed_ids
                    or images["imageRoles"][:len(old_ids)] != (request.get("imageRoles") or [])):
                raise HTTPException(409, "不能删除、替换或重排原参考图和角色。草稿只能在原图之后追加用户指定的新图。")
            request.update(images)
        if edit.prompt is not None:
            if director_style is not None:
                request["directorStyle"] = director_style
                edit = edit.model_copy(update={"prompt": director_prompt(edit.prompt, director_style)})
            request["idea"] = edit.prompt.strip()
            if not request["idea"]:
                raise HTTPException(status_code=400, detail="请输入生成提示词")
            style = request.get("directorStyle") or ""
            if phrase := cross_shot_reference(request["idea"].replace(style, "") if style else request["idea"]):
                raise HTTPException(status_code=400, detail=cross_shot_error(phrase))
            if len(request["idea"]) > 5000:
                raise HTTPException(status_code=400, detail="含画风的提示词不能超过 5000 字，请缩短镜头描述")
        if edit.duration is not None and request.get("taskType") == "multiframe2video":
            raise HTTPException(status_code=400, detail="智能多帧的时长由各段转场决定")
        if edit.duration is not None:
            request["duration"] = edit.duration
        if request != shot["request"]:
            if action["status"] == STATUS_RUNNING and not shot.get("runId") and shot in _phase_shots(payload):
                raise HTTPException(status_code=409, detail="这个镜头正在等待提交，请暂停或等它处理完再修改")
            try:
                updated_request = AgentCreatePayload(**request)
            except ValidationError as exc:
                raise HTTPException(status_code=400, detail="请核对本镜的参考图 id、数量和名称") from exc
            check_image_mentions(updated_request, other_roles=[
                role for item in _video_shots(payload) for role in item["request"].get("imageRoles", [])
            ])
            new_price = price_shot(updated_request, user, pending_image_ids=_pending_reference_names(payload))
            if shot.get("runId"):
                _note_finished_runs(payload, user)
                if shot.get("generatedReferenceId") and payload.get("phase") == PHASE_REFERENCES:
                    _renew_generated_reference(payload, shot)
                _start_new_attempt(shot, reason="已修改分镜，等待确认")
                if payload.get("pauseReason") == INPUT_CHANGE_NOTICE:
                    # Another shot can still require an edit or settlement.
                    payload["pauseReason"] = _manual_pause_reason(_phase_shots(payload))
                payload["events"] = [
                    event for event in payload.get("events", [])
                    if event.get("shot") != index and event["type"] != EVENT_ALL_SUCCEEDED
                ]
                payload["delivered"] = False
                if status == STATUS_RUNNING:
                    shot["approvalRequired"] = True
                else:
                    status = STATUS_PENDING
            if edit.prompt is not None and request["idea"] != shot["request"]["idea"]:
                # A manual rewrite becomes the new baseline, even when it
                # happens to end with the same words as a technical note.
                if request["taskType"] != "multiframe2video" or len(request["imageIds"]) <= 2:
                    shot.pop("limitTuning", None)
            shot.update(request=request, approvedPrompt=request["idea"], credits=new_price, approvedCredits=new_price)
            shot.pop("manualRetryPending", None)
            shot["approvedSignature"] = _request_signature(updated_request, shot.get("limitTuning"))
            shot.pop("preferredRunId", None)
            shot.pop("qualityRetakes", None)
        for name in ("title", "composition", "cut"):
            value = getattr(edit, name)
            if value is not None and (name != "title" or value.strip()):
                shot[name] = value.strip()
        payload["totalCredits"] = sum(item["credits"] for item in _phase_shots(payload))
        store = get_state_store()
        with store.transaction() as connection:
            video_service.current_submission_user(store, user, connection)
            if director_turn:
                director_turn.check_target(action_id, action["updatedAt"])
                store.bind_director_submission(connection, user.id, action["conversationId"], director_turn,
                                               action_id=action_id)
            if not store.update_studio_action(
                action_id, status=status, payload=payload,
                expected_updated_at=action["updatedAt"], connection=connection,
            ):
                raise HTTPException(status_code=409, detail="方案已更新，请核对最新分镜后再保存")
            # Capture this edit's revision before a second writer can change it.
            edited = store.get_studio_action(action_id, connection=connection)
        return action_view(edited, user)


async def auto_dispatch_edited_shot(
    action_id: str, index: int, user: UserRecord, *, expected_updated_at: Optional[float] = None,
) -> Dict[str, Any]:
    """Immediately submit a shot revised in full-autonomy mode without waiting for manual click."""
    assert_task_submission_allowed(user)
    should_approve = False
    approve_phase: Optional[str] = None
    approve_credits: Optional[int] = None
    should_dispatch = False
    async with plan_lock(action_id):
        action = get_owned_action(action_id, user)
        _check_plan_revision(action, expected_updated_at)
        if action["kind"] != KIND_PLAN:
            raise HTTPException(status_code=400, detail="只有制作方案支持自动执行分镜修改")
        payload = action["payload"]
        shot = _find_shot(payload, index)
        if shot not in _phase_shots(payload):
            return action_view(action, user, include_takes=False)
        if action["status"] == STATUS_RUNNING and shot.get("approvalRequired"):
            store = get_state_store()
            if _refresh_quote(payload, [shot], user):
                store.update_studio_action(action_id, payload=payload, expected_updated_at=action["updatedAt"])
                raise HTTPException(409, "生成所需积分已更新，请查看新价格后再确认")
            price = shot["credits"]
            balance = video_service.get_balance(user)
            if balance < price:
                raise HTTPException(
                    status_code=402,
                    detail=f"积分不足，重新生成这个镜头需要 {price} 积分，当前余额 {balance} 积分",
                )
            shot.pop("approvalRequired", None)
            with store.transaction() as connection:
                video_service.current_submission_user(store, user, connection)
                if not _automatic_approval_allowed(action):
                    raise HTTPException(409, "全托管已关闭，请手动确认方案")
                if not store.update_studio_action(
                    action_id, payload=payload, expected_statuses=[STATUS_RUNNING],
                    expected_updated_at=action["updatedAt"], connection=connection,
                ):
                    raise HTTPException(409, "方案已更新，请查看最新分镜后再确认")
            should_dispatch = True
        elif action["status"] in {STATUS_PENDING, STATUS_PARTIAL} and _needs_submission(shot):
            should_approve = True
            approve_phase = payload.get("phase")
            approve_credits = sum(item["credits"] for item in _phase_shots(payload) if _needs_submission(item))
    if should_dispatch:
        await dispatch_plan(action_id, per_shot=True)
        return action_view(get_owned_action(action_id, user), user, include_takes=False)
    if should_approve:
        return await approve(
            action_id, user, phase=approve_phase, expected_credits=approve_credits,
            expected_updated_at=action["updatedAt"], automatic=True,
        )
    return action_view(get_owned_action(action_id, user), user, include_takes=False)


def _take_request(payload: Dict[str, Any], shot: Dict[str, Any], kind: str) -> AgentCreatePayload:
    request = AgentCreatePayload(**shot["request"])
    _check_approved_request(shot, request)
    if task_media_kind(request.taskType) != "video":
        raise HTTPException(status_code=400, detail="只有视频分镜可以试拍")
    pending = _pending_reference_names(payload)
    if pending.keys() & set(request.imageIds):
        raise HTTPException(status_code=409, detail="请先生成这个镜头使用的参考图")
    if kind == "video":
        return request
    images = request.imageIds
    task_type = "image2image" if images else "text2image"
    model = default_generation_model(task_type)
    resolutions = task_resolutions(task_type, model)
    composition = shot.get("composition") or ""
    preview_instruction = "绘制一张单独的视频分镜画面，表现预期构图、主体站位与光线。不要文字、边框或拼图。\n"
    prefix = preview_instruction + composition + "\n"
    prompt = prefix[:5000 - len(request.idea)] + request.idea
    return build_shot_payload(PlanShotInput(
        task_type=task_type, model=model, prompt=prompt,
        image_ids=images, ratio=request.ratio,
        resolution=resolutions[0] if resolutions else "",
    ))


def quote_take(action_id: str, index: int, kind: str, user: UserRecord) -> Dict[str, Any]:
    action = _editable_plan(action_id, user)
    payload = action["payload"]
    return {
        "credits": price_shot(_take_request(payload, _find_shot(payload, index), kind), user),
        "updatedAt": action["updatedAt"],
    }


async def generate_take(
    action_id: str, index: int, kind: str, expected_credits: int, nonce: str, user: UserRecord,
    *, expected_updated_at: Optional[float] = None, director_turn: Optional[DirectorTurn] = None,
) -> Dict[str, Any]:
    async with plan_lock(action_id):
        action = _editable_plan(action_id, user)
        payload = action["payload"]
        shot = _find_shot(payload, index)
        takes = shot.setdefault("takes", [])
        # Recording an accepted trial advances the revision. A client that lost
        # the response can still retrieve it with its original nonce.
        if any(take["nonce"] == nonce for take in takes):
            return action_view(action, user)
        _check_plan_revision(action, expected_updated_at)
        if len(takes) >= MAX_SHOT_HISTORY:
            raise HTTPException(status_code=409, detail="这个镜头的试拍版本已达上限")
        if any((run := _owned_run(take["runId"], user)) and run.status in ACTIVE_RUN_STATUSES for take in takes):
            raise HTTPException(status_code=409, detail="这个镜头已有试拍正在处理")
        request = _take_request(payload, shot, kind)
        store = get_state_store()

        def record_trial(connection, run: AgentRun) -> None:
            # Link the trial in the same transaction as the debit and run.
            # A concurrent edit, dismissal or cleanup must abort all three.
            if director_turn:
                director_turn.check_target(action_id, action["updatedAt"])
                store.bind_director_submission(connection, user.id, action["conversationId"], director_turn,
                                               action_id=action_id, run_id=run.id)
            takes.append({"nonce": nonce, "kind": kind, "runId": run.id})
            if not store.update_studio_action(
                action_id, payload=payload, expected_updated_at=action["updatedAt"], connection=connection,
            ):
                raise HTTPException(409, "方案已更新，请核对最新分镜后重新获取试拍报价")

        await video_service.create_run(
            request, user, idempotency_key=f"studio-take:{action_id}:{index}:{nonce}",
            max_credit_cost=expected_credits, on_commit=record_trial,
        )
        return action_view(get_owned_action(action_id, user), user)


async def select_take(
    action_id: str, index: int, run_id: str, user: UserRecord, *, expected_updated_at: Optional[float] = None,
    director_turn: Optional[DirectorTurn] = None,
) -> Dict[str, Any]:
    async with plan_lock(action_id):
        action = _editable_plan(action_id, user)
        _check_plan_revision(action, expected_updated_at)
        payload = action["payload"]
        shot = _find_shot(payload, index)
        run = _owned_run(run_id, user)
        available = {take["runId"] for take in shot.get("takes", []) if take["kind"] == "video"}
        available.update(item.get("runId") for item in shot.get("history", []))
        available.add(shot.get("runId"))
        if (not run or run_id not in available or run.mediaType != "video" or run.status != "completed"
                or not _take_url(run)):
            raise HTTPException(status_code=404, detail="找不到可采用的视频版本")
        if (
            _shot_is_active(shot, user) or action_id in director_busy
            or (action["status"] == STATUS_RUNNING and shot in _phase_shots(payload) and shot["status"] == "waiting")
            or _pending_reference_names(payload).keys() & set(shot["request"].get("imageIds", []))
        ):
            raise HTTPException(status_code=409, detail="这个镜头尚未准备好，请稍后采用版本")
        if not shot.get("runId") or shot.get("outcome") != "succeeded":
            if shot.get("runId") and shot["runId"] != run_id:
                _start_new_attempt(shot, reason="采用已有版本")
            shot.update(runId=run_id, status="submitted", outcome="succeeded", settledRunId=run_id, acceptedByUser=run_id)
        shot["preferredRunId"] = run_id
        if payload.get("managedQuality"):
            _forget_review(shot)
            shot.pop("reviewPending", None)
            payload.pop("filmReview", None)
            payload["events"] = [e for e in payload.get("events", []) if e["type"] != EVENT_ALL_SUCCEEDED]
            payload["delivered"] = False
        shot.pop("reselectTake", None)
        shot.pop("manualRetryPending", None)
        shot.pop("approvalRequired", None)
        status = action["status"]
        if status in {STATUS_PENDING, STATUS_PARTIAL} and payload.get("phase") != PHASE_REFERENCES and all(
            item.get("outcome") == "succeeded" for item in _phase_shots(payload)
        ):
            status = STATUS_RUNNING if len(_directed_videos(payload)) >= 2 else STATUS_COMPLETED
            payload["pauseReason"] = None
        store = get_state_store()
        with store.transaction() as connection:
            video_service.current_submission_user(store, user, connection)
            try:
                current = AgentRun(**store.get_agent_run(run_id, connection=connection))
            except RecordNotFoundError as exc:
                raise HTTPException(404, "找不到可采用的视频版本") from exc
            if (current.userId != user.id or current.mediaType != "video" or current.status != "completed"
                    or not _take_url(current)):
                raise HTTPException(409, "视频版本已变化，请刷新后重新选择。")
            if director_turn:
                director_turn.check_target(action_id, action["updatedAt"])
                store.bind_director_submission(connection, user.id, action["conversationId"], director_turn,
                                               action_id=action_id, run_id=run_id)
            if not store.update_studio_action(
                action_id, status=status, payload=payload, expected_updated_at=action["updatedAt"], connection=connection,
            ):
                raise HTTPException(409, "方案已更新，请核对最新分镜后再采用版本")
        return action_view(get_owned_action(action_id, user), user)


def dismiss(action_id: str, user: UserRecord) -> Dict[str, Any]:
    action = get_owned_action(action_id, user)
    allowed = [STATUS_PENDING, STATUS_PARTIAL] if action["kind"] == KIND_PLAN else [STATUS_PENDING]
    if action["status"] not in allowed:
        raise HTTPException(status_code=409, detail=_closed_message(action["status"]))
    if not get_state_store().update_studio_action(
        action_id,
        status=STATUS_DISMISSED,
        expected_statuses=allowed,
    ):
        raise HTTPException(status_code=409, detail="这个操作的状态刚刚变化了，请刷新后再试")
    return action_view(get_owned_action(action_id, user), user)


def _closed_message(status: str) -> str:
    return {
        STATUS_RUNNING: "这个方案正在生成中",
        STATUS_COMPLETED: "这个操作已经完成了",
        STATUS_FAILED: "这个操作已经结束了",
        STATUS_DISMISSED: "这个操作已取消",
        STATUS_SUPERSEDED: "这个方案已被新方案替换",
    }.get(status, "这个操作当前不能执行")


def _execute_run_change(action: Dict[str, Any], user: UserRecord) -> None:
    runs = action["payload"]["runs"]
    for item in runs:
        try:
            if action["kind"] == KIND_CANCEL:
                video_service.cancel_run(item["runId"], user, own_only=True)
                item["result"] = "cancelled"
            else:
                video_service.delete_run(item["runId"], user, own_only=True)
                item["result"] = "deleted"
        except HTTPException as exc:
            item["result"] = "failed"
            item["error"] = "找不到这个任务" if exc.status_code in {403, 404} else str(exc.detail)
    succeeded = sum(1 for item in runs if item["result"] != "failed")
    status = STATUS_COMPLETED if succeeded == len(runs) else (STATUS_PARTIAL if succeeded else STATUS_FAILED)
    get_state_store().update_studio_action(action["id"], status=status, payload={"runs": runs})


# ------------------------------------------------------------------
# Plan dispatch
# ------------------------------------------------------------------

def _owned_run(run_id: str, user: UserRecord) -> Optional[AgentRun]:
    run = agent_runs.get(run_id) or load_agent_run_from_store(run_id)
    if not run or run.userId != user.id:
        return None
    return run


def _is_retry_later(exc: HTTPException) -> bool:
    """Errors that clear up by themselves: the active-run limit and a full queue."""
    if exc.status_code == 503 and "队列" in str(exc.detail):
        return True
    return exc.status_code == 429 and "同时处理中" in str(exc.detail)


def _idempotency_key(action_id: str, shot: Dict[str, Any]) -> str:
    # Same key for every submission of one attempt, so a restart never charges
    # twice; a retry is a new attempt and gets its own key.
    attempt = int(shot.get("attempt") or 0)
    prefix = "studio-single" if shot.get("standalone") else "studio-plan"
    base = f"{prefix}:{action_id}:{shot['index']}"
    return base if attempt == 0 else f"{base}:r{attempt}"


def _needs_submission(shot: Dict[str, Any]) -> bool:
    if shot.get("reselectTake"):
        return False
    if shot.get("runId"):
        return shot.get("outcome") in {"failed", "cancelled", "review_rejected"}
    return shot["status"] in {"waiting", "failed"}


def _restore_approved_prompt(shot: Dict[str, Any]) -> None:
    if "approvedPrompt" not in shot:
        # Earlier versions could rewrite the request after the first attempt.
        first_attempt = next(
            (item for item in shot.get("history", []) if item.get("attempt") == 1 and "prompt" in item),
            None,
        )
        shot["approvedPrompt"] = first_attempt["prompt"] if first_attempt else shot["request"]["idea"]
    shot["request"]["idea"] = shot["approvedPrompt"]


def _start_new_attempt(shot: Dict[str, Any], *, reason: str) -> None:
    """Archive the finished attempt and queue the shot again."""
    history = shot.setdefault("history", [])
    history.append({
        "attempt": int(shot.get("attempt") or 0) + 1,
        "prompt": shot["request"].get("idea", ""),
        "runId": shot.get("runId"),
        "outcome": shot.get("outcome"),
        "error": shot.get("error"),
        "reason": shot.get("retryReason"),
        "quality": shot.get("quality"),
        **({"qualityRevision": shot["qualityRevision"]} if shot.get("qualityRevision") else {}),
        **({"qualityDigest": shot["qualityDigest"]} if shot.get("qualityDigest") else {}),
        **({"manualSettlement": shot["manualSettlement"]} if shot.get("manualSettlement") else {}),
    })
    _restore_approved_prompt(shot)
    del history[:-MAX_SHOT_HISTORY]
    shot["attempt"] = int(shot.get("attempt") or 0) + 1
    for field in ("quality", "qualityRunId", "qualityRevision", "qualityDigest", "reviewPending", "acceptedByUser",
                  "manualSettlement", "refundPending", "preferredRunId", "reselectTake"):
        shot.pop(field, None)
    shot.update(status="waiting", runId=None, outcome=None, error=None, settledRunId=None, retryReason=reason)


def _has_prepared_retry(shot: Dict[str, Any]) -> bool:
    return bool(shot.get("autoRetryPending") or shot.get("retryStaged") or shot.get("qualityRetryPending")
                or shot.get("tuningPending"))


def _tuned_request(shot: Dict[str, Any], key: str) -> AgentCreatePayload:
    """Replace only our own trailing note. Never edit or truncate the original."""
    request = dict(shot["request"])
    original = shot.get("approvedPrompt", request["idea"])
    if original != request["idea"]:
        raise HTTPException(400, "原提示词未确认，已暂停微调")
    if key == "original":
        return AgentCreatePayload(**request)
    note = "\n" + TUNING_NOTES[key]
    previous = TUNING_NOTES.get(shot.get("limitTuning"))
    suffix = "\n" + previous if previous else ""
    if request["taskType"] == "multiframe2video" and len(request["imageIds"]) > 2:
        # The CLI consumes the transition prompts instead of idea for 3+ frames.
        prompts = list(request.get("transitionPrompts") or [])
        if not prompts or not prompts[0].strip():
            raise HTTPException(400, "没有可微调的转场提示词")
        prompts[0] = prompts[0].removesuffix(suffix) + note
        request["transitionPrompts"] = prompts
    else:
        request["idea"] = original.removesuffix(suffix) + note
    return AgentCreatePayload(**request)


def _choose_tuning(shot: Dict[str, Any], choice: Any) -> Tuple[str, AgentCreatePayload]:
    """Use only a fitting option for this medium, or keep the entire original."""
    task = shot["request"]["taskType"]
    if task != "image_upscale" and shot["request"]["idea"].strip():
        allowed = ("continuity", "motion", "detail", "space") if task_media_kind(task) == "video" else ("detail", "space")
        options = [key for key in allowed if key != shot.get("limitTuning")]
        for key in sorted(options, key=lambda candidate: candidate != choice):
            try:
                return key, _tuned_request(shot, key)
            except ValidationError:
                # A 5000 character original or full transition stays intact.
                continue
    return "original", _tuned_request(shot, "original")


def _accept_tuning(shot: Dict[str, Any], run: Dict[str, Any]) -> None:
    """Record the actual accepted text, including after a crash during admission."""
    key = shot.pop("tuningPending", None)
    if not key:
        return
    if key != "original":
        shot["limitTuning"] = key
    shot["autoRetries"] = int(shot.get("autoRetries") or 0) + 1
    shot["roundStartRetries"] = shot["autoRetries"]
    shot["tuningRounds"] = int(shot.get("tuningRounds") or 0) + 1
    shot["approvedPrompt"] = shot["request"]["idea"] = run["idea"]
    shot["request"]["transitionPrompts"] = run.get("transitionPrompts") or []


def _finish_chat_retry(shot: Dict[str, Any], *, accepted: bool) -> None:
    grant = shot.pop("chatRetry", None)
    if accepted and grant and grant.get("singleAttempt"):
        # While waiting for a slot this is still an active order. Disable
        # only future retries once its own debit has been accepted.
        shot["autoRetryStopped"] = True
        shot["limitedRetry"] = True


def _discard_prepared_retries(
    action: Dict[str, Any], *, only_exhausted: bool = False, shot_index: Optional[int] = None,
    include_manual: bool = False,
) -> None:
    """Return unsubmitted retries to the last actual attempt."""
    payload = action["payload"]
    shots = _phase_shots(payload) if shot_index is None else [_find_shot(payload, shot_index)]
    for shot in shots:
        if not _has_prepared_retry(shot) and not (include_manual and shot.get("manualRetryPending")):
            continue
        if only_exhausted and (
            not shot.get("autoRetryPending") or _round_retries(shot) < MAX_AUTO_RETRIES
        ):
            continue
        pending = shot.pop("autoRetryPending", False)
        shot.pop("manualRetryPending", None)
        quality_retry = shot.pop("qualityRetryPending", False)
        shot.pop("retryStaged", None)
        # Admission may have committed just before a shutdown or disconnect.
        # Recover that run before rolling back the attempt and its idempotency key.
        accepted = get_state_store().find_agent_run_by_idempotency(
            action["userId"], _idempotency_key(action["id"], shot),
        )
        _finish_chat_retry(shot, accepted=bool(accepted))
        if accepted:
            shot.update(status="submitted", runId=accepted["id"], outcome=None, error=None, settledRunId=None)
            _accept_tuning(shot, accepted)
            if pending:
                shot["autoRetries"] = int(shot.get("autoRetries") or 0) + 1
            if quality_retry:
                shot["qualityRetakes"] = int(shot.get("qualityRetakes") or 0) + 1
        elif shot.get("history") and shot["history"][-1].get("runId"):
            shot.pop("tuningPending", None)
            previous = shot["history"].pop()
            shot.update(
                status="submitted", runId=previous["runId"], outcome=previous["outcome"],
                error=previous["error"], settledRunId=previous["runId"], retryReason=previous.get("reason"),
                attempt=previous["attempt"] - 1,
            )
            if previous.get("quality"):
                shot.update(quality=previous["quality"], qualityRunId=previous["runId"],
                            qualityRevision=previous.get("qualityRevision"), qualityDigest=previous.get("qualityDigest"))
        else:
            shot.update(status="failed", error=shot.get("error") or "自动重试已停止")


def _retry_source(shot: Dict[str, Any]) -> Optional[str]:
    """An automatic retake depends on the rejected clip. Manual edits do not."""
    history = shot.get("history")
    if history and (shot.get("autoRetryPending") or shot.get("tuningPending")
                    or shot.get("manualRetryPending") or shot.get("qualityRetryPending")):
        return history[-1].get("runId")
    return None


def _refund_pending(run: AgentRun, connection=None) -> bool:
    return (run.status == "failed" and run.stage != "manual_reconciliation"
            and not retry_refund_verified(get_state_store(), connection, run))


def _retry_source_valid(shot: Dict[str, Any], prior: AgentRun, connection=None) -> bool:
    if shot.get("qualityRetryPending"):
        revision = shot["history"][-1].get("qualityRevision")
        return bool(revision and shot["history"][-1].get("qualityDigest") and revision == _review_revision(prior))
    if not shot.get("manualRetryPending") and retry_blocking_failure(
        prior.error, *(scene.error for scene in prior.scenes),
    ):
        return False
    confirmed_refund = bool(shot.get("manualRetryPending") and shot["history"][-1].get("manualSettlement") == "manual_refunded")
    return (prior.status == "failed" and prior.stage != "manual_reconciliation"
            and (prior.stage == "manual_refunded") == confirmed_refund and not _refund_pending(prior, connection))


def _withdraw_obsolete_retries(action: Dict[str, Any], user: UserRecord) -> None:
    for shot in _phase_shots(action["payload"]):
        if prior_id := _retry_source(shot):
            prior = _owned_run(prior_id, user)
            if not prior or not _retry_source_valid(shot, prior):
                # This also recovers a newer retry if its debit already committed.
                _discard_prepared_retries(action, shot_index=shot["index"], include_manual=True)


def _retry_session(user: UserRecord) -> str:
    # Persist neither the email nor a login token in a staged attempt.
    identity = json.dumps([user.id, user.email, user.role, user.tokenVersion])
    return hashlib.sha256(identity.encode()).hexdigest()


def _check_retake_content(shot: Dict[str, Any], user_id: str) -> None:
    """Called by the admitted generation worker before opening its write transaction."""
    prior = shot["history"][-1]
    if not _matches_reviewed_content(prior, prior["runId"], user_id):
        raise _OriginalRunChanged


def _check_retry_commit(action_id: str, shot: Dict[str, Any], connection, retry: AgentRun) -> None:
    """Roll back the debit if the original changed or a stop arrived while waiting for SQLite."""
    if run_id := _retry_source(shot):
        try:
            prior = AgentRun(**get_state_store().get_agent_run(run_id, connection=connection))
        except RecordNotFoundError as exc:
            raise _OriginalRunChanged from exc
        if prior.userId != retry.userId or not _retry_source_valid(shot, prior, connection):
            raise _OriginalRunChanged
    if _has_prepared_retry(shot):
        _check_retry_admission(action_id, shot["index"])
    if shot.get("qualityRetryPending") and (shot["history"][-1].get("quality") or {}).get("verified"):
        store = get_state_store()
        action = store.get_studio_action(action_id, connection=connection)
        if not action or action["status"] != STATUS_RUNNING or not autopilot_enabled(action["payload"]):
            raise HTTPException(409, "托管已暂停，未提交质量重拍")
        meta = store.get_studio_conversation_metadata(action["conversationId"], connection=connection)
        if not meta or meta["userId"] != retry.userId or meta.get("executionMode") != "auto":
            raise HTTPException(409, "全托管已关闭，未提交质量重拍")
    if grant := shot.get("chatRetry"):
        store = get_state_store()
        current = UserRecord(**store.get_user(user_id=retry.userId, connection=connection))
        if grant["session"] != _retry_session(current) or not store.attach_director_retry(
            connection, grant["requestId"], action_id, retry.userId, grant["createdAt"], retry.id,
        ):
            raise HTTPException(409, "对话或登录状态已变更，请在方案卡片上重新确认。")


def _note_finished_runs(payload: Dict[str, Any], user: UserRecord) -> None:
    """Record each shot's run result once, queueing an event for the assistant on failure."""
    events = payload.setdefault("events", [])
    for shot in _phase_shots(payload):
        follow_up = autopilot_enabled(payload) and not shot.get("autoRetryStopped")
        run_id = _selected_run_id(shot)
        if not run_id:
            continue
        run = _owned_run(run_id, user)
        shot.pop("manualSettlement", None)
        shot.pop("refundPending", None)
        shot.pop("reselectTake", None)
        if run is None or _video_unavailable(run):
            outcome, error = "cancelled", "任务记录已被删除"
            if run is not None:
                # Keep the selection while storage is offline. Never turn a missing file into a paid retry.
                shot["reselectTake"] = True
                error = RESELECT_TAKE
            elif shot.get("preferredRunId"):
                alternatives = {shot.get("runId")}
                alternatives.update(take["runId"] for take in shot.get("takes", []) if take["kind"] == "video")
                alternatives.update(item.get("runId") for item in shot.get("history", []))
                # Never discard the selection while an unselected original
                # could later come back online and be delivered in its place.
                if (shot.get("runId") != run_id or any(
                    (other := _owned_run(key, user)) and other.status == "completed" and not _video_unavailable(other)
                    for key in alternatives if key and key != run_id
                )):
                    shot["reselectTake"] = True
                    error = RESELECT_TAKE
                else:
                    shot.pop("preferredRunId", None)
            events[:] = [event for event in events if event["type"] != EVENT_ALL_SUCCEEDED]
            payload["delivered"] = False
        elif run.status in FINAL_RUN_STATUSES:
            if shot.get("standalone"):
                shot["request"]["folderKey"] = run.folderKey or ""
            outcome = RUN_OUTCOMES[run.status]
            error = None
            if outcome == "failed":
                blocker = retry_blocking_failure(run.error, *(scene.error for scene in run.scenes))
                error = hide_account_fault(blocker or run.error) or "生成失败"
            if outcome == "failed" and run.stage in MANUAL_SETTLEMENTS:
                shot["manualSettlement"] = run.stage
                error = MANUAL_SETTLEMENTS[run.stage]
                follow_up = False
            if _refund_pending(run):
                # A failed run and its refund are committed separately. Polling
                # and older clients can observe the interval between them.
                shot["refundPending"] = True
                error = REFUND_PENDING
        else:
            continue
        if outcome == "succeeded" and run.mediaType == "video" and (payload.get("review") or {}).get("enabled") and not payload.get("reviewDisabled"):
            if shot.get("acceptedByUser") != run_id and shot.get("preferredRunId") != run_id:
                # Older releases paused rejected shots without a file fingerprint.
                # Keep that user decision pending on upgrade. The missing digest
                # still prevents automatic delivery and a paid retake.
                if (payload.get("pauseReason") and shot.get("outcome") == "review_rejected"
                        and shot.get("qualityRunId") == shot.get("settledRunId") == run_id
                        and (shot.get("quality") or {}).get("status") == "rejected"
                        and not shot.get("qualityRevision") and not shot.get("qualityDigest")
                        and not shot.get("reviewPending") and not shot.get("qualityRetryPending")):
                    continue
                if (shot.get("qualityRunId") != run_id
                        or (not payload.get("delivered") and not _review_current(shot, run))):
                    # Withdraw a stale rejection or pending delivery. A restored
                    # file at the same path may no longer be the reviewed clip.
                    if (shot.get("quality") or {}).get("waitingFor") != run_id:
                        _forget_review(shot)
                    events[:] = [event for event in events if event["type"] != EVENT_ALL_SUCCEEDED]
                    shot.update(reviewPending=True, outcome=None, error=None)
                    continue
                if (shot.get("quality") or {}).get("status") == "rejected":
                    outcome = "review_rejected"
                    error = shot["quality"].get("reason")
        shot.pop("reviewPending", None)
        # A late result can still turn a failed run into a completed one.
        shot["outcome"] = outcome
        shot["error"] = error
        if shot.get("refundPending"):
            shot.pop("settledRunId", None)
        if outcome != "failed" or shot.get("settledRunId") != run_id or shot.get("manualSettlement"):
            # Drop stale notices and bound the queue during a director outage.
            events[:] = [event for event in events if not (
                event["type"] == EVENT_SHOT_FAILED and event.get("shot") == shot["index"]
            )]
        if shot.get("refundPending") or shot.get("settledRunId") == run_id:
            continue
        shot["settledRunId"] = run_id
        if outcome == "failed" and follow_up:
            events.append({
                "id": secrets.token_hex(6),
                "type": EVENT_SHOT_FAILED,
                "shot": shot["index"],
                "runId": run_id,
                "attempt": int(shot.get("attempt") or 0),
                "error": error,
            })



def _directed_videos(payload):
    if not payload.get("managedQuality") or payload.get("phase") == PHASE_REFERENCES:
        return []
    return [s for s in _video_shots(payload) if task_media_kind(s["request"]["taskType"]) == "video"]


def _review_stamp(payload, shots, runs):
    # Include the actual cut order, file identities, manual selections and
    # creative requirements so late reviews cannot invalidate a new version.
    return hashlib.sha256(json.dumps([
        payload.get("directorBook"), payload.get("managedQuality"),
        [(s["index"], _selected_run_id(s), s.get("preferredRunId"), s.get("qualityDigest"), _review_revision(r),
          s["request"], studio_quality.shot_brief(s)) for s, r in zip(shots, runs)]
    ], sort_keys=True).encode()).hexdigest()


def _schedule_film(action_id, payload, user):
    videos = _directed_videos(payload)
    if len(videos) < 2 or payload.get("delivered"):
        return
    if not all(s.get("outcome") == "succeeded" for s in videos):
        payload.pop("filmReview", None)
        return
    runs = [_owned_run(_selected_run_id(s), user) for s in videos]
    if not all(runs):
        return
    stamp = _review_stamp(payload, videos, runs)
    film = payload.get("filmReview", {})
    if film.get("stamp") != stamp:
        payload["events"] = [e for e in payload.get("events", []) if e["type"] != EVENT_ALL_SUCCEEDED]
        payload["filmReview"] = film = {"status": "reviewing", "stamp": stamp}
    key = (action_id, "film")
    if (film["status"] in {"passed", "rejected"} or key in _review_tasks
            or len(_review_tasks) >= 3 or film.get("retryAt", 0) > time.time()):
        return
    _review_tasks.add(key)
    asyncio.create_task(_managed_review(action_id, user, None, key))


def _waiting_review(previous, reason):
    failures = min(6, (previous or {}).get("checks", 0) + 1)
    return {"status": "unavailable", "reason": reason, "checks": failures,
            "retryAt": time.time() + min(300, 10 * 2**(failures - 1))}


async def _managed_review(action_id, user, index, key):
    """A durable pending flag is the queue. Only the expensive read runs outside the plan lock."""
    try:
        store = get_state_store()
        action = store.get_studio_action(action_id)
        if not action or not action["payload"].get("managedQuality"):
            return
        payload = action["payload"]
        film = index is None
        videos = _directed_videos(payload)
        shots = videos if film else [_find_shot(payload, index)]
        if not shots or not all(shots):
            return
        runs = [_owned_run(_selected_run_id(s), user) for s in shots]
        if not all(runs) or (not film and runs[0].id != key[1]):
            return
        stamp = _review_stamp(payload, shots, runs)
        previous = payload.get("filmReview") if film else shots[0].get("quality")
        gateway = payload["managedQuality"]["gateway"]
        digests = []
        try:
            if gateway != _conversation_uses_uncensored(action.get("conversationId")):
                raise ValueError("director provider changed")
            if not app_config.STUDIO_AGENT_IMAGE_INPUT:
                raise ValueError("vision is disabled")
            digests = [await _read_review_digest(r) for r in runs]
            if not all(digests):
                raise ValueError("unreadable clip")
            review_inputs = [studio_quality.review_inputs(payload, s) for s in shots]
            if film:
                result = await studio_quality.review_film(user, gateway, payload["directorBook"], review_inputs, runs)
            else:
                number = next(i for i, s in enumerate(videos, 1) if s["index"] == index)
                result = await studio_quality.review_shot(user, gateway, payload["directorBook"], review_inputs[0], runs[0], number)
            if result["status"] not in {"passed", "rejected"} or (
                result["status"] == "rejected" and not result.get("verified")
            ):
                raise ValueError("inconclusive verdict")
            if digests != [await _read_review_digest(r) for r in runs]:
                return
        except Exception as exc:
            # Review outages never trigger a generation or masquerade as a pass.
            logger.warning("Director review deferred: %s %s (%s)", action_id, index, type(exc).__name__)
            reason = "画面审阅暂不可用或证据不足，后台将自动复核"
            if not app_config.STUDIO_AGENT_IMAGE_INPUT:
                reason = "导演图片输入未开启，启用后将自动复核"
            elif gateway != _conversation_uses_uncensored(action.get("conversationId")):
                reason = "审阅通道已切换，请恢复原通道后继续"
            result = _waiting_review(previous, reason)
        async with plan_lock(action_id):
            current = store.get_studio_action(action_id)
            if not current or current["status"] not in {STATUS_RUNNING, STATUS_PARTIAL}:
                return
            latest = current["payload"]
            if not latest.get("managedQuality") or latest.get("delivered"):
                return
            selected = _directed_videos(latest) if film else [_find_shot(latest, index)]
            if not all(selected) or len(selected) != len(runs):
                return
            actual = [_owned_run(_selected_run_id(s), user) for s in selected]
            if not all(actual) or _review_stamp(latest, selected, actual) != stamp:
                return
            if film:
                if (latest.get("filmReview") or {}).get("stamp") != stamp:
                    return
                latest["filmReview"] = {**result, "stamp": stamp}
                if result["status"] == "rejected":
                    target = selected[result["shot"] - 1]
                    if not target.get("preferredRunId") and not target.get("acceptedByUser"):
                        target["quality"] = result
                        target.update(outcome="review_rejected", error=result["reason"])
            else:
                shot = selected[0]
                if not shot.get("reviewPending"):
                    return
                if result["status"] == "unavailable":
                    shot["quality"] = {**result, "waitingFor": actual[0].id}
                else:
                    shot.update(quality=result, qualityRunId=actual[0].id, qualityRevision=_review_revision(actual[0]),
                                qualityDigest=digests[0], reviewPending=False)
            store.update_studio_action(action_id, payload=latest, expected_updated_at=current["updatedAt"])
    finally:
        _review_tasks.discard(key)
    await dispatch_plan(action_id)


def _schedule_quality_reviews(action_id: str, payload: Dict[str, Any], user: UserRecord) -> None:
    if not any(shot.get("reviewPending") for shot in _phase_shots(payload)):
        _schedule_film(action_id, payload, user)
        return
    action = get_state_store().get_studio_action(action_id)
    conversation_id = action.get("conversationId") if action else None
    if _plan_disables_review(payload, conversation_id):
        payload["reviewDisabled"] = True
        payload["review"] = {"enabled": False, "retakes": 0, "reason": "uncensored"}
        for shot in _phase_shots(payload):
            shot.pop("reviewPending", None)
        return
    for shot in _phase_shots(payload):
        if len(_review_tasks) >= 3:
            break
        run_id = shot.get("runId")
        if not shot.get("reviewPending") or not run_id or (action_id, run_id) in _review_tasks:
            continue
        if (shot.get("quality") or {}).get("retryAt", 0) > time.time():
            continue
        run = _owned_run(run_id, user)
        if run is not None:
            _review_tasks.add((action_id, run_id))
            if payload.get("managedQuality"):
                asyncio.create_task(_managed_review(action_id, user, shot["index"], (action_id, run_id)))
            else:
                asyncio.create_task(_review_shot(action_id, shot["index"], run, shot["request"]["idea"]))


async def _review_shot(action_id: str, index: int, run: AgentRun, prompt: str) -> None:
    try:
        action = get_state_store().get_studio_action(action_id)
        if not action or _plan_disables_review(action["payload"], action.get("conversationId")):
            async with plan_lock(action_id):
                store = get_state_store()
                current = store.get_studio_action(action_id)
                if current:
                    current_payload = current["payload"]
                    current_payload["reviewDisabled"] = True
                    current_payload["review"] = {"enabled": False, "retakes": 0, "reason": "uncensored"}
                    shot = _find_shot(current_payload, index)
                    if shot:
                        shot.pop("reviewPending", None)
                    store.update_studio_action(action_id, payload=current_payload)
            return
        revision = _review_revision(run)
        if not revision:
            return
        digest = await _read_review_digest(run)
        if not digest:
            return
        try:
            verdict = await studio_media_review.inspect_run(run, prompt)
        except Exception:
            logger.exception("Video review failed for studio plan %s shot %s", action_id, index)
            verdict = studio_media_review.Verdict(status="unavailable", reason="自动审阅暂不可用，请人工复核")
        if digest != await _read_review_digest(run):
            return
        async with plan_lock(action_id):
            store = get_state_store()
            action = store.get_studio_action(action_id)
            if not action or action["status"] not in {STATUS_RUNNING, STATUS_PARTIAL}:
                return
            payload = action["payload"]
            shot = _find_shot(payload, index)
            if (not shot.get("reviewPending") or _selected_run_id(shot) != run.id
                    or shot.get("qualityRunId") == run.id or revision != _review_revision(run)):
                return
            shot.update(quality=verdict.model_dump(), qualityRunId=run.id, qualityRevision=revision,
                        qualityDigest=digest, reviewPending=False)
            store.update_studio_action(action_id, payload=payload)
    finally:
        _review_tasks.discard((action_id, run.id))
    await dispatch_plan(action_id)


def _stage_quality_retake(payload: Dict[str, Any], shot: Dict[str, Any]) -> None:
    limit = (payload.get("review") or {}).get("retakes", 0)
    managed = bool(payload.get("managedQuality") and (shot.get("quality") or {}).get("verified"))
    if (not shot.get("autoRetryStopped") and shot.get("outcome") == "review_rejected"
            and not shot.get("preferredRunId") and not shot.get("acceptedByUser")
            and (managed or int(shot.get("qualityRetakes") or 0) < limit)):
        result = shot["quality"]["reason"]
        _start_new_attempt(shot, reason=f"画面审阅未通过：{result}")
        shot["qualityRetryPending"] = True


def _manual_pause_reason(shots: List[Dict[str, Any]]) -> Optional[str]:
    if any(shot.get("reselectTake") for shot in shots):
        return RESELECT_TAKE
    if any(shot.get("refundPending") for shot in shots):
        return REFUND_PENDING
    for stage, reason in MANUAL_SETTLEMENTS.items():
        if any(shot.get("manualSettlement") == stage for shot in shots):
            return reason
    if any(shot.get("outcome") == "failed" and failure_kind(shot.get("error")) in INPUT_CHANGE_KINDS
           for shot in shots):
        return INPUT_CHANGE_NOTICE
    return None


def _settle_status(payload: Dict[str, Any], pause_reason: Optional[str]) -> str:
    if pause_reason:
        payload["pauseReason"] = pause_reason
        return STATUS_PARTIAL
    shots = _phase_shots(payload)
    if any(shot["status"] == "waiting" and not shot.get("approvalRequired") for shot in shots):
        return STATUS_RUNNING
    if any(shot.get("runId") and not shot.get("outcome") for shot in shots):
        return STATUS_RUNNING
    follow_up = autopilot_enabled(payload)
    if follow_up and any(shot.get("refundPending") and not shot.get("autoRetryStopped") for shot in shots):
        return STATUS_RUNNING
    if follow_up and any(event_needs_retry(payload, event) for event in payload.get("events", [])):
        return STATUS_RUNNING
    if all(shot.get("outcome") == "succeeded" for shot in shots):
        if payload.get("phase") == PHASE_REFERENCES:
            return STATUS_RUNNING
        if len(_directed_videos(payload)) >= 2 and not payload.get("delivered"):
            film = payload.get("filmReview") or {}
            if film.get("status") == "rejected":
                payload["pauseReason"] = "联审发现已手动采用的镜头存在问题，请核对选定版本。"
                return STATUS_PARTIAL
            if film.get("status") != "passed":
                return STATUS_RUNNING
        if notifications_enabled(payload) and not payload.get("delivered"):
            if not any(event["type"] == EVENT_ALL_SUCCEEDED for event in payload.get("events", [])):
                payload["deliveryQueued"] = True
                payload.setdefault("events", []).append({"id": secrets.token_hex(6), "type": EVENT_ALL_SUCCEEDED})
            return STATUS_RUNNING
        return STATUS_COMPLETED
    if any(shot.get("outcome") == "review_rejected" for shot in shots):
        payload["pauseReason"] = "有镜头未通过画面审阅，可查看原因、采用已有版本或重新生成"
        if _delivery_only(payload):
            payload["pauseReason"] += "。" + LIMITED_RETRY_NOTICE
        return STATUS_PARTIAL
    if reason := _manual_pause_reason(shots):
        payload["pauseReason"] = reason
        return STATUS_PARTIAL
    label = "参考图" if payload.get("phase") == PHASE_REFERENCES else "镜头"
    unfinished = [str(index) for index, shot in enumerate(shots, 1) if shot.get("outcome") != "succeeded"]
    limited = [str(index) for index, shot in enumerate(shots, 1)
               if shot.get("limitedRetry") and shot.get("outcome") != "succeeded"]
    if _delivery_only(payload) or limited:
        payload["pauseReason"] = f"{label} {'、'.join(limited or unfinished)} 未完成。" + LIMITED_RETRY_NOTICE
        return STATUS_PARTIAL
    exhausted = [
        str(index) for index, shot in enumerate(shots, 1)
        if shot.get("outcome") == "failed" and _round_retries(shot) >= MAX_AUTO_RETRIES
    ]
    payload["pauseReason"] = (
        f"{label} {'、'.join(exhausted)} 已用完 {MAX_AUTO_RETRIES} 次自动重试；"
        f"未成功的{label} {'、'.join(unfinished)} 可以点「继续生成」手动重试"
        if exhausted else
        f"{label} {'、'.join(unfinished)} 没有生成成功，可以点「继续生成」重新生成这些{label}"
    )
    return STATUS_PARTIAL


async def _prepare_video_phase(payload: Dict[str, Any], user: UserRecord) -> None:
    """Register completed images and release their dependent shots for separate approval."""
    for shot in _phase_shots(payload):
        run = _owned_run(shot["runId"], user)
        title = shot["title"]
        if run is None:
            raise HTTPException(status_code=409, detail=f"找不到「{title}」的生图任务")
        try:
            await disk_operation(register_generated_image, run, shot["generatedReferenceId"], title)
        except HTTPException as exc:
            raise HTTPException(status_code=exc.status_code, detail=f"「{title}」转为参考图失败：{exc.detail}") from exc
    for shot in payload["shots"][payload["referenceCount"]:]:
        request = shot["request"]
        request["imageNames"] = _reference_names(request["imageIds"])
    payload["phase"] = PHASE_VIDEO
    payload["pauseReason"] = None
    payload["totalCredits"] = sum(shot["credits"] for shot in _phase_shots(payload))


def _read_dispatch_context(store, action_id: str, connection=None):
    """Read the plan after taking its lock. No transaction spans an await."""
    with store.connection() if connection is None else nullcontext(connection) as connection:
        action = store.get_studio_action(action_id, connection=connection)
        if not action or action["kind"] != KIND_PLAN or action["status"] not in {STATUS_RUNNING, STATUS_PARTIAL}:
            return None
        user = UserRecord(**store.get_user(user_id=action["userId"], connection=connection))
        disabled = _plan_disables_review(action["payload"], action.get("conversationId"), connection=connection)
        return action, user, disabled


@asynccontextmanager
async def _sweep_reader(store, count: int):
    """Reuse one read-only autocommit connection on its own thread for this sweep."""
    if count < 2:
        yield None
        return
    connections = ExitStack()
    connection = None

    def read_current(action_id):
        nonlocal connection
        try:
            if connection is None:
                connection = connections.enter_context(store.connection())
                connection.execute("PRAGMA query_only = ON")
            return _read_dispatch_context(store, action_id, connection)
        except sqlite3.Error:
            # A broken connection must not prevent later plans from advancing.
            connection = None
            connections.close()
            raise

    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="studio-scan") as worker:
        async def read(action_id):
            return await run_blocking("studio_dispatch_read", read_current, action_id, _executor=worker)

        try:
            yield read
        finally:
            await finish_before_cancel(asyncio.get_running_loop().run_in_executor(worker, connections.close))


async def dispatch_plan(action_id: str, *, per_shot: bool = False, _reader=None) -> None:
    """Submit waiting shots while the user has room, note finished runs, settle the status."""
    async with plan_lock(action_id):
        store = get_state_store()
        if action_id in _stopping_plans:
            return
        try:
            if _reader is None:
                context = await run_blocking("studio_dispatch_read", _read_dispatch_context, store, action_id)
            else:
                context = await _reader(action_id)
        except RecordNotFoundError:
            store.update_studio_action(action_id, status=STATUS_FAILED, expected_statuses=[STATUS_RUNNING])
            return
        except sqlite3.Error as exc:
            # A failed lookup says nothing about the owner or their approval.
            logger.warning("Studio plan %s lookup deferred (%s)", action_id, type(exc).__name__)
            return
        if context is None or action_id in _stopping_plans:
            return
        action, user, disabled = context
        payload = action["payload"]
        shots = _phase_shots(payload)
        previous_payload = copy.deepcopy(payload)
        if disabled:
            payload["reviewDisabled"] = True
            payload["review"] = {"enabled": False, "retakes": 0, "reason": "uncensored"}
        if per_shot:
            payload["perShotRetries"] = True
        recovered = _recover_retired_daily_quota(payload)
        _discard_prepared_retries(action, only_exhausted=autopilot_enabled(payload))
        _withdraw_obsolete_retries(action, user)
        _note_finished_runs(payload, user)
        _schedule_quality_reviews(action_id, payload, user)
        recovered = _recover_increased_retry_limit(payload) or recovered
        if (action["status"] == STATUS_PARTIAL and not recovered
                and any(item.get("outcome") != "succeeded" for item in _phase_shots(previous_payload))
                and all(shot.get("outcome") == "succeeded" for shot in shots)):
            # A late completion may pass through an intermediate review state.
            # Already successful batches paused on import must stay paused.
            payload["pauseReason"] = None
            recovered = True
        if action["status"] == STATUS_PARTIAL and not recovered:
            # Pausing submissions must not freeze the results of tasks that
            # were already accepted. Keep real progress visible in queries.
            if reason := _manual_pause_reason(shots):
                payload["pauseReason"] = reason
            elif payload.get("pauseReason") == REFUND_PENDING:
                payload["pauseReason"] = "原任务已退款，重新生成需要再次扣费"
            if payload != previous_payload:
                store.update_studio_action(action_id, payload=payload)
            return
        if recovered:
            for shot in shots:
                if shot.get("autoRetryStopped") or shot.get("outcome") != "failed" or not shot.get("runId"):
                    continue
                if not any(event.get("runId") == shot["runId"] for event in payload.get("events", [])):
                    payload.setdefault("events", []).append({
                        "id": secrets.token_hex(6), "type": EVENT_SHOT_FAILED,
                        "shot": shot["index"], "runId": shot["runId"],
                        "attempt": int(shot.get("attempt") or 0), "error": shot.get("error"),
                    })
            store.update_studio_action(action_id, status=STATUS_RUNNING, payload=payload)
        pause_reason: Optional[str] = None
        immediate = payload.get("perShotRetries")
        if immediate and can_follow_up(action_id, payload):
            for shot in shots:
                if shot.get("outcome") == "review_rejected" and (
                    not payload.get("managedQuality") or _automatic_approval_allowed(action)
                ):
                    _stage_quality_retake(payload, shot)
            for event in payload.get("events", []):
                if event_needs_retry(payload, event):
                    _stage_original_retry(payload["shots"][int(event["shot"])])
            payload["events"] = director_events(payload)
        hold_retries = not immediate and (
            action_id in director_busy or any(
                event_needs_retry(payload, event) for event in payload.get("events", [])
            )
        )
        if not hold_retries:
            for shot in shots:
                shot.pop("retryStaged", None)
        if immediate and payload != previous_payload:
            # Record any newly prepared attempt before charging it, exactly as for a staged retry.
            store.update_studio_action(action_id, payload=payload)
        for shot in shots:
            if (not immediate and action_id in director_busy) or action_id in _stopping_plans:
                break
            if shot["status"] != "waiting" or shot.get("approvalRequired"):
                continue
            if shot.get("retryStaged") and not shot.get("chatRetry"):
                continue
            try:
                _restore_approved_prompt(shot)
                if shot.get("qualityRetryPending") and payload.get("managedQuality") and (
                    not can_follow_up(action_id, payload) or not _automatic_approval_allowed(action)
                    or shot.get("autoRetryStopped")
                ):
                    _discard_prepared_retries(action, shot_index=shot["index"])
                    pause_reason = "托管已暂停，未提交质量重拍"
                    break
                if shot.get("tuningPending"):
                    meta = store.get_studio_conversation_metadata(action["conversationId"])
                    if not meta or meta["userId"] != user.id or meta.get("executionMode") != "auto":
                        raise HTTPException(409, "全托管已关闭，未提交微调后的任务")
                request = (_tuned_request(shot, shot["tuningPending"]) if shot.get("tuningPending")
                           else AgentCreatePayload(**shot["request"]))
                _check_approved_request(shot, request, tuning=shot.get("tuningPending"))
                prior_id = _retry_source(shot)
                automatic_retry = _has_prepared_retry(shot)
                quality_retry = shot.get("qualityRetryPending")
                run = await video_service.create_run(
                    request,
                    user,
                    idempotency_key=_idempotency_key(action_id, shot),
                    max_credit_cost=shot.get("approvedCredits", shot["credits"]),
                    before_charge=partial(_check_retry_admission, action_id, shot["index"]) if automatic_retry else None,
                    before_transaction=partial(_check_retake_content, shot, user.id) if quality_retry else None,
                    on_commit=partial(_check_retry_commit, action_id, shot) if prior_id or automatic_retry else None,
                )
            except _OriginalRunChanged:
                _discard_prepared_retries(action, shot_index=shot["index"], include_manual=True)
                if quality_retry and shot.get("runId") == prior_id:
                    _forget_review(shot)
                load_agent_run_from_store(prior_id)
                continue
            except _RetryStopped:
                continue
            except HTTPException as exc:
                if _is_retry_later(exc):
                    # A full ordinary lane must not hold up later VIP/image
                    # shots. create_run owns the lane-aware admission checks.
                    continue
                if (shot.get("tuningPending") or shot.get("chatRetry")
                        or (shot.get("qualityRetryPending") and payload.get("managedQuality"))):
                    _discard_prepared_retries(action, shot_index=shot["index"])
                    pause_reason = str(exc.detail)
                    break
                shot["status"] = "failed"
                shot["error"] = str(exc.detail)
                pause_reason = str(exc.detail)
                break
            except Exception:
                logger.exception("Studio plan %s failed to submit shot %s", action_id, shot["index"])
                shot["status"] = "failed"
                shot["error"] = "提交失败，请稍后在方案卡片上点「继续生成」重试"
                pause_reason = shot["error"]
                break
            shot["status"] = "submitted"
            shot["runId"] = run.id
            _finish_chat_retry(shot, accepted=True)
            shot.pop("retryStaged", None)
            shot.pop("manualRetryPending", None)
            if shot.get("tuningPending"):
                _accept_tuning(shot, {"idea": run.idea, "transitionPrompts": run.transitionPrompts})
            if shot.pop("autoRetryPending", False):
                shot["autoRetries"] = int(shot.get("autoRetries") or 0) + 1
            if shot.pop("qualityRetryPending", False):
                shot["qualityRetakes"] = int(shot.get("qualityRetakes") or 0) + 1
            # Save after every submission so a crash mid-loop never loses a run id.
            store.update_studio_action(action_id, payload=payload)

        _note_finished_runs(payload, user)
        _schedule_quality_reviews(action_id, payload, user)
        status = _settle_status(payload, pause_reason)
        auto_continue_video = False
        if (
            status == STATUS_RUNNING
            and payload.get("phase") == PHASE_REFERENCES
            and all(shot.get("outcome") == "succeeded" for shot in shots)
            and not payload.get("events")
            and action_id not in director_busy
        ):
            try:
                await _prepare_video_phase(payload, user)
            except HTTPException as exc:
                status = _settle_status(payload, str(exc.detail))
            except OSError:
                logger.exception("Studio plan %s could not save a generated reference", action_id)
                status = _settle_status(payload, "参考图文件保存失败，请稍后继续")
            else:
                if payload.get("autoExecute") and _automatic_approval_allowed(action):
                    try:
                        assert_task_submission_allowed(user)
                        # A user may already have adopted a completed trial for a
                        # shot that did not depend on the generated references.
                        to_submit = [shot for shot in _phase_shots(payload) if _needs_submission(shot)]
                        if _refresh_quote(payload, to_submit, user):
                            raise HTTPException(409, "视频生成所需积分已更新，请查看新价格后再确认")
                        for shot in to_submit:
                            shot.update(status="waiting", error=None)
                            shot.pop("approvalRequired", None)
                        remaining = sum(shot["credits"] for shot in to_submit)
                        balance = video_service.get_balance(user)
                        if balance < remaining:
                            raise HTTPException(
                                status_code=402,
                                detail=f"积分不足，视频阶段还需要 {remaining} 积分，当前余额 {balance} 积分",
                            )
                        payload["perShotRetries"] = True
                        payload["pauseReason"] = None
                        status = STATUS_RUNNING
                        auto_continue_video = True
                    except HTTPException as exc:
                        status = _settle_status(payload, str(exc.detail))
                else:
                    status = STATUS_PENDING
        # Idle polling is not a plan revision. It must not invalidate a user's
        # open editor or rewrite a large payload while waiting for delivery.
        if recovered or status != action["status"] or payload != previous_payload:
            store.update_studio_action(action_id, status=status, payload=payload, expected_statuses=[STATUS_RUNNING])
    if auto_continue_video:
        await dispatch_plan(action_id, per_shot=True)


async def dispatch_running_plans() -> None:
    store = get_state_store()
    ids = await run_blocking("studio_dispatch_index", store.list_dispatch_plan_ids)
    async with _sweep_reader(store, len(ids)) as read:
        for action_id in ids:
            if plan_is_busy(action_id):
                continue
            try:
                await dispatch_plan(action_id, _reader=read)
            except Exception:
                logger.exception("Studio plan %s dispatch failed", action_id)


async def plan_dispatch_worker() -> None:
    """Keep running plans moving: submit the next shots as earlier ones finish."""
    notifications = event_bus.subscribe("studio-plan-terminal")
    deferred: set[str] = set()

    async def settle(action_id: str) -> None:
        if plan_is_busy(action_id):
            # Re-read all shots together when the lock becomes available.
            # Keep only one hint per busy plan, even during a burst of finishes.
            deferred.add(action_id)
            return
        deferred.discard(action_id)
        try:
            await dispatch_plan(action_id, per_shot=True)
        except Exception:
            logger.exception("Studio plan %s failed after run settlement", action_id)

    next_sweep = time.monotonic() + DISPATCH_INTERVAL_SECONDS
    try:
        while True:
            remaining = max(0, next_sweep - time.monotonic())
            if not remaining:
                for action_id in tuple(deferred):
                    await settle(action_id)
                try:
                    await dispatch_running_plans()
                except Exception:
                    # Listing plans can fail before the per-action handler.
                    # Keep listening for settlements and retry at normal cadence.
                    logger.exception("Studio plan sweep failed")
                next_sweep = time.monotonic() + DISPATCH_INTERVAL_SECONDS
                continue
            try:
                event = await asyncio.wait_for(notifications.get(), remaining)
            except asyncio.TimeoutError:
                continue
            else:
                await settle(event["actionId"])
    finally:
        event_bus.unsubscribe("studio-plan-terminal", notifications)


# ------------------------------------------------------------------
# Follow-up: retries by the assistant, the user's auto-follow switch
# ------------------------------------------------------------------

def _shot_state(shot: Dict[str, Any]) -> str:
    if shot.get("reviewPending"):
        return "reviewing"
    if shot.get("outcome"):
        return shot["outcome"]
    if shot.get("runId"):
        return "generating"
    return "submit_failed" if shot["status"] == "failed" else "waiting"


def _stage_original_retry(shot: Dict[str, Any]) -> None:
    _start_new_attempt(shot, reason="按原提示词重试")
    # Count an automatic retry only after create_run accepts it.
    shot["autoRetryPending"] = True
    shot["retryStaged"] = True


def _stage_event_retries(payload: Dict[str, Any], event_ids: Optional[set[str]] = None) -> int:
    if not autopilot_enabled(payload) or (not payload.get("perShotRetries") and batch_has_pending_results(payload)):
        return 0
    count = 0
    for event in payload.get("events", []):
        if (event_ids is None or event["id"] in event_ids) and event_needs_retry(payload, event):
            _stage_original_retry(payload["shots"][int(event["shot"])])
            count += 1
    return count


async def prepare_original_retries(action_id: str) -> bool:
    """Keep an approved batch moving when its conversation can't be followed up."""
    async with plan_lock(action_id):
        store = get_state_store()
        action = store.get_studio_action(action_id)
        if not action or action["status"] != STATUS_RUNNING or action_id in director_busy:
            return False
        payload = action["payload"]
        if not can_follow_up(action_id, payload) or not _stage_event_retries(payload):
            return False
        return store.update_studio_action(action_id, payload=payload, expected_statuses=[STATUS_RUNNING])


async def retry_shot(
    user: UserRecord,
    conversation_id: str,
    action_id: str,
    shot_number: int,
    *, director_turn: Optional[DirectorTurn] = None, max_credits: Optional[int] = None,
    single_attempt: bool = False,
    **_legacy_overrides: Any,
) -> Dict[str, Any]:
    """Resubmit from the approved shot. Older tool arguments cannot override it."""
    store = get_state_store()
    action = store.get_studio_action(action_id)
    if not action or action["userId"] != user.id or action["kind"] != KIND_PLAN:
        return {"error": "找不到这个方案"}
    if conversation_id and action["conversationId"] != conversation_id:
        return {"error": "这个方案不属于当前对话"}
    async with plan_lock(action_id):
        action = store.get_studio_action(action_id)
        if action["status"] not in {STATUS_RUNNING, STATUS_PARTIAL}:
            return {"error": "这个方案当前不在生成中，不能重试"}
        payload = action["payload"]
        if not can_follow_up(action_id, payload):
            return {"error": "自动重试已停止；请告诉用户可以在方案卡片上点「继续生成」"}
        shots = _phase_shots(payload)
        if not 1 <= int(shot_number) <= len(shots):
            return {"error": f"镜头序号应在 1 到 {len(shots)} 之间"}
        shot = shots[int(shot_number) - 1]
        if shot.get("refundPending"):
            return {"error": REFUND_PENDING}
        if shot.get("autoRetryStopped") or (action_id, shot["index"]) in _stopping_shots:
            return {"error": "该镜头的自动重提交已取消，可以手动继续生成"}
        state = _shot_state(shot)
        if state != "failed":
            return {"error": {
                "succeeded": "这个镜头已经生成成功，不需要重试",
                "cancelled": "这个镜头的任务已被取消或删除，不能自动重试",
            }.get(state, "这个镜头正在生成或等待提交，不需要重试")}
        if not payload.get("perShotRetries") and batch_has_pending_results(payload):
            return {"error": "本轮还有镜头等待提交或生成中，请等全部镜头返回结果后统一重试失败镜头"}
        if _round_retries(shot) >= MAX_AUTO_RETRIES:
            if payload.get("autoExecute"):
                return {"error": "本轮已达原样重试上限，下一轮由全托管调度器跟进，请勿重复提交。"}
            return {"error": (
                f"这个镜头已经自动重试了 {MAX_AUTO_RETRIES} 次，不能再自动重试。"
                "请告诉用户失败原因，用户可以在方案卡片上点「继续生成」手动重试"
            )}
        if not shot.get("manualSettlement") and failure_kind(shot.get("error")) in INPUT_CHANGE_KINDS:
            return {"error": INPUT_CHANGE_NOTICE}
        if shot.get("manualSettlement") or not failure_allows_auto_retry(shot.get("error")):
            return {"error": "原任务提交状态未确认，请先查询原任务"}
        if max_credits is not None and max(shot["credits"], shot.get("approvedCredits", 0)) > max_credits:
            return {"error": "原镜头所需积分超出本次授权，请核对价格后再确认。"}
        _stage_original_retry(shot)
        payload["pauseReason"] = None
        with store.transaction() as connection:
            if director_turn:
                video_service.current_submission_user(store, user, connection)
                director_turn.check_target(action_id, action["updatedAt"])
                store.bind_director_submission(
                    connection, user.id, conversation_id, director_turn, action_id=action_id, retry_shot=shot["index"] + 1,
                )
                # The worker may resume this attempt after a restart. Recheck
                # the original user's authority again inside generation_commit.
                shot["chatRetry"] = {
                    "requestId": director_turn.request_id, "createdAt": director_turn.conversation_created_at,
                    "session": _retry_session(user), "singleAttempt": single_attempt,
                }
                # This turn consumed that failure. Leaving its notice pending
                # would let a later background reply reauthorize a revoked retry.
                payload["events"] = [event for event in payload.get("events", [])
                                     if event.get("shot") != shot["index"]]
            if not store.update_studio_action(action_id, status=STATUS_RUNNING, payload=payload,
                                              expected_updated_at=action["updatedAt"], connection=connection):
                raise DirectorConflict("方案已变化，请刷新后重新确认。")
        result = {
            "ok": True,
            "shot": int(shot_number),
            "attempt": shot["attempt"] + 1,
            "credits": shot["credits"],
            "autoRetriesLeft": _auto_retries_left(shot),
            "submitted": False,
            "message": "已按原提示词准备重试，等待任务提交",
        }
    if action_id not in director_busy:
        await dispatch_plan(action_id)
        current = store.get_studio_action(action_id)
        current_shot = current["payload"]["shots"][shot["index"]]
        result["submitted"] = bool(current_shot.get("runId")) and current_shot["attempt"] + 1 == result["attempt"]
        if not result["submitted"] and current["status"] == STATUS_PARTIAL:
            return {"error": current["payload"].get("pauseReason") or "提交未成功", "submitted": False,
                    "autoRetriesLeft": max(0, MAX_AUTO_RETRIES - _round_retries(current_shot))}
        if result["submitted"]:
            result["message"] = "已按原提示词重新提交，生成结果出来后系统会再通知你"
        elif not can_follow_up(action_id, current["payload"]) or current_shot.get("autoRetryStopped"):
            return {"error": "自动重试已停止", "submitted": False}
    if single_attempt:
        result["message"] += "。该镜头仅获准本次重试，之后需要手动确认。"
    return result


FOLLOWABLE_STATUSES = {STATUS_PENDING, STATUS_RUNNING, STATUS_PARTIAL}


def plan_run_auto_retry(run: AgentRun, action: Optional[Dict[str, Any]]) -> Optional[AgentRunAutoRetry]:
    key = PLAN_RUN_KEY.fullmatch(run.idempotencyKey or "")
    if not key or not action or action["id"] != key[1] or action["userId"] != run.userId or action["kind"] != KIND_PLAN:
        return None
    payload = action["payload"]
    index = int(key[2])
    if not 0 <= index < len(payload["shots"]):
        return None
    shot = payload["shots"][index]
    history = shot.get("history") or []
    prepared = _has_prepared_retry(shot) and bool(history and history[-1].get("runId") == run.id)
    if shot.get("runId") != run.id and not prepared:
        return None
    stopped = bool(shot.get("autoRetryStopped"))
    awaiting_tuning = shot in tuning_targets(action, payload.get("events") or []).values()
    failed_and_retryable = (run.status == "failed" and run.stage not in MANUAL_SETTLEMENTS
                            and (_auto_retries_left(shot) > 0 or awaiting_tuning)
                            and not retry_blocking_failure(run.error, *(scene.error for scene in run.scenes)))
    enabled = (
        not stopped and action["status"] in {STATUS_RUNNING, STATUS_PARTIAL} and autopilot_enabled(payload)
        and (prepared or run.status in ACTIVE_RUN_STATUSES or failed_and_retryable)
    )
    return AgentRunAutoRetry(enabled=enabled, stopped=stopped, attempts=int(shot.get("autoRetries") or 0))


async def stop_plan_shot_retry(action_id: str, shot_index: int, user: UserRecord) -> None:
    # Ownership is checked before registering the in-memory admission guard.
    if get_owned_action(action_id, user)["kind"] != KIND_PLAN:
        raise HTTPException(status_code=404, detail="生成方案不存在")
    target = (action_id, shot_index)
    _stopping_shots[target] += 1
    try:
        async with plan_lock(action_id):
            action = get_owned_action(action_id, user)
            payload = action["payload"]
            shot = _find_shot(payload, shot_index)
            if shot.get("autoRetryStopped") or action["status"] not in FOLLOWABLE_STATUSES:
                return
            shot["autoRetryStopped"] = True
            payload["events"] = [event for event in payload.get("events", [])
                                 if event["type"] != EVENT_SHOT_FAILED or event.get("shot") != shot_index]
            _discard_prepared_retries(action, shot_index=shot_index)
            status = action["status"]
            if status == STATUS_RUNNING:
                _note_finished_runs(payload, user)
                status = _settle_status(payload, None)
            get_state_store().update_studio_action(action_id, status=status, payload=payload)
    finally:
        _stopping_shots[target] -= 1
        if not _stopping_shots[target]:
            del _stopping_shots[target]


class _UnreadableStopPlan(Exception):
    """One invalid plan must not roll back valid stops in the same conversation."""


def _stop_plan(store, action_id: str, user: Optional[UserRecord], *, connection=None) -> Optional[int]:
    """Caller holds the plan lock. Defer live settlement to the event loop."""
    try:
        action = store.get_studio_action(action_id, connection=connection)
        if (not action or action["kind"] != KIND_PLAN or action["status"] not in FOLLOWABLE_STATUSES
                or (user is not None and action["userId"] != user.id)):
            return 0
        payload = action["payload"]
        prepared = any(_has_prepared_retry(shot) for shot in _phase_shots(payload))
        active = autopilot_enabled(payload) or payload.get("events") or prepared
    except (AttributeError, IndexError, KeyError, TypeError, ValueError) as exc:
        raise _UnreadableStopPlan(action_id) from exc
    if not active:
        # A stop supersedes an enable still in transit. Keep the existing limit
        # and don't count a previously disabled plan as newly stopped.
        if user is not None:
            store.update_studio_action(action_id, expected_updated_at=action["updatedAt"], connection=connection)
        return 0
    status = action["status"]
    if connection is not None and (prepared or status == STATUS_RUNNING):
        return None
    payload["autopilot"] = {"enabled": False}
    payload["events"] = []
    payload.pop("directorFailures", None)
    payload.pop("directorRetryAt", None)
    if prepared:
        _discard_prepared_retries(action)
    if user is not None and status == STATUS_RUNNING:
        _note_finished_runs(payload, user)
        status = _settle_status(payload, None)
    return int(store.update_studio_action(
        action_id, status=status, payload=payload, expected_statuses=[action["status"]], connection=connection,
    ))


def _stop_idle_batch(store, ids: Sequence[str], user: UserRecord):
    changed, deferred = 0, []
    with store.transaction() as connection:
        for action_id in ids:
            try:
                result = _stop_plan(store, action_id, user, connection=connection)
            except _UnreadableStopPlan:
                # The individual path reports unreadable plans after processing
                # the rest, without rolling back valid stops in this batch.
                result = None
            if result is None:
                deferred.append(action_id)
            else:
                changed += result
    return changed, deferred


async def _disable_autopilot(action_ids: Sequence[str], user: Optional[UserRecord] = None) -> int:
    """Persist the stop and withdraw any retries that have not been accepted."""
    _stopping_plans.update(action_ids)
    try:
        store = get_state_store()
        changed = unreadable = 0
        pending = []
        if user is not None and len(action_ids) > 1:
            # Only take free locks as a group. Never hold a transaction while
            # waiting on an editor, a running shot or an admission callback.
            for start in range(0, len(action_ids), 128):
                async with AsyncExitStack() as locks:
                    batch = []
                    for action_id in action_ids[start:start + 128]:
                        if plan_is_busy(action_id):
                            pending.append(action_id)
                            continue
                        await locks.enter_async_context(plan_lock(action_id))
                        batch.append(action_id)
                    if batch:
                        stopped, deferred = await run_blocking("studio_stop_batch", _stop_idle_batch, store, batch, user)
                        changed += stopped
                        pending.extend(deferred)
        else:
            pending.extend(action_ids)
        for action_id in pending:
            async with plan_lock(action_id):
                try:
                    changed += _stop_plan(store, action_id, user) or 0
                except _UnreadableStopPlan:
                    logger.warning("Could not read studio plan %s while stopping retries", action_id)
                    unreadable += 1
        if unreadable:
            raise HTTPException(409, f"已停止 {changed} 个方案的自动重试，另有 {unreadable} 个方案无法读取，请联系管理员核对")
        return changed
    finally:
        for action_id in action_ids:
            _stopping_plans[action_id] -= 1
            if not _stopping_plans[action_id]:
                del _stopping_plans[action_id]


async def stop_conversation_retries(conversation_id: str, user: UserRecord) -> int:
    ids = get_state_store().list_dispatch_plan_ids(user_id=user.id, conversation_id=conversation_id)
    return await finish_before_cancel(_disable_autopilot(ids, user))


async def dismiss_conversation_proposals(conversation_id: str, user: UserRecord) -> int:
    """Close the proposals still waiting for approval in a conversation being deleted.

    Their cards only live in that conversation, so nobody could approve them
    afterwards, and a waiting plan would keep its reference uploads pinned.
    """
    store = get_state_store()
    dismissed = 0
    for action in store.list_studio_actions(
        user_id=user.id, conversation_id=conversation_id, statuses=[STATUS_PENDING], limit=None,
    ):
        async with plan_lock(action["id"]):
            dismissed += store.update_studio_action(
                action["id"], status=STATUS_DISMISSED, expected_statuses=[STATUS_PENDING],
            )
    return dismissed


def conversation_has_running_plan(conversation_id: str, user: UserRecord) -> bool:
    return bool(get_state_store().list_studio_actions(
        user_id=user.id, kind=KIND_PLAN, conversation_id=conversation_id, statuses=[STATUS_RUNNING], limit=1,
    ))


async def set_autopilot(
    action_id: str, user: UserRecord, enabled: bool, *, expected_updated_at: Optional[float] = None,
    director_turn: Optional[DirectorTurn] = None,
) -> Dict[str, Any]:
    """The user's switch for automatic follow-up on a plan."""
    action = get_owned_action(action_id, user)
    if action["kind"] != KIND_PLAN:
        raise HTTPException(status_code=400, detail="只有制作方案可以设置自动跟进")
    if not enabled:
        await finish_before_cancel(_disable_autopilot([action_id], user))
        return action_view(get_owned_action(action_id, user), user)
    async with plan_lock(action_id):
        action = _editable_plan(action_id, user)
        _check_plan_revision(action, expected_updated_at)
        if action_id in _stopping_plans:
            raise HTTPException(409, "正在停止自动重试，请稍后刷新方案再操作")
        if action["status"] not in FOLLOWABLE_STATUSES:
            raise HTTPException(status_code=409, detail=_closed_message(action["status"]))
        payload = action["payload"]
        payload["autopilot"] = {"enabled": True}
        store = get_state_store()
        with store.transaction() as connection:
            video_service.current_submission_user(store, user, connection)
            if director_turn:
                director_turn.check_target(action_id, action["updatedAt"])
                store.bind_director_submission(connection, user.id, action["conversationId"], director_turn,
                                               action_id=action_id)
            if not store.update_studio_action(action_id, payload=payload, connection=connection,
                                              expected_updated_at=action["updatedAt"]):
                raise HTTPException(409, "方案已更新，请重新确认自动跟进设置。")
    if action["status"] == STATUS_RUNNING:
        await dispatch_plan(action_id)
    return action_view(get_owned_action(action_id, user), user)


def plans_waiting_for_director() -> List[Dict[str, Any]]:
    pending = []
    for action in get_state_store().list_studio_actions(
        kind=KIND_PLAN, statuses=[STATUS_RUNNING, STATUS_PARTIAL], limit=None, with_events=True,
    ):
        try:
            if director_events(action["payload"]):
                pending.append(action)
        except (AttributeError, IndexError, KeyError, TypeError, ValueError) as exc:
            logger.warning("Skipping invalid events for plan %s (%s)", action["id"], type(exc).__name__)
    return pending


def stage_limit_tunings(
    action: Dict[str, Any], events: Sequence[Dict[str, Any]], user: UserRecord, choices: Dict[str, str],
) -> str:
    """Stage the next round for each exhausted item. No model-generated prose
    enters the generation request, even if a tool call or its response is malformed."""
    targets = tuning_targets(action, events)
    if not targets:
        return "这批任务已停止自动重提，未新增扣费。"
    payload = action["payload"]
    label = "参考图" if payload.get("phase") == PHASE_REFERENCES else "镜头"
    balance = video_service.get_balance(user)
    lines = []
    staged = False
    for number, shot in targets.items():
        run = _owned_run(shot["runId"], user)
        if (not run or run.status != "failed" or run.stage in MANUAL_SETTLEMENTS
                or (run.creditCost and run.creditChargedAt and not run.creditRefundedAt)):
            lines.append(f"{label} {number} 的结果或退款尚未确认，未重提。")
            continue
        try:
            assert_task_submission_allowed(user)
            key, request = _choose_tuning(shot, choices.get(str(number)))
            _check_approved_request(shot, request, tuning=key)
            check_image_mentions(request)
            price = price_shot(request, user)
            if price > shot.get("approvedCredits", shot["credits"]):
                raise HTTPException(409, "报价高于原方案，请确认新价格")
            if price > balance:
                raise HTTPException(402, f"积分不足，需要 {price} 积分")
        except HTTPException as exc:
            lines.append(f"{label} {number} 未重提，{exc.detail}。")
            continue
        balance -= price
        next_round = int(shot.get("tuningRounds") or 0) + 2
        description = f"仅补充「{TUNING_NOTES[key]}」" if key != "original" else "该任务不适合追加技术说明，沿用原文"
        _start_new_attempt(shot, reason=f"全托管第 {next_round} 轮，" + ("微调提示词后重提" if key != "original" else "沿用原文"))
        shot["tuningPending"] = key
        staged = True
        lines.append(f"{label} {number} {description}，已安排第 {next_round} 轮生成，本次预计 {price} 积分。")
    if staged:
        action["status"] = STATUS_RUNNING
        payload["pauseReason"] = None
        lines.append("原提示词、人物描述、参考素材和剧情均保留。实际受理后扣费，结果会在原方案更新。")
    return "\n".join(lines)


def acknowledge_events(action: Dict[str, Any], handled: set[str]) -> None:
    """Consume only the events that were included in the saved turn."""
    payload = action["payload"]
    events = payload.get("events") or []
    if any(event["id"] in handled and event["type"] == EVENT_ALL_SUCCEEDED for event in events):
        payload["delivered"] = True
    if action["status"] == STATUS_RUNNING and not payload.get("perShotRetries"):
        _stage_event_retries(payload, handled)
    payload["events"] = [event for event in events if event["id"] not in handled]
    payload.pop("directorFailures", None)
    payload.pop("directorRetryAt", None)


async def drop_events(action_id: str, *, stop_following: bool = False) -> None:
    """Give up on the queued events, e.g. when the assistant is switched off."""
    if stop_following:
        await _disable_autopilot([action_id])
        return
    async with plan_lock(action_id):
        store = get_state_store()
        action = store.get_studio_action(action_id)
        # The index may predate another browser enabling follow-up. The
        # current plan under its lock owns the events, not the old snapshot.
        if not action or notifications_enabled(action["payload"]):
            return
        payload = action["payload"]
        payload["events"] = []
        payload.pop("directorFailures", None)
        payload.pop("directorRetryAt", None)
        store.update_studio_action(action_id, payload=payload)


async def record_director_failure(action_id: str) -> int:
    """Count a failed follow-up attempt and back off before the next one."""
    async with plan_lock(action_id):
        store = get_state_store()
        action = store.get_studio_action(action_id)
        if not action:
            return 0
        payload = action["payload"]
        if not can_notify(action_id, payload):
            return 0
        if action["status"] == STATUS_RUNNING:
            _stage_event_retries(payload)
        failures = int(payload.get("directorFailures") or 0) + 1
        payload["directorFailures"] = failures
        payload["directorRetryAt"] = time.time() + min(30 * failures, 300)
        store.update_studio_action(action_id, payload=payload)
        return failures


def readable_error(error: Optional[str]) -> str:
    return public_generation_error(error)


def classify_failure(error: Optional[str]) -> Tuple[str, str]:
    message = error or ""
    kind = failure_kind(message)
    cause = public_generation_error(message)
    if kind in {
        "input_text_block", "pre_moderation", "post_moderation", "moderation",
        "ark_input_moderation", "ark_output_moderation", "ark_copyright", "ark_input_copyright",
        "zexi_input_moderation",
        "minimax_moderation", "minimax_output_moderation", "minimax_identity",
    }:
        cause = "内容安全审核未通过"
    if kind in INPUT_CHANGE_KINDS:
        return cause, INPUT_CHANGE_NOTICE
    if not failure_allows_auto_retry(message):
        return cause, "先确认上游是否已受理原任务"
    return cause, "用用户已确认的原提示词和参数重试"


def _progress_line(shots: List[Dict[str, Any]], label: str = "镜头") -> str:
    counts: Dict[str, int] = {}
    for shot in shots:
        state = _shot_state(shot)
        counts[state] = counts.get(state, 0) + 1
    labels = (
        ("succeeded", "成功"),
        ("generating", "生成中"),
        ("waiting", "等待提交"),
        ("failed", "失败"),
        ("submit_failed", "提交失败"),
        ("cancelled", "已取消"),
    )
    parts = [f"{label} {counts[state]} 个" for state, label in labels if counts.get(state)]
    return f"当前进度（共 {len(shots)} 个{label}）：" + "，".join(parts) + "。"


def _selected_run_id(shot: Dict[str, Any]) -> Optional[str]:
    return shot.get("preferredRunId") or shot.get("runId")


def _forget_review(shot: Dict[str, Any]) -> None:
    for field in ("qualityRunId", "quality", "qualityRevision", "qualityDigest"):
        shot.pop(field, None)


def _matches_reviewed_content(record: Dict[str, Any], run_id: str, user_id: str) -> bool:
    try:
        run = AgentRun(**get_state_store().get_agent_run(run_id))
    except RecordNotFoundError:
        return False
    return bool(run.userId == user_id and record.get("qualityDigest")
                and record["qualityDigest"] == _review_digest(run))


def check_delivery_content(payload: Dict[str, Any], user: UserRecord) -> bool:
    """Revalidate a prepared delivery in the save worker, before locking SQLite."""
    for shot in _phase_shots(payload):
        if (shot.get("qualityDigest") and not shot.get("preferredRunId")
                and not _matches_reviewed_content(shot, shot["qualityRunId"], user.id)):
            _forget_review(shot)
            payload["delivered"] = False
    return bool(payload.get("delivered"))


def delivery_available(payload: Dict[str, Any], user: UserRecord, connection) -> bool:
    """Recheck result records under the same lock as delivery acknowledgement."""
    store = get_state_store()
    versions = {}
    for shot in _phase_shots(payload):
        try:
            run = store.get_agent_run(_selected_run_id(shot), connection=connection)
        except RecordNotFoundError:
            return False
        current = AgentRun(**run)
        versions[shot["index"]] = current
        if current.userId != user.id or current.status != "completed" or _video_unavailable(current):
            return False
        if (not shot.get("preferredRunId") and shot.get("qualityRunId") == current.id
                and not _review_current(shot, current)):
            return False
    videos = _directed_videos(payload)
    if any(not s.get("preferredRunId") and ((s.get("quality") or {}).get("status") != "passed"
           or s.get("qualityRunId") != _selected_run_id(s)) for s in videos):
        return False
    if len(videos) > 1:
        film = payload.get("filmReview") or {}
        return film.get("status") == "passed" and film.get("stamp") == _review_stamp(
            payload, videos, [versions[s["index"]] for s in videos])
    return True


def describe_events(action: Dict[str, Any], events: List[Dict[str, Any]]) -> str:
    """The message that wakes the assistant: a readable part, then details for the model."""
    payload = action["payload"]
    shots = _phase_shots(payload)
    reference_phase = payload.get("phase") == PHASE_REFERENCES
    label = "参考图" if reference_phase else "镜头"
    title = payload.get("title") or "制作方案"
    summary_lines = [f"{NOTICE_MARKER}方案「{title}」有新的生成结果："]
    details = [f"方案 id：{action['id']}"]
    for event in events:
        if event["type"] == EVENT_ALL_SUCCEEDED:
            summary_lines.append(f"- 全部 {len(shots)} 个镜头都已生成成功。")
            if payload.get("managedQuality"):
                reviewed = sum((s.get("quality") or {}).get("status") == "passed" for s in shots)
                retakes = sum(s.get("qualityRetakes", 0) for s in shots)
                cut = "，整片联审通过" if (payload.get("filmReview") or {}).get("status") == "passed" else ""
                summary_lines.append(f"- 画面验收通过 {reviewed} 镜，质量重拍 {retakes} 次{cut}。")
                details.append("只汇报可核对的画面验收结果。人工采用的版本按人工选择说明，不推断声音或未检查的内容。")
            details.append(
                "请按以下播放顺序交付用户选定的版本，列出镜头标题和内容要点。"
                "用户可以在方案卡片上打开结果或连播。不要声称已合并为单个文件，不要输出内部任务编号。"
            )
            details.extend(
                f"镜头 {number}「{shot['title']}」选定任务 {_selected_run_id(shot)}"
                for number, shot in enumerate(shots, 1)
            )
            continue
        position = next((index for index, item in enumerate(shots, 1) if item["index"] == event.get("shot")), None)
        if position is None:
            continue
        number = position
        shot = shots[position - 1]
        cause, advice = classify_failure(event.get("error"))
        error = public_generation_error(event.get("error"))
        summary_lines.append(f"- {label} {number}「{shot['title']}」第 {int(event.get('attempt') or 0) + 1} 次生成失败：{error}")
        if shot.get("runId") != event.get("runId") or _shot_state(shot) != "failed":
            details.append(f"{label} {number}：已经重新提交或已有新结果，不需要处理。")
            continue
        left = _auto_retries_left(shot)
        request = shot["request"]
        settings = "、".join(
            str(item)
            for item in (
                TASK_TYPE_LABELS.get(request.get("taskType"), request.get("taskType")),
                request.get("jimengModel"),
                f"{request.get('duration')} 秒" if request.get("duration") else "",
                request.get("resolution"),
                request.get("ratio"),
            )
            if item
        )
        if retry_limit_event(payload, event):
            current_round = int(shot.get("tuningRounds") or 0) + 1
            summary_lines.append(f"  {label} {number} 第 {current_round} 轮已用完 {MAX_AUTO_RETRIES} 次自动重试。")
            advice = "说明已到上限、失败原因和可行的下一步"
        retry_note = f"还可以自动重试 {left} 次" if left > 0 else "已用完自动重试次数，不能再调用 retry_shot"
        details.append(
            f"{label} {number}：原因类型「{cause}」。处理建议：{advice}。{retry_note}。"
            f"当前设置：{settings}。当前提示词：{request.get('idea', '')}"
        )
    summary_lines.append(_progress_line(shots, label))
    if any(retry_limit_event(payload, event) for event in events):
        details.append("已达上限的任务不会自动原样重试。主动汇报具体原因、已成功和仍在处理的项目，"
                       "给出可执行的下一步，不得声称已重新提交或另建方案。")
    elif any(event_needs_retry(payload, event) for event in events):
        details.append(
            f"失败{label}按用户确认时的原提示词和参数重试。"
            f"每个任务最多自动重试 {MAX_AUTO_RETRIES} 次。可用 retry_shot 准备原样重试，"
            "你未调用时系统也会安排。禁止因审核或其他失败改写提示词，后台跟进期间禁止另建方案。"
            "只报告已确认的进度。"
        )
    if reference_phase:
        if payload.get("autoExecute"):
            details.append("成功出图后，系统会自动把图片挂到方案中的对应分镜，并在积分充足时自动继续提交视频生成。")
        else:
            details.append("成功出图后，系统会自动把图片挂到方案中的对应分镜，视频需由用户在原卡片上另外确认。")
    if any(event["type"] == EVENT_SHOT_FAILED for event in events):
        details.append("面向用户准确转述上方中文失败原因，不得改写成笼统的生成失败或服务不可用，不得猜测原因。新错误暂未有可靠中文释义时保留官方原因标识；不输出日志编号、内部路径或命令。")
    return "\n".join(summary_lines) + "\n" + NOTICE_DETAILS_MARKER + "\n" + "\n".join(details)


HISTORY_PLAN_STATUSES = [STATUS_RUNNING, STATUS_PARTIAL, STATUS_COMPLETED, STATUS_FAILED]


def history_index(user: UserRecord) -> List[Dict[str, Any]]:
    """Approved plans with their conversation, so the workspace history can group their runs.

    Runs point at their plan through the idempotency key
    (``studio-plan:{actionId}:{index}[:r{attempt}]``); this adds the titles
    and the conversation each plan belongs to.
    """
    store = get_state_store()
    titles = {
        conversation["id"]: conversation["title"]
        for conversation in store.list_studio_conversations(user_id=user.id, limit=5000)
    }
    plans = []
    for action in store.list_studio_actions(
        user_id=user.id, kind=KIND_PLAN, limit=5000
    ):
        payload = action["payload"]
        if action["status"] not in HISTORY_PLAN_STATUSES and not any(
            shot.get("runId") for shot in payload.get("shots", [])
        ):
            continue
        conversation_id = action["conversationId"]
        plans.append({
            "actionId": action["id"],
            "conversationId": conversation_id,
            # None once the conversation is deleted; the plan title is used instead.
            "conversationTitle": titles.get(conversation_id),
            "title": payload.get("title", ""),
            "status": action["status"],
            "createdAt": action["createdAt"],
            "shots": [
                {"index": shot["index"], "title": shot["title"]}
                for shot in payload.get("shots", [])
            ],
        })
    return plans


def conversation_plans(user: UserRecord, conversation_id: str) -> List[Dict[str, Any]]:
    """Compact state of the plans in one conversation (for the assistant)."""
    actions = get_state_store().list_studio_actions(
        user_id=user.id, kind=KIND_PLAN, conversation_id=conversation_id
    )
    plans = []
    for action in actions[-10:]:
        payload = copy.deepcopy(action["payload"])
        _note_finished_runs(payload, user)
        plans.append({
            "actionId": action["id"],
            "title": payload.get("title", ""),
            "status": action["status"],
            **({"phase": payload["phase"]} if payload.get("phase") else {}),
            "autoFollow": autopilot_enabled(payload),
            "totalCredits": payload.get("totalCredits", 0),
            "pauseReason": payload.get("pauseReason"),
            "shots": [
                {
                    "shot": number,
                    "title": shot["title"],
                    "state": _shot_state(shot),
                    "attempt": int(shot.get("attempt") or 0) + 1,
                    "autoRetriesLeft": _auto_retries_left(shot),
                    "retryPrepared": bool(shot.get("autoRetryPending") or shot.get("tuningPending")),
                    "refundPending": bool(shot.get("refundPending")),
                    "runId": None if shot.get("reselectTake") else _selected_run_id(shot),
                    "error": readable_error(shot["error"]) if shot.get("error") else None,
                }
                for number, shot in enumerate(_phase_shots(payload), 1)
            ],
        })
    return plans


# ------------------------------------------------------------------
# Public view (tool results and the sidebar card)
# ------------------------------------------------------------------

def _run_brief(run: Optional[AgentRun]) -> Optional[Dict[str, Any]]:
    if run is None:
        return None
    return {
        "id": run.id,
        "status": run.status,
        "progress": generation_timing.display_progress(run),
        "mediaType": run.mediaType,
        "hasResult": bool(run.finalVideoUrl),
        "error": viewer_error(run.error),
    }


def _take_url(run: AgentRun, *, sign: bool = False) -> Optional[str]:
    """Use the same result for selection, playback and delivery. Never fetch remote URLs here."""
    if run.status != "completed":
        return None
    # Older records may only contain scene media. A declared final result
    # must never silently fall back to a different, older clip.
    candidates = [run.finalVideoUrl]
    if not run.finalVideoUrl:
        for scene in run.scenes:
            candidates.extend([scene.videoUrl, *scene.mediaUrls])
    for url in dict.fromkeys(filter(None, candidates)):
        try:
            parsed = urlsplit(url)
            if parsed.scheme in {"http", "https"} and parsed.hostname:
                return url
            if parsed.scheme or parsed.netloc:
                continue
            prefix = next((p for p in ("/api/outputs/", "/outputs/") if parsed.path.startswith(p)), None)
            if not prefix:
                continue
            relative = normalize_output_relative_path(parsed.path[len(prefix):])
            if not relative.startswith(f"{run.id}/") or ":" in relative:
                continue
            root = app_config.OUTPUTS_DIR.resolve()
            path = (root / relative).resolve()
            if (not path.is_relative_to(root / run.id)
                    or path.suffix.lower() not in agent_service.media_extensions(run.mediaType)):
                continue
            if not path.is_file() or not path.stat().st_size:
                continue
        except (ValueError, OSError, RuntimeError):
            continue
        return sign_output_url(url) if sign else url
    return None


def _review_revision(run: AgentRun) -> Optional[str]:
    """Bind a verdict to the file inspected without storing a path or signed URL in plan history."""
    url = _take_url(run)
    if not url or run.mediaType != "video":
        return None
    try:
        if urlsplit(url).scheme:
            identity = url
        else:
            path = agent_service.output_url_to_local_path(url)
            if not path:
                return None
            identity = repr(video_file_identity(path))
    except (OSError, RuntimeError, ValueError):
        return None
    return hashlib.sha256(identity.encode()).hexdigest()


async def _read_review_digest(run: AgentRun) -> Optional[str]:
    if (url := _take_url(run)) and urlsplit(url).scheme:
        return _review_revision(run)
    return await run_blocking("director_review_fingerprint", _review_digest, run)


def _review_digest(run: AgentRun) -> Optional[str]:
    """Full content read only on worker threads at review, paid admission and delivery."""
    url = _take_url(run)
    if not url or run.mediaType != "video":
        return None
    try:
        if urlsplit(url).scheme:
            return _review_revision(run)
        path = agent_service.output_url_to_local_path(url)
        return fingerprint_video(path)[0] if path else None
    except (OSError, RuntimeError, ValueError):
        return None


def _review_current(shot: Dict[str, Any], run: AgentRun) -> bool:
    if (shot.get("quality") or {}).get("status") == "rejected" and not shot.get("qualityDigest"):
        return False
    if revision := shot.get("qualityRevision"):
        return revision == _review_revision(run)
    # Legacy verdicts must not trigger a paid retake without a matching revision.
    return (shot.get("quality") or {}).get("status") != "rejected"


def _video_unavailable(run: AgentRun) -> bool:
    return run.status == "completed" and run.mediaType == "video" and not _take_url(run)


def _take_view(run: AgentRun, kind: str) -> Dict[str, Any]:
    url = _take_url(run, sign=True)
    missing = run.status == "completed" and run.mediaType == "video" and not url
    return {
        "id": run.id, "kind": kind, "status": "failed" if missing else run.status,
        "url": url,
        "error": "视频文件不可用" if missing else viewer_error(run.error),
    }


def _takes_view(shot: Dict[str, Any], user: UserRecord) -> List[Dict[str, Any]]:
    entries = [(item["kind"], item["runId"]) for item in shot.get("takes", [])]
    entries.extend(("video", item.get("runId")) for item in shot.get("history", []) if item.get("outcome") in {"succeeded", "review_rejected"})
    entries.append(("video", shot.get("runId")))
    found = []
    for kind, run_id in dict.fromkeys(entries):
        run = _owned_run(run_id, user) if run_id else None
        if run and (kind == "frame" or run.mediaType == "video"):
            found.append(_take_view(run, kind))
    return found


def _shot_view(
    shot: Dict[str, Any], user: UserRecord, *, pending: Optional[Dict[str, str]] = None, include_takes: bool = False,
) -> Dict[str, Any]:
    pending = pending or {}
    request = shot["request"]
    task_type = request.get("taskType") or ""
    references = []
    for kind, ids_key, names_key in (
        ("image", "imageIds", "imageNames"),
        ("video", "videoIds", "videoNames"),
        ("audio", "audioIds", "audioNames"),
    ):
        names = request.get(names_key) or []
        roles = (request.get("imageRoles") or []) if kind == "image" else []
        for position, reference_id in enumerate(request.get(ids_key) or []):
            references.append(
                {
                    "id": reference_id,
                    "mediaType": kind,
                    "name": pending.get(reference_id) or (names[position] if position < len(names) else reference_id),
                    "role": roles[position] if position < len(roles) else None,
                    "pending": reference_id in pending,
                }
            )
    media = task_media_kind(task_type) if task_type in TASK_TYPE_LABELS else "video"
    return {
        "index": shot["index"],
        "title": shot["title"],
        "taskType": task_type,
        "taskLabel": TASK_TYPE_LABELS.get(task_type, task_type),
        "mediaType": media,
        "prompt": request.get("idea", ""),
        "composition": shot.get("composition", ""),
        "cut": shot.get("cut", ""),
        "model": request.get("jimengModel", ""),
        "resolution": request.get("resolution", ""),
        "duration": _request_duration(request) if media == "video" else None,
        "ratio": request.get("ratio", ""),
        "generateNum": request.get("generateNum", 1),
        **{key: shot[key] for key in ("generatedReferenceId", "preferredFrameImageModel") if key in shot},
        "references": references,
        # Everything the workspace needs to open this shot as an editable draft.
        "draft": request,
        "credits": shot["credits"],
        "quality": shot.get("quality"),
        "acceptance": shot.get("acceptance", ""),
        "qualityRetakes": int(shot.get("qualityRetakes") or 0),
        "approvalRequired": bool(shot.get("approvalRequired")),
        "preferredRunId": _selected_run_id(shot) if _shot_state(shot) == "succeeded" else None,
        **({"reselectTake": True} if shot.get("reselectTake") else {}),
        "takes": _takes_view(shot, user) if include_takes else [],
        "status": shot["status"],
        "state": _shot_state(shot),
        "refundPending": bool(shot.get("refundPending")),
        **({"manualSettlement": shot["manualSettlement"]} if shot.get("manualSettlement") else {}),
        "error": viewer_error(shot.get("error")),
        "run": _run_brief(_owned_run(shot["runId"], user)) if shot.get("runId") and not shot.get("reselectTake") else None,
        "attempt": int(shot.get("attempt") or 0) + 1,
        "autoRetriesLeft": _auto_retries_left(shot),
        "retryRound": int(shot.get("tuningRounds") or 0) + 1,
        "tuningNote": TUNING_NOTES.get(shot.get("tuningPending") or shot.get("limitTuning")),
        "retryPrepared": bool(shot.get("autoRetryPending") or shot.get("tuningPending")),
        "retryReason": shot.get("retryReason"),
        "needsSubmission": _needs_submission(shot),
        "history": [
            {
                "attempt": item.get("attempt"),
                "prompt": item.get("prompt", ""),
                "outcome": item.get("outcome"),
                "quality": item.get("quality"),
                "runId": item.get("runId"),
                "error": readable_error(item.get("error")) if item.get("error") else None,
                "reason": item.get("reason"),
            }
            for item in shot.get("history") or []
        ],
    }


def action_view(action: Dict[str, Any], user: UserRecord, *, include_takes: bool = True) -> Dict[str, Any]:
    view: Dict[str, Any] = {
        "actionId": action["id"],
        "kind": action["kind"],
        "status": action["status"],
        "createdAt": action["createdAt"],
        "updatedAt": action["updatedAt"],
    }
    payload = action["payload"]
    if action["kind"] == KIND_PLAN:
        payload = copy.deepcopy(payload)
        review_disabled = _plan_disables_review(payload, action.get("conversationId"))
        if review_disabled:
            payload["reviewDisabled"] = True
            payload["review"] = {"enabled": False, "retakes": 0, "reason": "uncensored"}
        _note_finished_runs(payload, user)
        shots = _phase_shots(payload)
        view.update(
            title=payload.get("title", ""),
            summary=payload.get("summary", ""),
            totalCredits=payload.get("totalCredits", 0),
            pauseReason=payload.get("pauseReason"),
            replacedBy=payload.get("replacedBy"),
            autoFollow=autopilot_enabled(payload),
            **({"retryNotice": LIMITED_RETRY_NOTICE} if _delivery_only(payload) else {}),
            autoExecute=bool(payload.get("autoExecute")),
            managedQuality=payload.get("managedQuality"),
            directorBook={k: v for k, v in (payload.get("directorBook") or {}).items() if k != "brief"},
            filmReview=payload.get("filmReview"),
            maxAutoRetries=MAX_AUTO_RETRIES,
            directorBusy=action["id"] in director_busy,
            awaitingRetryFollowup=autopilot_enabled(payload) and any(
                retry_limit_event(payload, event) for event in payload.get("events", [])
            ),
            delivered=bool(payload.get("delivered")),
            awaitingDelivery=action["status"] == STATUS_RUNNING and any(
                event.get("type") == EVENT_ALL_SUCCEEDED for event in payload.get("events", [])
            ),
            siteDailyQuotaEnabled=False,
            reviewDisabled=review_disabled,
            reviewRetries=0 if review_disabled else payload.get("review", {}).get("retakes"),
            shots=[_shot_view(shot, user, include_takes=include_takes) for shot in shots],
        )
        if phase := payload.get("phase"):
            count = payload["referenceCount"]
            view.update(phase=phase, referenceCount=count, videoShotCount=len(payload["shots"]) - count)
            if phase == PHASE_VIDEO:
                view["referenceShots"] = [_shot_view(shot, user) for shot in payload["shots"][:count]]
            else:
                pending = {shot["generatedReferenceId"]: shot["title"] for shot in shots}
                view["videoShots"] = [_shot_view(shot, user, pending=pending, include_takes=include_takes) for shot in _video_shots(payload)]
                view["videoCredits"] = sum(shot["credits"] for shot in _video_shots(payload))
                view["projectCredits"] = view["videoCredits"] + sum(shot["credits"] for shot in shots)
        view["videoDuration"] = round(sum(
            _request_duration(shot["request"]) for shot in _video_shots(payload)
            if task_media_kind(shot["request"].get("taskType", "")) == "video"
        ), 6)
        view["remainingCredits"] = sum(
            shot["credits"] for shot in shots if _needs_submission(shot)
        )
        if action["status"] in {STATUS_PENDING, STATUS_PARTIAL}:
            view["creditBalance"] = video_service.get_balance(user)
    else:
        runs = []
        for item in payload.get("runs", []):
            run = _owned_run(item["runId"], user) if item.get("result") != "deleted" else None
            runs.append(
                {
                    "runId": item["runId"],
                    "result": item.get("result"),
                    "error": item.get("error"),
                    "idea": (run.idea or "")[:80] if run else item.get("idea", ""),
                    "taskLabel": TASK_TYPE_LABELS.get(run.taskType, "生成任务") if run else item.get("taskLabel", ""),
                    "status": run.status if run else None,
                }
            )
        view["runs"] = runs
    return view
