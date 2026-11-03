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
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Header, HTTPException, Request, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, StreamingResponse

try:
    from .. import agent_service, app_config, runtime_state, video_service
    from ..event_bus import user_topic
    from ..agent_service import persist_uploaded_reference
    from ..app_config import (
        MAX_UPLOADS_PER_USER,
        MAX_UPLOAD_BYTES,
        MAX_VIDEO_UPLOAD_BYTES,
        MAX_AUDIO_UPLOAD_BYTES,
        MAX_UPLOAD_TOTAL_BYTES_PER_USER,
    )
    from ..deps import get_current_user
    from ..schemas import (
        AgentCreatePayload,
        AgentRun,
        AgentUploadResponse,
        LibraryAsset,
        LibraryAssetRenamePayload,
        UploadedReference,
        UserRecord,
    )
    from ..security_utils import detect_media_type
    from ..runtime_state import event_bus, uploaded_references
except ImportError:  # pragma: no cover - flat layout fallback
    import agent_service, app_config, runtime_state, video_service
    from event_bus import user_topic
    from agent_service import persist_uploaded_reference
    from app_config import (
        MAX_UPLOADS_PER_USER,
        MAX_UPLOAD_BYTES,
        MAX_VIDEO_UPLOAD_BYTES,
        MAX_AUDIO_UPLOAD_BYTES,
        MAX_UPLOAD_TOTAL_BYTES_PER_USER,
    )
    from deps import get_current_user
    from schemas import (
        AgentCreatePayload,
        AgentRun,
        AgentUploadResponse,
        LibraryAsset,
        LibraryAssetRenamePayload,
        UploadedReference,
        UserRecord,
    )
    from security_utils import detect_media_type
    from runtime_state import event_bus, uploaded_references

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


UPLOAD_QUOTA_HINT = (
    "系统已自动清理未被任何任务引用的旧素材；"
    "如仍超限，请手动删除不再需要的历史记录或资产库图片后重试。"
)
CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


def _owned_references(user_id: str) -> List[UploadedReference]:
    return [
        reference
        for reference in uploaded_references.values()
        if reference.userId == user_id
    ]


def _total_bytes(references: List[UploadedReference]) -> int:
    return sum(
        Path(reference.path).stat().st_size
        for reference in references
        if Path(reference.path).is_file()
    )


def _check_upload_quota(user_id: str, *, in_library: bool) -> int:
    """Raise when the user is out of room; returns bytes already stored.

    Library assets have their own count cap and never use up the reference
    count cap. Both kinds share the per-user byte cap.
    """
    def count_of_kind(references: List[UploadedReference]) -> int:
        return sum(1 for item in references if item.inLibrary == in_library)

    count_limit = app_config.MAX_LIBRARY_ASSETS_PER_USER if in_library else MAX_UPLOADS_PER_USER
    owned = _owned_references(user_id)
    if count_of_kind(owned) >= count_limit or _total_bytes(owned) >= MAX_UPLOAD_TOTAL_BYTES_PER_USER:
        # Quota exhausted: reclaim orphaned materials no task references, then
        # re-check before rejecting the upload.
        agent_service.cleanup_orphaned_references(user_id=user_id)
        owned = _owned_references(user_id)
    if count_of_kind(owned) >= count_limit:
        if in_library:
            detail = f"资产库最多保存 {count_limit} 张图片，请删除不再需要的图片后重试。"
        else:
            detail = f"参考素材数量已达账号上限（最多 {count_limit} 个）。{UPLOAD_QUOTA_HINT}"
        raise HTTPException(status_code=429, detail=detail)
    current_total = _total_bytes(owned)
    if current_total >= MAX_UPLOAD_TOTAL_BYTES_PER_USER:
        raise HTTPException(
            status_code=429,
            detail=f"参考素材存储空间已达账号上限。{UPLOAD_QUOTA_HINT}",
        )
    return current_total


