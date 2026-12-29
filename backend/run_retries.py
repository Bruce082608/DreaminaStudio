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
    from .generation_errors import failure_allows_auto_retry
    from .performance import finish_before_cancel, run_blocking
    from .schemas import AgentCreatePayload, AgentRun, AgentRunAutoRetry, UserRecord
    from .state_store import PLAN_RUN_KEY, RecordNotFoundError
    from .studio_intent import DirectorTurn
except ImportError:  # pragma: no cover
    import account_service
    import agent_service
    import studio_actions, video_service
    from app_config import get_state_store
    from billing_service import retry_refund_verified
    from deps import revalidate_session
    from dreamina_capabilities import VIDEO_TASK_TYPES
    from generation_errors import failure_allows_auto_retry
    from performance import finish_before_cancel, run_blocking
    from schemas import AgentCreatePayload, AgentRun, AgentRunAutoRetry, UserRecord
    from state_store import PLAN_RUN_KEY, RecordNotFoundError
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


def _confirmed_failure(run: AgentRun) -> bool:
    return (
        run.status == "failed"
        and run.stage not in {"manual_reconciliation", "manual_refunded"}
        and failure_allows_auto_retry(run.error)
        and all(failure_allows_auto_retry(scene.error) for scene in run.scenes)
    )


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
    state = get_state_store().get_agent_run_retry(run.autoRetryRootId or run.id)
    if state and state["run_id"] != run.id:
        try:
            run = video_service.get_run(state["run_id"], user)
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
            # The latest attempt may have been deleted while this request was reading it.
            state = None
    can_start = _confirmed_failure(run) and retry_refund_verified(get_state_store(), None, run)
    if state or can_start:
        run.autoRetry = AgentRunAutoRetry(
            canStart=can_start,
            enabled=bool(state and state["enabled"] and run.status not in {"completed", "cancelled"}),
            stopped=bool(state and not state["enabled"] and not state["error"] and run.status in {"queued", "generating"}),
            attempts=state["attempts"] if state else 0,
            error=state["error"] if state else None,
        )
    return run


async def update_retry(
    run_id: str, user: UserRecord, enabled: bool, *, director_turn: Optional[DirectorTurn] = None,
) -> AgentRun:
    run = await run_blocking("retry_run_load", video_service.get_run, run_id, user)
    if run.userId != user.id:
        raise HTTPException(status_code=403, detail="只能管理自己的自动重试")
    key = PLAN_RUN_KEY.fullmatch(run.idempotencyKey or "")
    if not key:
        return await run_blocking("retry_run_update", set_enabled, run_id, user, enabled, director_turn=director_turn)
    if enabled:
        raise HTTPException(status_code=409, detail="请在 AI 导演方案中管理自动跟进")
    await finish_before_cancel(studio_actions.stop_plan_shot_retry(key[1], int(key[2]), user))
    return await run_blocking("retry_run_load", get_run, run_id, user)


def set_enabled(
    run_id: str, user: UserRecord, enabled: bool, *, director_turn: Optional[DirectorTurn] = None,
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
            run = AgentRun(**store.get_agent_run(state["run_id"], connection=connection))
            if run.userId != user.id:
                raise HTTPException(status_code=403, detail="只能管理自己的自动重试")
        if enabled and not (state and state["enabled"]) and not _confirmed_failure(run):
            detail = UNCERTAIN_SUBMISSION if run.status == "failed" else "视频生成失败后可开启自动重试"
            raise HTTPException(status_code=409, detail=detail)
        if enabled and run.status == "failed" and not retry_refund_verified(store, connection, run):
            raise HTTPException(status_code=409, detail=REFUND_UNVERIFIED)
        if director_turn and enabled:
            director_turn.check_target(run.id, run.updatedAt)
            store.bind_director_submission(connection, user.id, director_turn.conversation_id, director_turn,
                                           run_id=run.id)
        if state or enabled:
            store.set_agent_run_retry(
                root_id, run.id, enabled, run.creditCost or run.estimatedCreditCost or None, connection=connection,
            )
    agent_service.publish_run_event(agent_service.agent_run_storage_payload(run))
    return get_run(run_id, user)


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


async def _finish(run: AgentRun, error: str | None = None) -> None:
    await run_blocking("auto_retry_finish", get_state_store().finish_agent_run_retry, run.id, error)
    if error:
        payload = agent_service.agent_run_storage_payload(run)
        agent_service.publish_run_event(payload)
        # The failure stayed silent while a retry was pending; report it now.
        await run_blocking("auto_retry_notice", account_service.notify_retries_stopped, payload)


async def dispatch_ready_retries() -> None:
    store = get_state_store()
    ready = await run_blocking("auto_retry_list", store.list_ready_agent_run_retries, time.time())
    busy = set(agent_service.generation_scheduler.active_run_ids())
    for payload, max_credit_cost in ready:
        run = AgentRun(**payload)
        if run.status != "failed":
            await _finish(run)
            continue
        if run.id in busy or any(scene.status == "reconciling" for scene in run.scenes):
            continue
        if not _confirmed_failure(run):
            await _finish(run, UNCERTAIN_SUBMISSION)
            continue
        if run.creditChargedAt and run.creditCost > 0 and not run.creditRefundedAt:
            continue
        try:
            if not await run_blocking("auto_retry_ledger", retry_refund_verified, store, None, run):
                await _finish(run, REFUND_UNVERIFIED)
                continue
            user = UserRecord(**await run_blocking("auto_retry_user", store.get_user, user_id=run.userId))
            if user.status != "active":
                await _finish(run, "当前账户不可用，自动重试已暂停")
                continue
            original = await run_blocking("auto_retry_payload", _original_payload, run)
            await video_service.create_run(
                original, user, max_credit_cost=max_credit_cost, auto_retry_from=run,
            )
        except video_service.AutoRetryChangedError:
            continue
        except HTTPException as exc:
            delay = (exc.headers or {}).get("Retry-After", "")
            if exc.status_code in {429, 503} and delay.isdigit():
                await run_blocking(
                    "auto_retry_defer", store.defer_agent_run_retry, run.id,
                    time.time() + max(int(delay), DISPATCH_INTERVAL_SECONDS),
                )
            else:
                await _finish(run, str(exc.detail))
        except ValidationError:
            await _finish(run, "原任务参数已无法重新提交，请在创作台调整参数后生成")
        except RecordNotFoundError:
            await _finish(run, "任务所属账户不存在，自动重试已暂停")
        except Exception:
            logger.exception("Could not resubmit workspace run %s", run.id)


async def retry_worker() -> None:
    while True:
        try:
            await dispatch_ready_retries()
        except Exception:
            logger.exception("Workspace auto-retry dispatch failed")
        await asyncio.sleep(DISPATCH_INTERVAL_SECONDS)
