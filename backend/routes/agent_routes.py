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
        MAX_UPLOAD_TOTAL_BYTES_PER_USER,
        get_state_store,
    )
    from ..billing_service import calculate_video_credit_cost, create_credit_transaction
    from ..deps import get_current_user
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
    from ..security_utils import detect_image_type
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
        MAX_UPLOAD_TOTAL_BYTES_PER_USER,
        get_state_store,
    )
    from billing_service import calculate_video_credit_cost, create_credit_transaction
    from deps import get_current_user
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
    from security_utils import detect_image_type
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


@router.post("/agent/uploads", response_model=AgentUploadResponse)
async def upload_agent_reference(
    image: UploadFile = File(...),
    current_user: UserRecord = Depends(get_current_user),
):
    allowed_types = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}

    owned_references = [
        reference for reference in uploaded_references.values()
        if reference.userId == current_user.id
    ]
    if len(owned_references) >= MAX_UPLOADS_PER_USER:
        raise HTTPException(status_code=429, detail="参考图片数量已达到账号上限")
    current_total = sum(
        Path(reference.path).stat().st_size
        for reference in owned_references
        if Path(reference.path).is_file()
    )
    if current_total >= MAX_UPLOAD_TOTAL_BYTES_PER_USER:
        raise HTTPException(status_code=429, detail="参考图片存储空间已达到账号上限")

    content = await image.read(MAX_UPLOAD_BYTES + 1)
    await image.close()
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="单张参考图片超过大小限制")
    if not content:
        raise HTTPException(status_code=400, detail="参考图片为空")
    detected_type = detect_image_type(content)
    extension = allowed_types.get(detected_type or "")
    if not extension:
        raise HTTPException(
            status_code=400,
            detail="参考图片内容不是有效的 JPG、PNG 或 WebP 文件",
        )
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
        raise HTTPException(status_code=429, detail="参考图片存储空间已达到账号上限")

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
    compatible_suffixes = {
        "image/jpeg": {".jpg", ".jpeg"},
        "image/png": {".png"},
        "image/webp": {".webp"},
    }[detected_type]
    if Path(safe_name).suffix.lower() not in compatible_suffixes:
        safe_stem = Path(safe_name).stem.strip()[: 255 - len(extension)] or "reference"
        safe_name = f"{safe_stem}{extension}"
    reference = UploadedReference(
        id=image_id,
        userId=current_user.id,
        name=safe_name or f"reference{extension}",
        path=str(file_path),
    )
    uploaded_references[image_id] = reference
    persist_uploaded_reference(reference)
    return AgentUploadResponse(id=image_id, name=reference.name)


@router.get("/agent/uploads/{image_id}")
def get_agent_reference(
    image_id: str,
    current_user: UserRecord = Depends(get_current_user),
):
    reference = uploaded_references.get(image_id)
    if not reference or reference.userId != current_user.id:
        raise HTTPException(status_code=404, detail="参考图片不存在")

    file_path = Path(reference.path).resolve()
    user_upload_root = (app_config.UPLOADS_DIR / current_user.id).resolve()
    try:
        file_path.relative_to(user_upload_root)
    except ValueError as exc:
        logger.warning(
            "Rejected reference path outside the user's upload directory: %s",
            reference.path,
        )
        raise HTTPException(status_code=404, detail="参考图片不存在") from exc
    if not file_path.is_file():
        raise HTTPException(status_code=404, detail="参考图片不存在")

    media_types = {
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".webp": "image/webp",
    }
    media_type = media_types.get(file_path.suffix.lower())
    if not media_type:
        raise HTTPException(status_code=404, detail="参考图片不存在")
    return FileResponse(
        file_path,
        media_type=media_type,
        headers={
            "Cache-Control": "private, max-age=300",
            "X-Content-Type-Options": "nosniff",
        },
    )

