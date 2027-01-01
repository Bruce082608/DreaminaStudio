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
import sqlite3
import time
from contextlib import ExitStack
from dataclasses import dataclass
from typing import Any, Callable, Collection, Dict, List, Optional

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
try:
    from .performance import run_blocking, finish_before_cancel
    from .runtime_state import run_state_lock
except ImportError:  # pragma: no cover
    from performance import run_blocking, finish_before_cancel
    from runtime_state import run_state_lock

try:
    from . import account_service, agent_service, app_config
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
        resolve_multimodal_image_roles,
        resolve_reference_mentions,
    )
    from .app_config import JIMENG_MODEL_ALIASES, get_state_store
    from .billing_service import calculate_generation_credit_cost, create_credit_transaction, retry_refund_verified
    from .dreamina_capabilities import (
        COMFYUI_PROVIDER,
        JIMENG_PROVIDER,
        CapabilityError,
        GenerationRequest,
        TASK_TYPE_LABELS,
        generation_allows_parallel,
        multiframe_total_duration,
        provider_for_model,
        reference_video_total_seconds,
        task_media_kind,
        validate_generation_request_params,
    )
    from .generation_providers import (
        PROVIDER_LABELS,
        PROVIDER_QUEUED_STAGES,
        assert_model_allowed_for_user,
        assert_provider_ready,
    )
    from .generation_scheduler import GenerationTask, QueueCapacityError
    from .roles import is_admin_role, is_super_admin_role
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
    from .deps import revalidate_session as current_submission_user
    from .state_store import IdempotencyConflictError, InsufficientBalanceError, RecordNotFoundError, RetiredRunKeyError, UNFILED_FOLDER_KEY
except ImportError:  # pragma: no cover - flat layout fallback (uvicorn main:app)
    import account_service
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
        resolve_multimodal_image_roles,
        resolve_reference_mentions,
    )
    from app_config import JIMENG_MODEL_ALIASES, get_state_store
    from billing_service import calculate_generation_credit_cost, create_credit_transaction, retry_refund_verified
    from dreamina_capabilities import (
        COMFYUI_PROVIDER,
        JIMENG_PROVIDER,
        CapabilityError,
        GenerationRequest,
        TASK_TYPE_LABELS,
        generation_allows_parallel,
        multiframe_total_duration,
        provider_for_model,
        reference_video_total_seconds,
        task_media_kind,
        validate_generation_request_params,
    )
    from generation_providers import (
        PROVIDER_LABELS,
        PROVIDER_QUEUED_STAGES,
        assert_model_allowed_for_user,
        assert_provider_ready,
    )
    from generation_scheduler import GenerationTask, QueueCapacityError
    from roles import is_admin_role, is_super_admin_role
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
    from deps import revalidate_session as current_submission_user
    from state_store import IdempotencyConflictError, InsufficientBalanceError, RecordNotFoundError, RetiredRunKeyError, UNFILED_FOLDER_KEY

logger = logging.getLogger("dreamina_backend")

try:
    from .auth import sign_run_preview_url
    from .generation_errors import MAINTENANCE_MESSAGE, viewer_error
    from .model_availability import assert_model_available
except ImportError:  # pragma: no cover
    from auth import sign_run_preview_url
    from generation_errors import MAINTENANCE_MESSAGE, viewer_error
    from model_availability import assert_model_available

ACTIVE_RUN_STATUSES = ("queued", "generating", "reconciling")
REFERENCE_KIND_LABELS = {"image": "图片", "video": "视频", "audio": "音频"}


class AutoRetryChangedError(Exception):
    """The preceding attempt is no longer eligible for automatic resubmission."""


def serial_active_run_count(user_id: str) -> int:
    return sum(
        not generation_allows_parallel(
            run.get("taskType") or ("multimodal2video" if run.get("imageIds") else "text2video"),
            JIMENG_MODEL_ALIASES.get(run.get("jimengModel"), run.get("jimengModel", "")),
        )
        for run in get_state_store().list_agent_runs(user_id=user_id, statuses=ACTIVE_RUN_STATUSES)
        if run.get("creationMode") == "single"
    )


