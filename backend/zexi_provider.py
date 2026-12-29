"""Zexi V1 video generation. A POST is never replayed, even after a timeout."""
import asyncio
import logging
import math
import re
import time
from pathlib import Path
from typing import Any, Awaitable, Callable, Iterable, Optional

import httpx

try:
    from . import zexi_settings
    from .jimeng_cli import JimengCliResult, JimengCliSubmissionUncertain, JimengCliTaskUpdate
    from .provider_errors import ExternalProviderError, ExternalTaskPending
    from .provider_submission import poll_headers, submission_headers, task_receipt
    from .provider_media import DOWNLOAD_TIMEOUT, is_mp4, reference_prompt, signed_provider_media_url
    from .zexi_catalog import ZEXI_MODELS
    from .zexi_pricing import ZEXI_PRICING, zexi_cost_yuan
except ImportError:  # pragma: no cover - flat layout fallback
    import zexi_settings
    from jimeng_cli import JimengCliResult, JimengCliSubmissionUncertain, JimengCliTaskUpdate
    from provider_errors import ExternalProviderError, ExternalTaskPending
    from provider_submission import poll_headers, submission_headers, task_receipt
    from provider_media import DOWNLOAD_TIMEOUT, is_mp4, reference_prompt, signed_provider_media_url
    from zexi_catalog import ZEXI_MODELS
    from zexi_pricing import ZEXI_PRICING, zexi_cost_yuan


ORIGIN = "https://zexitongxue.com"
VIDEOS = ORIGIN + "/v1/videos"
API_TIMEOUT = httpx.Timeout(60.0, connect=10.0)
POLL_INTERVAL_SECONDS = 8.0
TASK_ID = re.compile(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,199}")
OFFICIAL_MINI_FAST = {"doubao-seedance-2-0-mini-260615", "doubao-seedance-2-0-fast-260128"}
PENDING = {"not_start", "queued", "pending", "running", "in_progress", "processing"}
FAILED = {"failed", "error", "canceled", "cancelled", "expired"}
UNCERTAIN = "泽西提交结果未确认，请管理员核对原任务和账单，勿重复提交"


def _model_id(model: str) -> str:
    spec = ZEXI_MODELS.get(model)
    if not spec:
        raise ExternalProviderError("不支持的泽西视频模型", code="UnsupportedModel")
    return spec["id"]


def _signed_url(path: Path) -> str:
    try:
        url = signed_provider_media_url(Path(path))
        parsed = httpx.URL(url)
    except (ValueError, OSError, httpx.InvalidURL):
        raise ExternalProviderError("泽西参考素材地址无效", code="InvalidReferences") from None
    if parsed.scheme != "https" or not parsed.host or parsed.userinfo or parsed.fragment:
        raise ExternalProviderError("泽西参考素材需要可公网访问的 HTTPS 地址", code="InvalidReferenceUrl")
    return url


def build_zexi_request_body(
    *, model: str, task_type: str, prompt: str, resolution: str, ratio: str, duration: int,
    image_paths: Iterable[Path] = (), video_paths: Iterable[Path] = (), audio_paths: Iterable[Path] = (),
    image_labels: Iterable[str] = (),
) -> dict:
    raw = _model_id(model)
    images, videos, audios = list(image_paths), list(video_paths), list(audio_paths)
    frames = task_type in {"image2video", "frames2video"}
    if frames:
        if len(images) != (1 if task_type == "image2video" else 2) or videos or audios:
            raise ExternalProviderError("请按首帧或首尾帧模式提供对应的图片", code="InvalidReferences")
    elif task_type == "text2video":
        if images or videos or audios:
            raise ExternalProviderError("文生视频不支持参考素材", code="InvalidReferences")
    elif task_type != "multimodal2video":
        raise ExternalProviderError("泽西不支持该生成模式", code="UnsupportedTaskType")
    if videos and (raw in OFFICIAL_MINI_FAST or raw.startswith("minimax-h3")):
        raise ExternalProviderError("该泽西模型不支持参考视频", code="InvalidReferences")
    if frames and raw.startswith(("minimax-h3", "wan3.0-video")):
        raise ExternalProviderError("该泽西模型只支持普通参考图", code="InvalidReferences")
    if audios and raw.startswith("wan3.0-video"):
        raise ExternalProviderError("该泽西模型不支持参考音频", code="InvalidReferences")
    if (raw in OFFICIAL_MINI_FAST or raw == "sd2.5-速抛") and (audios or videos) and not images:
        raise ExternalProviderError("该泽西模型需要同时提供参考图片", code="InvalidReferences")
    if frames and raw in {"doubao-seedance-2.5", "doubao-seedance-2-5-flash-261115"}:
        ratio = "adaptive"
    text = reference_prompt(prompt, task_type, image_labels)
    if raw == "sd2.5-速抛":
        text = re.sub(r"（图片(\d+)）", r"@image\1", text)
    body = {
        "model": raw, "prompt": text, "resolution": "2K" if resolution.lower() == "2k" else resolution,
        "ratio": ratio or "16:9", "duration": int(duration),
    }
    if raw.startswith(("seedance-select-", "doubao-seedance-", "happywan")) or raw == "sd2.5-速抛":
        body["generate_audio"] = True
    media = []
    for kind, paths in (("image", images), ("video", videos), ("audio", audios)):
        for index, path in enumerate(paths):
            role = ("first_frame", "last_frame")[index] if frames else f"reference_{kind}"
            url = _signed_url(path)
            if raw in OFFICIAL_MINI_FAST:
                if frames:
                    body[role] = url
                else:
                    body.setdefault("images" if kind == "image" else "reference_audios", []).append(url)
            elif raw.startswith("wan3.0-video"):
                media.append({"type": role, "url": url})
            else:
                field = f"{kind}_url"
                media.append({"type": field, "role": role, field: {"url": url}})
    if media:
        if raw.startswith("wan3.0-video"):
            body["metadata"] = {"input": {"media": media}}
        else:
            body["content"] = media
    return body


