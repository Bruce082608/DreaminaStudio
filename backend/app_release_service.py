"""Self-hosted Android APK release + instant OTA Web bundle storage, validation, and cloud build integration."""
from __future__ import annotations

import hashlib
import logging
import os
import re
import secrets
import sqlite3
import threading
import time
import zipfile
from contextlib import nullcontext
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import httpx
from fastapi import HTTPException, UploadFile

try:
    from . import app_config
    from .app_config import get_state_store
    from .state_store import StateStore
except ImportError:  # pragma: no cover - flat layout fallback
    import app_config
    from app_config import get_state_store
    from state_store import StateStore

logger = logging.getLogger("dreamina_backend")

ANDROID_RELEASE_META_KEY = "android_app_release_state"
DESKTOP_RELEASE_META_KEY = "desktop_app_release_state"
DESKTOP_MACOS_RELEASE_META_KEY = "desktop_macos_app_release_state"
SAFE_APK_FILENAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}\.apk$")
SAFE_DESKTOP_FILENAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}\.exe$")
SAFE_DESKTOP_MACOS_FILENAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}\.(dmg|zip)$", re.IGNORECASE)
SAFE_OTA_FILENAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}\.zip$")
VALID_MACOS_ARCHES = {"universal", "arm64", "x64"}
SHA256_HEX_RE = re.compile(r"^[0-9a-fA-F]{64}$")
GITHUB_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
MAX_RELEASE_NOTES_LENGTH = 4000
MAX_HISTORY_ITEMS = 12
MAX_OTA_HISTORY_ITEMS = 15
KEEP_HOSTED_APK_FILES = 3
KEEP_HOSTED_DESKTOP_FILES = 3
KEEP_OTA_BUNDLE_FILES = 5
OTA_MIN_NATIVE_DEFAULT = 2
DESKTOP_OTA_MIN_NATIVE_DEFAULT = 2
OTA_SKIPPED_VIDEO_RE = re.compile(r"^assets/auth-wallpaper-[A-Za-z0-9_-]+\.mp4$", re.IGNORECASE)


def _releases_dir() -> Path:
    return Path(app_config.APP_RELEASES_DIR).expanduser()


def _ota_dir() -> Path:
    return Path(app_config.APP_OTA_DIR).expanduser()


def _web_dist_dir() -> Path:
    return Path(app_config.WEB_DIST_DIR).expanduser()


def _max_apk_bytes() -> int:
    return int(getattr(app_config, "MAX_APK_UPLOAD_BYTES", 150 * 1024 * 1024))


def _max_ota_bytes() -> int:
    return int(getattr(app_config, "MAX_OTA_BUNDLE_BYTES", 50 * 1024 * 1024))


def _load_state(connection=None) -> Dict[str, Any]:
    stored = get_state_store().get_metadata(ANDROID_RELEASE_META_KEY, connection=connection)
    if not isinstance(stored, dict):
        return {
            "current": None,
            "history": [],
            "otaCurrent": None,
            "otaHistory": [],
            "otaResetEpoch": 0,
        }
    current = stored.get("current") if isinstance(stored.get("current"), dict) else None
    history = stored.get("history") if isinstance(stored.get("history"), list) else []
    ota_current = stored.get("otaCurrent") if isinstance(stored.get("otaCurrent"), dict) else None
    ota_history = stored.get("otaHistory") if isinstance(stored.get("otaHistory"), list) else []
    return {
        "current": current,
        "history": [item for item in history if isinstance(item, dict)][:MAX_HISTORY_ITEMS],
        "otaCurrent": ota_current,
        "otaHistory": [item for item in ota_history if isinstance(item, dict)][:MAX_OTA_HISTORY_ITEMS],
        "otaResetEpoch": int(stored.get("otaResetEpoch") or 0),
    }


@dataclass(frozen=True)
class ReleasePublisher:
    email: str
    authorize: Callable[[StateStore, sqlite3.Connection], None] = field(repr=False)


_publication_lock = threading.Lock()


def _hosted_names(state: dict, *, ota: bool = False) -> list[str]:
    current, history = ("otaCurrent", "otaHistory") if ota else ("current", "history")
    names = []
    for row in [state.get(current), *state.get(history, [])]:
        if not row or (not ota and row.get("sourceType") != "hosted"):
            continue
        name = row.get("fileName")
        if name and name not in names:
            names.append(name)
    return names


def _retire_packages(key: str, before: dict, after: dict, *, ota: bool) -> None:
    """Only retire files previously published by this platform, never loose files."""
    if ota:
        limit, pattern = KEEP_OTA_BUNDLE_FILES, SAFE_OTA_FILENAME_RE
    elif key == ANDROID_RELEASE_META_KEY:
        limit, pattern = KEEP_HOSTED_APK_FILES, SAFE_APK_FILENAME_RE
    else:
        limit = KEEP_HOSTED_DESKTOP_FILES
        pattern = SAFE_DESKTOP_FILENAME_RE if key == DESKTOP_RELEASE_META_KEY else SAFE_DESKTOP_MACOS_FILENAME_RE
    root = _ota_dir() if ota else _releases_dir()
    keep = set(_hosted_names(after, ota=ota)[:limit])
    for name in _hosted_names(before, ota=ota):
        if name not in keep and pattern.fullmatch(name):
            try:
                (root / name).unlink(missing_ok=True)
            except OSError:
                logger.warning("Could not retire old release %s", name, exc_info=True)


def _commit_release(
    publisher: ReleasePublisher, key: str, before: dict, after: dict, *,
    staged: Optional[Path] = None, ota: bool = False,
) -> None:
    """Validate the actor and the release edited before the long upload.

    Compression and streaming happen outside the write transaction. The
    download routes only serve committed files. A crash between rename and
    commit can therefore leave a private orphan, never an advertised update.
    """
    store = get_state_store()
    with _publication_lock:
        created = None
        try:
            with store.transaction() as connection:
                publisher.authorize(store, connection)
                latest = (
                    _load_state(connection) if key == ANDROID_RELEASE_META_KEY
                    else _load_platform_desktop_state(key, connection)
                )
                if latest != before:
                    raise HTTPException(status_code=409, detail="发布记录已更新，请刷新后重试。")
                store.set_metadata(key, after, connection=connection)
                if staged is not None:
                    record = after["otaCurrent" if ota else "current"]
                    target = staged.with_name(record["fileName"])
                    existing = target.exists()
                    if target.is_symlink() or (existing and target.name not in _hosted_names(before, ota=ota)):
                        raise HTTPException(status_code=409, detail="发现同名的未登记文件，请核对后重试。")
                    os.replace(staged, target)
                    if not existing:
                        created = target
        except BaseException:
            if created is not None:
                created.unlink(missing_ok=True)
            raise
        finally:
            if staged is not None:
                staged.unlink(missing_ok=True)
        if after.get("otaCurrent" if ota else "current"):
            _retire_packages(key, before, after, ota=ota)


