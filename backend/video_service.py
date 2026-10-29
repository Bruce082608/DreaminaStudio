"""Generation run operations shared by the HTTP routes and the studio agent.

The routes in ``routes/agent_routes.py`` stay thin wrappers around these
functions, so the assistant's tools and the HTTP API go through the same
ownership checks, quotas, idempotency and credit charging.

Errors are raised as ``HTTPException`` so the HTTP behaviour is unchanged;
the assistant turns them into readable tool results.
"""

import logging
import secrets
import shutil
import time
from typing import Any, Dict, List, Optional

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder

try:
    from . import agent_service, app_config
    from .event_bus import user_topic
    from .agent_service import (
        agent_run_storage_payload,
        agent_run_with_queue_info,
        assert_generation_request_supported,
        build_reference_slots,
        format_time,
        load_agent_run_from_store,
        normalize_jimeng_model,
        publish_run_event,
        resolve_reference_mentions,
    )
    from .app_config import JIMENG_MODEL_ALIASES, get_state_store
    from .billing_service import calculate_generation_credit_cost, create_credit_transaction
    from .dreamina_capabilities import (
        CapabilityError,
        GenerationRequest,
        TASK_TYPE_LABELS,
        generation_allows_parallel,
        multiframe_total_duration,
        task_media_kind,
        validate_generation_request_params,
    )
    from .generation_scheduler import GenerationTask, QueueCapacityError
    from .runtime_state import (
        agent_run_idempotency,
        agent_runs,
        agent_submission_lock,
        event_bus,
        shots_db,
        uploaded_references,
    )
    from .schemas import AgentCreatePayload, AgentRun, AgentRunScene, Shot, UserRecord
    from .settings_service import assert_task_submission_allowed, default_generation_model
    from .state_store import IdempotencyConflictError, InsufficientBalanceError, RecordNotFoundError
except ImportError:  # pragma: no cover - flat layout fallback (uvicorn main:app)
    import agent_service
    import app_config
    from event_bus import user_topic
    from agent_service import (
        agent_run_storage_payload,
        agent_run_with_queue_info,
        assert_generation_request_supported,
        build_reference_slots,
        format_time,
        load_agent_run_from_store,
        normalize_jimeng_model,
        publish_run_event,
        resolve_reference_mentions,
    )
    from app_config import JIMENG_MODEL_ALIASES, get_state_store
    from billing_service import calculate_generation_credit_cost, create_credit_transaction
    from dreamina_capabilities import (
        CapabilityError,
        GenerationRequest,
        TASK_TYPE_LABELS,
        generation_allows_parallel,
        multiframe_total_duration,
        task_media_kind,
        validate_generation_request_params,
    )
    from generation_scheduler import GenerationTask, QueueCapacityError
    from runtime_state import (
        agent_run_idempotency,
        agent_runs,
        agent_submission_lock,
        event_bus,
        shots_db,
        uploaded_references,
    )
    from schemas import AgentCreatePayload, AgentRun, AgentRunScene, Shot, UserRecord
    from settings_service import assert_task_submission_allowed, default_generation_model
    from state_store import IdempotencyConflictError, InsufficientBalanceError, RecordNotFoundError

logger = logging.getLogger("dreamina_backend")

try:
    from .model_availability import assert_model_available
except ImportError:  # pragma: no cover
    from model_availability import assert_model_available

ACTIVE_RUN_STATUSES = ("queued", "generating", "reconciling")
REFERENCE_KIND_LABELS = {"image": "图片", "video": "视频", "audio": "音频"}


def serial_active_run_count(user_id: str) -> int:
    return sum(
        not generation_allows_parallel(
            run.get("taskType") or ("multimodal2video" if run.get("imageIds") else "text2video"),
            JIMENG_MODEL_ALIASES.get(run.get("jimengModel"), run.get("jimengModel", "")),
        )
        for run in get_state_store().list_agent_runs(user_id=user_id, statuses=ACTIVE_RUN_STATUSES)
        if run.get("creationMode") == "single"
    )