def _headers(model: str) -> dict:
    key = zexi_settings.zexi_api_key(model)
    if not key:
        raise ExternalProviderError("泽西对应分组尚未配置 API Key，请联系管理员", code="ApiKeyMissing")
    return {"Authorization": f"Bearer {key}"}


def _payload(response: httpx.Response) -> dict:
    try:
        payload = response.json()
    except ValueError:
        return {}
    if not isinstance(payload, dict):
        return {}
    data = payload.get("data")
    return {**data, **payload} if isinstance(data, dict) else payload


def _account_reason(status: int, detail: str) -> str:
    """What administrators read. Local wording only, never the upstream text."""
    if status == 402 or any(s in detail for s in ("quota", "balance", "credit", "余额", "额度")):
        cause = "余额或额度不足，请充值"
    elif status == 401 or any(s in detail for s in ("apikey", "token", "令牌", "密钥")):
        cause = "密钥无效或已失效，请更换"
    else:
        cause = "密钥没有该分组的使用权限，请核对"
    return f"泽西返回 HTTP {status}：{cause}"


def _error(model: str, status: int, payload: dict, task_id: Optional[str] = None) -> ExternalProviderError:
    # Upstream errors can echo the key, prompt or signed URLs. Only pass local
    # messages and codes into the scheduler, stored result and admin alerts.
    error = payload.get("error") or {}
    detail = re.sub(r"[\s_.-]", "", f"{error} {payload.get('code')} {payload.get('message')}".lower())
    state = str(payload.get("status") or "").lower()
    if state in ("cancelled", "canceled"):
        code, message = "TaskCancelled", "泽西视频任务已取消"
    elif state == "expired":
        code, message = "TaskExpired", "泽西视频任务已过期"
    elif any(s in detail for s in ("sensitive", "policyviolation", "contentpolicy", "moderation", "riskdetection",
                                    "contentfilter", "审核", "敏感", "违规")):
        code, message = "ContentRejected", "内容未通过泽西审核，请修改提示词或参考素材"
    elif status in {401, 402, 403} or any(s in detail for s in (
        "invalidapikey", "invalidtoken", "unauthorized", "insufficientquota", "quotaexceeded", "insufficientbalance",
        "insufficientcredit", "余额不足", "额度不足", "无效令牌", "密钥无效", "无权使用",
    )):
        code, message = "AccountError", "泽西分组余额、额度或授权异常，请联系管理员"
        zexi_settings.pause_zexi_lane(model, code, _account_reason(status, detail))
    elif status == 404 and task_id:
        code, message = "TaskNotFound", "泽西任务不存在或已过期"
    elif status == 429 or "ratelimit" in detail:
        code, message = "RateLimited", "泽西请求受限，请稍后再试"
    elif status in {400, 422} or "invalidparameter" in detail or "invalidtaskrequest" in detail:
        code, message = "InvalidParameter", "泽西参数校验未通过，请检查模型、时长及参考素材"
    else:
        code, message = "GenerationFailed", "泽西视频生成失败，请核对原任务"
    return ExternalProviderError(message, code=code, submit_id=task_id, reason=f"HTTP {status}")


def _receipt_fields(payload: dict) -> list:
    # Legacy responses can omit the id on a GET, or put it inside data.
    return [
        source[key] for source in (payload, payload.get("data")) if isinstance(source, dict)
        for key in ("task_id", "id") if source.get(key) is not None
    ]


