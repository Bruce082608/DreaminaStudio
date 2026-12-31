"""Keep resident memory close to what the backend really uses.

The production host has under 2 GB for several services. glibc's defaults work
against that: freeing one large block (the ~19 MB argon2 buffer of the first
password check) raises its mmap and trim thresholds for good, every worker
thread may grow an arena of its own, and with transparent huge pages set to
"always" the kernel fills sparse heap areas back up. Memory from a past burst
then stays with the process until the next restart.

Everything here is a no-op where glibc's malloc is not available.
"""
import asyncio
import ctypes
import logging
import os
import sys
import threading
import time
from typing import Callable, Dict, Optional

logger = logging.getLogger("dreamina_backend")

# mallopt() parameters, see malloc.h.
_M_TRIM_THRESHOLD = -1
_M_MMAP_THRESHOLD = -3
_M_ARENA_MAX = -8
_PR_SET_THP_DISABLE = 41

# Setting the thresholds also turns their automatic growth off.
MALLOC_THRESHOLD_BYTES = 1024 * 1024
MALLOC_ARENAS = 2
MAINTENANCE_INTERVAL_SECONDS = 60
TRIM_GROWTH_BYTES = 4 * 1024 * 1024
IDLE_RELEASE_SECONDS = 15 * 60

_idle_lock = threading.Lock()
_idle_last_used: Dict[Callable[[], None], Optional[float]] = {}


def _libc():
    if not sys.platform.startswith("linux"):
        return None
    try:
        libc = ctypes.CDLL(None)
        libc.mallopt, libc.malloc_trim  # musl has neither
        return libc
    except (OSError, AttributeError):
        return None


def configure_allocator() -> bool:
    """Call once, before worker threads start."""
    libc = _libc()
    if libc is None:
        return False
    libc.mallopt(_M_ARENA_MAX, MALLOC_ARENAS)
    libc.mallopt(_M_MMAP_THRESHOLD, MALLOC_THRESHOLD_BYTES)
    libc.mallopt(_M_TRIM_THRESHOLD, MALLOC_THRESHOLD_BYTES)
    if hasattr(libc, "prctl"):
        libc.prctl(_PR_SET_THP_DISABLE, 1, 0, 0, 0)
    return True


def release_when_idle(release: Callable[[], None]) -> Callable[[], None]:
    """Register a rebuildable cache; call the returned function on every use.

    ``release`` runs after ``IDLE_RELEASE_SECONDS`` without a use. It must be
    safe while another thread still uses what it drops.
    """
    with _idle_lock:
        _idle_last_used[release] = None

    def touch() -> None:
        with _idle_lock:
            _idle_last_used[release] = time.monotonic()

    return touch


def release_idle_caches(now: Optional[float] = None) -> int:
    now = time.monotonic() if now is None else now
    with _idle_lock:
        due = [release for release, used in _idle_last_used.items()
               if used is not None and now - used >= IDLE_RELEASE_SECONDS]
        for release in due:
            _idle_last_used[release] = None
    for release in due:
        release()
    return len(due)


def resident_bytes() -> int:
    try:
        with open("/proc/self/statm", encoding="ascii") as file:
            return int(file.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, IndexError, AttributeError):
        return 0


def trim() -> int:
    """Return free heap pages to the system; the resident size afterwards."""
    libc = _libc()
    if libc is not None:
        libc.malloc_trim(0)
    return resident_bytes()


async def maintenance_worker() -> None:
    baseline = await asyncio.to_thread(trim)
    while True:
        await asyncio.sleep(MAINTENANCE_INTERVAL_SECONDS)
        try:
            released = await asyncio.to_thread(release_idle_caches)
            # An idle server skips the trim; only growth since the last one is worth it.
            if released or resident_bytes() > baseline + TRIM_GROWTH_BYTES:
                baseline = await asyncio.to_thread(trim)
        except Exception:
            logger.exception("Memory maintenance failed")
