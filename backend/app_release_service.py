"""Self-hosted Android APK release + instant OTA Web bundle storage, validation, and cloud build integration."""
from __future__ import annotations

import hashlib
import logging
import os
import re
import secrets
import shutil
import time
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import httpx
from fastapi import HTTPException, UploadFile

try:
    from . import app_config
    from .app_config import get_state_store
except ImportError:  # pragma: no cover - flat layout fallback
    import app_config
    from app_config import get_state_store

logger = logging.getLogger("dreamina_backend")

ANDROID_RELEASE_META_KEY = "android_app_release_state"
SAFE_APK_FILENAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}\.apk$")
SAFE_OTA_FILENAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}\.zip$")
SHA256_HEX_RE = re.compile(r"^[0-9a-fA-F]{64}$")
GITHUB_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
MAX_RELEASE_NOTES_LENGTH = 4000
MAX_HISTORY_ITEMS = 12
MAX_OTA_HISTORY_ITEMS = 15
KEEP_HOSTED_APK_FILES = 3
KEEP_OTA_BUNDLE_FILES = 5
OTA_MIN_NATIVE_DEFAULT = 2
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


def _load_state() -> Dict[str, Any]:
    stored = get_state_store().get_metadata(ANDROID_RELEASE_META_KEY)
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


def _save_state(state: Dict[str, Any]) -> Dict[str, Any]:
    payload = {
        "current": state.get("current"),
        "history": list(state.get("history") or [])[:MAX_HISTORY_ITEMS],
        "otaCurrent": state.get("otaCurrent"),
        "otaHistory": list(state.get("otaHistory") or [])[:MAX_OTA_HISTORY_ITEMS],
        "otaResetEpoch": int(state.get("otaResetEpoch") or 0),
    }
    get_state_store().set_metadata(ANDROID_RELEASE_META_KEY, payload)
    return payload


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


def _prune_old_apk_files(state: Dict[str, Any]) -> None:
    releases_dir = _releases_dir()
    if not releases_dir.is_dir():
        return
    keep_names: List[str] = []
    current = state.get("current")
    if isinstance(current, dict) and current.get("sourceType") == "hosted" and current.get("fileName"):
        keep_names.append(str(current["fileName"]))
    for entry in state.get("history") or []:
        if len(keep_names) >= KEEP_HOSTED_APK_FILES:
            break
        if isinstance(entry, dict) and entry.get("sourceType") == "hosted" and entry.get("fileName"):
            fname = str(entry["fileName"])
            if fname not in keep_names:
                keep_names.append(fname)
    keep_set = set(keep_names)
    for child in releases_dir.iterdir():
        if child.is_file() and child.suffix.lower() == ".apk" and child.name not in keep_set:
            try:
                child.unlink()
            except OSError:
                logger.warning("Could not prune superseded APK file %s", child)


def _prune_old_ota_files(state: Dict[str, Any]) -> None:
    ota_dir = _ota_dir()
    if not ota_dir.is_dir():
        return
    keep_names: List[str] = []
    current = state.get("otaCurrent")
    if isinstance(current, dict) and current.get("fileName"):
        keep_names.append(str(current["fileName"]))
    for entry in state.get("otaHistory") or []:
        if len(keep_names) >= KEEP_OTA_BUNDLE_FILES:
            break
        if isinstance(entry, dict) and entry.get("fileName"):
            fname = str(entry["fileName"])
            if fname not in keep_names:
                keep_names.append(fname)
    keep_set = set(keep_names)
    for child in ota_dir.iterdir():
        if child.is_file() and child.suffix.lower() == ".zip" and child.name not in keep_set:
            try:
                child.unlink()
            except OSError:
                logger.warning("Could not prune superseded OTA bundle %s", child)


def resolve_apk_file_path(filename: str) -> Path:
    cleaned = str(filename or "").strip()
    if not SAFE_APK_FILENAME_RE.match(cleaned):
        raise HTTPException(status_code=404, detail="安装包不存在。")
    root = _releases_dir().resolve()
    target = (root / cleaned).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="安装包不存在。") from exc
    if not target.is_file():
        raise HTTPException(status_code=404, detail="安装包不存在。")
    return target


def resolve_ota_file_path(filename: str) -> Path:
    cleaned = str(filename or "").strip()
    if not SAFE_OTA_FILENAME_RE.match(cleaned):
        raise HTTPException(status_code=404, detail="热更新包不存在。")
    root = _ota_dir().resolve()
    target = (root / cleaned).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="热更新包不存在。") from exc
    if not target.is_file():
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
    if not root.is_dir() or not index_file.is_file():
        return [], 0, 0, 0.0, ""

    files: List[Tuple[str, Path]] = []
    total_bytes = 0
    excluded_bytes = 0
    latest_mtime = 0.0

    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        parts = rel.split("/")
        if any(part.startswith(".") for part in parts):
            continue
        if rel.endswith(".map"):
            continue
        stat = path.stat()
        if exclude_large_video and OTA_SKIPPED_VIDEO_RE.match(rel):
            excluded_bytes += stat.st_size
            continue
        files.append((rel, path))
        total_bytes += stat.st_size
        if stat.st_mtime > latest_mtime:
            latest_mtime = stat.st_mtime

    hasher = hashlib.sha256()
    for rel, path in files:
        hasher.update(rel.encode("utf-8"))
        hasher.update(b"\0")
        with path.open("rb") as fh:
            while True:
                chunk = fh.read(256 * 1024)
                if not chunk:
                    break
                hasher.update(chunk)
        hasher.update(b"\n")

    return files, total_bytes, excluded_bytes, latest_mtime, hasher.hexdigest()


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


