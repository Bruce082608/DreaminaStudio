"""Volcengine Ark Seedance 2.0 provider: the per-video pricing lane.

Flow: build the Ark ``content`` list from the run's prompt and reference
media, create a task, persist its id on the shot immediately, poll until it
finishes, then download the mp4 into OUTPUTS_DIR (Ark result URLs expire
after 24 hours). Failures are mapped onto the shared provider exceptions so
the scheduler retries, requeues or refunds exactly like Jimeng tasks.

Official references (checked 2026-11-11/12): create task
``POST /contents/generations/tasks``, query ``GET .../tasks/{id}``; images may
be inline base64, reference videos / audio must be public URLs; Ark refuses
reference media that contains real human faces.
"""
import asyncio
import hashlib
import json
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
    from .billing import ark_cost_yuan_from_tokens
    from .dreamina_capabilities import ARK_PROVIDER, ARK_VIDEO_MODELS
    from .jimeng_cli import JimengCliResult, JimengCliTaskUpdate
    from .provider_errors import ExternalProviderBusy, ExternalProviderError, ExternalTaskPending
    from .provider_submission import check_poll_receipt, poll_headers, post_paid_task, submission_headers, task_receipt
    from .provider_media import download_to as _download, image_url_for as _image_url, is_mp4 as _is_mp4
    from .provider_media import reference_prompt, signed_provider_media_url
except ImportError:  # pragma: no cover - flat layout fallback
    import app_config
    from app_config import get_state_store
    from billing import ark_cost_yuan_from_tokens
    from dreamina_capabilities import ARK_PROVIDER, ARK_VIDEO_MODELS
    from jimeng_cli import JimengCliResult, JimengCliTaskUpdate
    from provider_errors import ExternalProviderBusy, ExternalProviderError, ExternalTaskPending
    from provider_submission import check_poll_receipt, poll_headers, post_paid_task, submission_headers, task_receipt
    from provider_media import download_to as _download, image_url_for as _image_url, is_mp4 as _is_mp4
    from provider_media import reference_prompt, signed_provider_media_url

logger = logging.getLogger("dreamina_backend")

DEFAULT_ARK_MODEL_IDS: Dict[str, str] = {
    "ark_seedance2.0": "doubao-seedance-2-0-260128",
    "ark_seedance2.0_fast": "doubao-seedance-2-0-fast-260128",
    "ark_seedance2.0_mini": "doubao-seedance-2-0-mini-260615",
}
ARK_SETTINGS_KEY = "ark-settings-v1"
ARK_API_KEY_PATTERN = re.compile(r"^[A-Za-z0-9._\-]{16,256}$")
ARK_PAUSE_SECONDS = 600
POLL_INTERVAL_SECONDS = 10.0
POLL_MAX_INTERVAL_SECONDS = 20.0
API_TIMEOUT = httpx.Timeout(30.0, connect=10.0)
EXECUTION_EXPIRES_RANGE = (3600, 259200)

ACCOUNT_ERROR_MARKERS = (
    "accountoverdue", "serviceoverdue", "setlimitexceeded", "quotaexceeded",
    "accessdenied", "authenticationerror", "invalidapikey", "unauthorized",
)
RATE_LIMIT_MARKERS = ("ratelimitexceeded", "serveroverloaded")
TRANSIENT_MARKERS = ("internalserviceerror", "serviceunavailable")

_lane_state: Dict[str, Any] = {"pausedUntil": 0.0, "lastError": None, "lastErrorAt": None}
_four_k_lock: Optional[asyncio.Lock] = None


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

def load_ark_settings() -> Dict[str, Any]:
    stored = get_state_store().get_metadata(ARK_SETTINGS_KEY)
    return dict(stored) if isinstance(stored, dict) else {}


def save_ark_settings(api_key: Optional[str] = None, *, clear_api_key: bool = False) -> Dict[str, Any]:
    settings = load_ark_settings()
    if clear_api_key:
        settings.pop("apiKey", None)
    elif api_key is not None and api_key.strip():
        normalized = api_key.strip()
        if not ARK_API_KEY_PATTERN.match(normalized):
            raise ValueError("方舟 API Key 格式不正确")
        settings["apiKey"] = normalized
    settings["updatedAt"] = time.time()
    get_state_store().set_metadata(ARK_SETTINGS_KEY, jsonable_encoder(settings))
    # A new key is the operator's way to recover from an account error.
    resume_ark_lane()
    _provider_health().unlock(ARK_PROVIDER)
    return settings


