"""Disk-backed upload staging. No generation concurrency limits live here."""
import asyncio
import hashlib
import logging
import os
import re
import secrets
import tempfile
import threading
import time
from contextlib import suppress
from pathlib import Path
from typing import Any, Dict, List, Optional
from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.routing import APIRoute
from starlette.formparsers import MultiPartException, MultiPartParser

try:
    from . import agent_service, app_config, media_thumbs
    from .runtime_state import agent_runs, uploaded_references
    from .schemas import AgentRun, UploadedReference, UserRecord, normalize_library_category
    from .security_utils import detect_image_type
    from .state_store import IdempotencyConflictError, RecordNotFoundError, UploadQuotaError
except ImportError:  # pragma: no cover
    import agent_service
    import app_config
    import media_thumbs
    from runtime_state import agent_runs, uploaded_references
    from schemas import AgentRun, UploadedReference, UserRecord, normalize_library_category
    from security_utils import detect_image_type
    from state_store import IdempotencyConflictError, RecordNotFoundError, UploadQuotaError

logger = logging.getLogger("dreamina_backend")
CHUNK_BYTES = 1024 * 1024
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")
_active_paths: set[Path] = set()
_active_lock = threading.Lock()
_previous_tempdir = None
_configured = False


class MaterialUploadRoute(APIRoute):
    """Close multipart spools even on disconnect/cancellation before the endpoint runs.

    Starlette 1.3.1 closes parser files on MultiPartException/OSError, but not
    ClientDisconnect or CancelledError. Keep this small adapter covered by tests.
    """
    def get_route_handler(self):
        handler = super().get_route_handler()
        if self.path not in {'/agent/uploads', '/agent/assets'} or 'POST' not in self.methods:
            return handler

        async def upload_handler(request):
            if not request.headers.get('content-type', '').lower().startswith('multipart/form-data'):
                return await handler(request)
            max_file = app_config.MAX_UPLOAD_BYTES if self.path == '/agent/assets' else max(
                app_config.MAX_UPLOAD_BYTES, app_config.MAX_VIDEO_UPLOAD_BYTES, app_config.MAX_AUDIO_UPLOAD_BYTES,
            )
            async def bounded_stream():
                received = 0
                async for chunk in request.stream():
                    received += len(chunk)
                    if received > max_file + CHUNK_BYTES:
                        raise HTTPException(status_code=413, detail='素材上传请求超过大小限制')
                    yield chunk
            parser = MultiPartParser(request.headers, bounded_stream(), max_files=1, max_fields=8)
            try:
                request._form = await parser.parse()
                return await handler(request)
            except MultiPartException as exc:
                raise HTTPException(status_code=400, detail=exc.message) from exc
            finally:
                # Includes successful spools and files not yet yielded as FormData.
                def close_spools():
                    for file in parser._files_to_close_on_error:
                        with suppress(OSError):
                            file.close()
                await disk_operation(close_spools)
        return upload_handler


def staging_directory() -> Path:
    directory = app_config.DATA_DIR / "upload-tmp"
    directory.mkdir(parents=True, exist_ok=True)
    return directory.resolve()


def configure_multipart_directory() -> None:
    # Starlette's SpooledTemporaryFile uses tempfile's default directory.
    # Set it before accepting requests, including before multipart parsing.
    global _previous_tempdir, _configured
    if not _configured:
        _previous_tempdir = tempfile.tempdir
        _configured = True
    tempfile.tempdir = str(staging_directory())


def restore_multipart_directory() -> None:
    global _configured
    if _configured:
        tempfile.tempdir = _previous_tempdir
        _configured = False


def create_staging_file():
    directory = staging_directory()
    with _active_lock:
        fd, name = tempfile.mkstemp(prefix="upload-", suffix=".part", dir=directory)
        path = Path(name)
        _active_paths.add(path)
    return path, os.fdopen(fd, "wb")


