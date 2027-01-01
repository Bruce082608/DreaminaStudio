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

try:
    from . import zexi_catalog
except ImportError:  # pragma: no cover - flat layout fallback
    import zexi_catalog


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
# Follow-up services on an existing video result (jimeng-novel only). They are
# created from a finished run, never from the creation form, so they stay out
# of TASK_TYPES and of the capability matrix exported to the front end.
FOLLOW_UP_TASK_TYPES = ("video_finalize", "video_upscale")

# Generation providers. Every model belongs to exactly one provider; models
# that are not listed below run on the Jimeng / Dreamina CLI account pool.
JIMENG_PROVIDER = "jimeng"
MINIMAX_PROVIDER = "minimax"
ARK_PROVIDER = "ark"
COMFYUI_PROVIDER = "comfyui"
ZEXI_PROVIDER = zexi_catalog.ZEXI_PROVIDER
ZEXI_VIDEO_MODELS = zexi_catalog.ZEXI_VIDEO_MODELS
# The official ``jimeng-novel`` CLI (即梦短剧 CLI). It runs on the same Jimeng
# account pool as ``dreamina`` but keeps its own login, canvas and task ids,
# and it is the only official CLI that still receives new models.
NOVEL_PROVIDER = "novel"

# Volcengine Ark Seedance 2.0 series, priced per video from the official
# token formula (see billing.ARK_TOKEN_PRICES_YUAN_PER_MILLION).
ARK_VIDEO_MODELS = (
    "ark_seedance2.0",
    "ark_seedance2.0_fast",
    "ark_seedance2.0_mini",
)
# MiniMax H3 series (official v2 video API), priced per video.
MINIMAX_VIDEO_MODELS = (
    "minimax_h3",
    "minimax_h3_highspeed",
    "minimax_h3_lite",
    "minimax_h3_max",
)
# The administrator's home-PC ComfyUI Wan2.2 workflow (admin-only).
LOCAL_VIDEO_MODELS = ("local_wan2.2",)

# jimeng-novel models: site model id -> CLI model key. Keys, parameters and
# limits below were read from ``jimeng-novel model list`` / ``model describe``
# of v1.0.6 on 2026-11-14 with a logged-in account. The third-party models
# (HappyWan, Kling, PixVerse; CLI 1.0.14 and later) were added on 2026-12-26:
# keys and resolutions come from the official CLI guide, the other limits are
# the conservative side of the vendors' published specs. Run
# ``python novel_catalog_check.py`` on the server to compare this table with
# the live catalog and to print the official quotes. Administrators can also
# add models from the live catalog at runtime (``novel_model_catalog.py``):
# ``register_novel_model`` then extends the tables of this module in place.
NOVEL_VIDEO_MODEL_KEYS = {
    "novel_seedance2.5": "Seedance_2.5",
    "novel_seedance2.5_flash": "Seedance_2.5_flash",
    "novel_seedance2.5_draft": "Seedance_2.5_draft",
    "novel_seedance2.0_vip": "seedance2.0_vision",
    "novel_seedance2.0fast_vip": "seedance2.0_fast_vision",
    "novel_seedance2.0mini": "Seedance_2.0_mini",
    "novel_wan3.0": "wan3.0",
    "novel_happyhorse1.1": "happyhorse-1.1",
    "novel_happywan": "happywan",
    "novel_happywan_prime": "happywan_prime",
    "novel_kling4.5": "kling_4.5_preview",
    "novel_kling4.5_draft": "kling_4.5_preview_draft",
    "novel_kling4.0": "kling_4.0",
    "novel_pixverse_v7": "pixverse_v7",
}
NOVEL_IMAGE_MODEL_KEYS = {
    # Seedream 5.5 only exists on jimeng-novel: the dreamina CLI is frozen.
    "5.5": "seedream_5.5",
}
# Live views: they include models registered after the import.
NOVEL_VIDEO_MODELS = NOVEL_VIDEO_MODEL_KEYS.keys()
NOVEL_IMAGE_MODELS = NOVEL_IMAGE_MODEL_KEYS.keys()
# Display names of models added at runtime; the built-in names live in the
# front ends. Published with the creation contract.
MODEL_LABELS: dict[str, str] = {}
# The 480p sample ("样片") model; a finished sample can be turned into the
# 1080p final video within seven days (``node finalize``).
NOVEL_DRAFT_MODEL = "novel_seedance2.5_draft"
# Pseudo models of the two follow-up services. They are never offered in the
# creation form: a finalize / upscale run is created from an existing result.
NOVEL_FINALIZE_MODEL = "novel_seedance2.5_final"
NOVEL_KLING_DRAFT_MODEL = "novel_kling4.5_draft"
NOVEL_KLING_FINALIZE_MODEL = "novel_kling4.5_final"
# Sample model -> pseudo model its 1080p final video is listed and priced as.
NOVEL_DRAFT_FINAL_MODELS = {
    NOVEL_DRAFT_MODEL: NOVEL_FINALIZE_MODEL,
    NOVEL_KLING_DRAFT_MODEL: NOVEL_KLING_FINALIZE_MODEL,
}
NOVEL_UPSCALE_MODEL = "novel_video_upscale"


