"""MiniMax H3 provider: the official v2 video generation API, priced per video.

Flow mirrors the Ark lane: build the multimodal ``content`` list, create a task
(``POST /v2/video_generation``), persist its id on the shot, poll
``GET /v2/query/video_generation/{task_id}`` until it finishes, then download
``content.url`` into OUTPUTS_DIR. Errors use the OpenAI-style envelope whose
message ends with the internal code, e.g. ``"... (1026)"``.

Official references (checked 2026-11-12): platform.minimax.cn video generation
guide, API reference and price overview.
"""
import asyncio
import logging
import re
import time
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, Iterable, List, Optional, Tuple
from urllib.parse import quote

import httpx
from fastapi.encoders import jsonable_encoder

try:
    from . import app_config
    from .app_config import get_state_store
    from .billing import minimax_cost_yuan_from_usage
    from .dreamina_capabilities import MINIMAX_PROVIDER, MINIMAX_VIDEO_MODELS
    from .jimeng_cli import JimengCliResult, JimengCliTaskUpdate
    from .provider_errors import ExternalProviderBusy, ExternalProviderError, ExternalTaskPending
    from .provider_submission import check_poll_receipt, poll_headers, post_paid_task, submission_headers, task_receipt
    from .provider_media import download_to, image_url_for, is_mp4, reference_prompt, signed_provider_media_url
except ImportError:  # pragma: no cover - flat layout fallback
    import app_config
    from app_config import get_state_store
    from billing import minimax_cost_yuan_from_usage
    from dreamina_capabilities import MINIMAX_PROVIDER, MINIMAX_VIDEO_MODELS
    from jimeng_cli import JimengCliResult, JimengCliTaskUpdate
    from provider_errors import ExternalProviderBusy, ExternalProviderError, ExternalTaskPending
    from provider_submission import check_poll_receipt, poll_headers, post_paid_task, submission_headers, task_receipt
    from provider_media import download_to, image_url_for, is_mp4, reference_prompt, signed_provider_media_url

logger = logging.getLogger("dreamina_backend")

MINIMAX_MODEL_IDS: Dict[str, str] = {
    "minimax_h3": "MiniMax-H3",
    "minimax_h3_highspeed": "MiniMax-H3-Highspeed",
    "minimax_h3_lite": "MiniMax-H3-Lite",
    "minimax_h3_max": "MiniMax-H3-Max",
}
MINIMAX_RESOLUTIONS = {"480p": "480P", "768p": "768P", "2k": "2K"}
MINIMAX_SETTINGS_KEY = "minimax-settings-v1"
MINIMAX_API_KEY_PATTERN = re.compile(r"^[A-Za-z0-9._\-]{16,1024}$")
MINIMAX_PAUSE_SECONDS = 600
POLL_INTERVAL_SECONDS = 10.0
POLL_MAX_INTERVAL_SECONDS = 20.0
API_TIMEOUT = httpx.Timeout(30.0, connect=10.0)
DEFAULT_PROMPT = "根据参考素材生成连贯自然的视频"

# Internal error codes (errorcode reference).
MODERATION_CODES = {
    "1026": "输入内容未通过 MiniMax 内容审核，请调整提示词或参考素材",
    "1027": "生成结果未通过 MiniMax 内容审核，请调整提示词或参考素材",
    "1040": "参考音频未通过 MiniMax 内容审核，请更换音频",
    "1046": "提示词含身份声明被 MiniMax 拒绝，请删除身份声明后重试",
}
ACCOUNT_CODES = {"1004", "1008", "2022", "2049", "2053", "2057", "2061", "2067", "2068", "2069"}
BUSY_CODES = {"1002", "1041", "1045", "2045", "2046", "2047", "2056", "2062", "2064"}
TRANSIENT_CODES = {"1000", "1001", "1024", "1033", "2066"}
PARAMETER_CODES = {"2013", "2014", "1042"}

