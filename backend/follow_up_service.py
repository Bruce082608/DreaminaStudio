"""Follow-up services on a finished video: sample -> final video, video upscale.

Both run on the jimeng-novel provider and are created from an existing result
(a history card), never from the creation form:

- ``finalize`` turns a finished 480p sample (Seedance 2.5 or Kling 4.5) into its
  1080p final video. Prompt, references, duration and ratio are inherited from the sample
  node, which lives in the canvas of the Jimeng account that generated it, so
  the conversion always runs on that same account. Samples can be converted
  for seven days.
- ``upscale`` raises the resolution of any finished video stored on the site.

A follow-up is an ordinary run (own charge, own history card, same refund
rules) that points at its source through ``sourceRunId``.
"""
import secrets
import sqlite3
import time
from typing import Any, Callable, Dict, Optional

from fastapi import HTTPException

try:
    from . import agent_service, novel_provider, upload_service, video_service
    from .app_config import get_state_store
    from .billing import calculate_novel_video_credit_cost, calculate_video_upscale_credit_cost
    from .billing_service import load_generation_pricing, retry_refund_verified
    from .dreamina_capabilities import (
        FOLLOW_UP_TASK_TYPE_LABELS,
        NOVEL_DRAFT_FINAL_MODELS,
        NOVEL_PROVIDER,
        NOVEL_UPSCALE_MODEL,
        VIDEO_FINALIZE_RESOLUTION,
        VIDEO_UPSCALE_MODES,
        VIDEO_UPSCALE_RESOLUTIONS,
    )
    from .generation_providers import PROVIDER_QUEUED_STAGES, assert_provider_ready
    from .model_availability import assert_model_available
    from .novel_provider import decode_task_ref
    from .performance import run_blocking
    from .roles import is_admin_role
    from .runtime_state import agent_runs, agent_submission_lock, shots_db
    from .schemas import AgentRun, AgentRunScene, Shot, UserRecord
    from .settings_service import assert_task_submission_allowed
    from .state_store import RecordNotFoundError, StateStore
except ImportError:  # pragma: no cover - flat layout fallback
    import agent_service
    import novel_provider
    import upload_service
    import video_service
    from app_config import get_state_store
    from billing import calculate_novel_video_credit_cost, calculate_video_upscale_credit_cost
    from billing_service import load_generation_pricing, retry_refund_verified
    from dreamina_capabilities import (
        FOLLOW_UP_TASK_TYPE_LABELS,
        NOVEL_DRAFT_FINAL_MODELS,
        NOVEL_PROVIDER,
        NOVEL_UPSCALE_MODEL,
        VIDEO_FINALIZE_RESOLUTION,
        VIDEO_UPSCALE_MODES,
        VIDEO_UPSCALE_RESOLUTIONS,
    )
    from generation_providers import PROVIDER_QUEUED_STAGES, assert_provider_ready
    from model_availability import assert_model_available
    from novel_provider import decode_task_ref
    from performance import run_blocking
    from roles import is_admin_role
    from runtime_state import agent_runs, agent_submission_lock, shots_db
    from schemas import AgentRun, AgentRunScene, Shot, UserRecord
    from settings_service import assert_task_submission_allowed
    from state_store import RecordNotFoundError, StateStore

FOLLOW_UP_KINDS = {"finalize": "video_finalize", "upscale": "video_upscale"}
# A sample can be converted for seven days (official for Seedance; the CLI
# states no deadline for Kling, so the same limit applies there); stop one hour early so a request
# accepted (and charged) here is not refused upstream a moment later.
DRAFT_VALID_SECONDS = 7 * 24 * 3600 - 3600
# Short side of each resolution label, to require a real upscale.
RESOLUTION_SHORT_SIDES = {
    "480p": 480, "720p": 720, "768p": 768, "1080p": 1080, "2k": 1440, "4k": 2160,
}
UPSCALE_MODE_LABELS = {"fast": "快速版", "standard": "标准版", "cinema": "影院版"}