def get_github_cloud_build_config() -> Dict[str, Any]:
    repo = str(getattr(app_config, "GITHUB_RELEASE_REPO", "") or "").strip()
    token = str(getattr(app_config, "GITHUB_RELEASE_TOKEN", "") or "").strip()
    workflow = str(getattr(app_config, "GITHUB_RELEASE_WORKFLOW", "android-release.yml") or "android-release.yml").strip()
    upload_token = str(getattr(app_config, "APP_RELEASE_UPLOAD_TOKEN", "") or "").strip()
    repo_valid = bool(GITHUB_REPO_RE.match(repo))
    return {
        "configured": bool(repo_valid and token),
        "repo": repo if repo_valid else "",
        "workflow": workflow,
        "hasUploadToken": len(upload_token) >= 16,
    }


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
    publisher_email: str = "",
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
            final_path = releases_dir / final_name
            os.replace(temp_path, final_path)
        except Exception:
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
            "publishedBy": publisher_email,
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
            "publishedBy": publisher_email,
        }
    elif existing and _hosted_file_available(existing):
        record = {
            **existing,
            **base,
            "publishedAt": now,
            "publishedBy": publisher_email or str(existing.get("publishedBy") or ""),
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
    saved = _save_state({**state, "current": record, "history": history[:MAX_HISTORY_ITEMS]})
    _prune_old_apk_files(saved)
    return get_admin_android_release_state()


def withdraw_android_release() -> Dict[str, Any]:
    state = _load_state()
    _save_state({**state, "current": None})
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
    publisher_email: str = "",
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
        with zipfile.ZipFile(temp_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for rel, src_path in files:
                archive.write(src_path, arcname=rel)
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
        final_path = ota_dir / final_name
        os.replace(temp_path, final_path)
    except Exception:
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
        "publishedBy": publisher_email,
    }
    ota_history = [record, *(state.get("otaHistory") or [])][:MAX_OTA_HISTORY_ITEMS]
    saved = _save_state({**state, "otaCurrent": record, "otaHistory": ota_history})
    _prune_old_ota_files(saved)
    return get_admin_android_release_state()


def rollback_ota_release(*, target_bundle_version: int, publisher_email: str = "") -> Dict[str, Any]:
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
    final_path = _ota_dir() / final_name
    shutil.copy2(src_path, final_path)

    record = {
        **target,
        "bundleVersion": next_version,
        "label": f"回滚至 #{target['bundleVersion']} ({target.get('label') or ''})".strip()[:48],
        "fileName": final_name,
        "downloadUrl": f"/api/app/android/ota/{final_name}",
        "forceReload": True,
        "releaseNotes": f"已回滚到历史热更新 #{target['bundleVersion']}",
        "publishedAt": time.time(),
        "publishedBy": publisher_email,
    }
    ota_history = [record, *(state.get("otaHistory") or [])][:MAX_OTA_HISTORY_ITEMS]
    saved = _save_state({**state, "otaCurrent": record, "otaHistory": ota_history})
    _prune_old_ota_files(saved)
    return get_admin_android_release_state()


def withdraw_ota_release() -> Dict[str, Any]:
    state = _load_state()
    _save_state({
        **state,
        "otaCurrent": None,
        "otaResetEpoch": int(state.get("otaResetEpoch") or 0) + 1,
    })
    return get_admin_android_release_state()


async def trigger_github_android_build(
    *,
    version_name: str,
    version_code: Optional[int] = None,
    min_supported_version_code: int = 0,
    force_update: bool = False,
    release_notes: str = "",
    ref: str = "main",
) -> Dict[str, Any]:
    cfg = get_github_cloud_build_config()
    if not cfg["configured"]:
        raise HTTPException(
            status_code=400,
            detail="尚未在后端 .env 配置 DREAMINA_GITHUB_TOKEN，无法触发 GitHub 云端构建。",
        )

    cleaned_name = str(version_name or "").strip()
    if not cleaned_name or len(cleaned_name) > 40:
        raise HTTPException(status_code=400, detail="请填写有效的版本名称（例如 1.2.0）。")

    state = _load_state()
    inferred_code = int((state.get("current") or {}).get("versionCode") or 1) + 1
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


async def list_github_android_builds(limit: int = 6) -> Dict[str, Any]:
    cfg = get_github_cloud_build_config()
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
