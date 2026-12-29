"""Home-PC ComfyUI Wan2.2 lane (admin-only), served by a pull-based worker.

The server never connects to the home PC. A shot becomes a ``worker_jobs``
row; the worker on the administrator's computer long-polls for it over
HTTPS, runs a whitelisted ComfyUI template locally and uploads the mp4. This
module creates jobs, tracks the worker heartbeat and waits for completion.
"""
import asyncio
import logging
import secrets
import time
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, Iterable, Optional

try:
    from . import app_config
    from .app_config import get_state_store
    from .dreamina_capabilities import COMFYUI_PROVIDER
    from .jimeng_cli import JimengCliResult, JimengCliTaskUpdate
    from .media_probe import probe_image_size
    from .provider_errors import ExternalProviderError, ExternalTaskPending
    from .provider_media import is_mp4
    from .state_store import IdempotencyConflictError
except ImportError:  # pragma: no cover - flat layout fallback
    import app_config
    from app_config import get_state_store
    from dreamina_capabilities import COMFYUI_PROVIDER
    from jimeng_cli import JimengCliResult, JimengCliTaskUpdate
    from media_probe import probe_image_size
    from provider_errors import ExternalProviderError, ExternalTaskPending
    from provider_media import is_mp4
    from state_store import IdempotencyConflictError

logger = logging.getLogger("dreamina_backend")

WAN22_FRAMES = 81
# (width, height) per ratio for the Wan2.2 Remix workflow at 480p.
WAN22_SIZES = {
    "9:16": (480, 832),
    "16:9": (832, 480),
    "1:1": (624, 624),
}
JOB_POLL_SECONDS = 2.0
ACTIVE_JOB_STATUSES = ("pending", "claimed", "running")

_worker_state: Dict[str, Any] = {
    "workerId": None,
    "lastSeenAt": 0.0,
    "accepting": False,
    "version": None,
    "comfy": {},
}
class _LoopEvent:
    """An asyncio.Event that may be set from any thread (sync routes run in a pool)."""

    def __init__(self) -> None:
        self.loop = asyncio.get_running_loop()
        self.event = asyncio.Event()

    def set(self) -> None:
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is self.loop:
            self.event.set()
        elif not self.loop.is_closed():
            self.loop.call_soon_threadsafe(self.event.set)


_job_events: Dict[str, _LoopEvent] = {}
_job_waiters: "set[_LoopEvent]" = set()
_new_job_event = None  # kept for test resets; waiters live in _job_waiters


# ---------------------------------------------------------------------------
# Worker presence
# ---------------------------------------------------------------------------

def record_heartbeat(payload: Dict[str, Any]) -> Dict[str, Any]:
    _worker_state.update(
        {
            "workerId": str(payload.get("workerId") or "home-pc")[:64],
            "lastSeenAt": time.time(),
            "accepting": bool(payload.get("accepting", True)),
            "version": str(payload.get("version") or "")[:32] or None,
            "comfy": payload.get("comfy") if isinstance(payload.get("comfy"), dict) else {},
        }
    )
    return worker_status()


def touch_worker(worker_id: str) -> None:
    _worker_state["workerId"] = worker_id[:64]
    _worker_state["lastSeenAt"] = time.time()


def worker_online(now: Optional[float] = None) -> bool:
    checked_at = time.time() if now is None else now
    return (
        bool(app_config.COMFY_WORKER_TOKEN)
        and bool(_worker_state.get("accepting"))
        and checked_at - float(_worker_state.get("lastSeenAt") or 0.0) <= app_config.COMFY_WORKER_HEARTBEAT_TTL_SECONDS
    )


def worker_status() -> Dict[str, Any]:
    last_seen = float(_worker_state.get("lastSeenAt") or 0.0)
    try:
        active_jobs = get_state_store().list_worker_jobs(provider=COMFYUI_PROVIDER, statuses=ACTIVE_JOB_STATUSES, limit=20)
    except Exception:
        active_jobs = []
    return {
        "configured": bool(app_config.COMFY_WORKER_TOKEN),
        "online": worker_online(),
        "workerId": _worker_state.get("workerId"),
        "accepting": bool(_worker_state.get("accepting")),
        "lastSeenAt": last_seen or None,
        "version": _worker_state.get("version"),
        "comfy": _worker_state.get("comfy") or {},
        "queued": sum(1 for job in active_jobs if job["status"] == "pending"),
        "running": [
            {"id": job["id"], "runId": job["runId"], "status": job["status"], "progress": job["progress"]}
            for job in active_jobs
            if job["status"] in {"claimed", "running"}
        ],
    }


def notify_new_job() -> None:
    for waiter in list(_job_waiters):
        waiter.set()


def notify_job_changed(job_id: str) -> None:
    waiter = _job_events.get(job_id)
    if waiter is not None:
        waiter.set()


