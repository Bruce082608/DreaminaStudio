"""Public & admin routes for Android APK releases, instant OTA Web bundles, and GitHub cloud builds."""
from __future__ import annotations

import secrets
import time
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

try:
    from .. import app_config, app_release_service
    from ..deps import get_current_user, require_admin, revalidate_admin
    from ..schemas import UserRecord
except ImportError:  # pragma: no cover - flat layout fallback
    import app_config
    import app_release_service
    from deps import get_current_user, require_admin, revalidate_admin
    from schemas import UserRecord

router = APIRouter()


class OtaPublishLiveRequest(BaseModel):
    releaseNotes: str = ""
    forceReload: bool = False
    minNativeVersionCode: int = Field(default=2, ge=1, le=2_147_483_647)
    label: str = ""


class OtaRollbackRequest(BaseModel):
    bundleVersion: int = Field(..., ge=1, le=2_147_483_647)


class CloudBuildTriggerRequest(BaseModel):
    versionName: str
    versionCode: Optional[int] = Field(default=None, ge=1, le=2_147_483_647)
    minSupportedVersionCode: int = Field(default=0, ge=0, le=2_147_483_647)
    forceUpdate: bool = False
    releaseNotes: str = ""
    ref: str = "main"


def _admin_publisher(
    request: Request, user: UserRecord = Depends(require_admin),
) -> app_release_service.ReleasePublisher:
    expires = request.state.session_expires_at

    def authorize(store, connection):
        if time.time() >= expires:
            raise HTTPException(status_code=401, detail="登录已失效，请重新登录")
        require_admin(current_user=revalidate_admin(store, user, connection))

    return app_release_service.ReleasePublisher(user.email, authorize)


def require_admin_or_release_token(
    request: Request,
    authorization: Optional[str] = Header(default=None),
    x_release_token: Optional[str] = Header(default=None, alias="X-Release-Token"),
) -> app_release_service.ReleasePublisher:
    if x_release_token:
        supplied = x_release_token.strip().encode()

        def authorize(_store, _connection):
            configured = str(getattr(app_config, "APP_RELEASE_UPLOAD_TOKEN", "") or "").strip()
            if len(configured) < 16 or not secrets.compare_digest(supplied, configured.encode()):
                raise HTTPException(status_code=401, detail="发布上传令牌无效。")

        authorize(None, None)
        return app_release_service.ReleasePublisher("ci-release-bot", authorize)

    current_user = get_current_user(authorization=authorization, request=request)
    return _admin_publisher(request, require_admin(current_user=current_user))


@router.get("/app/android/latest")
def get_android_latest_release(
    currentVersionCode: Optional[int] = Query(default=None, ge=0, le=2_147_483_647),
    currentWebVersion: Optional[int] = Query(default=0, ge=0, le=2_147_483_647),
):
    return app_release_service.get_public_android_update(
        current_version_code=currentVersionCode,
        current_web_version=currentWebVersion,
    )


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


@router.get("/app/android/ota/{filename}", response_class=FileResponse)
def download_android_ota_bundle(filename: str):
    target = app_release_service.resolve_ota_file_path(filename)
    return FileResponse(
        target,
        media_type="application/zip",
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
    publisher: app_release_service.ReleasePublisher = Depends(require_admin_or_release_token),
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
        publisher=publisher,
    )


@router.delete("/admin/app-releases/android")
def withdraw_admin_android_release(
    publisher: app_release_service.ReleasePublisher = Depends(_admin_publisher),
):
    return app_release_service.withdraw_android_release(publisher=publisher)


@router.post("/admin/app-releases/android/ota/publish-live")
def publish_admin_android_ota_live(
    payload: OtaPublishLiveRequest,
    publisher: app_release_service.ReleasePublisher = Depends(require_admin_or_release_token),
):
    return app_release_service.publish_ota_from_web_dist(
        release_notes=payload.releaseNotes,
        force_reload=payload.forceReload,
        min_native_version_code=payload.minNativeVersionCode,
        label=payload.label,
        publisher=publisher,
    )