def novel_service_models() -> tuple[str, ...]:
    """Pseudo models of the follow-up services (final videos and upscale)."""
    return (*NOVEL_DRAFT_FINAL_MODELS.values(), NOVEL_UPSCALE_MODEL)


MODEL_PROVIDERS = {
    **{model: MINIMAX_PROVIDER for model in MINIMAX_VIDEO_MODELS},
    **{model: ARK_PROVIDER for model in ARK_VIDEO_MODELS},
    **{model: COMFYUI_PROVIDER for model in LOCAL_VIDEO_MODELS},
    **{model: ZEXI_PROVIDER for model in ZEXI_VIDEO_MODELS},
    **{model: NOVEL_PROVIDER for model in NOVEL_VIDEO_MODELS},
    **{model: NOVEL_PROVIDER for model in NOVEL_IMAGE_MODELS},
    **{model: NOVEL_PROVIDER for model in novel_service_models()},
}
EXTERNAL_PROVIDERS = (MINIMAX_PROVIDER, ARK_PROVIDER, COMFYUI_PROVIDER, NOVEL_PROVIDER, ZEXI_PROVIDER)
# Providers quoted per video from the upstream price. jimeng-novel is not one
# of them: like the dreamina lane it is billed from the site's credit tables.
PER_VIDEO_PRICED_PROVIDERS = (MINIMAX_PROVIDER, ARK_PROVIDER, COMFYUI_PROVIDER, ZEXI_PROVIDER)
# Task types each external provider can execute.
PROVIDER_TASK_TYPES = {
    MINIMAX_PROVIDER: ("text2video", "image2video", "frames2video", "multimodal2video"),
    ARK_PROVIDER: ("text2video", "image2video", "frames2video", "multimodal2video"),
    COMFYUI_PROVIDER: ("text2video", "image2video"),
    ZEXI_PROVIDER: zexi_catalog.ZEXI_TASK_TYPES,
    NOVEL_PROVIDER: (
        "text2image", "image2image",
        "text2video", "image2video", "frames2video", "multimodal2video",
        "video_finalize", "video_upscale",
    ),
}
# Models that support fewer task types than their provider. The first two accept
# reference material only (``model describe``: no first / last frame usage);
# Kling 4.5 is the opposite (text or first / last frame, no references).
MODEL_TASK_TYPES = {
    **zexi_catalog.ZEXI_MODEL_TASK_TYPES,
    "novel_seedance2.0mini": ("text2video", "multimodal2video"),
    "novel_happyhorse1.1": ("text2video", "multimodal2video"),
    "novel_kling4.5": ("text2video", "image2video", "frames2video"),
    "novel_kling4.5_draft": ("text2video", "image2video", "frames2video"),
    "novel_pixverse_v7": ("text2video", "image2video", "multimodal2video"),
}


def provider_for_model(model: Optional[str]) -> str:
    return MODEL_PROVIDERS.get((model or "").strip(), JIMENG_PROVIDER)


