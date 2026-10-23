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
"""

import asyncio
import logging
import secrets
from typing import Any, Dict, List, Optional, Sequence

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field, ValidationError

try:
    from . import agent_service, app_config, video_service
    from .agent_service import load_agent_run_from_store
    from .app_config import get_state_store
    from .billing_service import calculate_generation_credit_cost
    from .dreamina_capabilities import (
        DEFAULT_MODELS,
        TASK_TYPE_LABELS,
        task_media_kind,
        task_ratios,
    )
    from .runtime_state import agent_runs, uploaded_references
    from .schemas import AgentCreatePayload, AgentRun, UserRecord
    from .settings_service import assert_task_submission_allowed
except ImportError:  # pragma: no cover - flat layout fallback (uvicorn main:app)
    import agent_service
    import app_config
    import video_service
    from agent_service import load_agent_run_from_store
    from app_config import get_state_store
    from billing_service import calculate_generation_credit_cost
    from dreamina_capabilities import (
        DEFAULT_MODELS,
        TASK_TYPE_LABELS,
        task_media_kind,
        task_ratios,
    )
    from runtime_state import agent_runs, uploaded_references
    from schemas import AgentCreatePayload, AgentRun, UserRecord
    from settings_service import assert_task_submission_allowed

logger = logging.getLogger("dreamina_backend")

KIND_PLAN = "generation_plan"
KIND_CANCEL = "cancel_runs"
KIND_DELETE = "delete_runs"

STATUS_PENDING = "pending"
STATUS_RUNNING = "running"
# A plan stopped by something the user has to fix (balance, daily limit,
# submissions closed). Approving it again continues with the waiting shots.
STATUS_PARTIAL = "partial"
STATUS_COMPLETED = "completed"
STATUS_FAILED = "failed"
STATUS_DISMISSED = "dismissed"
STATUS_SUPERSEDED = "superseded"

MAX_PLAN_SHOTS = 10
MAX_RUNS_PER_ACTION = 20
ACTIVE_RUN_STATUSES = set(video_service.ACTIVE_RUN_STATUSES)
FINAL_RUN_STATUSES = {"completed", "failed", "cancelled"}
DISPATCH_INTERVAL_SECONDS = 10.0

_dispatch_locks: Dict[str, asyncio.Lock] = {}


class PlanShotInput(BaseModel):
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
    model: str = Field(default="", max_length=80, description="模型；留空用默认模型")
    resolution: str = Field(default="", max_length=16)
    duration: Optional[int] = Field(default=None, ge=1, le=30, description="视频时长（秒）")
    ratio: str = Field(default="", max_length=8, description="画幅，例如 16:9")
    generate_num: int = Field(default=1, ge=1, le=10, description="图片张数")
    image_ids: List[str] = Field(default_factory=list, max_length=30, description="参考图片 id")
    image_roles: List[str] = Field(
        default_factory=list,
        max_length=30,
        description="全能参考里每张图片的名称（与 image_ids 一一对应，提示词里用 @名称 引用）",
    )
    video_ids: List[str] = Field(default_factory=list, max_length=10)
    audio_ids: List[str] = Field(default_factory=list, max_length=10)
    transition_prompts: List[str] = Field(default_factory=list, max_length=19, description="智能多帧每段转场描述")
    transition_durations: List[float] = Field(default_factory=list, max_length=19, description="智能多帧每段转场秒数")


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


def build_shot_payload(shot: PlanShotInput) -> AgentCreatePayload:
    """Translate the assistant's shot into the workspace's run payload."""
    if shot.task_type not in TASK_TYPE_LABELS:
        raise HTTPException(status_code=400, detail=f"不支持的任务类型：{shot.task_type}")
    image_ids = [item.strip() for item in shot.image_ids if item.strip()]
    roles = [item.strip() for item in shot.image_roles]
    if shot.task_type == "multimodal2video" and image_ids:
        if len(roles) != len(image_ids) or any(not role for role in roles):
            # The model forgot the names: fall back to 图1, 图2 ... like a fresh workspace draft.
            roles = [f"图{index + 1}" for index in range(len(image_ids))]
    else:
        roles = []
    media = task_media_kind(shot.task_type)
    try:
        return AgentCreatePayload(
            taskType=shot.task_type,
            idea=shot.prompt,
            duration=shot.duration or 5,
            ratio=_default_ratio(shot.task_type, shot.ratio.strip()),
            jimengModel=shot.model.strip() or DEFAULT_MODELS.get(shot.task_type, ""),
            resolution=shot.resolution.strip() or ("720p" if media == "video" else ""),
            generateNum=shot.generate_num,
            imageIds=image_ids,
            imageNames=_reference_names(image_ids),
            imageRoles=roles,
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


def price_shot(payload: AgentCreatePayload, user: UserRecord) -> int:
    """Run the same checks create_run does before charging, and return the price."""
    video_service.assert_owned_references(payload.imageIds, "image", user.id)
    video_service.assert_owned_references(payload.videoIds, "video", user.id)
    video_service.assert_owned_references(payload.audioIds, "audio", user.id)
    request = video_service.build_generation_request(payload)
    if payload.imageRoles:
        normalized = [role.casefold() for role in payload.imageRoles]
        if len(set(normalized)) != len(normalized):
            raise HTTPException(status_code=400, detail="参考图名称不可重复")
    agent_service.assert_account_pool_supports_task_type(request.task_type)
    return calculate_generation_credit_cost(request)


# ------------------------------------------------------------------
# Creating actions (called by the assistant's tools)
# ------------------------------------------------------------------

def propose_plan(
    user: UserRecord,
    conversation_id: str,
    title: str,
    summary: str,
    shots: List[PlanShotInput],
) -> Dict[str, Any]:
    """Validate and price a plan; store it as pending. Errors come back per shot."""
    if not shots:
        return {"error": "方案里至少需要一个镜头"}
    if len(shots) > MAX_PLAN_SHOTS:
        return {"error": f"一个方案最多 {MAX_PLAN_SHOTS} 个镜头，请拆成多个方案"}

    stored_shots: List[Dict[str, Any]] = []
    shot_errors: List[Dict[str, Any]] = []
    for index, shot in enumerate(shots):
        phrase = cross_shot_reference(shot.prompt)
        if phrase:
            shot_errors.append({
                "shot": index + 1,
                "error": (
                    f"提示词里有「{phrase}」，引用了其他镜头。每个镜头单独生成、看不到其他镜头，"
                    "请把人物外观、服装、场景、光线等完整写进这个镜头的提示词，不要依赖其他镜头"
                ),
            })
            continue
        try:
            payload = build_shot_payload(shot)
            credits = price_shot(payload, user)
        except HTTPException as exc:
            shot_errors.append({"shot": index + 1, "error": str(exc.detail)})
            continue
        stored_shots.append(
            {
                "index": index,
                "title": shot.title.strip() or f"镜头 {index + 1}",
                "request": jsonable_encoder(payload),
                "credits": credits,
                "status": "waiting",
                "runId": None,
                "error": None,
            }
        )
    if shot_errors:
        return {"error": "部分镜头参数无效，请修改后重新提交方案", "shotErrors": shot_errors}

    store = get_state_store()
    action_id = _new_action_id()
    # A new plan in the same conversation replaces any plan still waiting for approval.
    for previous in store.list_studio_actions(user_id=user.id, kind=KIND_PLAN, statuses=[STATUS_PENDING]):
        if previous["conversationId"] == conversation_id:
            payload = {**previous["payload"], "replacedBy": action_id}
            store.update_studio_action(
                previous["id"],
                status=STATUS_SUPERSEDED,
                payload=payload,
                expected_statuses=[STATUS_PENDING],
            )
    action = store.create_studio_action(
        action_id=action_id,
        user_id=user.id,
        conversation_id=conversation_id,
        kind=KIND_PLAN,
        status=STATUS_PENDING,
        payload={
            "title": title.strip()[:60] or "视频制作方案",
            "summary": summary.strip()[:2000],
            "shots": stored_shots,
            "totalCredits": sum(shot["credits"] for shot in stored_shots),
        },
    )
    return action_view(action, user)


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


async def approve(action_id: str, user: UserRecord) -> Dict[str, Any]:
    action = get_owned_action(action_id, user)
    store = get_state_store()
    if action["kind"] == KIND_PLAN:
        if action["status"] not in {STATUS_PENDING, STATUS_PARTIAL}:
            raise HTTPException(status_code=409, detail=_closed_message(action["status"]))
        assert_task_submission_allowed(user)
        payload = action["payload"]
        remaining = sum(
            shot["credits"] for shot in payload["shots"] if not shot.get("runId")
        )
        balance = video_service.get_balance(user)
        if balance < remaining:
            raise HTTPException(
                status_code=402,
                detail=f"积分不足，这个方案还需要 {remaining} 积分，当前余额 {balance} 积分",
            )
        # Continuing a paused plan retries the shots that failed before they got a run.
        for shot in payload["shots"]:
            if not shot.get("runId") and shot["status"] == "failed":
                shot.update(status="waiting", error=None)
        if not store.update_studio_action(
            action_id,
            status=STATUS_RUNNING,
            payload={**payload, "pauseReason": None},
            expected_statuses=[action["status"]],
        ):
            raise HTTPException(status_code=409, detail="这个方案的状态刚刚变化了，请刷新后再试")
        await dispatch_plan(action_id)
    elif action["kind"] in {KIND_CANCEL, KIND_DELETE}:
        if action["status"] != STATUS_PENDING:
            raise HTTPException(status_code=409, detail=_closed_message(action["status"]))
        if not store.update_studio_action(action_id, status=STATUS_RUNNING, expected_statuses=[STATUS_PENDING]):
            raise HTTPException(status_code=409, detail="这个操作的状态刚刚变化了，请刷新后再试")
        _execute_run_change(action, user)
    else:  # pragma: no cover - unknown kinds are never created
        raise HTTPException(status_code=400, detail="未知操作")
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


def _active_run_count(user_id: str) -> int:
    return get_state_store().count_agent_runs(
        user_id=user_id,
        statuses=video_service.ACTIVE_RUN_STATUSES,
        creation_mode="single",
    )


def _is_retry_later(exc: HTTPException) -> bool:
    """Errors that clear up by themselves: the active-run limit and a full queue."""
    if exc.status_code == 503 and "队列" in str(exc.detail):
        return True
    return exc.status_code == 429 and "同时处理中" in str(exc.detail)


async def dispatch_plan(action_id: str) -> None:
    """Submit waiting shots while the user has room, then settle the plan status."""
    lock = _dispatch_locks.setdefault(action_id, asyncio.Lock())
    async with lock:
        store = get_state_store()
        action = store.get_studio_action(action_id)
        if not action or action["kind"] != KIND_PLAN or action["status"] != STATUS_RUNNING:
            return
        try:
            user = UserRecord(**store.get_user(user_id=action["userId"]))
        except Exception:
            store.update_studio_action(action_id, status=STATUS_FAILED, expected_statuses=[STATUS_RUNNING])
            return
        payload = action["payload"]
        shots = payload["shots"]
        pause_reason: Optional[str] = None
        active = _active_run_count(user.id)
        for shot in shots:
            if shot["status"] != "waiting":
                continue
            if active >= app_config.MAX_ACTIVE_RUNS_PER_USER:
                break
            try:
                run = await video_service.create_run(
                    AgentCreatePayload(**shot["request"]),
                    user,
                    # Same key on every attempt, so a retry or restart never charges twice.
                    idempotency_key=f"studio-plan:{action_id}:{shot['index']}",
                )
            except HTTPException as exc:
                if _is_retry_later(exc):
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
            active += 1
            # Save after every submission so a crash mid-loop never loses a run id.
            store.update_studio_action(action_id, payload=payload)

        status = STATUS_RUNNING
        if pause_reason:
            status = STATUS_PARTIAL
            payload["pauseReason"] = pause_reason
        elif not any(shot["status"] == "waiting" for shot in shots):
            runs = [_owned_run(shot["runId"], user) for shot in shots if shot.get("runId")]
            if all(run is None or run.status in FINAL_RUN_STATUSES for run in runs):
                status = STATUS_COMPLETED
        store.update_studio_action(action_id, status=status, payload=payload)
    if status != STATUS_RUNNING:
        _dispatch_locks.pop(action_id, None)


async def dispatch_running_plans() -> None:
    for action in get_state_store().list_studio_actions(kind=KIND_PLAN, statuses=[STATUS_RUNNING]):
        try:
            await dispatch_plan(action["id"])
        except Exception:
            logger.exception("Studio plan %s dispatch failed", action["id"])


async def plan_dispatch_worker() -> None:
    """Keep running plans moving: submit the next shots as earlier ones finish."""
    while True:
        await asyncio.sleep(DISPATCH_INTERVAL_SECONDS)
        await dispatch_running_plans()


# ------------------------------------------------------------------
# Public view (tool results and the sidebar card)
# ------------------------------------------------------------------

def _run_brief(run: Optional[AgentRun]) -> Optional[Dict[str, Any]]:
    if run is None:
        return None
    return {
        "id": run.id,
        "status": run.status,
        "progress": run.progress,
        "mediaType": run.mediaType,
        "hasResult": bool(run.finalVideoUrl),
        "error": run.error,
    }


def _shot_view(shot: Dict[str, Any], user: UserRecord) -> Dict[str, Any]:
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
                    "name": names[position] if position < len(names) else reference_id,
                    "role": roles[position] if position < len(roles) else None,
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
        "model": request.get("jimengModel", ""),
        "resolution": request.get("resolution", ""),
        "duration": request.get("duration") if media == "video" else None,
        "ratio": request.get("ratio", ""),
        "generateNum": request.get("generateNum", 1),
        "references": references,
        # Everything the workspace needs to open this shot as an editable draft.
        "draft": request,
        "credits": shot["credits"],
        "status": shot["status"],
        "error": shot.get("error"),
        "run": _run_brief(_owned_run(shot["runId"], user)) if shot.get("runId") else None,
    }


def action_view(action: Dict[str, Any], user: UserRecord) -> Dict[str, Any]:
    view: Dict[str, Any] = {
        "actionId": action["id"],
        "kind": action["kind"],
        "status": action["status"],
        "createdAt": action["createdAt"],
        "updatedAt": action["updatedAt"],
    }
    payload = action["payload"]
    if action["kind"] == KIND_PLAN:
        view.update(
            title=payload.get("title", ""),
            summary=payload.get("summary", ""),
            totalCredits=payload.get("totalCredits", 0),
            pauseReason=payload.get("pauseReason"),
            replacedBy=payload.get("replacedBy"),
            shots=[_shot_view(shot, user) for shot in payload.get("shots", [])],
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