_lane_state: Dict[str, Any] = {"pausedUntil": 0.0, "lastError": None, "lastErrorAt": None}


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

def load_minimax_settings() -> Dict[str, Any]:
    stored = get_state_store().get_metadata(MINIMAX_SETTINGS_KEY)
    return dict(stored) if isinstance(stored, dict) else {}


def save_minimax_settings(api_key: Optional[str] = None, *, clear_api_key: bool = False) -> Dict[str, Any]:
    settings = load_minimax_settings()
    if clear_api_key:
        settings.pop("apiKey", None)
    elif api_key is not None and api_key.strip():
        normalized = api_key.strip()
        if not MINIMAX_API_KEY_PATTERN.match(normalized):
            raise ValueError("MiniMax API Key 格式不正确")
        settings["apiKey"] = normalized
    settings["updatedAt"] = time.time()
    get_state_store().set_metadata(MINIMAX_SETTINGS_KEY, jsonable_encoder(settings))
    # A new key is the operator's way to recover from an account error.
    resume_minimax_lane()
    _provider_health().unlock(MINIMAX_PROVIDER)
    return settings


def effective_minimax_api_key() -> Tuple[str, str]:
    stored = str(load_minimax_settings().get("apiKey") or "").strip()
    if stored:
        return stored, "admin"
    if app_config.MINIMAX_API_KEY:
        return app_config.MINIMAX_API_KEY, "environment"
    return "", "none"


def minimax_lane_status() -> Dict[str, Any]:
    api_key, source = effective_minimax_api_key()
    paused_until = float(_lane_state.get("pausedUntil") or 0.0)
    return {
        "configured": bool(api_key),
        "apiKeySource": source,
        "apiKeyHint": f"…{api_key[-4:]}" if len(api_key) >= 12 else None,
        "baseUrl": app_config.MINIMAX_BASE_URL,
        "maxConcurrency": app_config.MINIMAX_MAX_CONCURRENCY,
        "publicBaseUrl": app_config.PUBLIC_BASE_URL or None,
        "pausedUntil": paused_until,
        "paused": paused_until > time.time(),
        "lastError": _lane_state.get("lastError"),
        "lastErrorAt": _lane_state.get("lastErrorAt"),
        "models": {model: MINIMAX_MODEL_IDS[model] for model in MINIMAX_VIDEO_MODELS},
    }


def is_minimax_lane_available() -> bool:
    api_key, _ = effective_minimax_api_key()
    return bool(api_key) and float(_lane_state.get("pausedUntil") or 0.0) <= time.time()


def _record_lane_error(message: str) -> None:
    _lane_state["lastError"] = message[:500]
    _lane_state["lastErrorAt"] = time.time()


def _provider_health():
    try:
        from . import provider_health
    except ImportError:  # pragma: no cover
        import provider_health
    return provider_health


def resume_minimax_lane() -> None:
    _lane_state["pausedUntil"] = 0.0