def is_external_provider_model(model: Optional[str]) -> bool:
    return provider_for_model(model) != JIMENG_PROVIDER


def is_admin_only_model(model: Optional[str]) -> bool:
    return provider_for_model(model) == COMFYUI_PROVIDER


def is_per_video_priced_model(model: Optional[str]) -> bool:
    """Models quoted per video from upstream prices."""
    return provider_for_model(model) in PER_VIDEO_PRICED_PROVIDERS


def is_novel_model(model: Optional[str]) -> bool:
    return provider_for_model(model) == NOVEL_PROVIDER


def novel_model_key(model: str) -> str:
    """CLI model key (``--model``) of a jimeng-novel site model."""
    key = NOVEL_VIDEO_MODEL_KEYS.get(model) or NOVEL_IMAGE_MODEL_KEYS.get(model)
    if not key:
        raise CapabilityError(f"不支持的即梦短剧 CLI 模型：{model or '未指定'}")
    return key


# These models accept concurrent upstream submissions on the same account.
# Keep unknown and model-less video tasks on the conservative serial lane.
PARALLEL_VIDEO_MODELS = frozenset({
    "seedance2.0_vip",
    "seedance2.0fast_vip",
    "seedance2.0mini",
    "seedance2.5",
})


def generation_allows_parallel(task_type: str, model: str = "") -> bool:
    # External providers run on their own queues and never occupy the Jimeng
    # serial account slot or the per-user serial quota.
    if is_external_provider_model(model):
        return True
    return task_type in IMAGE_TASK_TYPES or (
        task_type in VIDEO_TASK_TYPES
        and task_type != "multiframe2video"
        and model in PARALLEL_VIDEO_MODELS
    )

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
FOLLOW_UP_TASK_TYPE_LABELS = {
    "video_finalize": "样片转正片",
    "video_upscale": "视频超分",
}

IMAGE_RATIOS = ("21:9", "16:9", "3:2", "4:3", "1:1", "3:4", "2:3", "9:16")
VIDEO_RATIOS = ("1:1", "3:4", "16:9", "4:3", "9:16", "21:9")
# Per-model image ratio overrides; models not listed use IMAGE_RATIOS.
# Seedream 5.5 on jimeng-novel has no 3:2 / 2:3.
MODEL_IMAGE_RATIOS = {
    "5.5": ("21:9", "16:9", "4:3", "1:1", "3:4", "9:16"),
}