def assert_owned_references(reference_ids: List[str], expected_kind: str, user_id: str) -> None:
    kind_label = REFERENCE_KIND_LABELS[expected_kind]
    for reference_id in reference_ids:
        reference = uploaded_references.get(reference_id)
        if not reference or reference.userId != user_id:
            raise HTTPException(
                status_code=400,
                detail=f"存在无效或无权访问的参考{kind_label}",
            )
        if (reference.mediaType or "image") != expected_kind:
            raise HTTPException(
                status_code=400,
                detail=f"参考素材 {reference.name} 不是{kind_label}文件",
            )


def validate_generation_request(request: GenerationRequest) -> GenerationRequest:
    try:
        return validate_generation_request_params(request)
    except CapabilityError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def build_generation_request(payload: AgentCreatePayload) -> GenerationRequest:
    """Translate an API payload into a normalized official-CLI request."""
    task_type = payload.taskType or (
        "multimodal2video" if payload.imageIds else "text2video"
    )
    media_kind = task_media_kind(task_type)
    raw_model = (payload.jimengModel or "").strip()
    model = JIMENG_MODEL_ALIASES.get(raw_model, raw_model) if raw_model else default_generation_model(task_type)
    resolution = (payload.resolution or "").strip()
    if not resolution and media_kind == "video":
        # Legacy clients never sent a resolution; keep the historical 720p.
        resolution = "720p"
    return validate_generation_request(
        GenerationRequest(
            task_type=task_type,
            prompt=payload.idea.strip(),
            model=model,
            ratio=payload.ratio,
            resolution=resolution,
            duration=payload.duration,
            generate_num=payload.generateNum,
            width=payload.width,
            height=payload.height,
            image_count=len(payload.imageIds),
            video_count=len(payload.videoIds),
            audio_count=len(payload.audioIds),
            transition_prompts=tuple(payload.transitionPrompts),
            transition_durations=tuple(payload.transitionDurations),
        )
    )


def generation_charge_description(request: GenerationRequest) -> str:
    label = TASK_TYPE_LABELS[request.task_type]
    if request.task_type in {"text2image", "image2image"}:
        return f"{label}生成扣费：{request.generate_num} 张 / {request.model} / {request.resolution}"
    if request.task_type == "image_upscale":
        return f"{label}扣费：{request.resolution}"
    if request.task_type == "multiframe2video":
        total = multiframe_total_duration(request)
        return f"{label}生成扣费：{total:g} 秒 / {request.resolution}"
    return f"{label}生成扣费：{request.duration} 秒 / {request.model} / {request.resolution}"


def _restore_run_from_store(store: Any, run_payload: Dict[str, Any], scoped_key: Optional[str]) -> AgentRun:
    run = AgentRun(**run_payload)
    agent_runs[run.id] = run
    if scoped_key:
        agent_run_idempotency[scoped_key] = run.id
    for shot_payload in store.list_shots(run_id=run.id):
        shot = Shot(**shot_payload)
        shots_db[shot.id] = shot
    return run


async def create_run(
    payload: AgentCreatePayload,
    user: UserRecord,
    idempotency_key: Optional[str] = None,
) -> AgentRun:
    """Validate, charge and queue one generation run."""
    assert_owned_references(payload.imageIds, "image", user.id)
    assert_owned_references(payload.videoIds, "video", user.id)
    assert_owned_references(payload.audioIds, "audio", user.id)

    validated_request = build_generation_request(payload)
    task_type = validated_request.task_type
    media_kind = task_media_kind(task_type)
    agent_service.assert_account_pool_supports_task_type(task_type)

    if task_type == "multimodal2video" and payload.imageIds:
        if len(payload.imageRoles) != len(payload.imageIds):
            raise HTTPException(status_code=400, detail="每张参考图片都需要填写对应名称")
        if any(not role.strip() for role in payload.imageRoles):
            raise HTTPException(status_code=400, detail="每张参考图片都需要填写对应名称")
        normalized_reference_names = [role.strip().casefold() for role in payload.imageRoles]
        if len(set(normalized_reference_names)) != len(normalized_reference_names):
            raise HTTPException(status_code=400, detail="参考图名称不可重复")

    # Legacy clients (no explicit taskType) may run on npm-CLI-only accounts;
    # keep the legacy capability check for them.
    if not payload.taskType:
        assert_generation_request_supported(
            normalize_jimeng_model(validated_request.model),
            bool(payload.imageIds),
        )
    estimated_credit_cost = calculate_generation_credit_cost(validated_request)
    normalized_idempotency_key = (idempotency_key or "").strip()
    if len(normalized_idempotency_key) > 128:
        raise HTTPException(status_code=400, detail="Idempotency-Key cannot exceed 128 characters")
    scoped_idempotency_key = (
        f"{user.id}:{normalized_idempotency_key}" if normalized_idempotency_key else None
    )
    async with agent_submission_lock:
        store = get_state_store()
        if scoped_idempotency_key:
            existing_run_id = agent_run_idempotency.get(scoped_idempotency_key)
            existing_run = agent_runs.get(existing_run_id) if existing_run_id else None
            if existing_run:
                return agent_run_with_queue_info(existing_run)
            persisted_run = store.find_agent_run_by_idempotency(user.id, normalized_idempotency_key)
            if persisted_run:
                existing_run = _restore_run_from_store(store, persisted_run, scoped_idempotency_key)
                return agent_run_with_queue_info(existing_run)

        assert_task_submission_allowed(user)
        assert_model_available(task_type, validated_request.model)

        bypass_queue = generation_allows_parallel(task_type, validated_request.model)
        if (
            not bypass_queue
            and serial_active_run_count(user.id) >= app_config.MAX_ACTIVE_RUNS_PER_USER
        ):
            raise HTTPException(
                status_code=429,
                detail="同时处理中的普通模型任务已达上限，请等待现有普通任务完成；VIP 和图片仍可提交",
                headers={"Retry-After": "30"},
            )
        if task_type == "multiframe2video":
            display_duration = max(int(round(multiframe_total_duration(validated_request))), 1)
        elif media_kind == "image":
            display_duration = 0
        else:
            display_duration = int(validated_request.duration or 5)

        run_id = f"agent-{int(time.time() * 1000)}-{secrets.token_hex(4)}"
        run = AgentRun(
            id=run_id,
            userId=user.id,
            userEmail=user.email,
            status="queued",
            stage="queued",
            progress=2,
            creationMode="single",
            taskType=task_type,
            idea=payload.idea.strip(),
            duration=display_duration,
            style=payload.style,
            ratio=validated_request.ratio,
            jimengModel=validated_request.model,
            resolution=validated_request.resolution,
            generateNum=validated_request.generate_num,
            width=validated_request.width,
            height=validated_request.height,
            mediaType=media_kind,
            estimatedCreditCost=estimated_credit_cost,
            imageNames=payload.imageNames,
            imageRoles=payload.imageRoles,
            imageIds=payload.imageIds,
            videoNames=payload.videoNames,
            videoIds=payload.videoIds,
            audioNames=payload.audioNames,
            audioIds=payload.audioIds,
            transitionPrompts=list(validated_request.transition_prompts),
            transitionDurations=list(validated_request.transition_durations),
            idempotencyKey=normalized_idempotency_key or None,
            createdAt=time.time(),
            updatedAt=time.time(),
        )

        scene_prompt = payload.idea.strip()
        if task_type == "multimodal2video":
            reference_slots = build_reference_slots(
                payload.imageIds,
                payload.imageNames,
                payload.imageRoles,
            )
            scene_prompt = resolve_reference_mentions(scene_prompt, reference_slots)
        task_label = TASK_TYPE_LABELS[task_type]
        scene = AgentRunScene(
            id=f"{run.id}-scene-1",
            number="01",
            time=(
                f"{format_time(0)} - {format_time(display_duration)}"
                if media_kind == "video"
                else "—"
            ),
            title=task_label,
            prompt=scene_prompt,
            duration=display_duration,
            mediaType=media_kind,
        )
        run.scenes = [scene]
        run.estimatedCreditCost = estimated_credit_cost
        run.creditCost = estimated_credit_cost
        run.creditChargedAt = time.time()
        run.status = "queued"
        run.stage = "jimeng_queued"
        run.progress = 20
        shot = Shot(
            id=scene.id,
            prompt=scene.prompt,
            duration=max(display_duration, 1),
            engine="jimeng",
            status="waiting",
            progress=0,
            mediaType=media_kind,
            caption=f"{scene.title} / {validated_request.resolution}",
        )

        def commit_single_run() -> None:
            try:
                user_data = store.get_user(user_id=user.id)
            except RecordNotFoundError as exc:
                raise HTTPException(status_code=404, detail="生成任务所属用户不存在") from exc
            billing_user = UserRecord(**user_data)
            transaction = create_credit_transaction(
                billing_user,
                "debit",
                -estimated_credit_cost,
                billing_user.creditBalance - estimated_credit_cost,
                generation_charge_description(validated_request),
                run_id=run.id,
            )
            try:
                result = store.apply_credit_change(
                    user_id=user.id,
                    amount=-estimated_credit_cost,
                    transaction=jsonable_encoder(transaction),
                    run=agent_run_storage_payload(run),
                    shots=[{**jsonable_encoder(shot), "runId": run.id}],
                )
            except InsufficientBalanceError as exc:
                raise HTTPException(
                    status_code=402,
                    detail=(
                        f"积分不足，本次需要 {estimated_credit_cost} 积分，"
                        f"当前余额 {billing_user.creditBalance} 积分"
                    ),
                ) from exc
            persisted_run = result.get("run")
            if persisted_run and persisted_run["id"] != run.id:
                raise IdempotencyConflictError("单片任务幂等键已由其他任务使用")
            agent_runs[run.id] = run
            shots_db[shot.id] = shot
            if scoped_idempotency_key:
                agent_run_idempotency[scoped_idempotency_key] = run.id
            publish_run_event(agent_run_storage_payload(run))

        try:
            await agent_service.generation_scheduler.submit_many(
                [
                    GenerationTask(
                        run_id=run.id,
                        scene_id=scene.id,
                        owner_id=user.id,
                        requires_official=agent_service.task_requires_official_cli(task_type),
                        bypass_queue=bypass_queue,
                    )
                ],
                before_enqueue=commit_single_run,
            )
        except IdempotencyConflictError as exc:
            existing_payload = store.find_agent_run_by_idempotency(
                user.id,
                normalized_idempotency_key,
            ) if normalized_idempotency_key else None
            if not existing_payload:
                raise HTTPException(status_code=409, detail="重复的单片任务提交冲突") from exc
            existing_run = _restore_run_from_store(store, existing_payload, scoped_idempotency_key)
            return agent_run_with_queue_info(existing_run)
        except QueueCapacityError as exc:
            raise HTTPException(
                status_code=503,
                detail="生成队列已满，请稍后重试",
                headers={"Retry-After": "10"},
            ) from exc
        return agent_run_with_queue_info(run)


