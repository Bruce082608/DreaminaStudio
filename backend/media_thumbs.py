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

try:
    from . import app_config
except ImportError:  # pragma: no cover - flat layout fallback
    import app_config

logger = logging.getLogger("dreamina_backend")

THUMB_DIR_NAME = ".thumbs"
THUMB_SUFFIX = ".jpg"
THUMB_MAX_EDGE = 640
# The first visit after a release asks for a whole page of covers at once.
# Two encoders keep a 2-core server responsive; the rest wait their turn.
MAX_PARALLEL_ENCODES = 2
ENCODE_WAIT_SECONDS = 30
ENCODE_TIMEOUT_SECONDS = 20
VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v", ".webm", ".mkv"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}

_encode_slots = threading.BoundedSemaphore(MAX_PARALLEL_ENCODES)
_target_locks: dict[str, threading.Lock] = {}
_target_locks_guard = threading.Lock()


def thumbnail_path(relative_path: str) -> Path:
    """Where the cover of an output file (path relative to OUTPUTS_DIR) lives."""
    parts = Path(relative_path).parts
    root = app_config.OUTPUTS_DIR
    if len(parts) > 1:
        return root / parts[0] / THUMB_DIR_NAME / Path(*parts[1:]).with_name(parts[-1] + THUMB_SUFFIX)
    return root / THUMB_DIR_NAME / (parts[0] + THUMB_SUFFIX)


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
    # One small lock per output file ever asked for; outputs number in thousands.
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


if __name__ == "__main__":  # pragma: no cover - operator entry point
    logging.basicConfig(level=logging.INFO)
    print(backfill())