def effective_ark_api_key() -> Tuple[str, str]:
    stored = str(load_ark_settings().get("apiKey") or "").strip()
    if stored:
        return stored, "admin"
    if app_config.ARK_API_KEY:
        return app_config.ARK_API_KEY, "environment"
    return "", "none"


def ark_model_ids() -> Dict[str, str]:
    model_ids = dict(DEFAULT_ARK_MODEL_IDS)
    override = app_config.ARK_MODEL_IDS_OVERRIDE
    if override:
        try:
            parsed = json.loads(override)
        except json.JSONDecodeError:
            logger.error("DREAMINA_ARK_MODEL_IDS is not valid JSON; using default Ark model ids")
            parsed = {}
        if isinstance(parsed, dict):
            for site_model, ark_id in parsed.items():
                if site_model in DEFAULT_ARK_MODEL_IDS and isinstance(ark_id, str) and ark_id.strip():
                    model_ids[site_model] = ark_id.strip()
    return model_ids


def ark_model_id(model: str) -> str:
    model_id = ark_model_ids().get(model)
    if not model_id:
        raise ExternalProviderError(f"不支持的方舟模型：{model}", code="UnsupportedModel")
    return model_id


def ark_lane_status() -> Dict[str, Any]:
    api_key, source = effective_ark_api_key()
    return {
        "configured": bool(api_key),
        "apiKeySource": source,
        "apiKeyHint": f"…{api_key[-4:]}" if len(api_key) >= 12 else None,
        "baseUrl": app_config.ARK_BASE_URL,
        "maxConcurrency": app_config.ARK_MAX_CONCURRENCY,
        "publicBaseUrl": app_config.PUBLIC_BASE_URL or None,
        "pausedUntil": float(_lane_state.get("pausedUntil") or 0.0),
        "paused": float(_lane_state.get("pausedUntil") or 0.0) > time.time(),
        "lastError": _lane_state.get("lastError"),
        "lastErrorAt": _lane_state.get("lastErrorAt"),
        "models": {model: ark_model_ids()[model] for model in ARK_VIDEO_MODELS},
    }


def is_ark_lane_available() -> bool:
    api_key, _ = effective_ark_api_key()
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


def resume_ark_lane() -> None:
    _lane_state["pausedUntil"] = 0.0