@router.post("/agent/runs", response_model=AgentRun)
async def create_agent_run(
    payload: AgentCreatePayload,
    current_user: UserRecord = Depends(get_current_user),
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
):
    if not payload.idea.strip():
        raise HTTPException(status_code=400, detail="请先填写视频创意")
    invalid_references = [
        image_id for image_id in payload.imageIds
        if image_id not in uploaded_references
        or uploaded_references[image_id].userId != current_user.id
    ]
    if invalid_references:
        raise HTTPException(status_code=400, detail="存在无效或无权访问的参考图片")
    if payload.imageIds:
        if len(payload.imageRoles) != len(payload.imageIds):
            raise HTTPException(status_code=400, detail="每张参考图片都需要填写对应名称")
        if any(not role.strip() for role in payload.imageRoles):
            raise HTTPException(status_code=400, detail="每张参考图片都需要填写对应名称")
        normalized_reference_names = [role.strip().casefold() for role in payload.imageRoles]
        if len(set(normalized_reference_names)) != len(normalized_reference_names):
            raise HTTPException(status_code=400, detail="参考图名称不可重复")
    jimeng_model = normalize_jimeng_model(payload.jimengModel)
    assert_generation_request_supported(jimeng_model, bool(payload.imageIds))
    estimated_credit_cost = calculate_video_credit_cost(
        jimeng_model,
        [payload.duration],
    )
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
                detail="同时处理中的视频任务已达上限，请等待现有任务完成",
                headers={"Retry-After": "30"},
            )
        if store.count_agent_runs(
            user_id=current_user.id,
            created_after=time.time() - 86400,
            creation_mode="single",
        ) >= MAX_RUNS_PER_USER_PER_DAY:
            raise HTTPException(
                status_code=429,
                detail="过去 24 小时创建的视频任务已达上限",
                headers={"Retry-After": "3600"},
            )

        run_id = f"agent-{int(time.time() * 1000)}-{secrets.token_hex(4)}"
        run = AgentRun(
            id=run_id,
            userId=current_user.id,
            userEmail=current_user.email,
            status="queued",
            stage="queued",
            progress=2,
            creationMode="single",
            idea=payload.idea.strip(),
            duration=payload.duration,
            style=payload.style,
            ratio=payload.ratio,
            jimengModel=jimeng_model,
            estimatedCreditCost=estimated_credit_cost,
            imageNames=payload.imageNames,
            imageRoles=payload.imageRoles,
            imageIds=payload.imageIds,
            idempotencyKey=normalized_idempotency_key or None,
            createdAt=time.time(),
            updatedAt=time.time(),
        )

        reference_slots = build_reference_slots(payload.imageIds, payload.imageNames, payload.imageRoles)
        scene = AgentRunScene(
            id=f"{run.id}-scene-1",
            number="01",
            time=f"{format_time(0)} - {format_time(payload.duration)}",
            title="单片视频",
            prompt=resolve_reference_mentions(payload.idea.strip(), reference_slots),
            duration=payload.duration,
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
            duration=scene.duration,
            engine="jimeng",
            status="waiting",
            progress=0,
            caption=f"{scene.title} / {run.ratio}",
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
                f"单片视频生成扣费：{run.duration} 秒 / {run.jimengModel}",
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
                [GenerationTask(run_id=run.id, scene_id=scene.id, owner_id=current_user.id)],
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
                detail="视频生成队列已满，请稍后重试",
                headers={"Retry-After": "10"},
            ) from exc
        return agent_run_with_queue_info(run)


@router.get("/agent/runs", response_model=List[AgentRun])
def get_my_agent_runs(
    limit: int = 50,
    current_user: UserRecord = Depends(get_current_user),
):
    bounded_limit = min(max(int(limit), 1), 100)
    persisted_runs = get_state_store().list_agent_runs(
        user_id=current_user.id,
        limit=bounded_limit,
    )
    results: List[AgentRun] = []
    for payload in persisted_runs:
        run = agent_runs.get(payload["id"]) or load_agent_run_from_store(payload["id"])
        if run:
            results.append(agent_run_with_queue_info(run))
    return results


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
                if event.get("type") != "agent_run":
                    continue
                run_payload = event.get("run") or {}
                if str(run_payload.get("userId") or "") != user_id:
                    continue
                payload = json.dumps(
                    jsonable_encoder(run_payload),
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
                yield f"event: agent_run\ndata: {payload}\n\n"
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