def list_runs(user: UserRecord, limit: int = 50) -> List[AgentRun]:
    bounded_limit = min(max(int(limit), 1), 500)
    persisted_runs = get_state_store().list_agent_runs(
        user_id=user.id,
        limit=bounded_limit,
        order_by_created=True,
    )
    results: List[AgentRun] = []
    for payload in persisted_runs:
        run = agent_runs.get(payload["id"]) or load_agent_run_from_store(payload["id"])
        if run:
            results.append(agent_run_with_queue_info(run))
    return results


def get_run(run_id: str, user: UserRecord) -> AgentRun:
    run = agent_runs.get(run_id) or load_agent_run_from_store(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Agent run not found")
    if user.role != "admin" and run.userId != user.id:
        raise HTTPException(status_code=403, detail="You cannot view this Agent run")
    return agent_run_with_queue_info(run)


def _load_run_for_change(run_id: str, user: UserRecord, own_only: bool, verb: str) -> AgentRun:
    run = agent_runs.get(run_id) or load_agent_run_from_store(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Agent run not found")
    if run.userId != user.id and (own_only or user.role != "admin"):
        raise HTTPException(status_code=403, detail=f"You cannot {verb} this Agent run")
    return run


def cancel_run(run_id: str, user: UserRecord, *, own_only: bool = False) -> AgentRun:
    """Cancel a queued run (credits are refunded by the scheduler's cancel path)."""
    run = _load_run_for_change(run_id, user, own_only, "cancel")
    if run.status == "cancelled":
        return agent_run_with_queue_info(run)
    if run.status != "queued":
        raise HTTPException(status_code=409, detail="任务已开始执行，无法取消排队")
    if not agent_service.cancel_queued_generation_run(run):
        raise HTTPException(status_code=409, detail="任务已开始执行，无法取消排队")
    return agent_run_with_queue_info(run)


def delete_run(run_id: str, user: UserRecord, *, own_only: bool = False) -> None:
    """Delete a finished generation record, its shots and output files.

    Active runs must be cancelled first so a live account lease or an
    in-flight upstream task is never orphaned by the deletion.
    """
    run = _load_run_for_change(run_id, user, own_only, "delete")
    if run.status in ACTIVE_RUN_STATUSES:
        raise HTTPException(status_code=409, detail="进行中的任务不能直接删除，请先取消生成")

    store = get_state_store()
    store.release_jimeng_account_leases_for_run(run_id)
    # Best effort: the record may only live in memory, in which case the
    # eviction and file cleanup below still apply.
    store.delete_agent_run(run_id)

    agent_runs.pop(run_id, None)
    for scene in run.scenes:
        shots_db.pop(scene.id, None)

    output_dir = app_config.OUTPUTS_DIR / run_id
    try:
        shutil.rmtree(output_dir, ignore_errors=True)
    except Exception:
        logger.warning("Failed to remove output directory for run %s", run_id, exc_info=True)

    # Deleting this record may orphan its reference inputs; reclaim them so
    # the user immediately regains upload quota. Best effort only.
    try:
        agent_service.cleanup_orphaned_references(user_id=run.userId)
    except Exception:
        logger.warning("Reference cleanup after run %s deletion failed", run_id, exc_info=True)

    event_bus.publish(
        user_topic(run.userId),
        {"type": "agent_run_deleted", "userId": run.userId, "runId": run_id},
    )


# ------------------------------------------------------------------
# Read-only helpers for the studio agent
# ------------------------------------------------------------------

def get_balance(user: UserRecord) -> int:
    return int(get_state_store().get_user(user_id=user.id).get("creditBalance", 0))


def list_references(user: UserRecord) -> List[Dict[str, str]]:
    return [
        {"id": reference.id, "name": reference.name, "mediaType": reference.mediaType or "image"}
        for reference in uploaded_references.values()
        if reference.userId == user.id
    ]


def get_submission_status(user: UserRecord) -> Dict[str, Any]:
    """Whether a new run would currently be accepted for this user."""
    try:
        assert_task_submission_allowed(user)
    except HTTPException as exc:
        return {"open": False, "reason": str(exc.detail)}
    return {"open": True}


def estimate_credit_cost(request: GenerationRequest) -> Dict[str, Any]:
    """Validate a hypothetical request and price it with the admin-configured pricing."""
    validated = validate_generation_request(request)
    assert_model_available(validated.task_type, validated.model)
    return {
        "taskType": validated.task_type,
        "model": validated.model,
        "resolution": validated.resolution,
        "credits": calculate_generation_credit_cost(validated),
    }