def _sanitize_version_token(version_name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", version_name.strip()).strip(".-")
    return cleaned[:32] or "release"


def _validate_release_fields(
    *,
    version_code: int,
    version_name: str,
    min_supported_version_code: int,
    force_update: bool,
    release_notes: str,
) -> Dict[str, Any]:
    try:
        code = int(version_code)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="版本号（versionCode）必须是正整数。") from exc
    if code < 1 or code > 2_147_483_647:
        raise HTTPException(status_code=400, detail="版本号（versionCode）必须在 1 到 2147483647 之间。")

    name = str(version_name or "").strip()
    if not name or len(name) > 40:
        raise HTTPException(status_code=400, detail="版本名称（versionName）不能为空且不超过 40 个字符。")

    try:
        min_code = int(min_supported_version_code or 0)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="最低兼容版本号必须是整数。") from exc
    if min_code < 0 or min_code > code:
        raise HTTPException(status_code=400, detail="最低兼容版本号不能小于 0 或大于当前版本号。")

    notes = str(release_notes or "").replace("\r\n", "\n").strip()
    if len(notes) > MAX_RELEASE_NOTES_LENGTH:
        raise HTTPException(status_code=400, detail=f"更新日志不能超过 {MAX_RELEASE_NOTES_LENGTH} 个字符。")

    return {
        "versionCode": code,
        "versionName": name,
        "minSupportedVersionCode": min_code,
        "forceUpdate": bool(force_update),
        "releaseNotes": notes,
    }


def _validate_external_url(raw_url: str) -> str:
    url = str(raw_url or "").strip()
    if not url or len(url) > 1000 or any(ch.isspace() for ch in url):
        raise HTTPException(status_code=400, detail="外部下载链接格式不正确。")
    parsed = urlparse(url)
    scheme = (parsed.scheme or "").lower()
    if scheme not in {"https", "http"} or not parsed.netloc:
        raise HTTPException(status_code=400, detail="外部下载链接必须是以 https:// 或 http:// 开头的完整地址。")
    if scheme == "http" and app_config.IS_PRODUCTION:
        host = (parsed.hostname or "").lower()
        if host not in {"127.0.0.1", "localhost", "10.0.2.2"}:
            raise HTTPException(status_code=400, detail="生产环境外部下载链接必须使用 https://。")
    return url


def _validate_optional_sha256(raw_sha256: Optional[str]) -> str:
    cleaned = str(raw_sha256 or "").strip().lower()
    if not cleaned:
        return ""
    if not SHA256_HEX_RE.match(cleaned):
        raise HTTPException(status_code=400, detail="SHA-256 校验值必须是 64 位十六进制字符。")
    return cleaned


def _validate_apk_archive(path: Path) -> None:
    try:
        with zipfile.ZipFile(path, "r") as archive:
            names = set(archive.namelist())
            if "AndroidManifest.xml" not in names:
                raise HTTPException(status_code=400, detail="上传文件缺少 AndroidManifest.xml，不是有效的 Android APK。")
    except HTTPException:
        raise
    except (zipfile.BadZipFile, OSError) as exc:
        raise HTTPException(status_code=400, detail="上传文件不是有效的 Android APK 安装包。") from exc


def resolve_apk_file_path(filename: str) -> Path:
    cleaned = str(filename or "").strip()
    if not SAFE_APK_FILENAME_RE.fullmatch(cleaned) or cleaned not in _hosted_names(_load_state()):
        raise HTTPException(status_code=404, detail="安装包不存在。")
    root = _releases_dir().resolve()
    target = (root / cleaned).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="安装包不存在。") from exc
    if target != root / cleaned or not target.is_file():
        raise HTTPException(status_code=404, detail="安装包不存在。")
    return target


def resolve_ota_file_path(filename: str) -> Path:
    cleaned = str(filename or "").strip()
    if not SAFE_OTA_FILENAME_RE.fullmatch(cleaned) or cleaned not in _hosted_names(_load_state(), ota=True):
        raise HTTPException(status_code=404, detail="热更新包不存在。")
    root = _ota_dir().resolve()
    target = (root / cleaned).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="热更新包不存在。") from exc
    if target != root / cleaned or not target.is_file():
        raise HTTPException(status_code=404, detail="热更新包不存在。")
    return target


def _hosted_file_available(record: Optional[Dict[str, Any]]) -> bool:
    if not isinstance(record, dict):
        return False
    if record.get("sourceType") != "hosted":
        return bool(record.get("downloadUrl"))
    file_name = str(record.get("fileName") or "").strip()
    if not file_name or not SAFE_APK_FILENAME_RE.match(file_name):
        return False
    root = _releases_dir().resolve()
    candidate = (root / file_name).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return False
    return candidate.is_file()


def _ota_file_available(record: Optional[Dict[str, Any]]) -> bool:
    if not isinstance(record, dict):
        return False
    file_name = str(record.get("fileName") or "").strip()
    if not file_name or not SAFE_OTA_FILENAME_RE.match(file_name):
        return False
    root = _ota_dir().resolve()
    candidate = (root / file_name).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return False
    return candidate.is_file()


def _collect_web_dist_files(dist_root: Path, exclude_large_video: bool = True) -> Tuple[List[Tuple[str, Path]], int, int, float, str]:
    root = dist_root.resolve()
    index_file = root / "index.html"
    if not root.is_dir() or not index_file.is_file() or not index_file.resolve().is_relative_to(root):
        return [], 0, 0, 0.0, ""

    files: List[Tuple[str, Path]] = []
    total_bytes = 0
    excluded_bytes = 0
    latest_mtime = 0.0

    for path in sorted(root.rglob("*")):
        if not path.is_file() or not path.resolve().is_relative_to(root):
            continue
        rel = path.relative_to(root).as_posix()
        parts = rel.split("/")
        if any(part.startswith(".") for part in parts):
            continue
        if rel.endswith(".map"):
            continue
        if parts[0].lower() == "downloads":
            continue
        stat = path.stat()
        if exclude_large_video and OTA_SKIPPED_VIDEO_RE.match(rel):
            excluded_bytes += stat.st_size
            continue
        files.append((rel, path))
        total_bytes += stat.st_size
        if stat.st_mtime > latest_mtime:
            latest_mtime = stat.st_mtime

    return files, total_bytes, excluded_bytes, latest_mtime, _stream_web_dist(root, files)


def _stream_web_dist(root: Path, files: List[Tuple[str, Path]], archive: Optional[zipfile.ZipFile] = None) -> str:
    """Hash the exact bytes that enter the archive, even during a deploy."""
    hasher = hashlib.sha256()
    for rel, path in files:
        if not path.resolve().is_relative_to(root):
            raise HTTPException(status_code=409, detail="前端构建目录已变化，请重新打包。")
        hasher.update(rel.encode("utf-8"))
        hasher.update(b"\0")
        try:
            with path.open("rb") as fh, (archive.open(rel, "w") if archive else nullcontext()) as output:
                while chunk := fh.read(256 * 1024):
                    hasher.update(chunk)
                    if output is not None:
                        output.write(chunk)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=409, detail="前端构建目录已变化，请重新打包。") from exc
        hasher.update(b"\n")
    return hasher.hexdigest()


