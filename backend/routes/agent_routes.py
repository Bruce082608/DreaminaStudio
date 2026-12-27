"""Agent upload and video generation routes.

Route bodies were moved verbatim from the legacy monolithic main.py, so this
module imports the domain layers with wildcards to keep bare-name references
resolving exactly as before. Patchable singletons and constants are referenced
through their owning modules at call time.
"""
import asyncio
import hashlib
import json
import logging
import re
import secrets
from pathlib import Path
from typing import Annotated, List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, StreamingResponse

try:
    from .. import agent_service, app_config, media_thumbs, runtime_state, video_service, upload_service, history_service
    from .. import follow_up_service, run_retries
    from ..auth import sign_upload_thumb_url
    from ..state_store import IdempotencyConflictError, UploadQuotaError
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
        AgentRunAutoRetryUpdate,
        FollowUpCreatePayload,
        AgentUploadResponse,
        HistoryFolderCreatePayload,
        HistoryGroupRenamePayload,
        HistoryDeletePayload,
        HistoryMovePayload,
        LibraryAsset,
        LibraryAssetOrderPayload,
        LibraryAssetRenamePayload,
        normalize_library_category,
        UploadedReference,
        UserRecord,
    )
    from ..security_utils import PHOTO_UPLOAD_TYPES, detect_media_type
    from ..photo_upload import normalize_photo
    from ..media_probe import probe_iso_media_duration
    from ..runtime_state import event_bus, uploaded_references
except ImportError:  # pragma: no cover - flat layout fallback
    import agent_service, app_config, media_thumbs, runtime_state, video_service, upload_service, history_service
    import follow_up_service
    import run_retries
    from auth import sign_upload_thumb_url
    from state_store import IdempotencyConflictError, UploadQuotaError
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
        AgentRunAutoRetryUpdate,
        FollowUpCreatePayload,
        AgentUploadResponse,
        HistoryFolderCreatePayload,
        HistoryGroupRenamePayload,
        HistoryDeletePayload,
        HistoryMovePayload,
        LibraryAsset,
        LibraryAssetOrderPayload,
        LibraryAssetRenamePayload,
        normalize_library_category,
        UploadedReference,
        UserRecord,
    )
    from security_utils import PHOTO_UPLOAD_TYPES, detect_media_type
    from photo_upload import normalize_photo
    from media_probe import probe_iso_media_duration
    from runtime_state import event_bus, uploaded_references

logger = logging.getLogger("dreamina_backend")

router = APIRouter(route_class=upload_service.MaterialUploadRoute)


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
_photo_decoder = asyncio.Semaphore(1)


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


def upload_quota_detail(error: UploadQuotaError) -> str:
    if error.kind == "reference_count":
        hours = max(1, round(app_config.REFERENCE_CLEANUP_GRACE_SECONDS / 3600))
        return (
            f"{error}。已用在任务里的素材不占这个名额；上传后 {hours} 小时仍没用到任务里的素材会自动清理，"
            "请先提交已上传的素材或稍后再试。"
        )
    return f"{error}。{UPLOAD_QUOTA_HINT}"
CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


@router.get("/agent/upload-policy")
def get_upload_policy(current_user: UserRecord = Depends(get_current_user)):
    return {
        "maxFileBytes": {"image": MAX_UPLOAD_BYTES, "video": MAX_VIDEO_UPLOAD_BYTES, "audio": MAX_AUDIO_UPLOAD_BYTES},
        "maxTotalBytes": MAX_UPLOAD_TOTAL_BYTES_PER_USER,
        "maxReferences": MAX_UPLOADS_PER_USER,
        "maxLibraryAssets": app_config.MAX_LIBRARY_ASSETS_PER_USER,
        "maxLibraryBytes": app_config.MAX_LIBRARY_BYTES_PER_USER,
    }


