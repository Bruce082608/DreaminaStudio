"""Video generation domain: run persistence, scheduling, retries and reconciliation."""
import asyncio
import json
import logging
import re
import secrets
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import quote

import httpx
from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder

try:
    from . import app_config
    from .app_config import (
        GENERATION_ESTIMATED_TASK_SECONDS,
        LATE_RECONCILIATION_BATCH_SIZE,
        LATE_RECONCILIATION_INTERVAL_SECONDS,
        LATE_RECONCILIATION_QUERY_TIMEOUT_SECONDS,
        JIMENG_MODEL_ALIASES,
        SUPPORTED_JIMENG_MODELS,
        GENERATION_MAX_ATTEMPTS,
        GENERATION_MAX_PENDING,
        GENERATION_RETRY_BASE_SECONDS,
        JIMENG_ACCOUNTS_DIR,
        JIMENG_LOGIN_HEADLESS,
        GENERATION_RUN_TIMEOUT_SECONDS,
        JIMENG_LOGIN_TIMEOUT_SECONDS,
        LATE_RECONCILIATION_RETENTION_SECONDS,
        MOCK_GENERATION_ERROR_RATE,
        MOCK_GENERATION_STEP_SECONDS,
        MOCK_VIDEOS,
        get_state_store,
    )
    from .auth import sign_output_url
    from .billing_service import settle_run_refund
    from .generation_scheduler import (
        GenerationAccount,
        GenerationScheduler,
        GenerationTask,
        load_generation_accounts,
    )
    from .jimeng_account_pool import JimengAccountPoolService
    from .dreamina_capabilities import generation_allows_parallel, task_media_kind
    from .jimeng_cli import (
        JimengCliComplianceConfirmationRequired,
        JimengCliConcurrencyLimited,
        JimengCliError,
        JimengCliGenerationFailed,
        JimengCliResult,
        JimengCliSubmissionUncertain,
        JimengCliTaskPending,
        JimengCliTaskUpdate,
        LEGACY_COMPATIBLE_TASK_TYPES,
        generate_media,
        media_extensions,
        resume_dreamina_video,
        validate_generation_request,
        cli_public_status,
    )
    from .event_bus import user_topic
    from .legacy_mock_worker import simulate_mock_video_generation
    from .runtime_state import (
        agent_run_idempotency,
        agent_runs,
        event_bus,
        shots_db,
        uploaded_references,
    )
    from .schemas import *  # noqa: F401,F403
    from .schemas import (
        AgentOfficialQueueInfo,
        AgentQueueInfo,
        AgentRun,
        Shot,
        UploadedReference,
    )
    from .settings_service import load_agent_settings
    from .state_store import RecordNotFoundError
except ImportError:  # pragma: no cover - flat layout fallback
    import app_config
    from app_config import (
        GENERATION_ESTIMATED_TASK_SECONDS,
        LATE_RECONCILIATION_BATCH_SIZE,
        LATE_RECONCILIATION_INTERVAL_SECONDS,
        LATE_RECONCILIATION_QUERY_TIMEOUT_SECONDS,
        JIMENG_MODEL_ALIASES,
        SUPPORTED_JIMENG_MODELS,
        GENERATION_MAX_ATTEMPTS,
        GENERATION_MAX_PENDING,
        GENERATION_RETRY_BASE_SECONDS,
        JIMENG_ACCOUNTS_DIR,
        JIMENG_LOGIN_HEADLESS,
        GENERATION_RUN_TIMEOUT_SECONDS,
        JIMENG_LOGIN_TIMEOUT_SECONDS,
        LATE_RECONCILIATION_RETENTION_SECONDS,
        MOCK_GENERATION_ERROR_RATE,
        MOCK_GENERATION_STEP_SECONDS,
        MOCK_VIDEOS,
        get_state_store,
    )
    from auth import sign_output_url
    from billing_service import settle_run_refund
    from generation_scheduler import (
        GenerationAccount,
        GenerationScheduler,
        GenerationTask,
        load_generation_accounts,
    )
    from jimeng_account_pool import JimengAccountPoolService
    from dreamina_capabilities import generation_allows_parallel, task_media_kind
    from jimeng_cli import (
        JimengCliComplianceConfirmationRequired,
        JimengCliConcurrencyLimited,
        JimengCliError,
        JimengCliGenerationFailed,
        JimengCliResult,
        JimengCliSubmissionUncertain,
        JimengCliTaskPending,
        JimengCliTaskUpdate,
        LEGACY_COMPATIBLE_TASK_TYPES,
        generate_media,
        media_extensions,
        resume_dreamina_video,
        validate_generation_request,
        cli_public_status,
    )
    from event_bus import user_topic
    from legacy_mock_worker import simulate_mock_video_generation
    from runtime_state import (
        agent_run_idempotency,
        agent_runs,
        shots_db,
        uploaded_references,
        event_bus,
    )
    from schemas import *  # noqa: F401,F403
    from schemas import (
        AgentOfficialQueueInfo,
        AgentQueueInfo,
        AgentRun,
        Shot,
        UploadedReference,
    )
    from settings_service import load_agent_settings
    from state_store import RecordNotFoundError

logger = logging.getLogger("dreamina_backend")

def agent_run_storage_payload(run: AgentRun) -> dict[str, Any]:
    return jsonable_encoder(
        run,
        exclude={"queue", "officialQueue", "upstreamOfficialQueue"},
    )


def sign_run_payload_urls(run_payload: Dict[str, Any]) -> Dict[str, Any]:
    """Return a copy of a run payload whose output links can be opened.

    Output files need a signed link. The stored payload can hold raw paths
    (finalize_single_run copies the shot's raw videoUrl), so realtime events
    sign them the same way the REST reads do.
    """
    payload = dict(run_payload)
    if "finalVideoUrl" in payload:
        payload["finalVideoUrl"] = sign_output_url(payload.get("finalVideoUrl"))
    scenes = payload.get("scenes")
    if isinstance(scenes, list):
        signed_scenes = []
        for scene in scenes:
            if isinstance(scene, dict):
                scene = dict(scene)
                if "videoUrl" in scene:
                    scene["videoUrl"] = sign_output_url(scene.get("videoUrl"))
                if isinstance(scene.get("mediaUrls"), list):
                    scene["mediaUrls"] = [
                        signed_url
                        for url in scene["mediaUrls"]
                        if (signed_url := sign_output_url(url))
                    ]
            signed_scenes.append(scene)
        payload["scenes"] = signed_scenes
    return payload


def publish_run_event(run_payload: Dict[str, Any]) -> None:
    """Push a run snapshot to the owner's realtime stream (best effort)."""
    try:
        user_id = str(run_payload.get("userId") or "")
        if not user_id:
            return
        event_bus.publish(
            user_topic(user_id),
            {"type": "agent_run", "run": sign_run_payload_urls(run_payload)},
        )
    except Exception:
        logger.warning("Failed to publish agent run event", exc_info=True)


def persist_agent_run(run: AgentRun) -> bool:
    store = get_state_store()
    try:
        store.get_user(user_id=run.userId)
    except RecordNotFoundError:
        logger.warning("Skipping persistence for run %s because user %s is missing", run.id, run.userId)
        return False
    payload = agent_run_storage_payload(run)
    store.upsert_agent_run(payload)
    publish_run_event(payload)
    return True