def inspect_web_dist(ota_current: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    dist_dir = _web_dist_dir()
    files, total_bytes, excluded_bytes, latest_mtime, content_hash = _collect_web_dist_files(dist_dir)
    available = len(files) > 0
    current_hash = str((ota_current or {}).get("contentHash") or "")
    has_unpublished = bool(available and (not ota_current or not _ota_file_available(ota_current) or content_hash != current_hash))
    return {
        "available": available,
        "path": str(dist_dir),
        "fileCount": len(files),
        "totalBytes": total_bytes,
        "excludedVideoBytes": excluded_bytes,
        "modifiedAt": latest_mtime,
        "contentHash": content_hash[:16] if content_hash else "",
        "hasUnpublishedChanges": has_unpublished,
    }


def _get_github_cloud_build_config(workflow: str) -> Dict[str, Any]:
    repo = str(getattr(app_config, "GITHUB_RELEASE_REPO", "") or "").strip()
    token = str(getattr(app_config, "GITHUB_RELEASE_TOKEN", "") or "").strip()
    clean_workflow = str(workflow or "").strip()
    upload_token = str(getattr(app_config, "APP_RELEASE_UPLOAD_TOKEN", "") or "").strip()
    repo_valid = bool(GITHUB_REPO_RE.match(repo))
    return {
        "configured": bool(repo_valid and token and clean_workflow),
        "repo": repo if repo_valid else "",
        "workflow": clean_workflow,
        "hasUploadToken": len(upload_token) >= 16,
    }


def get_github_cloud_build_config() -> Dict[str, Any]:
    workflow = str(getattr(app_config, "GITHUB_RELEASE_WORKFLOW", "android-release.yml") or "android-release.yml").strip()
    return _get_github_cloud_build_config(workflow)


def get_github_desktop_cloud_build_config() -> Dict[str, Any]:
    workflow = str(getattr(app_config, "GITHUB_DESKTOP_WORKFLOW", "desktop-release.yml") or "desktop-release.yml").strip()
    return _get_github_cloud_build_config(workflow)


def get_github_desktop_macos_cloud_build_config() -> Dict[str, Any]:
    workflow = str(
        getattr(app_config, "GITHUB_DESKTOP_MACOS_WORKFLOW", "desktop-macos-release.yml") or "desktop-macos-release.yml"
    ).strip()
    return _get_github_cloud_build_config(workflow)


def get_public_android_update(
    current_version_code: Optional[int] = None,
    current_web_version: Optional[int] = None,
) -> Dict[str, Any]:
    state = _load_state()
    current = state.get("current")
    apk_available = _hosted_file_available(current)
    latest = None
    has_update = False
    must_update = False

    if apk_available:
        latest = {
            "versionCode": int(current["versionCode"]),
            "versionName": str(current["versionName"]),
            "minSupportedVersionCode": int(current.get("minSupportedVersionCode") or 0),
            "forceUpdate": bool(current.get("forceUpdate")),
            "releaseNotes": str(current.get("releaseNotes") or ""),
            "downloadUrl": str(current["downloadUrl"]),
            "fileName": str(current.get("fileName") or f"DreaminaStudio-v{current['versionName']}.apk"),
            "fileSize": int(current.get("fileSize") or 0),
            "sha256": str(current.get("sha256") or ""),
            "sourceType": str(current.get("sourceType") or "hosted"),
            "publishedAt": float(current.get("publishedAt") or 0),
        }
        if current_version_code is not None and current_version_code > 0:
            has_update = latest["versionCode"] > current_version_code
            if has_update:
                must_update = bool(
                    latest["forceUpdate"]
                    or (latest["minSupportedVersionCode"] > 0 and current_version_code < latest["minSupportedVersionCode"])
                )

    ota_current = state.get("otaCurrent")
    ota_available = _ota_file_available(ota_current)
    ota_latest = None
    ota_has_update = False
    ota_must_reload = False

    if ota_available:
        min_native = int(ota_current.get("minNativeVersionCode") or OTA_MIN_NATIVE_DEFAULT)
        bundle_ver = int(ota_current["bundleVersion"])
        ota_latest = {
            "bundleVersion": bundle_ver,
            "label": str(ota_current.get("label") or f"热更 #{bundle_ver}"),
            "minNativeVersionCode": min_native,
            "forceReload": bool(ota_current.get("forceReload")),
            "releaseNotes": str(ota_current.get("releaseNotes") or ""),
            "downloadUrl": str(ota_current["downloadUrl"]),
            "fileName": str(ota_current["fileName"]),
            "fileSize": int(ota_current.get("fileSize") or 0),
            "fileCount": int(ota_current.get("fileCount") or 0),
            "sha256": str(ota_current.get("sha256") or ""),
            "publishedAt": float(ota_current.get("publishedAt") or 0),
        }
        client_native = int(current_version_code or 0)
        client_web = max(0, int(current_web_version or 0))
        if not must_update and client_native >= min_native and bundle_ver > client_web:
            ota_has_update = True
            ota_must_reload = bool(ota_latest["forceReload"])

    return {
        "available": apk_available,
        "latest": latest,
        "hasUpdate": has_update,
        "mustUpdate": must_update,
        "ota": {
            "available": ota_available,
            "hasUpdate": ota_has_update,
            "mustReload": ota_must_reload,
            "latest": ota_latest,
        },
    }


def get_admin_android_release_state() -> Dict[str, Any]:
    state = _load_state()
    current = state.get("current")
    if current and not _hosted_file_available(current):
        current = {**current, "fileMissing": True}
    ota_current = state.get("otaCurrent")
    if ota_current and not _ota_file_available(ota_current):
        ota_current = {**ota_current, "fileMissing": True}
    ota_history = []
    for item in state.get("otaHistory") or []:
        ota_history.append({**item, "canRollback": _ota_file_available(item)})
    return {
        "current": current,
        "history": state.get("history") or [],
        "maxUploadBytes": _max_apk_bytes(),
        "otaCurrent": ota_current,
        "otaHistory": ota_history,
        "webDist": inspect_web_dist(state.get("otaCurrent")),
        "cloudBuild": get_github_cloud_build_config(),
    }


async def publish_android_release(
    *,
    version_code: int,
    version_name: str,
    min_supported_version_code: int = 0,
    force_update: bool = False,
    release_notes: str = "",
    external_url: Optional[str] = None,
    sha256: Optional[str] = None,
    file_size: Optional[int] = None,
    apk_file: Optional[UploadFile] = None,
    publisher: ReleasePublisher,
) -> Dict[str, Any]:
    base = _validate_release_fields(
        version_code=version_code,
        version_name=version_name,
        min_supported_version_code=min_supported_version_code,
        force_update=force_update,
        release_notes=release_notes,
    )
    state = _load_state()
    existing = state.get("current")
    now = time.time()

    has_upload = apk_file is not None and bool(getattr(apk_file, "filename", None))
    cleaned_external = str(external_url or "").strip()

    temp_path = None
    if has_upload:
        releases_dir = _releases_dir()
        releases_dir.mkdir(parents=True, exist_ok=True)
        temp_path = releases_dir / f".upload-{secrets.token_hex(8)}.tmp"
        max_bytes = _max_apk_bytes()
        hasher = hashlib.sha256()
        total_bytes = 0
        try:
            with temp_path.open("wb") as out_file:
                while True:
                    chunk = await apk_file.read(1024 * 1024)
                    if not chunk:
                        break
                    total_bytes += len(chunk)
                    if total_bytes > max_bytes:
                        raise HTTPException(
                            status_code=413,
                            detail=f"APK 安装包超过 {max_bytes // (1024 * 1024)} MB 上限。",
                        )
                    hasher.update(chunk)
                    out_file.write(chunk)
            if total_bytes == 0:
                raise HTTPException(status_code=400, detail="上传的 APK 文件为空。")
            _validate_apk_archive(temp_path)
            digest = hasher.hexdigest()
            safe_ver = _sanitize_version_token(base["versionName"])
            final_name = f"dreamina-studio-v{safe_ver}-b{base['versionCode']}-{digest[:8]}.apk"
        except BaseException:
            temp_path.unlink(missing_ok=True)
            raise

        record = {
            **base,
            "sourceType": "hosted",
            "fileName": final_name,
            "downloadUrl": f"/api/app/android/download/{final_name}",
            "fileSize": total_bytes,
            "sha256": digest,
            "publishedAt": now,
            "publishedBy": publisher.email,
        }
    elif cleaned_external:
        validated_url = _validate_external_url(cleaned_external)
        validated_sha = _validate_optional_sha256(sha256)
        parsed_size = 0
        if file_size is not None and str(file_size).strip() != "":
            try:
                parsed_size = max(0, int(file_size))
            except (TypeError, ValueError) as exc:
                raise HTTPException(status_code=400, detail="安装包大小必须是整数（字节）。") from exc
        url_name = Path(urlparse(validated_url).path).name
        fallback_name = url_name if url_name.lower().endswith(".apk") else f"dreamina-studio-v{_sanitize_version_token(base['versionName'])}.apk"
        record = {
            **base,
            "sourceType": "external",
            "fileName": fallback_name,
            "downloadUrl": validated_url,
            "fileSize": parsed_size,
            "sha256": validated_sha,
            "publishedAt": now,
            "publishedBy": publisher.email,
        }
    elif existing and _hosted_file_available(existing):
        record = {
            **existing,
            **base,
            "publishedAt": now,
            "publishedBy": publisher.email or str(existing.get("publishedBy") or ""),
        }
    else:
        raise HTTPException(status_code=400, detail="请上传 APK 安装包，或填写外部下载链接。")

    history = [
        item for item in (state.get("history") or [])
        if not (
            int(item.get("versionCode") or 0) == record["versionCode"]
            and str(item.get("fileName") or "") == record["fileName"]
        )
    ]
    history.insert(0, record)
    _commit_release(
        publisher, ANDROID_RELEASE_META_KEY, state,
        {**state, "current": record, "history": history[:MAX_HISTORY_ITEMS]}, staged=temp_path,
    )
    return get_admin_android_release_state()


def withdraw_android_release(*, publisher: ReleasePublisher) -> Dict[str, Any]:
    state = _load_state()
    _commit_release(publisher, ANDROID_RELEASE_META_KEY, state, {**state, "current": None})
    return get_admin_android_release_state()


def _next_ota_version(state: Dict[str, Any]) -> int:
    highest = 0
    current = state.get("otaCurrent")
    if isinstance(current, dict):
        highest = max(highest, int(current.get("bundleVersion") or 0))
    for item in state.get("otaHistory") or []:
        if isinstance(item, dict):
            highest = max(highest, int(item.get("bundleVersion") or 0))
    return highest + 1


def publish_ota_from_web_dist(
    *,
    release_notes: str = "",
    force_reload: bool = False,
    min_native_version_code: int = OTA_MIN_NATIVE_DEFAULT,
    label: str = "",
    publisher: ReleasePublisher,
) -> Dict[str, Any]:
    notes = str(release_notes or "").replace("\r\n", "\n").strip()
    if len(notes) > MAX_RELEASE_NOTES_LENGTH:
        raise HTTPException(status_code=400, detail=f"更新说明不能超过 {MAX_RELEASE_NOTES_LENGTH} 个字符。")

    try:
        min_native = int(min_native_version_code)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="最低原生版本号必须是正整数。") from exc
    if min_native < 1:
        min_native = OTA_MIN_NATIVE_DEFAULT

    dist_dir = _web_dist_dir()
    files, _raw_bytes, _excluded_bytes, _mtime, content_hash = _collect_web_dist_files(dist_dir)
    if not files:
        raise HTTPException(
            status_code=400,
            detail=f"未在服务器网站目录（{dist_dir}）找到可打包的前端构建产物（缺少 index.html）。请先部署前端静态资源。",
        )

    state = _load_state()
    next_version = _next_ota_version(state)
    clean_label = str(label or "").strip()[:48] or f"热更 #{next_version}"

    ota_dir = _ota_dir()
    ota_dir.mkdir(parents=True, exist_ok=True)
    temp_path = ota_dir / f".ota-{secrets.token_hex(8)}.tmp"
    max_bytes = _max_ota_bytes()

    try:
        with zipfile.ZipFile(temp_path, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            if _stream_web_dist(dist_dir.resolve(), files, archive) != content_hash:
                raise HTTPException(status_code=409, detail="打包期间前端内容已变化，请在构建完成后重试。")
        zip_size = temp_path.stat().st_size
        if zip_size == 0:
            raise HTTPException(status_code=500, detail="生成的热更新包为空。")
        if zip_size > max_bytes:
            raise HTTPException(
                status_code=413,
                detail=f"热更新包体积（{zip_size // (1024 * 1024)} MB）超过 {max_bytes // (1024 * 1024)} MB 上限。",
            )
        hasher = hashlib.sha256()
        with temp_path.open("rb") as fh:
            while True:
                chunk = fh.read(1024 * 1024)
                if not chunk:
                    break
                hasher.update(chunk)
        digest = hasher.hexdigest()
        final_name = f"dreamina-ota-v{next_version}-{digest[:8]}.zip"
    except BaseException:
        temp_path.unlink(missing_ok=True)
        raise

    record = {
        "bundleVersion": next_version,
        "label": clean_label,
        "minNativeVersionCode": min_native,
        "forceReload": bool(force_reload),
        "releaseNotes": notes,
        "fileName": final_name,
        "downloadUrl": f"/api/app/android/ota/{final_name}",
        "fileSize": zip_size,
        "fileCount": len(files),
        "sha256": digest,
        "contentHash": content_hash,
        "publishedAt": time.time(),
        "publishedBy": publisher.email,
    }
    ota_history = [record, *(state.get("otaHistory") or [])][:MAX_OTA_HISTORY_ITEMS]
    _commit_release(
        publisher, ANDROID_RELEASE_META_KEY, state, {**state, "otaCurrent": record, "otaHistory": ota_history},
        staged=temp_path, ota=True,
    )
    return get_admin_android_release_state()


def rollback_ota_release(*, target_bundle_version: int, publisher: ReleasePublisher) -> Dict[str, Any]:
    state = _load_state()
    target = None
    for item in state.get("otaHistory") or []:
        if int(item.get("bundleVersion") or 0) == int(target_bundle_version):
            target = item
            break
    if not target or not _ota_file_available(target):
        raise HTTPException(status_code=404, detail="指定的历史热更新包不存在或已被清理，无法回滚。")

    src_path = resolve_ota_file_path(str(target["fileName"]))
    next_version = _next_ota_version(state)
    digest = str(target.get("sha256") or "")
    final_name = f"dreamina-ota-v{next_version}-{(digest[:8] or secrets.token_hex(4))}.zip"
    temp_path = _ota_dir() / f".ota-{secrets.token_hex(8)}.tmp"
    try:
        hasher = hashlib.sha256()
        with src_path.open("rb") as src, temp_path.open("xb") as dst:
            while chunk := src.read(1024 * 1024):
                hasher.update(chunk)
                dst.write(chunk)
        if hasher.hexdigest() != digest:
            raise HTTPException(status_code=409, detail="历史热更新包校验失败，未执行回滚。")
    except BaseException:
        temp_path.unlink(missing_ok=True)
        raise

    record = {
        **target,
        "bundleVersion": next_version,
        "label": f"回滚至 #{target['bundleVersion']} ({target.get('label') or ''})".strip()[:48],
        "fileName": final_name,
        "downloadUrl": f"/api/app/android/ota/{final_name}",
        "forceReload": True,
        "releaseNotes": f"已回滚到历史热更新 #{target['bundleVersion']}",
        "publishedAt": time.time(),
        "publishedBy": publisher.email,
    }
    ota_history = [record, *(state.get("otaHistory") or [])][:MAX_OTA_HISTORY_ITEMS]
    _commit_release(
        publisher, ANDROID_RELEASE_META_KEY, state, {**state, "otaCurrent": record, "otaHistory": ota_history},
        staged=temp_path, ota=True,
    )
    return get_admin_android_release_state()


def withdraw_ota_release(*, publisher: ReleasePublisher) -> Dict[str, Any]:
    state = _load_state()
    _commit_release(
        publisher, ANDROID_RELEASE_META_KEY, state,
        {**state, "otaCurrent": None, "otaResetEpoch": int(state.get("otaResetEpoch") or 0) + 1},
        ota=True,
    )
    return get_admin_android_release_state()


async def _trigger_github_workflow_build(
    *,
    cfg: Dict[str, Any],
    current_record: Optional[Dict[str, Any]],
    version_name: str,
    version_code: Optional[int] = None,
    min_supported_version_code: int = 0,
    force_update: bool = False,
    release_notes: str = "",
    ref: str = "main",
    publisher: ReleasePublisher,
) -> Dict[str, Any]:
    if not cfg["configured"]:
        raise HTTPException(
            status_code=400,
            detail="尚未在后端 .env 配置 DREAMINA_GITHUB_TOKEN，无法触发 GitHub 云端构建。",
        )

    cleaned_name = str(version_name or "").strip()
    if not cleaned_name or len(cleaned_name) > 40:
        raise HTTPException(status_code=400, detail="请填写有效的版本名称（例如 1.2.0）。")

    inferred_code = int((current_record or {}).get("versionCode") or 1) + 1
    code = int(version_code) if version_code and int(version_code) > 0 else inferred_code
    min_code = max(0, int(min_supported_version_code or 0))
    if min_code > code:
        raise HTTPException(status_code=400, detail="最低兼容版本号不能大于本次构建版本号。")

    url = f"https://api.github.com/repos/{cfg['repo']}/actions/workflows/{cfg['workflow']}/dispatches"
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {app_config.GITHUB_RELEASE_TOKEN}",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    payload = {
        "ref": str(ref or "main").strip() or "main",
        "inputs": {
            "version_code": str(code),
            "version_name": cleaned_name,
            "min_supported_version_code": str(min_code),
            "force_update": "true" if force_update else "false",
            "release_notes": str(release_notes or "").strip()[:1000],
            "publish_to_server": "true",
        },
    }
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            store = get_state_store()
            with store.connection() as connection:
                publisher.authorize(store, connection)
            resp = await client.post(url, headers=headers, json=payload)
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"连接 GitHub Actions 失败：{exc}") from exc

    if resp.status_code not in {200, 201, 204}:
        detail = resp.text[:240] if resp.text else f"HTTP {resp.status_code}"
        raise HTTPException(status_code=502, detail=f"触发 GitHub Actions 失败（HTTP {resp.status_code}）：{detail}")

    return {
        "dispatched": True,
        "repo": cfg["repo"],
        "workflow": cfg["workflow"],
        "versionCode": code,
        "versionName": cleaned_name,
        "actionsUrl": f"https://github.com/{cfg['repo']}/actions/workflows/{cfg['workflow']}",
    }


