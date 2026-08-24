"""Official Dreamina CLI capability matrix and request validation.

Single source of truth for the model x parameter combinations accepted by the
official ``dreamina`` CLI. The tables below mirror the official Feishu guide
(update log through v1.4.17 / 2026-08-18) and the built-in ``dreamina
<command> -h`` output of build 673dd28 (2026-08-17):

- Image generation requires an explicit ``--resolution_type``; video
  generation requires an explicit ``--video_resolution``.
- ``text2image`` / ``image2image`` accept paired ``--width``/``--height``
  (mutually exclusive with ``--ratio``) and ``--generate_num`` 1-10.
- Seedream 5.0 Pro supports 1.5k and no longer supports 1k.
- Seedance 2.5 is available on text2video / image2video / frames2video /
  multimodal2video with 480p/720p/1080p and 4-30 second durations; multimodal
  reference audio/video may be 2-30 seconds and audio-only input is allowed.
- seedance2.0_vip supports 4k video output.
- ``multiframe2video`` accepts ``--video_resolution`` 720p or 1080p and
  per-segment transition durations of 1-8 seconds (total >= 2 seconds).
"""
from dataclasses import dataclass, field, replace
from typing import Optional


class CapabilityError(ValueError):
    """A request violates the official Dreamina model/parameter matrix."""


IMAGE_TASK_TYPES = ("text2image", "image2image", "image_upscale")
VIDEO_TASK_TYPES = (
    "text2video",
    "image2video",
    "frames2video",
    "multimodal2video",
    "multiframe2video",
)
TASK_TYPES = IMAGE_TASK_TYPES + VIDEO_TASK_TYPES

TASK_TYPE_LABELS = {
    "text2image": "文生图",
    "image2image": "图生图",
    "image_upscale": "图片放大",
    "text2video": "文生视频",
    "image2video": "图生视频",
    "frames2video": "首尾帧",
    "multimodal2video": "全能参考",
    "multiframe2video": "智能多帧",
}

IMAGE_RATIOS = ("21:9", "16:9", "3:2", "4:3", "1:1", "3:4", "2:3", "9:16")
VIDEO_RATIOS = ("1:1", "3:4", "16:9", "4:3", "9:16", "21:9")

# resolution_type support per image model (official help, v1.4.17).
TEXT2IMAGE_RESOLUTIONS = {
    "3.0": ("1k", "2k"),
    "3.1": ("1k", "2k"),
    "4.0": ("2k", "4k"),
    "4.1": ("2k", "4k"),
    "4.5": ("2k", "4k"),
    "4.6": ("2k", "4k"),
    "4.7": ("2k", "4k"),
    "5.0": ("2k", "4k"),
    "5.0Pro": ("1.5k", "2k", "4k"),
}
IMAGE2IMAGE_RESOLUTIONS = {
    model: resolutions
    for model, resolutions in TEXT2IMAGE_RESOLUTIONS.items()
    if model not in {"3.0", "3.1"}
}
IMAGE_UPSCALE_RESOLUTIONS = ("2k", "4k", "8k")

# Custom width/height limits per resolution_type (official help, v1.4.17).
CUSTOM_SIZE_LIMITS = {
    "1k": {"min_side": 512, "max_side": 2016, "max_pixels": 1_763_584},
    "1.5k": {"min_side": 972, "max_side": 2268, "max_pixels": 2_359_296},
    "2k": {"min_side": 768, "max_side": 3072, "max_pixels": 4_194_304},
    "4k": {"min_side": 1536, "max_side": 6240, "max_pixels": 16_777_216},
}

# video_resolution support per video model (official help, v1.4.17).
_SEEDANCE_25_RESOLUTIONS = ("480p", "720p", "1080p")
_SEEDANCE_20_VIP_RESOLUTIONS = ("720p", "1080p", "4k")
_DEFAULT_VIDEO_RESOLUTIONS = ("720p",)