def _source_run_and_shot(source_run_id: str, user: UserRecord) -> tuple[AgentRun, Shot]:
    run = agent_runs.get(source_run_id) or agent_service.load_agent_run_from_store(source_run_id)
    if not run:
        raise HTTPException(status_code=404, detail="原任务不存在")
    if run.userId != user.id:
        raise HTTPException(status_code=403, detail="只能处理自己的生成结果")
    if run.status != "completed" or (run.mediaType or "video") != "video" or not run.scenes:
        raise HTTPException(status_code=409, detail="只有已完成的视频可以执行该操作")
    shot = shots_db.get(run.scenes[0].id)
    if not shot or not shot.videoUrl:
        raise HTTPException(status_code=409, detail="原视频文件不存在或已被清理")
    # A UI or a scheduler update can change the cached objects while we quote.
    return run.model_copy(deep=True), shot.model_copy(deep=True)


def _source_seconds(run: AgentRun) -> int:
    return max(int(run.duration or 0), 1)


def quote_follow_up(
    source: AgentRun,
    kind: str,
    *,
    resolution: str = "",
    mode: str = "",
) -> Dict[str, Any]:
    """Validated parameters and site price of one follow-up on ``source``."""
    if kind not in FOLLOW_UP_KINDS:
        raise HTTPException(status_code=400, detail="不支持的后续操作")
    pricing = load_generation_pricing()
    seconds = _source_seconds(source)
    if kind == "finalize":
        final_model = NOVEL_DRAFT_FINAL_MODELS.get(source.jimengModel)
        if not final_model:
            raise HTTPException(status_code=409, detail="只有 Seedance 2.5 或可灵 4.5 的样片可以转为正片")
        if time.time() - float(source.createdAt or 0) > DRAFT_VALID_SECONDS:
            raise HTTPException(status_code=409, detail="该样片已超过 7 天有效期，无法再转为正片")
        return {
            "model": final_model,
            "resolution": VIDEO_FINALIZE_RESOLUTION,
            "mode": "",
            "credits": calculate_novel_video_credit_cost(
                final_model, VIDEO_FINALIZE_RESOLUTION, seconds,
                prices=pricing.novelVideoModels,
            ),
        }
    target = (resolution or "").strip().lower()
    version = (mode or "fast").strip().lower()
    if target not in VIDEO_UPSCALE_RESOLUTIONS or version not in VIDEO_UPSCALE_MODES:
        raise HTTPException(status_code=400, detail="不支持的超分分辨率或版本")
    source_side = RESOLUTION_SHORT_SIDES.get((source.resolution or "").lower())
    if source_side and RESOLUTION_SHORT_SIDES[target] <= source_side:
        raise HTTPException(status_code=400, detail=f"目标分辨率必须高于原视频的 {source.resolution}")
    return {
        "model": NOVEL_UPSCALE_MODEL,
        "resolution": target,
        "mode": version,
        "credits": calculate_video_upscale_credit_cost(
            version, target, seconds, prices=pricing.videoUpscale,
        ),
    }


def _fingerprint_source(source: AgentRun, shot: Shot) -> tuple[str, tuple]:
    path = agent_service.follow_up_video_path(source.id, shot)
    if not path:
        raise HTTPException(status_code=409, detail="原视频文件不存在或已被清理，无法超分")
    try:
        return upload_service.fingerprint_video(path)
    except OSError as exc:
        raise HTTPException(status_code=409, detail="读取原视频失败，本次未扣费，请刷新后重试") from exc