def assert_owned_references(
    reference_ids: List[str], expected_kind: str, user_id: str, *, check_files: bool = False, verify_image: bool = False,
) -> None:
    kind_label = REFERENCE_KIND_LABELS[expected_kind]
    for reference_id in reference_ids:
        reference = uploaded_references.get(reference_id)
        if not reference or reference.userId != user_id:
            raise HTTPException(
                status_code=400,
                detail=f"参考{kind_label} {reference_id} 不存在或已失效，请重新核对或上传参考素材",
            )
        if (reference.mediaType or "image") != expected_kind:
            raise HTTPException(
                status_code=400,
                detail=f"参考素材 {reference.name} 不是{kind_label}文件",
            )
        if check_files and not agent_service.reference_file_available(reference, verify_image=verify_image):
            raise HTTPException(status_code=400, detail=f"参考{kind_label}「{reference.name}」文件缺失、不完整或与原文件不符，请重新上传")


def assert_reference_files(
    payload: AgentCreatePayload, user_id: str, pending: Collection[str] = (), *, verify_images: bool = False,
) -> None:
    """Only a not-yet-rendered storyboard image can legitimately have no file."""
    assert_owned_references([key for key in payload.imageIds if key not in pending], "image", user_id,
                            check_files=True, verify_image=verify_images)
    assert_owned_references(payload.videoIds, "video", user_id, check_files=True)
    assert_owned_references(payload.audioIds, "audio", user_id, check_files=True)


def assert_references_current(
    store: Any, user_id: str, requests: Collection[AgentCreatePayload | AgentRun], connection: sqlite3.Connection,
) -> None:
    """Close the gap between file validation and the SQLite admission commit.

    Cleanup can commit before unlinking files or invalidating the cache.
    Compare the immutable bindings in one read under the same write lock as
    the run/plan. Never perform file I/O while holding the database lock.
    """
    bindings = {
        (reference_id, kind)
        for request in requests
        for kind, ids in (("image", request.imageIds), ("video", request.videoIds), ("audio", request.audioIds))
        for reference_id in ids
    }
    if not bindings:
        return
    stored = {row["id"]: row for row in store.list_uploaded_references(
        user_id=user_id, reference_ids=[key for key, _ in bindings], connection=connection,
    )}
    for reference_id, kind in bindings:
        row = stored.get(reference_id)
        cached = uploaded_references.get(reference_id)
        if (
            not row or not cached or cached.userId != user_id or row["path"] != cached.path
            or (row.get("mediaType") or "image") != kind or (cached.mediaType or "image") != kind
            or (cached.contentSha256 and cached.contentSha256 != row.get("contentSha256"))
        ):
            raise HTTPException(status_code=409, detail="参考素材已被清理或变更，请重新上传或选择后再提交")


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
            reference_video_durations=reference_video_durations(payload.videoIds),
        )
    )


def reference_video_durations(video_ids: List[str]) -> tuple:
    durations = []
    for reference_id in video_ids:
        reference = uploaded_references.get(reference_id)
        durations.append(float(getattr(reference, "durationSeconds", None) or 0.0))
    return tuple(durations)


def assert_provider_account_ready(task_type: str, model: str, user: Optional[UserRecord] = None) -> None:
    """Jimeng models need a capable CLI account; external providers do not."""
    if provider_for_model(model) != JIMENG_PROVIDER:
        return
    try:
        agent_service.assert_account_pool_supports_task_type(task_type)
    except HTTPException as exc:
        if user is None or is_admin_role(user.role):
            raise
        raise HTTPException(status_code=exc.status_code, detail=MAINTENANCE_MESSAGE) from exc


def run_preview_url(run: AgentRun) -> Optional[str]:
    if run.status != "completed" or run.stage == "result_ready":
        return None
    first = run.scenes[0] if run.scenes else None
    return sign_run_preview_url(
        run.mediaType, run.finalVideoUrl, first.videoUrl if first else None, first.mediaUrls if first else [],
    )


