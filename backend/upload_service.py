"""Disk-backed upload staging. No generation concurrency limits live here."""
import asyncio
import hashlib
import logging
import os
import tempfile
import threading
import time
from contextlib import suppress
from pathlib import Path
from fastapi import HTTPException
from fastapi.routing import APIRoute
from starlette.formparsers import MultiPartException, MultiPartParser

try:
    from . import agent_service, app_config
    from .runtime_state import uploaded_references
    from .schemas import AgentRun, UploadedReference
    from .security_utils import detect_image_type
    from .state_store import RecordNotFoundError, UploadQuotaError
except ImportError:  # pragma: no cover
    import agent_service
    import app_config
    from runtime_state import uploaded_references
    from schemas import AgentRun, UploadedReference
    from security_utils import detect_image_type
    from state_store import RecordNotFoundError, UploadQuotaError

logger = logging.getLogger("dreamina_backend")
CHUNK_BYTES = 1024 * 1024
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