def _video_resolutions(model: str) -> tuple[str, ...]:
    if model == "seedance2.5":
        return _SEEDANCE_25_RESOLUTIONS
    if model == "seedance2.0_vip":
        return _SEEDANCE_20_VIP_RESOLUTIONS
    return _DEFAULT_VIDEO_RESOLUTIONS


# duration ranges in seconds per video model (official help, v1.4.17).
_SEEDANCE_20_FAMILY = (
    "seedance2.0",
    "seedance2.0fast",
    "seedance2.0_vip",
    "seedance2.0fast_vip",
    "seedance2.0mini",
)
TEXT2VIDEO_MODELS = {
    model: {"resolutions": _video_resolutions(model), "duration": (4, 15)}
    for model in _SEEDANCE_20_FAMILY
}
TEXT2VIDEO_MODELS["seedance2.5"] = {
    "resolutions": _SEEDANCE_25_RESOLUTIONS,
    "duration": (4, 30),
}

IMAGE2VIDEO_MODELS = {
    "seedance1.0fast": {"resolutions": _DEFAULT_VIDEO_RESOLUTIONS, "duration": (5, 10)},
    "seedance1.5pro": {"resolutions": _DEFAULT_VIDEO_RESOLUTIONS, "duration": (5, 12)},
    **TEXT2VIDEO_MODELS,
}

FRAMES2VIDEO_MODELS = {
    "seedance1.5pro": {"resolutions": _DEFAULT_VIDEO_RESOLUTIONS, "duration": (5, 12)},
    **TEXT2VIDEO_MODELS,
}

MULTIMODAL2VIDEO_MODELS = dict(TEXT2VIDEO_MODELS)

# Reference input limits for multimodal2video (official help, v1.4.17).
MULTIMODAL_REFERENCE_LIMITS = {
    "seedance2.5": {
        "image": 30,
        "video": 10,
        "audio": 10,
        "total": 50,
        "requires_visual": False,
        "media_duration": (2, 30),
    },
    "default": {
        "image": 9,
        "video": 3,
        "audio": 3,
        "total": 12,
        "requires_visual": True,
        "media_duration": (2, 15),
    },
}

MULTIFRAME_RESOLUTIONS = ("720p", "1080p")
MULTIFRAME_IMAGE_RANGE = (2, 20)
MULTIFRAME_SEGMENT_DURATION_RANGE = (1.0, 8.0)
MULTIFRAME_MIN_TOTAL_DURATION = 2.0
MULTIFRAME_DEFAULT_SEGMENT_DURATION = 3.0

DEFAULT_MODELS = {
    "text2image": "5.0",
    "image2image": "5.0",
    "image_upscale": "",
    "text2video": "seedance2.0fast",
    "image2video": "seedance2.0_vip",
    "frames2video": "seedance2.0_vip",
    "multimodal2video": "seedance2.0_vip",
    "multiframe2video": "",
}

# Tasks whose ratio is inferred from the input image(s); --ratio must not be
# passed for these commands.
RATIO_INFERRED_TASKS = {"image2video", "frames2video", "multiframe2video"}

IMAGE2IMAGE_INPUT_RANGE = (1, 10)
GENERATE_NUM_RANGE = (1, 10)


@dataclass(frozen=True)
class GenerationRequest:
    """A normalized official-CLI generation request candidate."""

    task_type: str
    prompt: str = ""
    model: str = ""
    ratio: str = ""
    resolution: str = ""
    duration: Optional[int] = None
    generate_num: int = 1
    width: Optional[int] = None
    height: Optional[int] = None
    image_count: int = 0
    video_count: int = 0
    audio_count: int = 0
    transition_prompts: tuple[str, ...] = ()
    transition_durations: tuple[float, ...] = ()


def task_media_kind(task_type: str) -> str:
    return "image" if task_type in IMAGE_TASK_TYPES else "video"