@router.post("/admin/app-releases/android/ota/rollback")
def rollback_admin_android_ota(
    payload: OtaRollbackRequest,
    publisher: app_release_service.ReleasePublisher = Depends(_admin_publisher),
):
    return app_release_service.rollback_ota_release(
        target_bundle_version=payload.bundleVersion,
        publisher=publisher,
    )


@router.delete("/admin/app-releases/android/ota")
def withdraw_admin_android_ota(
    publisher: app_release_service.ReleasePublisher = Depends(_admin_publisher),
):
    return app_release_service.withdraw_ota_release(publisher=publisher)


@router.post("/admin/app-releases/android/cloud-build")
async def trigger_admin_android_cloud_build(
    payload: CloudBuildTriggerRequest,
    publisher: app_release_service.ReleasePublisher = Depends(_admin_publisher),
):
    return await app_release_service.trigger_github_android_build(
        version_name=payload.versionName,
        version_code=payload.versionCode,
        min_supported_version_code=payload.minSupportedVersionCode,
        force_update=payload.forceUpdate,
        release_notes=payload.releaseNotes,
        ref=payload.ref,
        publisher=publisher,
    )


@router.get("/admin/app-releases/android/cloud-build/runs")
async def get_admin_android_cloud_build_runs(
    limit: int = Query(default=6, ge=1, le=10),
    _: UserRecord = Depends(require_admin),
):
    return await app_release_service.list_github_android_builds(limit=limit)


def _desktop_media_type(path_name: str) -> str:
    lowered = path_name.lower()
    if lowered.endswith(".dmg"):
        return "application/x-apple-diskimage"
    if lowered.endswith(".zip"):
        return "application/zip"
    return "application/vnd.microsoft.portable-executable"


@router.get("/app/desktop/latest")
def get_desktop_latest_release(
    currentVersionCode: Optional[int] = Query(default=None, ge=0, le=2_147_483_647),
    currentWebVersion: Optional[int] = Query(default=0, ge=0, le=2_147_483_647),
    platform: str = Query(default="windows"),
):
    return app_release_service.get_public_desktop_update(
        current_version_code=currentVersionCode,
        current_web_version=currentWebVersion,
        platform=platform,
    )


@router.get("/app/desktop/macos/latest")
def get_desktop_macos_latest_release(
    currentVersionCode: Optional[int] = Query(default=None, ge=0, le=2_147_483_647),
    currentWebVersion: Optional[int] = Query(default=0, ge=0, le=2_147_483_647),
):
    return app_release_service.get_public_desktop_macos_update(
        current_version_code=currentVersionCode,
        current_web_version=currentWebVersion,
    )