async def _store_upload(
    upload: UploadFile,
    current_user: UserRecord,
    *,
    in_library: bool = False,
    library_category: Optional[str] = None,
    idempotency_key: Optional[str] = None,
) -> UploadedReference:
    staging = []
    def create_staging():
        staging.extend(upload_service.create_staging_file())
    try:
        key = (idempotency_key or "").strip() or None
        if key and (len(key) > 128 or CONTROL_CHARS.search(key)):
            raise HTTPException(status_code=400, detail="上传重试标识无效")
        # Only the header is needed for signature detection. All remaining reads are bounded.
        header = b''
        while len(header) < 64:
            part = await upload.read(64 - len(header))
            if not part:
                break
            header += part
        if not header:
            raise HTTPException(status_code=400, detail="参考素材为空")
        mime = detect_media_type(header)
        convert_photo = mime in PHOTO_UPLOAD_TYPES
        spec = REFERENCE_MEDIA_TYPES.get("image/jpeg" if convert_photo else mime)
        if in_library and (not spec or spec["kind"] != "image"):
            raise HTTPException(status_code=400, detail="资产库只支持 JPG、PNG、WebP、HEIC、HEIF、AVIF 图片")
        if not spec:
            raise HTTPException(status_code=400, detail="参考素材必须是有效的图片（JPG/PNG/WebP/HEIC/HEIF/AVIF）、视频（MP4/MOV/WebM）或音频（MP3/M4A/WAV/OGG/FLAC）文件")
        media_kind = spec["kind"]
        limit = reference_upload_byte_limit(media_kind)
        digest = hashlib.sha256()
        size = 0
        await upload_service.disk_operation(create_staging)
        staged_path, file = staging
        chunk = header
        while chunk:
            size += len(chunk)
            if size > limit:
                raise HTTPException(status_code=413, detail=f"单个参考{REFERENCE_KIND_LABELS[media_kind]}超过大小限制（{limit / 1048576:g} MiB）")
            if not convert_photo:
                digest.update(chunk)
            await upload_service.disk_operation(file.write, chunk)
            chunk = await upload.read(min(upload_service.CHUNK_BYTES, limit - size + 1))
        await upload_service.disk_operation(file.close)
        content_hash = digest.hexdigest()
        if convert_photo:
            async with _photo_decoder:
                try:
                    size, content_hash = await upload_service.disk_operation(normalize_photo, staged_path, limit)
                except ValueError as exc:
                    raise HTTPException(status_code=400, detail=str(exc)) from exc
        extension = spec["extension"]
        image_id = f"ref-{secrets.token_hex(12)}"
        safe_name = CONTROL_CHARS.sub("", Path(upload.filename or f"reference{extension}").name)[:255]
        if Path(safe_name).suffix.lower() not in spec["suffixes"]:
            safe_stem = Path(safe_name).stem.strip()[:255 - len(extension)] or "reference"
            safe_name = f"{safe_stem}{extension}"
        duration_seconds = None
        if media_kind == "video":
            duration_seconds = await upload_service.disk_operation(probe_iso_media_duration, staged_path)
        payload = {
            "id": image_id, "userId": current_user.id, "name": safe_name,
            "path": str(app_config.UPLOADS_DIR / current_user.id / f"{image_id}{extension}"),
            "mediaType": media_kind, "inLibrary": in_library, "sizeBytes": size,
            "contentSha256": content_hash, "uploadKey": key,
            "uploadScope": "library" if in_library else "reference",
            "durationSeconds": duration_seconds,
        }
        if in_library:
            payload["libraryCategory"] = normalize_library_category(library_category)
        store = app_config.get_state_store()
        def accept_sync():
            record = store.accept_uploaded_reference(
                payload, staged_path=staged_path,
                count_limit=app_config.MAX_LIBRARY_ASSETS_PER_USER if in_library else MAX_UPLOADS_PER_USER,
                total_limit=MAX_UPLOAD_TOTAL_BYTES_PER_USER,
                library_bytes_limit=app_config.MAX_LIBRARY_BYTES_PER_USER,
            )
            reference = UploadedReference(**record)
            uploaded_references[reference.id] = reference
            return reference
        async def accept():
            return await upload_service.disk_operation(accept_sync)
        try:
            try:
                reference = await accept()
            except UploadQuotaError:
                await upload_service.disk_operation(
                    agent_service.cleanup_orphaned_references, user_id=current_user.id, generated_without_grace=True,
                )
                reference = await accept()
        except UploadQuotaError as exc:
            raise HTTPException(status_code=429, detail=upload_quota_detail(exc)) from exc
        except IdempotencyConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return reference
    finally:
        try:
            await upload.close()
        finally:
            if staging:
                path, file = staging
                try:
                    await upload_service.disk_operation(file.close)
                finally:
                    await upload_service.disk_operation(upload_service.release_staging_file, path)