def task_models(task_type: str) -> tuple[str, ...]:
    if task_type == "text2image":
        return tuple(TEXT2IMAGE_RESOLUTIONS)
    if task_type == "image2image":
        return tuple(IMAGE2IMAGE_RESOLUTIONS)
    if task_type == "text2video":
        return tuple(TEXT2VIDEO_MODELS)
    if task_type == "image2video":
        return tuple(IMAGE2VIDEO_MODELS)
    if task_type == "frames2video":
        return tuple(FRAMES2VIDEO_MODELS)
    if task_type == "multimodal2video":
        return tuple(MULTIMODAL2VIDEO_MODELS)
    return ()


def task_ratios(task_type: str) -> tuple[str, ...]:
    if task_type in {"text2image", "image2image"}:
        return IMAGE_RATIOS
    if task_type in {"text2video", "multimodal2video"}:
        return VIDEO_RATIOS
    return ()


def task_resolutions(task_type: str, model: str = "") -> tuple[str, ...]:
    normalized_model = model or DEFAULT_MODELS.get(task_type, "")
    if task_type == "text2image":
        return TEXT2IMAGE_RESOLUTIONS.get(normalized_model, ())
    if task_type == "image2image":
        return IMAGE2IMAGE_RESOLUTIONS.get(normalized_model, ())
    if task_type == "image_upscale":
        return IMAGE_UPSCALE_RESOLUTIONS
    if task_type == "multiframe2video":
        return MULTIFRAME_RESOLUTIONS
    if task_type == "text2video":
        spec = TEXT2VIDEO_MODELS.get(normalized_model)
    elif task_type == "image2video":
        spec = IMAGE2VIDEO_MODELS.get(normalized_model)
    elif task_type == "frames2video":
        spec = FRAMES2VIDEO_MODELS.get(normalized_model)
    elif task_type == "multimodal2video":
        spec = MULTIMODAL2VIDEO_MODELS.get(normalized_model)
    else:
        spec = None
    return tuple(spec["resolutions"]) if spec else ()


def task_duration_range(task_type: str, model: str = "") -> Optional[tuple[int, int]]:
    normalized_model = model or DEFAULT_MODELS.get(task_type, "")
    specs = {
        "text2video": TEXT2VIDEO_MODELS,
        "image2video": IMAGE2VIDEO_MODELS,
        "frames2video": FRAMES2VIDEO_MODELS,
        "multimodal2video": MULTIMODAL2VIDEO_MODELS,
    }.get(task_type)
    if not specs:
        return None
    spec = specs.get(normalized_model)
    return tuple(spec["duration"]) if spec else None


def multimodal_reference_limits(model: str) -> dict:
    return MULTIMODAL_REFERENCE_LIMITS.get(
        model,
        MULTIMODAL_REFERENCE_LIMITS["default"],
    )


def image_input_range(task_type: str, model: str = "") -> tuple[int, int]:
    """Allowed number of input images per task type (inclusive range)."""
    if task_type == "image2image":
        return IMAGE2IMAGE_INPUT_RANGE
    if task_type in {"image_upscale", "image2video"}:
        return (1, 1)
    if task_type == "frames2video":
        return (2, 2)
    if task_type == "multiframe2video":
        return MULTIFRAME_IMAGE_RANGE
    if task_type == "multimodal2video":
        limits = multimodal_reference_limits(model or DEFAULT_MODELS[task_type])
        return (0, limits["image"])
    return (0, 0)