def run_for_viewer(run: AgentRun) -> AgentRun:
    """Clean errors on user-facing task views. The admin route reads the raw run."""
    if run.stage == "result_ready":
        # Like realtime events, detail, history and idempotent replay may show
        # progress but must not hand out a link until delivery is committed.
        run = run.model_copy(update={
            "finalVideoUrl": None,
            "scenes": [scene.model_copy(update={"videoUrl": None, "mediaUrls": []}) for scene in run.scenes],
        })
    updates = {}
    cover = run_preview_url(run)
    if cover != run.previewUrl:
        updates["previewUrl"] = cover
    if run.error or any(scene.error for scene in run.scenes):
        updates["error"] = viewer_error(run.error)
        updates["scenes"] = [scene.model_copy(update={"error": viewer_error(scene.error)}) for scene in run.scenes]
    return run.model_copy(update=updates) if updates else run


def generation_charge_description(request: GenerationRequest) -> str:
    label = TASK_TYPE_LABELS[request.task_type]
    provider = provider_for_model(request.model)
    # jimeng-novel is charged from the site's credit tables like the dreamina
    # lane, so it uses the same wording as Jimeng below.
    if provider not in (JIMENG_PROVIDER, "novel"):
        details = [request.model, request.resolution]
        if request.ratio:
            details.append(request.ratio)
        details.append(f"{request.duration} 秒")
        video_seconds = reference_video_total_seconds(request)
        suffix = f"（参考视频 {video_seconds:g} 秒）" if video_seconds else ""
        return f"{PROVIDER_LABELS[provider]}按条计费：{label} / {' / '.join(details)}{suffix}"
    if request.task_type in {"text2image", "image2image"}:
        return f"{label}生成扣费：{request.generate_num} 张 / {request.model} / {request.resolution}"
    if request.task_type == "image_upscale":
        return f"{label}扣费：{request.resolution}"
    if request.task_type == "multiframe2video":
        total = multiframe_total_duration(request)
        return f"{label}生成扣费：{total:g} 秒 / {request.resolution}"
    return f"{label}生成扣费：{request.duration} 秒 / {request.model} / {request.resolution}"


def _restore_run_from_store(run_id: str, scoped_key: tuple[str, str]) -> AgentRun:
    # The idempotency lookup can predate a cancellation, delivery or delete.
    # Never write that old snapshot over the current order.
    with run_state_lock(run_id):
        run = agent_runs.get(run_id) or load_agent_run_from_store(run_id)
        if not run:
            raise _retired_run_conflict()
        if (run.userId, run.idempotencyKey) != scoped_key:
            raise HTTPException(status_code=409, detail="重复的单片任务提交冲突")
        return run


RunCommit = Callable[[sqlite3.Connection, AgentRun], None]


def _retired_run_conflict() -> HTTPException:
    return HTTPException(
        status_code=409,
        detail="此提交对应的任务已删除，未重复扣费。如需重新生成，请确认内容后重新提交。",
        headers={"X-Dreamina-Retired-Key": "1"},
    )


async def existing_submission(store: Any, scoped_key: tuple[str, str]) -> Optional[AgentRun]:
    """Return an existing order or report deletion before requesting a new quote."""
    run_id = agent_run_idempotency.get(scoped_key)
    run = agent_runs.get(run_id) if run_id else None
    if run and (run.userId, run.idempotencyKey) == scoped_key:
        return run
    try:
        persisted = await run_blocking(
            'generation_idempotency', store.find_agent_run_by_idempotency, *scoped_key, reject_retired=True,
        )
    except RetiredRunKeyError as exc:
        raise _retired_run_conflict() from exc
    if persisted:
        return await run_blocking('generation_restore', _restore_run_from_store, persisted["id"], scoped_key)
    return None