def release_staging_file(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    finally:
        with _active_lock:
            _active_paths.discard(path)


def register_generated_image(run: AgentRun, reference_id: str, title: str) -> UploadedReference:
    """Copy a completed image into its owner's reference storage under a stable id."""
    if run.status != "completed" or run.mediaType != "image":
        raise HTTPException(status_code=409, detail="生图任务尚未返回可用图片")
    store = app_config.get_state_store()
    user_root = (app_config.UPLOADS_DIR / run.userId).resolve()
    try:
        record = store.get_uploaded_reference(reference_id)
    except RecordNotFoundError:
        record = None
    if record:
        path = Path(record["path"]).resolve()
        if record["userId"] != run.userId or not path.is_relative_to(user_root) or not path.is_file():
            raise HTTPException(status_code=409, detail="已登记的参考图文件不可用")
    else:
        run_root = (app_config.OUTPUTS_DIR / run.id).resolve()
        urls = [run.finalVideoUrl]
        for scene in run.scenes:
            urls.extend([scene.videoUrl, *scene.mediaUrls])
        source = next(
            (path for url in urls if (path := agent_service.output_url_to_local_path(url)) and path.is_relative_to(run_root)),
            None,
        )
        if source is None:
            raise HTTPException(status_code=409, detail="生成服务尚未保存可用的本地图片")
        staged_path, staged_file = create_staging_file()
        try:
            digest = hashlib.sha256()
            size = 0
            with staged_file, source.open("rb") as source_file:
                chunk = source_file.read(CHUNK_BYTES)
                suffix = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}.get(detect_image_type(chunk))
                if not suffix:
                    raise HTTPException(status_code=400, detail="生成图片需为 PNG、JPG 或 WebP 格式")
                while chunk:
                    size += len(chunk)
                    if size > app_config.MAX_UPLOAD_BYTES:
                        raise HTTPException(status_code=413, detail="生成图片超过单张参考图大小限制")
                    digest.update(chunk)
                    staged_file.write(chunk)
                    chunk = source_file.read(CHUNK_BYTES)
            payload = {
                "id": reference_id,
                "userId": run.userId,
                "name": f"{title}{suffix}",
                "path": str(user_root / f"{reference_id}{suffix}"),
                "mediaType": "image",
                "sizeBytes": size,
                "contentSha256": digest.hexdigest(),
                "uploadKey": reference_id,
                "uploadScope": "studio-generated",
            }

            def accept():
                # Generated references are paid outputs: only the byte cap applies.
                return store.accept_uploaded_reference(
                    payload, staged_path=staged_path, count_limit=None,
                    total_limit=app_config.MAX_UPLOAD_TOTAL_BYTES_PER_USER,
                )

            try:
                record = accept()
            except UploadQuotaError:
                agent_service.cleanup_orphaned_references(user_id=run.userId, generated_without_grace=True)
                record = accept()
        except UploadQuotaError as exc:
            raise HTTPException(status_code=429, detail=str(exc)) from exc
        finally:
            release_staging_file(staged_path)
    reference = UploadedReference(**record)
    uploaded_references[reference.id] = reference
    return reference


def cleanup_staging_files(now: float | None = None) -> int:
    cutoff = (time.time() if now is None else now) - 86400
    removed = 0
    with _active_lock:
        for path in staging_directory().glob("upload-*.part"):
            if path in _active_paths:
                continue
            try:
                if path.is_file() and path.stat().st_mtime < cutoff:
                    path.unlink()
                    removed += 1
            except OSError:
                logger.warning("Cannot remove upload staging file %s", path, exc_info=True)
    return removed


async def disk_operation(function, *args, **kwargs):
    """Finish disk work before propagating cancellation; never unlink under a writer."""
    task = asyncio.create_task(asyncio.to_thread(function, *args, **kwargs))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        try:
            await task
        except Exception:
            logger.exception("Upload disk operation failed during cancellation")
        raise


# ------------------------------------------------------------------
# User asset library helpers (shared with AI 导演)
# ------------------------------------------------------------------

