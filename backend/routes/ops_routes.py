"""Health checks, output downloads and legacy diagnostics routes.

Route bodies were moved verbatim from the legacy monolithic main.py, so this
module imports the domain layers with wildcards to keep bare-name references
resolving exactly as before. Patchable singletons and constants are referenced
through their owning modules at call time.
"""
import asyncio
import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote, unquote, urlsplit

import httpx
from fastapi import APIRouter, Depends, File, Header, HTTPException, Request, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

try:
    from .. import agent_service, app_config, email_service, runtime_state
    from ..agent_service import *  # noqa: F401,F403
    from ..app_config import *  # noqa: F401,F403
    from ..auth import *  # noqa: F401,F403
    from ..billing import *  # noqa: F401,F403
    from ..billing_service import *  # noqa: F401,F403
    from ..deps import *  # noqa: F401,F403
    from ..email_service import EmailDeliveryError
    from ..file_utils import *  # noqa: F401,F403
    from ..generation_scheduler import *  # noqa: F401,F403
    from ..jimeng_account_pool import *  # noqa: F401,F403
    from ..jimeng_cli import *  # noqa: F401,F403
    from ..legacy_mock_worker import legacy_queue_worker, simulate_mock_video_generation
    from ..notification_service import *  # noqa: F401,F403
    from ..schemas import *  # noqa: F401,F403
    from ..security_utils import *  # noqa: F401,F403
    from ..settings_service import *  # noqa: F401,F403
    from ..state_store import (  # noqa: F401
        IdempotencyConflictError,
        InsufficientBalanceError,
        RecordNotFoundError,
        StateStore,
    )
    from ..runtime_state import (  # noqa: F401
        _data_lock,
        active_workers,
        agent_run_idempotency,
        agent_runs,
        agent_submission_lock,
        cookie_pool,
        shots_db,
        uploaded_references,
    )
except ImportError:  # pragma: no cover - flat layout fallback
    import agent_service, app_config, email_service, runtime_state
    from agent_service import *  # noqa: F401,F403
    from app_config import *  # noqa: F401,F403
    from auth import *  # noqa: F401,F403
    from billing import *  # noqa: F401,F403
    from billing_service import *  # noqa: F401,F403
    from deps import *  # noqa: F401,F403
    from email_service import EmailDeliveryError
    from file_utils import *  # noqa: F401,F403
    from generation_scheduler import *  # noqa: F401,F403
    from jimeng_account_pool import *  # noqa: F401,F403
    from jimeng_cli import *  # noqa: F401,F403
    from legacy_mock_worker import legacy_queue_worker, simulate_mock_video_generation
    from notification_service import *  # noqa: F401,F403
    from schemas import *  # noqa: F401,F403
    from security_utils import *  # noqa: F401,F403
    from settings_service import *  # noqa: F401,F403
    from state_store import (  # noqa: F401
        IdempotencyConflictError,
        InsufficientBalanceError,
        RecordNotFoundError,
        StateStore,
    )
    from runtime_state import (  # noqa: F401
        _data_lock,
        active_workers,
        agent_run_idempotency,
        agent_runs,
        agent_submission_lock,
        cookie_pool,
        shots_db,
        uploaded_references,
    )

logger = logging.getLogger("dreamina_backend")

router = APIRouter()


@router.get("/health")
def health_check():
    return {"status": "alive", "service": "dreamina-backend"}


def probe_writable_directory(path: Path) -> bool:
    marker = path / f".readiness-{secrets.token_hex(6)}"
    try:
        path.mkdir(parents=True, exist_ok=True)
        with marker.open("xb") as file:
            file.write(b"ready")
            file.flush()
            os.fsync(file.fileno())
        return True
    except OSError:
        logger.exception("Readiness write probe failed for %s", path)
        return False
    finally:
        try:
            marker.unlink(missing_ok=True)
        except OSError:
            logger.warning("Could not remove readiness probe %s", marker)


@router.get("/health/ready")
def readiness_check():
    scheduler_status = agent_service.generation_scheduler.snapshot()
    database_ready = False
    try:
        get_state_store().database_info()
        database_ready = True
    except Exception:
        logger.exception("Readiness database probe failed")

    settings = load_agent_settings()
    cli_status = cli_public_status()
    pool_status = jimeng_account_pool.snapshot(scheduler_status)
    checks = {
        "database": database_ready,
        "dataDirectory": probe_writable_directory(app_config.DATA_DIR),
        "outputDirectory": probe_writable_directory(app_config.OUTPUTS_DIR),
        "generationScheduler": bool(scheduler_status["started"]),
        "generationCli": settings.jimengMode != "cli" or bool(cli_status["available"]),
    }
    generation_credentials_ready = (
        settings.jimengMode != "cli"
        or (
            bool(cli_status["officialCliAvailable"])
            and bool(cli_status["officialCredentialsConfigured"])
        )
        or bool(cli_status["tokenPoolConfigured"])
        or int(pool_status["summary"]["available"]) > 0
    )
    infrastructure_ready = all(checks.values())
    generation_ready = checks["generationCli"] and generation_credentials_ready
    ready = infrastructure_ready and (
        generation_ready or ALLOW_DEGRADED_GENERATION_READINESS
    )
    if ready and not generation_ready:
        readiness_status = "degraded"
    else:
        readiness_status = "ready" if ready else "not_ready"
    payload = {
        "status": readiness_status,
        "checks": checks,
        "capabilities": {
            "generationCredentials": generation_credentials_ready,
            "jimengAvailableAccounts": pool_status["summary"]["available"],
        },
    }
    return payload if ready else JSONResponse(status_code=503, content=payload)