async def _wait(event: asyncio.Event, timeout: float) -> None:
    # wait_for(event.wait()) can swallow task cancellation when a claim or
    # progress signal wakes the inner task in the same event-loop turn.
    timer = asyncio.get_running_loop().call_later(timeout, event.set)
    try:
        await event.wait()
    finally:
        timer.cancel()


async def wait_for_new_job(timeout: float) -> None:
    waiter = _LoopEvent()
    _job_waiters.add(waiter)
    try:
        await _wait(waiter.event, timeout)
    finally:
        _job_waiters.discard(waiter)


# ---------------------------------------------------------------------------
# Jobs
# ---------------------------------------------------------------------------

def wan22_job_spec(task_type: str, ratio: str, image_paths: Iterable[Path]) -> Dict[str, Any]:
    images = [Path(path) for path in image_paths]
    if task_type == "text2video":
        width, height = WAN22_SIZES.get(ratio or "9:16", WAN22_SIZES["9:16"])
        return {"template": "wan22_t2v", "width": width, "height": height, "inputs": []}
    if task_type == "image2video":
        if len(images) != 1:
            raise ExternalProviderError("本地图生视频需要 1 张首帧图片", code="InvalidReferences")
        size = probe_image_size(images[0])
        if size and size[0] > size[1] * 1.15:
            width, height = WAN22_SIZES["16:9"]
        elif size and size[1] > size[0] * 1.15:
            width, height = WAN22_SIZES["9:16"]
        elif size:
            width, height = WAN22_SIZES["1:1"]
        else:
            width, height = WAN22_SIZES["9:16"]
        return {
            "template": "wan22_i2v",
            "width": width,
            "height": height,
            "inputs": [{"kind": "image", "path": str(images[0]), "filename": images[0].name}],
        }
    raise ExternalProviderError("本地 Wan2.2 仅支持文生视频与图生视频", code="UnsupportedTask")


def _bound_job(run, scene_id, **options):
    try:
        return get_state_store().bind_worker_job(
            provider=COMFYUI_PROVIDER, run_id=run.id, scene_id=scene_id, user_id=run.userId, **options,
        )
    except IdempotencyConflictError as exc:
        raise ExternalProviderError(str(exc), code="LocalJobMismatch") from exc


def create_local_job(*, run: Any, scene: Any, task_type: str, image_paths: Iterable[Path]) -> Dict[str, Any]:
    spec = wan22_job_spec(task_type, run.ratio, image_paths)
    job = _bound_job(
        run, scene.id, create={
            "id": f"wjob-{int(time.time() * 1000)}-{secrets.token_hex(6)}",
            "template": spec["template"],
            "params": {
                "prompt": scene.prompt,
                "width": spec["width"],
                "height": spec["height"],
                "length": WAN22_FRAMES,
                "seed": secrets.randbelow(2**48),
            },
            "inputs": spec["inputs"],
        }
    )
    notify_new_job()
    logger.info("Local ComfyUI job %s created for run %s scene %s.", job["id"], run.id, scene.id)
    return job


def fail_local_job(job: Dict[str, Any], message: str) -> bool:
    updated = get_state_store().update_worker_job(
        job["id"],
        expected_statuses=(job["status"],),
        expected_progress_at=job.get("progressAt"),
        status="failed",
        error=message[:500],
        stage="failed",
    )
    if updated:
        notify_job_changed(job["id"])
    return bool(updated)


def is_worker_video(path: Path) -> bool:
    """Check top-level MP4 box boundaries and require both metadata and media."""
    if not is_mp4(path):
        return False
    movie = media = False
    with path.open("rb") as stream:
        size = stream.seek(0, 2)
        offset = 0
        while offset < size:
            stream.seek(offset)
            header = stream.read(8)
            if len(header) != 8:
                return False
            length, kind = int.from_bytes(header[:4], "big"), header[4:]
            if length == 1:
                header += stream.read(8)
                if len(header) != 16:
                    return False
                length = int.from_bytes(header[8:], "big")
            elif length == 0:
                length = size - offset
            if length < len(header) or length > size - offset:
                return False
            movie |= kind == b"moov" and length >= len(header) + 8
            media |= kind == b"mdat" and length > len(header)
            offset += length
    return movie and media


def _job_result(job: Dict[str, Any]) -> JimengCliResult:
    try:
        from .upload_service import fingerprint_video
    except ImportError:  # pragma: no cover - flat layout fallback
        from upload_service import fingerprint_video

    result_path = Path(str(job.get("resultPath") or ""))
    expected = app_config.OUTPUTS_DIR.resolve() / job["runId"] / job["sceneId"] / f"wan22-{job['id']}.mp4"
    digest = job.get("resultDigest")
    try:
        valid = (
            result_path.is_file() and result_path.resolve() == expected and is_worker_video(result_path)
            and (digest is None or fingerprint_video(result_path)[0] == digest)
        )
    except (OSError, ValueError, RuntimeError):
        valid = False
    if not valid:
        raise ExternalTaskPending(
            job["id"], "本地任务已上传，但文件缺失或内容有变，请检查原文件和存储。", status="succeeded",
        )
    return JimengCliResult(video_url=str(result_path), files=[str(result_path)], submit_id=job["id"], media_type="video")


