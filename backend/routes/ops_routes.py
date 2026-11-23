"""Health checks, output downloads and metrics routes.

Route bodies were moved verbatim from the legacy monolithic main.py, so this
module imports the domain layers with wildcards to keep bare-name references
resolving exactly as before. Patchable singletons and constants are referenced
through their owning modules at call time.
"""
import logging
import os
import secrets
import time
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

try:
    from .. import agent_service, app_config, media_thumbs
    from ..agent_service import jimeng_account_pool
    from ..app_config import (
        ALLOW_DEGRADED_GENERATION_READINESS,
        AUTH_SECRET,
        OUTPUT_URL_TTL_SECONDS,
        get_state_store,
    )
    from ..auth import THUMB_SIGNATURE_PREFIX, normalize_output_relative_path
    from ..deps import require_admin
    from ..jimeng_cli import cli_public_status
    from ..schemas import UserRecord
    from ..security_utils import verify_download_signature
    from ..settings_service import load_agent_settings
except ImportError:  # pragma: no cover - flat layout fallback
    import agent_service, app_config, media_thumbs
    from agent_service import jimeng_account_pool
    from app_config import (
        ALLOW_DEGRADED_GENERATION_READINESS,
        AUTH_SECRET,
        OUTPUT_URL_TTL_SECONDS,
        get_state_store,
    )
    from auth import THUMB_SIGNATURE_PREFIX, normalize_output_relative_path
    from deps import require_admin
    from jimeng_cli import cli_public_status
    from schemas import UserRecord
    from security_utils import verify_download_signature
    from settings_service import load_agent_settings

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
            # Accounts that completed the official dreamina OAuth login and
            # can therefore run official-CLI-only task types (image tasks).
            "officialCliReadyAccounts": pool_status["summary"].get("officialReady", 0),
            "officialCliAvailable": bool(cli_status["officialCliAvailable"]),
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

@router.get("/thumbs/{file_path:path}", response_class=FileResponse)
def download_output_thumbnail(file_path: str, expires: int, signature: str):
    """Small JPEG cover of an output file for history cards (see media_thumbs)."""
    try:
        relative_path = normalize_output_relative_path(file_path)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Output file not found") from exc
    if not verify_download_signature(THUMB_SIGNATURE_PREFIX + relative_path, expires, signature, AUTH_SECRET):
        raise HTTPException(status_code=403, detail="Output link is invalid or expired")

    output_root = app_config.OUTPUTS_DIR.resolve()
    source = (output_root / relative_path).resolve()
    try:
        source.relative_to(output_root)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Output file not found") from exc
    if not source.is_file():
        raise HTTPException(status_code=404, detail="Output file not found")
    thumbnail = media_thumbs.ensure_thumbnail(source, relative_path)
    if thumbnail is None:
        # The card falls back to the original file.
        raise HTTPException(status_code=404, detail="Cover image is not available")
    # The URL stays the same until it expires, so the cover never changes under it.
    max_age = max(0, int(expires) - int(time.time()))
    return FileResponse(
        thumbnail,
        media_type="image/jpeg",
        headers={"Cache-Control": f"private, max-age={max_age}, immutable"},
    )


@router.get("/provider-media/{file_path:path}", response_class=FileResponse)
def download_provider_media(file_path: str, expires: int, signature: str):
    """Short-lived signed access to a private reference file for Ark."""
    try:
        relative_path = normalize_output_relative_path(file_path)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Reference file not found") from exc
    if not verify_download_signature(f"provider-media/{relative_path}", expires, signature, AUTH_SECRET):
        raise HTTPException(status_code=403, detail="Reference link is invalid or expired")
    uploads_root = app_config.UPLOADS_DIR.resolve()
    target = (uploads_root / relative_path).resolve()
    try:
        target.relative_to(uploads_root)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Reference file not found") from exc
    if not target.is_file():
        raise HTTPException(status_code=404, detail="Reference file not found")
    return FileResponse(target, headers={"Cache-Control": "private, max-age=600"})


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