async def charge_and_enqueue_run(
    *,
    run: AgentRun,
    scene: AgentRunScene,
    shot: Shot,
    user: UserRecord,
    store: Any,
    estimated_credit_cost: int,
    charge_description: str,
    provider: str,
    requires_official: bool,
    bypass_queue: bool,
    bypass_concurrency: bool = False,
    scoped_idempotency_key: Optional[tuple[str, str]],
    normalized_idempotency_key: str,
    before_charge: Optional[Callable[[], None]] = None,
    before_transaction: Optional[Callable[[], None]] = None,
    on_commit: Optional[RunCommit] = None,
    auto_retry_from: Optional[AgentRun] = None,
    auto_retry_revision: Optional[int] = None,
) -> AgentRun:
    """Debit the user, persist the run and hand it to the scheduler.

    Must be called while holding ``agent_submission_lock``.
    """
    def commit_single_run_sync() -> None:
        try:
            # Only an admitted, non-replayed task reaches this worker.
            # Read large inputs before acquiring SQLite's writer lock.
            if before_transaction is not None:
                before_transaction()
            with store.transaction() as connection:
                billing_user = current_submission_user(store, user, connection)
                assert_references_current(store, user.id, [run], connection)
                transaction = create_credit_transaction(
                    billing_user,
                    "debit",
                    -estimated_credit_cost,
                    billing_user.creditBalance - estimated_credit_cost,
                    charge_description,
                    run_id=run.id,
                )
                result = store.apply_credit_change(
                    user_id=user.id,
                    amount=-estimated_credit_cost,
                    transaction=jsonable_encoder(transaction),
                    run=agent_run_storage_payload(run),
                    shots=[{**agent_service.shot_storage_payload(shot), "runId": run.id}],
                    connection=connection,
                )
                persisted_run = result.get("run")
                if persisted_run and persisted_run["id"] != run.id:
                    raise IdempotencyConflictError("单片任务幂等键已由其他任务使用")
                # If the user stopped while admission was pending, roll back the debit
                # and the queued run in the same transaction.
                if auto_retry_from:
                    prior = AgentRun(**store.get_agent_run(auto_retry_from.id, connection=connection))
                    if (
                        prior.userId != user.id or prior.status != "failed"
                        or prior.stage in {"manual_reconciliation", "manual_refunded"}
                        or prior.updatedAt != auto_retry_from.updatedAt
                        # A recovery write can correct a scene reason without
                        # advancing the run timestamp. Re-evaluate before paying.
                        or prior.error != auto_retry_from.error
                        or [s.error for s in prior.scenes] != [s.error for s in auto_retry_from.scenes]
                        or not retry_refund_verified(store, connection, prior)
                        or auto_retry_revision is None or estimated_credit_cost > prior.creditCost
                        or not store.advance_agent_run_retry(
                            prior.id, run.id, cost=estimated_credit_cost, expected_revision=auto_retry_revision,
                            connection=connection,
                        )
                    ):
                        raise AutoRetryChangedError
                if on_commit:
                    on_commit(connection, run)
        except InsufficientBalanceError as exc:
            raise HTTPException(
                status_code=402,
                detail=(
                    f"积分不足，本次需要 {estimated_credit_cost} 积分，"
                    f"当前余额 {billing_user.creditBalance} 积分"
                ),
            ) from exc
        if result.get("applied"):
            account_service.notify_low_balance(
                user.id,
                balance_before=int(result["balance"]) + estimated_credit_cost,
                balance_after=int(result["balance"]),
                transaction_id=transaction.id,
            )

    async def commit_single_run():
        if before_charge is not None:
            before_charge()
        await run_blocking('generation_commit', commit_single_run_sync)
        # Keep process-local state publication on the scheduler's event loop.
        agent_runs[run.id] = run
        shots_db[shot.id] = shot
        if scoped_idempotency_key:
            agent_run_idempotency[scoped_idempotency_key] = run.id
        publish_run_event(agent_run_storage_payload(run))
        if auto_retry_from:
            publish_run_event(agent_run_storage_payload(auto_retry_from))

    try:
        # Complete admission even if the HTTP caller disconnects after debit.
        await finish_before_cancel(agent_service.generation_scheduler.submit_many(
            [
                GenerationTask(
                    run_id=run.id,
                    scene_id=scene.id,
                    owner_id=user.id,
                    requires_official=requires_official,
                    bypass_queue=bypass_queue,
                    bypass_concurrency=bypass_concurrency,
                    provider=provider,
                )
            ],
            before_enqueue=commit_single_run,
        ))
    except RetiredRunKeyError as exc:
        raise _retired_run_conflict() from exc
    except IdempotencyConflictError as exc:
        existing_payload = await run_blocking('generation_idempotency', store.find_agent_run_by_idempotency,
            user.id,
            normalized_idempotency_key,
        ) if normalized_idempotency_key else None
        if not existing_payload or not scoped_idempotency_key:
            raise HTTPException(status_code=409, detail="重复的单片任务提交冲突") from exc
        existing_run = await run_blocking(
            'generation_restore', _restore_run_from_store, existing_payload["id"], scoped_idempotency_key,
        )
        return agent_run_with_queue_info(existing_run)
    except QueueCapacityError as exc:
        raise HTTPException(
            status_code=503,
            detail="生成队列已满，请稍后重试",
            headers={"Retry-After": "10"},
        ) from exc
    return agent_run_with_queue_info(run)