# resolution_type support per image model (official help, v1.4.17).
TEXT2IMAGE_RESOLUTIONS = {
    "4.6": ("2k", "4k"),
    "4.7": ("2k", "4k"),
    "5.0": ("2k", "4k"),
    "5.0Pro": ("1.5k", "2k", "4k"),
    # Seedream 5.5 (on Jimeng since 2026-11-09) runs on the jimeng-novel
    # provider: the dreamina CLI is no longer iterated and will not get it.
    # Tiers follow the official jimeng-novel model table (1.5K / 2K).
    "5.5": ("1.5k", "2k"),
}
IMAGE2IMAGE_RESOLUTIONS = dict(TEXT2IMAGE_RESOLUTIONS)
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
# Ark Seedance 2.0 series (official API doc, 2026-11-11): 2.0 supports
# 480p-4K, Fast / Mini only 480p and 720p; all accept 4-15 second outputs.
TEXT2VIDEO_MODELS["ark_seedance2.0"] = {
    "resolutions": ("480p", "720p", "1080p", "4k"),
    "duration": (4, 15),
}
TEXT2VIDEO_MODELS["ark_seedance2.0_fast"] = {
    "resolutions": ("480p", "720p"),
    "duration": (4, 15),
}
TEXT2VIDEO_MODELS["ark_seedance2.0_mini"] = {
    "resolutions": ("480p", "720p"),
    "duration": (4, 15),
}
# MiniMax H3 series (official API doc): H3 768P / 2K, the others 480P / 768P;
# 4-15 seconds except H3-Max (5-15 seconds).
TEXT2VIDEO_MODELS["minimax_h3"] = {"resolutions": ("768p", "2k"), "duration": (4, 15)}
TEXT2VIDEO_MODELS["minimax_h3_highspeed"] = {"resolutions": ("480p", "768p"), "duration": (4, 15)}
TEXT2VIDEO_MODELS["minimax_h3_lite"] = {"resolutions": ("480p", "768p"), "duration": (4, 15)}
TEXT2VIDEO_MODELS["minimax_h3_max"] = {"resolutions": ("480p", "768p"), "duration": (5, 15)}
# jimeng-novel (``model describe``, v1.0.6, 2026-11-14). The CLI does not
# validate parameters locally, so this table is the only guard before a node
# is created. The sample model has one fixed 480p output and no resolution
# parameter; the site still records it as 480p.
TEXT2VIDEO_MODELS["novel_seedance2.5"] = {"resolutions": ("480p", "720p", "1080p", "4k"), "duration": (4, 30)}
TEXT2VIDEO_MODELS["novel_seedance2.5_flash"] = {"resolutions": ("480p", "720p"), "duration": (4, 30)}
TEXT2VIDEO_MODELS["novel_seedance2.5_draft"] = {"resolutions": ("480p",), "duration": (4, 30)}
TEXT2VIDEO_MODELS["novel_seedance2.0_vip"] = {"resolutions": ("480p", "720p", "1080p", "4k"), "duration": (4, 15)}
TEXT2VIDEO_MODELS["novel_seedance2.0fast_vip"] = {"resolutions": ("480p", "720p"), "duration": (4, 15)}
TEXT2VIDEO_MODELS["novel_seedance2.0mini"] = {"resolutions": ("480p", "720p"), "duration": (4, 15)}
TEXT2VIDEO_MODELS["novel_wan3.0"] = {"resolutions": ("480p", "720p", "1080p"), "duration": (4, 30)}
TEXT2VIDEO_MODELS["novel_happyhorse1.1"] = {"resolutions": ("720p", "1080p"), "duration": (3, 15)}
TEXT2VIDEO_MODELS["novel_happywan"] = {"resolutions": ("480p", "720p", "1080p"), "duration": (4, 45)}
TEXT2VIDEO_MODELS["novel_happywan_prime"] = {"resolutions": ("480p", "720p", "1080p"), "duration": (4, 45)}
TEXT2VIDEO_MODELS["novel_kling4.5"] = {"resolutions": ("1080p",), "duration": (3, 45)}
TEXT2VIDEO_MODELS["novel_kling4.5_draft"] = {"resolutions": ("480p",), "duration": (3, 45)}
TEXT2VIDEO_MODELS["novel_kling4.0"] = {"resolutions": ("720p", "1080p"), "duration": (3, 30)}
# PixVerse V7 makes up to 60 seconds, but everything above 30 is a beta.
TEXT2VIDEO_MODELS["novel_pixverse_v7"] = {"resolutions": ("480p", "720p", "1080p", "2k"), "duration": (4, 30)}
# Home-PC Wan2.2 workflow: 81 frames at 16 fps, 480p only.
TEXT2VIDEO_MODELS["local_wan2.2"] = {
    "resolutions": ("480p",),
    "duration": (5, 5),
}
TEXT2VIDEO_MODELS.update(zexi_catalog.ZEXI_VIDEO_SPECS)


def _models_for_task(task_type: str) -> dict:
    return {
        model: spec
        for model, spec in TEXT2VIDEO_MODELS.items()
        if task_type in MODEL_TASK_TYPES.get(
            model,
            PROVIDER_TASK_TYPES.get(provider_for_model(model), VIDEO_TASK_TYPES),
        )
    }


IMAGE2VIDEO_MODELS = _models_for_task("image2video")

FRAMES2VIDEO_MODELS = _models_for_task("frames2video")

MULTIMODAL2VIDEO_MODELS = _models_for_task("multimodal2video")

