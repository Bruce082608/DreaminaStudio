"""Agent upload and video generation routes.

Route bodies were moved verbatim from the legacy monolithic main.py, so this
module imports the domain layers with wildcards to keep bare-name references
resolving exactly as before. Patchable singletons and constants are referenced
through their owning modules at call time.
"""
import asyncio
import json
import logging
import re
import secrets
import shutil
import time
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Header, HTTPException, Request, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, StreamingResponse

try:
    from .. import agent_service, app_config, runtime_state
    from ..event_bus import user_topic
    from ..agent_service import (
        agent_run_storage_payload,
        agent_run_with_queue_info,
        assert_generation_request_supported,
        cancel_queued_generation_run,
        build_reference_slots,
        format_time,
        load_agent_run_from_store,
        normalize_jimeng_model,
        persist_uploaded_reference,
        publish_run_event,
        resolve_reference_mentions,
    )
    from ..app_config import (
        MAX_ACTIVE_RUNS_PER_USER,
        MAX_RUNS_PER_USER_PER_DAY,
        MAX_UPLOADS_PER_USER,
        MAX_UPLOAD_BYTES,
        MAX_VIDEO_UPLOAD_BYTES,
        MAX_AUDIO_UPLOAD_BYTES,
        MAX_UPLOAD_TOTAL_BYTES_PER_USER,
        JIMENG_MODEL_ALIASES,
        get_state_store,
    )
    from ..billing_service import (
        calculate_generation_credit_cost,
        create_credit_transaction,
    )
    from ..deps import get_current_user
    from ..dreamina_capabilities import (
        CapabilityError,
        GenerationRequest,
        TASK_TYPE_LABELS,
        multiframe_total_duration,
        task_media_kind,
        validate_generation_request_params,
    )
    from ..generation_scheduler import GenerationTask, QueueCapacityError
    from ..schemas import (
        AgentCreatePayload,
        AgentRun,
        AgentRunScene,
        AgentUploadResponse,
        Shot,
        UploadedReference,
        UserRecord,
    )
    from ..security_utils import detect_media_type
    from ..settings_service import assert_task_submission_allowed
    from ..state_store import (
        IdempotencyConflictError,
        InsufficientBalanceError,
        RecordNotFoundError,
    )
    from ..runtime_state import (
        agent_run_idempotency,
        agent_runs,
        agent_submission_lock,
        event_bus,
        shots_db,
        uploaded_references,
    )
except ImportError:  # pragma: no cover - flat layout fallback
    import agent_service, app_config, runtime_state
    from event_bus import user_topic
    from agent_service import (
        agent_run_storage_payload,
        agent_run_with_queue_info,
        assert_generation_request_supported,
        cancel_queued_generation_run,
        build_reference_slots,
        format_time,
        load_agent_run_from_store,
        normalize_jimeng_model,
        persist_uploaded_reference,
        publish_run_event,
        resolve_reference_mentions,
    )
    from app_config import (
        MAX_ACTIVE_RUNS_PER_USER,
        MAX_RUNS_PER_USER_PER_DAY,
        MAX_UPLOADS_PER_USER,
        MAX_UPLOAD_BYTES,
        MAX_VIDEO_UPLOAD_BYTES,
        MAX_AUDIO_UPLOAD_BYTES,
        MAX_UPLOAD_TOTAL_BYTES_PER_USER,
        JIMENG_MODEL_ALIASES,
        get_state_store,
    )
    from billing_service import (
        calculate_generation_credit_cost,
        create_credit_transaction,
    )
    from deps import get_current_user
    from dreamina_capabilities import (
        CapabilityError,
        GenerationRequest,
        TASK_TYPE_LABELS,
        multiframe_total_duration,
        task_media_kind,
        validate_generation_request_params,
    )
    from generation_scheduler import GenerationTask, QueueCapacityError
    from schemas import (
        AgentCreatePayload,
        AgentRun,
        AgentRunScene,
        AgentUploadResponse,
        Shot,
        UploadedReference,
        UserRecord,
    )
    from security_utils import detect_media_type
    from settings_service import assert_task_submission_allowed
    from state_store import (
        IdempotencyConflictError,
        InsufficientBalanceError,
        RecordNotFoundError,
    )
    from runtime_state import (
        agent_run_idempotency,
        agent_runs,
        agent_submission_lock,
        event_bus,
        shots_db,
        uploaded_references,
    )