@router.get("/outputs/{file_path:path}", response_class=FileResponse)
def download_output(file_path: str, expires: int, signature: str, download: bool = False):
    try:
        relative_path = normalize_output_relative_path(file_path)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Output file not found") from exc
    if not verify_download_signature(relative_path, expires, signature, AUTH_SECRET):
        raise HTTPException(status_code=403, detail="Output link is invalid or expired")

    output_root = app_config.OUTPUTS_DIR.resolve()
    target = (output_root / relative_path).resolve()
    try:
        target.relative_to(output_root)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Output file not found") from exc
    if not target.is_file():
        raise HTTPException(status_code=404, detail="Output file not found")
    return FileResponse(
        target,
        filename=target.name if download else None,
        content_disposition_type="attachment",
        headers={"Cache-Control": f"private, max-age={min(OUTPUT_URL_TTL_SECONDS, 3600)}"},
    )

# --- Cookie Pool CRUD ---

@router.get("/cookies", response_model=List[PublicCookie])
def get_all_cookies(_: UserRecord = Depends(require_admin)):
    return [cookie_to_public(cookie) for cookie in cookie_pool.values()]

@router.post("/cookies", response_model=PublicCookie)
def add_cookie(cookie: Cookie, _: UserRecord = Depends(require_admin)):
    if cookie.id in cookie_pool:
        raise HTTPException(status_code=400, detail="Cookie ID already exists")
    cookie_pool[cookie.id] = cookie
    return cookie_to_public(cookie)

@router.put("/cookies/{cookie_id}", response_model=PublicCookie)
def update_cookie(cookie_id: str, updates: Cookie, _: UserRecord = Depends(require_admin)):
    if cookie_id not in cookie_pool:
        raise HTTPException(status_code=404, detail="Cookie not found")
    cookie_pool[cookie_id] = updates
    return cookie_to_public(updates)

@router.delete("/cookies/{cookie_id}")
def delete_cookie(cookie_id: str, _: UserRecord = Depends(require_admin)):
    if cookie_id not in cookie_pool:
        raise HTTPException(status_code=404, detail="Cookie not found")
    del cookie_pool[cookie_id]
    return {"message": f"Cookie {cookie_id} successfully deleted"}

@router.post("/cookies/{cookie_id}/validate")
async def validate_cookie(cookie_id: str, _: UserRecord = Depends(require_admin)):
    if cookie_id not in cookie_pool:
        raise HTTPException(status_code=404, detail="Cookie not found")
    
    # Simulate validation latency
    await asyncio.sleep(1.0)
    c = cookie_pool[cookie_id]
    c.status = "active"
    c.failCount = 0
    return {"status": "success", "message": f"Cookie {c.alias} verified successfully."}

# --- Legacy mock generation diagnostics ---

@router.get("/shots", response_model=List[Shot])
def get_all_shots(_: UserRecord = Depends(require_admin)):
    return list(shots_db.values())

@router.post("/shots", response_model=Shot)
def upsert_shot(shot: Shot, _: UserRecord = Depends(require_admin)):
    shots_db[shot.id] = shot
    return shot

@router.post("/generate/{shot_id}")
async def queue_generation(
    shot_id: str,
    shot_payload: Optional[Shot] = None,
    _: UserRecord = Depends(require_admin),
):
    """Adds a shot to the asynchronous video generation queue."""
    if not ENABLE_LEGACY_MOCK_WORKER:
        raise HTTPException(status_code=410, detail="Legacy mock generation queue is disabled")

    if shot_payload:
        shots_db[shot_id] = shot_payload
    elif shot_id not in shots_db:
        raise HTTPException(status_code=404, detail="Shot not found in database")

    shot = shots_db[shot_id]
    shot.status = "waiting"
    shot.progress = 0
    shot.error = None
    
    await runtime_state.task_queue.put(shot_id)
    return {"status": "queued", "shot_id": shot_id, "queue_position": runtime_state.task_queue.qsize()}


@router.get("/metrics")
def prometheus_metrics(_: UserRecord = Depends(require_admin)):
    try:
        from ..metrics import render_metrics
    except ImportError:  # pragma: no cover - flat layout fallback
        from metrics import render_metrics

    return StreamingResponse(
        iter([render_metrics()]),
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )
