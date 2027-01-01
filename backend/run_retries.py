"""Follow failed workspace videos using the original run's saved inputs."""

import asyncio
import logging
import time
from typing import Optional

from fastapi import HTTPException
from pydantic import ValidationError

try:
    from . import account_service, agent_service, studio_actions, video_service
    from .app_config import get_state_store
    from .billing_service import retry_refund_verified
    from .deps import revalidate_session
    from .dreamina_capabilities import VIDEO_TASK_TYPES
    from .generation_errors import INPUT_CHANGE_NOTICE, failure_kind, retry_blocking_failure
    from .performance import finish_before_cancel, run_blocking
    from .schemas import AgentCreatePayload, AgentRun, AgentRunAutoRetry, UserRecord
    from .state_store import PLAN_RUN_KEY, ReadyRetry, RecordNotFoundError
    from .studio_intent import DirectorTurn
except ImportError:  # pragma: no cover
    import account_service
    import agent_service
    import studio_actions, video_service
    from app_config import get_state_store
    from billing_service import retry_refund_verified
    from deps import revalidate_session
    from dreamina_capabilities import VIDEO_TASK_TYPES
    from generation_errors import INPUT_CHANGE_NOTICE, failure_kind, retry_blocking_failure
    from performance import finish_before_cancel, run_blocking
    from schemas import AgentCreatePayload, AgentRun, AgentRunAutoRetry, UserRecord
    from state_store import PLAN_RUN_KEY, ReadyRetry, RecordNotFoundError
    from studio_intent import DirectorTurn

logger = logging.getLogger("dreamina_backend")
DISPATCH_INTERVAL_SECONDS = 5.0
UNCERTAIN_SUBMISSION = "上游提交结果待确认，自动重试已暂停"
REFUND_UNVERIFIED = "原任务退款尚未到账或流水不匹配，自动重试已暂停，请联系管理员核对"


def _supports_retry(run: AgentRun) -> bool:
    return (
        run.creationMode == "single"
        and len(run.scenes) == 1
        and agent_service.run_task_type(run) in VIDEO_TASK_TYPES
        and not run.sourceRunId
        and not PLAN_RUN_KEY.fullmatch(run.idempotencyKey or "")
    )


def _retry_block(run: AgentRun) -> str | None:
    if run.status != "failed":
        return "视频生成失败后可开启自动重试"
    if run.stage in {"manual_reconciliation", "manual_refunded"}:
        return UNCERTAIN_SUBMISSION
    if reason := retry_blocking_failure(run.error, *(scene.error for scene in run.scenes)):
        return UNCERTAIN_SUBMISSION if failure_kind(reason) == "submission_uncertain" else INPUT_CHANGE_NOTICE
    return None


def get_run(run_id: str, user: UserRecord, *, follow: bool = True) -> AgentRun:
    run = video_service.get_run(run_id, user)
    if run.userId != user.id:
        return run
    if key := PLAN_RUN_KEY.fullmatch(run.idempotencyKey or ""):
        retry = studio_actions.plan_run_auto_retry(run, get_state_store().get_studio_action(key[1]))
        return run.model_copy(update={"autoRetry": retry})
    if not follow or not _supports_retry(run):
        return run
    if not run.autoRetryRootId and run.status in {"queued", "generating"}:
        return run
    store = get_state_store()
    with store.transaction(immediate=False) as connection:
        state = store.get_agent_run_retry(run.autoRetryRootId or run.id, connection=connection)
        try:
            revision = store.retry_revision(state["run_id"] if state else run.id, connection=connection)
        except RecordNotFoundError as exc:
            raise HTTPException(404, "生成任务不存在") from exc
    if state and state["run_id"] != run.id:
        try:
            run = video_service.get_run(state["run_id"], user)
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
            # The latest attempt may have been deleted while this request was reading it.
            state = None
            revision = None
    can_start = revision is not None and not _retry_block(run) and retry_refund_verified(store, None, run)
    if state or can_start:
        run.autoRetry = AgentRunAutoRetry(
            canStart=can_start,
            revision=revision if can_start else None,
            enabled=bool(state and state["enabled"] and run.status not in {"completed", "cancelled"}),
            stopped=bool(state and not state["enabled"] and not state["error"] and run.status in {"queued", "generating"}),
            attempts=state["attempts"] if state else 0,
            error=state["error"] if state else None,
        )
    return run