logger = logging.getLogger("dreamina_backend")

router = APIRouter()


REFERENCE_MEDIA_TYPES = {
    "image/jpeg": {"extension": ".jpg", "kind": "image", "suffixes": {".jpg", ".jpeg"}},
    "image/png": {"extension": ".png", "kind": "image", "suffixes": {".png"}},
    "image/webp": {"extension": ".webp", "kind": "image", "suffixes": {".webp"}},
    "video/mp4": {"extension": ".mp4", "kind": "video", "suffixes": {".mp4"}},
    "video/quicktime": {"extension": ".mov", "kind": "video", "suffixes": {".mov"}},
    "video/webm": {"extension": ".webm", "kind": "video", "suffixes": {".webm", ".mkv"}},
    "audio/mpeg": {"extension": ".mp3", "kind": "audio", "suffixes": {".mp3"}},
    "audio/mp4": {"extension": ".m4a", "kind": "audio", "suffixes": {".m4a"}},
    "audio/wav": {"extension": ".wav", "kind": "audio", "suffixes": {".wav"}},
    "audio/ogg": {"extension": ".ogg", "kind": "audio", "suffixes": {".ogg"}},
    "audio/flac": {"extension": ".flac", "kind": "audio", "suffixes": {".flac"}},
}

REFERENCE_KIND_LABELS = {"image": "图片", "video": "视频", "audio": "音频"}


def reference_upload_byte_limit(kind: str) -> int:
    if kind == "video":
        return MAX_VIDEO_UPLOAD_BYTES
    if kind == "audio":
        return MAX_AUDIO_UPLOAD_BYTES
    return MAX_UPLOAD_BYTES


@router.post("/agent/uploads", response_model=AgentUploadResponse)
async def upload_agent_reference(
    image: UploadFile = File(...),
    current_user: UserRecord = Depends(get_current_user),
):
    def owned_reference_list() -> List[UploadedReference]:
        return [
            reference
            for reference in uploaded_references.values()
            if reference.userId == current_user.id
        ]

    def owned_total_bytes(references: List[UploadedReference]) -> int:
        return sum(
            Path(reference.path).stat().st_size
            for reference in references
            if Path(reference.path).is_file()
        )

    owned_references = owned_reference_list()
    if (
        len(owned_references) >= MAX_UPLOADS_PER_USER
        or owned_total_bytes(owned_references) >= MAX_UPLOAD_TOTAL_BYTES_PER_USER
    ):
        # Quota exhausted: reclaim orphaned materials no task references, then
        # re-check before rejecting the upload.
        agent_service.cleanup_orphaned_references(user_id=current_user.id)
        owned_references = owned_reference_list()
    if len(owned_references) >= MAX_UPLOADS_PER_USER:
        raise HTTPException(
            status_code=429,
            detail=(
                f"参考素材数量已达账号上限（最多 {MAX_UPLOADS_PER_USER} 个）。"
                "系统已自动清理未被任何任务引用的旧素材；"
                "如仍超限，请手动删除不再需要的历史记录后重试。"
            ),
        )
    current_total = owned_total_bytes(owned_references)
    if current_total >= MAX_UPLOAD_TOTAL_BYTES_PER_USER:
        raise HTTPException(
            status_code=429,
            detail=(
                "参考素材存储空间已达账号上限。"
                "系统已自动清理未被任何任务引用的旧素材；"
                "如仍超限，请手动删除不再需要的历史记录后重试。"
            ),
        )

    max_media_bytes = max(MAX_UPLOAD_BYTES, MAX_VIDEO_UPLOAD_BYTES, MAX_AUDIO_UPLOAD_BYTES)
    content = await image.read(max_media_bytes + 1)
    await image.close()
    if not content:
        raise HTTPException(status_code=400, detail="参考素材为空")
    detected_type = detect_media_type(content)
    spec = REFERENCE_MEDIA_TYPES.get(detected_type or "")
    if not spec:
        raise HTTPException(
            status_code=400,
            detail="参考素材必须是有效的图片（JPG/PNG/WebP）、视频（MP4/MOV/WebM）或音频（MP3/M4A/WAV/OGG/FLAC）文件",
        )
    media_kind = spec["kind"]
    kind_label = REFERENCE_KIND_LABELS[media_kind]
    if len(content) > reference_upload_byte_limit(media_kind):
        raise HTTPException(status_code=413, detail=f"单个参考{kind_label}超过大小限制")
    declared_type = (image.content_type or "").split(";", 1)[0].strip().lower()
    normalized_declared_type = {
        "image/jpg": "image/jpeg",
        "image/pjpeg": "image/jpeg",
        "image/x-png": "image/png",
    }.get(declared_type, declared_type)
    if normalized_declared_type != detected_type:
        logger.info(
            "Normalized reference upload content type from %s to %s.",
            declared_type or "unspecified",
            detected_type,
        )
    if current_total + len(content) > MAX_UPLOAD_TOTAL_BYTES_PER_USER:
        raise HTTPException(status_code=429, detail="参考素材存储空间已达到账号上限")

    extension = spec["extension"]
    image_id = f"ref-{secrets.token_hex(12)}"
    user_dir = app_config.UPLOADS_DIR / current_user.id
    user_dir.mkdir(parents=True, exist_ok=True)
    file_path = user_dir / f"{image_id}{extension}"
    file_path.write_bytes(content)
    safe_name = re.sub(
        r"[\x00-\x1f\x7f]",
        "",
        Path(image.filename or f"reference{extension}").name,
    )[:255]
    if Path(safe_name).suffix.lower() not in spec["suffixes"]:
        safe_stem = Path(safe_name).stem.strip()[: 255 - len(extension)] or "reference"
        safe_name = f"{safe_stem}{extension}"
    reference = UploadedReference(
        id=image_id,
        userId=current_user.id,
        name=safe_name or f"reference{extension}",
        path=str(file_path),
        mediaType=media_kind,
    )
    uploaded_references[image_id] = reference
    persist_uploaded_reference(reference)
    return AgentUploadResponse(id=image_id, name=reference.name, mediaType=media_kind)