def _validate_custom_size(request: GenerationRequest) -> None:
    if request.width is None and request.height is None:
        return
    if request.task_type not in {"text2image", "image2image"}:
        raise CapabilityError("仅文生图 / 图生图支持自定义宽高")
    if request.width is None or request.height is None:
        raise CapabilityError("自定义宽高必须同时提供 width 与 height")
    if request.ratio:
        raise CapabilityError("自定义宽高与画幅 ratio 不能同时使用")
    if request.width <= 0 or request.height <= 0:
        raise CapabilityError("自定义宽高必须为正整数")
    if request.task_type == "text2image" and request.model in {"3.0", "3.1"}:
        if request.resolution != "2k":
            raise CapabilityError("3.0 / 3.1 模型使用自定义宽高时分辨率必须为 2k")
    limits = CUSTOM_SIZE_LIMITS.get(request.resolution)
    if not limits:
        raise CapabilityError(f"分辨率 {request.resolution} 不支持自定义宽高")
    for side_name, side in (("宽度", request.width), ("高度", request.height)):
        if not limits["min_side"] <= side <= limits["max_side"]:
            raise CapabilityError(
                f"{request.resolution} 分辨率的{side_name}必须在 "
                f"{limits['min_side']}-{limits['max_side']} 像素之间"
            )
    if request.width * request.height > limits["max_pixels"]:
        raise CapabilityError(
            f"{request.resolution} 分辨率的总像素不能超过 {limits['max_pixels']}"
        )


def _validate_media_counts(request: GenerationRequest) -> None:
    task_type = request.task_type
    if task_type == "multimodal2video":
        limits = multimodal_reference_limits(request.model)
        if request.image_count > limits["image"]:
            raise CapabilityError(f"全能参考最多上传 {limits['image']} 张图片")
        if request.video_count > limits["video"]:
            raise CapabilityError(f"全能参考最多上传 {limits['video']} 个视频")
        if request.audio_count > limits["audio"]:
            raise CapabilityError(f"全能参考最多上传 {limits['audio']} 个音频")
        total = request.image_count + request.video_count + request.audio_count
        if total > limits["total"]:
            raise CapabilityError(f"全能参考素材总数不能超过 {limits['total']} 个")
        if total == 0:
            raise CapabilityError("全能参考至少需要上传一个参考素材")
        if limits["requires_visual"] and request.image_count + request.video_count == 0:
            raise CapabilityError("当前模型的全能参考至少需要一张图片或一个视频")
        return

    if request.video_count or request.audio_count:
        raise CapabilityError("该任务类型不支持上传视频或音频素材")

    minimum, maximum = image_input_range(task_type, request.model)
    if request.image_count < minimum:
        if task_type == "frames2video":
            raise CapabilityError("首尾帧任务需要上传首帧与尾帧两张图片")
        if task_type == "multiframe2video":
            raise CapabilityError("智能多帧至少需要上传 2 张图片")
        raise CapabilityError("该任务缺少必需的输入图片")
    if request.image_count > maximum:
        if maximum == 0:
            raise CapabilityError("该任务类型不支持上传图片素材")
        raise CapabilityError(f"该任务最多上传 {maximum} 张图片")


def _validate_multiframe(request: GenerationRequest) -> GenerationRequest:
    image_count = request.image_count
    low, high = MULTIFRAME_IMAGE_RANGE
    if not low <= image_count <= high:
        raise CapabilityError("智能多帧需要 2-20 张图片")
    if request.resolution not in MULTIFRAME_RESOLUTIONS:
        raise CapabilityError("智能多帧分辨率仅支持 720p 或 1080p")

    segment_count = image_count - 1
    durations = list(request.transition_durations)
    if not durations:
        durations = [MULTIFRAME_DEFAULT_SEGMENT_DURATION] * segment_count
    if image_count == 2 and len(durations) == 1:
        pass
    elif len(durations) != segment_count:
        raise CapabilityError(f"{image_count} 张图片需要提供 {segment_count} 段转场时长")
    minimum, maximum = MULTIFRAME_SEGMENT_DURATION_RANGE
    for value in durations:
        if not minimum <= float(value) <= maximum:
            raise CapabilityError("每段转场时长必须在 1-8 秒之间")
    if sum(float(value) for value in durations) < MULTIFRAME_MIN_TOTAL_DURATION:
        raise CapabilityError("智能多帧总时长必须不少于 2 秒")

    if image_count == 2:
        if not request.prompt.strip():
            raise CapabilityError("两张图片的智能多帧需要填写提示词")
    else:
        prompts = [prompt.strip() for prompt in request.transition_prompts]
        if len(prompts) != segment_count or any(not prompt for prompt in prompts):
            raise CapabilityError(
                f"{image_count} 张图片需要提供 {segment_count} 条转场提示词"
            )
    return replace(request, transition_durations=tuple(float(value) for value in durations))