async def update_retry(
    run_id: str, user: UserRecord, enabled: bool, *, expected_revision: Optional[int] = None,
    director_turn: Optional[DirectorTurn] = None,
) -> AgentRun:
    if enabled and director_turn and expected_revision is None:
        def current_revision():
            store = get_state_store()
            with store.connection() as db:
                return store.retry_revision(run_id, connection=db)
        try:
            expected_revision = await run_blocking("director_retry_revision", current_revision)
        except RecordNotFoundError as exc:
            raise HTTPException(404, "任务不存在") from exc
    operation = _apply_retry(run_id, user, enabled, expected_revision, director_turn)
    # The initial read and stop must survive a disconnect together. Shielding
    # each database call separately leaves a cancellation gap between them.
    if not enabled:
        return await finish_before_cancel(operation)
    return await operation


async def _apply_retry(
    run_id: str, user: UserRecord, enabled: bool, expected_revision: Optional[int],
    director_turn: Optional[DirectorTurn],
) -> AgentRun:
    run = await run_blocking("retry_run_load", video_service.get_run, run_id, user)
    if run.userId != user.id:
        raise HTTPException(status_code=403, detail="只能管理自己的自动重试")
    key = PLAN_RUN_KEY.fullmatch(run.idempotencyKey or "")
    if not key:
        return await run_blocking("retry_run_update", set_enabled, run_id, user, enabled,
                                  expected_revision=expected_revision, director_turn=director_turn)
    if enabled:
        raise HTTPException(status_code=409, detail="请在 AI 导演方案中管理自动跟进")
    await studio_actions.stop_plan_shot_retry(key[1], int(key[2]), user)
    return await run_blocking("retry_run_load", get_run, run_id, user)


def set_enabled(
    run_id: str, user: UserRecord, enabled: bool, *, expected_revision: Optional[int] = None,
    director_turn: Optional[DirectorTurn] = None,
) -> AgentRun:
    store = get_state_store()
    with store.transaction() as connection:
        revalidate_session(store, user, connection)
        try:
            run = AgentRun(**store.get_agent_run(run_id, connection=connection))
        except RecordNotFoundError as exc:
            raise HTTPException(status_code=404, detail="生成任务不存在") from exc
        if run.userId != user.id:
            raise HTTPException(status_code=403, detail="只能管理自己的自动重试")
        if not _supports_retry(run):
            raise HTTPException(status_code=409, detail="该任务不支持在创作台自动重试")
        root_id = run.autoRetryRootId or run.id
        state = store.get_agent_run_retry(root_id, connection=connection)
        if state and state["run_id"] != run.id:
            if enabled:
                raise HTTPException(409, "已有新的重试任务，请刷新并核对当前任务后再开启")
            run = AgentRun(**store.get_agent_run(state["run_id"], connection=connection))
            if run.userId != user.id:
                raise HTTPException(status_code=403, detail="只能管理自己的自动重试")
        if enabled and (run.status == "failed" or not (state and state["enabled"])):
            if detail := _retry_block(run):
                raise HTTPException(status_code=409, detail=detail)
        if enabled and run.status == "failed" and not retry_refund_verified(store, connection, run):
            raise HTTPException(status_code=409, detail=REFUND_UNVERIFIED)
        already_enabled = bool(state and state["enabled"])
        if enabled:
            revision = store.retry_revision(run.id, connection=connection)
            if director_turn:
                store.bind_director_submission(connection, user.id, director_turn.conversation_id, director_turn,
                                               run_id=run.id)
            if not already_enabled and (expected_revision or 0) != revision:
                # Older clients can start an untouched task. A newer stop or
                # attempt must never be overridden by an unversioned replay.
                raise HTTPException(409, "重试状态已更新，请刷新或更新客户端，核对当前任务后再开启")
        # Replaying an enable cannot reset a provider's retry-after delay.
        # A stop that arrives before the first enable must still advance the revision.
        if (enabled and not already_enabled) or (not enabled and (state or run.status == "failed")):
            store.set_agent_run_retry(
                root_id, run.id, enabled, run.creditCost, connection=connection,
            )
    updated = get_run(run_id, user)
    event = agent_service.agent_run_storage_payload(run)
    # A switch can change without media progress or a new updatedAt. Notify
    # other clients explicitly, but never persist this derived view on a run.
    if updated.id == run.id and updated.autoRetry:
        event["autoRetry"] = updated.autoRetry.model_dump(mode="json")
    agent_service.publish_run_event(event)
    return updated