@router.get("/agent/uploads/{image_id}")
def get_agent_reference(
    image_id: str,
    current_user: UserRecord = Depends(get_current_user),
):
    reference = uploaded_references.get(image_id)
    if not reference or reference.userId != current_user.id:
        raise HTTPException(status_code=404, detail="参考素材不存在")

    file_path = Path(reference.path).resolve()
    user_upload_root = (app_config.UPLOADS_DIR / current_user.id).resolve()
    try:
        file_path.relative_to(user_upload_root)
    except ValueError as exc:
        logger.warning(
            "Rejected reference path outside the user's upload directory: %s",
            reference.path,
        )
        raise HTTPException(status_code=404, detail="参考素材不存在") from exc
    if not file_path.is_file():
        raise HTTPException(status_code=404, detail="参考素材不存在")

    media_types = {
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".webp": "image/webp",
        ".mp4": "video/mp4",
        ".mov": "video/quicktime",
        ".webm": "video/webm",
        ".mp3": "audio/mpeg",
        ".m4a": "audio/mp4",
        ".wav": "audio/wav",
        ".ogg": "audio/ogg",
        ".flac": "audio/flac",
    }
    media_type = media_types.get(file_path.suffix.lower())
    if not media_type:
        raise HTTPException(status_code=404, detail="参考素材不存在")
    return FileResponse(
        file_path,
        media_type=media_type,
        headers={
            "Cache-Control": "private, max-age=300",
            "X-Content-Type-Options": "nosniff",
        },
    )

def _assert_owned_references(
    reference_ids: List[str],
    expected_kind: str,
    user_id: str,
) -> None:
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


