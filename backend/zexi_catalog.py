"""Zexi public video catalogue and generation limits, independent of pricing.

The public /ai-api/models?type=video status is informational. The four models
from /docs/wan3-standard.html and /docs/happywan.html have no catalogue status.
"""
from dataclasses import dataclass

ZEXI_PROVIDER = "zexi"
ZEXI_TASK_TYPES = ("text2video", "image2video", "frames2video", "multimodal2video")
_REFERENCE_ONLY = ("text2video", "multimodal2video")
_RATIOS = ("16:9", "9:16", "1:1", "4:3", "3:4", "21:9")
_WIDE_TALL = ("16:9", "9:16")
_HD = ("480p", "720p")
_FULL_HD = (*_HD, "1080p")
_ULTRA_HD = (*_FULL_HD, "4k")


def _limits(image, video, audio, seconds, *, visual=True, **extra):
    return {
        "image": image, "video": video, "audio": audio, "total": image + video + audio,
        "requires_visual": visual, "media_duration": (2, seconds), **extra,
    }


_SEED_20 = _limits(9, 3, 3, 15, max_total_video_seconds=15)
_SEED_25 = _limits(30, 10, 10, 30, max_total_video_seconds=30)
_SELECT_FLASH = _limits(
    30, 5, 10, 30, visual=False, total=40, max_total_video_seconds=30,
    with_video={"image": 10, "video": 5, "audio": 5, "total": 20},
)
_IMAGE_AUDIO = _limits(9, 0, 3, 15)
# Wan3's public API guide describes ordinary image/video references only.
# Use the site's Wan3 image/video bounds where the guide gives no maximum.
_WAN = _limits(10, 5, 0, 30)
# HappyWan measures each video separately; there is no 45-second aggregate cap.
_HAPPYWAN = _limits(50, 10, 10, 45)


@dataclass(frozen=True)
class _Model:
    id: str
    label: str
    group: str
    status: str
    resolutions: tuple[str, ...]
    duration: tuple[int, int]
    limits: dict
    ratios: tuple[str, ...] = _RATIOS
    tasks: tuple[str, ...] = ZEXI_TASK_TYPES


_MODELS = (
    _Model("seedance-select-2.0", "特价 Seedance 2.0", "select", "untested",
           _ULTRA_HD, (4, 15), _SEED_20),
    _Model("seedance-select-2.5", "特价 Seedance 2.5", "select", "untested",
           _ULTRA_HD, (4, 30), dict(_SEED_25, requires_visual=False)),
    _Model("seedance-select-fast", "特价 Seedance 2.0 Fast", "select", "untested",
           _HD, (4, 15), _SEED_20),
    _Model("seedance-select-flash", "特价 Seedance 2.5 Flash", "select", "available",
           _HD, (4, 30), _SELECT_FLASH),
    _Model("seedance-select-mini", "特价 Seedance 2.0 Mini", "select", "available",
           _HD, (4, 15), dict(_SEED_20, min_output_with_video=5)),
    _Model("doubao-seedance-2-0-fast-260128", "火山官方 Seedance 2.0 Fast", "ark", "untested",
           _HD, (4, 15), _IMAGE_AUDIO, _WIDE_TALL),
    _Model("doubao-seedance-2-0-mini-260615", "火山官方 Seedance 2.0 Mini", "ark", "untested",
           _HD, (4, 15), _IMAGE_AUDIO, _WIDE_TALL),
    _Model("doubao-seedance-2-5-flash-261115", "豆包 Seedance 2.5 Flash", "default", "untested",
           ("720p", "1080p"), (4, 30), _limits(10, 5, 5, 30, max_total_video_seconds=30)),
    _Model("doubao-seedance-2.0", "豆包 Seedance 2.0", "default", "available",
           _HD, (4, 15), _SEED_20),
    _Model("doubao-seedance-2.5", "豆包 Seedance 2.5", "default", "available",
           _FULL_HD, (4, 30), _SEED_25),
    _Model("magi-2", "Magi-2 视频", "magi", "untested",
           ("1080p",), (4, 30), _limits(10, 5, 5, 30, visual=False, max_total_video_seconds=30)),
    _Model("doubao-seedance-2.0-mini", "豆包 Seedance 2.0 Mini", "ark", "unknown",
           _HD, (4, 15), _SEED_20),
    _Model("minimax-h3", "MiniMax H3 标准版", "default", "available",
           ("720p",), (4, 15), _IMAGE_AUDIO, _WIDE_TALL, _REFERENCE_ONLY),
    _Model("minimax-h3-fast-480p", "MiniMax H3 极速版 480p", "default", "unknown",
           ("480p",), (3, 15), _limits(9, 0, 0, 15), _WIDE_TALL, _REFERENCE_ONLY),
    _Model("minimax-h3-fast-608p", "MiniMax H3 极速版 608p", "default", "unknown",
           ("608p",), (3, 15), _limits(9, 0, 0, 15), _WIDE_TALL, _REFERENCE_ONLY),
    _Model("minimax-h3-quick-768p", "MiniMax H3 快速版 768p", "default", "unknown",
           ("720p",), (3, 15), _IMAGE_AUDIO, _WIDE_TALL, _REFERENCE_ONLY),
    _Model("minimax-h3-quick-economy-1088p", "MiniMax H3 特惠快速版 1088p", "default", "unknown",
           ("1080p",), (3, 15), _IMAGE_AUDIO, _WIDE_TALL, _REFERENCE_ONLY),
    _Model("minimax-h3-high-768p", "MiniMax H3 高质版", "default", "unavailable",
           ("720p",), (3, 30), _IMAGE_AUDIO, _WIDE_TALL, _REFERENCE_ONLY),
    _Model("minimax-h3-high-economy-1440p", "MiniMax H3 特惠高质版", "default", "unavailable",
           ("2k",), (3, 30), _IMAGE_AUDIO, _WIDE_TALL, _REFERENCE_ONLY),
    _Model("sd2.5-速抛", "Seedance 2.5 速抛", "default", "unavailable",
           ("720p",), (4, 30), dict(_SEED_25, requires_image=True)),
    _Model("wan3.0-video", "万相 3 标准版", "wan", "unknown",
           _FULL_HD, (2, 30), _WAN, _RATIOS[:-1], _REFERENCE_ONLY),
    _Model("wan3.0-video-prime", "万相 3 Prime", "wan", "unknown",
           _FULL_HD, (2, 30), _WAN, _RATIOS[:-1], _REFERENCE_ONLY),
    _Model("happywan", "HappyWan 标准版", "happywan", "unknown",
           _FULL_HD, (4, 45), _HAPPYWAN),
    _Model("happywan-prime", "HappyWan 尊享版 Prime", "happywan", "unknown",
           _FULL_HD, (4, 45), _HAPPYWAN),
)

_BY_ID = {"zexi_" + model.id: model for model in _MODELS}
ZEXI_MODELS = {
    key: {"id": model.id, "label": model.label, "group": model.group, "status": model.status}
    for key, model in _BY_ID.items()
}
ZEXI_VIDEO_MODELS = tuple(ZEXI_MODELS)
ZEXI_VIDEO_SPECS = {
    key: {"resolutions": model.resolutions, "duration": model.duration}
    for key, model in _BY_ID.items()
}
ZEXI_MODEL_TASK_TYPES = {key: model.tasks for key, model in _BY_ID.items() if model.tasks != ZEXI_TASK_TYPES}
ZEXI_VIDEO_RATIOS = {key: model.ratios for key, model in _BY_ID.items()}
ZEXI_REFERENCE_LIMITS = {key: model.limits for key, model in _BY_ID.items()}