def _check_source_at_commit(
    store: StateStore, connection: sqlite3.Connection, child: AgentRun, source: AgentRun, shot: Shot,
    file_identity: Optional[tuple],
) -> None:
    """The debit, source dependency and single sale of a final node commit together."""
    changed = "原视频或生成账号已变化，本次未扣费，请刷新后重试"
    try:
        current = AgentRun(**store.get_agent_run(source.id, connection=connection))
        saved = store.get_shot(shot.id, connection=connection)
    except RecordNotFoundError as exc:
        raise HTTPException(status_code=409, detail=changed) from exc
    if (
        current.userId != child.userId or current.status != "completed" or current.mediaType != source.mediaType
        or current.jimengModel != source.jimengModel or current.resolution != source.resolution
        or current.duration != source.duration or current.createdAt != source.createdAt
        or not current.scenes or current.scenes[0].id != shot.id
        or saved["runId"] != current.id or saved["status"] != "completed"
        or saved.get("videoUrl") != shot.videoUrl or saved.get("accountId") != shot.accountId
        or saved.get("externalTaskId") != shot.externalTaskId
    ):
        raise HTTPException(status_code=409, detail=changed)
    # Two clients can mint different HTTP keys for the same paid provider
    # operation. The CLI resumes an upscale by source, resolution and mode.
    upscale = child.taskType == "video_upscale"
    for payload in store.list_follow_up_runs(source.id, child.userId, connection=connection):
        if payload["id"] == child.id or payload.get("taskType") != child.taskType:
            continue
        prior = AgentRun(**payload)
        if upscale and (
            prior.resolution != child.resolution or (prior.upscaleMode or "fast") != child.upscaleMode
        ):
            continue
        if prior.status in {"failed", "cancelled"} and retry_refund_verified(store, connection, prior):
            continue
        if upscale:
            raise HTTPException(status_code=409, detail="已提交相同分辨率和版本的超分任务，本次未扣费，请在历史记录中查看")
        raise HTTPException(status_code=409, detail="该样片已经提交过转正片，请在历史记录中查看")

    if upscale:
        path = agent_service.follow_up_video_path(source.id, shot)
        try:
            if not path or upload_service.video_file_identity(path) != file_identity:
                raise HTTPException(status_code=409, detail=changed)
        except OSError as exc:
            raise HTTPException(status_code=409, detail=changed) from exc
        return

    account_id = novel_provider.pool_account_id(shot.accountId)
    try:
        account = store.get_jimeng_account(account_id, connection=connection)
    except RecordNotFoundError as exc:
        raise HTTPException(status_code=409, detail="原样片的生成账号不存在，无法转为正片") from exc
    if not novel_provider.account_ready(account):
        raise HTTPException(status_code=503, detail="原样片的生成账号暂不可用，本次未扣费")
    if time.time() - current.createdAt > DRAFT_VALID_SECONDS:
        raise HTTPException(status_code=409, detail="该样片已超过转正片有效期，本次未扣费")
    if store.has_retired_finalization(source.id, connection=connection):
        raise HTTPException(status_code=409, detail="该样片已转为正片，正片记录已删除，无法重复转换")


async def create_follow_up_run(
    source_run_id: str,
    kind: str,
    user: UserRecord,
    *,
    resolution: str = "",
    mode: str = "",
    idempotency_key: Optional[str] = None,
    max_credit_cost: Optional[int] = None,
    on_commit: Optional[Callable[[sqlite3.Connection, AgentRun], None]] = None,
) -> AgentRun:
    """Validate, charge and queue a sample-to-final or upscale run."""
    normalized_idempotency_key = (idempotency_key or "").strip()
    if len(normalized_idempotency_key) > 128:
        raise HTTPException(status_code=400, detail="Idempotency-Key cannot exceed 128 characters")
    scoped_idempotency_key = (
        (user.id, normalized_idempotency_key) if normalized_idempotency_key else None
    )

    def matched_run(result: AgentRun) -> AgentRun:
        if (
            result.sourceRunId != source_run_id or result.taskType != FOLLOW_UP_KINDS.get(kind)
            or kind == "upscale" and (
                result.resolution != (resolution or "").strip().lower()
                or result.upscaleMode != (mode or "fast").strip().lower()
            )
        ):
            raise HTTPException(status_code=409, detail="提交标识已用于其他任务，请核对历史记录")
        return result

    store = get_state_store()
    # An accepted order is still recoverable after its source expires or is deleted.
    if scoped_idempotency_key:
        existing_run = await video_service.existing_submission(store, scoped_idempotency_key)
        if existing_run:
            return agent_service.agent_run_with_queue_info(matched_run(existing_run))
    source, source_shot = await run_blocking('follow_up_source', _source_run_and_shot, source_run_id, user)
    media_digest = file_identity = None
    if kind == "upscale":
        # Expensive reads stay outside both the submission lock and the SQLite write.
        media_digest, file_identity = await run_blocking('upscale_fingerprint', _fingerprint_source, source, source_shot)

    async with agent_submission_lock:
        if scoped_idempotency_key:
            existing_run = await video_service.existing_submission(store, scoped_idempotency_key)
            if existing_run:
                return agent_service.agent_run_with_queue_info(matched_run(existing_run))

        quote = await run_blocking(
            'follow_up_quote', lambda: quote_follow_up(source, kind, resolution=resolution, mode=mode),
        )
        task_type, model = FOLLOW_UP_KINDS[kind], quote["model"]
        if kind == "finalize":
            account_id = novel_provider.pool_account_id(source_shot.accountId)
            if (
                not decode_task_ref(source_shot.externalTaskId) or not account_id
                or source_shot.accountId != novel_provider.lane_account_id(account_id)
            ):
                raise HTTPException(status_code=409, detail="找不到该样片对应的即梦任务，无法转为正片")
        credits = int(quote["credits"])
        video_service.assert_credit_limit(credits, max_credit_cost)
        await run_blocking('generation_submission_gate', assert_task_submission_allowed, user)
        await run_blocking('generation_availability', assert_model_available, task_type, model, user)
        await run_blocking('generation_provider_ready', assert_provider_ready, model, user)

        label = FOLLOW_UP_TASK_TYPE_LABELS[task_type]
        seconds = _source_seconds(source)
        now = time.time()
        run_id = f"agent-{int(now * 1000)}-{secrets.token_hex(4)}"
        run = AgentRun(
            id=run_id,
            userId=user.id,
            userEmail=user.email,
            status="queued",
            stage=PROVIDER_QUEUED_STAGES.get(NOVEL_PROVIDER, "jimeng_queued"),
            progress=20,
            creationMode="single",
            taskType=task_type,
            idea=source.idea,
            duration=seconds,
            style=source.style,
            ratio=source.ratio,
            jimengModel=model,
            resolution=quote["resolution"],
            mediaType="video",
            estimatedCreditCost=credits,
            creditCost=credits,
            creditChargedAt=now,
            idempotencyKey=normalized_idempotency_key or None,
            folderKey=source.folderKey,
            sourceRunId=source.id,
            upscaleMode=quote["mode"],
            createdAt=now,
            updatedAt=now,
        )
        scene = AgentRunScene(
            id=f"{run.id}-scene-1",
            number="01",
            time=f"{agent_service.format_time(0)} - {agent_service.format_time(seconds)}",
            title=label,
            prompt=source.scenes[0].prompt if source.scenes else source.idea,
            duration=seconds,
            mediaType="video",
        )
        run.scenes = [scene]
        shot = Shot(
            id=scene.id,
            prompt=scene.prompt,
            duration=seconds,
            engine=NOVEL_PROVIDER,
            sourceMediaDigest=media_digest,
            status="waiting",
            progress=0,
            mediaType="video",
            caption=f"{label} / {quote['resolution']}",
        )
        if kind == "finalize":
            shot.sourceTaskRef = source_shot.externalTaskId
            shot.sourceAccountId = source_shot.accountId
            description = f"{label}扣费：{seconds} 秒 / {quote['resolution']}"
        else:
            description = (
                f"{label}扣费：{seconds} 秒 / {quote['resolution']} / "
                f"{UPSCALE_MODE_LABELS.get(quote['mode'], quote['mode'])}"
            )
        def commit(connection, child):
            _check_source_at_commit(store, connection, child, source, source_shot, file_identity)
            if on_commit is not None:
                on_commit(connection, child)

        accepted = await video_service.charge_and_enqueue_run(
            run=run,
            scene=scene,
            shot=shot,
            user=user,
            store=store,
            estimated_credit_cost=credits,
            charge_description=description,
            provider=NOVEL_PROVIDER,
            requires_official=False,
            bypass_queue=True,
            bypass_concurrency=is_admin_role(user.role),
            scoped_idempotency_key=scoped_idempotency_key,
            normalized_idempotency_key=normalized_idempotency_key,
            on_commit=commit,
        )
        return matched_run(accepted)
