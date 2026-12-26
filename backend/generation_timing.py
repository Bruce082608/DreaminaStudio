"""Expected generation time per model and the time-based progress curve.

Neither the official CLIs nor the per-video APIs report a percentage while a
task is generating, so the progress bar is simulated from how long the model
usually takes. ``BASE_SECONDS`` is the time from the start of generation to the
delivered result, measured on production at the cheapest setting of each
model (see README「生成进度条」). Larger outputs are scaled with
``RESOLUTION_FACTORS`` and ``DURATION_SECONDS_PER_SECOND``.

The curve is mirrored in ``src/utils/generationProgress.js`` so the browser can
animate between polls; ``test_generation_timing.py`` and
``generationProgress.test.js`` check the same sample points.
"""
from __future__ import annotations

import math
import time
from typing import Optional

try:
    from .dreamina_capabilities import COMFYUI_PROVIDER, provider_for_model
except ImportError:  # pragma: no cover - executed when run from backend/
    from dreamina_capabilities import COMFYUI_PROVIDER, provider_for_model

# Seconds from generation start to delivered result at the cheapest setting.
# Measured 2026-11-15 on production unless noted.
BASE_SECONDS = {
    # jimeng-novel lane, 480p / 4 s (HappyHorse 720p / 3 s)
    "novel_seedance2.5": 187,
    "novel_seedance2.5_flash": 136,
    "novel_seedance2.5_draft": 193,
    "novel_seedance2.0_vip": 211,
    "novel_seedance2.0fast_vip": 208,  # 243 s at 480p and 174 s at 720p
    "novel_seedance2.0mini": 235,
    "novel_wan3.0": 142,
    "novel_happyhorse1.1": 150,
    "novel_video_upscale": 95,  # 480p 4 s source to 720p, fast version
    "novel_seedance2.5_final": 280,  # not measured (≈390 credits): 2.5 scaled to 1080p
    # MiniMax: H3 768P / 4 s, Highspeed and Lite 480P / 4 s, Max 480P / 5 s
    "minimax_h3": 109,
    "minimax_h3_highspeed": 47,
    "minimax_h3_lite": 30,
    "minimax_h3_max": 16,
    # dreamina lane (no longer listed): medians of production history, 720p / 5 s
    "seedance2.0fast_vip": 250,
    "seedance2.0mini": 170,
    # Images, one per request; image-to-image takes about as long as text-to-image
    "4.6": 50,
    "4.7": 50,
    "5.0": 64,
    "5.0Pro": 90,
    "5.5": 103,
    # Model-less tasks: multiframe 2 images / 2 s / 720p; upscale one image to 2k
    # (most of the 641 s was spent queued upstream as "querying")
    "multiframe2video": 105,
    "image_upscale": 600,
}

# Fallbacks for models without a measurement (disabled lanes, new models).
DEFAULT_VIDEO_SECONDS = 240
DEFAULT_IMAGE_SECONDS = 70

# The measured setting per model; outputs above it take longer.
BASE_RESOLUTION = {
    "novel_happyhorse1.1": "720p", "minimax_h3": "768p", "multiframe2video": "720p",
    "seedance2.0fast_vip": "720p", "seedance2.0mini": "720p",
    "novel_video_upscale": "720p", "novel_seedance2.5_final": "1080p",
    "novel_kling4.5": "1080p", "novel_kling4.5_final": "1080p", "novel_kling4.0": "720p",
}
BASE_DURATION = {
    "novel_happyhorse1.1": 3, "minimax_h3_max": 5, "multiframe2video": 2,
    "seedance2.0fast_vip": 5, "seedance2.0mini": 5,
}
# 480p and 720p measured the same within noise (Fast VIP: 243 s vs 174 s);
# 1080p and above are not measured and assumed somewhat slower.
RESOLUTION_FACTORS = {
    "480p": 1.0, "720p": 1.0, "768p": 1.0, "1080p": 1.25, "2k": 1.4, "4k": 1.8,
}
IMAGE_RESOLUTION_FACTORS = {"1k": 0.9, "1.5k": 1.0, "2k": 1.0, "4k": 1.3, "8k": 1.6}
DURATION_SECONDS_PER_SECOND = 0.02  # Fast VIP 480p: 4 s 243 s, 12 s 290 s
EXTRA_IMAGE_FACTOR = 0.05  # +5 % per additional image in one request