def _job_failure(job: Dict[str, Any]) -> ExternalProviderError:
    reason = str(job.get("error") or "本地 ComfyUI 未提供失败原因")
    lowered = reason.lower()
    if "out of memory" in lowered or "oom" in lowered or "cuda" in lowered:
        message = "本地显卡显存不足，生成失败，已自动退回积分"
    else:
        message = f"本地 ComfyUI 生成失败：{reason[:200]}"
    return ExternalProviderError(message, reason=reason, code="LocalJobFailed", submit_id=job["id"], result=job)


def recover_local_result(run, shot, *, expire_reason=None) -> Optional[JimengCliResult]:
    """Read durable results without a live PC. At expiry, retire active work before refunding."""
    job = _bound_job(run, shot.id, job_id=shot.externalTaskId, expire_reason=expire_reason)
    if not job:
        return None
    shot.externalTaskId = job["id"]
    if job["status"] == "succeeded":
        return _job_result(job)
    if job["status"] in {"failed", "cancelled"}:
        raise _job_failure(job)
    return None


async def generate_local_media(
    *,
    run: Any,
    scene: Any,
    shot: Any,
    task_type: str,
    image_paths: Iterable[Path] = (),
    output_dir: Path,
    on_submit: Optional[Callable[[str], Awaitable[Any]]] = None,
    on_update: Optional[Callable[[JimengCliTaskUpdate], Awaitable[Any]]] = None,
    timeout_seconds: float = 1800,
) -> JimengCliResult:
    """Create (or resume) the worker job for a shot and wait for the mp4."""
    store = get_state_store()
    job: Optional[Dict[str, Any]] = None
    job_id = (getattr(shot, "externalTaskId", None) or "").strip()
    if job_id:
        job = await asyncio.to_thread(_bound_job, run, scene.id, job_id=job_id)
    if job is None:
        job = await asyncio.to_thread(create_local_job, run=run, scene=scene, task_type=task_type, image_paths=image_paths)
        job_id = job["id"]
        if on_submit:
            await on_submit(job_id)

    waiter = _job_events.setdefault(job_id, _LoopEvent())
    event = waiter.event
    deadline = time.monotonic() + max(float(timeout_seconds), 1.0)
    last_reported: Optional[tuple] = None
    offline_since: Optional[float] = None
    try:
        while True:
            job = await asyncio.to_thread(store.get_worker_job, job_id)
            status = job["status"]
            if (status, job["progress"]) != last_reported:
                last_reported = (status, job["progress"])
                if status in {"claimed", "running"}:
                    shot.progress = max(int(shot.progress or 0), min(95, 10 + int(job["progress"] or 0) * 85 // 100))
                if on_update:
                    await on_update(JimengCliTaskUpdate(submit_id=job_id, status=status))
            if status == "succeeded":
                return await asyncio.to_thread(_job_result, job)
            if status in {"failed", "cancelled"}:
                raise _job_failure(job)
            now = time.time()
            if status in {"claimed", "running"}:
                progress_at = float(job.get("progressAt") or job.get("claimedAt") or now)
                if now - progress_at > app_config.COMFY_JOB_STALL_SECONDS:
                    message = "本地 ComfyUI 长时间没有进度，任务已取消"
                    if not await asyncio.to_thread(fail_local_job, job, message):
                        continue  # Claim, progress or upload won. Read the current state.
                    raise ExternalProviderError(f"{message}，已自动退回积分", code="LocalJobStalled", submit_id=job_id)
            elif status == "pending":
                if worker_online(now):
                    offline_since = None
                else:
                    offline_since = offline_since or now
                    if now - offline_since > app_config.COMFY_JOB_STALL_SECONDS:
                        message = "本地 ComfyUI 通道离线，任务未被领取"
                        if not await asyncio.to_thread(fail_local_job, job, message):
                            continue
                        raise ExternalProviderError(f"{message}，已自动退回积分", code="LocalWorkerOffline", submit_id=job_id)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ExternalTaskPending(job_id, "本地 ComfyUI 任务仍在处理中，将继续等待", status=status)
            event.clear()
            await _wait(event, min(JOB_POLL_SECONDS, remaining))
    finally:
        _job_events.pop(job_id, None)


def close_legacy_job(run_id: str) -> None:
    """Older versions could already have refunded a still-active local job."""
    store = get_state_store()
    with store.transaction() as connection:
        store.cancel_worker_jobs(connection, run_id, "任务已退款，已停止处理")