# Per-model ratio overrides; models not listed use the task's ratio list.
MODEL_VIDEO_RATIOS = {
    **zexi_catalog.ZEXI_VIDEO_RATIOS,
    "local_wan2.2": ("9:16", "16:9", "1:1"),
    "novel_wan3.0": ("1:1", "3:4", "16:9", "4:3", "9:16"),
    "novel_kling4.0": ("1:1", "16:9", "9:16", "21:9"),
    "novel_pixverse_v7": ("1:1", "3:4", "16:9", "4:3", "9:16"),
}
# Models whose ratio is mandatory for text / reference video (the others let
# the server pick one when the form leaves it empty). Zexi also needs a ratio
# on first-frame and first/last-frame requests.
RATIO_REQUIRED_MODELS = {"novel_happyhorse1.1", *ZEXI_VIDEO_MODELS}

# Reference input limits for multimodal2video (official help, v1.4.17).
MULTIMODAL_REFERENCE_LIMITS = {
    **zexi_catalog.ZEXI_REFERENCE_LIMITS,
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
# jimeng-novel reference limits (``model describe`` -> referenceLimits). The
# Seedance 2.0 family keeps the default 9 / 3 / 3 limits.
MULTIMODAL_REFERENCE_LIMITS["novel_seedance2.5"] = dict(MULTIMODAL_REFERENCE_LIMITS["seedance2.5"])
MULTIMODAL_REFERENCE_LIMITS["novel_seedance2.5_flash"] = {
    "image": 10, "video": 5, "audio": 5, "total": 20,
    "requires_visual": False, "media_duration": (2, 30),
}
MULTIMODAL_REFERENCE_LIMITS["novel_seedance2.5_draft"] = {
    "image": 30, "video": 10, "audio": 0, "total": 40,
    "requires_visual": True, "media_duration": (2, 30),
}
MULTIMODAL_REFERENCE_LIMITS["novel_wan3.0"] = {
    "image": 10, "video": 5, "audio": 0, "total": 15,
    "requires_visual": True, "media_duration": (2, 30),
}
MULTIMODAL_REFERENCE_LIMITS["novel_happyhorse1.1"] = {
    "image": 9, "video": 0, "audio": 0, "total": 9,
    "requires_visual": True, "media_duration": (2, 15),
}

for _model in ("novel_happywan", "novel_happywan_prime"):
    MULTIMODAL_REFERENCE_LIMITS[_model] = {
        "image": 50, "video": 10, "audio": 10, "total": 70,
        "requires_visual": True, "media_duration": (2, 30),
    }
MULTIMODAL_REFERENCE_LIMITS["novel_kling4.0"] = {
    "image": 10, "video": 5, "audio": 0, "total": 15,
    "requires_visual": True, "media_duration": (3, 30),
}
MULTIMODAL_REFERENCE_LIMITS["novel_pixverse_v7"] = {
    "image": 30, "video": 5, "audio": 5, "total": 40,
    "requires_visual": True, "media_duration": (2, 30),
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
# Image models accepting fewer reference images than IMAGE2IMAGE_INPUT_RANGE.
IMAGE_MODEL_REFERENCE_LIMITS: dict[str, int] = {}
GENERATE_NUM_RANGE = (1, 10)
# jimeng-novel image nodes: ``count`` 1-4, ratio only (no custom width/height).
NOVEL_GENERATE_NUM_RANGE = (1, 4)
# ``jimeng-novel upscale``: target (short side) x version, as on the web UI.
VIDEO_UPSCALE_RESOLUTIONS = ("720p", "1080p", "2k", "4k")
VIDEO_UPSCALE_MODES = ("fast", "standard", "cinema")
VIDEO_UPSCALE_MODE_TARGETS = {
    "fast": ("720p", "1080p", "2k", "4k"),
    "standard": ("720p", "1080p", "2k"),
    "cinema": ("720p", "1080p", "2k", "4k"),
}
VIDEO_FINALIZE_RESOLUTION = "1080p"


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
    # Probed durations (seconds) of the reference videos, in upload order.
    # Required for per-video pricing on external providers.
    reference_video_durations: tuple[float, ...] = ()


def reference_video_total_seconds(request: "GenerationRequest") -> float:
    return float(sum(float(value) for value in request.reference_video_durations))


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


def task_ratios(task_type: str, model: str = "") -> tuple[str, ...]:
    if task_type in {"text2image", "image2image"}:
        return MODEL_IMAGE_RATIOS.get(model, IMAGE_RATIOS)
    if model in ZEXI_VIDEO_MODELS and task_type in {"image2video", "frames2video"}:
        return MODEL_VIDEO_RATIOS[model] if model in task_models(task_type) else ()
    if task_type in {"text2video", "multimodal2video"}:
        return MODEL_VIDEO_RATIOS.get(model, VIDEO_RATIOS)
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


def task_duration_range(task_type: str, model: str = "", video_count: int = 0) -> Optional[tuple[int, int]]:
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
    if not spec:
        return None
    minimum, maximum = spec["duration"]
    if task_type == "multimodal2video" and video_count:
        minimum = multimodal_reference_limits(normalized_model).get("min_output_with_video", minimum)
    return minimum, maximum


def multimodal_reference_limits(model: str, video_count: int = 0) -> dict:
    limits = MULTIMODAL_REFERENCE_LIMITS.get(
        model,
        MULTIMODAL_REFERENCE_LIMITS["default"],
    )
    if video_count and "with_video" in limits:
        return {**limits, **limits["with_video"]}
    return limits


def image_input_range(task_type: str, model: str = "", video_count: int = 0) -> tuple[int, int]:
    """Allowed number of input images per task type (inclusive range)."""
    if task_type == "image2image":
        low, high = IMAGE2IMAGE_INPUT_RANGE
        return (low, IMAGE_MODEL_REFERENCE_LIMITS.get(model, high))
    if task_type in {"image_upscale", "image2video"}:
        return (1, 1)
    if task_type == "frames2video":
        return (2, 2)
    if task_type == "multiframe2video":
        return MULTIFRAME_IMAGE_RANGE
    if task_type == "multimodal2video":
        limits = multimodal_reference_limits(model or DEFAULT_MODELS[task_type], video_count)
        return (1 if limits.get("requires_image") else 0, limits["image"])
    return (0, 0)


@dataclass(frozen=True)
class NovelModelSpec:
    """One jimeng-novel model as an administrator registered it."""

    model: str               # site model id
    key: str                 # CLI model key
    kind: str                # "video" / "image"
    label: str
    resolutions: tuple[str, ...]
    ratios: tuple[str, ...]
    ratio_required: bool = False
    duration: tuple[int, int] = (5, 5)
    first_frame: bool = False
    last_frame: bool = False
    # Reference limits; ``references["image"]`` alone matters for images.
    references: dict = field(default_factory=dict)
    # Sample model: fixed output, turned into a separately priced final video.
    draft: bool = False


def register_novel_model(spec: NovelModelSpec) -> None:
    """Add (or update) one jimeng-novel model in every capability table.

    The tables are changed in place because other modules hold references to
    them. The site runs in a single process; ``novel_model_catalog`` applies
    the stored registrations again at start-up.
    """
    model = spec.model
    MODEL_PROVIDERS[model] = NOVEL_PROVIDER
    MODEL_LABELS[model] = spec.label
    if spec.ratio_required:
        RATIO_REQUIRED_MODELS.add(model)
    else:
        RATIO_REQUIRED_MODELS.discard(model)
    references = {name: int(spec.references.get(name) or 0) for name in ("image", "video", "audio", "total")}
    if spec.kind == "image":
        MODEL_IMAGE_RATIOS[model] = spec.ratios
        IMAGE_MODEL_REFERENCE_LIMITS[model] = references["image"]
        TEXT2IMAGE_RESOLUTIONS[model] = spec.resolutions
        if references["image"]:
            IMAGE2IMAGE_RESOLUTIONS[model] = spec.resolutions
        else:
            IMAGE2IMAGE_RESOLUTIONS.pop(model, None)
        NOVEL_IMAGE_MODEL_KEYS[model] = spec.key
        return
    accepts_references = any(references[name] for name in ("image", "video", "audio"))
    task_types = ("text2video",) + tuple(
        task_type for task_type, supported in (
            ("image2video", spec.first_frame),
            ("frames2video", spec.first_frame and spec.last_frame),
            ("multimodal2video", accepts_references),
        ) if supported
    )
    MODEL_TASK_TYPES[model] = task_types
    MODEL_VIDEO_RATIOS[model] = spec.ratios
    if accepts_references:
        MULTIMODAL_REFERENCE_LIMITS[model] = {
            **references,
            "requires_visual": bool(spec.references.get("requires_visual", True)),
            "media_duration": tuple(spec.references.get("media_duration") or (2, 30)),
        }
    entry = {"resolutions": spec.resolutions, "duration": spec.duration}
    TEXT2VIDEO_MODELS[model] = entry
    for task_type, table in (
        ("image2video", IMAGE2VIDEO_MODELS),
        ("frames2video", FRAMES2VIDEO_MODELS),
        ("multimodal2video", MULTIMODAL2VIDEO_MODELS),
    ):
        if task_type in task_types:
            table[model] = entry
        else:
            table.pop(model, None)
    if spec.draft:
        if model not in NOVEL_DRAFT_FINAL_MODELS:
            final_model = f"{model}_final"
            MODEL_PROVIDERS[final_model] = NOVEL_PROVIDER
            MODEL_LABELS[final_model] = f"{spec.label.replace('样片', '').strip()} 正片"
            NOVEL_DRAFT_FINAL_MODELS[model] = final_model
    NOVEL_VIDEO_MODEL_KEYS[model] = spec.key


def _validate_custom_size(request: GenerationRequest) -> None:
    if request.width is None and request.height is None:
        return
    if request.task_type not in {"text2image", "image2image"}:
        raise CapabilityError("仅文生图 / 图生图支持自定义宽高")
    if is_novel_model(request.model):
        raise CapabilityError(f"模型 {request.model} 不支持自定义宽高，请选择画幅比例")
    if request.width is None or request.height is None:
        raise CapabilityError("自定义宽高必须同时提供 width 与 height")
    if request.ratio:
        raise CapabilityError("自定义宽高与画幅 ratio 不能同时使用")
    if request.width <= 0 or request.height <= 0:
        raise CapabilityError("自定义宽高必须为正整数")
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
        limits = multimodal_reference_limits(request.model, request.video_count)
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
        if limits.get("requires_image") and not request.image_count:
            raise CapabilityError("当前模型的全能参考至少需要一张图片")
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


ARK_REFERENCE_VIDEO_DURATION = (2.0, 15.0)
ARK_REFERENCE_VIDEO_TOTAL_SECONDS = 15.0
NOVEL_REFERENCE_VIDEO_DURATION = {"novel_seedance2.0fast_vip": (1.8, 15.2)}
NOVEL_REFERENCE_VIDEO_TOTAL_SECONDS = {"novel_wan3.0": 15.0}


PER_SECOND_VIDEO_INPUT_PROVIDERS = {ARK_PROVIDER: "方舟", MINIMAX_PROVIDER: "MiniMax", ZEXI_PROVIDER: "泽西"}


def _validate_external_provider_media(request: GenerationRequest) -> None:
    if not (request.video_count or request.reference_video_durations):
        return
    provider = provider_for_model(request.model)
    if provider == NOVEL_PROVIDER:
        _validate_novel_reference_video_durations(request)
        return
    label = PER_SECOND_VIDEO_INPUT_PROVIDERS.get(provider)
    if not label:
        return
    try:
        durations = [float(value) for value in request.reference_video_durations]
    except (ValueError, TypeError, OverflowError) as exc:
        raise CapabilityError(f"无法识别参考视频时长，{label}通道仅支持可解析时长的 mp4 / mov 视频") from exc
    if len(durations) != request.video_count or any(value <= 0 for value in durations):
        raise CapabilityError(f"无法识别参考视频时长，{label}通道仅支持可解析时长的 mp4 / mov 视频")
    if provider == ZEXI_PROVIDER:
        limits = multimodal_reference_limits(request.model)
        minimum, maximum = limits["media_duration"]
        total_limit = limits.get("max_total_video_seconds")
    else:
        minimum, maximum = ARK_REFERENCE_VIDEO_DURATION
        total_limit = ARK_REFERENCE_VIDEO_TOTAL_SECONDS
    if any(not minimum <= value <= maximum for value in durations):
        raise CapabilityError(f"{label}通道的每个参考视频时长必须在 {minimum:g}-{maximum:g} 秒之间")
    if total_limit is not None and sum(durations) > total_limit:
        raise CapabilityError(f"{label}通道的参考视频总时长不能超过 {total_limit:g} 秒")


def _validate_novel_reference_video_durations(request: GenerationRequest) -> None:
    bounds = NOVEL_REFERENCE_VIDEO_DURATION.get(request.model)
    total_limit = NOVEL_REFERENCE_VIDEO_TOTAL_SECONDS.get(request.model)
    if bounds is None and total_limit is None:
        return
    # Older uploads can lack duration metadata. Reject proven violations and
    # let the provider validate any reference whose duration is unknown.
    known_durations = [value for value in request.reference_video_durations if value > 0]
    if bounds is not None:
        minimum, maximum = bounds
        if any(not minimum <= value <= maximum for value in known_durations):
            raise CapabilityError(f"所选即梦模型的单个参考视频时长必须在 {minimum:g}-{maximum:g} 秒之间")
    if total_limit is not None and sum(known_durations) > total_limit:
        raise CapabilityError(f"所选即梦模型的参考视频总时长不能超过 {total_limit:g} 秒")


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
    if (supported_models or model in ZEXI_VIDEO_MODELS) and model not in supported_models:
        raise CapabilityError(
            f"{TASK_TYPE_LABELS[task_type]}不支持模型 {model or '未指定'}"
        )
    if not supported_models:
        model = ""

    ratio = (request.ratio or "").strip()
    if task_type == "image_upscale" or (task_type in RATIO_INFERRED_TASKS and model not in ZEXI_VIDEO_MODELS):
        # Official CLI infers ratio from the input image; never pass --ratio.
        ratio = ""
    else:
        allowed_ratios = task_ratios(task_type, model)
        if ratio and ratio not in allowed_ratios:
            raise CapabilityError(f"{TASK_TYPE_LABELS[task_type]}不支持画幅 {ratio}")
        if not ratio and model in RATIO_REQUIRED_MODELS:
            raise CapabilityError(f"模型 {model} 必须选择画幅比例")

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
        low, high = NOVEL_GENERATE_NUM_RANGE if is_novel_model(model) else GENERATE_NUM_RANGE
        if not low <= generate_num <= high:
            raise CapabilityError(f"生成张数必须在 {low}-{high} 之间")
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
    _validate_external_provider_media(normalized)

    duration = normalized.duration
    if task_type == "multiframe2video":
        normalized = _validate_multiframe(normalized)
    else:
        duration_range = task_duration_range(task_type, model, normalized.video_count)
        if duration_range:
            if duration is None:
                duration = 5
            minimum, maximum = duration_range
            if not minimum <= int(duration) <= maximum:
                raise CapabilityError(
                    f"模型 {model} 的视频时长必须在 {minimum}-{maximum} 秒之间"
                )
            normalized = replace(normalized, duration=int(duration))

    prompt_required = task_type in {"text2image", "image2image", "text2video", "image2video"} or (
        model in ZEXI_VIDEO_MODELS and model != "zexi_magi-2"
    )
    if prompt_required and not normalized.prompt.strip():
        raise CapabilityError("请先填写生成提示词")

    return normalized


def multiframe_total_duration(request: GenerationRequest) -> float:
    """Total video duration for a validated multiframe request."""
    if request.transition_durations:
        return float(sum(request.transition_durations))
    return MULTIFRAME_DEFAULT_SEGMENT_DURATION * max(request.image_count - 1, 1)