def persist_shot(shot: Shot, run_id: Optional[str] = None) -> None:
    payload = jsonable_encoder(shot)
    if run_id:
        payload["runId"] = run_id
    get_state_store().upsert_shot(payload, default_run_id=run_id)


def persist_runtime_state(run: AgentRun) -> None:
    if not persist_agent_run(run):
        return
    scene_ids = {scene.id for scene in run.scenes}
    for shot_id in scene_ids:
        shot = shots_db.get(shot_id)
        if shot:
            persist_shot(shot, run.id)


def persist_uploaded_reference(reference: UploadedReference) -> None:
    get_state_store().upsert_uploaded_reference(jsonable_encoder(reference))


def cleanup_orphaned_references(
    *,
    user_id: Optional[str] = None,
    grace_seconds: Optional[float] = None,
    now: Optional[float] = None,
) -> int:
    """Delete uploaded references that no generation task references anymore.

    A reference is orphaned once it appears in no agent run payload at all
    (any run status counts, because failed/cancelled tasks can be restored as
    drafts). Uploads younger than the grace period are always kept, so a
    composer draft that has not been submitted yet is never swept.

    Returns the number of references removed.
    """
    store = get_state_store()
    referenced_ids = store.list_referenced_upload_ids()
    grace = (
        app_config.REFERENCE_CLEANUP_GRACE_SECONDS
        if grace_seconds is None
        else max(0.0, float(grace_seconds))
    )
    cutoff = (time.time() if now is None else float(now)) - grace
    removed = 0
    for record in store.list_uploaded_references(user_id=user_id):
        reference_id = record["id"]
        if reference_id in referenced_ids:
            continue
        created_at = float(record.get("createdAt") or 0.0)
        if created_at >= cutoff:
            continue
        if not store.delete_uploaded_reference(reference_id):
            continue
        uploaded_references.pop(reference_id, None)
        material_path = Path(record.get("path") or "")
        try:
            if material_path.is_file():
                material_path.unlink()
        except OSError:
            logger.warning(
                "Failed to remove orphaned reference file %s", material_path, exc_info=True
            )
        removed += 1
    if removed:
        scope = f" for user {user_id}" if user_id else ""
        logger.info("Cleaned %d orphaned reference(s)%s", removed, scope)
    return removed


async def reference_cleanup_worker() -> None:
    """Periodically sweep orphaned references across all users."""
    interval = app_config.REFERENCE_CLEANUP_INTERVAL_SECONDS
    while True:
        await asyncio.sleep(interval)
        try:
            await asyncio.to_thread(cleanup_orphaned_references)
        except Exception:
            logger.warning("Orphaned reference cleanup sweep failed", exc_info=True)


def load_agent_run_from_store(run_id: str) -> Optional[AgentRun]:
    try:
        payload = get_state_store().get_agent_run(run_id)
    except RecordNotFoundError:
        return None
    run = AgentRun(**payload)
    if run.creationMode != "single":
        return None
    agent_runs[run.id] = run
    if run.idempotencyKey:
        agent_run_idempotency[f"{run.userId}:{run.idempotencyKey}"] = run.id
    for shot_payload in get_state_store().list_shots(run_id=run.id):
        shot = Shot(**shot_payload)
        shots_db[shot.id] = shot
    return run


def restore_persistent_state() -> None:
    store = get_state_store()
    persisted_runs_by_id = {
        payload["id"]: payload
        for payload in store.list_agent_runs(limit=500)
    }
    for payload in store.list_agent_runs_for_recovery():
        persisted_runs_by_id[payload["id"]] = payload
    persisted_runs = list(persisted_runs_by_id.values())
    persisted_shots = store.list_shots()
    persisted_references = store.list_uploaded_references()

    agent_runs.clear()
    shots_db.clear()
    uploaded_references.clear()
    agent_run_idempotency.clear()

    for payload in persisted_runs:
        run = AgentRun(**payload)
        if run.creationMode != "single":
            continue
        agent_runs[run.id] = run
        if run.idempotencyKey:
            agent_run_idempotency[f"{run.userId}:{run.idempotencyKey}"] = run.id
    for payload in persisted_shots:
        shot = Shot(**payload)
        shots_db[shot.id] = shot
    for payload in persisted_references:
        reference = UploadedReference(**payload)
        if Path(reference.path).is_file():
            uploaded_references[reference.id] = reference

    logger.info(
        "Restored %s run(s), %s shot(s), and %s upload reference(s) from SQLite.",
        len(agent_runs),
        len(shots_db),
        len(uploaded_references),
    )


def release_stale_generation_leases() -> int:
    released = get_state_store().release_stale_jimeng_account_leases()
    if released:
        logger.warning(
            "Released %s stale Jimeng account lease(s): %s",
            len(released),
            ", ".join(
                f"{lease['runId']}/{lease['sceneId']}"
                for lease in released
            ),
        )
    return len(released)


def recover_late_downloaded_runs() -> int:
    recovered = 0
    for run in agent_runs.values():
        if run.status not in {"failed", "reconciling"} or not run.scenes:
            continue
        media_kind = run_media_kind(run)
        allowed_extensions = media_extensions(media_kind)
        scene_recoveries: List[tuple[Shot, List[Path]]] = []
        recoverable = True
        for scene in run.scenes:
            shot = shots_db.get(scene.id)
            if not shot:
                recoverable = False
                break
            if shot.status == "completed" and shot.videoUrl:
                continue
            scene_dir = app_config.OUTPUTS_DIR / run.id / scene.id
            candidates = sorted(
                path
                for path in scene_dir.glob("**/*")
                if path.is_file() and path.suffix.lower() in allowed_extensions
            ) if scene_dir.is_dir() else []
            if not candidates:
                recoverable = False
                break
            scene_recoveries.append((shot, candidates))
        if not recoverable:
            continue
        for shot, media_paths in scene_recoveries:
            media_urls = [
                url
                for path in media_paths
                if (url := local_path_to_output_url(path))
            ]
            shot.status = "completed"
            shot.progress = 100
            shot.mediaType = media_kind
            shot.mediaUrls = media_urls
            shot.videoUrl = media_urls[0] if media_urls else None
            shot.error = None
            shot.externalStatus = "success"
            shot.externalReconciliationState = "completed"
        run.status = "generating"
        run.stage = "result_ready"
        run.progress = 96
        run.error = None
        run.updatedAt = time.time()
        sync_run_from_shots(run)
        persist_runtime_state(run)
        recovered += 1
        logger.warning(
            "Recovered late downloaded output for previously failed run %s; existing refund remains intact.",
            run.id,
        )
    return recovered