async def _list_github_workflow_builds(*, cfg: Dict[str, Any], limit: int = 6) -> Dict[str, Any]:
    if not cfg["configured"]:
        return {"configured": False, "runs": [], "actionsUrl": ""}

    url = f"https://api.github.com/repos/{cfg['repo']}/actions/workflows/{cfg['workflow']}/runs"
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {app_config.GITHUB_RELEASE_TOKEN}",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(url, headers=headers, params={"per_page": max(1, min(10, int(limit)))})
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"查询 GitHub 构建状态失败：{exc}") from exc

    if resp.status_code != 200:
        raise HTTPException(status_code=502, detail=f"查询 GitHub 构建状态失败（HTTP {resp.status_code}）")

    data = resp.json()
    runs = []
    for item in (data.get("workflow_runs") or [])[:limit]:
        runs.append({
            "id": item.get("id"),
            "runNumber": item.get("run_number"),
            "status": item.get("status") or "",
            "conclusion": item.get("conclusion") or "",
            "displayTitle": item.get("display_title") or item.get("name") or "",
            "htmlUrl": item.get("html_url") or "",
            "createdAt": item.get("created_at") or "",
            "updatedAt": item.get("updated_at") or "",
            "headSha": str(item.get("head_sha") or "")[:7],
        })
    return {
        "configured": True,
        "runs": runs,
        "actionsUrl": f"https://github.com/{cfg['repo']}/actions/workflows/{cfg['workflow']}",
    }