def build_generation_request(payload: AgentCreatePayload) -> GenerationRequest:
    """Translate an API payload into a normalized official-CLI request."""
    task_type = payload.taskType or (
        "multimodal2video" if payload.imageIds else "text2video"
    )
    media_kind = task_media_kind(task_type)
    raw_model = (payload.jimengModel or "").strip()
    model = JIMENG_MODEL_ALIASES.get(raw_model, raw_model)
    resolution = (payload.resolution or "").strip()
    if not resolution and media_kind == "video":
        # Legacy clients never sent a resolution; keep the historical 720p.
        resolution = "720p"
    request = GenerationRequest(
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
    try:
        return validate_generation_request_params(request)
    except CapabilityError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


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


@router.post("/agent/runs", response_model=AgentRun)
async def create_agent_run(
    payload: AgentCreatePayload,
    current_user: UserRecord = Depends(get_current_user),
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
):
    _assert_owned_references(payload.imageIds, "image", current_user.id)
    _assert_owned_references(payload.videoIds, "video", current_user.id)
    _assert_owned_references(payload.audioIds, "audio", current_user.id)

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
        f"{current_user.id}:{normalized_idempotency_key}" if normalized_idempotency_key else None
    )
    async with agent_submission_lock:
        store = get_state_store()
        if scoped_idempotency_key:
            existing_run_id = agent_run_idempotency.get(scoped_idempotency_key)
            existing_run = agent_runs.get(existing_run_id) if existing_run_id else None
            if existing_run:
                return agent_run_with_queue_info(existing_run)
            persisted_run = store.find_agent_run_by_idempotency(
                current_user.id,
                normalized_idempotency_key,
            )
            if persisted_run:
                existing_run = AgentRun(**persisted_run)
                agent_runs[existing_run.id] = existing_run
                agent_run_idempotency[scoped_idempotency_key] = existing_run.id
                for shot_payload in store.list_shots(run_id=existing_run.id):
                    shot = Shot(**shot_payload)
                    shots_db[shot.id] = shot
                return agent_run_with_queue_info(existing_run)

        assert_task_submission_allowed(current_user)

        active_statuses = ("queued", "generating", "reconciling")
        if store.count_agent_runs(
            user_id=current_user.id,
            statuses=active_statuses,
            creation_mode="single",
        ) >= MAX_ACTIVE_RUNS_PER_USER:
            raise HTTPException(
                status_code=429,
                detail="同时处理中的生成任务已达上限，请等待现有任务完成",
                headers={"Retry-After": "30"},
            )
        if store.count_agent_runs(
            user_id=current_user.id,
            created_after=time.time() - 86400,
            creation_mode="single",
        ) >= MAX_RUNS_PER_USER_PER_DAY:
            raise HTTPException(
                status_code=429,
                detail="过去 24 小时创建的生成任务已达上限",
                headers={"Retry-After": "3600"},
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
            userId=current_user.id,
            userEmail=current_user.email,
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
                user_data = store.get_user(user_id=current_user.id)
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
                    user_id=current_user.id,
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
                        owner_id=current_user.id,
                        requires_official=agent_service.task_requires_official_cli(task_type),
                    )
                ],
                before_enqueue=commit_single_run,
            )
        except IdempotencyConflictError as exc:
            existing_payload = store.find_agent_run_by_idempotency(
                current_user.id,
                normalized_idempotency_key,
            ) if normalized_idempotency_key else None
            if not existing_payload:
                raise HTTPException(status_code=409, detail="重复的单片任务提交冲突") from exc
            existing_run = AgentRun(**existing_payload)
            agent_runs[existing_run.id] = existing_run
            if scoped_idempotency_key:
                agent_run_idempotency[scoped_idempotency_key] = existing_run.id
            for shot_payload in store.list_shots(run_id=existing_run.id):
                existing_shot = Shot(**shot_payload)
                shots_db[existing_shot.id] = existing_shot
            return agent_run_with_queue_info(existing_run)
        except QueueCapacityError as exc:
            raise HTTPException(
                status_code=503,
                detail="生成队列已满，请稍后重试",
                headers={"Retry-After": "10"},
            ) from exc
        return agent_run_with_queue_info(run)


@router.get("/agent/runs", response_model=List[AgentRun])
def get_my_agent_runs(
    limit: int = 50,
    current_user: UserRecord = Depends(get_current_user),
):
    bounded_limit = min(max(int(limit), 1), 500)
    persisted_runs = get_state_store().list_agent_runs(
        user_id=current_user.id,
        limit=bounded_limit,
        order_by_created=True,
    )
    results: List[AgentRun] = []
    for payload in persisted_runs:
        run = agent_runs.get(payload["id"]) or load_agent_run_from_store(payload["id"])
        if run:
            results.append(agent_run_with_queue_info(run))
    return results