async def _create_task(model: str, body: dict, headers: dict) -> str:
    try:
        async with httpx.AsyncClient(timeout=API_TIMEOUT, follow_redirects=False) as client:
            response = await client.post(VIDEOS, json=body, headers=headers)
    except (httpx.HTTPError, httpx.InvalidURL, UnicodeError):
        raise JimengCliSubmissionUncertain(UNCERTAIN) from None
    payload = _payload(response)
    # Even non-2xx and 202 awaiting_confirmation receipts may carry a real task.
    relay = response.headers.get("X-Relay-Request-Id", "")
    fields = _receipt_fields(payload)
    if fields or relay.startswith("task_"):
        candidate = task_receipt("泽西", response.status_code, *(fields or [relay]))
        if TASK_ID.fullmatch(candidate):
            return candidate
        raise JimengCliSubmissionUncertain(UNCERTAIN)
    if 400 <= response.status_code < 500 and response.status_code != 408:
        raise _error(model, response.status_code, payload)
    if response.is_success and payload.get("error"):
        raise _error(model, response.status_code, payload)
    raise JimengCliSubmissionUncertain(UNCERTAIN)


def _media_url(task_id: str, value: Any) -> httpx.URL:
    # V1 also supports a content endpoint when video_url is absent. Preserve
    # every byte of the actual query string when a private URL is provided.
    if not value:
        return httpx.URL(f"{VIDEOS}/{task_id}/content")
    if isinstance(value, str):
        try:
            url = httpx.URL(ORIGIN).join(value)
            if (url.scheme == "https" and url.host == "zexitongxue.com" and url.port is None
                    and not url.userinfo and not url.fragment and not value.startswith("//")):
                match = re.match(r"^/v1/videos/([^/]+)/content(?:/|$)", url.path)
                if match and match[1] != task_id:
                    raise ExternalTaskPending(task_id, "泽西成片编号不匹配，将继续查询原任务")
                return url
        except (httpx.InvalidURL, ValueError):
            pass
    raise ExternalProviderError("泽西视频下载地址不安全", code="InvalidMediaUrl", submit_id=task_id)


async def _download(client: httpx.AsyncClient, model: str, task_id: str, url: httpx.URL, output_dir: Path) -> Path:
    destination = Path(output_dir) / f"zexi-{task_id}.mp4"
    temporary = destination.with_suffix(".mp4.part")
    pending = ExternalTaskPending(task_id, "泽西成片暂时无法下载，将继续查询原任务", status="completed")
    # httpx normally logs the full request URL at INFO, including private signatures.
    logger = logging.getLogger("httpx")

    def hide_private_url(record: logging.LogRecord) -> bool:
        return str(url) not in record.getMessage()

    logger.addFilter(hide_private_url)
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        async with client.stream("GET", url, timeout=DOWNLOAD_TIMEOUT, follow_redirects=False) as response:
            if response.status_code in {401, 402, 403}:
                raise _error(model, response.status_code, {}, task_id)
            if response.status_code != 200:
                raise pending
            with temporary.open("wb") as handle:
                async for chunk in response.aiter_bytes(1024 * 1024):
                    handle.write(chunk)
        if not is_mp4(temporary):
            raise pending
        temporary.replace(destination)
        return destination
    except (httpx.HTTPError, httpx.InvalidURL, OSError):
        raise pending from None
    finally:
        logger.removeFilter(hide_private_url)
        temporary.unlink(missing_ok=True)


def _record_usage(shot: Any, task: dict, model: str, resolution: str, has_input_video: bool) -> None:
    # The download can fail after settlement. Later GETs may omit part or
    # all of the original receipt, so retain confirmed values for this ID.
    raw = dict(getattr(shot, "providerUsage", None) or {})
    if isinstance(task.get("usage"), dict):
        raw.update(task["usage"])
    usage = {}
    for name in ("completion_tokens", "total_tokens"):
        number = raw.get(name)
        if type(number) is int and 0 <= number <= 9007199254740991:
            usage[name] = number
    for name in ("input_video_duration", "output_video_duration", "billing_seconds", "duration"):
        number = raw.get(name)
        if type(number) in (int, float) and 0 <= number <= 9007199254740991:
            usage[name] = number
    served = raw.get("served_model")
    if isinstance(served, str) and "zexi_" + served in ZEXI_MODELS:
        usage["served_model"] = served
    tokens = usage.get("completion_tokens", usage.get("total_tokens"))
    shot.providerTokens = tokens
    shot.providerUsage = usage or None
    shot.providerCostYuan = None
    # The same pricing function can also quote unsubmitted tasks. Never let
    # that estimation path write an amount into a completed task's receipt.
    unit = ZEXI_PRICING[model]["unit"]
    seconds = usage.get("input_video_duration", 0)
    if unit == "token":
        if tokens is None:
            return
        if tokens == 0:
            shot.providerCostYuan = 0.0
            return
    elif unit in {"second", "combined"}:
        billed = usage.get("billing_seconds", usage.get("duration"))
        if billed is not None:
            usage = {**usage, "billing_seconds": billed}
        elif not usage.get("output_video_duration"):
            return
        elif unit == "combined" and has_input_video and "input_video_duration" not in usage:
            return
    if unit in {"token", "second"}:
        # These prices use a binary reference tier, never the input duration.
        seconds = int(has_input_video or seconds > 0)
    try:
        cost = zexi_cost_yuan(model, resolution, task.get("ratio") or "16:9", getattr(shot, "duration", 5),
                              input_video_seconds=seconds, usage=usage)
        shot.providerCostYuan = round(cost, 6) if math.isfinite(cost) else None
    except (ValueError, KeyError, ArithmeticError, TypeError):
        shot.providerCostYuan = None