async def trigger_github_android_build(
    *,
    version_name: str,
    version_code: Optional[int] = None,
    min_supported_version_code: int = 0,
    force_update: bool = False,
    release_notes: str = "",
    ref: str = "main",
    publisher: ReleasePublisher,
) -> Dict[str, Any]:
    state = _load_state()
    return await _trigger_github_workflow_build(
        cfg=get_github_cloud_build_config(),
        current_record=state.get("current"),
        version_name=version_name,
        version_code=version_code,
        min_supported_version_code=min_supported_version_code,
        force_update=force_update,
        release_notes=release_notes,
        ref=ref,
        publisher=publisher,
    )


async def list_github_android_builds(limit: int = 6) -> Dict[str, Any]:
    return await _list_github_workflow_builds(cfg=get_github_cloud_build_config(), limit=limit)


async def trigger_github_desktop_build(
    *,
    version_name: str,
    version_code: Optional[int] = None,
    min_supported_version_code: int = 0,
    force_update: bool = False,
    release_notes: str = "",
    ref: str = "main",
    publisher: ReleasePublisher,
) -> Dict[str, Any]:
    state = _load_desktop_state()
    return await _trigger_github_workflow_build(
        cfg=get_github_desktop_cloud_build_config(),
        current_record=state.get("current"),
        version_name=version_name,
        version_code=version_code,
        min_supported_version_code=min_supported_version_code,
        force_update=force_update,
        release_notes=release_notes,
        ref=ref,
        publisher=publisher,
    )


async def list_github_desktop_builds(limit: int = 6) -> Dict[str, Any]:
    return await _list_github_workflow_builds(cfg=get_github_desktop_cloud_build_config(), limit=limit)


async def trigger_github_desktop_macos_build(
    *,
    version_name: str,
    version_code: Optional[int] = None,
    min_supported_version_code: int = 0,
    force_update: bool = False,
    release_notes: str = "",
    ref: str = "main",
    publisher: ReleasePublisher,
) -> Dict[str, Any]:
    state = _load_desktop_macos_state()
    return await _trigger_github_workflow_build(
        cfg=get_github_desktop_macos_cloud_build_config(),
        current_record=state.get("current"),
        version_name=version_name,
        version_code=version_code,
        min_supported_version_code=min_supported_version_code,
        force_update=force_update,
        release_notes=release_notes,
        ref=ref,
        publisher=publisher,
    )