def assert_credit_limit(credits: int, maximum: Optional[int]) -> None:
    """Check the confirmed quote after resolving replays, before charging."""
    if maximum is not None and credits > maximum:
        reason = "生成所需积分已上涨" if maximum else "已获取最新报价"
        raise HTTPException(
            status_code=409,
            detail=f"{reason}，本次需要 {credits} 积分。尚未扣分，请确认后重新提交。",
            headers={"X-Required-Credits": str(credits)},
        )


@dataclass(frozen=True)
class _PreparedSubmission:
    request: GenerationRequest
    folder_key: Optional[str]
    image_roles: list[str]
    credits: int
    bypass_queue: bool
    bypass_concurrency: bool


def _prepare_submission(
    payload: AgentCreatePayload, user: UserRecord, max_credit_cost: Optional[int],
) -> _PreparedSubmission:
    """Check only a new order, off the event loop and before the debit transaction."""
    assert_owned_references(payload.imageIds, "image", user.id)
    assert_owned_references(payload.videoIds, "video", user.id)
    assert_owned_references(payload.audioIds, "audio", user.id)

    folder_key = payload.folderKey if payload.folderKey not in ("", UNFILED_FOLDER_KEY) else None
    if folder_key and not get_state_store().history_folder_exists(user.id, folder_key):
        raise HTTPException(status_code=400, detail="输出文件夹不存在或已删除，请重新选择")

    validated_request = build_generation_request(payload)
    task_type = validated_request.task_type
    provider = provider_for_model(validated_request.model)
    assert_model_allowed_for_user(validated_request.model, user)
    assert_provider_account_ready(task_type, validated_request.model, user)

    resolved_image_roles = list(payload.imageRoles)
    if task_type == "multimodal2video":
        if payload.imageIds:
            try:
                resolved_image_roles = resolve_multimodal_image_roles(
                    payload.imageIds,
                    payload.imageRoles,
                )
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        elif any(role.strip() for role in payload.imageRoles):
            raise HTTPException(status_code=400, detail="参考图名称数量不能超过参考图片数量")
        else:
            resolved_image_roles = []

    # Legacy clients (no explicit taskType) may run on npm-CLI-only accounts;
    # keep the legacy capability check for them.
    if not payload.taskType:
        assert_generation_request_supported(
            normalize_jimeng_model(validated_request.model),
            bool(payload.imageIds),
        )
    estimated_credit_cost = calculate_generation_credit_cost(validated_request)
    assert_credit_limit(estimated_credit_cost, max_credit_cost)
    assert_task_submission_allowed(user)
    assert_model_available(task_type, validated_request.model, user)
    assert_provider_ready(validated_request.model, user)
    if payload.imageIds or payload.videoIds or payload.audioIds:
        assert_reference_files(payload, user.id, verify_images=True)

    user_is_admin = is_admin_role(user.role)
    bypass_queue = generation_allows_parallel(task_type, validated_request.model) or user_is_admin
    bypass_concurrency = user_is_admin and provider != COMFYUI_PROVIDER
    if (
        not bypass_queue
        and serial_active_run_count(user.id) >= app_config.MAX_ACTIVE_RUNS_PER_USER
    ):
        raise HTTPException(
            status_code=429,
            detail="同时处理中的普通模型任务已达上限，请等待现有普通任务完成；VIP 和图片仍可提交",
            headers={"Retry-After": "30"},
        )
    return _PreparedSubmission(
        request=validated_request, folder_key=folder_key, image_roles=resolved_image_roles,
        credits=estimated_credit_cost, bypass_queue=bypass_queue, bypass_concurrency=bypass_concurrency,
    )


