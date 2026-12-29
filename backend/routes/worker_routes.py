"""HTTP API for the administrator's home-PC ComfyUI worker (pull model).

The worker authenticates with a shared bearer token, long-polls for jobs,
downloads the job's reference image, reports progress and uploads the mp4.
The server never connects to the home PC, and ComfyUI stays on localhost.
"""
import asyncio
import hashlib
import hmac
import logging
import os
import secrets
import time
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, File, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

try:
    from .. import app_config, comfy_provider
    from ..dreamina_capabilities import COMFYUI_PROVIDER
    from ..performance import run_blocking
    from ..provider_media import is_mp4
    from ..state_store import IdempotencyConflictError, RecordNotFoundError
except ImportError:  # pragma: no cover - flat layout fallback
    import app_config
    import comfy_provider
    from dreamina_capabilities import COMFYUI_PROVIDER
    from performance import run_blocking
    from provider_media import is_mp4
    from state_store import IdempotencyConflictError, RecordNotFoundError

logger = logging.getLogger("dreamina_backend")
router = APIRouter(prefix="/worker", tags=["worker"])

CLAIM_LONG_POLL_SECONDS = 20.0
RESULT_CHUNK_BYTES = 1024 * 1024


class WorkerHeartbeat(BaseModel):
    workerId: str = Field(default="home-pc", max_length=64)
    version: Optional[str] = Field(default=None, max_length=32)
    accepting: bool = True
    comfy: Dict[str, Any] = Field(default_factory=dict)


class WorkerClaim(BaseModel):
    workerId: str = Field(default="home-pc", max_length=64)


class WorkerProgress(BaseModel):
    workerId: str = Field(default="home-pc", max_length=64)
    percent: int = Field(default=0, ge=0, le=100)
    stage: Optional[str] = Field(default=None, max_length=64)


class WorkerFailure(BaseModel):
    workerId: str = Field(default="home-pc", max_length=64)
    reason: str = Field(default="", max_length=2000)


def require_worker(authorization: Optional[str] = Header(default=None)) -> str:
    token = app_config.COMFY_WORKER_TOKEN
    if not token:
        raise HTTPException(status_code=503, detail="ComfyUI worker token is not configured")
    scheme, _, value = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(value.strip().encode(), token.encode()):
        raise HTTPException(status_code=401, detail="Invalid worker token")
    return value


def _job_for_worker(job: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": job["id"],
        "template": job["template"],
        "params": job["params"],
        "inputs": [
            {
                "index": index,
                "kind": item.get("kind", "image"),
                "filename": item.get("filename") or f"input-{index}",
                "url": f"/worker/jobs/{job['id']}/inputs/{index}",
            }
            for index, item in enumerate(job.get("inputs") or [])
        ],
    }


def _load_job(job_id: str) -> Dict[str, Any]:
    try:
        job = app_config.get_state_store().get_worker_job(job_id, require_active_run=True)
    except IdempotencyConflictError as exc:
        raise HTTPException(status_code=409, detail="Job is no longer active for this worker") from exc
    except RecordNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Job not found") from exc
    if job["provider"] != COMFYUI_PROVIDER:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


@router.post("/heartbeat")
def worker_heartbeat(payload: WorkerHeartbeat, _: str = Depends(require_worker)):
    status = comfy_provider.record_heartbeat(payload.model_dump())
    return {"ok": True, "serverTime": time.time(), "online": status["online"]}


@router.post("/jobs/claim")
async def claim_job(payload: WorkerClaim, _: str = Depends(require_worker)):
    deadline = time.monotonic() + CLAIM_LONG_POLL_SECONDS
    store = app_config.get_state_store()
    while True:
        comfy_provider.touch_worker(payload.workerId)
        job = await asyncio.to_thread(store.claim_worker_job, provider=COMFYUI_PROVIDER, worker_id=payload.workerId)
        if job:
            comfy_provider.notify_job_changed(job["id"])
            logger.info("Local ComfyUI job %s claimed by worker %s.", job["id"], payload.workerId)
            return _job_for_worker(job)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return Response(status_code=204)
        await comfy_provider.wait_for_new_job(min(remaining, 5.0))