async def list_github_desktop_macos_builds(limit: int = 6) -> Dict[str, Any]:
    return await _list_github_workflow_builds(cfg=get_github_desktop_macos_cloud_build_config(), limit=limit)


def _max_desktop_bytes() -> int:
    return int(getattr(app_config, "MAX_DESKTOP_UPLOAD_BYTES", 250 * 1024 * 1024))


def normalize_desktop_platform(raw: Optional[str]) -> str:
    cleaned = str(raw or "").strip().lower()
    if cleaned in {"", "win", "windows"}:
        return "windows"
    if cleaned in {"mac", "macos", "darwin", "osx"}:
        return "macos"
    raise HTTPException(status_code=400, detail="不支持的桌面平台类型，请使用 windows 或 macos。")


def normalize_macos_arch(raw: Optional[str]) -> str:
    cleaned = str(raw or "").strip().lower()
    if cleaned in {"", "universal"}:
        return "universal"
    if cleaned in {"arm64", "apple-silicon", "m1", "aarch64"}:
        return "arm64"
    if cleaned in {"x64", "x86_64", "intel"}:
        return "x64"
    raise HTTPException(status_code=400, detail="不支持的 macOS 架构类型，请使用 universal、arm64 或 x64。")


def _load_platform_desktop_state(meta_key: str, connection=None) -> Dict[str, Any]:
    stored = get_state_store().get_metadata(meta_key, connection=connection)
    if not isinstance(stored, dict):
        return {"current": None, "history": []}
    current = stored.get("current") if isinstance(stored.get("current"), dict) else None
    history = stored.get("history") if isinstance(stored.get("history"), list) else []
    return {
        "current": current,
        "history": [item for item in history if isinstance(item, dict)][:MAX_HISTORY_ITEMS],
    }


def _load_desktop_state() -> Dict[str, Any]:
    return _load_platform_desktop_state(DESKTOP_RELEASE_META_KEY)


def _load_desktop_macos_state() -> Dict[str, Any]:
    return _load_platform_desktop_state(DESKTOP_MACOS_RELEASE_META_KEY)


def _validate_exe_binary(path: Path) -> None:
    try:
        with path.open("rb") as fh:
            header = fh.read(2)
        if header != b"MZ":
            raise HTTPException(status_code=400, detail="上传文件缺少有效的 Windows 可执行文件头（MZ），不是合法的 .exe 程序。")
    except HTTPException:
        raise
    except OSError as exc:
        raise HTTPException(status_code=400, detail="无法读取上传的 Windows 桌面安装包。") from exc


def _validate_macos_package(path: Path, ext: str) -> None:
    cleaned_ext = ext.lower()
    if cleaned_ext == ".zip":
        try:
            with zipfile.ZipFile(path, "r") as archive:
                names = archive.namelist()
            if not any(".app/" in name.replace("\\", "/") for name in names):
                raise HTTPException(status_code=400, detail="上传的 .zip 压缩包中未包含有效的 .app 应用包。")
        except HTTPException:
            raise
        except (zipfile.BadZipFile, OSError) as exc:
            raise HTTPException(status_code=400, detail="上传文件不是有效的 macOS .zip 安装包。") from exc
        return

    if cleaned_ext == ".dmg":
        try:
            size = path.stat().st_size
            if size < 512:
                raise HTTPException(status_code=400, detail="上传的 .dmg 文件过小，不是有效的 macOS 磁盘映像。")
            with path.open("rb") as fh:
                head = fh.read(64)
                fh.seek(size - 512)
                trailer_magic = fh.read(4)
                hfs_magic = b""
                if size >= 1028:
                    fh.seek(1024)
                    hfs_magic = fh.read(2)
            is_valid_dmg = (
                trailer_magic == b"koly"
                or head.startswith((b"xar!", b"BZh", b"\x78\x01", b"\x78\x9c", b"\x78\xda"))
                or (len(head) >= 36 and head[32:36] == b"NXSB")
                or hfs_magic in {b"H+", b"HX"}
            )
            if not is_valid_dmg:
                raise HTTPException(status_code=400, detail="上传文件缺少有效的 macOS DMG 映像特征，请上传标准 .dmg 文件。")
        except HTTPException:
            raise
        except OSError as exc:
            raise HTTPException(status_code=400, detail="无法读取上传的 macOS 桌面安装包。") from exc
        return

    raise HTTPException(status_code=400, detail="仅支持上传 .dmg 或 .zip 格式的 macOS 安装包。")


def _hosted_release_file_available(record: Optional[Dict[str, Any]], filename_re: re.Pattern[str]) -> bool:
    if not isinstance(record, dict):
        return False
    if record.get("sourceType") != "hosted":
        return bool(record.get("downloadUrl"))
    file_name = str(record.get("fileName") or "").strip()
    if not file_name or not filename_re.match(file_name):
        return False
    root = _releases_dir().resolve()
    candidate = (root / file_name).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return False
    return candidate.is_file()


def _hosted_desktop_file_available(record: Optional[Dict[str, Any]]) -> bool:
    return _hosted_release_file_available(record, SAFE_DESKTOP_FILENAME_RE)


def _hosted_desktop_macos_file_available(record: Optional[Dict[str, Any]]) -> bool:
    return _hosted_release_file_available(record, SAFE_DESKTOP_MACOS_FILENAME_RE)


def _resolve_release_file(filename: str, *patterns: re.Pattern[str], detail: str = "桌面客户端安装包不存在。") -> Path:
    cleaned = str(filename or "").strip()
    if not any(pat.fullmatch(cleaned) for pat in patterns):
        raise HTTPException(status_code=404, detail=detail)
    state = _load_desktop_state() if SAFE_DESKTOP_FILENAME_RE.fullmatch(cleaned) else _load_desktop_macos_state()
    if cleaned not in _hosted_names(state):
        raise HTTPException(status_code=404, detail=detail)
    root = _releases_dir().resolve()
    target = (root / cleaned).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=detail) from exc
    if target != root / cleaned or not target.is_file():
        raise HTTPException(status_code=404, detail=detail)
    return target


def resolve_desktop_file_path(filename: str) -> Path:
    return _resolve_release_file(filename, SAFE_DESKTOP_FILENAME_RE, SAFE_DESKTOP_MACOS_FILENAME_RE)


def resolve_desktop_macos_file_path(filename: str) -> Path:
    return _resolve_release_file(filename, SAFE_DESKTOP_MACOS_FILENAME_RE)