async def create_run(
    payload: AgentCreatePayload,
    user: UserRecord,
    idempotency_key: Optional[str] = None,
    *,
    max_credit_cost: Optional[int] = None,
    before_charge: Optional[Callable[[], None]] = None,
    before_transaction: Optional[Callable[[], None]] = None,
    on_commit: Optional[RunCommit] = None,
    auto_retry_from: Optional[AgentRun] = None,
    auto_retry_revision: Optional[int] = None,
) -> AgentRun:
    """Validate, charge and queue one generation run."""
    normalized_idempotency_key = (idempotency_key or "").strip()
    if len(normalized_idempotency_key) > 128:
        raise HTTPException(status_code=400, detail="Idempotency-Key cannot exceed 128 characters")
    scoped_idempotency_key = (
        (user.id, normalized_idempotency_key) if normalized_idempotency_key else None
    )
    async with agent_submission_lock:
        store = get_state_store()
        if scoped_idempotency_key:
            existing_run = await existing_submission(store, scoped_idempotency_key)
            if existing_run:
                return agent_run_with_queue_info(existing_run)

        # A lost receipt must remain recoverable even if the account went
        # offline or the original references and destination were removed.
        prepared = await run_blocking('generation_validate', _prepare_submission, payload, user, max_credit_cost)
        validated_request = prepared.request
        task_type = validated_request.task_type
        media_kind = task_media_kind(task_type)
        provider = provider_for_model(validated_request.model)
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
            estimatedCreditCost=prepared.credits,
            imageNames=payload.imageNames,
            imageRoles=prepared.image_roles,
            imageIds=payload.imageIds,
            videoNames=payload.videoNames,
            videoIds=payload.videoIds,
            audioNames=payload.audioNames,
            audioIds=payload.audioIds,
            transitionPrompts=list(validated_request.transition_prompts),
            transitionDurations=list(validated_request.transition_durations),
            idempotencyKey=normalized_idempotency_key or None,
            folderKey=prepared.folder_key,
            createdAt=time.time(),
            updatedAt=time.time(),
        )

        scene_prompt = run.idea
        if auto_retry_from:
            run.autoRetryRootId = auto_retry_from.autoRetryRootId or auto_retry_from.id
            scene_prompt = auto_retry_from.scenes[0].prompt
        elif task_type == "multimodal2video":
            reference_slots = build_reference_slots(
                payload.imageIds,
                payload.imageNames,
                prepared.image_roles,
            )
            if "@" in payload.directorStyle and payload.directorStyle in scene_prompt:
                scene_prompt = payload.directorStyle.join(
                    resolve_reference_mentions(part, reference_slots) for part in scene_prompt.split(payload.directorStyle)
                )
            else:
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
        run.estimatedCreditCost = prepared.credits
        run.creditCost = prepared.credits
        run.creditChargedAt = time.time()
        run.status = "queued"
        run.stage = PROVIDER_QUEUED_STAGES.get(provider, "jimeng_queued")
        run.progress = 20
        shot = Shot(
            id=scene.id,
            prompt=scene.prompt,
            duration=max(display_duration, 1),
            engine=provider,
            status="waiting",
            progress=0,
            mediaType=media_kind,
            caption=f"{scene.title} / {validated_request.resolution}",
        )

        return await charge_and_enqueue_run(
            run=run,
            scene=scene,
            shot=shot,
            user=user,
            store=store,
            estimated_credit_cost=prepared.credits,
            charge_description=generation_charge_description(validated_request),
            provider=provider,
            requires_official=(
                provider == JIMENG_PROVIDER
                and agent_service.task_requires_official_cli(task_type)
            ),
            bypass_queue=prepared.bypass_queue,
            bypass_concurrency=prepared.bypass_concurrency,
            scoped_idempotency_key=scoped_idempotency_key,
            normalized_idempotency_key=normalized_idempotency_key,
            before_charge=before_charge,
            before_transaction=before_transaction,
            on_commit=on_commit,
            auto_retry_from=auto_retry_from,
            auto_retry_revision=auto_retry_revision,
        )