@router.post("/agent/runs/{run_id}/cancel", response_model=AgentRun)
def cancel_agent_run(
    run_id: str,
    current_user: UserRecord = Depends(get_current_user),
):
    run = agent_runs.get(run_id) or load_agent_run_from_store(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Agent run not found")
    if current_user.role != "admin" and run.userId != current_user.id:
        raise HTTPException(status_code=403, detail="You cannot cancel this Agent run")
    if run.status == "cancelled":
        return agent_run_with_queue_info(run)
    if run.status != "queued":
        raise HTTPException(status_code=409, detail="任务已开始执行，无法取消排队")
    if not cancel_queued_generation_run(run):
        raise HTTPException(status_code=409, detail="任务已开始执行，无法取消排队")
    return agent_run_with_queue_info(run)


@router.delete("/agent/runs/{run_id}", status_code=204)
def delete_agent_run_record(
    run_id: str,
    current_user: UserRecord = Depends(get_current_user),
):
    """Delete a finished generation record, its shots and output files.

    Active runs must be cancelled first so a live account lease or an
    in-flight upstream task is never orphaned by the deletion.
    """
    run = agent_runs.get(run_id) or load_agent_run_from_store(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Agent run not found")
    if current_user.role != "admin" and run.userId != current_user.id:
        raise HTTPException(status_code=403, detail="You cannot delete this Agent run")
    if run.status in {"queued", "generating", "reconciling"}:
        raise HTTPException(status_code=409, detail="进行中的任务不能直接删除，请先取消生成")

    store = get_state_store()
    store.release_jimeng_account_leases_for_run(run_id)
    # Best effort: the record may only live in memory, in which case the
    # eviction and file cleanup below still apply.
    store.delete_agent_run(run_id)

    runtime_state.agent_runs.pop(run_id, None)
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
    return None


@router.get("/agent/runs/{run_id}", response_model=AgentRun)
def get_agent_run(run_id: str, current_user: UserRecord = Depends(get_current_user)):
    run = agent_runs.get(run_id) or load_agent_run_from_store(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Agent run not found")
    if current_user.role != "admin" and run.userId != current_user.id:
        raise HTTPException(status_code=403, detail="You cannot view this Agent run")
    return agent_run_with_queue_info(run)

@router.get("/agent/events")
async def stream_agent_events(
    request: Request,
    current_user: UserRecord = Depends(get_current_user),
):
    """Server-sent agent run updates for the calling user.

    Sends a snapshot of in-flight runs on connect, then live updates from the
    event bus; clients keep a slow polling fallback for resilience.
    """
    user_id = current_user.id
    active_statuses = {"queued", "generating", "reconciling"}

    async def event_stream():
        topic = user_topic(user_id)
        queue = event_bus.subscribe(topic)
        try:
            yield "retry: 2000\n\n"
            snapshot = [
                run
                for run in list(runtime_state.agent_runs.values())
                if run.userId == user_id and run.status in active_statuses
            ]
            snapshot.sort(key=lambda run: float(getattr(run, "createdAt", 0) or 0))
            for run in snapshot[-20:]:
                payload = json.dumps(
                    jsonable_encoder(run),
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
                yield f"event: agent_run\ndata: {payload}\n\n"
            while not await request.is_disconnected():
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15)
                except asyncio.TimeoutError:
                    yield ": heartbeat\n\n"
                    continue
                event_type = event.get("type")
                if event_type == "agent_run":
                    run_payload = event.get("run") or {}
                    if str(run_payload.get("userId") or "") != user_id:
                        continue
                    payload = json.dumps(
                        jsonable_encoder(run_payload),
                        ensure_ascii=False,
                        separators=(",", ":"),
                    )
                    yield f"event: agent_run\ndata: {payload}\n\n"
                elif event_type == "agent_run_deleted":
                    if str(event.get("userId") or "") != user_id:
                        continue
                    payload = json.dumps(
                        {"id": event.get("runId"), "deleted": True},
                        ensure_ascii=False,
                        separators=(",", ":"),
                    )
                    yield f"event: agent_run_deleted\ndata: {payload}\n\n"
        finally:
            event_bus.unsubscribe(topic, queue)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