async def wait_for_zexi_task(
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
    _model_id(model)
    if not TASK_ID.fullmatch(task_id):
        raise ExternalProviderError("泽西任务编号无效", code="InvalidTaskId")
    deadline = time.monotonic() + max(float(timeout_seconds), 0.0)
    last_status = None
    headers = poll_headers(shot, "zexi", task_id, lambda: _headers(model))
    async with httpx.AsyncClient(headers=headers, timeout=API_TIMEOUT, follow_redirects=False) as client:
        while True:
            try:
                response = await client.get(f"{VIDEOS}/{task_id}")
            except (httpx.HTTPError, httpx.InvalidURL):
                raise ExternalTaskPending(task_id, "泽西任务查询暂时异常，将继续查询原任务") from None
            status_code = response.status_code
            task = _payload(response)
            if not response.is_success:
                raise ExternalTaskPending(task_id, "泽西任务查询暂时异常，将继续查询原任务")
            if any(receipt != task_id for receipt in _receipt_fields(task)):
                raise ExternalTaskPending(task_id, "泽西回执编号不匹配，将继续查询原任务")
            status = str(task.get("status") or "").lower()
            if status not in PENDING | FAILED | {"completed", "succeeded"}:
                raise ExternalTaskPending(task_id, "泽西任务状态待确认，将继续查询原任务")
            if status in {"completed", "succeeded"}:
                _record_usage(shot, task, model, resolution, has_input_video)
            if status != last_status and on_update:
                await on_update(JimengCliTaskUpdate(submit_id=task_id, status=status))
            last_status = status
            if status in FAILED:
                raise _error(model, status_code, task, task_id)
            if status in {"completed", "succeeded"}:
                content = task.get("content") if isinstance(task.get("content"), dict) else {}
                url = _media_url(task_id, task.get("video_url") or content.get("video_url"))
                video = await _download(client, model, task_id, url, output_dir)
                return JimengCliResult(video_url=str(video), files=[str(video)], submit_id=task_id, media_type="video")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ExternalTaskPending(task_id, "泽西视频仍在生成，将继续查询原任务", status=status)
            await asyncio.sleep(min(POLL_INTERVAL_SECONDS, remaining))


async def generate_zexi_media(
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
    on_submit: Optional[Callable[[str], Awaitable[Any]]] = None,
    on_update: Optional[Callable[[JimengCliTaskUpdate], Awaitable[Any]]] = None,
    timeout_seconds: float = 1800,
    before_submit: Optional[Callable[[], Awaitable[Any]]] = None,
) -> JimengCliResult:
    model = run.jimengModel
    resolution = run.resolution or "720p"
    ratio = run.ratio or "16:9"
    videos = list(video_paths)
    video_ids = getattr(run, "videoIds", None) or []
    task_id = (getattr(shot, "externalTaskId", None) or "").strip()
    if not task_id:
        if getattr(shot, "externalSubmissionUncertain", False):
            raise JimengCliSubmissionUncertain(UNCERTAIN)
        body = await asyncio.to_thread(
            build_zexi_request_body, model=model, task_type=task_type, prompt=scene.prompt,
            resolution=resolution, ratio=ratio, duration=scene.duration or run.duration or 5,
            image_paths=image_paths, video_paths=videos, audio_paths=audio_paths, image_labels=image_labels,
        )
        # Journal the in-flight request before network I/O. A restart while
        # waiting for a receipt must never trigger a second billable POST.
        headers = submission_headers(shot, "zexi", _headers(model))
        if before_submit:
            await before_submit()
        try:
            task_id = await _create_task(model, body, headers)
        except ExternalProviderError:
            shot.externalSubmissionUncertain = False
            raise
        shot.externalSubmissionUncertain = False
        shot.externalTaskId = task_id
        shot.providerUsage = shot.providerCostYuan = shot.providerTokens = None
        if on_submit:
            await on_submit(task_id)
    return await wait_for_zexi_task(
        task_id, model=model, resolution=resolution, has_input_video=bool(videos or video_ids),
        output_dir=output_dir, shot=shot, on_update=on_update, timeout_seconds=timeout_seconds,
    )
