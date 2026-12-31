"""Small cover images for history cards.

A history card used to load the original output just to draw a ~300 px tile.
On production a video averages ~10 MB and an image ~3 MB PNG, and every
history read signs a new URL, so the browser re-downloaded all of it on every
visit. A cover is one scaled JPEG frame (tens of KB), made with ffmpeg the first
time it is asked for and kept under ``<run>/.thumbs/`` so deleting the run
removes it too. The folder sits next to the scene folders, outside the paths
that output recovery scans for results.
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Optional
from weakref import WeakValueDictionary

try:
    from . import app_config
except ImportError:  # pragma: no cover - flat layout fallback
    import app_config

logger = logging.getLogger("dreamina_backend")

THUMB_DIR_NAME = ".thumbs"
THUMB_SUFFIX = ".jpg"
THUMB_MAX_EDGE = 640
ASSET_THUMB_MAX_EDGE = 480
ASSET_THUMB_WEBP_SUFFIX = ".webp"
ASSET_THUMB_JPG_SUFFIX = ".jpg"
THUMB_MEDIA_TYPES = {
    ".webp": "image/webp",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}
# The first visit after a release asks for a whole page of covers at once.
# Two encoders keep a 2-core server responsive; the rest wait their turn.
MAX_PARALLEL_ENCODES = 2
ENCODE_WAIT_SECONDS = 30
ENCODE_TIMEOUT_SECONDS = 20
VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v", ".webm", ".mkv"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}

_encode_slots = threading.BoundedSemaphore(MAX_PARALLEL_ENCODES)
_target_locks: WeakValueDictionary[str, threading.Lock] = WeakValueDictionary()
_target_locks_guard = threading.Lock()


def thumbnail_media_type(path: Path) -> str:
    return THUMB_MEDIA_TYPES.get(path.suffix.lower(), "image/jpeg")


def thumbnail_path(relative_path: str) -> Path:
    """Where the cover of an output file (path relative to OUTPUTS_DIR) lives."""
    parts = Path(relative_path).parts
    root = app_config.OUTPUTS_DIR
    if len(parts) > 1:
        return root / parts[0] / THUMB_DIR_NAME / Path(*parts[1:]).with_name(parts[-1] + THUMB_SUFFIX)
    return root / THUMB_DIR_NAME / (parts[0] + THUMB_SUFFIX)


def upload_thumbnail_path(user_id: str, asset_id: str, suffix: str = ASSET_THUMB_WEBP_SUFFIX) -> Path:
    """Where the thumbnail of an uploaded reference image lives."""
    return app_config.UPLOADS_DIR / user_id / THUMB_DIR_NAME / f"{asset_id}{suffix}"


def _is_fresh(thumb: Path, source: Path) -> bool:
    try:
        return thumb.stat().st_size > 0 and thumb.stat().st_mtime >= source.stat().st_mtime
    except OSError:
        return False


def _ffmpeg_command(ffmpeg: str, source: Path, destination: Path, *, seek: bool) -> list[str]:
    scale = (
        f"scale='min({THUMB_MAX_EDGE},iw)':'min({THUMB_MAX_EDGE},ih)'"
        ":force_original_aspect_ratio=decrease,format=yuvj420p"
    )
    # 0.1 s skips the black first frame many generated videos open with.
    seek_args = ["-ss", "0.1"] if seek else []
    return [
        ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-threads", "1",
        *seek_args, "-i", str(source), "-frames:v", "1", "-vf", scale, "-q:v", "5",
        "-f", "image2", str(destination),
    ]


def _encode(source: Path, destination: Path) -> bool:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        logger.warning("Cover image skipped because ffmpeg is unavailable.")
        return False
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f"{destination.name}.{os.getpid()}.{threading.get_ident()}.part")
    is_video = source.suffix.lower() in VIDEO_SUFFIXES
    creation_flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        # A clip shorter than the seek point yields no frame; retry from its start.
        for seek in ([True, False] if is_video else [False]):
            temporary.unlink(missing_ok=True)
            try:
                result = subprocess.run(
                    _ffmpeg_command(ffmpeg, source, temporary, seek=seek),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    timeout=ENCODE_TIMEOUT_SECONDS,
                    creationflags=creation_flags,
                    check=False,
                )
            except subprocess.TimeoutExpired:
                logger.warning("Cover image timed out for %s.", source)
                return False
            if result.returncode == 0 and temporary.is_file() and temporary.stat().st_size > 0:
                os.replace(temporary, destination)
                return True
        detail = result.stderr.decode("utf-8", errors="replace").strip().splitlines()
        logger.warning("Cover image failed for %s: %s", source, detail[-1][:300] if detail else "no frame")
        return False
    except OSError:
        logger.warning("Cover image failed for %s.", source, exc_info=True)
        return False
    finally:
        temporary.unlink(missing_ok=True)


def _target_lock(key: str) -> threading.Lock:
    # Holders and waiters keep the lock alive. Guard creation so parallel
    # misses for the same cover still share a single encoder.
    with _target_locks_guard:
        return _target_locks.setdefault(key, threading.Lock())


def ensure_thumbnail(source: Path, relative_path: str) -> Optional[Path]:
    """The cover of ``source``, made now if missing or stale; None if it can't be."""
    if source.suffix.lower() not in VIDEO_SUFFIXES | IMAGE_SUFFIXES:
        return None
    destination = thumbnail_path(relative_path)
    if _is_fresh(destination, source):
        return destination
    # Concurrent requests for one file wait for a single encode.
    with _target_lock(str(destination)):
        if _is_fresh(destination, source):
            return destination
        if not _encode_slots.acquire(timeout=ENCODE_WAIT_SECONDS):
            return None
        try:
            return destination if _encode(source, destination) else None
        finally:
            _encode_slots.release()