def pause_minimax_lane(code: str, message: str) -> None:
    already_paused = float(_lane_state.get("pausedUntil") or 0.0) > time.time()
    _lane_state["pausedUntil"] = time.time() + MINIMAX_PAUSE_SECONDS
    _record_lane_error(f"{code}: {message}")
    logger.error("MiniMax lane paused for %ss after account error %s: %s", MINIMAX_PAUSE_SECONDS, code, message)
    newly_locked = _provider_health().lock(MINIMAX_PROVIDER, message or code, code)
    if already_paused or not newly_locked:
        return
    try:
        from .notification_service import notify_admins_provider_alert
    except ImportError:  # pragma: no cover
        from notification_service import notify_admins_provider_alert
    window = int(time.time() // MINIMAX_PAUSE_SECONDS)
    notify_admins_provider_alert(
        f"provider:minimax:paused:{window}",
        "MiniMax 通道已锁定",
        f"MiniMax 返回账户类错误 {code}（{message[:120]}），相关模型已对用户锁定。"
        "请检查 MiniMax 账户余额、API Key 与模型开通状态。"
        f"{_provider_health().RECOVERY_HINT}",
    )


# ---------------------------------------------------------------------------
# Request building
# ---------------------------------------------------------------------------

def minimax_model_id(model: str) -> str:
    model_id = MINIMAX_MODEL_IDS.get(model)
    if not model_id:
        raise ExternalProviderError(f"不支持的 MiniMax 模型：{model}", code="UnsupportedModel")
    return model_id


def build_minimax_content(
    *,
    task_type: str,
    prompt: str,
    image_paths: Iterable[Path] = (),
    video_paths: Iterable[Path] = (),
    audio_paths: Iterable[Path] = (),
) -> List[Dict[str, Any]]:
    images = [Path(path) for path in image_paths]
    videos = [Path(path) for path in video_paths]
    audios = [Path(path) for path in audio_paths]
    # MiniMax requires a non-empty text item in every request.
    content: List[Dict[str, Any]] = [{"type": "text", "text": prompt.strip() or DEFAULT_PROMPT}]
    inline_budget = [0]
    if task_type == "image2video":
        if len(images) != 1:
            raise ExternalProviderError("图生视频需要 1 张首帧图片", code="InvalidReferences")
        content.append({"type": "image_url", "image_url": {"url": image_url_for(images[0], inline_budget)}, "role": "first_frame"})
    elif task_type == "frames2video":
        if len(images) != 2:
            raise ExternalProviderError("首尾帧需要首帧与尾帧两张图片", code="InvalidReferences")
        content.append({"type": "image_url", "image_url": {"url": image_url_for(images[0], inline_budget)}, "role": "first_frame"})
        content.append({"type": "image_url", "image_url": {"url": image_url_for(images[1], inline_budget)}, "role": "last_frame"})
    elif task_type == "multimodal2video":
        for image in images:
            content.append({"type": "image_url", "image_url": {"url": image_url_for(image, inline_budget)}, "role": "reference_image"})
        for video in videos:
            content.append({"type": "video_url", "video_url": {"url": signed_provider_media_url(video)}, "role": "reference_video"})
        for audio in audios:
            content.append({"type": "audio_url", "audio_url": {"url": signed_provider_media_url(audio)}, "role": "reference_audio"})
    elif images or videos or audios:
        raise ExternalProviderError("文生视频不支持参考素材", code="InvalidReferences")
    return content


def minimax_ratio(model: str, task_type: str, ratio: str) -> Optional[str]:
    """Ratio rules: t2v needs an explicit ratio, i2v is adaptive, Lite r2v needs explicit."""
    if task_type in {"image2video", "frames2video"}:
        return None
    if task_type == "text2video":
        return ratio or "16:9"
    if ratio:
        return ratio
    return "16:9" if model == "minimax_h3_lite" else "adaptive"


def build_minimax_request_body(
    *,
    model: str,
    task_type: str,
    content: List[Dict[str, Any]],
    resolution: str,
    ratio: str,
    duration: int,
) -> Dict[str, Any]:
    api_resolution = MINIMAX_RESOLUTIONS.get(resolution)
    if not api_resolution:
        raise ExternalProviderError(f"MiniMax 不支持分辨率 {resolution}", code="UnsupportedResolution")
    body: Dict[str, Any] = {
        "model": minimax_model_id(model),
        "content": content,
        "resolution": api_resolution,
        "duration": int(duration),
        "aigc_watermark": False,
    }
    effective_ratio = minimax_ratio(model, task_type, ratio)
    if effective_ratio:
        body["ratio"] = effective_ratio
    return body


# ---------------------------------------------------------------------------
# HTTP + error mapping
# ---------------------------------------------------------------------------

def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=app_config.MINIMAX_BASE_URL, timeout=API_TIMEOUT)