@router.post("/agent/uploads", response_model=AgentUploadResponse)
async def upload_agent_reference(
    image: UploadFile = File(...),
    current_user: UserRecord = Depends(get_current_user),
    idempotency_key: Annotated[Optional[str], Header(alias="Idempotency-Key")] = None,
    background_tasks: BackgroundTasks = None,
):
    reference = await _store_upload(image, current_user, idempotency_key=idempotency_key)
    if background_tasks is not None and reference.mediaType == "image":
        background_tasks.add_task(
            media_thumbs.ensure_upload_thumbnail,
            Path(reference.path),
            reference.userId,
            reference.id,
        )
    return AgentUploadResponse(
        id=reference.id,
        name=reference.name,
        mediaType=reference.mediaType,
        durationSeconds=reference.durationSeconds,
    )


# ---------- asset library ----------
# Library assets are ordinary uploads flagged inLibrary, so the composer and
# the AI director can reference them by id like any other upload.


def _library_asset(record: dict) -> LibraryAsset:
    media_type = record.get("mediaType") or "image"
    size = int(record.get("sizeBytes") or 0)
    if size <= 0:
        path = Path(record.get("path") or "")
        size = path.stat().st_size if path.is_file() else 0
    return LibraryAsset(
        id=record["id"],
        name=record.get("name") or record["id"],
        mediaType=media_type,
        size=size,
        createdAt=float(record.get("createdAt") or 0.0),
        category=normalize_library_category(record.get("libraryCategory")),
        thumbUrl=sign_upload_thumb_url(record["id"]) if media_type == "image" else None,
    )


def _library_sort_key(record: dict):
    # Assets never placed by the user (new uploads and assets saved before
    # ordering existed) come first; the stable sort keeps them newest first.
    order = record.get("libraryOrder")
    return (0, 0) if not isinstance(order, int) else (1, order)


def _owned_library_reference(asset_id: str, user_id: str) -> UploadedReference:
    reference = uploaded_references.get(asset_id)
    if not reference or reference.userId != user_id or not reference.inLibrary:
        raise HTTPException(status_code=404, detail="资产不存在或已删除")
    return reference


@router.get("/agent/assets", response_model=List[LibraryAsset])
def list_library_assets(current_user: UserRecord = Depends(get_current_user)):
    # Newest first from the store, then by the user's saved order.
    records = app_config.get_state_store().list_uploaded_references(
        user_id=current_user.id,
        library_only=True,
    )
    records = [record for record in records if record.get("inLibrary") and record["id"] in uploaded_references]
    return [_library_asset(record) for record in sorted(records, key=_library_sort_key)]


@router.post("/agent/assets", response_model=LibraryAsset)
async def upload_library_asset(
    image: UploadFile = File(...),
    category: Optional[str] = Form(default=None),
    current_user: UserRecord = Depends(get_current_user),
    idempotency_key: Annotated[Optional[str], Header(alias="Idempotency-Key")] = None,
    background_tasks: BackgroundTasks = None,
):
    if category is not None and normalize_library_category(category) != category:
        raise HTTPException(status_code=400, detail="资产分类只能是角色或场景")
    reference = await _store_upload(
        image, current_user, in_library=True, library_category=category, idempotency_key=idempotency_key,
    )
    if background_tasks is not None and reference.mediaType == "image":
        background_tasks.add_task(
            media_thumbs.ensure_upload_thumbnail,
            Path(reference.path),
            reference.userId,
            reference.id,
        )
    return _library_asset(app_config.get_state_store().get_uploaded_reference(reference.id))


@router.put("/agent/assets/order", response_model=List[LibraryAsset])
def reorder_library_assets(
    payload: LibraryAssetOrderPayload,
    current_user: UserRecord = Depends(get_current_user),
):
    """Save the order of one category. Listed assets from the other category
    are moved into this one; assets left out keep their saved position."""
    references = [_owned_library_reference(asset_id, current_user.id) for asset_id in dict.fromkeys(payload.ids)]
    _save_library_order(references, payload.category)
    return list_library_assets(current_user)