def hydrate_runs(payloads: List[dict]) -> List[AgentRun]:
    """Reuse run rows and one shot batch; historical reads do not grow caches."""
    if not payloads:
        return []
    persisted_shots = get_state_store().list_shots_for_runs([row['id'] for row in payloads])
    lookup = {row['id']: shots_db.get(row['id']) or Shot(**row) for row in persisted_shots}
    results = []
    for payload in payloads:
        run = agent_runs.get(payload['id']) or AgentRun(**payload)
        if run.creationMode == 'single':
            for scene in run.scenes:
                if scene.id in shots_db:
                    lookup[scene.id] = shots_db[scene.id]
            results.append(agent_run_with_queue_info(run, shot_lookup=lookup))
    return results


def list_runs(user: UserRecord, limit: int = 50, *, active_only: bool = False) -> List[AgentRun]:
    bounded_limit = min(max(int(limit), 1), 500)
    persisted_runs = get_state_store().list_agent_runs(
        user_id=user.id,
        limit=None if active_only else bounded_limit,
        statuses=ACTIVE_RUN_STATUSES if active_only else None,
        order_by_created=True,
    )
    return hydrate_runs(persisted_runs)


def get_run(run_id: str, user: UserRecord) -> AgentRun:
    run = agent_runs.get(run_id) or load_agent_run_from_store(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Agent run not found")
    if not is_super_admin_role(user.role) and run.userId != user.id:
        raise HTTPException(status_code=404, detail="Agent run not found")
    return agent_run_with_queue_info(run)


def _load_run_for_change(run_id: str, user: UserRecord, own_only: bool, verb: str) -> AgentRun:
    run = agent_runs.get(run_id) or load_agent_run_from_store(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Agent run not found")
    if run.userId != user.id and (own_only or not is_super_admin_role(user.role)):
        raise HTTPException(status_code=403, detail=f"You cannot {verb} this Agent run")
    return run


def cancel_run(run_id: str, user: UserRecord, *, own_only: bool = False) -> AgentRun:
    """Cancel a queued run (credits are refunded by the scheduler's cancel path)."""
    with run_state_lock(run_id):
        run = _load_run_for_change(run_id, user, own_only, "cancel")
        if run.status == "cancelled":
            return agent_run_with_queue_info(run)

        def authorize(connection):
            current_submission_user(get_state_store(), user, connection)

        if run.status != "queued" or not agent_service.cancel_queued_generation_run(run, authorize=authorize):
            raise HTTPException(status_code=409, detail="任务已开始执行，无法取消排队")
        return agent_run_with_queue_info(_load_run_for_change(run_id, user, own_only, "cancel"))


def delete_run(run_id: str, user: UserRecord, *, own_only: bool = False) -> None:
    _delete_runs([run_id], user, own_only=own_only)


def delete_history_runs(run_ids, user: UserRecord, validate_selection: Callable[[Any], None]) -> None:
    """Validate and delete the whole selection before evicting its files and caches."""
    _delete_runs(run_ids, user, own_only=True, validate_selection=validate_selection)


def _delete_runs(
    run_ids, user: UserRecord, *, own_only: bool, validate_selection: Optional[Callable[[Any], None]] = None,
) -> None:
    store = get_state_store()
    run_ids = list(dict.fromkeys(run_ids))
    with ExitStack() as locks:
        for lock in sorted({run_state_lock(run_id) for run_id in run_ids}, key=id):
            locks.enter_context(lock)
        with store.transaction() as connection:
            current = current_submission_user(store, user, connection)
            if validate_selection:
                validate_selection(connection)
            active = set(agent_service.generation_scheduler.active_run_ids())
            runs = []
            for run_id in run_ids:
                try:
                    run = AgentRun(**store.get_agent_run(run_id, connection=connection))
                except RecordNotFoundError as exc:
                    raise HTTPException(status_code=404, detail="生成任务不存在") from exc
                if run.userId != current.id and (own_only or not is_super_admin_role(current.role)):
                    if validate_selection:
                        raise HTTPException(status_code=404, detail="生成任务不存在")
                    raise HTTPException(status_code=403, detail="You cannot delete this Agent run")
                _assert_run_deletable(run, active)
                if run_id in agent_runs:
                    _assert_run_deletable(agent_runs[run_id], active)
                if run.status in {"failed", "cancelled"} and run.creditChargedAt and run.creditCost > 0:
                    if not retry_refund_verified(store, connection, run):
                        raise HTTPException(status_code=409, detail="任务退款流水尚未核对，暂时不能删除")
                for child in store.list_follow_up_runs(run.id, run.userId, connection=connection):
                    if (
                        child["status"] in ACTIVE_RUN_STATUSES or child["stage"] == "manual_reconciliation"
                        or child["id"] in active
                    ):
                        raise HTTPException(status_code=409, detail="后续处理仍需使用原视频，请在任务结束后再删除")
                runs.append(run)
            for run_id in run_ids:
                store.release_jimeng_account_leases_for_run(run_id, connection=connection)
                store.delete_agent_run(run_id, connection=connection)
        for run in runs:
            _remove_run_outputs(run)
    for owner_id in {run.userId for run in runs}:
        _cleanup_deleted_references(owner_id)


def _assert_run_deletable(run: AgentRun, active_ids) -> None:
    if run.status in ACTIVE_RUN_STATUSES:
        raise HTTPException(status_code=409, detail="进行中的任务不能直接删除，请先取消生成")
    if run.status == "failed" and run.creditChargedAt and run.creditCost > 0 and not run.creditRefundedAt:
        raise HTTPException(status_code=409, detail="任务扣费尚未核对或退款，暂时不能删除")
    if run.id in active_ids:
        raise HTTPException(status_code=409, detail='任务正在保存结果或退款，请稍后再删除')


def _remove_run_outputs(run: AgentRun) -> None:
    run_id = run.id
    agent_runs.pop(run_id, None)
    if run.idempotencyKey:
        agent_run_idempotency.pop((run.userId, run.idempotencyKey), None)
    for scene in run.scenes:
        shots_db.pop(scene.id, None)

    output_dir = app_config.OUTPUTS_DIR / run_id
    try:
        shutil.rmtree(output_dir, ignore_errors=True)
    except Exception:
        logger.warning("Failed to remove output directory for run %s", run_id, exc_info=True)

    event_bus.publish(
        user_topic(run.userId),
        {"type": "agent_run_deleted", "userId": run.userId, "runId": run_id},
    )


def _cleanup_deleted_references(user_id: str) -> None:
    try:
        agent_service.cleanup_orphaned_references(user_id=user_id)
    except Exception:
        logger.warning("Reference cleanup after run deletion failed for user %s", user_id, exc_info=True)


# ------------------------------------------------------------------
# Read-only helpers for the studio agent
# ------------------------------------------------------------------

def get_balance(user: UserRecord) -> int:
    return int(get_state_store().get_user(user_id=user.id).get("creditBalance", 0))


def list_references(user: UserRecord) -> List[Dict[str, Any]]:
    return [
        {
            "id": reference.id,
            "name": reference.name,
            "mediaType": reference.mediaType or "image",
            **({"inLibrary": True, "category": reference.libraryCategory or "character"} if reference.inLibrary else {}),
        }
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


def estimate_credit_cost(request: GenerationRequest, user: Optional[UserRecord] = None) -> Dict[str, Any]:
    """Validate a hypothetical request and price it with the admin-configured pricing."""
    validated = validate_generation_request(request)
    if user is not None:
        assert_model_allowed_for_user(validated.model, user)
    assert_model_available(validated.task_type, validated.model, user)
    return {
        "taskType": validated.task_type,
        "model": validated.model,
        "resolution": validated.resolution,
        "credits": calculate_generation_credit_cost(validated),
    }
