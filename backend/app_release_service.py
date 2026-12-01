"""Self-hosted Android APK release storage, validation, and version resolution."""
from __future__ import annotations

import hashlib
import logging
import os
import re
import secrets
import time
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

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
SHA256_HEX_RE = re.compile(r"^[0-9a-fA-F]{64}$")
MAX_RELEASE_NOTES_LENGTH = 4000
MAX_HISTORY_ITEMS = 12
KEEP_HOSTED_APK_FILES = 3


def _releases_dir() -> Path:
    return Path(app_config.APP_RELEASES_DIR).expanduser()


def _max_apk_bytes() -> int:
    return int(getattr(app_config, "MAX_APK_UPLOAD_BYTES", 150 * 1024 * 1024))


def _load_state() -> Dict[str, Any]:
    stored = get_state_store().get_metadata(ANDROID_RELEASE_META_KEY)
    if not isinstance(stored, dict):
        return {"current": None, "history": []}
    current = stored.get("current") if isinstance(stored.get("current"), dict) else None
    history = stored.get("history") if isinstance(stored.get("history"), list) else []
    return {
        "current": current,
        "history": [item for item in history if isinstance(item, dict)][:MAX_HISTORY_ITEMS],
    }


def _save_state(state: Dict[str, Any]) -> Dict[str, Any]:
    payload = {
        "current": state.get("current"),
        "history": list(state.get("history") or [])[:MAX_HISTORY_ITEMS],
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


def get_public_android_update(current_version_code: Optional[int] = None) -> Dict[str, Any]:
    state = _load_state()
    current = state.get("current")
    if not _hosted_file_available(current):
        return {
            "available": False,
            "latest": None,
            "hasUpdate": False,
            "mustUpdate": False,
        }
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
    has_update = False
    must_update = False
    if current_version_code is not None and current_version_code > 0:
        has_update = latest["versionCode"] > current_version_code
        if has_update:
            must_update = bool(
                latest["forceUpdate"]
                or (latest["minSupportedVersionCode"] > 0 and current_version_code < latest["minSupportedVersionCode"])
            )
    return {
        "available": True,
        "latest": latest,
        "hasUpdate": has_update,
        "mustUpdate": must_update,
    }


def get_admin_android_release_state() -> Dict[str, Any]:
    state = _load_state()
    current = state.get("current")
    if current and not _hosted_file_available(current):
        current = {**current, "fileMissing": True}
    return {
        "current": current,
        "history": state.get("history") or [],
        "maxUploadBytes": _max_apk_bytes(),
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
        # Allow editing release notes / forceUpdate / version metadata without re-uploading APK.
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
    saved = _save_state({"current": record, "history": history[:MAX_HISTORY_ITEMS]})
    _prune_old_apk_files(saved)
    return {
        "current": saved["current"],
        "history": saved["history"],
        "maxUploadBytes": _max_apk_bytes(),
    }


def withdraw_android_release() -> Dict[str, Any]:
    state = _load_state()
    saved = _save_state({"current": None, "history": state.get("history") or []})
    return {
        "current": saved["current"],
        "history": saved["history"],
        "maxUploadBytes": _max_apk_bytes(),
    }