@router.get("/app/desktop/download/{filename}", response_class=FileResponse)
def download_desktop_exe(filename: str):
    target = app_release_service.resolve_desktop_file_path(filename)
    return FileResponse(
        target,
        media_type=_desktop_media_type(target.name),
        filename=target.name,
        content_disposition_type="attachment",
        headers={
            "Cache-Control": "public, max-age=3600",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/app/desktop/macos/download/{filename}", response_class=FileResponse)
def download_desktop_macos_package(filename: str):
    target = app_release_service.resolve_desktop_macos_file_path(filename)
    return FileResponse(
        target,
        media_type=_desktop_media_type(target.name),
        filename=target.name,
        content_disposition_type="attachment",
        headers={
            "Cache-Control": "public, max-age=3600",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/app/desktop/ota/{filename}", response_class=FileResponse)
def download_desktop_ota_bundle(filename: str):
    target = app_release_service.resolve_ota_file_path(filename)
    return FileResponse(
        target,
        media_type="application/zip",
        filename=target.name,
        content_disposition_type="attachment",
        headers={
            "Cache-Control": "public, max-age=3600",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/admin/app-releases/desktop")
def get_admin_desktop_release(_: UserRecord = Depends(require_admin)):
    return app_release_service.get_admin_desktop_release_state()


@router.post("/admin/app-releases/desktop/cloud-build")
async def trigger_admin_desktop_cloud_build(
    payload: CloudBuildTriggerRequest,
    publisher: app_release_service.ReleasePublisher = Depends(_admin_publisher),
):
    return await app_release_service.trigger_github_desktop_build(
        version_name=payload.versionName,
        version_code=payload.versionCode,
        min_supported_version_code=payload.minSupportedVersionCode,
        force_update=payload.forceUpdate,
        release_notes=payload.releaseNotes,
        ref=payload.ref,
        publisher=publisher,
    )


@router.get("/admin/app-releases/desktop/cloud-build/runs")
async def get_admin_desktop_cloud_build_runs(
    limit: int = Query(default=6, ge=1, le=10),
    _: UserRecord = Depends(require_admin),
):
    return await app_release_service.list_github_desktop_builds(limit=limit)


@router.post("/admin/app-releases/desktop")
async def publish_admin_desktop_release(
    versionCode: int = Form(...),
    versionName: str = Form(...),
    minSupportedVersionCode: int = Form(0),
    forceUpdate: bool = Form(False),
    releaseNotes: str = Form(""),
    externalUrl: Optional[str] = Form(None),
    sha256: Optional[str] = Form(None),
    fileSize: Optional[int] = Form(None),
    exe: Optional[UploadFile] = File(None),
    publisher: app_release_service.ReleasePublisher = Depends(require_admin_or_release_token),
):
    return await app_release_service.publish_desktop_release(
        version_code=versionCode,
        version_name=versionName,
        min_supported_version_code=minSupportedVersionCode,
        force_update=forceUpdate,
        release_notes=releaseNotes,
        external_url=externalUrl,
        sha256=sha256,
        file_size=fileSize,
        exe_file=exe,
        publisher=publisher,
    )


@router.delete("/admin/app-releases/desktop")
def withdraw_admin_desktop_release(
    publisher: app_release_service.ReleasePublisher = Depends(_admin_publisher),
):
    return app_release_service.withdraw_desktop_release(publisher=publisher)


@router.get("/admin/app-releases/desktop/macos")
def get_admin_desktop_macos_release(_: UserRecord = Depends(require_admin)):
    return app_release_service.get_admin_desktop_macos_release_state()


@router.post("/admin/app-releases/desktop/macos/cloud-build")
async def trigger_admin_desktop_macos_cloud_build(
    payload: CloudBuildTriggerRequest,
    publisher: app_release_service.ReleasePublisher = Depends(_admin_publisher),
):
    return await app_release_service.trigger_github_desktop_macos_build(
        version_name=payload.versionName,
        version_code=payload.versionCode,
        min_supported_version_code=payload.minSupportedVersionCode,
        force_update=payload.forceUpdate,
        release_notes=payload.releaseNotes,
        ref=payload.ref,
        publisher=publisher,
    )


@router.get("/admin/app-releases/desktop/macos/cloud-build/runs")
async def get_admin_desktop_macos_cloud_build_runs(
    limit: int = Query(default=6, ge=1, le=10),
    _: UserRecord = Depends(require_admin),
):
    return await app_release_service.list_github_desktop_macos_builds(limit=limit)


@router.post("/admin/app-releases/desktop/macos")
async def publish_admin_desktop_macos_release(
    versionCode: int = Form(...),
    versionName: str = Form(...),
    minSupportedVersionCode: int = Form(0),
    forceUpdate: bool = Form(False),
    releaseNotes: str = Form(""),
    arch: str = Form("universal"),
    externalUrl: Optional[str] = Form(None),
    sha256: Optional[str] = Form(None),
    fileSize: Optional[int] = Form(None),
    dmg: Optional[UploadFile] = File(None),
    package: Optional[UploadFile] = File(None),
    publisher: app_release_service.ReleasePublisher = Depends(require_admin_or_release_token),
):
    return await app_release_service.publish_desktop_macos_release(
        version_code=versionCode,
        version_name=versionName,
        min_supported_version_code=minSupportedVersionCode,
        force_update=forceUpdate,
        release_notes=releaseNotes,
        arch=arch,
        external_url=externalUrl,
        sha256=sha256,
        file_size=fileSize,
        package_file=dmg or package,
        publisher=publisher,
    )


@router.delete("/admin/app-releases/desktop/macos")
def withdraw_admin_desktop_macos_release(
    publisher: app_release_service.ReleasePublisher = Depends(_admin_publisher),
):
    return app_release_service.withdraw_desktop_macos_release(publisher=publisher)