def validate_generation_request_params(request: GenerationRequest) -> GenerationRequest:
    """Validate and normalize a request against the official capability matrix.

    Returns a normalized copy (default model / resolution / ignored ratio
    applied). Raises :class:`CapabilityError` for any illegal combination.
    """
    task_type = request.task_type
    if task_type not in TASK_TYPES:
        raise CapabilityError(f"不支持的任务类型：{task_type or '未指定'}")

    model = (request.model or "").strip() or DEFAULT_MODELS[task_type]
    supported_models = task_models(task_type)
    if supported_models and model not in supported_models:
        raise CapabilityError(
            f"{TASK_TYPE_LABELS[task_type]}不支持模型 {model or '未指定'}"
        )
    if not supported_models:
        model = ""

    ratio = (request.ratio or "").strip()
    if task_type in RATIO_INFERRED_TASKS or task_type == "image_upscale":
        # Official CLI infers ratio from the input image; never pass --ratio.
        ratio = ""
    else:
        allowed_ratios = task_ratios(task_type)
        if ratio and ratio not in allowed_ratios:
            raise CapabilityError(f"{TASK_TYPE_LABELS[task_type]}不支持画幅 {ratio}")

    resolution = (request.resolution or "").strip()
    if not resolution:
        raise CapabilityError("必须显式选择生成分辨率")
    allowed_resolutions = task_resolutions(task_type, model)
    if resolution not in allowed_resolutions:
        if model:
            raise CapabilityError(
                f"{TASK_TYPE_LABELS[task_type]}模型 {model} 不支持分辨率 {resolution}"
            )
        raise CapabilityError(
            f"{TASK_TYPE_LABELS[task_type]}不支持分辨率 {resolution}"
        )

    generate_num = int(request.generate_num or 1)
    if task_type in {"text2image", "image2image"}:
        low, high = GENERATE_NUM_RANGE
        if not low <= generate_num <= high:
            raise CapabilityError("生成张数必须在 1-10 之间")
    elif generate_num != 1:
        raise CapabilityError("该任务类型不支持一次生成多个结果")

    normalized = replace(
        request,
        model=model,
        ratio=ratio,
        resolution=resolution,
        generate_num=generate_num,
    )
    _validate_custom_size(normalized)
    _validate_media_counts(normalized)

    duration = normalized.duration
    if task_type == "multiframe2video":
        normalized = _validate_multiframe(normalized)
    else:
        duration_range = task_duration_range(task_type, model)
        if duration_range:
            if duration is None:
                duration = 5
            minimum, maximum = duration_range
            if not minimum <= int(duration) <= maximum:
                raise CapabilityError(
                    f"模型 {model} 的视频时长必须在 {minimum}-{maximum} 秒之间"
                )
            normalized = replace(normalized, duration=int(duration))

    prompt_required = task_type in {"text2image", "text2video", "image2video"} or (
        task_type == "image2image"
    )
    if prompt_required and not normalized.prompt.strip():
        raise CapabilityError("请先填写生成提示词")

    return normalized


def multiframe_total_duration(request: GenerationRequest) -> float:
    """Total video duration for a validated multiframe request."""
    if request.transition_durations:
        return float(sum(request.transition_durations))
    return MULTIFRAME_DEFAULT_SEGMENT_DURATION * max(request.image_count - 1, 1)