def _resolve_ota_section(
    *,
    ota_current: Optional[Dict[str, Any]],
    current_version_code: Optional[int],
    current_web_version: Optional[int],
    must_update: bool,
    min_native_default: int,
    enforce_min_native_floor: bool = False,
) -> Dict[str, Any]:
    ota_available = _ota_file_available(ota_current)
    ota_latest = None
    ota_has_update = False
    ota_must_reload = False

    if ota_available and isinstance(ota_current, dict):
        raw_min_native = int(ota_current.get("minNativeVersionCode") or min_native_default)
        min_native = max(min_native_default, raw_min_native) if enforce_min_native_floor else raw_min_native
        bundle_ver = int(ota_current["bundleVersion"])
        ota_latest = {
            "bundleVersion": bundle_ver,
            "label": str(ota_current.get("label") or f"热更 #{bundle_ver}"),
            "minNativeVersionCode": min_native,
            "forceReload": bool(ota_current.get("forceReload")),
            "releaseNotes": str(ota_current.get("releaseNotes") or ""),
            "downloadUrl": str(ota_current["downloadUrl"]),
            "fileName": str(ota_current["fileName"]),
            "fileSize": int(ota_current.get("fileSize") or 0),
            "fileCount": int(ota_current.get("fileCount") or 0),
            "sha256": str(ota_current.get("sha256") or ""),
            "publishedAt": float(ota_current.get("publishedAt") or 0),
        }
        client_native = int(current_version_code or 0)
        client_web = max(0, int(current_web_version or 0))
        if not must_update and client_native >= min_native and bundle_ver > client_web:
            ota_has_update = True
            ota_must_reload = bool(ota_latest["forceReload"])

    return {
        "available": ota_available,
        "hasUpdate": ota_has_update,
        "mustReload": ota_must_reload,
        "latest": ota_latest,
    }


def _build_public_desktop_update(
    *,
    state: Dict[str, Any],
    filename_re: re.Pattern[str],
    platform: str,
    default_arch: str,
    default_ext: str,
    current_version_code: Optional[int] = None,
    current_web_version: Optional[int] = None,
) -> Dict[str, Any]:
    current = state.get("current")
    pkg_available = _hosted_release_file_available(current, filename_re)
    latest = None
    has_update = False
    must_update = False

    if pkg_available and isinstance(current, dict):
        arch = str(current.get("arch") or default_arch)
        fallback_prefix = "win" if platform == "windows" else "macos"
        latest = {
            "versionCode": int(current["versionCode"]),
            "versionName": str(current["versionName"]),
            "minSupportedVersionCode": int(current.get("minSupportedVersionCode") or 0),
            "forceUpdate": bool(current.get("forceUpdate")),
            "releaseNotes": str(current.get("releaseNotes") or ""),
            "downloadUrl": str(current["downloadUrl"]),
            "fileName": str(
                current.get("fileName") or f"DreaminaStudio-v{current['versionName']}-{fallback_prefix}-{arch}{default_ext}"
            ),
            "fileSize": int(current.get("fileSize") or 0),
            "sha256": str(current.get("sha256") or ""),
            "sourceType": str(current.get("sourceType") or "hosted"),
            "platform": platform,
            "arch": arch,
            "publishedAt": float(current.get("publishedAt") or 0),
        }
        if current_version_code is not None and current_version_code > 0:
            has_update = latest["versionCode"] > current_version_code
            if has_update:
                must_update = bool(
                    latest["forceUpdate"]
                    or (latest["minSupportedVersionCode"] > 0 and current_version_code < latest["minSupportedVersionCode"])
                )

    shared_ota_state = _load_state()
    ota = _resolve_ota_section(
        ota_current=shared_ota_state.get("otaCurrent"),
        current_version_code=current_version_code,
        current_web_version=current_web_version,
        must_update=must_update,
        min_native_default=DESKTOP_OTA_MIN_NATIVE_DEFAULT,
        enforce_min_native_floor=True,
    )

    return {
        "available": pkg_available,
        "latest": latest,
        "hasUpdate": has_update,
        "mustUpdate": must_update,
        "ota": ota,
    }


def get_public_desktop_macos_update(
    current_version_code: Optional[int] = None,
    current_web_version: Optional[int] = None,
) -> Dict[str, Any]:
    return _build_public_desktop_update(
        state=_load_desktop_macos_state(),
        filename_re=SAFE_DESKTOP_MACOS_FILENAME_RE,
        platform="macos",
        default_arch="universal",
        default_ext=".dmg",
        current_version_code=current_version_code,
        current_web_version=current_web_version,
    )


def get_public_desktop_update(
    current_version_code: Optional[int] = None,
    current_web_version: Optional[int] = None,
    platform: str = "windows",
) -> Dict[str, Any]:
    normalized_platform = normalize_desktop_platform(platform)
    if normalized_platform == "macos":
        return get_public_desktop_macos_update(
            current_version_code=current_version_code,
            current_web_version=current_web_version,
        )
    return _build_public_desktop_update(
        state=_load_desktop_state(),
        filename_re=SAFE_DESKTOP_FILENAME_RE,
        platform="windows",
        default_arch="x64",
        default_ext=".exe",
        current_version_code=current_version_code,
        current_web_version=current_web_version,
    )


def get_admin_desktop_release_state() -> Dict[str, Any]:
    state = _load_desktop_state()
    current = state.get("current")
    if current and not _hosted_desktop_file_available(current):
        current = {**current, "fileMissing": True}
    return {
        "current": current,
        "history": state.get("history") or [],
        "maxUploadBytes": _max_desktop_bytes(),
        "cloudBuild": get_github_desktop_cloud_build_config(),
    }


def get_admin_desktop_macos_release_state() -> Dict[str, Any]:
    state = _load_desktop_macos_state()
    current = state.get("current")
    if current and not _hosted_desktop_macos_file_available(current):
        current = {**current, "fileMissing": True}
    return {
        "current": current,
        "history": state.get("history") or [],
        "maxUploadBytes": _max_desktop_bytes(),
        "cloudBuild": get_github_desktop_macos_cloud_build_config(),
    }


async def publish_desktop_release(
    *,
    version_code: int,
    version_name: str,
    min_supported_version_code: int = 0,
    force_update: bool = False,
    release_notes: str = "",
    external_url: Optional[str] = None,
    sha256: Optional[str] = None,
    file_size: Optional[int] = None,
    exe_file: Optional[UploadFile] = None,
    publisher: ReleasePublisher,
) -> Dict[str, Any]:
    base = _validate_release_fields(
        version_code=version_code,
        version_name=version_name,
        min_supported_version_code=min_supported_version_code,
        force_update=force_update,
        release_notes=release_notes,
    )
    state = _load_desktop_state()
    existing = state.get("current")
    now = time.time()

    has_upload = exe_file is not None and bool(getattr(exe_file, "filename", None))
    cleaned_external = str(external_url or "").strip()

    temp_path = None
    if has_upload:
        releases_dir = _releases_dir()
        releases_dir.mkdir(parents=True, exist_ok=True)
        temp_path = releases_dir / f".upload-exe-{secrets.token_hex(8)}.tmp"
        max_bytes = _max_desktop_bytes()
        hasher = hashlib.sha256()
        total_bytes = 0
        try:
            with temp_path.open("wb") as out_file:
                while True:
                    chunk = await exe_file.read(1024 * 1024)
                    if not chunk:
                        break
                    total_bytes += len(chunk)
                    if total_bytes > max_bytes:
                        raise HTTPException(
                            status_code=413,
                            detail=f"Windows 桌面安装包超过 {max_bytes // (1024 * 1024)} MB 上限。",
                        )
                    hasher.update(chunk)
                    out_file.write(chunk)
            if total_bytes == 0:
                raise HTTPException(status_code=400, detail="上传的 EXE 文件为空。")
            _validate_exe_binary(temp_path)
            digest = hasher.hexdigest()
            safe_ver = _sanitize_version_token(base["versionName"])
            final_name = f"DreaminaStudio-v{safe_ver}-b{base['versionCode']}-win-x64-{digest[:8]}.exe"
        except BaseException:
            temp_path.unlink(missing_ok=True)
            raise

        record = {
            **base,
            "sourceType": "hosted",
            "platform": "windows",
            "arch": "x64",
            "fileName": final_name,
            "downloadUrl": f"/api/app/desktop/download/{final_name}",
            "fileSize": total_bytes,
            "sha256": digest,
            "publishedAt": now,
            "publishedBy": publisher.email,
        }
    elif cleaned_external:
        validated_url = _validate_external_url(cleaned_external)
        validated_sha = _validate_optional_sha256(sha256)
        parsed_size = 0
        if file_size is not None and str(file_size).strip() != "":
            try:
                parsed_size = max(0, int(file_size))
            except (TypeError, ValueError) as exc:
                raise HTTPException(status_code=400, detail="安装包大小必须是整数（字节）。") from exc
        url_name = Path(urlparse(validated_url).path).name
        fallback_name = url_name if url_name.lower().endswith(".exe") else f"DreaminaStudio-v{_sanitize_version_token(base['versionName'])}-win-x64.exe"
        record = {
            **base,
            "sourceType": "external",
            "platform": "windows",
            "arch": "x64",
            "fileName": fallback_name,
            "downloadUrl": validated_url,
            "fileSize": parsed_size,
            "sha256": validated_sha,
            "publishedAt": now,
            "publishedBy": publisher.email,
        }
    elif existing and _hosted_desktop_file_available(existing):
        record = {
            **existing,
            **base,
            "publishedAt": now,
            "publishedBy": publisher.email or str(existing.get("publishedBy") or ""),
        }
    else:
        raise HTTPException(status_code=400, detail="请上传 Windows .exe 程序，或填写外部下载链接。")

    history = [
        item for item in (state.get("history") or [])
        if not (
            int(item.get("versionCode") or 0) == record["versionCode"]
            and str(item.get("fileName") or "") == record["fileName"]
        )
    ]
    history.insert(0, record)
    _commit_release(
        publisher, DESKTOP_RELEASE_META_KEY, state,
        {**state, "current": record, "history": history[:MAX_HISTORY_ITEMS]}, staged=temp_path,
    )
    return get_admin_desktop_release_state()