def _library_sort_key(record: Dict[str, Any]):
    order = record.get("libraryOrder")
    return (0, 0) if not isinstance(order, int) else (1, order)


def _library_item_summary(record: Dict[str, Any]) -> Dict[str, Any]:
    size = int(record.get("sizeBytes") or 0)
    if size <= 0:
        path = Path(record.get("path") or "")
        size = path.stat().st_size if path.is_file() else 0
    return {
        "id": record["id"],
        "name": record.get("name") or record["id"],
        "category": normalize_library_category(record.get("libraryCategory")),
        "mediaType": record.get("mediaType") or "image",
        "size": size,
        "createdAt": float(record.get("createdAt") or 0.0),
    }


def list_user_library_assets(user_id: str, *, category: str = "all") -> List[Dict[str, Any]]:
    records = app_config.get_state_store().list_uploaded_references(user_id=user_id, library_only=True)
    records = [record for record in records if record.get("inLibrary") and record["id"] in uploaded_references]
    if category in ("character", "scene"):
        records = [
            record for record in records
            if normalize_library_category(record.get("libraryCategory")) == category
        ]
    records.sort(key=_library_sort_key)
    return [_library_item_summary(record) for record in records]


def _validate_library_category(category: str) -> str:
    cleaned = str(category or "").strip()
    if cleaned not in ("character", "scene"):
        raise HTTPException(status_code=400, detail="资产分类只能是 character（角色）或 scene（场景）")
    return cleaned