async def resume_persistent_tasks() -> None:
    generation_tasks: List[GenerationTask] = []
    finalization_runs: List[AgentRun] = []
    for run in agent_runs.values():
        if run.creationMode != "single" or len(run.scenes) != 1:
            continue
        if (
            run.status in {"queued", "generating"}
            and run.scenes
            and generation_run_remaining_seconds(run) <= 0
        ):
            expire_generation_run(run)
            continue
        if run.status == "failed":
            maybe_refund_failed_run(run)
            continue
        if run.scenes:
            sync_run_from_shots(run)
            if run.status == "failed":
                maybe_refund_failed_run(run)
                continue
            if run.status != "completed" and all(
                scene.status == "completed" for scene in run.scenes
            ):
                finalization_runs.append(run)
                continue
        if run.status not in {"queued", "generating"} or not run.scenes:
            continue
        run.status = "queued"
        run.stage = "jimeng_queued"
        for scene in run.scenes:
            shot = shots_db.get(scene.id)
            if not shot or shot.status in {"completed", "failed"}:
                continue
            shot.status = "waiting"
            shot.progress = 0
            generation_tasks.append(
                GenerationTask(
                    run_id=run.id,
                    scene_id=scene.id,
                    owner_id=run.userId,
                    requires_official=task_requires_official_cli(run_task_type(run)),
                    bypass_queue=run_allows_parallel(run),
                )
            )
        persist_runtime_state(run)

    if generation_tasks:
        await generation_scheduler.submit_many(generation_tasks)
    for run in finalization_runs:
        await finalize_single_run(run)
    if generation_tasks or finalization_runs:
        logger.info(
            "Resumed %s generation task(s) and %s finalization task(s).",
            len(generation_tasks),
            len(finalization_runs),
        )

def normalize_jimeng_model(model: str) -> str:
    normalized = (model or "").strip()
    normalized = JIMENG_MODEL_ALIASES.get(normalized, normalized)
    if normalized not in SUPPORTED_JIMENG_MODELS:
        raise HTTPException(status_code=400, detail="不支持的即梦模型")
    return normalized


def assert_generation_request_supported(model: str, has_references: bool) -> None:
    try:
        validate_generation_request(model, has_references)
    except JimengCliError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

def agent_settings_to_public(settings: AgentSettings) -> AgentSettingsPublic:
    cli_status = cli_public_status()
    jimeng_model = JIMENG_MODEL_ALIASES.get(settings.jimengModel, settings.jimengModel)
    if jimeng_model not in SUPPORTED_JIMENG_MODELS:
        jimeng_model = "seedance2.0fast"
    return AgentSettingsPublic(
        jimengMode=settings.jimengMode,
        jimengApiUrl=settings.jimengApiUrl,
        jimengModel=jimeng_model,
        jimengRegion=settings.jimengRegion,
        jimengCliAvailable=cli_status["available"],
        jimengTokenPoolConfigured=cli_status["tokenPoolConfigured"],
        updatedAt=settings.updatedAt,
    )

def format_time(seconds: int) -> str:
    minutes = seconds // 60
    remaining_seconds = seconds % 60
    return f"{minutes}:{remaining_seconds:02d}"