def _auth_headers() -> Dict[str, str]:
    api_key, _ = effective_minimax_api_key()
    if not api_key:
        raise ExternalProviderError("MiniMax 通道尚未配置 API Key，请联系管理员", code="ApiKeyMissing")
    return {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}


def _parse_json(response: httpx.Response) -> Dict[str, Any]:
    try:
        payload = response.json()
    except ValueError:
        return {}
    return payload if isinstance(payload, dict) else {}


def _error_parts(payload: Dict[str, Any]) -> Tuple[str, str]:
    """(internal code, message) from the error envelope, task error or base_resp."""
    error = payload.get("error")
    if isinstance(error, dict):
        message = str(error.get("message") or "").strip()
        code = str(error.get("code") or "").strip()
        match = re.search(r"\((\d{3,6})\)\s*$", message)
        if match:
            code = match.group(1)
        return code or str(error.get("type") or ""), message
    base = payload.get("base_resp")
    if isinstance(base, dict) and base.get("status_code") not in (None, 0, "0"):
        return str(base.get("status_code")), str(base.get("status_msg") or "")
    return "", str(payload.get("message") or "")


def classify_minimax_error(
    status_code: int,
    code: str,
    message: str,
    *,
    submit_id: Optional[str] = None,
    result: Any = None,
) -> Exception:
    reason = f"{code}: {message}".strip(": ") or f"HTTP {status_code}"
    if code in MODERATION_CODES or status_code == 422:
        text = MODERATION_CODES.get(code, MODERATION_CODES["1026"])
        return ExternalProviderError(text, reason=reason, code=code or "1026", submit_id=submit_id, result=result)
    if code in ACCOUNT_CODES or status_code in {401, 402, 403}:
        pause_minimax_lane(code or f"HTTP{status_code}", message)
        return ExternalProviderError(
            "MiniMax 生成服务暂不可用（账户余额、授权或模型开通异常），请联系管理员",
            reason=reason, code=code, submit_id=submit_id, result=result,
        )
    if code in BUSY_CODES or status_code in {429, 529}:
        _record_lane_error(reason)
        return ExternalProviderBusy("MiniMax 服务繁忙，任务已回到站内排队", detail=reason, retry_delay_seconds=20.0)
    if code in TRANSIENT_CODES or status_code >= 500:
        _record_lane_error(reason)
        return ExternalProviderError(
            "MiniMax 服务暂时异常，稍后自动重试",
            reason=reason, code=code, submit_id=submit_id, result=result,
            retryable=True, retry_delay_seconds=15.0,
        )
    if code in PARAMETER_CODES or status_code == 400:
        return ExternalProviderError(
            f"MiniMax 参数校验未通过：{message or code}",
            reason=reason, code=code, submit_id=submit_id, result=result,
        )
    return ExternalProviderError(
        f"MiniMax 生成失败：{message or code or status_code}",
        reason=reason, code=code, submit_id=submit_id, result=result,
    )


def classify_task_failure(task: Dict[str, Any]) -> ExternalProviderError:
    task_id = str(task.get("id") or "")
    if str(task.get("status") or "") == "cancelled":
        return ExternalProviderError(
            "MiniMax 任务已被取消，已自动退回积分",
            reason="cancelled", code="TaskCancelled", submit_id=task_id, result=task,
        )
    code, message = _error_parts(task)
    error = classify_minimax_error(200, code, message, submit_id=task_id, result=task)
    if isinstance(error, ExternalProviderBusy):
        error = ExternalProviderError(
            "MiniMax 服务繁忙导致任务失败，稍后自动重新提交",
            reason=f"{code}: {message}", code=code, submit_id=task_id, result=task,
            retryable=True, retry_delay_seconds=20.0,
        )
    if isinstance(error, ExternalProviderError) and error.retryable:
        error.clear_external_task = True
    return error


