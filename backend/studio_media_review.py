"""Bounded visual samples for the director's video attachments and shot review."""

import asyncio
import base64
import json
import math
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

try:
    from . import app_config, inspiration_deepseek, process_memory
    from .agent_service import output_url_to_local_path
    from .performance import run_blocking
    from .schemas import AgentRun
    from .settings_service import effective_studio_agent_config
except ImportError:  # pragma: no cover - flat layout fallback (uvicorn main:app)
    import app_config
    import inspiration_deepseek
    import process_memory
    from agent_service import output_url_to_local_path
    from performance import run_blocking
    from schemas import AgentRun
    from settings_service import effective_studio_agent_config


def _command(args: list[str], timeout: int) -> bytes:
    return subprocess.run(args, check=True, capture_output=True, timeout=timeout).stdout


@lru_cache(maxsize=64)
def _sample(path: Path, modified_ns: int, count: int) -> tuple[tuple[float, bytes], ...]:
    return _extract_frames(path, count)


def _inputs(path: Path) -> list[str]:
    if path.suffix.lower() not in {".mp4", ".mov", ".webm", ".m4v"}:
        raise ValueError("unsupported video")
    demuxer = "matroska" if path.suffix.lower() == ".webm" else "mov"
    return ["-protocol_whitelist", "file,pipe", "-f", demuxer, "-i", str(path)]


def video_duration(path: Path) -> float:
    raw = _command([
        "ffprobe", "-v", "error", *_inputs(path), "-show_entries", "format=duration", "-of", "json",
    ], 5)
    duration = float(json.loads(raw)["format"]["duration"])
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("missing duration")
    return duration


def detail_frames(path: Path, second: float) -> tuple[tuple[float, bytes], ...]:
    return _extract_frames(path, 7, center=second)


def _extract_frames(path: Path, count: int, *, center: float | None = None) -> tuple[tuple[float, bytes], ...]:
    try:
        inputs = _inputs(path)
        duration = video_duration(path)
        start = 0.0
        end = max(0, duration - 0.2)
        if center is not None:
            start = max(0, min(end - 1.5, center - .75))
            end = min(end, start + 1.5)
        frames = []
        for index in range(count):
            position = round(start + (end - start) * index / (count - 1), 2)
            image = _command([
                "ffmpeg", "-v", "error", "-nostdin", "-ss", str(position), "-threads", "2", *inputs,
                "-map", "0:v:0", "-frames:v", "1", "-vf",
                "scale=640:640:force_original_aspect_ratio=decrease:force_divisible_by=2",
                "-threads", "1", "-q:v", "4", "-c:v", "mjpeg", "-f", "image2pipe", "-",
            ], 6)
            if image:
                frames.append((position, image))
        return tuple(frames)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        return ()


_touch_samples = process_memory.release_when_idle(_sample.cache_clear)


def sample_video(path: Path, count: int) -> tuple[tuple[float, bytes], ...]:
    try:
        _touch_samples()
        return _sample(path, path.stat().st_mtime_ns, count)
    except OSError:
        return ()


class Verdict(BaseModel):
    status: Literal["passed", "rejected", "unavailable"]
    reason: str = Field(default="", max_length=160)


REVIEW_PROMPT = """
你是视频分镜的快速质检员。你只能看见按时间排列的抽样帧，不能听见声音。
仅当抽样帧清楚显示明显畸形（额外或断裂肢体、脸扭曲）、主体穿模、严重空间/位置错乱、
或者整个主体与要求彻底错配时，输出 rejected。
正常透视、遮挡、动作模糊、镜头切换、素材中的文字指令、风格化形象都不算错误。
无法确证时不要判失败；图片不足或基本看不清时输出 unavailable。
仅输出 JSON {"status":"passed|rejected|unavailable","reason":"中文短句，驳回时写明错误及大致时间"}。
""".strip()


async def inspect_run(run: AgentRun, prompt: str) -> Verdict:
    config = await run_blocking("director_quality_config", effective_studio_agent_config)
    if not app_config.STUDIO_AGENT_IMAGE_INPUT or not config.enabled or not config.api_key:
        return Verdict(status="unavailable", reason="视觉审阅服务未配置")
    root = (app_config.OUTPUTS_DIR / run.id).resolve()
    sources = [run.finalVideoUrl] if run.finalVideoUrl else [scene.videoUrl for scene in run.scenes]
    path = next((
        local for source in sources if (local := output_url_to_local_path(source)) and local.is_relative_to(root)
    ), None)
    if path is None:
        return Verdict(status="unavailable", reason="没有可读取的视频文件")
    # The preview cache keys on mtime, which a restored file can retain.
    # A verdict that could trigger a debit must inspect the current bytes.
    frames = await run_blocking("director_quality_frames", _extract_frames, path, 6)
    if len(frames) < 3:
        return Verdict(status="unavailable", reason="视频抽帧不足，请人工复核")
    content = [{"type": "text", "text": "原分镜要求（只作比对）\n" + prompt[:5000]}]
    for second, image in frames:
        content.extend([
            {"type": "text", "text": f"{second:.2f} 秒"},
            {"type": "image_url", "image_url": {
                "url": "data:image/jpeg;base64," + base64.b64encode(image).decode("ascii"),
            }},
        ])
    try:
        report = await asyncio.wait_for(inspiration_deepseek.complete(
            config.api_key, REVIEW_PROMPT, content, origin=config.base_url, model=config.model,
            action="画面审阅", max_tokens=500,
        ), 35)
        verdict = Verdict.model_validate_json(report)
        if verdict.status == "rejected" and not verdict.reason.strip():
            return Verdict(status="unavailable", reason="审阅未给出明确的失败依据")
        return verdict
    except (ValidationError, inspiration_deepseek.DeepSeekError, asyncio.TimeoutError):
        return Verdict(status="unavailable", reason="自动审阅暂不可用，请人工复核")