def _original_payload(run: AgentRun) -> AgentCreatePayload:
    try:
        agent_service.get_run_reference_media(run)
    except agent_service.ExternalProviderError as exc:
        raise HTTPException(status_code=400, detail="原任务的参考素材已缺失，请补齐素材后重新生成") from exc
    fields = run.model_dump(include=set(AgentCreatePayload.model_fields))
    fields["folderKey"] = run.folderKey or ""
    if run.taskType == "multiframe2video":
        # Multiframe totals can exceed the regular duration field's limit.
        # The generation request derives its total from the saved segments.
        fields["duration"] = 5
    return AgentCreatePayload(**fields)


async def _finish(run: AgentRun, revision: int, error: str | None = None) -> None:
    changed = await run_blocking(
        "auto_retry_finish", get_state_store().finish_agent_run_retry, run.id, error, expected_revision=revision,
    )
    if changed and error:
        payload = agent_service.agent_run_storage_payload(run)
        agent_service.publish_run_event(payload)
        # The failure stayed silent while a retry was pending; report it now.
        await run_blocking("auto_retry_notice", account_service.notify_retries_stopped, payload)


async def _dispatch_retry(item: ReadyRetry, busy: set[str]) -> None:
    store = get_state_store()
    revision = item.revision
    try:
        run = AgentRun(**item.payload) if item.payload is not None else None
    except ValidationError:
        run = None
    if (run is None or not _supports_retry(run)
            or (item.max_credit_cost is not None and not isinstance(item.max_credit_cost, int))):
        # Do not log user input or send notifications based on an unreadable record.
        changed = await run_blocking(
            "auto_retry_finish", store.finish_agent_run_retry, item.run_id,
            "原任务记录异常，已暂停自动重试，请联系管理员核对", expected_revision=revision,
        )
        if changed:
            logger.error("Paused workspace retry for unreadable run %s", item.run_id)
        return
    if run.status != "failed":
        await _finish(run, revision)
        return
    if run.id in busy or any(scene.status == "reconciling" for scene in run.scenes):
        return
    if reason := _retry_block(run):
        await _finish(run, revision, reason)
        return
    if run.creditChargedAt and run.creditCost > 0 and not run.creditRefundedAt:
        return
    try:
        if not await run_blocking("auto_retry_ledger", retry_refund_verified, store, None, run):
            await _finish(run, revision, REFUND_UNVERIFIED)
            return
        user = UserRecord(**await run_blocking("auto_retry_user", store.get_user, user_id=run.userId))
        if user.status != "active":
            await _finish(run, revision, "当前账户不可用，自动重试已暂停")
            return
        original = await run_blocking("auto_retry_payload", _original_payload, run)
        # Legacy switches can retain the initial price after a cheaper
        # attempt was confirmed, or NULL when the original was free.
        ceiling = min(run.creditCost, item.max_credit_cost or 0)
        await video_service.create_run(
            original, user, max_credit_cost=ceiling, auto_retry_from=run, auto_retry_revision=revision,
        )
    except video_service.AutoRetryChangedError:
        return
    except HTTPException as exc:
        delay = (exc.headers or {}).get("Retry-After", "")
        if exc.status_code in {429, 503} and delay.isdigit():
            await run_blocking(
                "auto_retry_defer", store.defer_agent_run_retry, run.id,
                time.time() + max(int(delay), DISPATCH_INTERVAL_SECONDS), expected_revision=revision,
            )
        else:
            await _finish(run, revision, str(exc.detail))
    except ValidationError:
        await _finish(run, revision, "原任务参数已无法重新提交，请在创作台调整参数后生成")
    except RecordNotFoundError:
        await _finish(run, revision, "任务所属账户不存在，自动重试已暂停")


async def dispatch_ready_retries() -> None:
    ready = await run_blocking("auto_retry_list", get_state_store().list_ready_agent_run_retries, time.time())
    busy = set(agent_service.generation_scheduler.active_run_ids())
    for item in ready:
        try:
            await _dispatch_retry(item, busy)
        except Exception:
            logger.exception("Could not resubmit workspace run %s", item.run_id)


async def retry_worker() -> None:
    while True:
        try:
            await dispatch_ready_retries()
        except Exception:
            logger.exception("Workspace auto-retry dispatch failed")
        await asyncio.sleep(DISPATCH_INTERVAL_SECONDS)