async def _create_task(
    body: Dict[str, Any], *, before_submit: Optional[Callable[[], Awaitable[Any]]] = None, shot: Any = None,
) -> str:
    async with _client() as client:
        response = await post_paid_task(
            client, "/v2/video_generation", label="MiniMax", body=body,
            headers=submission_headers(shot, "minimax", _auth_headers()), before_submit=before_submit,
        )
    payload = _parse_json(response)
    status = response.status_code
    code, message = _error_parts(payload)
    if not payload.get("task_id") and (
        (400 <= status < 500 and status != 408) or status == 529 or (response.is_success and code)
    ):
        raise classify_minimax_error(status, code, message, result=payload)
    return task_receipt("MiniMax", status, payload.get("task_id"))


async def get_minimax_task(task_id: str, *, shot: Any = None) -> Tuple[int, Dict[str, Any]]:
    headers = poll_headers(shot, "minimax", task_id, _auth_headers)
    async with _client() as client:
        response = await client.get(
            f"/v2/query/video_generation/{quote(task_id, safe='')}", headers=headers,
        )
    return response.status_code, _parse_json(response)


async def _collect_success(
    task: Dict[str, Any],
    *,
    task_id: str,
    model: str,
    resolution: str,
    output_dir: Path,
    shot: Any,
) -> JimengCliResult:
    content = task.get("content") if isinstance(task.get("content"), dict) else {}
    video_url = str(content.get("url") or "").strip()
    if not video_url:
        raise ExternalProviderError("MiniMax 任务成功但未返回视频地址", code="MissingVideoUrl", submit_id=task_id, result=task)
    destination = Path(output_dir) / f"minimax-{re.sub(r'[^A-Za-z0-9_-]', '', task_id)[:80]}.mp4"
    try:
        await download_to(video_url, destination)
    except httpx.HTTPError as exc:
        raise ExternalTaskPending(task_id, "MiniMax 视频下载暂时失败，将重新查询原任务", status="succeeded", detail=str(exc)) from exc
    if not is_mp4(destination) or destination.stat().st_size == 0:
        destination.unlink(missing_ok=True)
        raise ExternalTaskPending(task_id, "MiniMax 视频文件不完整，将重新下载", status="succeeded", detail="invalid mp4")
    usage = task.get("usage") if isinstance(task.get("usage"), dict) else {}
    if usage:
        tokens = usage.get("total_tokens")
        if isinstance(tokens, (int, float)) and tokens > 0:
            shot.providerTokens = int(tokens)
        try:
            shot.providerCostYuan = round(minimax_cost_yuan_from_usage(model, resolution, usage), 4)
        except Exception:
            shot.providerCostYuan = None
    return JimengCliResult(video_url=str(destination), files=[str(destination)], submit_id=task_id, media_type="video")


async def wait_for_minimax_task(
    task_id: str,
    *,
    model: str,
    resolution: str,
    output_dir: Path,
    shot: Any,
    on_update: Optional[Callable[[JimengCliTaskUpdate], Awaitable[Any]]] = None,
    timeout_seconds: float = 1800,
) -> JimengCliResult:
    deadline = time.monotonic() + max(float(timeout_seconds), 1.0)
    interval = POLL_INTERVAL_SECONDS
    last_status: Optional[str] = None
    while True:
        try:
            status_code, payload = await get_minimax_task(task_id, shot=shot)
        except httpx.HTTPError as exc:
            raise ExternalTaskPending(task_id, "MiniMax 任务状态查询暂时异常，将继续查询原任务", detail=str(exc)) from exc
        task = payload.get("task") if isinstance(payload.get("task"), dict) else None
        check_poll_receipt(
            "MiniMax", task_id, status_code, payload.get("task_id"),
            (task or {}).get("id"), (task or {}).get("task_id"),
        )
        if status_code >= 400 or task is None:
            code, message = _error_parts(payload)
            if status_code == 404 or "invalid task_id" in message.lower():
                raise ExternalProviderError("MiniMax 任务不存在或已超过 7 天查询期限", code="TaskNotFound", submit_id=task_id, result=payload)
            error = classify_minimax_error(status_code, code, message, submit_id=task_id, result=payload)
            if isinstance(error, ExternalProviderBusy) or getattr(error, "retryable", False) or status_code < 400:
                raise ExternalTaskPending(task_id, "MiniMax 任务状态查询暂时异常，将继续查询原任务", detail=f"{code}: {message}")
            raise error
        task_status = str(task.get("status") or "").lower() or "querying"
        if task_status != last_status and on_update:
            await on_update(JimengCliTaskUpdate(submit_id=task_id, status=task_status))
        last_status = task_status
        if task_status == "succeeded":
            return await _collect_success(
                task, task_id=task_id, model=model, resolution=resolution, output_dir=output_dir, shot=shot,
            )
        if task_status in {"failed", "cancelled"}:
            raise classify_task_failure(task)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ExternalTaskPending(task_id, "MiniMax 任务仍在生成中，将继续查询原任务", status=task_status)
        await asyncio.sleep(min(interval, remaining))
        interval = min(interval * 1.25, POLL_MAX_INTERVAL_SECONDS)


