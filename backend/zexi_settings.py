"""Per-group credentials and read-only Zexi model checks for the admin panel."""
import hashlib
import os
import re
import threading
import time
from typing import Optional

import httpx
from fastapi import HTTPException

try:
    from . import app_config, provider_health
    from .zexi_catalog import ZEXI_MODELS, ZEXI_PROVIDER
except ImportError:  # pragma: no cover
    import app_config
    import provider_health
    from zexi_catalog import ZEXI_MODELS, ZEXI_PROVIDER

GROUPS = {
    "select": "Seedance 特价", "ark": "火山官方", "default": "默认 / 影视",
    "magi": "Magi 视频", "wan": "万相3", "happywan": "HappyWan-5折",
}
_GROUP_MODELS = {group: [model for model, spec in ZEXI_MODELS.items() if spec["group"] == group]
                 for group in GROUPS}
PAUSE_SECONDS = 600
_paused = {}
_lock = threading.RLock()


def _metadata_key(group):
    if group not in GROUPS:
        raise HTTPException(status_code=400, detail="未知的泽西分组")
    return f"zexi-settings-v1:{group}"


def _fingerprint(key):
    return hashlib.sha256(key.encode()).hexdigest()


def _read(group):
    stored = app_config.get_state_store().get_metadata(_metadata_key(group)) or {}
    key = stored.get("apiKey") or ""
    source = "admin"
    if not key:
        key = os.getenv(f"ZEXI_{group.upper()}_API_KEY", "").strip() or os.getenv("ZEXI_API_KEY", "").strip()
        source = "environment" if key else "none"
    checked = bool(key and stored.get("checkedKey") == _fingerprint(key))
    return (key, source, stored.get("allowedModels") if checked else None,
            stored.get("schemaModels") if checked else None)


def save_group(group: str, api_key: Optional[str], *, clear=False):
    name = _metadata_key(group)
    key = (api_key or "").strip()
    if clear and key:
        raise HTTPException(status_code=400, detail="不能同时设置和清除密钥")
    if not clear and not key:
        return
    if key and not re.fullmatch(r"[!-~]{12,1024}", key):
        raise HTTPException(status_code=400, detail="泽西 API Key 格式不正确，请仅填写密钥本身")
    with _lock:
        app_config.get_state_store().set_metadata(name, {"apiKey": key} if key else {})
        _paused.pop(group, None)
    provider_health.unlock(f"{ZEXI_PROVIDER}:{group}")


def zexi_api_key(model: str) -> str:
    # Already submitted tasks still need their key even when new work is paused.
    return _read(ZEXI_MODELS[model]["group"])[0]


def model_configured(model: str) -> bool:
    spec = ZEXI_MODELS[model]
    key, _, allowed, _ = _read(spec["group"])
    if not key:
        return False
    return model in allowed if allowed is not None else spec["status"] != "unavailable"


def pause_zexi_lane(model: str, code: str, message: str):
    group = ZEXI_MODELS[model]["group"]
    # ``message`` is local wording: upstream messages may contain private URLs.
    _paused[group] = (time.time() + PAUSE_SECONDS, message)
    # The pause only holds back queued tasks; the lock keeps users from
    # selecting the group's models until somebody has fixed the cause.
    if provider_health.lock(f"{ZEXI_PROVIDER}:{group}", message, code):
        provider_health.alert(
            f"{ZEXI_PROVIDER}:{group}", f"泽西分组「{GROUPS[group]}」已锁定",
            f"{message}。该分组的模型已对用户锁定。{provider_health.RECOVERY_HINT}",
        )


def resume_group(group: str):
    _paused.pop(group, None)


def is_paused(model: str) -> bool:
    return _paused.get(ZEXI_MODELS[model]["group"], (0, None))[0] > time.time()


def assert_ready(model: str):
    if not model_configured(model):
        raise HTTPException(status_code=503, detail="泽西分组未配置或未授权该模型，请联系管理员检查分组权限")
    if is_paused(model):
        raise HTTPException(status_code=503, detail="泽西分组暂时暂停，请稍后再试或改用其他模型")


def zexi_lane_status():
    groups = []
    for group, label in GROUPS.items():
        key, source, allowed, schemas = _read(group)
        until, error = _paused.get(group, (0, None))
        groups.append({"group": group, "label": label, "source": source, "configured": bool(key),
                       "pausedUntil": until, "lastError": error, "models": _GROUP_MODELS[group],
                       "allowedModels": allowed, "schemaModels": schemas})
    return {"configured": any(g["configured"] for g in groups), "groups": groups,
            "maxConcurrency": app_config.ZEXI_MAX_CONCURRENCY}


async def check_group(group: str):
    key, _, _, _ = _read(group)
    if not key:
        raise HTTPException(status_code=400, detail="请先保存该分组的 API Key")
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.get("https://zexitongxue.com/v1/models", params={"include": "input_schemas"},
                                        headers={"Authorization": f"Bearer {key}"})
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
            raise ValueError("invalid model response")
        ids = {item["id"]: item for item in payload["data"] if isinstance(item, dict) and isinstance(item.get("id"), str)}
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        message = "请检查密钥和分组权限" if code in {401, 403} else "请稍后重试"
        return {"ok": False, "message": f"泽西返回 HTTP {code}，{message}", "allowedModels": None}
    except (httpx.HTTPError, ValueError, UnicodeError):
        return {"ok": False, "message": "未能读取泽西模型目录，请检查网络后重试", "allowedModels": None}
    allowed = [model for model in _GROUP_MODELS[group] if ZEXI_MODELS[model]["id"] in ids]
    schemas = [model for model in allowed if any(
        isinstance(ref, dict) and ref.get("operation") == "videos.create" and ref.get("status") == "available"
        for ref in (ids[ZEXI_MODELS[model]["id"]].get("input_schema_refs") or [])
    )]
    with _lock:
        if _read(group)[0] != key:
            raise HTTPException(status_code=409, detail="密钥已更换，请重新核对")
        store = app_config.get_state_store()
        name = _metadata_key(group)
        settings = dict(store.get_metadata(name) or {})
        settings.update(checkedKey=_fingerprint(key), allowedModels=allowed, schemaModels=schemas)
        store.set_metadata(name, settings)
        _paused.pop(group, None)
    return {"ok": bool(allowed), "allowedModels": allowed, "schemaModels": schemas,
            "message": (f"已匹配 {len(allowed)} 个视频模型，其中 {len(schemas)} 个有参数定义"
                        if allowed else "连接成功，但密钥无该分组的模型权限")}