def _find_fresh_upload_thumbnail(user_id: str, asset_id: str, source: Path) -> Optional[Path]:
    for suffix in (ASSET_THUMB_WEBP_SUFFIX, ASSET_THUMB_JPG_SUFFIX):
        candidate = upload_thumbnail_path(user_id, asset_id, suffix)
        if _is_fresh(candidate, source):
            return candidate
    return None


def _ffmpeg_upload_image_command(ffmpeg: str, source: Path, destination: Path, *, webp: bool) -> list[str]:
    if webp:
        scale = (
            f"scale='min({ASSET_THUMB_MAX_EDGE},iw)':'min({ASSET_THUMB_MAX_EDGE},ih)'"
            ":force_original_aspect_ratio=decrease"
        )
        return [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-threads", "1",
            "-i", str(source), "-frames:v", "1", "-vf", scale,
            "-c:v", "libwebp", "-quality", "80", "-compression_level", "4",
            "-f", "webp", str(destination),
        ]
    scale = (
        f"scale='min({ASSET_THUMB_MAX_EDGE},iw)':'min({ASSET_THUMB_MAX_EDGE},ih)'"
        ":force_original_aspect_ratio=decrease,format=yuvj420p"
    )
    return [
        ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-threads", "1",
        "-i", str(source), "-frames:v", "1", "-vf", scale, "-q:v", "5",
        "-f", "image2", str(destination),
    ]


def _encode_upload_thumbnail(source: Path, user_id: str, asset_id: str) -> Optional[Path]:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        logger.warning("Asset thumbnail skipped because ffmpeg is unavailable.")
        return None
    creation_flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    last_detail = "no frame"
    for webp, suffix in ((True, ASSET_THUMB_WEBP_SUFFIX), (False, ASSET_THUMB_JPG_SUFFIX)):
        destination = upload_thumbnail_path(user_id, asset_id, suffix)
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = destination.with_name(f"{destination.name}.{os.getpid()}.{threading.get_ident()}.part")
        try:
            temporary.unlink(missing_ok=True)
            result = subprocess.run(
                _ffmpeg_upload_image_command(ffmpeg, source, temporary, webp=webp),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                timeout=ENCODE_TIMEOUT_SECONDS,
                creationflags=creation_flags,
                check=False,
            )
            if result.returncode == 0 and temporary.is_file() and temporary.stat().st_size > 0:
                os.replace(temporary, destination)
                other_suffix = ASSET_THUMB_JPG_SUFFIX if webp else ASSET_THUMB_WEBP_SUFFIX
                upload_thumbnail_path(user_id, asset_id, other_suffix).unlink(missing_ok=True)
                return destination
            lines = result.stderr.decode("utf-8", errors="replace").strip().splitlines()
            if lines:
                last_detail = lines[-1][:300]
        except subprocess.TimeoutExpired:
            logger.warning("Asset thumbnail timed out for %s.", source)
            return None
        except OSError:
            logger.warning("Asset thumbnail failed for %s.", source, exc_info=True)
            return None
        finally:
            temporary.unlink(missing_ok=True)
    logger.warning("Asset thumbnail failed for %s: %s", source, last_detail)
    return None