def _save_library_order(references: List[UploadedReference], category: str, changes: Optional[dict] = None) -> None:
    """Put `references` into `category` at positions 0..n-1 in one transaction."""
    updated = [
        reference.model_copy(update={
            **(changes or {}).get(reference.id, {}), "libraryCategory": category, "libraryOrder": index,
        })
        for index, reference in enumerate(references)
    ]
    store = app_config.get_state_store()
    with store.transaction() as connection:
        for reference in updated:
            store.upsert_uploaded_reference(jsonable_encoder(reference), connection=connection)
    for reference in updated:
        uploaded_references[reference.id] = reference


@router.patch("/agent/assets/{asset_id}", response_model=LibraryAsset)
def rename_library_asset(
    asset_id: str,
    payload: LibraryAssetRenamePayload,
    current_user: UserRecord = Depends(get_current_user),
):
    reference = _owned_library_reference(asset_id, current_user.id)
    changes = {}
    if payload.name is not None:
        name = CONTROL_CHARS.sub("", payload.name).strip()[:80]
        if not name:
            raise HTTPException(status_code=400, detail="名称不能为空")
        changes["name"] = name
    if payload.category is not None and payload.category != normalize_library_category(reference.libraryCategory):
        # A moved asset goes to the top of its new category; the rest of that
        # category keeps the order it is shown in.
        others = [
            uploaded_references[record["id"]]
            for record in app_config.get_state_store().list_uploaded_references(
                user_id=current_user.id,
                library_only=True,
            )
            if record.get("inLibrary") and record["id"] in uploaded_references
            and normalize_library_category(record.get("libraryCategory")) == payload.category
        ]
        others.sort(key=lambda item: _library_sort_key({"libraryOrder": item.libraryOrder}))
        _save_library_order([reference, *others], payload.category, {asset_id: changes})
        return _library_asset(app_config.get_state_store().get_uploaded_reference(asset_id))
    updated = reference.model_copy(update=changes)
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
        media_thumbs.remove_upload_thumbnail(updated.userId, asset_id)
    return None


def _resolve_owned_upload_file(image_id: str, current_user: UserRecord) -> tuple[UploadedReference, Path]:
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
    return reference, file_path


@router.get("/agent/uploads/{image_id}/thumb")
def get_agent_reference_thumbnail(
    image_id: str,
    current_user: UserRecord = Depends(get_current_user),
):
    reference, file_path = _resolve_owned_upload_file(image_id, current_user)
    if reference.mediaType != "image":
        raise HTTPException(status_code=404, detail="参考素材缩略图不可用")
    thumbnail = media_thumbs.ensure_upload_thumbnail(file_path, current_user.id, image_id)
    if thumbnail is None:
        raise HTTPException(status_code=404, detail="参考素材缩略图不可用")
    return FileResponse(
        thumbnail,
        media_type=media_thumbs.thumbnail_media_type(thumbnail),
        headers={
            "Cache-Control": "private, max-age=86400, immutable",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/agent/uploads/{image_id}")
@router.head("/agent/uploads/{image_id}")
def get_agent_reference(
    image_id: str,
    current_user: UserRecord = Depends(get_current_user),
):
    _reference, file_path = _resolve_owned_upload_file(image_id, current_user)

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
            "Cache-Control": "private, max-age=86400, immutable",
            "X-Content-Type-Options": "nosniff",
        },
    )

@router.post("/agent/runs", response_model=AgentRun)
async def create_agent_run(
    payload: AgentCreatePayload,
    current_user: UserRecord = Depends(get_current_user),
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
):
    run = await video_service.create_run(
        payload, current_user, idempotency_key, max_credit_cost=payload.maxCreditCost,
    )
    return video_service.run_for_viewer(run, current_user)


@router.get("/agent/runs/{run_id}/follow-ups/quote")
def quote_agent_run_follow_up(
    run_id: str,
    kind: str = Query(max_length=16),
    resolution: str = Query(default="", max_length=16),
    mode: str = Query(default="", max_length=16),
    current_user: UserRecord = Depends(get_current_user),
):
    """Price of turning a sample into its final video, or of a video upscale."""
    source, _ = follow_up_service._source_run_and_shot(run_id, current_user)
    return follow_up_service.quote_follow_up(source, kind, resolution=resolution, mode=mode)