def save_image_to_library(
    user: UserRecord,
    *,
    run_id: str = "",
    reference_id: str = "",
    name: str = "",
    category: str = "character",
    image_index: int = 0,
) -> Dict[str, Any]:
    """Save a completed generated image or an uploaded reference image into the user's asset library."""
    target_category = _validate_library_category(category)
    cleaned_name = _CONTROL_CHARS.sub("", str(name or "")).strip()[:80]
    run_id = (run_id or "").strip()
    reference_id = (reference_id or "").strip()
    if not run_id and not reference_id:
        raise HTTPException(status_code=400, detail="请提供要保存的生图任务 id（run_id）或参考图 id（reference_id）")
    if run_id and reference_id:
        raise HTTPException(status_code=400, detail="请只提供 run_id 或 reference_id 其中一项")

    store = app_config.get_state_store()
    user_root = (app_config.UPLOADS_DIR / user.id).resolve()

    if reference_id:
        reference = uploaded_references.get(reference_id)
        if not reference or reference.userId != user.id:
            raise HTTPException(status_code=404, detail="参考素材不存在或已清理")
        if (reference.mediaType or "image") != "image":
            raise HTTPException(status_code=400, detail="资产库只支持图片素材")
        file_path = Path(reference.path).resolve()
        if not file_path.is_relative_to(user_root) or not file_path.is_file():
            raise HTTPException(status_code=404, detail="参考图片文件不存在或已清理")
        size = int(reference.sizeBytes or file_path.stat().st_size)
        changes: Dict[str, Any] = {"inLibrary": True, "libraryCategory": target_category}
        if cleaned_name:
            changes["name"] = cleaned_name
        updated = reference.model_copy(update=changes)
        with store.transaction() as connection:
            if not reference.inLibrary:
                usage = connection.execute(
                    """SELECT
                           COALESCE(SUM(CASE WHEN COALESCE(json_extract(payload, '$.inLibrary'),0) = 1 THEN 1 ELSE 0 END), 0) AS cnt,
                           COALESCE(SUM(CASE WHEN COALESCE(json_extract(payload, '$.inLibrary'),0) = 1 THEN size_bytes ELSE 0 END), 0) AS bytes
                       FROM uploaded_references WHERE user_id = ?""",
                    (user.id,),
                ).fetchone()
                if int(usage["cnt"]) >= app_config.MAX_LIBRARY_ASSETS_PER_USER:
                    raise HTTPException(status_code=429, detail=f"资产库最多保存 {app_config.MAX_LIBRARY_ASSETS_PER_USER} 张图片")
                if int(usage["bytes"]) + size > app_config.MAX_LIBRARY_BYTES_PER_USER:
                    raise HTTPException(status_code=429, detail="资产库存储空间已满，请先清理不用的资产")
            store.upsert_uploaded_reference(jsonable_encoder(updated), connection=connection)
        uploaded_references[updated.id] = updated
        media_thumbs.ensure_upload_thumbnail(Path(updated.path), user.id, updated.id)
        return _library_item_summary(store.get_uploaded_reference(updated.id))

    run = agent_runs.get(run_id) or agent_service.load_agent_run_from_store(run_id)
    if not run or run.userId != user.id:
        raise HTTPException(status_code=404, detail="找不到这个生成任务")
    if run.status != "completed" or run.mediaType != "image":
        raise HTTPException(status_code=409, detail="只有已完成的生图任务可以保存到资产库")
    run_root = (app_config.OUTPUTS_DIR / run.id).resolve()
    urls: List[Optional[str]] = []
    for scene in run.scenes:
        urls.extend(scene.mediaUrls)
        if scene.videoUrl:
            urls.append(scene.videoUrl)
    if run.finalVideoUrl:
        urls.append(run.finalVideoUrl)
    paths: List[Path] = []
    seen_paths: set[Path] = set()
    for url in urls:
        local = agent_service.output_url_to_local_path(url)
        if local and local.is_relative_to(run_root) and local.is_file() and local not in seen_paths:
            seen_paths.add(local)
            paths.append(local)
    if not paths:
        raise HTTPException(status_code=409, detail="生成服务尚未保存可用的本地图片")
    if not 0 <= int(image_index) < len(paths):
        raise HTTPException(status_code=400, detail=f"图片序号无效，本次生图共有 {len(paths)} 张可用图片（序号 0-{len(paths) - 1}）")
    source = paths[int(image_index)]

    staged_path, staged_file = create_staging_file()
    try:
        digest = hashlib.sha256()
        size = 0
        with staged_file, source.open("rb") as source_file:
            chunk = source_file.read(CHUNK_BYTES)
            suffix = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}.get(detect_image_type(chunk))
            if not suffix:
                raise HTTPException(status_code=400, detail="生成图片需为 PNG、JPG 或 WebP 格式")
            while chunk:
                size += len(chunk)
                if size > app_config.MAX_UPLOAD_BYTES:
                    raise HTTPException(status_code=413, detail="生成图片超过单张资产大小限制")
                digest.update(chunk)
                staged_file.write(chunk)
                chunk = source_file.read(CHUNK_BYTES)
        new_id = f"ref-{secrets.token_hex(12)}"
        base_name = cleaned_name or _CONTROL_CHARS.sub("", (run.idea or "").strip())[:36] or "生成图片"
        final_name = base_name if Path(base_name).suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"} else f"{base_name}{suffix}"
        payload = {
            "id": new_id,
            "userId": user.id,
            "name": final_name[:80],
            "path": str(user_root / f"{new_id}{suffix}"),
            "mediaType": "image",
            "inLibrary": True,
            "libraryCategory": target_category,
            "sizeBytes": size,
            "contentSha256": digest.hexdigest(),
            "uploadKey": f"run-library:{run.id}:{int(image_index)}",
            "uploadScope": "library",
        }

        def accept():
            return store.accept_uploaded_reference(
                payload,
                staged_path=staged_path,
                count_limit=app_config.MAX_LIBRARY_ASSETS_PER_USER,
                total_limit=app_config.MAX_UPLOAD_TOTAL_BYTES_PER_USER,
                library_bytes_limit=app_config.MAX_LIBRARY_BYTES_PER_USER,
            )

        try:
            record = accept()
        except UploadQuotaError:
            agent_service.cleanup_orphaned_references(user_id=user.id, generated_without_grace=True)
            record = accept()
    except UploadQuotaError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except IdempotencyConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    finally:
        release_staging_file(staged_path)

    reference = UploadedReference(**record)
    updates: Dict[str, Any] = {}
    if cleaned_name and reference.name != final_name[:80]:
        updates["name"] = final_name[:80]
    if normalize_library_category(reference.libraryCategory) != target_category:
        updates["libraryCategory"] = target_category
    if not reference.inLibrary:
        updates["inLibrary"] = True
    if updates:
        reference = reference.model_copy(update=updates)
        store.upsert_uploaded_reference(jsonable_encoder(reference))
    uploaded_references[reference.id] = reference
    media_thumbs.ensure_upload_thumbnail(Path(reference.path), user.id, reference.id)
    return _library_item_summary(store.get_uploaded_reference(reference.id))