def ensure_upload_thumbnail(source: Path, user_id: str, asset_id: str) -> Optional[Path]:
    """The scaled thumbnail of an uploaded reference image, made once and cached on disk."""
    if not user_id or not asset_id or source.suffix.lower() not in IMAGE_SUFFIXES:
        return None
    cached = _find_fresh_upload_thumbnail(user_id, asset_id, source)
    if cached is not None:
        return cached
    with _target_lock(f"upload:{user_id}:{asset_id}"):
        cached = _find_fresh_upload_thumbnail(user_id, asset_id, source)
        if cached is not None:
            return cached
        if not _encode_slots.acquire(timeout=ENCODE_WAIT_SECONDS):
            return None
        try:
            return _encode_upload_thumbnail(source, user_id, asset_id)
        finally:
            _encode_slots.release()


def remove_upload_thumbnail(user_id: str, asset_id: str) -> None:
    if not user_id or not asset_id:
        return
    for suffix in (ASSET_THUMB_WEBP_SUFFIX, ASSET_THUMB_JPG_SUFFIX):
        path = upload_thumbnail_path(user_id, asset_id, suffix)
        try:
            path.unlink(missing_ok=True)
        except OSError:
            logger.warning("Failed to remove asset thumbnail %s", path, exc_info=True)


def backfill(limit: Optional[int] = None) -> dict:
    """Make covers for outputs that have none yet (run once after a release)."""
    root = app_config.OUTPUTS_DIR
    made = skipped = failed = 0
    for source in sorted(root.glob("*/*/**/*")):
        if limit is not None and made >= limit:
            break
        if not source.is_file() or THUMB_DIR_NAME in source.relative_to(root).parts:
            continue
        if source.suffix.lower() not in VIDEO_SUFFIXES | IMAGE_SUFFIXES:
            continue
        relative = source.relative_to(root).as_posix()
        if _is_fresh(thumbnail_path(relative), source):
            skipped += 1
        elif ensure_thumbnail(source, relative):
            made += 1
        else:
            failed += 1
    return {"made": made, "skipped": skipped, "failed": failed}


def backfill_uploads(limit: Optional[int] = None) -> dict:
    """Make thumbnails for uploaded reference images that have none yet."""
    root = app_config.UPLOADS_DIR
    made = skipped = failed = 0
    if not root.is_dir():
        return {"made": 0, "skipped": 0, "failed": 0}
    for source in sorted(root.glob("*/*")):
        if limit is not None and made >= limit:
            break
        if not source.is_file() or THUMB_DIR_NAME in source.relative_to(root).parts:
            continue
        if source.suffix.lower() not in IMAGE_SUFFIXES:
            continue
        user_id = source.parent.name
        asset_id = source.stem
        if _find_fresh_upload_thumbnail(user_id, asset_id, source) is not None:
            skipped += 1
        elif ensure_upload_thumbnail(source, user_id, asset_id):
            made += 1
        else:
            failed += 1
    return {"made": made, "skipped": skipped, "failed": failed}


if __name__ == "__main__":  # pragma: no cover - operator entry point
    logging.basicConfig(level=logging.INFO)
    print({"outputs": backfill(), "uploads": backfill_uploads()})