async def _store_upload(
    upload: UploadFile,
    current_user: UserRecord,
    *,
    in_library: bool = False,
) -> UploadedReference:
    current_total = _check_upload_quota(current_user.id, in_library=in_library)

    max_media_bytes = max(MAX_UPLOAD_BYTES, MAX_VIDEO_UPLOAD_BYTES, MAX_AUDIO_UPLOAD_BYTES)
    content = await upload.read(max_media_bytes + 1)
    await upload.close()
    if not content:
        raise HTTPException(status_code=400, detail="参考素材为空")
    detected_type = detect_media_type(content)
    spec = REFERENCE_MEDIA_TYPES.get(detected_type or "")
    if in_library and (not spec or spec["kind"] != "image"):
        raise HTTPException(status_code=400, detail="资产库只支持 JPG、PNG、WebP 图片")
    if not spec:
        raise HTTPException(
            status_code=400,
            detail="参考素材必须是有效的图片（JPG/PNG/WebP）、视频（MP4/MOV/WebM）或音频（MP3/M4A/WAV/OGG/FLAC）文件",
        )
    media_kind = spec["kind"]
    kind_label = REFERENCE_KIND_LABELS[media_kind]
    if len(content) > reference_upload_byte_limit(media_kind):
        raise HTTPException(status_code=413, detail=f"单个参考{kind_label}超过大小限制")
    declared_type = (upload.content_type or "").split(";", 1)[0].strip().lower()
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
    safe_name = CONTROL_CHARS.sub("", Path(upload.filename or f"reference{extension}").name)[:255]
    if Path(safe_name).suffix.lower() not in spec["suffixes"]:
        safe_stem = Path(safe_name).stem.strip()[: 255 - len(extension)] or "reference"
        safe_name = f"{safe_stem}{extension}"
    reference = UploadedReference(
        id=image_id,
        userId=current_user.id,
        name=safe_name or f"reference{extension}",
        path=str(file_path),
        mediaType=media_kind,
        inLibrary=in_library,
    )
    uploaded_references[image_id] = reference
    persist_uploaded_reference(reference)
    return reference


@router.post("/agent/uploads", response_model=AgentUploadResponse)
async def upload_agent_reference(
    image: UploadFile = File(...),
    current_user: UserRecord = Depends(get_current_user),
):
    reference = await _store_upload(image, current_user)
    return AgentUploadResponse(id=reference.id, name=reference.name, mediaType=reference.mediaType)


# ---------- asset library ----------
# Library assets are ordinary uploads flagged inLibrary, so the composer and
# the AI director can reference them by id like any other upload.


def _library_asset(record: dict) -> LibraryAsset:
    path = Path(record.get("path") or "")
    return LibraryAsset(
        id=record["id"],
        name=record.get("name") or record["id"],
        mediaType=record.get("mediaType") or "image",
        size=path.stat().st_size if path.is_file() else 0,
        createdAt=float(record.get("createdAt") or 0.0),
    )


def _owned_library_reference(asset_id: str, user_id: str) -> UploadedReference:
    reference = uploaded_references.get(asset_id)
    if not reference or reference.userId != user_id or not reference.inLibrary:
        raise HTTPException(status_code=404, detail="资产不存在或已删除")
    return reference


@router.get("/agent/assets", response_model=List[LibraryAsset])
def list_library_assets(current_user: UserRecord = Depends(get_current_user)):
    records = app_config.get_state_store().list_uploaded_references(user_id=current_user.id)
    return [
        _library_asset(record)
        for record in records
        if record.get("inLibrary") and record["id"] in uploaded_references
    ]


@router.post("/agent/assets", response_model=LibraryAsset)
async def upload_library_asset(
    image: UploadFile = File(...),
    current_user: UserRecord = Depends(get_current_user),
):
    reference = await _store_upload(image, current_user, in_library=True)
    return _library_asset(app_config.get_state_store().get_uploaded_reference(reference.id))


@router.patch("/agent/assets/{asset_id}", response_model=LibraryAsset)
def rename_library_asset(
    asset_id: str,
    payload: LibraryAssetRenamePayload,
    current_user: UserRecord = Depends(get_current_user),
):
    reference = _owned_library_reference(asset_id, current_user.id)
    name = CONTROL_CHARS.sub("", payload.name).strip()[:80]
    if not name:
        raise HTTPException(status_code=400, detail="名称不能为空")
    updated = reference.model_copy(update={"name": name})
    uploaded_references[asset_id] = updated
    persist_uploaded_reference(updated)
    return _library_asset(app_config.get_state_store().get_uploaded_reference(asset_id))


@router.delete("/agent/assets/{asset_id}", status_code=204)
def delete_library_asset(
    asset_id: str,
    current_user: UserRecord = Depends(get_current_user),
):
    reference = _owned_library_reference(asset_id, current_user.id)
    updated = reference.model_copy(update={"inLibrary": False})
    uploaded_references[asset_id] = updated
    persist_uploaded_reference(updated)
    # Tasks that used this image keep it so they can still be restored; an
    # image nothing else references is removed right away.
    store = app_config.get_state_store()
    if asset_id not in store.list_referenced_upload_ids() and store.delete_uploaded_reference(asset_id):
        uploaded_references.pop(asset_id, None)
        try:
            Path(updated.path).unlink(missing_ok=True)
        except OSError:
            logger.warning("Failed to remove library asset file %s", updated.path, exc_info=True)
    return None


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
    return video_service.cancel_run(run_id, current_user)


@router.delete("/agent/runs/{run_id}", status_code=204)
def delete_agent_run_record(
    run_id: str,
    current_user: UserRecord = Depends(get_current_user),
):
    """Delete a finished generation record, its shots and output files."""
    video_service.delete_run(run_id, current_user)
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
                # Same shape as GET /agent/runs/{id}: signed links and queue info.
                payload = json.dumps(
                    jsonable_encoder(agent_service.agent_run_with_queue_info(run)),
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