MIN_EXPECTED_SECONDS = 10
MAX_EXPECTED_SECONDS = 3600

# Curve: 5 % at the start, 90 % at the expected time, then an exponential
# tail towards 99 % so a slow task keeps moving without ever claiming done.
START_PERCENT = 5.0
EXPECTED_PERCENT = 90.0
MAX_PERCENT = 99.0
TAIL_TIME_CONSTANT = 0.5  # in units of the expected time
QUEUED_PERCENT = 2

_TAIL_SLOPE = (MAX_PERCENT - EXPECTED_PERCENT) / TAIL_TIME_CONSTANT
# Speed falls linearly so the curve meets the tail with the same slope.
_LINEAR = 2 * (EXPECTED_PERCENT - START_PERCENT) - _TAIL_SLOPE
_QUADRATIC = (_TAIL_SLOPE - _LINEAR) / 2


def simulated_progress(elapsed_seconds: float, expected_seconds: float) -> float:
    """Progress in percent after ``elapsed_seconds`` of an ``expected_seconds`` task."""
    if expected_seconds <= 0:
        return START_PERCENT
    x = max(float(elapsed_seconds), 0.0) / float(expected_seconds)
    if x <= 1:
        value = START_PERCENT + _LINEAR * x + _QUADRATIC * x * x
    else:
        value = EXPECTED_PERCENT + (MAX_PERCENT - EXPECTED_PERCENT) * (
            1 - math.exp(-(x - 1) / TAIL_TIME_CONSTANT)
        )
    return min(value, MAX_PERCENT)


def _model_key(task_type: str, model: str) -> str:
    if task_type in ("multiframe2video", "image_upscale"):
        return task_type
    return model or task_type


def expected_generation_seconds(
    task_type: str,
    model: str,
    resolution: str = "",
    duration: float = 0,
    generate_num: int = 1,
    media_type: str = "video",
) -> int:
    key = _model_key(task_type or "", model or "")
    is_image = media_type == "image"
    base = BASE_SECONDS.get(key, DEFAULT_IMAGE_SECONDS if is_image else DEFAULT_VIDEO_SECONDS)
    factor = 1.0
    resolution = (resolution or "").lower()
    if is_image:
        factor *= IMAGE_RESOLUTION_FACTORS.get(resolution, 1.0)
        factor *= 1 + EXTRA_IMAGE_FACTOR * max(int(generate_num or 1) - 1, 0)
    else:
        base_resolution = BASE_RESOLUTION.get(key, "480p")
        factor *= RESOLUTION_FACTORS.get(resolution, 1.0) / RESOLUTION_FACTORS.get(base_resolution, 1.0)
        base_duration = BASE_DURATION.get(key, 4)
        extra_seconds = max(float(duration or 0) - base_duration, 0)
        factor *= 1 + DURATION_SECONDS_PER_SECOND * extra_seconds
    factor = max(factor, 0.5)
    return int(min(max(round(base * factor), MIN_EXPECTED_SECONDS), MAX_EXPECTED_SECONDS))


def expected_seconds_for_run(run) -> int:
    return expected_generation_seconds(
        run.taskType or ("multimodal2video" if run.imageIds else "text2video"),
        run.jimengModel or "",
        run.resolution or "",
        run.duration or 0,
        run.generateNum or 1,
        run.mediaType or "video",
    )


def uses_simulated_progress(run) -> bool:
    """The local ComfyUI worker reports real progress; everything else is simulated."""
    return provider_for_model(run.jimengModel) != COMFYUI_PROVIDER


def run_progress(run, now: Optional[float] = None) -> Optional[int]:
    """Simulated percentage for an active run, or None when it does not apply."""
    if not uses_simulated_progress(run):
        return None
    if run.status not in ("queued", "generating"):
        return None
    started = run.generationStartedAt
    if not started:
        return QUEUED_PERCENT
    expected = run.expectedGenerationSeconds or expected_seconds_for_run(run)
    elapsed = (time.time() if now is None else now) - float(started)
    return int(simulated_progress(elapsed, expected))


def display_progress(run, now: Optional[float] = None) -> int:
    """The percentage to show for ``run`` right now."""
    if run.stage == "result_ready":
        return int(run.progress or 0)
    simulated = run_progress(run, now)
    return int(run.progress or 0) if simulated is None else simulated