@router.post("/agent/runs/{run_id}/follow-ups", response_model=AgentRun)
async def create_agent_run_follow_up(
    run_id: str,
    payload: FollowUpCreatePayload,
    current_user: UserRecord = Depends(get_current_user),
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
):
    """Create a 样片转正片 / 视频超分 run from a finished video."""
    run = await follow_up_service.create_follow_up_run(
        run_id,
        payload.kind,
        current_user,
        resolution=payload.resolution,
        mode=payload.mode,
        idempotency_key=idempotency_key,
        max_credit_cost=payload.maxCreditCost,
    )
    return video_service.run_for_viewer(run, current_user)


@router.get("/agent/runs", response_model=List[AgentRun])
def get_my_agent_runs(
    limit: int = 50,
    current_user: UserRecord = Depends(get_current_user),
    active: bool = False,
):
    runs = video_service.list_runs(current_user, limit, active_only=active)
    return [video_service.run_for_viewer(run, current_user) for run in runs]



@router.get('/agent/history')
def get_history_page(current_user: UserRecord = Depends(get_current_user), limit: int = Query(12, ge=1, le=50),
                     cursor: Optional[str] = None, category: str = 'all', q: str = Query('', max_length=200)):
    return history_service.list_history(current_user, limit=limit, cursor=cursor, category=category, query=q)


@router.get('/agent/history/group')
def get_history_group(key: str, current_user: UserRecord = Depends(get_current_user),
                      limit: int = Query(48, ge=1, le=200), offset: int = Query(0, ge=0)):
    return history_service.get_group(current_user, key, limit=limit, offset=offset)


@router.patch('/agent/history/group')
def rename_history_group(payload: HistoryGroupRenamePayload, current_user: UserRecord = Depends(get_current_user)):
    return history_service.rename_group(current_user, payload.key, payload.name)


@router.post('/agent/history/move')
def move_history_runs(payload: HistoryMovePayload, current_user: UserRecord = Depends(get_current_user)):
    return history_service.move_runs(current_user, payload.runIds, payload.folderKey)


@router.post('/agent/history/delete')
async def delete_history_runs(payload: HistoryDeletePayload, current_user: UserRecord = Depends(get_current_user)):
    return await history_service.delete_group_runs(current_user, payload.groupKey, payload.runIds)


@router.get('/agent/folders')
def get_output_folders(current_user: UserRecord = Depends(get_current_user)):
    return history_service.list_folders(current_user)


@router.post('/agent/folders', status_code=201)
def create_output_folder(payload: HistoryFolderCreatePayload, current_user: UserRecord = Depends(get_current_user)):
    return history_service.create_folder(current_user, payload.name)


@router.delete('/agent/folders')
def delete_output_folder(key: str = Query(max_length=80), current_user: UserRecord = Depends(get_current_user)):
    return history_service.delete_folder(current_user, key)


@router.post("/agent/runs/{run_id}/cancel", response_model=AgentRun)
def cancel_agent_run(
    run_id: str,
    current_user: UserRecord = Depends(get_current_user),
):
    return video_service.run_for_viewer(video_service.cancel_run(run_id, current_user), current_user)


@router.delete("/agent/runs/{run_id}", status_code=204)
def delete_agent_run_record(
    run_id: str,
    current_user: UserRecord = Depends(get_current_user),
):
    """Delete a finished generation record, its shots and output files."""
    video_service.delete_run(run_id, current_user)
    return None


@router.get("/agent/runs/{run_id}", response_model=AgentRun)
def get_agent_run(run_id: str, current_user: UserRecord = Depends(get_current_user), follow_retry: bool = False):
    return video_service.run_for_viewer(run_retries.get_run(run_id, current_user, follow=follow_retry), current_user)


@router.patch("/agent/runs/{run_id}/auto-retry", response_model=AgentRun)
async def set_agent_run_auto_retry(
    run_id: str, payload: AgentRunAutoRetryUpdate, current_user: UserRecord = Depends(get_current_user),
):
    return video_service.run_for_viewer(await run_retries.update_retry(run_id, current_user, payload.enabled), current_user)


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
                    jsonable_encoder(video_service.run_for_viewer(agent_service.agent_run_with_queue_info(run), current_user)),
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
