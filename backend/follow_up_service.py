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
import time
from typing import Any, Dict, Optional

from fastapi import HTTPException

try:
    from . import agent_service, video_service
    from .app_config import get_state_store
    from .billing import calculate_novel_video_credit_cost, calculate_video_upscale_credit_cost
    from .billing_service import load_generation_pricing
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
    from .runtime_state import agent_run_idempotency, agent_runs, agent_submission_lock, shots_db
    from .schemas import AgentRun, AgentRunScene, Shot, UserRecord
    from .settings_service import assert_task_submission_allowed
except ImportError:  # pragma: no cover - flat layout fallback
    import agent_service
    import video_service
    from app_config import get_state_store
    from billing import calculate_novel_video_credit_cost, calculate_video_upscale_credit_cost
    from billing_service import load_generation_pricing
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
    from runtime_state import agent_run_idempotency, agent_runs, agent_submission_lock, shots_db
    from schemas import AgentRun, AgentRunScene, Shot, UserRecord
    from settings_service import assert_task_submission_allowed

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
    return run, shot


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


def _active_finalize_exists(user_id: str, source_run_id: str) -> bool:
    """A sample has one final node upstream: never sell the conversion twice."""
    for payload in get_state_store().list_agent_runs(user_id=user_id, limit=None):
        if (
            payload.get("sourceRunId") == source_run_id
            and payload.get("taskType") == "video_finalize"
            and payload.get("status") not in {"failed", "cancelled"}
        ):
            return True
    return False


async def create_follow_up_run(
    source_run_id: str,
    kind: str,
    user: UserRecord,
    *,
    resolution: str = "",
    mode: str = "",
    idempotency_key: Optional[str] = None,
    max_credit_cost: Optional[int] = None,
) -> AgentRun:
    """Validate, charge and queue a sample-to-final or upscale run."""
    source, source_shot = await run_blocking('follow_up_source', _source_run_and_shot, source_run_id, user)
    quote = await run_blocking(
        'follow_up_quote', lambda: quote_follow_up(source, kind, resolution=resolution, mode=mode),
    )
    task_type, model = FOLLOW_UP_KINDS[kind], quote["model"]
    if kind == "finalize":
        if not decode_task_ref(source_shot.externalTaskId) or not (source_shot.accountId or "").strip():
            raise HTTPException(status_code=409, detail="找不到该样片对应的即梦任务，无法转为正片")
    elif not agent_service.output_url_to_local_path(source_shot.videoUrl):
        raise HTTPException(status_code=409, detail="原视频文件不存在或已被清理，无法超分")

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
                return agent_service.agent_run_with_queue_info(existing_run)
            persisted_run = await run_blocking(
                'generation_idempotency', store.find_agent_run_by_idempotency,
                user.id, normalized_idempotency_key,
            )
            if persisted_run:
                existing_run = await run_blocking(
                    'generation_restore', video_service._restore_run_from_store,
                    store, persisted_run, scoped_idempotency_key,
                )
                return agent_service.agent_run_with_queue_info(existing_run)

        credits = int(quote["credits"])
        video_service.assert_credit_limit(credits, max_credit_cost)
        await run_blocking('generation_submission_gate', assert_task_submission_allowed, user)
        await run_blocking('generation_availability', assert_model_available, task_type, model, user)
        await run_blocking('generation_provider_ready', assert_provider_ready, model, user)
        if kind == "finalize" and await run_blocking(
            'follow_up_duplicate', _active_finalize_exists, user.id, source.id,
        ):
            raise HTTPException(status_code=409, detail="该样片已经提交过转正片，请在历史记录中查看")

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
            status="waiting",
            progress=0,
            mediaType="video",
            caption=f"{label} / {quote['resolution']}",
        )
        if kind == "finalize":
            description = f"{label}扣费：{seconds} 秒 / {quote['resolution']}"
        else:
            description = (
                f"{label}扣费：{seconds} 秒 / {quote['resolution']} / "
                f"{UPSCALE_MODE_LABELS.get(quote['mode'], quote['mode'])}"
            )
        return await video_service.charge_and_enqueue_run(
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
        )