def pause_ark_lane(code: str, message: str) -> None:
    """Stop dispatching Ark work after an account-level error and alert admins."""
    already_paused = float(_lane_state.get("pausedUntil") or 0.0) > time.time()
    _lane_state["pausedUntil"] = time.time() + ARK_PAUSE_SECONDS
    _record_lane_error(f"{code}: {message}")
    logger.error("Ark lane paused for %ss after account error %s: %s", ARK_PAUSE_SECONDS, code, message)
    newly_locked = _provider_health().lock(ARK_PROVIDER, message or code, code)
    if already_paused or not newly_locked:
        return
    try:
        from .notification_service import notify_admins_provider_alert
    except ImportError:  # pragma: no cover
        from notification_service import notify_admins_provider_alert
    window = int(time.time() // ARK_PAUSE_SECONDS)
    notify_admins_provider_alert(
        f"provider:ark:paused:{window}",
        "火山方舟通道已锁定",
        f"方舟返回账户类错误 {code}（{message[:120]}），相关模型已对用户锁定。"
        "请检查方舟账户余额、用量上限与模型开通状态。"
        f"{_provider_health().RECOVERY_HINT}",
    )


def _get_four_k_lock() -> asyncio.Lock:
    global _four_k_lock
    if _four_k_lock is None:
        _four_k_lock = asyncio.Lock()
    return _four_k_lock


# ---------------------------------------------------------------------------
# Reference media
# ---------------------------------------------------------------------------

def ark_prompt(prompt: str, task_type: str, image_labels: Iterable[str] = ()) -> str:
    """Convert the site's ``@image_file_N`` slots into Ark's 图片N wording."""
    return reference_prompt(prompt, task_type, image_labels)


def build_ark_content(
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
    content: List[Dict[str, Any]] = []
    if prompt:
        content.append({"type": "text", "text": prompt})
    inline_budget = [0]
    if task_type == "image2video":
        if len(images) != 1:
            raise ExternalProviderError("图生视频需要 1 张首帧图片", code="InvalidReferences")
        content.append({"type": "image_url", "image_url": {"url": _image_url(images[0], inline_budget)}, "role": "first_frame"})
    elif task_type == "frames2video":
        if len(images) != 2:
            raise ExternalProviderError("首尾帧需要首帧与尾帧两张图片", code="InvalidReferences")
        content.append({"type": "image_url", "image_url": {"url": _image_url(images[0], inline_budget)}, "role": "first_frame"})
        content.append({"type": "image_url", "image_url": {"url": _image_url(images[1], inline_budget)}, "role": "last_frame"})
    elif task_type == "multimodal2video":
        for image in images:
            content.append({"type": "image_url", "image_url": {"url": _image_url(image, inline_budget)}, "role": "reference_image"})
        for video in videos:
            content.append({"type": "video_url", "video_url": {"url": signed_provider_media_url(video)}, "role": "reference_video"})
        for audio in audios:
            content.append({"type": "audio_url", "audio_url": {"url": signed_provider_media_url(audio)}, "role": "reference_audio"})
    elif images or videos or audios:
        raise ExternalProviderError("文生视频不支持参考素材", code="InvalidReferences")
    return content


def safety_identifier(user_id: str) -> str:
    return hashlib.sha256(f"dreamina-studio-user:{user_id}".encode("utf-8")).hexdigest()


def build_ark_request_body(
    *,
    model: str,
    task_type: str,
    content: List[Dict[str, Any]],
    resolution: str,
    ratio: str,
    duration: int,
    user_id: str,
    remaining_seconds: float,
) -> Dict[str, Any]:
    low, high = EXECUTION_EXPIRES_RANGE
    effective_ratio = ratio if ratio and task_type not in {"image2video", "frames2video"} else "adaptive"
    return {
        "model": ark_model_id(model),
        "content": content,
        "resolution": resolution,
        "ratio": effective_ratio,
        "duration": int(duration),
        "generate_audio": True,
        "watermark": False,
        "return_last_frame": True,
        "safety_identifier": safety_identifier(user_id),
        "execution_expires_after": int(max(low, min(high, remaining_seconds))),
    }


# ---------------------------------------------------------------------------
# HTTP + error mapping
# ---------------------------------------------------------------------------

def _client(timeout: httpx.Timeout = API_TIMEOUT) -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=app_config.ARK_BASE_URL, timeout=timeout)


def _auth_headers() -> Dict[str, str]:
    api_key, _ = effective_ark_api_key()
    if not api_key:
        raise ExternalProviderError("方舟通道尚未配置 API Key，请联系管理员", code="ApiKeyMissing")
    return {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}


def _parse_json(response: httpx.Response) -> Dict[str, Any]:
    try:
        payload = response.json()
    except ValueError:
        return {}
    return payload if isinstance(payload, dict) else {}


def _error_parts(payload: Dict[str, Any]) -> Tuple[str, str]:
    error = payload.get("error") if isinstance(payload.get("error"), dict) else {}
    code = str(error.get("code") or payload.get("code") or "").strip()
    message = str(error.get("message") or payload.get("message") or "").strip()
    return code, message


def classify_content_error(code: str, message: str, *, submit_id: Optional[str], result: Any) -> ExternalProviderError:
    lowered = code.lower()
    reason = f"{code}: {message}".strip(": ")
    if "privacyinformation" in lowered:
        text = "方舟 Seedance 2.0 不支持含真人人脸的参考图/视频，请更换素材或改用即梦通道"
    elif "policyviolation" in lowered:
        text = "内容可能涉及版权限制，未通过方舟审核，请修改提示词或参考素材"
    elif lowered.startswith("output"):
        text = "生成结果未通过方舟内容审核，请调整提示词或参考素材"
    else:
        text = "输入内容未通过方舟内容审核，请调整提示词或参考素材"
    return ExternalProviderError(text, reason=reason, code=code, submit_id=submit_id, result=result)


def classify_ark_error(
    status_code: int,
    code: str,
    message: str,
    *,
    submit_id: Optional[str] = None,
    result: Any = None,
) -> Exception:
    """Map an Ark API / task error onto the shared provider exceptions."""
    lowered = code.lower()
    reason = f"{code}: {message}".strip(": ") or f"HTTP {status_code}"
    if "sensitivecontentdetected" in lowered or "riskdetection" in lowered:
        return classify_content_error(code, message, submit_id=submit_id, result=result)
    if "modelnotopen" in lowered:
        # Only this model is not activated: the failure handler locks it alone.
        _record_lane_error(reason)
        return ExternalProviderError(
            "方舟生成服务暂不可用（该模型尚未开通），请联系管理员",
            reason=reason, code=code, submit_id=submit_id, result=result,
        )
    if status_code in {401, 403} or any(marker in lowered for marker in ACCOUNT_ERROR_MARKERS):
        pause_ark_lane(code or f"HTTP{status_code}", message)
        return ExternalProviderError(
            "方舟生成服务暂不可用（账户余额、额度或授权异常），请联系管理员",
            reason=reason, code=code, submit_id=submit_id, result=result,
        )
    if status_code == 429 or any(marker in lowered for marker in RATE_LIMIT_MARKERS):
        _record_lane_error(reason)
        return ExternalProviderBusy("方舟服务繁忙，任务已回到站内排队", detail=reason, retry_delay_seconds=20.0)
    if status_code >= 500 or any(marker in lowered for marker in TRANSIENT_MARKERS):
        _record_lane_error(reason)
        return ExternalProviderError(
            "方舟服务暂时异常，稍后自动重试",
            reason=reason, code=code, submit_id=submit_id, result=result,
            retryable=True, retry_delay_seconds=15.0,
        )
    if lowered.startswith("invalidparameter") or status_code == 400:
        return ExternalProviderError(
            f"方舟参数校验未通过：{message or code}",
            reason=reason, code=code, submit_id=submit_id, result=result,
        )
    return ExternalProviderError(
        f"方舟生成失败：{message or code or status_code}",
        reason=reason, code=code, submit_id=submit_id, result=result,
    )


def classify_task_failure(task: Dict[str, Any]) -> ExternalProviderError:
    task_id = str(task.get("id") or "")
    status = str(task.get("status") or "")
    if status == "expired":
        return ExternalProviderError(
            "方舟任务超过有效期仍未完成，已自动退回积分",
            reason="expired", code="TaskExpired", submit_id=task_id, result=task,
        )
    if status == "cancelled":
        return ExternalProviderError(
            "方舟任务已被取消，已自动退回积分",
            reason="cancelled", code="TaskCancelled", submit_id=task_id, result=task,
        )
    code, message = _error_parts(task)
    error = classify_ark_error(200, code, message, submit_id=task_id, result=task)
    if isinstance(error, ExternalProviderBusy):
        # The task itself failed; retrying needs a new submission.
        error = ExternalProviderError(
            "方舟服务繁忙导致任务失败，稍后自动重新提交",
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
            client, "/contents/generations/tasks", label="方舟", body=body,
            headers=submission_headers(shot, "ark", _auth_headers()), before_submit=before_submit,
        )
    payload = _parse_json(response)
    status = response.status_code
    if not payload.get("id") and 400 <= status < 500 and status != 408:
        code, message = _error_parts(payload)
        raise classify_ark_error(status, code, message, result=payload)
    return task_receipt("方舟", status, payload.get("id"))


async def get_ark_task(task_id: str, *, shot: Any = None) -> Tuple[int, Dict[str, Any]]:
    headers = poll_headers(shot, "ark", task_id, _auth_headers)
    async with _client() as client:
        response = await client.get(f"/contents/generations/tasks/{quote(task_id, safe='')}", headers=headers)
    return response.status_code, _parse_json(response)


async def _collect_success(
    task: Dict[str, Any],
    *,
    task_id: str,
    model: str,
    resolution: str,
    has_input_video: bool,
    output_dir: Path,
    shot: Any,
) -> JimengCliResult:
    content = task.get("content") if isinstance(task.get("content"), dict) else {}
    video_url = str(content.get("video_url") or "").strip()
    if not video_url:
        raise ExternalProviderError("方舟任务成功但未返回视频地址", code="MissingVideoUrl", submit_id=task_id, result=task)
    destination = Path(output_dir) / f"ark-{re.sub(r'[^A-Za-z0-9_-]', '', task_id)[:80]}.mp4"
    try:
        await _download(video_url, destination)
    except httpx.HTTPError as exc:
        raise ExternalTaskPending(task_id, "方舟视频下载暂时失败，将重新查询原任务", status="succeeded", detail=str(exc)) from exc
    if not _is_mp4(destination) or destination.stat().st_size == 0:
        destination.unlink(missing_ok=True)
        raise ExternalTaskPending(task_id, "方舟视频文件不完整，将重新下载", status="succeeded", detail="invalid mp4")
    last_frame_url = str(content.get("last_frame_url") or "").strip()
    if last_frame_url:
        try:
            await _download(last_frame_url, Path(output_dir) / "last_frame.png")
        except httpx.HTTPError:
            logger.info("Ark last frame download failed for task %s", task_id)
    usage = task.get("usage") if isinstance(task.get("usage"), dict) else {}
    tokens = usage.get("completion_tokens")
    if isinstance(tokens, (int, float)) and tokens > 0:
        shot.providerTokens = int(tokens)
        try:
            shot.providerCostYuan = round(ark_cost_yuan_from_tokens(model, resolution, has_input_video, int(tokens)), 4)
        except Exception:
            shot.providerCostYuan = None
    return JimengCliResult(video_url=str(destination), files=[str(destination)], submit_id=task_id, media_type="video")


async def wait_for_ark_task(
    task_id: str,
    *,
    model: str,
    resolution: str,
    has_input_video: bool,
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
            status_code, task = await get_ark_task(task_id, shot=shot)
        except httpx.HTTPError as exc:
            raise ExternalTaskPending(task_id, "方舟任务状态查询暂时异常，将继续查询原任务", detail=str(exc)) from exc
        check_poll_receipt("方舟", task_id, status_code, task.get("id"), task.get("task_id"))
        if status_code == 404:
            raise ExternalProviderError("方舟任务不存在或已过期", code="TaskNotFound", submit_id=task_id, result=task)
        if status_code >= 400:
            code, message = _error_parts(task)
            error = classify_ark_error(status_code, code, message, submit_id=task_id, result=task)
            if isinstance(error, ExternalProviderBusy) or getattr(error, "retryable", False):
                raise ExternalTaskPending(task_id, "方舟任务状态查询暂时异常，将继续查询原任务", detail=f"{code}: {message}")
            raise error
        task_status = str(task.get("status") or "").lower() or "querying"
        if task_status != last_status and on_update:
            await on_update(JimengCliTaskUpdate(submit_id=task_id, status=task_status))
        last_status = task_status
        if task_status == "succeeded":
            return await _collect_success(
                task, task_id=task_id, model=model, resolution=resolution,
                has_input_video=has_input_video, output_dir=output_dir, shot=shot,
            )
        if task_status in {"failed", "expired", "cancelled"}:
            raise classify_task_failure(task)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ExternalTaskPending(task_id, "方舟任务仍在生成中，将继续查询原任务", status=task_status)
        await asyncio.sleep(min(interval, remaining))
        interval = min(interval * 1.25, POLL_MAX_INTERVAL_SECONDS)


async def generate_ark_media(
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
    """Create (or resume) one Ark task for a shot and return the local mp4."""
    model = run.jimengModel
    resolution = run.resolution or "720p"
    image_paths = [Path(path) for path in image_paths]
    video_paths = [Path(path) for path in video_paths]
    audio_paths = [Path(path) for path in audio_paths]
    has_input_video = bool(video_paths) or bool(getattr(run, "videoIds", None))
    four_k = resolution == "4k"
    lock = _get_four_k_lock() if four_k else None
    if lock:
        await lock.acquire()
    try:
        task_id = (getattr(shot, "externalTaskId", None) or "").strip()
        if not task_id:
            content = await asyncio.to_thread(
                build_ark_content,
                task_type=task_type,
                prompt=ark_prompt(scene.prompt, task_type, image_labels),
                image_paths=image_paths,
                video_paths=video_paths,
                audio_paths=audio_paths,
            )
            body = build_ark_request_body(
                model=model,
                task_type=task_type,
                content=content,
                resolution=resolution,
                ratio=run.ratio,
                duration=int(scene.duration or run.duration or 5),
                user_id=run.userId,
                remaining_seconds=timeout_seconds,
            )
            task_id = await _create_task(body, before_submit=before_submit, shot=shot)
            logger.info("Ark task %s created for run %s scene %s (%s %s).", task_id, run.id, scene.id, model, resolution)
            if on_submit:
                await on_submit(task_id)
        return await wait_for_ark_task(
            task_id,
            model=model,
            resolution=resolution,
            has_input_video=has_input_video,
            output_dir=output_dir,
            shot=shot,
            on_update=on_update,
            timeout_seconds=timeout_seconds,
        )
    finally:
        if lock:
            lock.release()


async def check_ark_connection() -> Dict[str, Any]:
    """Verify the configured key without creating a billable task."""
    try:
        status_code, payload = await get_ark_task("cgt-connection-test")
    except ExternalProviderError as exc:
        return {"ok": False, "message": str(exc)}
    except httpx.HTTPError as exc:
        return {"ok": False, "message": f"无法连接方舟服务：{exc}"}
    code, message = _error_parts(payload)
    if status_code in {401, 403}:
        return {"ok": False, "message": f"方舟拒绝了该 API Key（{code or status_code}）"}
    if status_code >= 500:
        return {"ok": False, "message": f"方舟服务暂时异常（{code or status_code}）"}
    return {"ok": True, "message": "方舟 API Key 可用"}