async def publish_desktop_macos_release(
    *,
    version_code: int,
    version_name: str,
    min_supported_version_code: int = 0,
    force_update: bool = False,
    release_notes: str = "",
    arch: str = "universal",
    external_url: Optional[str] = None,
    sha256: Optional[str] = None,
    file_size: Optional[int] = None,
    package_file: Optional[UploadFile] = None,
    publisher: ReleasePublisher,
) -> Dict[str, Any]:
    base = _validate_release_fields(
        version_code=version_code,
        version_name=version_name,
        min_supported_version_code=min_supported_version_code,
        force_update=force_update,
        release_notes=release_notes,
    )
    normalized_arch = normalize_macos_arch(arch)
    state = _load_desktop_macos_state()
    existing = state.get("current")
    now = time.time()

    has_upload = package_file is not None and bool(getattr(package_file, "filename", None))
    cleaned_external = str(external_url or "").strip()

    temp_path = None
    if has_upload:
        raw_name = Path(str(getattr(package_file, "filename", "") or "")).name
        ext = Path(raw_name).suffix.lower()
        if ext not in {".dmg", ".zip"}:
            raise HTTPException(status_code=400, detail="macOS 桌面安装包仅支持 .dmg 或 .zip 格式。")
        releases_dir = _releases_dir()
        releases_dir.mkdir(parents=True, exist_ok=True)
        temp_path = releases_dir / f".upload-mac-{secrets.token_hex(8)}.tmp"
        max_bytes = _max_desktop_bytes()
        hasher = hashlib.sha256()
        total_bytes = 0
        try:
            with temp_path.open("wb") as out_file:
                while True:
                    chunk = await package_file.read(1024 * 1024)
                    if not chunk:
                        break
                    total_bytes += len(chunk)
                    if total_bytes > max_bytes:
                        raise HTTPException(
                            status_code=413,
                            detail=f"macOS 桌面安装包超过 {max_bytes // (1024 * 1024)} MB 上限。",
                        )
                    hasher.update(chunk)
                    out_file.write(chunk)
            if total_bytes == 0:
                raise HTTPException(status_code=400, detail="上传的 macOS 安装包文件为空。")
            _validate_macos_package(temp_path, ext)
            digest = hasher.hexdigest()
            safe_ver = _sanitize_version_token(base["versionName"])
            final_name = f"DreaminaStudio-v{safe_ver}-b{base['versionCode']}-macos-{normalized_arch}-{digest[:8]}{ext}"
        except BaseException:
            temp_path.unlink(missing_ok=True)
            raise

        record = {
            **base,
            "sourceType": "hosted",
            "platform": "macos",
            "arch": normalized_arch,
            "fileName": final_name,
            "downloadUrl": f"/api/app/desktop/download/{final_name}",
            "fileSize": total_bytes,
            "sha256": digest,
            "publishedAt": now,
            "publishedBy": publisher.email,
        }
    elif cleaned_external:
        validated_url = _validate_external_url(cleaned_external)
        validated_sha = _validate_optional_sha256(sha256)
        parsed_size = 0
        if file_size is not None and str(file_size).strip() != "":
            try:
                parsed_size = max(0, int(file_size))
            except (TypeError, ValueError) as exc:
                raise HTTPException(status_code=400, detail="安装包大小必须是整数（字节）。") from exc
        url_name = Path(urlparse(validated_url).path).name
        fallback_name = (
            url_name
            if url_name.lower().endswith((".dmg", ".zip"))
            else f"DreaminaStudio-v{_sanitize_version_token(base['versionName'])}-macos-{normalized_arch}.dmg"
        )
        record = {
            **base,
            "sourceType": "external",
            "platform": "macos",
            "arch": normalized_arch,
            "fileName": fallback_name,
            "downloadUrl": validated_url,
            "fileSize": parsed_size,
            "sha256": validated_sha,
            "publishedAt": now,
            "publishedBy": publisher.email,
        }
    elif existing and _hosted_desktop_macos_file_available(existing):
        record = {
            **existing,
            **base,
            "arch": normalized_arch,
            "publishedAt": now,
            "publishedBy": publisher.email or str(existing.get("publishedBy") or ""),
        }
    else:
        raise HTTPException(status_code=400, detail="请上传 macOS .dmg / .zip 安装包，或填写外部下载链接。")

    history = [
        item for item in (state.get("history") or [])
        if not (
            int(item.get("versionCode") or 0) == record["versionCode"]
            and str(item.get("fileName") or "") == record["fileName"]
        )
    ]
    history.insert(0, record)
    _commit_release(
        publisher, DESKTOP_MACOS_RELEASE_META_KEY, state,
        {**state, "current": record, "history": history[:MAX_HISTORY_ITEMS]}, staged=temp_path,
    )
    return get_admin_desktop_macos_release_state()


def withdraw_desktop_release(*, publisher: ReleasePublisher) -> Dict[str, Any]:
    state = _load_desktop_state()
    _commit_release(publisher, DESKTOP_RELEASE_META_KEY, state, {**state, "current": None})
    return get_admin_desktop_release_state()


def withdraw_desktop_macos_release(*, publisher: ReleasePublisher) -> Dict[str, Any]:
    state = _load_desktop_macos_state()
    _commit_release(publisher, DESKTOP_MACOS_RELEASE_META_KEY, state, {**state, "current": None})
    return get_admin_desktop_macos_release_state()