async def generate_minimax_media(
    *,
    run: Any,
    scene: Any,
    shot: Any,
    task_type: str,
    image_paths: Iterable[Path] = (),
    video_paths: Iterable[Path] = (),
    audio_paths: Iterable[Path] = (),
    image_labels: Iterable[str] = (),
    output_dir: Path,
    before_submit: Optional[Callable[[], Awaitable[Any]]] = None,
    on_submit: Optional[Callable[[str], Awaitable[Any]]] = None,
    on_update: Optional[Callable[[JimengCliTaskUpdate], Awaitable[Any]]] = None,
    timeout_seconds: float = 1800,
) -> JimengCliResult:
    """Create (or resume) one MiniMax task for a shot and return the local mp4."""
    model = run.jimengModel
    resolution = run.resolution or "768p"
    task_id = (getattr(shot, "externalTaskId", None) or "").strip()
    if not task_id:
        content = await asyncio.to_thread(
            build_minimax_content,
            task_type=task_type,
            prompt=reference_prompt(scene.prompt, task_type, image_labels),
            image_paths=[Path(path) for path in image_paths],
            video_paths=[Path(path) for path in video_paths],
            audio_paths=[Path(path) for path in audio_paths],
        )
        body = build_minimax_request_body(
            model=model,
            task_type=task_type,
            content=content,
            resolution=resolution,
            ratio=run.ratio,
            duration=int(scene.duration or run.duration or 5),
        )
        task_id = await _create_task(body, before_submit=before_submit, shot=shot)
        logger.info("MiniMax task %s created for run %s scene %s (%s %s).", task_id, run.id, scene.id, model, resolution)
        if on_submit:
            await on_submit(task_id)
    return await wait_for_minimax_task(
        task_id,
        model=model,
        resolution=resolution,
        output_dir=output_dir,
        shot=shot,
        on_update=on_update,
        timeout_seconds=timeout_seconds,
    )


async def check_minimax_connection() -> Dict[str, Any]:
    """Verify the configured key without creating a billable task."""
    try:
        status_code, payload = await get_minimax_task("0")
    except ExternalProviderError as exc:
        return {"ok": False, "message": str(exc)}
    except httpx.HTTPError as exc:
        return {"ok": False, "message": f"无法连接 MiniMax 服务：{exc}"}
    code, _ = _error_parts(payload)
    if status_code in {401, 403} or code in {"1004", "2049"}:
        return {"ok": False, "message": f"MiniMax 拒绝了该 API Key（{code or status_code}）"}
    if status_code >= 500:
        return {"ok": False, "message": f"MiniMax 服务暂时异常（{code or status_code}）"}
    return {"ok": True, "message": "MiniMax API Key 可用"}