def clean_reference_label(name: str, index: int) -> str:
    file_name = (name or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    label = Path(file_name).stem.strip()
    generic_labels = {"", "image", "img", "photo", "picture", "reference", "ref", "upload"}
    if label.lower() in generic_labels or label.lower().startswith("ref-"):
        return f"参考图人物{index}"
    return label


def build_reference_slots(
    image_ids: List[str],
    image_names: List[str],
    image_roles: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    slots = []
    for index, _ in enumerate(image_ids, start=1):
        explicit_role = (image_roles[index - 1] if image_roles and index - 1 < len(image_roles) else "").strip()
        raw_name = image_names[index - 1] if index - 1 < len(image_names) else ""
        slot = f"@image_file_{index}"
        label = explicit_role or clean_reference_label(raw_name, index)
        slots.append({"index": index, "slot": slot, "label": label})
    return slots


def format_reference_slot_pairs(slots: List[Dict[str, Any]]) -> str:
    return "、".join(f"{item['label']}{item['slot']}" for item in slots)


def resolve_reference_mentions(prompt: str, slots: List[Dict[str, Any]]) -> str:
    """Translate user-facing @names into the image slots expected by Jimeng."""
    updated = prompt
    for item in sorted(slots, key=lambda entry: len(str(entry["label"])), reverse=True):
        label = str(item["label"]).strip()
        slot = str(item["slot"])
        if not label:
            continue
        pattern = re.compile(rf"@{re.escape(label)}(?![\w])")
        updated = pattern.sub(lambda _match: f"{label}{slot}", updated)
    return updated


def sync_run_from_shots(run: AgentRun, *, persist: bool = True) -> AgentRun:
    if not run.scenes:
        return run

    synced_scenes = []
    for scene in run.scenes:
        shot = shots_db.get(scene.id)
        if shot:
            scene.status = backend_status_to_agent_status(shot.status)
            scene.progress = shot.progress
            scene.videoUrl = sign_output_url(shot.videoUrl)
            scene.mediaType = shot.mediaType or "video"
            scene.mediaUrls = [
                signed_url
                for url in (shot.mediaUrls or [])
                if (signed_url := sign_output_url(url))
            ]
            scene.error = shot.error
            scene.attempts = shot.attempts
            scene.accountId = shot.accountId
            scene.officialQueue = (
                AgentOfficialQueueInfo(
                    submitId=shot.externalTaskId,
                    status=shot.externalStatus or "querying",
                    tasksAhead=shot.externalQueueAhead,
                    position=shot.externalQueuePosition,
                    total=shot.externalQueueTotal,
                    estimatedWaitSeconds=shot.externalEstimatedWaitSeconds,
                    updatedAt=shot.externalQueueUpdatedAt,
                )
                if shot.externalTaskId
                else None
            )
        synced_scenes.append(scene)

    run.scenes = synced_scenes
    if run.status in {"queued", "generating", "reconciling", "completed", "failed"}:
        total_progress = sum(scene.progress for scene in run.scenes)
        scene_progress = round(total_progress / max(len(run.scenes), 1))
        run.progress = min(95, 20 + round(scene_progress * 0.75))
        if any(scene.status == "generating" for scene in run.scenes):
            run.stage = "jimeng_generating"
        if all(scene.status in {"completed", "failed"} for scene in run.scenes):
            failed_scenes = [scene for scene in run.scenes if scene.status == "failed"]
            if failed_scenes:
                run.status = "failed"
                run.stage = "failed"
                run.finalVideoUrl = None
                failure_reason = next(
                    (scene.error for scene in failed_scenes if scene.error),
                    "即梦官方未返回详细失败原因",
                )
                failure_label = "图片" if run_media_kind(run) == "image" else "视频"
                run.error = f"{failure_label}生成失败：{failure_reason}"
            elif run.status == "completed":
                # Synchronization runs on every read; keep terminal state idempotent.
                run.stage = "completed"
                run.progress = 100
            elif run.status == "failed":
                # Assembly and delivery failures can happen after every scene
                # completed successfully; do not reopen them as assembly work.
                run.stage = "failed"
            else:
                run.status = "generating"
                run.stage = "result_ready"
                run.progress = 96
    run.finalVideoUrl = sign_output_url(run.finalVideoUrl)
    if persist:
        run.updatedAt = time.time()
        agent_runs[run.id] = run
        persist_runtime_state(run)
    return run

def backend_status_to_agent_status(status: str) -> str:
    return {
        "idle": "queued",
        "waiting": "queued",
        "generating": "generating",
        "reconciling": "reconciling",
        "completed": "completed",
        "failed": "failed",
    }.get(status, status)

def run_task_type(run: AgentRun) -> str:
    """Effective official task type; legacy records are inferred."""
    return run.taskType or ("multimodal2video" if run.imageIds else "text2video")


def run_allows_parallel(run: AgentRun) -> bool:
    model = JIMENG_MODEL_ALIASES.get(run.jimengModel, run.jimengModel)
    return generation_allows_parallel(run_task_type(run), model)


def task_requires_official_cli(task_type: str) -> bool:
    """Whether only the official dreamina CLI can execute this task type."""
    return task_type not in LEGACY_COMPATIBLE_TASK_TYPES


def assert_account_pool_supports_task_type(task_type: str) -> None:
    """Fail fast at submission when no account can ever run this task type.

    Official-CLI-only tasks would otherwise sit in the queue until the run
    deadline expires, or historically fail with a misleading generic error
    even though the admin UI showed the (legacy) account as logged in.
    """
    settings = load_agent_settings()
    if settings.jimengMode == "mock":
        return
    if not task_requires_official_cli(task_type):
        return
    status = cli_public_status()
    if not status["officialCliAvailable"]:
        raise HTTPException(
            status_code=503,
            detail="服务器未安装官方 dreamina CLI，无法执行该任务类型，请联系管理员安装官方 CLI",
        )
    if not jimeng_account_pool.has_account_for_task(requires_official=True):
        raise HTTPException(
            status_code=503,
            detail=(
                "该任务类型需要官方 dreamina CLI 授权。当前没有已完成官方授权的即梦账号，"
                "请管理员在后台【即梦账号】页对账号执行“官方 CLI 授权”后再提交"
            ),
        )


def run_media_kind(run: AgentRun) -> str:
    return task_media_kind(run_task_type(run))


def _resolve_reference_paths(run: AgentRun, reference_ids: List[str]) -> List[Path]:
    paths = []
    for reference_id in reference_ids:
        reference = uploaded_references.get(reference_id)
        if reference and reference.userId == run.userId:
            paths.append(Path(reference.path))
    return paths


def get_run_reference_paths(run: AgentRun) -> List[Path]:
    return _resolve_reference_paths(run, run.imageIds)


def get_run_reference_media(run: AgentRun) -> tuple[List[Path], List[Path], List[Path]]:
    return (
        _resolve_reference_paths(run, run.imageIds),
        _resolve_reference_paths(run, run.videoIds),
        _resolve_reference_paths(run, run.audioIds),
    )


def local_path_to_output_url(path: Path) -> Optional[str]:
    try:
        relative_path = path.resolve().relative_to(app_config.OUTPUTS_DIR.resolve())
    except ValueError:
        return None
    encoded_path = "/".join(quote(part) for part in relative_path.parts)
    return f"/api/outputs/{encoded_path}"


async def finalize_single_run(run: AgentRun) -> None:
    """Finalize the single persisted scene; no multi-clip assembly exists."""
    if len(run.scenes) != 1 or run.scenes[0].status != "completed":
        return
    shot = shots_db.get(run.scenes[0].id)
    if not shot or not shot.videoUrl:
        return
    if run.status == "completed" and run.finalVideoUrl:
        return
    run.finalVideoUrl = shot.videoUrl
    run.status = "completed"
    run.stage = "completed"
    run.progress = 100
    run.error = None
    run.updatedAt = time.time()
    persist_runtime_state(run)

def generation_error_detail(exc: Exception) -> str:
    """Keep original upstream context for the admin task view and persisted audit."""
    parts = [str(exc)]
    for attribute in ("detail", "reason"):
        value = getattr(exc, attribute, None)
        if value and str(value) not in "\n".join(parts):
            parts.append(str(value))
    result = getattr(exc, "result", None)
    if result is not None:
        parts.append(json.dumps(result, ensure_ascii=False, default=str))
    return "\n".join(parts)


def is_retryable_generation_error(exc: Exception) -> bool:
    if isinstance(exc, JimengCliComplianceConfirmationRequired):
        return False
    if isinstance(exc, JimengCliConcurrencyLimited):
        return True
    if isinstance(exc, JimengCliTaskPending):
        return True
    if isinstance(exc, JimengCliSubmissionUncertain):
        return False
    if isinstance(exc, JimengCliGenerationFailed):
        return (
            exc.retry_with_new_submission
            or getattr(exc, "retry_with_same_submission", False)
        )
    if not isinstance(exc, (JimengCliError, TimeoutError, httpx.TimeoutException, httpx.NetworkError)):
        return False
    message = str(exc).lower()
    retryable_markers = (
        "429",
        "rate limit",
        "too many",
        "exceedconcurrencylimit",
        "ret=1310",
        "concurrency",
        "timeout",
        "timed out",
        "temporarily",
        "connection",
        "502",
        "503",
        "504",
        "并发",
        "超时",
    )
    return any(marker in message for marker in retryable_markers)


def maybe_refund_failed_run(run: AgentRun) -> None:
    if run.status != "failed":
        return
    released_leases = get_state_store().release_jimeng_account_leases_for_run(run.id)
    if released_leases:
        logger.info(
            "Released %s Jimeng account lease(s) for terminal run %s.",
            released_leases,
            run.id,
        )
    if (
        run.stage == "manual_reconciliation"
        or not run.creditChargedAt
        or run.creditRefundedAt
        or run.creditCost <= 0
    ):
        return
    settle_run_refund(
        run,
        run.creditCost,
        f"最终视频未交付自动全额退回：{run.id}",
    )


def cancel_queued_generation_run(run: AgentRun) -> bool:
    """Cancel a run still waiting for a studio account and refund its charge."""
    if run.status != "queued":
        return False
    if not generation_scheduler.cancel_run(run.id):
        return False
    for scene in run.scenes:
        shot = shots_db.get(scene.id)
        if not shot or shot.status in {"completed", "failed"}:
            continue
        shot.status = "failed"
        shot.progress = 0
        shot.error = "用户已取消排队生成"
        shot.externalStatus = "cancelled"
        shot.externalQueueAhead = None
        shot.externalQueuePosition = None
        shot.externalQueueTotal = None
        shot.externalEstimatedWaitSeconds = None
    run.status = "failed"
    run.stage = "cancelled"
    run.progress = 0
    run.error = "用户已取消排队生成"
    sync_run_from_shots(run, persist=False)
    # Refund while the run is temporarily marked failed; the refund service
    # records the charge reversal atomically, then expose a distinct cancelled
    # terminal state to the client.
    maybe_refund_failed_run(run)
    run.status = "cancelled"
    run.stage = "cancelled"
    run.updatedAt = time.time()
    persist_runtime_state(run)
    return True


def generation_run_remaining_seconds(run: AgentRun, *, now: Optional[float] = None) -> float:
    # A run may wait in the studio queue indefinitely. The delivery deadline
    # starts once an account begins processing it, so upstream queue latency
    # cannot expire a paid task before it has started.
    if run.status == "queued":
        return float(GENERATION_RUN_TIMEOUT_SECONDS)
    started_at = run.generationStartedAt or run.creditChargedAt or run.createdAt
    elapsed = (time.time() if now is None else now) - started_at
    return max(float(GENERATION_RUN_TIMEOUT_SECONDS) - elapsed, 0.0)


LATE_RECONCILIATION_TERMINAL_STATES = {"completed", "failed", "expired"}


def is_timeout_failure(run: AgentRun, shot: Shot) -> bool:
    message = f"{run.error or ''} {shot.error or ''}"
    # Matches both the legacy "视频生成超过…" and the generic "…生成超过…" text.
    return "生成超过" in message and "分钟" in message


def should_reconcile_late_shot(run: AgentRun, shot: Shot) -> bool:
    if not shot.externalTaskId or shot.status == "completed":
        return False
    state = (shot.externalReconciliationState or "").strip().lower()
    if state in LATE_RECONCILIATION_TERMINAL_STATES:
        return False
    return state == "pending" or (not state and is_timeout_failure(run, shot))


def expire_generation_run(run: AgentRun, *, now: Optional[float] = None) -> bool:
    if run.status in {"completed", "failed", "reconciling"}:
        return False
    expired_at = time.time() if now is None else now
    timeout_minutes = max(1, round(GENERATION_RUN_TIMEOUT_SECONDS / 60))
    media_label = "图片" if run_media_kind(run) == "image" else "视频"
    reason = f"{media_label}生成超过 {timeout_minutes} 分钟，任务已自动终止"
    incomplete_shots = [
        shot
        for scene in run.scenes
        if (shot := shots_db.get(scene.id)) and shot.status not in {"completed", "failed"}
    ]
    if not incomplete_shots:
        return False
    can_reconcile = bool(incomplete_shots) and all(
        shot.externalTaskId and not shot.externalSubmissionUncertain
        for shot in incomplete_shots
    )
    changed = bool(incomplete_shots)
    for scene in run.scenes:
        shot = shots_db.get(scene.id)
        if not shot or shot.status in {"completed", "failed"}:
            continue
        if can_reconcile:
            shot.status = "reconciling"
            shot.progress = max(shot.progress, 5)
            shot.error = None
            shot.externalReconciliationState = "pending"
        else:
            shot.status = "failed"
            shot.progress = 0
            shot.error = reason
            shot.externalStatus = "failed"
            shot.externalQueueAhead = None
            shot.externalQueuePosition = None
            shot.externalQueueTotal = None
            shot.externalEstimatedWaitSeconds = None
        shot.externalQueueUpdatedAt = expired_at

    run.status = "failed"
    run.stage = "failed"
    run.progress = 95
    run.error = reason
    run.updatedAt = expired_at
    sync_run_from_shots(run, persist=False)
    run.status = "failed"
    run.stage = "failed"
    run.progress = 95
    run.error = reason
    run.updatedAt = expired_at
    persist_runtime_state(run)
    maybe_refund_failed_run(run)
    if can_reconcile:
        run.status = "reconciling"
        run.stage = "late_reconciliation"
        run.progress = 95
        run.error = (
            f"{media_label}生成超过 {timeout_minutes} 分钟，积分已自动退回；"
            "即梦官方任务仍在后台处理中，成功后将自动恢复结果"
        )
        run.updatedAt = expired_at
        sync_run_from_shots(run)
    if changed:
        logger.warning(
            "Generation run %s exceeded %s seconds (late_reconciliation=%s).",
            run.id,
            GENERATION_RUN_TIMEOUT_SECONDS,
            can_reconcile,
        )
    return changed


def estimate_official_queue_wait_seconds(
    *,
    previous_position: Optional[int],
    previous_updated_at: Optional[float],
    current_position: Optional[int],
    current_updated_at: float,
) -> Optional[int]:
    if (
        previous_position is None
        or previous_updated_at is None
        or current_position is None
        or current_position >= previous_position
    ):
        return None
    elapsed_seconds = current_updated_at - previous_updated_at
    if elapsed_seconds < 1:
        return None
    tasks_per_second = (previous_position - current_position) / elapsed_seconds
    if tasks_per_second <= 0:
        return None
    return max(0, int(round(current_position / tasks_per_second)))


def apply_dreamina_result_to_shot(
    shot: Shot,
    result: JimengCliResult,
    scene_output_dir: Path,
    media_kind: str = "video",
) -> None:
    if result.submit_id:
        shot.externalTaskId = result.submit_id
    shot.externalStatus = "success"
    shot.externalReconciliationState = "completed"
    shot.externalQueueAhead = None
    shot.externalQueuePosition = None
    shot.externalQueueTotal = None
    shot.externalEstimatedWaitSeconds = None
    shot.externalQueueUpdatedAt = time.time()
    allowed_extensions = media_extensions(media_kind)
    local_media_urls: List[str] = []
    for file_value in result.files:
        candidate = Path(file_value).expanduser()
        if not candidate.is_absolute():
            candidate = scene_output_dir / candidate
        if candidate.is_file() and candidate.suffix.lower() in allowed_extensions:
            local_url = local_path_to_output_url(candidate)
            if local_url and local_url not in local_media_urls:
                local_media_urls.append(local_url)
    remote_media_urls = [url for url in (result.media_urls or []) if url]
    if not remote_media_urls and result.video_url:
        remote_media_urls = [result.video_url]
    media_urls = local_media_urls or remote_media_urls
    shot.mediaType = media_kind
    shot.mediaUrls = media_urls
    shot.videoUrl = media_urls[0] if media_urls else None
    shot.progress = 100
    shot.status = "completed"
    shot.error = None


def late_reconciliation_candidates(*, now: Optional[float] = None) -> List[tuple[AgentRun, Shot]]:
    checked_at = time.time() if now is None else now
    candidates: List[tuple[AgentRun, Shot]] = []
    for run in agent_runs.values():
        if run.status not in {"failed", "reconciling"} or not run.scenes:
            continue
        run_candidates: List[Shot] = []
        fully_recoverable = True
        for scene in run.scenes:
            shot = shots_db.get(scene.id)
            if not shot:
                fully_recoverable = False
                break
            if shot.status == "completed" and shot.videoUrl:
                continue
            if should_reconcile_late_shot(run, shot):
                run_candidates.append(shot)
                continue
            fully_recoverable = False
            break
        if not fully_recoverable or not run_candidates:
            continue
        reconciliation_started_at = run.creditRefundedAt or run.updatedAt or run.createdAt
        if checked_at - reconciliation_started_at > LATE_RECONCILIATION_RETENTION_SECONDS:
            for shot in run_candidates:
                shot.status = "failed"
                shot.externalReconciliationState = "expired"
                shot.externalStatus = "failed"
                shot.error = "即梦官方任务超过后台回收期限，未能取得生成结果"
            run.status = "failed"
            run.stage = "failed"
            run.error = "即梦官方任务超过后台回收期限，未能取得生成结果"
            run.updatedAt = checked_at
            sync_run_from_shots(run)
            continue
        candidates.extend((run, shot) for shot in run_candidates)
        if len(candidates) >= LATE_RECONCILIATION_BATCH_SIZE:
            break
    return candidates[:LATE_RECONCILIATION_BATCH_SIZE]


def late_reconciliation_account(shot: Shot) -> Optional[GenerationAccount]:
    accounts = jimeng_account_pool.runtime_accounts()
    if shot.accountId:
        matched = next((account for account in accounts if account.id == shot.accountId), None)
        if matched:
            return matched
    return accounts[0] if len(accounts) == 1 else None


def fail_late_reconciliation_run(
    run: AgentRun,
    failed_shot: Shot,
    reason: str,
    *,
    reconciliation_state: str,
) -> None:
    for scene in run.scenes:
        shot = shots_db.get(scene.id)
        if not shot or shot.status == "completed":
            continue
        shot.status = "failed"
        shot.progress = 0
        shot.externalQueueAhead = None
        shot.externalQueuePosition = None
        shot.externalQueueTotal = None
        shot.externalEstimatedWaitSeconds = None
        shot.externalQueueUpdatedAt = time.time()
        if shot.id == failed_shot.id:
            shot.externalStatus = "failed"
            shot.externalReconciliationState = reconciliation_state
            shot.error = reason
        else:
            shot.externalReconciliationState = "expired"
            shot.error = "同一任务的其他生成记录未能回收，已停止后台追踪"
    run.status = "failed"
    run.stage = "failed"
    run.error = reason
    run.updatedAt = time.time()
    sync_run_from_shots(run)


async def reconcile_late_official_results() -> int:
    recovered = 0
    for run, shot in late_reconciliation_candidates():
        account = late_reconciliation_account(shot)
        if not account:
            logger.warning(
                "Late reconciliation for scene %s is waiting for its original account %s.",
                shot.id,
                shot.accountId,
            )
            continue
        shot.status = "reconciling"
        shot.error = None
        shot.externalReconciliationState = "pending"
        run.status = "reconciling"
        run.stage = "late_reconciliation"
        run.error = "积分已退回；正在后台回收即梦官方生成结果"
        run.updatedAt = time.time()
        persist_runtime_state(run)

        def record_late_update(update: JimengCliTaskUpdate) -> None:
            updated_at = time.time()
            shot.externalTaskId = update.submit_id
            shot.externalStatus = update.status
            if update.queue_info:
                shot.externalQueueAhead = update.queue_info.tasks_ahead
                shot.externalQueuePosition = update.queue_info.position
                shot.externalQueueTotal = update.queue_info.total
                shot.externalEstimatedWaitSeconds = update.queue_info.estimated_wait_seconds
            shot.externalQueueUpdatedAt = updated_at
            persist_shot(shot, run.id)
            run.updatedAt = updated_at
            persist_agent_run(run)

        scene_output_dir = app_config.OUTPUTS_DIR / run.id / shot.id
        try:
            result = await resume_dreamina_video(
                submit_id=shot.externalTaskId or "",
                output_dir=scene_output_dir,
                public_root=app_config.OUTPUTS_DIR,
                public_url_prefix="/api/outputs",
                command_override=account.command,
                env_overrides=account.env,
                on_update=record_late_update,
                timeout_seconds=LATE_RECONCILIATION_QUERY_TIMEOUT_SECONDS,
                media_kind=run_media_kind(run),
            )
        except JimengCliTaskPending:
            persist_runtime_state(run)
            continue
        except JimengCliGenerationFailed as exc:
            fail_late_reconciliation_run(
                run,
                shot,
                str(exc),
                reconciliation_state="failed",
            )
            logger.warning("Late reconciliation failed for scene %s: %s", shot.id, exc)
            continue
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Late reconciliation query failed for scene %s; will retry: %s", shot.id, exc)
            persist_runtime_state(run)
            continue

        apply_dreamina_result_to_shot(shot, result, scene_output_dir, run_media_kind(run))
        if all(
            (current := shots_db.get(scene.id))
            and current.status == "completed"
            and current.videoUrl
            for scene in run.scenes
        ):
            run.status = "generating"
            run.stage = "result_ready"
            run.error = None
            run.updatedAt = time.time()
        sync_run_from_shots(run)
        await finalize_single_run(run)
        recovered += 1
        logger.warning(
            "Recovered late official result for run %s scene %s; existing refund remains intact.",
            run.id,
            shot.id,
        )
    return recovered


async def late_result_reconciliation_worker() -> None:
    while True:
        try:
            await reconcile_late_official_results()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Late official result reconciliation pass failed")
        await asyncio.sleep(LATE_RECONCILIATION_INTERVAL_SECONDS)


async def _execute_generation_task(task: GenerationTask, account: GenerationAccount) -> None:
    run = agent_runs.get(task.run_id)
    shot = shots_db.get(task.scene_id)
    if not run or not shot:
        raise RuntimeError(f"Generation task state is missing: {task.run_id}/{task.scene_id}")
    if shot.status in {"completed", "failed"}:
        return

    scene = next((item for item in run.scenes if item.id == task.scene_id), None)
    if not scene:
        raise RuntimeError(f"Scene is missing from Agent run: {task.scene_id}")

    remaining_run_seconds = generation_run_remaining_seconds(run)
    if remaining_run_seconds <= 0:
        expire_generation_run(run)
        return
    # Track ownership for the full delivery deadline. Only ordinary video
    # tasks occupy the serial account slot; parallel models keep independent
    # leases while their official results are being queried.
    command_timeout_seconds = max(1, int(remaining_run_seconds))

    settings = load_agent_settings()
    task_type = run_task_type(run)
    media_kind = task_media_kind(task_type)
    image_paths, video_paths, audio_paths = get_run_reference_media(run)
    shot.status = "generating"
    shot.progress = 5
    shot.error = None
    shot.attempts = task.attempt
    shot.accountId = account.id
    run.status = "generating"
    run.stage = "jimeng_generating"
    if not run.generationStartedAt:
        run.generationStartedAt = time.time()
    run.error = None
    run.updatedAt = time.time()
    sync_run_from_shots(run)

    if settings.jimengMode == "mock":
        await simulate_mock_video_generation(
            shot.id,
            shots_db=shots_db,
            mock_videos=MOCK_VIDEOS,
            step_seconds=MOCK_GENERATION_STEP_SECONDS,
            error_rate=MOCK_GENERATION_ERROR_RATE,
            logger=logger,
        )
        if shot.status != "completed":
            raise JimengCliError(shot.error or "Mock video generation failed")
    elif settings.jimengMode == "cli":
        reference_instruction = ""
        if task_type == "multimodal2video" and image_paths:
            slots = build_reference_slots(
                run.imageIds[: len(image_paths)],
                run.imageNames,
                run.imageRoles,
            )
            slot_pairs = format_reference_slot_pairs(slots)
            reference_instruction = (
                f"使用参考图片 {slot_pairs} 保持角色与场景一致。"
                "每次出现人物姓名或角色称呼时，后面必须立刻紧接对应 @image_file_N。"
            )
        scene_output_dir = app_config.OUTPUTS_DIR / run.id / scene.id

        def record_external_update(update: JimengCliTaskUpdate) -> None:
            queue_updated_at = time.time()
            shot.externalTaskId = update.submit_id
            shot.externalStatus = update.status
            shot.externalSubmissionUncertain = False
            if update.queue_info:
                observed_estimate = estimate_official_queue_wait_seconds(
                    previous_position=shot.externalQueuePosition,
                    previous_updated_at=shot.externalQueueUpdatedAt,
                    current_position=update.queue_info.position,
                    current_updated_at=queue_updated_at,
                )
                shot.externalQueueAhead = update.queue_info.tasks_ahead
                shot.externalQueuePosition = update.queue_info.position
                shot.externalQueueTotal = update.queue_info.total
                shot.externalEstimatedWaitSeconds = (
                    update.queue_info.estimated_wait_seconds
                    if update.queue_info.estimated_wait_seconds is not None
                    else observed_estimate
                    if observed_estimate is not None
                    else shot.externalEstimatedWaitSeconds
                )
            shot.externalQueueUpdatedAt = queue_updated_at
            persist_shot(shot, run.id)
            if update.status in {"pending", "processing", "querying", "running", "queued", "queueing"}:
                run.status = "generating"
                run.stage = "jimeng_waiting_external"
                run.updatedAt = time.time()
                persist_agent_run(run)

        if shot.externalTaskId:
            result = await resume_dreamina_video(
                submit_id=shot.externalTaskId,
                output_dir=scene_output_dir,
                public_root=app_config.OUTPUTS_DIR,
                public_url_prefix="/api/outputs",
                command_override=account.command,
                env_overrides=account.env,
                on_update=record_external_update,
                timeout_seconds=command_timeout_seconds,
                media_kind=media_kind,
            )
        else:
            def record_external_task(submit_id: str) -> None:
                shot.externalTaskId = submit_id
                shot.externalStatus = "querying"
                shot.externalSubmissionUncertain = False
                persist_shot(shot, run.id)

            result = await generate_media(
                task_type=task_type,
                prompt=f"{reference_instruction}{scene.prompt}",
                model=run.jimengModel or (settings.jimengModel if media_kind == "video" else ""),
                ratio=run.ratio,
                resolution=run.resolution,
                duration=scene.duration if media_kind == "video" else None,
                generate_num=run.generateNum,
                width=run.width,
                height=run.height,
                image_paths=image_paths,
                video_paths=video_paths,
                audio_paths=audio_paths,
                transition_prompts=run.transitionPrompts,
                transition_durations=run.transitionDurations,
                region=settings.jimengRegion,
                output_dir=scene_output_dir,
                public_root=app_config.OUTPUTS_DIR,
                public_url_prefix="/api/outputs",
                cli_backend=account.backend,
                command_override=account.command,
                env_overrides=account.env,
                on_submit=record_external_task,
                on_update=record_external_update,
                timeout_seconds=command_timeout_seconds,
            )
        apply_dreamina_result_to_shot(shot, result, scene_output_dir, media_kind)
    else:
        raise RuntimeError(f"不支持的即梦接入模式：{settings.jimengMode}")

    sync_run_from_shots(run)
    await finalize_single_run(run)
    maybe_refund_failed_run(run)
    logger.info(
        "Jimeng scene %s completed on account %s (attempt %s).",
        scene.id,
        account.id,
        task.attempt,
    )


async def execute_generation_task(task: GenerationTask, account: GenerationAccount) -> None:
    """Execute one scene under a persistent per-account lease.

    Ordinary video tasks share one account slot across processes; parallel
    models keep independent leases without consuming it. Both lanes retain
    duplicate-scene protection and expire after a crashed worker.
    """
    run = agent_runs.get(task.run_id)
    shot = shots_db.get(task.scene_id)
    if not run or not shot:
        raise RuntimeError(f"Generation task state is missing: {task.run_id}/{task.scene_id}")
    if run.status in {"completed", "failed"} or shot.status in {"completed", "failed"}:
        if run.status in {"completed", "failed"}:
            get_state_store().release_jimeng_account_leases_for_run(run.id)
        return
    # Check the post-dispatch delivery deadline before trying to acquire an
    # account lease. A task that is still in the studio queue intentionally has
    # no deadline; once dispatched, an occupied account must not requeue it
    # forever without reaching the timeout guard or refund path.
    if generation_run_remaining_seconds(run) <= 0:
        expire_generation_run(run)
        return

    try:
        get_state_store().get_jimeng_account(account.id)
    except RecordNotFoundError:
        await _execute_generation_task(task, account)
        return

    lease_id = f"jimeng-lease-{secrets.token_hex(12)}"
    lease = get_state_store().acquire_jimeng_account_lease(
        lease_id=lease_id,
        account_id=account.id,
        run_id=task.run_id,
        scene_id=task.scene_id,
        max_concurrency=1,
        bypass_queue=run_allows_parallel(run),
        ttl_seconds=max(GENERATION_RUN_TIMEOUT_SECONDS + 300, 900),
    )
    if lease is None:
        raise JimengCliConcurrencyLimited("该即梦账号已由另一个执行进程占用")
    active_lease_id = str(lease["id"])
    get_state_store().update_jimeng_account(
        account.id,
        {"lastUsedAt": time.time(), "lastError": None},
    )
    try:
        await _execute_generation_task(task, account)
    finally:
        get_state_store().release_jimeng_account_lease(active_lease_id)


async def handle_generation_failure(
    task: GenerationTask,
    account: GenerationAccount,
    exc: Exception,
    will_retry: bool,
) -> None:
    run = agent_runs.get(task.run_id)
    shot = shots_db.get(task.scene_id)
    if not run or not shot:
        return
    if isinstance(exc, JimengCliConcurrencyLimited):
        shot.status = "waiting"
        shot.progress = 0
        shot.attempts = task.attempt
        shot.accountId = account.id
        shot.externalTaskId = None
        shot.externalStatus = None
        shot.externalQueueAhead = None
        shot.externalQueuePosition = None
        shot.externalQueueTotal = None
        shot.externalEstimatedWaitSeconds = None
        shot.externalQueueUpdatedAt = None
        shot.externalSubmissionUncertain = False
        shot.error = None
        sync_run_from_shots(run)
        run.status = "queued"
        run.stage = "jimeng_queued"
        run.error = None
        run.updatedAt = time.time()
        persist_runtime_state(run)
        logger.info(
            "Jimeng account %s reached its upstream concurrency limit; scene %s returned to the studio queue.",
            account.id,
            task.scene_id,
        )
        return
    if isinstance(exc, JimengCliTaskPending):
        if generation_run_remaining_seconds(run) <= 0:
            expire_generation_run(run)
            return
        shot.status = "waiting"
        shot.progress = max(shot.progress, 5)
        shot.attempts = task.attempt
        shot.accountId = account.id
        shot.externalTaskId = exc.submit_id
        shot.externalStatus = exc.status
        if exc.queue_info:
            shot.externalQueueAhead = exc.queue_info.tasks_ahead
            shot.externalQueuePosition = exc.queue_info.position
            shot.externalQueueTotal = exc.queue_info.total
            shot.externalEstimatedWaitSeconds = exc.queue_info.estimated_wait_seconds
        shot.externalQueueUpdatedAt = time.time()
        shot.error = generation_error_detail(exc)
        sync_run_from_shots(run)
        run.status = "generating"
        run.stage = "jimeng_waiting_external"
        run.error = None
        run.updatedAt = time.time()
        persist_runtime_state(run)
        logger.info(
            "Jimeng scene %s remains pending upstream; the same task will be queried again.",
            task.scene_id,
        )
        return
    if isinstance(exc, JimengCliSubmissionUncertain):
        shot.status = "waiting"
        shot.progress = max(shot.progress, 5)
        shot.attempts = task.attempt
        shot.accountId = account.id
        shot.externalSubmissionUncertain = True
        shot.externalStatus = "submission_uncertain"
        shot.error = generation_error_detail(exc)
        sync_run_from_shots(run)
        run.status = "failed"
        run.stage = "manual_reconciliation"
        run.error = generation_error_detail(exc)
        run.updatedAt = time.time()
        persist_runtime_state(run)
        logger.error(
            "Jimeng scene %s has an uncertain submission and requires manual reconciliation.",
            task.scene_id,
        )
        return
    shot.progress = 0
    shot.attempts = task.attempt
    shot.accountId = account.id
    shot.error = generation_error_detail(exc)
    if will_retry:
        if isinstance(exc, JimengCliGenerationFailed):
            retry_with_replacement = exc.retry_with_new_submission or (
                getattr(exc, "retry_with_same_submission", False)
                and task.attempt >= 2
            )
            if retry_with_replacement:
                shot.externalTaskId = None
                shot.externalStatus = "retrying"
                shot.externalQueueAhead = None
                shot.externalQueuePosition = None
                shot.externalQueueTotal = None
                shot.externalEstimatedWaitSeconds = None
                shot.externalQueueUpdatedAt = time.time()
                shot.externalSubmissionUncertain = False
            elif getattr(exc, "retry_with_same_submission", False):
                shot.externalStatus = "verifying_failure"
                shot.externalQueueUpdatedAt = time.time()
        shot.status = "waiting"
        run.status = "generating"
        run.stage = "jimeng_retrying"
    else:
        shot.status = "failed"
    run.updatedAt = time.time()
    sync_run_from_shots(run)
    maybe_refund_failed_run(run)
    logger.warning(
        "Jimeng scene %s failed on account %s (attempt %s, retry=%s): %s",
        task.scene_id,
        account.id,
        task.attempt,
        will_retry,
        exc,
    )


configured_generation_accounts = load_generation_accounts()
jimeng_account_pool = JimengAccountPoolService(
    store_factory=get_state_store,
    accounts_dir=JIMENG_ACCOUNTS_DIR,
    configured_accounts=configured_generation_accounts,
    login_headless=JIMENG_LOGIN_HEADLESS,
    login_timeout_seconds=JIMENG_LOGIN_TIMEOUT_SECONDS,
)


def is_generation_account_available(account: GenerationAccount) -> bool:
    return jimeng_account_pool.is_available(
        account.id,
        allow_mock=load_agent_settings().jimengMode == "mock",
    )


def can_account_run_generation_task(task: GenerationTask, account: GenerationAccount) -> bool:
    return jimeng_account_pool.can_run_task(
        account.id,
        requires_official=bool(task.requires_official),
        allow_mock=load_agent_settings().jimengMode == "mock",
    )


generation_scheduler = GenerationScheduler(
    accounts=configured_generation_accounts,
    executor=execute_generation_task,
    failure_handler=handle_generation_failure,
    retry_predicate=is_retryable_generation_error,
    max_pending=GENERATION_MAX_PENDING,
    max_attempts=GENERATION_MAX_ATTEMPTS,
    retry_base_seconds=GENERATION_RETRY_BASE_SECONDS,
    estimated_task_seconds=GENERATION_ESTIMATED_TASK_SECONDS,
    availability_predicate=is_generation_account_available,
    task_availability_predicate=can_account_run_generation_task,
)


OFFICIAL_QUEUE_TERMINAL_STATUSES = {
    "success",
    "done",
    "completed",
    "fail",
    "failed",
    "error",
}


def live_official_queues(run: AgentRun) -> List[AgentOfficialQueueInfo]:
    if run.status in {"completed", "failed"}:
        return []
    return [
        scene.officialQueue
        for scene in run.scenes
        if scene.officialQueue
        and scene.officialQueue.status not in OFFICIAL_QUEUE_TERMINAL_STATUSES
    ]


def summarize_official_queues(
    queues: Iterable[AgentOfficialQueueInfo],
    *,
    phase: str = "jimeng_official",
    source: str = "jimeng_cli",
) -> Optional[AgentQueueInfo]:
    official_queues = list(queues)
    if not official_queues:
        return None

    ahead_values = [
        queue.tasksAhead for queue in official_queues if queue.tasksAhead is not None
    ]
    position_values = [
        queue.position for queue in official_queues if queue.position is not None
    ]
    total_values = [queue.total for queue in official_queues if queue.total is not None]
    eta_values = [
        queue.estimatedWaitSeconds
        for queue in official_queues
        if queue.estimatedWaitSeconds is not None
    ]
    updated_values = [queue.updatedAt for queue in official_queues if queue.updatedAt]
    queued_count = sum(
        1
        for queue in official_queues
        if (
            (queue.tasksAhead is not None and queue.tasksAhead > 0)
            or queue.status in {"queued", "queueing", "pending", "querying"}
        )
    )
    return AgentQueueInfo(
        phase=phase,
        source=source,
        status="queued" if queued_count else "processing",
        position=min(position_values) if position_values else None,
        total=max(total_values) if total_values else None,
        tasksAhead=min(ahead_values) if ahead_values else None,
        furthestTasksAhead=max(ahead_values) if ahead_values else None,
        runQueued=queued_count,
        runActive=len(official_queues) - queued_count,
        concurrency=None,
        estimatedWaitSeconds=max(eta_values) if eta_values else None,
        estimatedTaskSeconds=None,
        updatedAt=max(updated_values) if updated_values else time.time(),
    )


def agent_run_with_queue_info(run: AgentRun) -> AgentRun:
    synced_run = sync_run_from_shots(run.model_copy(deep=True), persist=False)
    official_queue_info = summarize_official_queues(
        live_official_queues(synced_run)
    )

    details = generation_scheduler.queue_details(synced_run.id)
    phase = "direct_submission" if run_allows_parallel(synced_run) else "video_generation"

    queue_info = None
    if details is not None:
        if details["runActive"] > 0:
            queue_status = "processing"
        elif details["runQueued"] > 0:
            queue_status = "submitting" if phase == "direct_submission" else "queued"
        else:
            queue_status = "retrying"
        queue_info = AgentQueueInfo(
            phase=phase,
            status=queue_status,
            **details,
        )

    upstream_official_queue_info = None
    if (
        phase == "video_generation"
        and details is not None
        and details["runQueued"] > 0
        and official_queue_info is None
    ):
        upstream_queues: List[AgentOfficialQueueInfo] = []
        for active_run_id in generation_scheduler.active_run_ids(serial_only=True):
            if active_run_id == synced_run.id:
                continue
            active_run = agent_runs.get(active_run_id)
            if not active_run:
                continue
            synced_active_run = sync_run_from_shots(
                active_run.model_copy(deep=True),
                persist=False,
            )
            upstream_queues.extend(live_official_queues(synced_active_run))
        upstream_official_queue_info = summarize_official_queues(
            upstream_queues,
            phase="jimeng_official_upstream",
            source="jimeng_cli_upstream",
        )

    return synced_run.model_copy(
        update={
            "queue": queue_info or official_queue_info,
            "officialQueue": official_queue_info,
            "upstreamOfficialQueue": upstream_official_queue_info,
        }
    )