@router.get("/jobs/{job_id}/inputs/{index}")
def download_job_input(job_id: str, index: int, worker_id: str = "home-pc", _: str = Depends(require_worker)):
    job = _load_job(job_id)
    if job["status"] not in {"claimed", "running"} or job.get("workerId") != worker_id:
        raise HTTPException(status_code=409, detail="Job is not claimed by this worker")
    inputs = job.get("inputs") or []
    if not 0 <= index < len(inputs):
        raise HTTPException(status_code=404, detail="Input not found")
    uploads_root = app_config.UPLOADS_DIR.resolve()
    target = Path(str(inputs[index].get("path") or "")).resolve()
    try:
        target.relative_to(uploads_root)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Input not found") from exc
    if not target.is_file():
        raise HTTPException(status_code=404, detail="Input not found")
    return FileResponse(target, filename=inputs[index].get("filename") or target.name)


@router.post("/jobs/{job_id}/progress")
def report_progress(job_id: str, payload: WorkerProgress, _: str = Depends(require_worker)):
    _load_job(job_id)
    comfy_provider.touch_worker(payload.workerId)
    updated = app_config.get_state_store().update_worker_job(
        job_id,
        expected_statuses=("claimed", "running"),
        worker_id=payload.workerId,
        status="running",
        progress=payload.percent,
        stage=(payload.stage or "running")[:64],
        progressAt=time.time(),
    )
    if not updated:
        raise HTTPException(status_code=409, detail="Job is no longer active for this worker")
    comfy_provider.notify_job_changed(job_id)
    return {"ok": True}


@router.post("/jobs/{job_id}/fail")
def report_failure(job_id: str, payload: WorkerFailure, _: str = Depends(require_worker)):
    _load_job(job_id)
    comfy_provider.touch_worker(payload.workerId)
    updated = app_config.get_state_store().update_worker_job(
        job_id,
        expected_statuses=("claimed", "running"),
        worker_id=payload.workerId,
        status="failed",
        error=(payload.reason or "worker reported failure")[:2000],
        stage="failed",
    )
    if not updated:
        raise HTTPException(status_code=409, detail="Job is no longer active for this worker")
    comfy_provider.notify_job_changed(job_id)
    logger.warning("Local ComfyUI job %s failed on worker: %s", job_id, payload.reason[:300])
    return {"ok": True}


@router.post("/jobs/{job_id}/result")
async def upload_result(
    job_id: str,
    video: UploadFile = File(...),
    worker_id: str = "home-pc",
    _: str = Depends(require_worker),
):
    job = await asyncio.to_thread(_load_job, job_id)
    if job["status"] not in {"claimed", "running"} or job.get("workerId") != worker_id:
        raise HTTPException(status_code=409, detail="Job is not active for this worker")
    comfy_provider.touch_worker(worker_id)
    output_dir = app_config.OUTPUTS_DIR / job["runId"] / job["sceneId"]
    destination = output_dir / f"wan22-{job_id}.mp4"
    temporary = output_dir / f".wan22-{job_id}-{secrets.token_hex(12)}.part"
    limit = app_config.COMFY_RESULT_MAX_BYTES

    def publish():
        output_dir.mkdir(parents=True, exist_ok=True)
        size, digest = 0, hashlib.sha256()
        try:
            with temporary.open("xb") as handle:
                while chunk := video.file.read(RESULT_CHUNK_BYTES):
                    size += len(chunk)
                    if size > limit:
                        raise HTTPException(status_code=413, detail="Result video is too large")
                    digest.update(chunk)
                    handle.write(chunk)
            if not is_mp4(temporary):
                raise HTTPException(status_code=400, detail="Result must be an MP4 video")

            # Only the winner may replace the public file. If the move fails,
            # SQLite rolls back and the worker can retry the original receipt.
            store = app_config.get_state_store()
            with store.transaction() as connection:
                updated = store.update_worker_job(
                    job_id, expected_statuses=("claimed", "running"), worker_id=worker_id,
                    status="succeeded", progress=100, stage="succeeded",
                    resultPath=str(destination), resultDigest=digest.hexdigest(),
                    progressAt=time.time(), connection=connection,
                )
                if not updated:
                    raise HTTPException(status_code=409, detail="Job is no longer active for this worker")
                os.replace(temporary, destination)
            return size
        finally:
            temporary.unlink(missing_ok=True)

    size = await run_blocking("worker_result_publish", publish)
    comfy_provider.notify_job_changed(job_id)
    logger.info("Local ComfyUI job %s finished (%s bytes).", job_id, size)
    return {"ok": True, "sizeBytes": size}