def update_user_library_asset(
    user_id: str,
    asset_id: str,
    *,
    name: Optional[str] = None,
    category: Optional[str] = None,
) -> Dict[str, Any]:
    reference = uploaded_references.get(asset_id)
    if not reference or reference.userId != user_id or not reference.inLibrary:
        raise HTTPException(status_code=404, detail="资产不存在或已删除")
    changes: Dict[str, Any] = {}
    if name is not None:
        cleaned = _CONTROL_CHARS.sub("", name).strip()[:80]
        if not cleaned:
            raise HTTPException(status_code=400, detail="资产名称不能为空")
        changes["name"] = cleaned
    target_category: Optional[str] = None
    if category is not None:
        target_category = _validate_library_category(category)
    if not changes and target_category is None:
        raise HTTPException(status_code=400, detail="请提供新的资产名称或分类")

    store = app_config.get_state_store()
    if target_category is not None and target_category != normalize_library_category(reference.libraryCategory):
        others = [
            uploaded_references[record["id"]]
            for record in store.list_uploaded_references(user_id=user_id, library_only=True)
            if record.get("inLibrary") and record["id"] in uploaded_references
            and normalize_library_category(record.get("libraryCategory")) == target_category
        ]
        others.sort(key=lambda item: _library_sort_key({"libraryOrder": item.libraryOrder}))
        reordered = [
            item.model_copy(update={
                **(changes if item.id == asset_id else {}),
                "libraryCategory": target_category,
                "libraryOrder": index,
            })
            for index, item in enumerate([reference, *others])
        ]
        with store.transaction() as connection:
            for item in reordered:
                store.upsert_uploaded_reference(jsonable_encoder(item), connection=connection)
        for item in reordered:
            uploaded_references[item.id] = item
        return _library_item_summary(store.get_uploaded_reference(asset_id))

    updated = reference.model_copy(update=changes)
    uploaded_references[asset_id] = updated
    agent_service.persist_uploaded_reference(updated)
    return _library_item_summary(store.get_uploaded_reference(asset_id))


def delete_user_library_asset(user_id: str, asset_id: str) -> Dict[str, Any]:
    # The library flag and the decision to keep a task's reference must be
    # committed together, including when the request comes from the agent.
    store = app_config.get_state_store()
    with store.transaction() as connection:
        try:
            record = store.get_uploaded_reference(asset_id, connection=connection)
        except RecordNotFoundError as exc:
            raise HTTPException(status_code=404, detail="资产不存在或已删除") from exc
        if record["userId"] != user_id or not record.get("inLibrary"):
            raise HTTPException(status_code=404, detail="资产不存在或已删除")
        record["inLibrary"] = False
        store.upsert_uploaded_reference(record, connection=connection)
        removed = store.detach_unused_uploads(
            user_id=user_id, cutoff=float("inf"), reference_id=asset_id, connection=connection,
        )
    if removed:
        agent_service.remove_detached_uploads(removed)
    else:
        uploaded_references[asset_id] = UploadedReference(**record)
    return {"deleted": True, "assetId": asset_id, "name": record["name"]}
