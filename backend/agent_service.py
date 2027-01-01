"""Video generation domain: run persistence, scheduling, retries and reconciliation."""
import asyncio
import json
import logging
import re
import secrets
import shutil
import sqlite3
import time
from collections import OrderedDict
from contextlib import asynccontextmanager
from itertools import islice
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Union
from urllib.parse import quote, unquote, urlsplit

import httpx
from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder

try:
    from . import app_config, runtime_state
    from . import generation_timing
    from .runtime_state import run_state_lock
    from .performance import finish_before_cancel, run_blocking
    from .app_config import (
        GENERATION_ESTIMATED_TASK_SECONDS,
        LATE_RECONCILIATION_BATCH_SIZE,
        LATE_RECONCILIATION_INTERVAL_SECONDS,
        PROVIDER_RECOVERY_INTERVAL_SECONDS,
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
    from .auth import sign_output_url, sign_run_preview_url
    from .billing_service import create_credit_transaction, refund_matches_original_debit, settle_run_refund
    from .generation_scheduler import (
        GenerationAccount,
        GenerationScheduler,
        GenerationTask,
        account_provider,
        load_generation_accounts,
    )
    from .jimeng_account_pool import JimengAccountInUse, JimengAccountPoolService
    from .dreamina_capabilities import (
        ARK_PROVIDER,
        ZEXI_PROVIDER,
        COMFYUI_PROVIDER,
        JIMENG_PROVIDER,
        MINIMAX_PROVIDER,
        NOVEL_PROVIDER,
        NOVEL_VIDEO_MODELS,
        generation_allows_parallel,
        provider_for_model,
        task_media_kind,
    )
    from .generation_providers import PROVIDER_GENERATING_STAGES, PROVIDER_LABELS, PROVIDER_QUEUED_STAGES
    from .provider_errors import ExternalProviderError
    from .provider_submission import ProviderCredentialsChanged, poll_headers
    from .provider_media import is_mp4
    from . import ark_provider, comfy_provider, minimax_provider, novel_provider, provider_health
    from . import zexi_provider, zexi_settings
    from .generation_errors import hide_run_faults
    from .jimeng_cli import (
        JimengAccountLeaseBusy,
        JimengAccountUnavailable,
        JimengCliComplianceConfirmationRequired,
        JimengCliConcurrencyLimited,
        JimengCliError,
        JimengCliGenerationFailed,
        JimengCliOfficialLoginRequired,
        JimengCliResult,
        JimengCliSpawnError,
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
    from .roles import is_admin_role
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
    from .state_store import PLAN_RUN_KEY, RecordNotFoundError, upload_digest, upload_file_available
    from . import account_service
except ImportError:  # pragma: no cover - flat layout fallback
    import app_config, runtime_state
    import generation_timing
    from runtime_state import run_state_lock
    from performance import finish_before_cancel, run_blocking
    from app_config import (
        GENERATION_ESTIMATED_TASK_SECONDS,
        LATE_RECONCILIATION_BATCH_SIZE,
        LATE_RECONCILIATION_INTERVAL_SECONDS,
        PROVIDER_RECOVERY_INTERVAL_SECONDS,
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
    from auth import sign_output_url, sign_run_preview_url
    from billing_service import create_credit_transaction, refund_matches_original_debit, settle_run_refund
    from generation_scheduler import (
        GenerationAccount,
        GenerationScheduler,
        GenerationTask,
        account_provider,
        load_generation_accounts,
    )
    from jimeng_account_pool import JimengAccountInUse, JimengAccountPoolService
    from dreamina_capabilities import (
        ARK_PROVIDER,
        ZEXI_PROVIDER,
        COMFYUI_PROVIDER,
        JIMENG_PROVIDER,
        MINIMAX_PROVIDER,
        NOVEL_PROVIDER,
        NOVEL_VIDEO_MODELS,
        generation_allows_parallel,
        provider_for_model,
        task_media_kind,
    )
    from generation_providers import PROVIDER_GENERATING_STAGES, PROVIDER_LABELS, PROVIDER_QUEUED_STAGES
    from provider_errors import ExternalProviderError
    from provider_submission import ProviderCredentialsChanged, poll_headers
    import ark_provider
    import zexi_provider
    import zexi_settings
    import comfy_provider
    import provider_health
    from generation_errors import hide_run_faults
    import minimax_provider
    import novel_provider
    from provider_media import is_mp4
    from jimeng_cli import (
        JimengAccountLeaseBusy,
        JimengAccountUnavailable,
        JimengCliComplianceConfirmationRequired,
        JimengCliConcurrencyLimited,
        JimengCliError,
        JimengCliGenerationFailed,
        JimengCliOfficialLoginRequired,
        JimengCliResult,
        JimengCliSpawnError,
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
    from roles import is_admin_role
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
    from state_store import PLAN_RUN_KEY, RecordNotFoundError, upload_digest, upload_file_available
    import account_service

logger = logging.getLogger("dreamina_backend")

def agent_run_storage_payload(run: AgentRun) -> dict[str, Any]:
    return jsonable_encoder(
        run,
        exclude={"queue", "officialQueue", "upstreamOfficialQueue", "autoRetry", "previewUrl"},
    )


def sign_run_payload_urls(run_payload: Dict[str, Any]) -> Dict[str, Any]:
    """Return a copy of a run payload whose output links can be opened.

    Output files need a signed link. The stored payload can hold raw paths
    (finalize_single_run copies the shot's raw videoUrl), so realtime events
    sign them the same way the REST reads do.
    """
    payload = dict(run_payload)
    payload.pop("previewUrl", None)
    if payload.get("stage") == "result_ready":
        # The database keeps the files for recovery, but an unverified
        # checkpoint must never grant a download through the event stream.
        payload["finalVideoUrl"] = None
        payload["scenes"] = [
            dict(scene, videoUrl=None, mediaUrls=[]) for scene in (payload.get("scenes") or [])
        ]
        return payload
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
    if payload.get("status") == "completed":
        scenes = payload.get("scenes") or []
        first = scenes[0] if scenes and isinstance(scenes[0], dict) else {}
        if cover := sign_run_preview_url(
            payload.get("mediaType"), payload.get("finalVideoUrl"), first.get("videoUrl"), first.get("mediaUrls") or [],
        ):
            payload["previewUrl"] = cover
    return payload


def publish_run_event(run_payload: Dict[str, Any]) -> None:
    """Push a run snapshot to the owner's realtime stream (best effort)."""
    try:
        user_id = str(run_payload.get("userId") or "")
        if not user_id:
            return
        event_bus.publish(
            user_topic(user_id),
            {"type": "agent_run", "run": hide_run_faults(sign_run_payload_urls(run_payload))},
        )
    except Exception:
        logger.warning("Failed to publish agent run event", exc_info=True)



def _publish_studio_plan_settled(payload: Dict[str, Any], previous_status: Optional[str]) -> None:
    status = payload.get("status")
    if previous_status == status or status not in {"completed", "failed", "cancelled"}:
        return
    if (
        status == "failed" and payload.get("creditChargedAt") and payload.get("creditCost", 0) > 0
        and not payload.get("creditRefundedAt") and payload.get("stage") != "manual_reconciliation"
    ):
        return  # The refund path wakes the dispatcher after the credits are available.
    key = payload.get("idempotencyKey") or ""
    prefix, _, suffix = key.partition(":")
    action_id, _, _ = suffix.partition(":")
    if prefix in {"studio-plan", "studio-single"} and action_id:
        event_bus.publish("studio-plan-terminal", {"actionId": action_id})


def _trim_terminal_run_cache() -> None:
    # A crash after refund but before the reconciling transition leaves
    # "failed" orders with outstanding receipts. These are still live work.
    protected = set(generation_scheduler.active_run_ids())
    for run in list(agent_runs.values()):
        if run.status == "failed" and any(
            (shot := shots_db.get(scene.id)) and should_reconcile_late_shot(run, shot)
            for scene in run.scenes
        ):
            protected.add(run.id)
    runtime_state.evict_terminal_run_cache(protected_run_ids=protected)


def persist_agent_run(run: AgentRun) -> bool:
    store = get_state_store()
    try:
        store.get_user(user_id=run.userId)
    except RecordNotFoundError:
        logger.warning("Skipping persistence for run %s because user %s is missing", run.id, run.userId)
        return False
    payload = agent_run_storage_payload(run)
    with store.transaction() as connection:
        previous_status = account_service.stored_run_status(connection, payload["id"])
        store.upsert_agent_run(payload, connection=connection)
        notice = account_service.run_transition_notification(store, connection, payload, previous_status)
    _publish_committed_snapshot(payload, previous_status, notice)
    if payload.get("status") not in runtime_state.ACTIVE_CACHE_RUN_STATUSES:
        _trim_terminal_run_cache()
    return True


def _publish_committed_snapshot(payload, previous_status, notice):
    # Nothing after COMMIT can turn an accepted result into a provider
    # failure. A disconnected subscriber must not suppress other notices.
    for publish, args in (
        (publish_run_event, (payload,)),
        (_publish_studio_plan_settled, (payload, previous_status)),
        (account_service.publish_created, (notice,)),
    ):
        try:
            publish(*args)
        except Exception:
            logger.exception("Could not publish a committed update for run %s.", payload["id"])


def shot_storage_payload(shot: Shot) -> dict[str, Any]:
    payload = jsonable_encoder(shot)
    if shot.novelPreparedNode:
        payload["novelPreparedNode"] = shot.novelPreparedNode
    if shot.novelNodeReceipt:
        payload["novelNodeReceipt"] = shot.novelNodeReceipt.model_dump(exclude_none=True)
    if shot.novelFollowSourceVideo:
        payload["novelFollowSourceVideo"] = True
    if shot.providerCredentialId:
        payload.update(
            providerCredentialId=shot.providerCredentialId,
            providerPausedAt=shot.providerPausedAt,
            providerPausedSeconds=shot.providerPausedSeconds,
        )
    if shot.sourceTaskRef:
        payload.update(sourceTaskRef=shot.sourceTaskRef, sourceAccountId=shot.sourceAccountId)
    if shot.sourceMediaDigest:
        payload["sourceMediaDigest"] = shot.sourceMediaDigest
    if shot.receivedMediaDigests:
        payload["receivedMediaDigests"] = list(shot.receivedMediaDigests)
    if shot.receivedMediaUnverified:
        payload["receivedMediaUnverified"] = True
    return payload


def persist_shot(shot: Shot, run_id: Optional[str] = None) -> None:
    payload = shot_storage_payload(shot)
    if run_id:
        payload["runId"] = run_id
    get_state_store().upsert_shot(payload, default_run_id=run_id)


def persist_runtime_state(run: AgentRun) -> None:
    _persist_snapshot(*_runtime_snapshot(run))


def _runtime_snapshot(run):
    return agent_run_storage_payload(run), [
        {**shot_storage_payload(shots_db[scene.id]), 'runId': run.id}
        for scene in run.scenes if scene.id in shots_db
    ]


def _persist_snapshot(payload, shots, *, expected_run=None):
    with run_state_lock(payload['id']):
        if expected_run is not None and agent_runs.get(payload['id']) is not expected_run:
            return False
        if expected_run is not None and payload['status'] == "reconciling" and expected_run.status != "reconciling":
            return False  # A manual stop won the race with an in-flight poll.
        if not _write_runtime_snapshot(payload, shots):
            return False
    if payload.get('status') not in runtime_state.ACTIVE_CACHE_RUN_STATUSES:
        _trim_terminal_run_cache()
    return True


def _write_runtime_snapshot(payload, shots):
    store = get_state_store()
    with store.transaction() as connection:
        try:
            store.get_user(user_id=payload['userId'], connection=connection)
        except RecordNotFoundError:
            logger.warning('Skipping persistence for run %s: user missing', payload['id'])
            return False
        previous_status = account_service.stored_run_status(connection, payload['id'])
        store.upsert_agent_run(payload, connection=connection)
        for shot in shots:
            store.upsert_shot(shot, connection=connection)
        if payload["status"] == "failed" and payload.get("stage") == "manual_reconciliation":
            # Startup checks abandoned leases before marking a lost receipt
            # terminal. Only this order is now ineligible for execution. The
            # charge stays pending manual review, but the account slot is free.
            store.release_jimeng_account_leases_for_run(payload["id"], connection=connection)
        notice = account_service.run_transition_notification(store, connection, payload, previous_status)
    _publish_committed_snapshot(payload, previous_status, notice)
    return True


async def sync_run_from_shots_async(run):
    sync_run_from_shots(run, persist=False)
    run.updatedAt = time.time()
    agent_runs[run.id] = run
    await persist_runtime_state_async(run)


async def persist_runtime_state_async(run):
    # Snapshot on the owning loop, then pass independent payloads to the writer.
    await run_blocking('generation_persist', _persist_snapshot, *_runtime_snapshot(run), expected_run=run)


def persist_uploaded_reference(reference: UploadedReference) -> None:
    get_state_store().upsert_uploaded_reference(jsonable_encoder(reference))


def cleanup_orphaned_references(
    *,
    user_id: Optional[str] = None,
    grace_seconds: Optional[float] = None,
    now: Optional[float] = None,
    generated_without_grace: bool = False,
) -> int:
    """Delete uploaded references that no generation task references anymore.

    A reference is orphaned once it appears in no agent run payload at all
    (any run status counts, because failed/cancelled tasks can be restored as
    drafts). Uploads younger than the grace period are always kept, so a
    composer draft that has not been submitted yet is never swept.

    ``generated_without_grace`` (used when an upload hits a quota) also
    removes young AI 导演 generated references: they are never composer
    drafts, and an unfinished plan that generated them already keeps them.

    Returns the number of references removed.
    """
    grace = (
        app_config.REFERENCE_CLEANUP_GRACE_SECONDS
        if grace_seconds is None
        else max(0.0, float(grace_seconds))
    )
    cutoff = (time.time() if now is None else float(now)) - grace
    removed = get_state_store().detach_unused_uploads(
        user_id=user_id, cutoff=cutoff, generated_without_grace=generated_without_grace,
    )
    if removed:
        remove_detached_uploads(removed)
        scope = f" for user {user_id}" if user_id else ""
        logger.info("Detached %d orphaned reference(s)%s", len(removed), scope)
    return len(removed)


def remove_detached_uploads(records: List[Dict[str, Any]]) -> None:
    """A stale database path must never authorize unlinking a different file."""
    try:
        from . import media_thumbs
    except ImportError:  # pragma: no cover - flat layout fallback
        import media_thumbs

    root = app_config.UPLOADS_DIR.resolve()
    for record in records:
        reference_id, owner = record["id"], record["userId"]
        uploaded_references.pop(reference_id, None)
        path = Path(record["path"])
        owner_dir = root / owner
        try:
            if (not owner or not reference_id or owner_dir.parent != root or owner_dir.resolve() != owner_dir
                    or path.stem != reference_id or path.parent.resolve() != owner_dir
                    or path.is_symlink() or path.resolve().parent != owner_dir):
                logger.warning("Skipped unsafe upload path while cleaning reference %s", reference_id)
                continue
            path.unlink(missing_ok=True)
            media_thumbs.remove_upload_thumbnail(owner, reference_id)
        except (OSError, RuntimeError):
            logger.warning("Could not remove detached reference %s", reference_id, exc_info=True)


async def reference_cleanup_worker() -> None:
    """Periodically sweep orphaned references across all users."""
    interval = app_config.REFERENCE_CLEANUP_INTERVAL_SECONDS
    while True:
        await asyncio.sleep(interval)
        try:
            await asyncio.to_thread(cleanup_orphaned_references)
            try:
                from .upload_service import cleanup_staging_files
            except ImportError:
                from upload_service import cleanup_staging_files
            await asyncio.to_thread(cleanup_staging_files)
        except Exception:
            logger.warning("Orphaned reference cleanup sweep failed", exc_info=True)


def load_agent_run_from_store(run_id: str) -> Optional[AgentRun]:
    # Serialize the read and cache publication with deletion and late results.
    # Build every shot first: a failed read must not publish an incomplete run.
    with run_state_lock(run_id):
        store = get_state_store()
        try:
            payload = store.get_agent_run(run_id)
        except RecordNotFoundError:
            return None
        run = AgentRun(**payload)
        if run.creationMode != "single":
            return None
        shots = [Shot(**row) for row in store.list_shots(run_id=run.id)]
        shots_db.update({shot.id: shot for shot in shots})
        agent_runs[run.id] = run
        if run.idempotencyKey:
            agent_run_idempotency[run.userId, run.idempotencyKey] = run.id
        if run.status not in runtime_state.ACTIVE_CACHE_RUN_STATUSES:
            _trim_terminal_run_cache()
        return run


def restore_persistent_state() -> None:
    _late_poll_order.clear()
    store = get_state_store()
    persisted_runs_by_id = {
        payload["id"]: payload
        for payload in store.list_agent_runs(limit=runtime_state.MAX_CACHED_TERMINAL_RUNS)
    }
    for payload in store.list_agent_runs_for_recovery():
        persisted_runs_by_id[payload["id"]] = payload
    persisted_runs = list(persisted_runs_by_id.values())
    persisted_shots = store.list_shots_for_runs(list(persisted_runs_by_id))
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
            agent_run_idempotency[run.userId, run.idempotencyKey] = run.id
    for payload in persisted_shots:
        shot = Shot(**payload)
        shots_db[shot.id] = shot
    for payload in persisted_references:
        reference = UploadedReference(**payload)
        if Path(reference.path).is_file():
            uploaded_references[reference.id] = reference

    _trim_terminal_run_cache()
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
    """Resume finalization only for outputs already confirmed in SQLite.

    CLI downloads can be incomplete, rejected, or from a mismatched query.
    Pending tasks without a committed result must query the original id.
    """
    recovered = 0
    for run in list(agent_runs.values()):
        if run.status != "reconciling" or not run.scenes:
            continue
        if all(
            (shot := shots_db.get(scene.id)) and shot.status == "completed" and shot.videoUrl
            for scene in run.scenes
        ):
            run.error = None
            sync_run_from_shots(run)
            recovered += 1
    return recovered


async def resume_persistent_tasks() -> None:
    generation_tasks: List[GenerationTask] = []
    finalization_runs: List[AgentRun] = []
    scheduled = generation_scheduler.scheduled_run_ids()
    owner_admin_cache: Dict[str, bool] = {}

    def _is_owner_admin(user_id: str) -> bool:
        if user_id not in owner_admin_cache:
            try:
                owner = get_state_store().get_user(user_id=user_id)
                owner_admin_cache[user_id] = is_admin_role(owner.get("role"))
            except RecordNotFoundError:
                owner_admin_cache[user_id] = False
        return owner_admin_cache[user_id]

    for run in list(agent_runs.values()):
        if run.creationMode != "single" or len(run.scenes) != 1 or run.id in scheduled:
            continue
        shot = shots_db.get(run.scenes[0].id)
        if (
            run.status in {"queued", "generating"} and shot
            and shot.externalSubmissionUncertain and not shot.externalTaskId
            and shot.status not in {"completed", "failed"}
        ):
            # A stop between launching a paid command and storing its id is
            # indistinguishable from a lost response. Never reissue it.
            await hold_uncertain_submission(run, shot, "服务中断时尚未取得生成任务编号，提交结果待人工核对")
            continue
        if run.status == "queued" and shot and shot.externalTaskId:
            # Older restarts also marked paid upstream submissions as queued.
            run.status = "generating"
        if shot and _is_download_checkpoint(run, shot):
            # Verify both saved identities and the completed file before
            # progress sync or an expiry decision can rewrite the receipt.
            finalization_runs.append(run)
            continue
        if (
            shot and run.status in {"queued", "generating"} and run_provider(run) == COMFYUI_PROVIDER
            and (run.generationStartedAt or shot.externalTaskId or run.status == "generating")
            and await run_blocking("worker_resume", _settle_local_result, run, shot)
        ):
            if run.stage == "result_ready":
                await _persist_received_result(run)
            continue
        if run.status == "generating" and shot and shot.externalTaskId:
            if shot.providerCredentialId:
                try:
                    await run_blocking("provider_credential", _check_provider_credential, run, shot)
                except ProviderCredentialsChanged as exc:
                    _pause_for_credentials(run, shot, exc)
            elif run_provider(run) in {ARK_PROVIDER, MINIMAX_PROVIDER, ZEXI_PROVIDER}:
                logger.warning("Legacy run %s predates provider credential binding. Its owner cannot be verified.", run.id)
        if (
            run.status in {"queued", "generating"}
            and run.scenes
            and generation_run_remaining_seconds(run) <= 0
        ):
            await run_blocking('generation_expire', expire_generation_run, run)
            continue
        if run.status == "failed":
            await run_blocking('generation_refund', maybe_refund_failed_run, run)
            continue
        if run.scenes:
            await sync_run_from_shots_async(run)
            if run.status == "failed":
                await run_blocking('generation_refund', maybe_refund_failed_run, run)
                continue
            if run.status != "completed" and all(
                scene.status == "completed" for scene in run.scenes
            ):
                finalization_runs.append(run)
                continue
        if run.status not in {"queued", "generating"} or not run.scenes:
            continue
        provider = run_provider(run)
        owner_is_admin = await run_blocking('generation_owner_role', _is_owner_admin, run.userId)
        for scene in run.scenes:
            shot = shots_db.get(scene.id)
            if not shot or shot.status in {"completed", "failed"}:
                continue
            shot.status = "waiting"
            if shot.externalTaskId:
                run.status = "generating"
                if not shot.providerPausedAt:
                    run.stage = PROVIDER_ACTIVE_STAGES.get(provider, (None, "jimeng_waiting_external"))[1]
                shot.progress = max(shot.progress, 5)
            else:
                run.status = "queued"
                run.stage = PROVIDER_QUEUED_STAGES.get(provider, "jimeng_queued")
                shot.progress = 0
            generation_tasks.append(
                GenerationTask(
                    run_id=run.id,
                    scene_id=scene.id,
                    owner_id=run.userId,
                    attempt=(
                        max(1, shot.attempts + int(shot.externalStatus == "retrying" and not shot.externalTaskId))
                        if provider == NOVEL_PROVIDER else 1
                    ),
                    requires_official=(
                        provider == JIMENG_PROVIDER
                        and task_requires_official_cli(run_task_type(run))
                    ),
                    bypass_queue=run_allows_parallel(run) or owner_is_admin,
                    bypass_concurrency=owner_is_admin and provider != COMFYUI_PROVIDER,
                    provider=provider,
                )
            )
        await persist_runtime_state_async(run)

    if generation_tasks:
        await generation_scheduler.submit_many(generation_tasks, restoring=True)
    for run in finalization_runs:
        await _resume_single_run(run, poll_missing=False)
    if generation_tasks or finalization_runs:
        logger.info(
            "Resumed %s generation task(s) and %s finalization task(s).",
            len(generation_tasks),
            len(finalization_runs),
        )

def run_provider(run: AgentRun) -> str:
    return provider_for_model(run.jimengModel)


# Stages an external provider may report while a shot is generating.
PROVIDER_ACTIVE_STAGES = {
    MINIMAX_PROVIDER: ("minimax_generating", "minimax_waiting_external"),
    ARK_PROVIDER: ("ark_generating", "ark_waiting_external"),
    ZEXI_PROVIDER: ("zexi_generating", "zexi_waiting_external"),
    COMFYUI_PROVIDER: ("local_generating", "local_waiting_worker"),
    NOVEL_PROVIDER: ("jimeng_generating", "jimeng_waiting_external"),
}


def novel_lane_account(pool_account_id: str) -> GenerationAccount:
    """Scheduler account of one pool account on the jimeng-novel lane.

    The jimeng-novel CLI keeps its own login inside the account's HOME, so
    every pool account is a second, independent account on the "novel" lane
    with its own concurrency; it never occupies the dreamina serial slot.
    """
    return GenerationAccount(
        id=novel_provider.lane_account_id(pool_account_id),
        backend=NOVEL_PROVIDER,
        max_concurrency=app_config.NOVEL_ACCOUNT_CONCURRENCY,
    )


def external_provider_accounts() -> List[GenerationAccount]:
    """Virtual accounts serving the provider queues (MiniMax, Ark, ComfyUI, jimeng-novel)."""
    accounts = [
        GenerationAccount(id="minimax", backend=MINIMAX_PROVIDER, max_concurrency=app_config.MINIMAX_MAX_CONCURRENCY),
        GenerationAccount(id="ark", backend=ARK_PROVIDER, max_concurrency=app_config.ARK_MAX_CONCURRENCY),
        GenerationAccount(id="zexi", backend=ZEXI_PROVIDER, max_concurrency=app_config.ZEXI_MAX_CONCURRENCY),
        GenerationAccount(id="comfy-local", backend=COMFYUI_PROVIDER, max_concurrency=1),
    ]
    accounts.extend(
        novel_lane_account(record["id"])
        for record in get_state_store().list_jimeng_accounts()
    )
    return accounts


def source_video_shot(source: AgentRun) -> Optional[Shot]:
    """An older terminal run can be evicted immediately after it was loaded."""
    if not source.scenes:
        return None
    shot_id = source.scenes[0].id
    cached = shots_db.get(shot_id)
    if cached is not None:
        return cached
    try:
        saved = get_state_store().get_shot(shot_id)
    except RecordNotFoundError:
        return None
    return Shot(**saved) if saved.get("runId") == source.id else None


def follow_up_source_shot(run: AgentRun) -> Optional[Shot]:
    """The finished shot a finalize / upscale run was created from."""
    source_id = getattr(run, "sourceRunId", None) or ""
    if not source_id:
        return None
    # Finished runs are not kept in memory after a restart: load on demand.
    source = agent_runs.get(source_id) or load_agent_run_from_store(source_id)
    if not source or source.userId != run.userId or not source.scenes:
        return None
    return source_video_shot(source)


def output_url_to_local_path(url: Optional[str]) -> Optional[Path]:
    """Local file of a stored ``/api/outputs/...`` URL (None when not local)."""
    path = urlsplit(url or "").path
    prefix = next((item for item in ("/api/outputs/", "/outputs/") if path.startswith(item)), None)
    if not prefix:
        return None
    root = app_config.OUTPUTS_DIR.resolve()
    candidate = (root / unquote(path[len(prefix):])).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return None
    return candidate if candidate.is_file() else None


def follow_up_video_path(source_id: Optional[str], shot: Optional[Shot]) -> Optional[Path]:
    """Never send a missing clip or a different run's output to the upscale provider."""
    if not source_id or not shot or shot.status != "completed":
        return None
    try:
        path = output_url_to_local_path(shot.videoUrl)
        root = app_config.OUTPUTS_DIR.resolve()
        folder = root / source_id
        if (
            path and folder.parent == root and folder.resolve() == folder
            and path.is_relative_to(folder) and path.suffix.lower() in media_extensions("video")
            and path.stat().st_size > 0
        ):
            return path
    except (ValueError, OSError, RuntimeError):
        pass
    return None


@asynccontextmanager
async def _verified_upscale_source(shot: Shot, source: Optional[Path]):
    """Keep every poll in this dispatch on the same verified bytes.

    The CLI may submit a new paid operation if the content changes. Keep
    staging outside outputs, where recovery looks for delivered videos.
    """
    try:
        from . import upload_service
    except ImportError:  # pragma: no cover - flat layout fallback
        import upload_service

    if shot.externalTaskId and not shot.sourceMediaDigest:
        raise novel_provider.ExternalTaskPending(shot.externalTaskId, "旧超分任务缺少原片校验记录，已暂停重新提交")
    staged = []

    def prepare():
        if not source:
            raise OSError("Missing source video")
        path, output = upload_service.create_staging_file(video_extension=source.suffix.lower())
        staged.append(path)
        with output:
            digest, _ = upload_service.fingerprint_video(source, output)
        if shot.sourceMediaDigest and digest != shot.sourceMediaDigest:
            raise OSError("Changed source video")
        staged[0] = upload_service.pin_upscale_path(path, shot.id, digest)
        return digest

    try:
        try:
            # Legacy unsent orders acquire this binding before the first CLI call.
            shot.sourceMediaDigest = await run_blocking("upscale_snapshot", prepare)
        except OSError as exc:
            if shot.externalTaskId:
                raise novel_provider.ExternalTaskPending(
                    shot.externalTaskId, "暂时无法核对超分原片，已保留任务编号并暂停重新提交",
                ) from exc
            raise ExternalProviderError("超分原片已变化或无法读取，本次未提交", code="SourceChanged") from exc
        yield staged[0]
    finally:
        if staged:
            try:
                await run_blocking("upscale_cleanup", upload_service.release_staging_file, staged[0])
            except OSError:
                logger.warning("Could not remove staged video for scene %s", shot.id, exc_info=True)


def normalize_default_video_model(model: str) -> str:
    """Admin default video model: a Jimeng model or a per-video MiniMax / Ark model."""
    normalized = JIMENG_MODEL_ALIASES.get((model or "").strip(), (model or "").strip())
    if provider_for_model(normalized) in {ARK_PROVIDER, MINIMAX_PROVIDER, ZEXI_PROVIDER} or normalized in NOVEL_VIDEO_MODELS:
        return normalized
    if provider_for_model(normalized) == COMFYUI_PROVIDER:
        raise HTTPException(status_code=400, detail="本地 Wan2.2 仅管理员可用，不能设为默认视频模型")
    return normalize_jimeng_model(normalized)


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
    if (
        jimeng_model not in SUPPORTED_JIMENG_MODELS
        and jimeng_model not in NOVEL_VIDEO_MODELS
        and provider_for_model(jimeng_model) not in {ARK_PROVIDER, MINIMAX_PROVIDER, ZEXI_PROVIDER}
    ):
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


_ASSET_EXTENSION_RE = re.compile(r"\.[a-z0-9]{2,5}$", re.IGNORECASE)


def asset_stem(name: str) -> str:
    text = str(name or "").strip()
    stem = _ASSET_EXTENSION_RE.sub("", text).strip()
    return stem or text


def unique_asset_role_name(name: str, taken: Iterable[str], max_length: int = 24) -> str:
    base = asset_stem(name)[:max_length].strip() or "参考图"
    taken_lower = {str(item).strip().casefold() for item in taken if str(item).strip()}
    if base.casefold() not in taken_lower:
        return base
    for index in range(2, 1000):
        suffix = f" {index}"
        candidate = f"{base[: max_length - len(suffix)].strip()}{suffix}"
        if candidate.casefold() not in taken_lower:
            return candidate
    return base


def _unique_default_role_name(index: int, taken_lower: Set[str]) -> str:
    for number in range(index + 1, 1000):
        candidate = f"图{number}"
        if candidate.casefold() not in taken_lower:
            return candidate
    for number in range(1, index + 1):
        candidate = f"图{number}"
        if candidate.casefold() not in taken_lower:
            return candidate
    return f"图{index + 1}"


def resolve_multimodal_image_roles(
    image_ids: Sequence[str],
    image_roles: Sequence[str] = (),
    *,
    reference_lookup: Optional[Dict[str, Any]] = None,
    max_length: int = 24,
) -> List[str]:
    """Resolve role names for multimodal reference images.

    Priority per image:
    1) explicitly supplied role name (duplicates rejected),
    2) asset library name when the reference belongs to the library,
    3) positional default name (图1, 图2, ...), avoiding collisions.
    """
    if not image_ids:
        if any(str(role or "").strip() for role in image_roles):
            raise ValueError("参考图名称数量不能超过参考图片数量")
        return []
    if len(image_roles) > len(image_ids):
        raise ValueError("参考图名称数量不能超过参考图片数量")

    lookup = uploaded_references if reference_lookup is None else reference_lookup
    resolved: List[str] = [""] * len(image_ids)
    taken_lower: Set[str] = set()

    # Pass 1: preserve explicitly provided names and reject explicit duplicates.
    for index in range(len(image_ids)):
        explicit = str(image_roles[index] if index < len(image_roles) else "").strip()
        if not explicit:
            continue
        normalized = explicit.casefold()
        if normalized in taken_lower:
            raise ValueError("参考图名称不可重复")
        resolved[index] = explicit
        taken_lower.add(normalized)

    # Pass 2: fill blanks that exist in the asset library with their library name.
    for index, image_id in enumerate(image_ids):
        if resolved[index]:
            continue
        reference = lookup.get(image_id)
        if not reference or not getattr(reference, "inLibrary", False):
            continue
        library_name = str(getattr(reference, "name", "") or "").strip()
        if not library_name or not asset_stem(library_name)[:max_length].strip():
            continue
        role = unique_asset_role_name(library_name, taken_lower, max_length=max_length)
        resolved[index] = role
        taken_lower.add(role.casefold())

    # Pass 3: fill remaining blanks with positional default names (图1, 图2, ...).
    for index in range(len(image_ids)):
        if resolved[index]:
            continue
        role = _unique_default_role_name(index, taken_lower)
        resolved[index] = role
        taken_lower.add(role.casefold())

    return resolved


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
    if not slots or "@" not in prompt:
        return prompt
    labels = {str(item["label"]).strip(): item["slot"] for item in slots if str(item["label"]).strip()}
    # Chinese prose does not need spaces after a mention. Match once, longest
    # first, without replacing a prefix of @图10 or reprocessing a slot.
    for index, item in enumerate(slots, 1):
        labels.setdefault(f"图{index}", item["slot"])
        labels.setdefault(f"图片{index}", item["slot"])
    names = "|".join(map(re.escape, sorted(labels, key=len, reverse=True)))
    pattern = re.compile(rf"@(?!image_file_[0-9]+)({names})(?![a-zA-Z0-9_])")
    return pattern.sub(lambda match: match[1] + labels[match[1]], prompt)


def sync_run_from_shots(run: AgentRun, *, persist: bool = True, shot_lookup=None) -> AgentRun:
    if not run.scenes:
        return run

    synced_scenes = []
    for scene in run.scenes:
        shot = (shots_db if shot_lookup is None else shot_lookup).get(scene.id)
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
            # A historical shot may have no error field while the stored run
            # or scene still contains the original upstream refusal.
            scene.error = shot.error or (scene.error if scene.status == "failed" else None)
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
        if (
            run.expectedGenerationSeconds is None
            and run.status in {"queued", "generating"}
            and generation_timing.uses_simulated_progress(run)
        ):
            run.expectedGenerationSeconds = generation_timing.expected_seconds_for_run(run)
        simulated_progress = generation_timing.run_progress(run)
        if simulated_progress is not None:
            # No provider reports a percentage; advance along the measured time.
            run.progress = simulated_progress
        else:
            total_progress = sum(scene.progress for scene in run.scenes)
            scene_progress = round(total_progress / max(len(run.scenes), 1))
            run.progress = min(95, 20 + round(scene_progress * 0.75))
        if any(scene.status == "generating" for scene in run.scenes):
            provider = run_provider(run)
            if provider == JIMENG_PROVIDER:
                run.stage = "jimeng_generating"
            elif run.stage not in PROVIDER_ACTIVE_STAGES.get(provider, ()):
                run.stage = PROVIDER_GENERATING_STAGES.get(provider, "jimeng_generating")
        if all(scene.status in {"completed", "failed"} for scene in run.scenes):
            failed_scenes = [scene for scene in run.scenes if scene.status == "failed"]
            if failed_scenes:
                run.status = "failed"
                if run.stage != "manual_refunded":
                    run.stage = "failed"
                run.finalVideoUrl = None
                failure_reason = next((scene.error for scene in failed_scenes if scene.error), None)
                failure_label = "图片" if run_media_kind(run) == "image" else "视频"
                if failure_reason or not run.error:
                    run.error = f"{failure_label}生成失败：{failure_reason or '即梦官方未返回详细失败原因'}"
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


def reference_file_available(reference: UploadedReference, *, verify_image: bool = False) -> bool:
    """Check the actual image before charging and again when the worker reads it."""
    if not verify_image or reference.contentSha256:
        return upload_file_available(reference.path, reference.sizeBytes, reference.contentSha256 if verify_image else None)
    if not upload_file_available(reference.path, reference.sizeBytes):
        return False
    try:
        digest = upload_digest(reference.path)
    except OSError:
        return False
    if not get_state_store().pin_upload_digest(reference.id, reference.userId, reference.path, digest):
        return False
    reference.contentSha256 = digest
    return True


def _resolve_reference_paths(run: AgentRun, reference_ids: List[str], kind: str) -> List[Path]:
    paths = []
    for reference_id in reference_ids:
        reference = uploaded_references.get(reference_id)
        if (not reference or reference.userId != run.userId or (reference.mediaType or "image") != kind
                or not reference_file_available(reference, verify_image=kind == "image")):
            # Dropping even one path shifts all subsequent labels and frames.
            raise ExternalProviderError("参考素材已失效或文件不完整，请重新上传后生成", code="MissingReference")
        paths.append(Path(reference.path))
    return paths


def get_run_reference_paths(run: AgentRun) -> List[Path]:
    return _resolve_reference_paths(run, run.imageIds, "image")


def get_run_reference_media(run: AgentRun) -> tuple[List[Path], List[Path], List[Path]]:
    return (
        get_run_reference_paths(run),
        _resolve_reference_paths(run, run.videoIds, "video"),
        _resolve_reference_paths(run, run.audioIds, "audio"),
    )


def local_path_to_output_url(path: Path) -> Optional[str]:
    try:
        relative_path = path.resolve().relative_to(app_config.OUTPUTS_DIR.resolve())
    except ValueError:
        return None
    encoded_path = "/".join(quote(part) for part in relative_path.parts)
    return f"/api/outputs/{encoded_path}"


def _completion_snapshot(run: AgentRun, shot: Shot):
    final = dict(finalVideoUrl=shot.videoUrl, status="completed", stage="completed",
                 progress=100, error=None, updatedAt=time.time())
    return final, _runtime_snapshot(run.model_copy(update=final))


def _write_completion(run: AgentRun, snapshot) -> bool:
    try:
        return _persist_snapshot(*snapshot, expected_run=run)
    except (sqlite3.Error, OSError):
        logger.exception("Final write pending for run %s. Retaining the result for reconciliation.", run.id)
        return False


def _publish_completion(run: AgentRun, final) -> None:
    if agent_runs.get(run.id) is run:
        for name, value in final.items():
            setattr(run, name, value)


_HTTP_RESULT_PROVIDERS = frozenset({ARK_PROVIDER, MINIMAX_PROVIDER, ZEXI_PROVIDER})
_CHECKPOINT_PROVIDERS = _HTTP_RESULT_PROVIDERS | {JIMENG_PROVIDER, NOVEL_PROVIDER, COMFYUI_PROVIDER}


async def _query_http_result(
    provider: str, run: AgentRun, shot: Shot, folder: Path,
    on_update: Optional[Callable[[JimengCliTaskUpdate], Any]] = None,
) -> JimengCliResult:
    """The adapters verify the original credential on the actual GET."""
    if provider == MINIMAX_PROVIDER:
        return await minimax_provider.wait_for_minimax_task(
            shot.externalTaskId or "", model=run.jimengModel, resolution=run.resolution or "768p",
            output_dir=folder, shot=shot, on_update=on_update, timeout_seconds=LATE_RECONCILIATION_QUERY_TIMEOUT_SECONDS,
        )
    wait = {ARK_PROVIDER: ark_provider.wait_for_ark_task, ZEXI_PROVIDER: zexi_provider.wait_for_zexi_task}[provider]
    return await wait(
        shot.externalTaskId or "", model=run.jimengModel, resolution=run.resolution or "720p",
        has_input_video=bool(run.videoIds), output_dir=folder, shot=shot, on_update=on_update,
        timeout_seconds=LATE_RECONCILIATION_QUERY_TIMEOUT_SECONDS,
    )


def _is_download_checkpoint(run: AgentRun, shot: Shot) -> bool:
    # A synchronous result, a remote URL and a refunded late result all need
    # validation before publication. Only some of them may be polled again.
    return bool(
        run.status == "generating" and run.stage == "result_ready" and not run.finalVideoUrl
        and run_provider(run) in _CHECKPOINT_PROVIDERS
        and shot.externalReconciliationState == "completed"
        and shot.status == run.scenes[0].status == "completed"
    )


async def _report_checkpoint_problem(run: AgentRun, message: str) -> None:
    if run.error == message:
        return
    update = run.model_copy(update={"error": message, "updatedAt": time.time()})
    try:
        written = await run_blocking("generation_persist", _persist_snapshot, *_runtime_snapshot(update), expected_run=run)
    except (sqlite3.Error, OSError):
        # Keep the old snapshot. The next recovery pass can record the warning
        # after storage recovers, without preventing other orders from loading.
        logger.exception("Unable to record the download issue for run %s.", run.id)
        return
    if written and run.stage == "result_ready" and agent_runs.get(run.id) is run:
        run.error, run.updatedAt = message, update.updatedAt


def _local_media_digests(urls: List[str]) -> Optional[List[str]]:
    """Read accepted local media in bounded chunks. Never fetch a remote link."""
    if not urls or not urls[0].startswith(("/api/outputs/", "/outputs/")):
        return []
    try:
        from .upload_service import fingerprint_video
    except ImportError:  # pragma: no cover - flat layout fallback
        from upload_service import fingerprint_video
    digests = []
    try:
        for url in urls:
            path = output_url_to_local_path(url)
            if not path:
                return None
            digests.append(fingerprint_video(path)[0])
    except (OSError, ValueError, RuntimeError):
        return None
    return digests


def _checkpoint_files_available(run: AgentRun, shot: Shot, folder: Path, kind: str, urls: List[str]) -> bool:
    if shot.receivedMediaUnverified and run_provider(run) != COMFYUI_PROVIDER:
        return False
    if not _checkpoint_paths_valid(run, shot, folder, kind, urls):
        return False
    if shot.receivedMediaDigests:
        return _local_media_digests(urls) == shot.receivedMediaDigests
    # Older result_ready rows predate receipt fingerprints. No CLI download
    # runs on this recovery path, so verify the local MP4 before publishing it.
    if kind == "video" and run_provider(run) not in _HTTP_RESULT_PROVIDERS:
        for url in urls:
            if not url.startswith(("/api/outputs/", "/outputs/")):
                continue
            path = output_url_to_local_path(url)
            if not path or (path.suffix.lower() == ".mp4" and not is_mp4(path)):
                return False
    return True


def _checkpoint_paths_valid(run: AgentRun, shot: Shot, folder: Path, kind: str, urls: List[str]) -> bool:
    if run_provider(run) == COMFYUI_PROVIDER:
        # Only a matching, successful worker job can verify the local clip.
        # Never let a missing mount turn an accepted upload into a refund.
        try:
            saved = comfy_provider.recover_local_result(run, shot.model_copy(deep=True))
        except (ExternalProviderError, JimengCliTaskPending):
            return False
        return bool(saved and saved.submit_id == shot.externalTaskId
                    and _received_media_urls(saved, folder, kind, require_local=True) == urls)
    if kind == "image" and shot.novelImageParts:
        # Each paid node has its own file under a sibling batch directory.
        # Reuse the original checks for receipt, order, containment and size.
        batch = novel_provider.image_batch_directory(folder)
        files = [str(batch / part.file) for part in shot.novelImageParts]
        saved = JimengCliResult("", files, shot.externalTaskId, kind)
        candidate = shot.model_copy(deep=True)
        try:
            apply_dreamina_result_to_shot(candidate, saved, folder, kind)
        except JimengCliError:
            return False
        return candidate.mediaUrls == urls
    saved = JimengCliResult(shot.videoUrl, [], shot.externalTaskId, kind, urls)
    verify_mp4 = kind == "video" and run_provider(run) in _HTTP_RESULT_PROVIDERS
    return len(_received_media_urls(saved, folder, kind, verify_mp4=verify_mp4)) == len(urls)


def _checkpoint_identity_matches(run: AgentRun, shot: Shot) -> bool:
    scene = run.scenes[0]
    if ((shot.accountId and scene.accountId and shot.accountId != scene.accountId)
            or (scene.officialQueue and scene.officialQueue.submitId != shot.externalTaskId)):
        return False

    def media_key(url: str) -> str:
        # The scene stores signed links. Shot URLs are normally unsigned.
        for prefix in ("/api/outputs/", "/outputs/"):
            if url.startswith(prefix):
                return "/api/outputs/" + unquote(url[len(prefix):].partition("?")[0])
        return url

    if scene.videoUrl and media_key(scene.videoUrl) != media_key(shot.videoUrl or ""):
        return False
    if scene.mediaUrls and list(map(media_key, scene.mediaUrls)) != list(map(media_key, shot.mediaUrls)):
        return False
    if run_provider(run) == NOVEL_PROVIDER:
        receipt = shot.novelNodeReceipt
        if receipt and (receipt.ambiguous or receipt.taskRef != shot.externalTaskId):
            return False
        if shot.novelImageParts or novel_provider.image_part_number(shot.externalTaskId) is not None:
            return novel_provider.matches_completed_image_batch(run, shot)
    return True


async def _restore_checkpoint_download(
    run: AgentRun, shot: Shot, *, poll: bool, waiting: Optional[List[tuple[AgentRun, Shot]]] = None,
) -> bool:
    """A checkpoint can outlive its local files. Re-fetch only the original receipt."""
    if not _is_download_checkpoint(run, shot):
        return True
    scene = run.scenes[0]
    if not _checkpoint_identity_matches(run, shot):
        await _report_checkpoint_problem(run, "生成账号、媒体顺序或任务回执不一致，已暂停交付。请核对原订单。")
        return False
    folder = app_config.OUTPUTS_DIR / run.id / shot.id
    kind = run_media_kind(run)
    urls = list(dict.fromkeys([shot.videoUrl, *shot.mediaUrls]))
    try:
        if await run_blocking("generation_media_check", _checkpoint_files_available, run, shot, folder, kind, urls):
            shot.receivedMediaUnverified = False
            return True
    except (sqlite3.Error, OSError) as exc:
        logger.warning("Could not verify the downloaded result for run %s (%s).", run.id, type(exc).__name__)
        return False
    if not run.error:
        await _report_checkpoint_problem(run, "已收到生成回执，但本地文件缺失或内容有变。请核对原账号和存储，系统不会重新提交生成。")
    if (run.creditRefundedAt or run.creditRefund or not shot.externalTaskId
            or not (shot.videoUrl or "").startswith(("/api/outputs/", "/outputs/"))
            or not shot.accountId or shot.accountId != scene.accountId
            or not scene.officialQueue or scene.officialQueue.submitId != shot.externalTaskId
            or time.time() - _reconciliation_started_at(run) > app_config.LATE_RECONCILIATION_RETENTION_SECONDS):
        return False
    provider = run_provider(run)
    if provider == COMFYUI_PROVIDER:
        return False
    owner, receipt = shot.accountId, shot.externalTaskId
    if provider in _HTTP_RESULT_PROVIDERS and not shot.providerCredentialId:
        return False
    # Upscaling has no query command. A batch only retains the complete
    # generation identity for its last node, not for every paid part.
    if provider == NOVEL_PROVIDER and (
        shot.receivedMediaUnverified or shot.novelImageParts or receipt.startswith(novel_provider.UPSCALE_REF_PREFIX)
        or not shot.novelNodeReceipt or not shot.novelNodeReceipt.threadId or not shot.novelNodeReceipt.runId
    ):
        return False
    if not poll:
        if waiting is not None:
            waiting.append((run, shot))
        return False
    # Do not re-enter generation scheduling. A refusal on a re-download must
    # never authorize a new paid submission or refund an already produced clip.
    staging = None
    try:
        if shot.receivedMediaUnverified:
            # A successful query can echo the preexisting path. Use a private,
            # new directory when we have no trusted digest for those bytes.
            folder = folder / ("verified-" + secrets.token_hex(12))
            expected = app_config.OUTPUTS_DIR.resolve() / run.id / shot.id / folder.name
            if folder.resolve() != expected or not expected.is_relative_to(app_config.OUTPUTS_DIR.resolve()):
                return False
            folder.mkdir(parents=True, exist_ok=False)
            staging = folder
        if provider in _HTTP_RESULT_PROVIDERS:
            # Query a copy. A new upstream usage report must not alter an
            # already accepted order or any newer runtime state.
            result = await _query_http_result(provider, run, shot.model_copy(deep=True), folder)
        else:
            try:
                account = await _account_for_recovery(shot, provider)
            except RecordNotFoundError:
                return False
            if not account or account.id != owner or shot.externalTaskId != receipt:
                return False
            if provider == NOVEL_PROVIDER:
                result = await novel_provider.resume_novel_task(
                    account=account, task_ref=receipt, media_kind=kind, output_dir=folder,
                    shot=shot.model_copy(deep=True), timeout_seconds=LATE_RECONCILIATION_QUERY_TIMEOUT_SECONDS,
                )
            else:
                result = await resume_dreamina_video(
                    submit_id=receipt, output_dir=folder, public_root=app_config.OUTPUTS_DIR,
                    public_url_prefix="/api/outputs", command_override=account.command, env_overrides=account.env,
                    timeout_seconds=LATE_RECONCILIATION_QUERY_TIMEOUT_SECONDS, media_kind=kind,
                )
        verify_mp4 = kind == "video" and provider in _HTTP_RESULT_PROVIDERS
        downloads = _received_media_urls(result, folder, kind, verify_mp4=verify_mp4)
        if len(downloads) < len(urls):
            return False
        digests = await run_blocking("generation_media_check", _local_media_digests, downloads)
        if digests is None or (shot.receivedMediaUnverified and not digests):
            return False
        # An echoed receipt does not rebind an order to different local bytes.
        # A novel poll can also omit generation IDs, so it needs a local match.
        if (shot.receivedMediaDigests and digests != shot.receivedMediaDigests
                and (digests or provider == NOVEL_PROVIDER)):
            return False
        if (agent_runs.get(run.id) is not run or run.status != "generating" or run.stage != "result_ready"
                or run.creditRefundedAt or run.creditRefund or shots_db.get(shot.id) is not shot
                or shot.accountId != owner or shot.externalTaskId != receipt):
            return False
        apply_dreamina_result_to_shot(shot, result, folder, kind)
        shot.receivedMediaDigests = digests
        shot.receivedMediaUnverified = False
        staging = None
    except (JimengCliError, OSError, sqlite3.Error) as exc:
        logger.warning("Could not recover the confirmed download on scene %s (%s).", shot.id, type(exc).__name__)
        return False
    finally:
        if staging is not None:
            try:
                if staging.resolve() == expected:
                    await run_blocking("generation_media_cleanup", shutil.rmtree, staging)
            except (OSError, RuntimeError) as exc:
                logger.warning("Recovery cleanup failed for scene %s (%s).", shot.id, type(exc).__name__)
    sync_run_from_shots(run, persist=False)
    return True


async def _resume_single_run(
    run: AgentRun, *, poll_missing: bool, waiting: Optional[List[tuple[AgentRun, Shot]]] = None,
) -> None:
    if len(run.scenes) == 1 and (shot := shots_db.get(run.scenes[0].id)):
        if not await _restore_checkpoint_download(run, shot, poll=poll_missing, waiting=waiting):
            return
    await finalize_single_run(run)


async def finalize_single_run(run: AgentRun) -> None:
    """Finalize the single persisted scene; no multi-clip assembly exists."""
    if len(run.scenes) != 1 or run.scenes[0].status != "completed":
        return
    shot = shots_db.get(run.scenes[0].id)
    if not shot or not shot.videoUrl:
        return
    if run.status == "completed" and run.finalVideoUrl:
        return
    # Keep the live entry at result_ready until SQLite accepts both the run
    # and the shot. A later pass can complete it without contacting a provider.
    final, snapshot = _completion_snapshot(run, shot)
    if await run_blocking("generation_persist", _write_completion, run, snapshot):
        _publish_completion(run, final)


async def _persist_received_result(run: AgentRun) -> None:
    """Checkpoint the result first, then publish completion. Neither step may repeat a paid submission."""
    if len(run.scenes) == 1 and (shot := shots_db.get(run.scenes[0].id)):
        if (shot.status == "completed" and shot.videoUrl and not shot.receivedMediaDigests
                and not shot.receivedMediaUnverified):
            urls = list(dict.fromkeys([shot.videoUrl, *shot.mediaUrls]))
            digests = await run_blocking("generation_media_check", _local_media_digests, urls)
            shot.receivedMediaUnverified = digests is None
            shot.receivedMediaDigests = digests or []
    try:
        await sync_run_from_shots_async(run)
    except (sqlite3.Error, OSError):
        if run.stage != "result_ready":
            raise
        # The final transaction also includes the shot, so try it once even
        # if this intermediate checkpoint could not be stored.
        logger.exception("Result checkpoint failed for %s. Retrying with the final transaction.", run.id)
    await _resume_single_run(run, poll_missing=False)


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
    if getattr(exc, "requires_director_retry", False):
        return False
    if isinstance(exc, JimengCliComplianceConfirmationRequired):
        return False
    if isinstance(exc, (JimengCliConcurrencyLimited, JimengAccountLeaseBusy, JimengAccountUnavailable)):
        return True
    if isinstance(exc, JimengCliSpawnError):
        # The process never started, so nothing reached the upstream service.
        return True
    if isinstance(exc, JimengCliTaskPending):
        return True
    if isinstance(exc, JimengCliSubmissionUncertain):
        return False
    if isinstance(exc, ExternalProviderError):
        return bool(exc.retryable)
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
    if not runtime_state.refund_pending(run):
        return
    settle_run_refund(
        run,
        run.creditCost,
        f"最终视频未交付自动全额退回：{run.id}",
    )
    if run.creditRefundedAt:
        _publish_studio_plan_settled(agent_run_storage_payload(run), None)


def cancel_queued_generation_run(
    run: AgentRun, *, authorize: Optional[Callable[[sqlite3.Connection], None]] = None,
) -> bool:
    """Reserve the queue entry until cancellation and refund commit together."""
    if run.status != "queued":
        return False
    store = get_state_store()

    def commit_cancellation() -> None:
        with store.transaction() as connection:
            if authorize:
                authorize(connection)
            saved = AgentRun(**store.get_agent_run(run.id, connection=connection))
            shots = [Shot(**row) for row in store.list_shots(run_id=run.id, connection=connection)]
            if (
                saved.status != "queued" or saved.userId != run.userId
                or any(
                    shot.status in {"generating", "reconciling", "completed"}
                    or shot.externalTaskId or shot.externalSubmissionUncertain for shot in shots
                )
            ):
                raise HTTPException(409, "任务已开始执行，无法取消排队")
            if not refund_matches_original_debit(store, connection, saved):
                raise HTTPException(409, "原扣费流水与任务不匹配，取消未生效，请联系管理员核对")
            if saved.creditChargedAt and saved.creditCost > 0:
                owner = UserRecord(**store.get_user(user_id=saved.userId, connection=connection))
                transaction = create_credit_transaction(
                    owner, "refund", saved.creditCost, owner.creditBalance + saved.creditCost,
                    "取消排队生成，原单积分已退回", run_id=saved.id,
                )
                result = store.apply_credit_change(
                    user_id=saved.userId, amount=saved.creditCost, transaction=jsonable_encoder(transaction),
                    connection=connection,
                )
                saved.creditRefund = result["transaction"]["amount"]
                saved.creditRefundedAt = result["transaction"]["createdAt"]
            if saved.autoRetryRootId:
                store.finish_agent_run_retry(saved.id, connection=connection)
            saved.status = saved.stage = "cancelled"
            saved.progress = 0
            saved.error = "用户已取消排队生成"
            saved.updatedAt = time.time()
            for shot in shots:
                shot.status = "failed"
                shot.progress = 0
                shot.error = saved.error
                shot.externalStatus = "cancelled"
                shot.externalQueueAhead = None
                shot.externalQueuePosition = None
                shot.externalQueueTotal = None
                shot.externalEstimatedWaitSeconds = None
                store.upsert_shot(shot_storage_payload(shot), default_run_id=saved.id, connection=connection)
            updated = {shot.id: shot for shot in shots}
            sync_run_from_shots(saved, persist=False, shot_lookup=updated)
            payload = agent_run_storage_payload(saved)
            store.upsert_agent_run(payload, connection=connection)
        shots_db.update(updated)
        agent_runs[saved.id] = saved

    if not generation_scheduler.cancel_run(run.id, before_cancel=commit_cancellation):
        return False
    payload = agent_run_storage_payload(agent_runs[run.id])
    publish_run_event(payload)
    _publish_studio_plan_settled(payload, "queued")
    _trim_terminal_run_cache()
    return True


def _check_provider_credential(run: AgentRun, shot: Shot) -> None:
    """Preflight for restart/deadline decisions. Actual GETs recheck their exact headers."""
    if shot.providerCredentialId and shot.externalTaskId:
        lane = run_provider(run)
        factory = {
            ARK_PROVIDER: ark_provider._auth_headers,
            MINIMAX_PROVIDER: minimax_provider._auth_headers,
            ZEXI_PROVIDER: lambda: zexi_provider._headers(run.jimengModel),
        }.get(lane)
        if factory:
            poll_headers(shot, lane, shot.externalTaskId, factory)


def _pause_for_credentials(run: AgentRun, shot: Shot, exc: ProviderCredentialsChanged) -> None:
    if not shot.providerPausedAt:
        logger.warning("Pausing run %s until the original provider credential is restored.", run.id)
        shot.providerPausedAt = time.time()
    shot.status = "waiting"
    shot.externalStatus = "credentials_changed"
    shot.error = str(exc)
    run.status = "generating"
    run.stage = "provider_credentials_changed"
    run.error = str(exc)
    run.updatedAt = time.time()
    sync_run_from_shots(run, persist=False)


def generation_run_remaining_seconds(run: AgentRun, *, now: Optional[float] = None) -> float:
    # A run may wait in the studio queue indefinitely. The delivery deadline
    # starts once an account begins processing it, so upstream queue latency
    # cannot expire a paid task before it has started.
    if run.status == "queued":
        return float(GENERATION_RUN_TIMEOUT_SECONDS)
    started_at = run.generationStartedAt or run.creditChargedAt or run.createdAt
    elapsed = (time.time() if now is None else now) - started_at
    if run.scenes and (shot := shots_db.get(run.scenes[0].id)) and shot.providerCredentialId:
        if shot.providerPausedAt:
            return float(GENERATION_RUN_TIMEOUT_SECONDS)
        elapsed -= shot.providerPausedSeconds
    return max(float(GENERATION_RUN_TIMEOUT_SECONDS) - elapsed, 0.0)


LATE_RECONCILIATION_TERMINAL_STATES = {"completed", "failed", "expired"}


def is_timeout_failure(run: AgentRun, shot: Shot) -> bool:
    message = f"{run.error or ''} {shot.error or ''}"
    # Matches both the legacy "视频生成超过…" and the generic "…生成超过…" text.
    return "生成超过" in message and "分钟" in message


def should_reconcile_late_shot(run: AgentRun, shot: Shot) -> bool:
    if not shot.externalTaskId or shot.status == "completed":
        return False
    if not can_reconcile_image_batch(run, shot):
        return False
    state = (shot.externalReconciliationState or "").strip().lower()
    if state in LATE_RECONCILIATION_TERMINAL_STATES:
        return False
    return state == "pending" or (not state and is_timeout_failure(run, shot))


def can_reconcile_image_batch(run: AgentRun, shot: Shot) -> bool:
    # Late reconciliation can retrieve a submitted last image. Earlier parts
    # would still require new submissions after the job expired and was refunded.
    number = novel_provider.image_part_number(shot.externalTaskId)
    return number is None or number == run.generateNum == len(shot.novelImageParts) + 1


def _settle_local_result(run: AgentRun, shot: Shot, expire_reason: Optional[str] = None) -> bool:
    """A stored local video is deliverable even if the PC is now offline."""
    try:
        result = comfy_provider.recover_local_result(run, shot, expire_reason=expire_reason)
    except JimengCliTaskPending as exc:
        # The worker committed success before the first read. Keep the debit
        # and receipt while storage is unavailable, even past the deadline.
        if run.stage != "result_ready" or run.error != str(exc):
            shot.status, shot.externalStatus, shot.error = "waiting", exc.status, str(exc)
            run.status, run.stage, run.error = "generating", "result_ready", str(exc)
            sync_run_from_shots(run)
        return True
    except ExternalProviderError as exc:
        shot.status = shot.externalStatus = shot.externalReconciliationState = "failed"
        shot.error = str(exc)
        shot.progress = 0
        shot.videoUrl = None
        shot.mediaUrls = []
        sync_run_from_shots(run)
        maybe_refund_failed_run(run)
        return True
    if not result:
        return False
    apply_dreamina_result_to_shot(shot, result, app_config.OUTPUTS_DIR / run.id / shot.id)
    run.error = None
    sync_run_from_shots(run, persist=False)
    # Startup uses the ordinary async checkpoint and finalization path. The
    # synchronous expiry pass must also wait for a durable write before it
    # exposes completion. A failed write leaves result_ready for the next pass.
    if expire_reason is not None:
        final, snapshot = _completion_snapshot(run, shot)
        if _write_completion(run, snapshot):
            _publish_completion(run, final)
    return True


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
    if run_provider(run) == COMFYUI_PROVIDER and _settle_local_result(run, incomplete_shots[0], reason):
        return True
    can_reconcile = bool(incomplete_shots) and all(
        shot.externalTaskId and not shot.externalSubmissionUncertain and can_reconcile_image_batch(run, shot)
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
    if can_reconcile and not runtime_state.refund_pending(run):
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


def _check_receipt(shot: Shot, submit_id: Optional[str]) -> None:
    """A provider event cannot authorize changing an already accepted task."""
    if shot.externalTaskId and submit_id != shot.externalTaskId:
        raise JimengCliTaskPending(shot.externalTaskId, detail="返回的任务编号不匹配，继续核对原任务")


def _unrelated_task_failure(shot: Shot, exc: Union[JimengCliGenerationFailed, ExternalProviderError]) -> bool:
    # ExternalProviderError also represents local preflight and ownership
    # failures without a receipt. CLI generation refusals are task-specific.
    if isinstance(exc, ExternalProviderError) and exc.submit_id is None:
        return False
    return bool(shot.externalTaskId and exc.submit_id != shot.externalTaskId)


def _received_media_urls(
    result: JimengCliResult, scene_dir: Path, media_kind: str, *, require_local: bool = False, verify_mp4: bool = False,
) -> List[str]:
    """Accept only this scene's nonempty downloads or an explicit remote media URL."""
    output_root = app_config.OUTPUTS_DIR
    expected = output_root.resolve() / scene_dir.absolute().relative_to(output_root.absolute())
    allowed = media_extensions(media_kind)
    local: List[str] = []
    remote: List[str] = []

    def add_download(path: Path) -> None:
        try:
            if not path.is_absolute() and not path.is_relative_to(scene_dir):
                path = scene_dir / path
            # Check the lexical location before touching a provider-supplied
            # filename, then the resolved path to catch links into another job.
            if not (path.absolute().is_relative_to(scene_dir.absolute()) or path.absolute().is_relative_to(expected)):
                return
            resolved = path.resolve(strict=True)
            if (not resolved.is_relative_to(expected) or resolved.suffix.lower() not in allowed
                    or not resolved.is_file() or not resolved.stat().st_size):
                return
            if verify_mp4 and not is_mp4(resolved):
                return
            url = local_path_to_output_url(resolved)
            if url and url not in local:
                local.append(url)
        except (OSError, ValueError, RuntimeError):
            return

    for name in result.files:
        add_download(Path(name))
    if local or require_local:
        return local
    for value in [*(result.media_urls or []), result.video_url]:
        url = (value or "").strip()
        if not url:
            continue
        try:
            if url.startswith(("/api/outputs/", "/outputs/")):
                if path := output_url_to_local_path(url):
                    add_download(path)
                continue
            parts = urlsplit(url)
            # CDNs can use opaque, signed URLs. Reject only a known opposite
            # media extension in the path, never a suffix in the query string.
            other_kind = "video" if media_kind == "image" else "image"
            if Path(unquote(parts.path)).suffix.lower() in media_extensions(other_kind):
                continue
            if parts.scheme in ("http", "https") and parts.hostname and url not in remote:
                remote.append(url)
        except (OSError, ValueError, RuntimeError):
            continue
    return local or remote


def apply_dreamina_result_to_shot(
    shot: Shot,
    result: JimengCliResult,
    scene_output_dir: Path,
    media_kind: str = "video",
) -> None:
    _check_receipt(shot, result.submit_id)
    if media_kind == "image" and shot.novelImageParts:
        # Split images remain in the dedicated batch folder to avoid treating
        # a partial download as a finished generation after a restart.
        batch = novel_provider.image_batch_directory(scene_output_dir)
        files = [str(batch / part.file) for part in shot.novelImageParts]
        receipt = shot.novelImageParts[-1].submitId
        if result.submit_id != receipt or list(result.files) != files:
            raise JimengCliTaskPending(receipt, detail="批量图片与原任务回执不符，继续核对原任务")
        media_urls = _received_media_urls(result, batch, media_kind, require_local=True)
        if len(media_urls) != len(files):
            raise JimengCliTaskPending(receipt, detail="批量图片尚未全部取得，继续核对原任务")
    else:
        media_urls = _received_media_urls(result, scene_output_dir, media_kind)
    if not media_urls:
        receipt = result.submit_id or shot.externalTaskId
        if receipt:
            raise JimengCliTaskPending(receipt, detail="尚未取得可交付的媒体，将继续查询原任务")
        raise JimengCliSubmissionUncertain("生成服务未返回任务编号或媒体，需核对提交结果")
    if result.submit_id:
        shot.externalTaskId = result.submit_id
    shot.externalSubmissionUncertain = False
    shot.externalStatus = "success"
    shot.externalReconciliationState = "completed"
    shot.externalQueueAhead = None
    shot.externalQueuePosition = None
    shot.externalQueueTotal = None
    shot.externalEstimatedWaitSeconds = None
    shot.externalQueueUpdatedAt = time.time()
    shot.mediaType = media_kind
    shot.mediaUrls = media_urls
    shot.videoUrl = media_urls[0] if media_urls else None
    shot.progress = 100
    shot.status = "completed"
    shot.error = None


def _reconciliation_started_at(run: AgentRun) -> float:
    if run.creditRefundedAt:
        return float(run.creditRefundedAt)
    if run.generationStartedAt:
        return float(run.generationStartedAt) + float(app_config.GENERATION_RUN_TIMEOUT_SECONDS)
    return float(run.createdAt)


def _mark_reconciling_failure(
    run: AgentRun,
    reason: str,
    *,
    shot_lookup: Dict[str, Shot],
    now: Optional[float] = None,
    reconciliation_state: str = "expired",
) -> None:
    settled_at = time.time() if now is None else now
    for scene in run.scenes:
        shot = shot_lookup.get(scene.id)
        if not shot or shot.status == "completed":
            continue
        shot.status = "failed"
        shot.progress = 0
        shot.externalStatus = "failed"
        shot.externalReconciliationState = reconciliation_state
        shot.externalQueueAhead = None
        shot.externalQueuePosition = None
        shot.externalQueueTotal = None
        shot.externalEstimatedWaitSeconds = None
        shot.externalQueueUpdatedAt = settled_at
        shot.error = reason
    run.status = "failed"
    run.stage = "failed"
    run.progress = 0
    run.error = reason
    run.updatedAt = settled_at
    sync_run_from_shots(run, persist=False, shot_lookup=shot_lookup)


def _settle_reconciling_failure(
    run: AgentRun,
    reason: str,
    *,
    now: Optional[float] = None,
    reconciliation_state: str = "expired",
) -> None:
    _mark_reconciling_failure(run, reason, shot_lookup=shots_db, now=now, reconciliation_state=reconciliation_state)
    persist_runtime_state(run)
    maybe_refund_failed_run(run)


def stop_reconciling_run(
    run_id: str, *, reason: Optional[str] = None,
    authorize: Optional[Callable[[Any, sqlite3.Connection], object]] = None,
) -> AgentRun:
    """A late delivery or an authorization change takes precedence over a stale stop."""
    store = get_state_store()
    with run_state_lock(run_id):
        cached = agent_runs.get(run_id)
        try:
            with store.transaction() as connection:
                if authorize:
                    authorize(store, connection)
                run = AgentRun(**store.get_agent_run(run_id, connection=connection))
                if run.status != "reconciling" or (cached and cached.status != "reconciling"):
                    raise HTTPException(status_code=409, detail="仅处于结果回收中的任务可手动终止回收")
                records = store.list_shots(run_id=run_id, connection=connection)
                updated = {record["id"]: Shot(**record) for record in records}
                if run.finalVideoUrl or any(
                    shot.status == "completed" or shot.videoUrl or shot.mediaUrls for shot in updated.values()
                ):
                    raise HTTPException(status_code=409, detail="任务已有生成结果，请刷新后核对")
                _mark_reconciling_failure(run, reason or "管理员已手动终止结果回收", shot_lookup=updated)
                if run_provider(run) == COMFYUI_PROVIDER:
                    store.cancel_worker_jobs(connection, run.id, run.error)
                payload = agent_run_storage_payload(run)
                store.upsert_agent_run(payload, connection=connection)
                for shot in updated.values():
                    store.upsert_shot(shot_storage_payload(shot), default_run_id=run_id, connection=connection)
                notice = account_service.run_transition_notification(store, connection, payload, "reconciling")
        except RecordNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Agent run not found") from exc
        except sqlite3.Error as exc:
            logger.exception("Could not stop reconciliation for run %s", run_id)
            raise HTTPException(status_code=503, detail="保存终止回收状态失败，请刷新后重试") from exc

        # A poll may still hold the old objects. Invalidate those references
        # only after the transaction succeeds, before publishing its result.
        if cached:
            cached.status = run.status
        for shot in updated.values():
            if previous := shots_db.get(shot.id):
                previous.status = shot.status
                previous.externalReconciliationState = shot.externalReconciliationState
        agent_runs[run.id] = run
        shots_db.update(updated)
        publish_run_event(payload)
        _publish_studio_plan_settled(payload, "reconciling")
        account_service.publish_created(notice)
        maybe_refund_failed_run(run)
        _trim_terminal_run_cache()
        return agent_run_with_queue_info(run)


def late_reconciliation_candidates(
    *, now: Optional[float] = None, include_all: bool = False,
) -> List[tuple[AgentRun, Shot]]:
    checked_at = time.time() if now is None else now
    retention_seconds = float(app_config.LATE_RECONCILIATION_RETENTION_SECONDS)
    batch_limit = int(app_config.LATE_RECONCILIATION_BATCH_SIZE)
    candidates: List[tuple[AgentRun, Shot]] = []
    for run in list(agent_runs.values()):
        if run.status not in {"failed", "reconciling"} or runtime_state.refund_pending(run):
            continue
        if not run.scenes:
            if run.status == "reconciling":
                _settle_reconciling_failure(run, "后台结果回收记录异常，已自动结束回收", now=checked_at)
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
        if not fully_recoverable:
            if run.status == "reconciling":
                _settle_reconciling_failure(
                    run,
                    "任务缺少可回收的外部记录，已自动结束后台回收",
                    now=checked_at,
                )
            continue
        if not run_candidates:
            if run.status == "reconciling":
                run.status = "generating"
                run.stage = "result_ready"
                run.error = None
                run.updatedAt = checked_at
                sync_run_from_shots(run)
            continue
        reconciliation_started_at = _reconciliation_started_at(run)
        if checked_at - reconciliation_started_at > retention_seconds:
            provider_label = PROVIDER_LABELS.get(run_provider(run), "即梦")
            reason = f"{provider_label}任务超过后台回收期限，未能取得生成结果"
            _settle_reconciling_failure(run, reason, now=checked_at, reconciliation_state="expired")
            continue
        candidates.extend((run, shot) for shot in run_candidates)
    return candidates if include_all else candidates[:batch_limit]


# The single recovery worker rotates identifiers, never stale run snapshots.
# New arrivals join the tail, even when every earlier poll is still pending.
_late_poll_order: OrderedDict[tuple[str, str], None] = OrderedDict()


def _next_recovery_batch(candidates: List[tuple[AgentRun, Shot]]) -> List[tuple[AgentRun, Shot]]:
    current = {(run.id, shot.id): (run, shot) for run, shot in candidates}
    for stale in _late_poll_order.keys() - current.keys():
        del _late_poll_order[stale]
    for key in current:
        _late_poll_order.setdefault(key, None)
    selected = list(islice(_late_poll_order, app_config.LATE_RECONCILIATION_BATCH_SIZE))
    for key in selected:
        _late_poll_order.move_to_end(key)
    return [current[key] for key in selected]


def late_reconciliation_account(shot: Shot) -> Optional[GenerationAccount]:
    return next((account for account in jimeng_account_pool.runtime_accounts() if account.id == shot.accountId), None)


async def _account_for_recovery(shot: Shot, provider: str) -> Optional[GenerationAccount]:
    """Runtime slots survive disablement and reauthorization. Verify the owner for every poll."""
    owner = shot.accountId
    if not owner:
        return None
    if provider == NOVEL_PROVIDER:
        pool_id = novel_provider.pool_account_id(owner)
        account = novel_lane_account(pool_id)
        if account.id != owner:
            return None
        if not await run_blocking("generation_account", novel_provider.is_lane_account_available, pool_id):
            # Distinguish a deleted slot from a temporary pause or expired login.
            await run_blocking("generation_account", get_state_store().get_jimeng_account, pool_id)
            return None
        if (shot.accountId == owner and not jimeng_account_pool.account_change_running(pool_id)
                and not jimeng_account_pool.novel_login_running(pool_id)):
            return account
        return None
    record = await run_blocking("generation_account", get_state_store().get_jimeng_account, owner)
    if shot.accountId != owner or not record["enabled"] or record.get("officialLoginState") != "logged_in":
        return None
    account = late_reconciliation_account(shot)
    if (account and account.backend != "legacy" and not jimeng_account_pool.account_change_running(owner)
            and not jimeng_account_pool.official_login_running(owner)
            and not jimeng_account_pool.login_running(owner)):
        return account
    return None


def fail_late_reconciliation_run(
    run: AgentRun,
    failed_shot: Shot,
    reason: str,
    *,
    reconciliation_state: str,
) -> None:
    now = time.time()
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
        shot.externalQueueUpdatedAt = now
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
    run.updatedAt = now
    sync_run_from_shots(run)
    maybe_refund_failed_run(run)


async def reconcile_late_official_results() -> int:
    recovered = 0
    # An accepted poll can be stuck in the scheduler with no available
    # account. Its deadline must not depend on another successful dispatch.
    # Only claim waiting entries here. Active executors own their timeout.
    now = time.time()
    active = set(generation_scheduler.active_run_ids())
    for run in list(agent_runs.values()):
        if runtime_state.refund_pending(run) and run.id not in active:
            try:
                await run_blocking("generation_refund", maybe_refund_failed_run, run)
            except sqlite3.Error:
                logger.exception("Refund for run %s still pending after SQLite failure.", run.id)
            continue
        if (run.status == "generating" and run.stage != "result_ready"
                and generation_run_remaining_seconds(run, now=now) <= 0):
            if run.id not in active and run.scenes and (shot := shots_db.get(run.scenes[0].id)) and shot.providerCredentialId:
                try:
                    await run_blocking("provider_credential", _check_provider_credential, run, shot)
                except ProviderCredentialsChanged as exc:
                    _pause_for_credentials(run, shot, exc)
                    await persist_runtime_state_async(run)
                    continue
            if generation_scheduler.cancel_run(run.id):
                await run_blocking("generation_expire", expire_generation_run, run)
    candidates = late_reconciliation_candidates(include_all=True)
    # Local finalization needs no network budget. Queue only missing files
    # eligible for re-download alongside the ordinary late-result queries.
    for ready_run in list(agent_runs.values()):
        if ready_run.status == "generating" and ready_run.stage == "result_ready" and ready_run.id not in active:
            if (run_provider(ready_run) == COMFYUI_PROVIDER and ready_run.scenes
                    and (shot := shots_db.get(ready_run.scenes[0].id)) and shot.status == "waiting"
                    and shot.externalTaskId and shot.externalStatus == "succeeded"):
                try:
                    await run_blocking("worker_resume", _settle_local_result, ready_run, shot)
                except (sqlite3.Error, OSError) as exc:
                    logger.warning("Worker result lookup failed for run %s (%s).", ready_run.id, type(exc).__name__)
                    continue
                if shot.status == "completed":
                    await _persist_received_result(ready_run)
            else:
                await _resume_single_run(ready_run, poll_missing=False, waiting=candidates)
            if ready_run.status == "completed":
                recovered += 1
    for run, shot in _next_recovery_batch(candidates):
        if agent_runs.get(run.id) is not run or shots_db.get(shot.id) is not shot:
            continue
        if _is_download_checkpoint(run, shot):
            await _resume_single_run(run, poll_missing=True)
            if run.status == "completed":
                recovered += 1
            continue
        if not should_reconcile_late_shot(run, shot):
            continue
        provider = run_provider(run)
        if (
            provider == NOVEL_PROVIDER and not (shot.accountId or "").startswith(novel_provider.LANE_ACCOUNT_PREFIX)
        ) or (provider == JIMENG_PROVIDER and not shot.accountId):
            # Without the account that owns the canvas the node cannot be read.
            fail_late_reconciliation_run(
                run, shot, "找不到提交该任务的即梦账号，无法回收结果", reconciliation_state="failed",
            )
            continue
        if provider in {JIMENG_PROVIDER, NOVEL_PROVIDER}:
            try:
                account = await _account_for_recovery(shot, provider)
            except RecordNotFoundError:
                if agent_runs.get(run.id) is run and should_reconcile_late_shot(run, shot):
                    fail_late_reconciliation_run(
                        run, shot, "找不到提交该任务的即梦账号，无法回收结果", reconciliation_state="failed",
                    )
                continue
            except (OSError, sqlite3.Error) as exc:
                logger.warning("Cannot check the owner of scene %s (%s).", shot.id, type(exc).__name__)
                continue
            if (not account or agent_runs.get(run.id) is not run or shots_db.get(shot.id) is not shot
                    or not should_reconcile_late_shot(run, shot)):
                continue
        if (
            shot.status != "reconciling"
            or shot.externalReconciliationState != "pending"
            or run.status != "reconciling"
        ):
            shot.status = "reconciling"
            shot.error = None
            shot.externalReconciliationState = "pending"
            run.status = "reconciling"
            run.stage = "late_reconciliation"
            run.error = f"积分已退回；正在后台回收{PROVIDER_LABELS.get(provider, '即梦')}生成结果"
            run.updatedAt = time.time()
            await persist_runtime_state_async(run)

        async def record_late_update(update: JimengCliTaskUpdate) -> None:
            if run.status != "reconciling" or shot.externalReconciliationState != "pending":
                return
            _check_receipt(shot, update.submit_id)
            if provider == JIMENG_PROVIDER:
                # Every CLI resume starts with a synthetic "querying" update.
                # Keep the last upstream position until a real change arrives.
                queue = update.queue_info
                if update.status == "querying" and queue is None:
                    return
                if shot.externalStatus == update.status and (
                    queue is None or (
                        shot.externalQueueAhead == queue.tasks_ahead
                        and shot.externalQueuePosition == queue.position
                        and shot.externalQueueTotal == queue.total
                        and shot.externalEstimatedWaitSeconds == queue.estimated_wait_seconds
                    )
                ):
                    return
            updated_at = time.time()
            shot.externalStatus = update.status
            if update.queue_info:
                shot.externalQueueAhead = update.queue_info.tasks_ahead
                shot.externalQueuePosition = update.queue_info.position
                shot.externalQueueTotal = update.queue_info.total
                shot.externalEstimatedWaitSeconds = update.queue_info.estimated_wait_seconds
            shot.externalQueueUpdatedAt = updated_at
            run.updatedAt = updated_at
            await persist_runtime_state_async(run)

        scene_output_dir = app_config.OUTPUTS_DIR / run.id / shot.id
        try:
            if provider in _HTTP_RESULT_PROVIDERS:
                result = await _query_http_result(provider, run, shot, scene_output_dir, record_late_update)
            elif provider == COMFYUI_PROVIDER:
                # Legacy local orders entered this phase after refunding.
                # The durable record remains available for review, not delivery.
                await run_blocking("worker_retire", comfy_provider.close_legacy_job, run.id)
                raise ExternalProviderError("本地任务已结束回收，未交付视频", code="LocalJobRetired")
            elif provider == NOVEL_PROVIDER:
                result = await novel_provider.resume_novel_task(
                    account=account,
                    task_ref=shot.externalTaskId or "",
                    media_kind=run_media_kind(run),
                    output_dir=scene_output_dir,
                    shot=shot,
                    on_update=record_late_update,
                    timeout_seconds=LATE_RECONCILIATION_QUERY_TIMEOUT_SECONDS,
                )
            else:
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
        except ProviderCredentialsChanged as exc:
            if run.status == "reconciling" and run.error != str(exc):
                run.error = str(exc)
                await persist_runtime_state_async(run)
            continue
        except JimengCliTaskPending:
            # CLI polling can only change the shot through record_late_update,
            # which persists it. Other adapters may also learn private IDs.
            if run.status == "reconciling" and provider != JIMENG_PROVIDER:
                await persist_runtime_state_async(run)
            continue
        except (JimengCliGenerationFailed, ExternalProviderError) as exc:
            if run.status != "reconciling":
                continue
            if _unrelated_task_failure(shot, exc):
                logger.warning("Ignoring a failure for a different or missing receipt on scene %s.", shot.id)
                continue
            if isinstance(exc, ExternalProviderError) and exc.retryable:
                logger.warning("Late reconciliation query failed for scene %s; will retry: %s", shot.id, exc)
                await persist_runtime_state_async(run)
                continue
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
            if run.status != "reconciling":
                continue
            logger.warning("Late reconciliation query failed for scene %s; will retry: %s", shot.id, exc)
            await persist_runtime_state_async(run)
            continue

        with run_state_lock(run.id):
            if (
                agent_runs.get(run.id) is not run or run.status != "reconciling"
                or shot.externalReconciliationState != "pending"
            ):
                continue
            try:
                apply_dreamina_result_to_shot(shot, result, scene_output_dir, run_media_kind(run))
            except JimengCliTaskPending:
                logger.info("Receipt for scene %s has no media yet. Keeping it for the next poll.", shot.id)
                continue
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
        await _persist_received_result(run)
        if run.status != "completed":
            continue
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


def bind_shot_account(shot: Shot, account: GenerationAccount, provider: str) -> None:
    """Record the executing account without ever moving a submitted Jimeng task.

    Both official submissions and novel canvas nodes belong to one account.
    Late reconciliation relies on this binding even after a failed dispatch.
    """
    if (
        provider in {JIMENG_PROVIDER, NOVEL_PROVIDER}
        and shot.externalTaskId
        and shot.accountId != account.id
    ):
        logger.error(
            "Jimeng scene %s was submitted on account %s; keeping it instead of %s.",
            shot.id,
            shot.accountId,
            account.id,
        )
        return
    shot.accountId = account.id


def notify_jimeng_login_expired(account_id: str) -> None:
    try:
        try:
            from .notification_service import notify_admins_provider_alert
        except ImportError:  # pragma: no cover - flat layout fallback
            from notification_service import notify_admins_provider_alert
        notify_admins_provider_alert(
            f"provider:jimeng:login-expired:{account_id}:{int(time.time() // 3600)}",
            "即梦官方 CLI 授权已失效",
            f"账号 {account_id} 的官方 dreamina CLI 授权已失效，已停止向它派发新任务。"
            "请在后台【即梦账号】页重新完成「官方 CLI 授权」。",
        )
    except Exception:  # pragma: no cover - alerts are best effort
        logger.exception("Could not send the Jimeng login-expired alert for %s", account_id)


async def on_official_login_expired(
    task: GenerationTask,
    account: GenerationAccount,
    shot: Shot,
    exc: JimengCliOfficialLoginRequired,
) -> Optional[Exception]:
    """Take an account with a revoked official login out of rotation.

    Returns what the scheduler should see instead: a submitted task waits to
    be queried on its own account once it is re-authorized; an unsubmitted one
    moves to another account without spending an attempt. None means no
    account can run the task, so it fails and is refunded.
    """
    detail = str(getattr(exc, "detail", None) or exc)
    changed = await run_blocking(
        'jimeng_login_expired', jimeng_account_pool.mark_official_login_expired, account.id, detail,
    )
    if changed:
        logger.error("Official dreamina login of account %s expired: %s", account.id, detail[:200])
        await run_blocking('jimeng_login_expired_alert', notify_jimeng_login_expired, account.id)
    if shot.externalTaskId:
        return JimengCliTaskPending(
            shot.externalTaskId,
            shot.externalStatus or "querying",
            detail="生成账号官方 CLI 授权已失效，重新授权后继续查询原任务",
        )
    has_other_account = await run_blocking(
        'jimeng_account_lookup',
        jimeng_account_pool.has_account_for_task,
        requires_official=bool(task.requires_official),
    )
    if has_other_account:
        return JimengAccountUnavailable(detail)
    return None


async def check_jimeng_account_logins() -> int:
    """Ask the server whether each enabled account's official login is valid.

    The local token file cannot show a revoked login; ``refresh_account``
    with ``fetch_credit`` calls ``dreamina user_credit``, which can.
    Returns how many accounts were found expired.
    """
    if load_agent_settings().jimengMode != "cli":
        return 0
    records = await run_blocking('jimeng_accounts_list', get_state_store().list_jimeng_accounts)
    expired = 0
    for record in records:
        if not record.get("enabled") or "logged_in" not in {
            record.get("officialLoginState"), record.get("novelLoginState"),
        }:
            continue
        refreshed = await jimeng_account_pool.refresh_account(
            record["id"], record_event=False, fetch_credit=True,
        )
        if refreshed.get("officialLoginState") == "expired":
            expired += 1
            logger.error("Periodic check found the official login of account %s expired.", record["id"])
            await run_blocking('jimeng_login_expired_alert', notify_jimeng_login_expired, record["id"])
    return expired


async def recheck_locked_accounts() -> None:
    """Read the balance of locked accounts; a recharge reopens their models."""
    for account_id in await run_blocking('provider_locks', provider_health.accounts_to_recheck):
        try:
            await jimeng_account_pool.refresh_account(account_id, record_event=False, fetch_credit=True)
        except RecordNotFoundError:
            await run_blocking('provider_lock_release', provider_health.unlock, f"{NOVEL_PROVIDER}:{account_id}")
            await run_blocking('provider_lock_release', provider_health.unlock, f"{JIMENG_PROVIDER}:{account_id}")


async def provider_recovery_worker() -> None:
    while True:
        await asyncio.sleep(PROVIDER_RECOVERY_INTERVAL_SECONDS)
        try:
            await recheck_locked_accounts()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Checking locked generation accounts failed")


async def jimeng_account_health_worker() -> None:
    interval = app_config.JIMENG_ACCOUNT_HEALTH_INTERVAL_SECONDS
    if interval <= 0:
        return
    while True:
        await asyncio.sleep(interval)
        try:
            await check_jimeng_account_logins()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Periodic Jimeng account login check failed")


async def _execute_generation_task(task: GenerationTask, account: GenerationAccount) -> None:
    run = agent_runs.get(task.run_id)
    shot = shots_db.get(task.scene_id)
    if not run or not shot:
        raise RuntimeError(f"Generation task state is missing: {task.run_id}/{task.scene_id}")
    try:
        await _generate_scene(task, account, run, shot)
    except (JimengCliGenerationFailed, ExternalProviderError) as exc:
        # Validate before the scheduler can authorize a new paid submission
        # or refund the accepted one based on another task's rejection.
        if _unrelated_task_failure(shot, exc):
            raise JimengCliTaskPending(shot.externalTaskId, detail="失败回执的任务编号缺失或不匹配") from exc
        # A plan, standalone order or trial owns its retry accounting even
        # after restart. Polling the original receipt and recreating a free,
        # unsubmitted canvas node are safe. A replacement needs a new attempt.
        key = run.idempotencyKey or ""
        if PLAN_RUN_KEY.fullmatch(key) or re.fullmatch(r"studio-take:[\w-]+:\d+:.+", key):
            if isinstance(exc, JimengCliGenerationFailed):
                # A second saveResourceRef failure would trigger a new
                # submission in handle_generation_failure.
                exc.requires_director_retry = exc.retry_with_new_submission or (
                    exc.retry_with_same_submission and (task.attempt >= 2 or not shot.externalTaskId)
                )
            elif getattr(exc, "clear_external_task", False) and exc.submit_id:
                exc.requires_director_retry = not (task.provider == NOVEL_PROVIDER and exc.code == "TARGET_NOT_FOUND")
        raise


async def _generate_scene(task: GenerationTask, account: GenerationAccount, run: AgentRun, shot: Shot) -> None:
    if shot.status in {"completed", "failed"}:
        return
    if shot.externalSubmissionUncertain and not shot.externalTaskId:
        raise JimengCliSubmissionUncertain("提交响应不确定，已停止自动重试以避免重复扣费")

    scene = next((item for item in run.scenes if item.id == task.scene_id), None)
    if not scene:
        raise RuntimeError(f"Scene is missing from Agent run: {task.scene_id}")

    remaining_run_seconds = generation_run_remaining_seconds(run)
    if remaining_run_seconds <= 0:
        await run_blocking('generation_expire', expire_generation_run, run)
        return
    # Track ownership for the full delivery deadline. Only ordinary video
    # tasks occupy the serial account slot; parallel models keep independent
    # leases while their official results are being queried.
    command_timeout_seconds = max(1, int(remaining_run_seconds))

    settings = await run_blocking('generation_settings', load_agent_settings)
    task_type = run_task_type(run)
    media_kind = task_media_kind(task_type)
    provider = task.provider or run_provider(run)
    # Polling an accepted task must not depend on local files. An image batch
    # can still need them for the next node, even while resuming this one.
    try:
        image_paths, video_paths, audio_paths = await run_blocking(
            "generation_reference_paths", get_run_reference_media, run,
        )
    except ExternalProviderError:
        if not shot.externalTaskId:
            raise
        image_paths, video_paths, audio_paths = [], [], []
    if not shot.externalTaskId and (image_paths or video_paths or audio_paths):
        logger.info("Generation %s sending references to %s: images=%d videos=%d audio=%d",
                    run.id, provider, len(image_paths), len(video_paths), len(audio_paths))
    shot.status = "generating"
    shot.progress = max(int(shot.progress or 0), 5)
    shot.error = None
    shot.attempts = task.attempt
    bind_shot_account(shot, account, provider)
    run.status = "generating"
    run.stage = PROVIDER_GENERATING_STAGES.get(provider, "jimeng_generating")
    if not run.generationStartedAt:
        run.generationStartedAt = time.time()
    run.error = None
    run.updatedAt = time.time()
    await sync_run_from_shots_async(run)

    scene_output_dir = app_config.OUTPUTS_DIR / run.id / scene.id

    async def persist_accepted_progress() -> None:
        try:
            await persist_runtime_state_async(run)
        except sqlite3.Error as exc:
            # The owner and receipt are still in memory. Return the poll to
            # the scheduler, whose failure handler persists them again.
            raise JimengCliTaskPending(shot.externalTaskId, detail="保存外部任务编号失败，将继续查询原任务") from exc

    async def record_external_update(update: JimengCliTaskUpdate) -> None:
        _check_receipt(shot, update.submit_id)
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
        if update.status in {"pending", "processing", "querying", "running", "in_progress", "queued", "queueing", "claimed"}:
            run.status = "generating"
            if provider == JIMENG_PROVIDER:
                run.stage = "jimeng_waiting_external"
            elif provider == MINIMAX_PROVIDER:
                run.stage = "minimax_waiting_external" if update.status == "queued" else "minimax_generating"
            elif provider in {ARK_PROVIDER, ZEXI_PROVIDER}:
                run.stage = f"{provider}_waiting_external" if update.status == "queued" else f"{provider}_generating"
            elif provider == NOVEL_PROVIDER:
                run.stage = "jimeng_waiting_external" if update.status in {"queued", "queueing"} else "jimeng_generating"
            else:
                run.stage = "local_waiting_worker" if update.status == "pending" else "local_generating"
            run.updatedAt = time.time()
        await persist_accepted_progress()

    async def record_external_task(submit_id: str) -> None:
        _check_receipt(shot, submit_id)
        shot.externalTaskId = submit_id
        shot.externalStatus = "querying"
        shot.externalSubmissionUncertain = False
        await persist_accepted_progress()
        await run_blocking(
            'provider_lock_release', provider_health.submission_accepted, provider, account.id, run.jimengModel or "",
        )

    async def record_submission_started() -> None:
        shot.externalSubmissionUncertain = True
        await persist_runtime_state_async(run)

    async def claim_novel_node(task_ref: str) -> None:
        try:
            claimed = await run_blocking(
                'novel_node_claim', get_state_store().claim_novel_node, run.id, shot.id, account.id, task_ref,
            )
        except sqlite3.Error as exc:
            raise JimengCliTaskPending(task_ref, detail="保存短剧提交状态失败，稍后核对原节点") from exc
        if not claimed:
            shot.novelPreparedNode = None
            raise JimengCliTaskPending(task_ref, detail="短剧节点已提交或状态已变更，将继续查询原任务")

    if provider in {MINIMAX_PROVIDER, ARK_PROVIDER, ZEXI_PROVIDER}:
        image_labels = []
        if task_type == "multimodal2video" and image_paths:
            image_labels = [
                slot["label"]
                for slot in build_reference_slots(run.imageIds, run.imageNames, run.imageRoles)
            ]
        generate = {
            MINIMAX_PROVIDER: minimax_provider.generate_minimax_media,
            ARK_PROVIDER: ark_provider.generate_ark_media,
            ZEXI_PROVIDER: zexi_provider.generate_zexi_media,
        }[provider]
        result = await generate(
            run=run,
            scene=scene,
            shot=shot,
            task_type=task_type,
            image_paths=image_paths,
            video_paths=video_paths,
            audio_paths=audio_paths,
            image_labels=image_labels,
            output_dir=scene_output_dir,
            on_submit=record_external_task,
            before_submit=record_submission_started,
            on_update=record_external_update,
            timeout_seconds=command_timeout_seconds,
        )
        apply_dreamina_result_to_shot(shot, result, scene_output_dir, media_kind)
    elif provider == COMFYUI_PROVIDER:
        result = await comfy_provider.generate_local_media(
            run=run,
            scene=scene,
            shot=shot,
            task_type=task_type,
            image_paths=image_paths,
            output_dir=scene_output_dir,
            on_submit=record_external_task,
            on_update=record_external_update,
            timeout_seconds=command_timeout_seconds,
        )
        apply_dreamina_result_to_shot(shot, result, scene_output_dir, media_kind)
    elif provider == NOVEL_PROVIDER:
        if task_type == "video_finalize":
            source_shot = follow_up_source_shot(run)
            if not shot.externalTaskId:
                if not source_shot or not (source_shot.accountId or "").startswith(novel_provider.LANE_ACCOUNT_PREFIX):
                    raise ExternalProviderError("找不到该样片对应的生成账号，无法转为正片", code="InvalidDraftOwner")
                if source_shot.accountId != account.id:
                    raise JimengAccountUnavailable("样片账号已变化，需在原画布上生成正片")
                if shot.sourceTaskRef and (
                    source_shot.accountId != shot.sourceAccountId or source_shot.externalTaskId != shot.sourceTaskRef
                ):
                    raise ExternalProviderError("原样片节点或生成账号已变化，无法转为正片", code="SourceChanged")
            result = await novel_provider.finalize_novel_draft(
                shot=shot,
                account=account,
                source_task_ref=(source_shot.externalTaskId if source_shot else "") or "",
                output_dir=scene_output_dir,
                on_submit=record_external_task,
                before_node_run=claim_novel_node,
                on_update=record_external_update,
                timeout_seconds=command_timeout_seconds,
            )
        elif task_type == "video_upscale":
            source_shot = follow_up_source_shot(run)
            source_path = follow_up_video_path(run.sourceRunId, source_shot)
            async with _verified_upscale_source(shot, source_path) as staged_source:
                result = await novel_provider.upscale_novel_video(
                    shot=shot,
                    account=account,
                    source_path=staged_source,
                    output_stem=source_path.stem,
                    target=run.resolution,
                    mode=getattr(run, "upscaleMode", "") or "fast",
                    output_dir=scene_output_dir,
                    on_submit=record_external_task,
                    before_submit=record_submission_started,
                    on_update=record_external_update,
                    timeout_seconds=command_timeout_seconds,
                )
        else:
            image_labels = []
            if task_type == "multimodal2video" and image_paths:
                image_labels = [
                    slot["label"]
                    for slot in build_reference_slots(run.imageIds, run.imageNames, run.imageRoles)
                ]
            result = await novel_provider.generate_novel_media(
                run=run,
                scene=scene,
                shot=shot,
                task_type=task_type,
                account=account,
                attempt=task.attempt,
                image_paths=image_paths,
                video_paths=video_paths,
                audio_paths=audio_paths,
                image_labels=image_labels,
                output_dir=scene_output_dir,
                on_submit=record_external_task,
                before_node_run=claim_novel_node,
                on_update=record_external_update,
                timeout_seconds=command_timeout_seconds,
            )
        apply_dreamina_result_to_shot(shot, result, scene_output_dir, media_kind)
    elif settings.jimengMode == "mock":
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
                run.imageIds,
                run.imageNames,
                run.imageRoles,
            )
            slot_pairs = format_reference_slot_pairs(slots)
            reference_instruction = (
                f"使用参考图片 {slot_pairs} 保持角色与场景一致。"
                "每次出现人物姓名或角色称呼时，后面必须立刻紧接对应 @image_file_N。"
            )

        try:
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
                    before_submit=record_submission_started,
                    on_submit=record_external_task,
                    on_update=record_external_update,
                    timeout_seconds=command_timeout_seconds,
                )
        except JimengCliComplianceConfirmationRequired:
            if not shot.externalTaskId:
                raise
            # A rejected status request does not cancel an acknowledged order.
            # Explicit terminal failures already raise JimengCliGenerationFailed.
            raise JimengCliTaskPending(
                shot.externalTaskId, detail="查询受合规确认限制，请管理员在原账号完成授权",
            ) from None
        except JimengCliOfficialLoginRequired as exc:
            replacement = await on_official_login_expired(task, account, shot, exc)
            if replacement is None:
                raise
            raise replacement from exc
        apply_dreamina_result_to_shot(shot, result, scene_output_dir, media_kind)
    else:
        raise RuntimeError(f"不支持的即梦接入模式：{settings.jimengMode}")

    await _persist_received_result(run)
    if run.stage == "result_ready":
        return
    await run_blocking('generation_refund', maybe_refund_failed_run, run)
    logger.info(
        "%s scene %s completed on account %s (attempt %s).",
        PROVIDER_LABELS.get(provider, provider),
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
            await run_blocking('generation_lease_release', get_state_store().release_jimeng_account_leases_for_run, run.id)
        return
    if shot.providerCredentialId and (shot.providerPausedAt or generation_run_remaining_seconds(run) <= 0):
        await run_blocking("provider_credential", _check_provider_credential, run, shot)
        if shot.providerPausedAt:
            shot.providerPausedSeconds += max(0, time.time() - shot.providerPausedAt)
            shot.providerPausedAt = None
    # Check the post-dispatch delivery deadline before trying to acquire an
    # account lease. A task that is still in the studio queue intentionally has
    # no deadline; once dispatched, an occupied account must not requeue it
    # forever without reaching the timeout guard or refund path.
    if generation_run_remaining_seconds(run) <= 0:
        await run_blocking('generation_expire', expire_generation_run, run)
        return

    provider = task.provider or JIMENG_PROVIDER
    if provider in {JIMENG_PROVIDER, NOVEL_PROVIDER} and shot.externalTaskId and shot.accountId != account.id:
        raise JimengCliTaskPending(shot.externalTaskId, detail="仅可使用原生成账号查询任务")
    if provider != JIMENG_PROVIDER:
        await _execute_generation_task(task, account)
        return
    try:
        await run_blocking('generation_account', get_state_store().get_jimeng_account, account.id)
    except RecordNotFoundError:
        await _execute_generation_task(task, account)
        return

    lease_id = f"jimeng-lease-{secrets.token_hex(12)}"
    claimed = {}
    bypass_queue = bool(task.bypass_queue) or run_allows_parallel(run)
    def claim():
        store = get_state_store()
        lease = store.acquire_jimeng_account_lease(
            lease_id=lease_id, account_id=account.id, run_id=task.run_id, scene_id=task.scene_id,
            max_concurrency=1, bypass_queue=bypass_queue,
            ttl_seconds=app_config.GENERATION_LEASE_TTL_SECONDS,
        )
        if lease is None:
            if store.has_jimeng_scene_lease(task.run_id, task.scene_id):
                # Usually left by a process that was killed mid-task; with the
                # heartbeat it expires within one TTL. This is not an upstream
                # rejection, so the shot keeps its submit id.
                raise JimengAccountLeaseBusy(
                    f"{task.run_id}/{task.scene_id}",
                    retry_delay_seconds=min(30.0, app_config.GENERATION_LEASE_TTL_SECONDS / 3),
                )
            raise JimengCliConcurrencyLimited('该即梦账号已由另一个执行进程占用')
        claimed.update(lease)
        store.update_jimeng_account(account.id, {'lastUsedAt': time.time(), 'lastError': None})
    heartbeat: Optional[asyncio.Task] = None
    try:
        await run_blocking('generation_lease_claim', claim)
        heartbeat = asyncio.create_task(
            renew_generation_lease(lease_id),
            name=f"dreamina-lease-{task.scene_id}",
        )
        await _execute_generation_task(task, account)
    finally:
        if heartbeat is not None:
            heartbeat.cancel()
            await asyncio.gather(heartbeat, return_exceptions=True)
        if claimed:
            await run_blocking('generation_lease_release', get_state_store().release_jimeng_account_lease, str(claimed['id']))


async def renew_generation_lease(lease_id: str) -> None:
    """Keep an executing task's lease alive until the task finishes."""
    while True:
        await asyncio.sleep(app_config.GENERATION_LEASE_HEARTBEAT_SECONDS)
        try:
            renewed = await run_blocking(
                'generation_lease_renew',
                get_state_store().renew_jimeng_account_lease,
                lease_id,
                ttl_seconds=app_config.GENERATION_LEASE_TTL_SECONDS,
            )
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("Could not renew Jimeng account lease %s.", lease_id, exc_info=True)
            continue
        if not renewed:
            # Released elsewhere (the run reached a terminal state).
            return


async def hold_uncertain_submission(run: AgentRun, shot: Shot, reason: str) -> None:
    if "提交响应不确定" not in reason:
        reason = f"提交响应不确定，已停止自动重试以避免重复扣费。{reason}"
    shot.status = "waiting"
    shot.progress = max(shot.progress, 5)
    shot.externalSubmissionUncertain = True
    shot.externalStatus = "submission_uncertain"
    shot.error = reason
    sync_run_from_shots(run, persist=False)
    run.status = "failed"
    run.stage = "manual_reconciliation"
    run.error = reason
    run.updatedAt = time.time()
    await persist_runtime_state_async(run)
    logger.error("Scene %s has an uncertain submission and requires manual reconciliation.", shot.id)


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
    if shot.status == "completed" and shot.videoUrl and run.status != "failed":
        # Lease cleanup and other local housekeeping can still raise after a
        # valid result arrived. Preserve it for the ordinary completion pass.
        logger.warning("Local bookkeeping failed after receiving scene %s. Keeping its result.", shot.id)
        if run.status != "completed":
            await _persist_received_result(run)
        return
    provider = task.provider or JIMENG_PROVIDER
    if isinstance(exc, JimengAccountLeaseBusy):
        # Nothing ran: the scene is still leased by another (usually dead)
        # executor. Leave the shot exactly as it is, submit id included.
        logger.warning(
            "Scene %s is still leased by another executor; it will run once that lease is released or expires.",
            task.scene_id,
        )
        return
    if isinstance(exc, (JimengCliConcurrencyLimited, JimengAccountUnavailable)):
        # A submitted shot must keep its upstream task: clearing the submit id
        # would lose the official result and later submit a second paid task.
        if provider == NOVEL_PROVIDER and getattr(exc, "clear_external_task", False):
            # The CLI explicitly rejected the paid command without accepting
            # it. Only the free canvas node exists.
            shot.externalTaskId = None
            shot.novelPreparedNode = None
            shot.novelNodeReceipt = None
        submitted = bool(shot.externalTaskId)
        shot.status = "waiting"
        shot.attempts = task.attempt
        bind_shot_account(shot, account, provider)
        shot.error = None
        if not submitted:
            shot.progress = 0
            shot.externalStatus = None
            shot.externalQueueAhead = None
            shot.externalQueuePosition = None
            shot.externalQueueTotal = None
            shot.externalEstimatedWaitSeconds = None
            shot.externalQueueUpdatedAt = None
            shot.externalSubmissionUncertain = False
        sync_run_from_shots(run, persist=False)
        run.status = "generating" if submitted else "queued"
        run.stage = (PROVIDER_ACTIVE_STAGES.get(provider, (None, "jimeng_waiting_external"))[1]
                     if submitted else PROVIDER_QUEUED_STAGES.get(provider, "jimeng_queued"))
        run.error = None
        run.updatedAt = time.time()
        await persist_runtime_state_async(run)
        if isinstance(exc, JimengAccountUnavailable):
            logger.warning(
                "Jimeng account %s is unavailable; scene %s returned to the head of the studio queue.",
                account.id,
                task.scene_id,
            )
        else:
            logger.info(
                "Jimeng account %s reached its upstream concurrency limit; scene %s returned to the studio queue.",
                account.id,
                task.scene_id,
            )
        return
    if isinstance(exc, ProviderCredentialsChanged):
        if not shot.providerPausedAt:
            _pause_for_credentials(run, shot, exc)
            await persist_runtime_state_async(run)
        return
    if isinstance(exc, JimengCliTaskPending):
        if generation_run_remaining_seconds(run) <= 0:
            await run_blocking('generation_expire', expire_generation_run, run)
            return
        if shot.externalTaskId and exc.submit_id != shot.externalTaskId:
            # Ignore the unrelated task's status and queue as well as its id.
            exc = JimengCliTaskPending(shot.externalTaskId, detail="返回的任务编号不匹配，继续核对原任务")
        shot.status = "waiting"
        shot.progress = max(shot.progress, 5)
        shot.attempts = task.attempt
        bind_shot_account(shot, account, provider)
        shot.externalTaskId = exc.submit_id
        shot.externalStatus = exc.status
        if exc.queue_info:
            shot.externalQueueAhead = exc.queue_info.tasks_ahead
            shot.externalQueuePosition = exc.queue_info.position
            shot.externalQueueTotal = exc.queue_info.total
            shot.externalEstimatedWaitSeconds = exc.queue_info.estimated_wait_seconds
        shot.externalQueueUpdatedAt = time.time()
        shot.error = generation_error_detail(exc)
        sync_run_from_shots(run, persist=False)
        run.status = "generating"
        run.stage = PROVIDER_ACTIVE_STAGES.get(provider, (None, "jimeng_waiting_external"))[1]
        run.error = None
        run.updatedAt = time.time()
        await persist_runtime_state_async(run)
        logger.info(
            "Jimeng scene %s remains pending upstream; the same task will be queried again.",
            task.scene_id,
        )
        return
    if isinstance(exc, JimengCliSubmissionUncertain):
        shot.attempts = task.attempt
        bind_shot_account(shot, account, provider)
        await hold_uncertain_submission(run, shot, generation_error_detail(exc))
        return
    shot.externalSubmissionUncertain = False
    shot.progress = 0
    shot.attempts = task.attempt
    bind_shot_account(shot, account, provider)
    shot.error = generation_error_detail(exc)
    if will_retry:
        if isinstance(exc, novel_provider.NovelVideoEditParametersRequired):
            shot.novelFollowSourceVideo = True
            shot.providerEstimatedCredits = None
            shot.providerCredits = None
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
        if isinstance(exc, novel_provider.NovelVideoEditParametersRequired) or getattr(exc, "clear_external_task", False):
            shot.externalTaskId = None
            shot.novelPreparedNode = None
            shot.novelNodeReceipt = None
            shot.externalStatus = "retrying"
            shot.externalQueueUpdatedAt = time.time()
        shot.status = "waiting"
        run.status = "generating"
        run.stage = "jimeng_retrying" if (task.provider or JIMENG_PROVIDER) == JIMENG_PROVIDER else "provider_retrying"
    else:
        shot.status = "failed"
        await run_blocking(
            'provider_lock', provider_health.record_failure,
            provider, account.id, run.jimengModel or "", shot.error, str(getattr(exc, "code", "") or ""),
        )
    run.updatedAt = time.time()
    await sync_run_from_shots_async(run)
    await run_blocking('generation_refund', maybe_refund_failed_run, run)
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
    novel_login_timeout_seconds=app_config.NOVEL_LOGIN_TIMEOUT_SECONDS,
)


def is_generation_account_available(account: GenerationAccount) -> bool:
    lane = account_provider(account)
    if lane == MINIMAX_PROVIDER:
        return minimax_provider.is_minimax_lane_available()
    if lane == ZEXI_PROVIDER:
        return zexi_settings.zexi_lane_status()["configured"]
    if lane == ARK_PROVIDER:
        return ark_provider.is_ark_lane_available()
    if lane == COMFYUI_PROVIDER:
        # The local database can still settle an existing receipt while the
        # PC is disconnected. Keep the offline lane closed to fresh orders
        # without checking the same heartbeat for every queued scene.
        return comfy_provider.worker_online() or any(
            shot.externalTaskId and shot.status == "waiting" and shot.engine == COMFYUI_PROVIDER
            for shot in tuple(shots_db.values())
        )
    if lane == NOVEL_PROVIDER:
        pool_id = novel_provider.pool_account_id(account.id)
        return (
            not jimeng_account_pool.account_change_running(pool_id)
            and not jimeng_account_pool.novel_login_running(pool_id)
            and novel_provider.is_lane_account_available(pool_id)
        )
    return jimeng_account_pool.is_available(
        account.id,
        allow_mock=load_agent_settings().jimengMode == "mock",
    )


def can_account_run_generation_task(task: GenerationTask, account: GenerationAccount) -> bool:
    account_lane = account_provider(account)
    if (task.provider or JIMENG_PROVIDER) != account_lane:
        return False
    if account_lane == COMFYUI_PROVIDER:
        shot = shots_db.get(task.scene_id)
        return bool(shot and shot.externalTaskId) or comfy_provider.worker_online()
    if account_lane == ZEXI_PROVIDER:
        run = agent_runs.get(task.run_id)
        shot = shots_db.get(task.scene_id)
        # Pausing a group stops new orders, not polling of paid tasks.
        return bool(shot and shot.externalTaskId) or not run or not zexi_settings.is_paused(run.jimengModel)
    if account_lane == NOVEL_PROVIDER:
        # A jimeng-novel node lives in one account's canvas: a task that
        # already has a node, and a sample-to-final conversion, can only
        # continue on the account that owns it.
        shot = shots_db.get(task.scene_id)
        run = agent_runs.get(task.run_id)
        required_account = None
        if shot and shot.externalTaskId:
            # An old or missing owner is not permission to poll on an
            # arbitrary account. Expiry never calls the provider.
            return shot.accountId == account.id or bool(run and generation_run_remaining_seconds(run) <= 0)
        elif run and run_task_type(run) == "video_finalize":
            source_shot = follow_up_source_shot(run)
            required_account = source_shot.accountId if source_shot else None
        return required_account is None or required_account == account.id
    if account_lane != JIMENG_PROVIDER:
        return True
    shot = shots_db.get(task.scene_id)
    if shot and shot.externalTaskId and shot.accountId != account.id:
        # The official CLI can only query a submit id on the account that
        # created it; another account would see an error or a false failure.
        # Past its delivery deadline the task only needs to expire (refund and
        # hand over to late reconciliation on its own account), which
        # execute_generation_task does before any lease or CLI call.
        run = agent_runs.get(task.run_id)
        return bool(run and run.status != "queued" and generation_run_remaining_seconds(run) <= 0)
    return jimeng_account_pool.can_run_task(
        account.id,
        requires_official=bool(task.requires_official),
        allow_mock=load_agent_settings().jimengMode == "mock",
    )


def jimeng_account_unfinished_shots(account_id: str) -> List[Shot]:
    """Submitted shots that still need this account to be queried or recovered."""
    owned_ids = {account_id, novel_provider.lane_account_id(account_id)}
    undelivered = {
        scene.id for run in list(agent_runs.values())
        if run.status == "generating" and run.stage == "result_ready"
        for scene in run.scenes
    }
    return [
        shot
        for shot in list(shots_db.values())
        if shot.externalTaskId
        and shot.accountId in owned_ids
        and (
            shot.status not in {"completed", "failed"}
            or shot.id in undelivered
            or (shot.externalReconciliationState or "").strip().lower() == "pending"
        )
    ]


async def delete_jimeng_account(
    account_id: str, *, actor: str,
    authorize: Optional[Callable[[Any, sqlite3.Connection], object]] = None,
) -> None:
    """Delete a disabled pool account that no task depends on any more.

    Raises RecordNotFoundError, JimengAccountInUse (work or logins still
    depend on it) or JimengAccountPoolError (configured on the server).
    """
    await run_blocking('jimeng_account_check_delete', jimeng_account_pool.check_deletable, account_id)
    lane_ids = (account_id, novel_provider.lane_account_id(account_id))
    running = sum(
        int(account.get("active") or 0)
        for account in generation_scheduler.snapshot()["accounts"]
        if account["id"] in lane_ids
    )
    if running:
        raise JimengAccountInUse(f"该账号还有 {running} 个任务正在执行，请等任务结束后再删除")
    unfinished = jimeng_account_unfinished_shots(account_id)
    if unfinished:
        raise JimengAccountInUse(
            f"该账号上还有 {len(unfinished)} 个已提交的任务未完成或正在回收结果，"
            "只能用这个账号查询，请等它们结束后再删除"
        )
    async def remove_and_unregister():
        await run_blocking(
            'jimeng_account_delete', jimeng_account_pool.delete_account, account_id, actor=actor, authorize=authorize,
        )
        for lane_id in lane_ids:
            generation_scheduler.unregister_account(lane_id)
        novel_provider.resume_account(account_id)

    async with jimeng_account_pool.deletion_guard(account_id):
        # A disconnected browser must not strand either scheduler lane
        # after the database and local login have been removed.
        await finish_before_cancel(remove_and_unregister())


def generation_task_slot_holder(task: GenerationTask) -> Optional[str]:
    """Account whose upstream slot a submitted task already occupies.

    Such a task can only be queried on that account and counts against its
    limit while it waits to be resumed.
    """
    if (task.provider or JIMENG_PROVIDER) not in {JIMENG_PROVIDER, NOVEL_PROVIDER, COMFYUI_PROVIDER}:
        return None
    shot = shots_db.get(task.scene_id)
    if shot is None or not shot.externalTaskId or not shot.accountId:
        return None
    return shot.accountId


def generation_task_capacity_group(task: GenerationTask) -> str:
    """Upstream quota group: Jimeng counts video and image tasks separately."""
    run = agent_runs.get(task.run_id)
    return run_media_kind(run) if run else "video"


def generation_task_compat_key(task: GenerationTask) -> Optional[tuple]:
    """Fresh Jimeng tasks fit the same accounts when they share this key."""
    if (task.provider or JIMENG_PROVIDER) != JIMENG_PROVIDER:
        return None
    shot = shots_db.get(task.scene_id)
    if shot is not None and shot.externalTaskId:
        return None
    return (JIMENG_PROVIDER, bool(task.requires_official))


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
    parallel_account_limit=app_config.JIMENG_PARALLEL_ACCOUNT_LIMIT or None,
    task_slot_holder=generation_task_slot_holder,
    capacity_group=generation_task_capacity_group,
    task_compat_key=generation_task_compat_key,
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


def agent_run_with_queue_info(run: AgentRun, *, shot_lookup=None) -> AgentRun:
    synced_run = sync_run_from_shots(run.model_copy(deep=True), persist=False, shot_lookup=shot_lookup)
    provider = run_provider(synced_run)
    if provider == JIMENG_PROVIDER:
        official_queue_info = summarize_official_queues(live_official_queues(synced_run))
    else:
        official_queue_info = summarize_official_queues(
            live_official_queues(synced_run),
            phase=f"{provider}_upstream",
            source=provider,
        )

    details = None if synced_run.status in {'completed', 'failed', 'cancelled'} else generation_scheduler.queue_details(synced_run.id)
    is_direct_dispatch = bool(
        details is not None
        and details.get("position") is None
        and details.get("concurrency") is None
    )
    if provider != JIMENG_PROVIDER:
        phase = "provider_lane"
    else:
        phase = "direct_submission" if (run_allows_parallel(synced_run) or is_direct_dispatch) else "video_generation"

    queue_info = None
    if details is not None:
        if details["runActive"] > 0:
            queue_status = "processing"
        elif details["runQueued"] > 0:
            queue_status = "submitting" if (phase == "direct_submission" or is_direct_dispatch) else "queued"
        else:
            queue_status = "retrying"
        queue_details = {key: value for key, value in details.items() if key != "provider"}
        queue_info = AgentQueueInfo(
            phase=phase,
            status=queue_status,
            source=provider if provider != JIMENG_PROVIDER else "studio",
            **queue_details,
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
            # External providers show one status card: the lane queue while
            # the task is in it, then the upstream status.
            "officialQueue": (
                official_queue_info
                if provider == JIMENG_PROVIDER or queue_info is None
                else None
            ),
            "upstreamOfficialQueue": upstream_official_queue_info,
        }
    )
