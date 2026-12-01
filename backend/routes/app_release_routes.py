"""Public & admin routes for Android app update checks, APK downloads, and release publishing."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import FileResponse

try:
    from .. import app_release_service
    from ..deps import require_admin
    from ..schemas import UserRecord
except ImportError:  # pragma: no cover - flat layout fallback
    import app_release_service
    from deps import require_admin
    from schemas import UserRecord

router = APIRouter()


@router.get("/app/android/latest")
def get_android_latest_release(
    currentVersionCode: Optional[int] = Query(default=None, ge=0, le=2_147_483_647),
):
    return app_release_service.get_public_android_update(currentVersionCode)


@router.get("/app/android/download/{filename}", response_class=FileResponse)
def download_android_apk(filename: str):
    target = app_release_service.resolve_apk_file_path(filename)
    return FileResponse(
        target,
        media_type="application/vnd.android.package-archive",
        filename=target.name,
        content_disposition_type="attachment",
        headers={
            "Cache-Control": "public, max-age=3600",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/admin/app-releases/android")
def get_admin_android_release(_: UserRecord = Depends(require_admin)):
    return app_release_service.get_admin_android_release_state()


@router.post("/admin/app-releases/android")
async def publish_admin_android_release(
    versionCode: int = Form(...),
    versionName: str = Form(...),
    minSupportedVersionCode: int = Form(0),
    forceUpdate: bool = Form(False),
    releaseNotes: str = Form(""),
    externalUrl: Optional[str] = Form(None),
    sha256: Optional[str] = Form(None),
    fileSize: Optional[int] = Form(None),
    apk: Optional[UploadFile] = File(None),
    admin_user: UserRecord = Depends(require_admin),
):
    return await app_release_service.publish_android_release(
        version_code=versionCode,
        version_name=versionName,
        min_supported_version_code=minSupportedVersionCode,
        force_update=forceUpdate,
        release_notes=releaseNotes,
        external_url=externalUrl,
        sha256=sha256,
        file_size=fileSize,
        apk_file=apk,
        publisher_email=admin_user.email,
    )


@router.delete("/admin/app-releases/android")
def withdraw_admin_android_release(_: UserRecord = Depends(require_admin)):
    return app_release_service.withdraw_android_release()
