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
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Header, HTTPException, Request, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, StreamingResponse

try:
    from .. import agent_service, app_config, runtime_state, video_service
    from ..event_bus import user_topic
    from ..agent_service import (
        agent_run_with_queue_info,
        cancel_queued_generation_run,
        load_agent_run_from_store,
        persist_uploaded_reference,
    )
    from ..app_config import (
        MAX_UPLOADS_PER_USER,
        MAX_UPLOAD_BYTES,
        MAX_VIDEO_UPLOAD_BYTES,
        MAX_AUDIO_UPLOAD_BYTES,
        MAX_UPLOAD_TOTAL_BYTES_PER_USER,
        get_state_store,
    )
    from ..deps import get_current_user
    from ..schemas import (
        AgentCreatePayload,
        AgentRun,
        AgentUploadResponse,
        UploadedReference,
        UserRecord,
    )
    from ..security_utils import detect_media_type
    from ..runtime_state import (
        agent_runs,
        event_bus,
        shots_db,
        uploaded_references,
    )
except ImportError:  # pragma: no cover - flat layout fallback
    import agent_service, app_config, runtime_state, video_service
    from event_bus import user_topic
    from agent_service import (
        agent_run_with_queue_info,
        cancel_queued_generation_run,
        load_agent_run_from_store,
        persist_uploaded_reference,
    )
    from app_config import (
        MAX_UPLOADS_PER_USER,
        MAX_UPLOAD_BYTES,
        MAX_VIDEO_UPLOAD_BYTES,
        MAX_AUDIO_UPLOAD_BYTES,
        MAX_UPLOAD_TOTAL_BYTES_PER_USER,
        get_state_store,
    )
    from deps import get_current_user
    from schemas import (
        AgentCreatePayload,
        AgentRun,
        AgentUploadResponse,
        UploadedReference,
        UserRecord,
    )
    from security_utils import detect_media_type
    from runtime_state import (
        agent_runs,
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

@router.post("/agent/runs", response_model=AgentRun)
async def create_agent_run(
    payload: AgentCreatePayload,
    current_user: UserRecord = Depends(get_current_user),
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
):
    return await video_service.create_run(payload, current_user, idempotency_key)


@router.get("/agent/runs", response_model=List[AgentRun])
def get_my_agent_runs(
    limit: int = 50,
    current_user: UserRecord = Depends(get_current_user),
):
    return video_service.list_runs(current_user, limit)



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
    return video_service.get_run(run_id, current_user)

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
