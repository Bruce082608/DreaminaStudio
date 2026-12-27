"""Billing constants, models and small pure helpers.

Persistence and balance mutations live in billing_service.py (backed by
StateStore). This module only keeps pricing/model definitions and small
pure helpers that billing_service reuses.
"""
import copy
import math
import secrets
import time
from decimal import Decimal
from typing import Annotated, Any, Callable, Dict, List, Literal, Optional, Tuple, Union

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

FIRST_REGISTER_BONUS_CREDITS = 30
FIRST_TRIAL_PACKAGE_ID = "first_trial_50"

SITE_CREDIT_PRICES_PER_5_SECONDS: Dict[str, int] = {
    "seedance2.5": 130,
    "seedance2.0": 15,
    "seedance2.0fast": 10,
    "seedance2.0_vip": 70,
    "seedance2.0fast_vip": 45,
    "seedance2.0mini": 30,
}

# Video price multipliers per official video_resolution. 720p keeps the
# historical baseline so existing video pricing is unchanged.
VIDEO_RESOLUTION_CREDIT_MULTIPLIERS: Dict[str, int] = {
    "480p": 1,
    "720p": 1,
    "1080p": 2,
    "4k": 4,
}

# multiframe2video uses a fixed official model (no --model_version); billed at
# the Seedance 2.0 baseline per 5 seconds of total transition duration.
MULTIFRAME_CREDIT_PRICE_PER_5_SECONDS = 15

# Image generation credits per image, by model x resolution_type.
SITE_IMAGE_CREDIT_PRICES_PER_IMAGE: Dict[str, Dict[str, int]] = {
    "4.6": {"2k": 3, "4k": 6},
    "4.7": {"2k": 3, "4k": 6},
    "5.0": {"2k": 4, "4k": 8},
    "5.0Pro": {"1.5k": 6, "2k": 8, "4k": 16},
    # Seedream 5.5 runs on jimeng-novel (1.5K / 2K only). The official quote
    # on 2026-11-14 was 4 / 6 Jimeng credits per image; adjust the site price
    # in the admin pricing panel before listing the model.
    "5.5": {"1.5k": 4, "2k": 6},
}

# --- jimeng-novel (即梦短剧 CLI) -------------------------------------------
# Site credits per 5 seconds, by model x resolution. Unlike the dreamina lane
# there is no shared resolution multiplier: the official prices do not scale
# uniformly (Seedance 2.5 1080p costs 3.2x its 720p price), and billing is
# linear per second.
#
# Provisional defaults derived from the official quotes of 2026-11-14
# (``jimeng-novel credit estimate``, Jimeng credits per 5 seconds):
#   Seedance 2.5        60 / 100 / 320 / 495   (480p / 720p / 1080p / 4k)
#   Seedance 2.5 Flash  45 / 95
#   Seedance 2.5 sample 45 (480p); final video billed as 1080p (320)
#   Seedance 2.0 VIP    40 / 70 / 165 / 400
#   Seedance 2.0 Fast   15 / 30
#   Seedance 2.0 Mini   25 / 30
#   Wan 3.0             35 / 70 / 165
#   HappyHorse 1.1      70 / 90                (720p / 1080p)
# Models that also exist on the dreamina lane keep that lane's 720p site
# price and scale the other tiers by the official ratio; the rest use the
# same 1.3x margin as Seedance 2.5. All of them stay unlisted until an
# administrator reviews the prices.
#
# HappyWan, Kling and PixVerse (added 2026-12-26) have no official quote on
# file yet. Their numbers are placeholders built from the ratios Jimeng and the
# vendors publish against Seedance 2.5 (HappyWan about half, Kling 4.5 about
# 70 %) and MUST be replaced by the quotes ``python novel_catalog_check.py``
# prints before the models are listed.
NOVEL_VIDEO_CREDIT_PRICES_PER_5_SECONDS: Dict[str, Dict[str, int]] = {
    "novel_seedance2.5": {"480p": 80, "720p": 130, "1080p": 420, "4k": 645},
    "novel_seedance2.5_flash": {"480p": 60, "720p": 125},
    "novel_seedance2.5_draft": {"480p": 60},
    "novel_seedance2.5_final": {"1080p": 420},
    "novel_seedance2.0_vip": {"480p": 40, "720p": 70, "1080p": 165, "4k": 400},
    "novel_seedance2.0fast_vip": {"480p": 25, "720p": 45},
    "novel_seedance2.0mini": {"480p": 25, "720p": 30},
    "novel_wan3.0": {"480p": 45, "720p": 90, "1080p": 215},
    "novel_happyhorse1.1": {"720p": 90, "1080p": 120},
    "novel_happywan": {"480p": 40, "720p": 65, "1080p": 210},
    "novel_happywan_prime": {"480p": 60, "720p": 95, "1080p": 305},
    "novel_kling4.5": {"1080p": 295},
    "novel_kling4.5_draft": {"480p": 60},
    "novel_kling4.5_final": {"1080p": 295},
    "novel_kling4.0": {"720p": 130, "1080p": 420},
    "novel_pixverse_v7": {"480p": 40, "720p": 65, "1080p": 210, "2k": 420},
}
# Video upscale: site credits per second of video, by version x target. The
# CLI cannot quote this service; the only measured points are the fast
# version (about 1 Jimeng credit per second up to 1080p). Everything else is
# a provisional estimate to be calibrated against the deducted credits, which
# are logged per task and stored on the shot (``providerCredits``). The server
# offers 4k only as fast / cinema.
VIDEO_UPSCALE_CREDIT_PRICES_PER_SECOND: Dict[str, Dict[str, int]] = {
    "fast": {"720p": 2, "1080p": 2, "2k": 4, "4k": 8},
    "standard": {"720p": 4, "1080p": 4, "2k": 8},
    "cinema": {"720p": 8, "1080p": 8, "2k": 16, "4k": 32},
}

# Image upscale credits per task, by resolution_type (4k/8k are官方 VIP tiers).
SITE_IMAGE_UPSCALE_CREDIT_PRICES: Dict[str, int] = {
    "2k": 2,
    "4k": 6,
    "8k": 12,
}

# --- Volcengine Ark Seedance 2.0: per-video pricing ---------------------------
# Official online-inference prices in 元 / 百万 tokens (price page updated
# 2026-11-12): (without input video, with input video).
ARK_TOKEN_PRICES_YUAN_PER_MILLION: Dict[str, Dict[str, Tuple[int, int]]] = {
    "ark_seedance2.0": {
        "480p": (46, 28),
        "720p": (46, 28),
        "1080p": (51, 31),
        "4k": (26, 16),
    },
    "ark_seedance2.0_fast": {"480p": (37, 22), "720p": (37, 22)},
    "ark_seedance2.0_mini": {"480p": (23, 14), "720p": (23, 14)},
}
# Output width x height for the Seedance 2.0 series (create-task API, ratio).
ARK_OUTPUT_PIXELS: Dict[str, Dict[str, Tuple[int, int]]] = {
    "480p": {
        "16:9": (864, 496), "4:3": (752, 560), "1:1": (640, 640),
        "3:4": (560, 752), "9:16": (496, 864), "21:9": (992, 432),
    },
    "720p": {
        "16:9": (1280, 720), "4:3": (1112, 834), "1:1": (960, 960),
        "3:4": (834, 1112), "9:16": (720, 1280), "21:9": (1470, 630),
    },
    "1080p": {
        "16:9": (1920, 1080), "4:3": (1664, 1248), "1:1": (1440, 1440),
        "3:4": (1248, 1664), "9:16": (1080, 1920), "21:9": (2206, 946),
    },
    "4k": {
        "16:9": (3840, 2160), "4:3": (3326, 2494), "1:1": (2880, 2880),
        "3:4": (2494, 3326), "9:16": (2160, 3840), "21:9": (4398, 1886),
    },
}
ARK_FPS = 24
# With input video, Ark bills a minimum token usage; for the official 5 second
# examples this equals counting the input video as at least 4 seconds.
ARK_MIN_INPUT_VIDEO_SECONDS = 4
# --- MiniMax H3: per-video pricing -----------------------------------------
# Official per-second prices in 分 (price overview, checked 2026-11-12):
# (output video / s, input video / s, input image beyond the free quota).
MINIMAX_PRICES_FEN: Dict[str, Dict[str, Tuple[int, int, int]]] = {
    "minimax_h3": {"768p": (50, 50, 20), "2k": (80, 80, 20)},
    "minimax_h3_highspeed": {"480p": (26, 26, 20), "768p": (40, 40, 20)},
    "minimax_h3_lite": {"480p": (16, 16, 13), "768p": (26, 26, 13)},
    "minimax_h3_max": {"480p": (33, 37, 50), "768p": (50, 97, 50)},
}
# Free input images per task (H3-Max: 2, the rest: 5); audio input is free.
MINIMAX_FREE_IMAGES: Dict[str, int] = {"minimax_h3_max": 2}
MINIMAX_DEFAULT_FREE_IMAGES = 5
DEFAULT_MINIMAX_CREDITS_PER_YUAN = 21.0
DEFAULT_MINIMAX_MINIMUM_CREDITS = 10
DEFAULT_ARK_CREDITS_PER_YUAN = 21.0
DEFAULT_ARK_MINIMUM_CREDITS = 10
DEFAULT_LOCAL_VIDEO_CREDITS = 10
# Display-only conversion used for the "约 ¥" hint next to per-video quotes.
DEFAULT_CREDIT_YUAN_HINT = 0.076


class RechargePackage(BaseModel):
    id: str
    label: str
    credits: int
    priceCny: float
    originalPriceCny: Optional[float] = None
    firstPurchaseOnly: bool = False
    enabled: bool = True
    purchaseUrl: Optional[str] = None
    badge: Optional[str] = None


RechargePrice = Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=2)]


class RechargePackagePricing(BaseModel):
    credits: int = Field(gt=0, le=9_007_199_254_740_991, strict=True)
    priceCny: RechargePrice
    originalPriceCny: Optional[RechargePrice] = None
    label: Optional[str] = Field(default=None, max_length=40)
    badge: Optional[str] = Field(default=None, max_length=24)
    enabled: Optional[bool] = None
    purchaseUrl: Optional[str] = Field(default=None, max_length=300)


class RechargePackageEnabledUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool


class CreditTransaction(BaseModel):
    id: str
    userId: str
    userEmail: str
    type: str
    amount: int
    balanceAfter: int
    description: str
    createdAt: float
    packageId: Optional[str] = None
    runId: Optional[str] = None
    priceCny: Optional[float] = None
    originalPriceCny: Optional[float] = None


class GenerationPricing(BaseModel):
    videoModels: Dict[str, int] = Field(
        default_factory=lambda: copy.deepcopy(SITE_CREDIT_PRICES_PER_5_SECONDS)
    )
    videoResolutionMultipliers: Dict[str, int] = Field(
        default_factory=lambda: copy.deepcopy(VIDEO_RESOLUTION_CREDIT_MULTIPLIERS)
    )
    imageModels: Dict[str, Dict[str, int]] = Field(
        default_factory=lambda: copy.deepcopy(SITE_IMAGE_CREDIT_PRICES_PER_IMAGE)
    )
    imageUpscale: Dict[str, int] = Field(
        default_factory=lambda: copy.deepcopy(SITE_IMAGE_UPSCALE_CREDIT_PRICES)
    )
    # jimeng-novel video models: credits per 5 seconds by model x resolution
    # (billed linearly per second, no shared resolution multiplier).
    novelVideoModels: Dict[str, Dict[str, int]] = Field(
        default_factory=lambda: copy.deepcopy(NOVEL_VIDEO_CREDIT_PRICES_PER_5_SECONDS)
    )
    # Video upscale: credits per second by version x target resolution.
    videoUpscale: Dict[str, Dict[str, int]] = Field(
        default_factory=lambda: copy.deepcopy(VIDEO_UPSCALE_CREDIT_PRICES_PER_SECOND)
    )
    multiframePer5Seconds: int = MULTIFRAME_CREDIT_PRICE_PER_5_SECONDS
    # Ark per-video quote = ceil(official token cost in 元 x arkCreditsPerYuan),
    # never below arkMinimumCredits.
    arkCreditsPerYuan: float = DEFAULT_ARK_CREDITS_PER_YUAN
    arkMinimumCredits: int = DEFAULT_ARK_MINIMUM_CREDITS
    # MiniMax per-video quote = ceil(official cost in 元 x minimaxCreditsPerYuan).
    minimaxCreditsPerYuan: float = DEFAULT_MINIMAX_CREDITS_PER_YUAN
    minimaxMinimumCredits: int = DEFAULT_MINIMAX_MINIMUM_CREDITS
    zexiCreditsPerYuan: float = Field(default=21.0, ge=1, le=1000)
    zexiMinimumCredits: int = Field(default=10, ge=1, le=1_000_000)
    localVideoPerVideo: int = DEFAULT_LOCAL_VIDEO_CREDITS
    creditYuanHint: float = DEFAULT_CREDIT_YUAN_HINT
    updatedAt: Optional[float] = None


class CreditTransactionPage(BaseModel):
    transactions: List[CreditTransaction] = Field(default_factory=list)
    hasMoreTransactions: bool = False


class BillingOverview(CreditTransactionPage):
    balance: int
    workspacePetAwake: bool = False
    firstRechargeAvailable: bool
    firstTrialCheckoutAvailable: bool = False
    pricing: GenerationPricing
    packages: List[RechargePackage]
    redeemRechargeEnabled: bool = False
    rechargeProductUrls: Dict[str, str] = Field(default_factory=dict)


class PublicRechargePackage(BaseModel):
    """Read-only public view of an active recharge tier."""

    id: str
    label: str
    credits: int
    priceCny: float
    originalPriceCny: Optional[float] = None
    badge: Optional[str] = None
    enabled: bool = True


class PricingSnapshotPackageEntry(RechargePackagePricing):
    model_config = ConfigDict(extra="ignore")

    id: str


class PricingSnapshot(BaseModel):
    """Exportable, portable snapshot of live model pricing and recharge tiers."""

    version: int = 1
    revision: str
    exportedAt: float
    pricingSource: Literal["database", "file", "bootstrap"]
    packagesSource: Literal["database", "file", "partial", "bootstrap"]
    unconfiguredPackages: List[str] = Field(default_factory=list)
    strictMode: bool = False
    pricingFileConfigured: bool = False
    envPurchaseUrls: Dict[str, str] = Field(default_factory=dict)
    pricing: GenerationPricing
    packages: List[RechargePackage]


class ImportedGenerationPricing(GenerationPricing):
    # Reject misspelled keys in uploaded files rather than silently replacing
    # the corresponding active prices with model defaults.
    model_config = ConfigDict(extra="forbid")


class PricingSnapshotImport(BaseModel):
    """Import payload compatible with both exported snapshots and compact maps."""

    model_config = ConfigDict(extra="ignore")

    version: int = Field(default=1, strict=True)
    expectedRevision: Optional[str] = Field(default=None, min_length=1, max_length=64)
    pricing: Optional[ImportedGenerationPricing] = None
    packages: Optional[
        Union[List[PricingSnapshotPackageEntry], Dict[str, RechargePackagePricing]]
    ] = None


LEGACY_FIRST_TRIAL_PACKAGE = RechargePackage(
    id=FIRST_TRIAL_PACKAGE_ID,
    label="首充体验",
    credits=50,
    priceCny=3,
    originalPriceCny=6,
    firstPurchaseOnly=True,
    badge="首充专享",
)

RECHARGE_PACKAGES: List[RechargePackage] = [
    RechargePackage(id="starter_50", label="Light", credits=50, priceCny=2.5),
    RechargePackage(
        id="starter_100",
        label="Standard",
        credits=100,
        priceCny=8,
        originalPriceCny=12,
    ),
    RechargePackage(
        id="creator_500",
        label="Plus",
        credits=500,
        priceCny=38,
        originalPriceCny=50,
    ),
    RechargePackage(
        id="studio_1000",
        label="Pro",
        credits=1000,
        priceCny=74,
        originalPriceCny=100,
    ),
    RechargePackage(
        id="team_3000",
        label="Max",
        credits=3000,
        priceCny=218,
        originalPriceCny=300,
        badge="长期创作",
    ),
]


def default_generation_pricing() -> GenerationPricing:
    return GenerationPricing()


def create_credit_transaction(
    user: Any,
    transaction_type: str,
    amount: int,
    balance_after: int,
    description: str,
    *,
    package_id: Optional[str] = None,
    run_id: Optional[str] = None,
    price_cny: Optional[float] = None,
    original_price_cny: Optional[float] = None,
) -> CreditTransaction:
    return CreditTransaction(
        id=f"credit-{int(time.time() * 1000)}-{secrets.token_hex(4)}",
        userId=user.id,
        userEmail=user.email,
        type=transaction_type,
        amount=amount,
        balanceAfter=balance_after,
        description=description,
        createdAt=time.time(),
        packageId=package_id,
        runId=run_id,
        priceCny=price_cny,
        originalPriceCny=original_price_cny,
    )


def get_recharge_package(package_id: str, *, include_legacy: bool = False) -> RechargePackage:
    if include_legacy and package_id == FIRST_TRIAL_PACKAGE_ID:
        return LEGACY_FIRST_TRIAL_PACKAGE
    for package in RECHARGE_PACKAGES:
        if package.id == package_id:
            return package
    raise HTTPException(status_code=400, detail="充值档位不存在")


def calculate_video_credit_cost(
    model: str,
    durations: List[int],
    normalize_model: Callable[[str], str],
    resolution: str = "720p",
    *,
    prices: Optional[Dict[str, int]] = None,
    resolution_multipliers: Optional[Dict[str, int]] = None,
) -> int:
    normalized_model = normalize_model(model)
    price_per_5_seconds = (prices or SITE_CREDIT_PRICES_PER_5_SECONDS)[normalized_model]
    multiplier = (resolution_multipliers or VIDEO_RESOLUTION_CREDIT_MULTIPLIERS).get(
        resolution or "720p", 1
    )
    return sum(
        max((int(duration) + 4) // 5, 1) * price_per_5_seconds * multiplier
        for duration in durations
    )


def calculate_image_credit_cost(
    model: str,
    resolution: str,
    generate_num: int,
    *,
    prices: Optional[Dict[str, Dict[str, int]]] = None,
) -> int:
    model_prices = (prices or SITE_IMAGE_CREDIT_PRICES_PER_IMAGE).get(model)
    if not model_prices or resolution not in model_prices:
        raise HTTPException(status_code=400, detail="该图像模型/分辨率暂不支持计费")
    return model_prices[resolution] * max(int(generate_num), 1)


def calculate_novel_video_credit_cost(
    model: str,
    resolution: str,
    duration: float,
    *,
    prices: Optional[Dict[str, Dict[str, int]]] = None,
) -> int:
    """jimeng-novel video: per-5-second price, billed linearly per second."""
    model_prices = (prices or NOVEL_VIDEO_CREDIT_PRICES_PER_5_SECONDS).get(model)
    if not model_prices or resolution not in model_prices:
        raise HTTPException(status_code=400, detail="该视频模型/分辨率暂不支持计费")
    seconds = max(math.ceil(float(duration or 0)), 1)
    return max(math.ceil(model_prices[resolution] * seconds / 5), 1)


def calculate_video_upscale_credit_cost(
    mode: str,
    resolution: str,
    duration: float,
    *,
    prices: Optional[Dict[str, Dict[str, int]]] = None,
) -> int:
    """Video upscale: per-second price by version x target resolution."""
    mode_prices = (prices or VIDEO_UPSCALE_CREDIT_PRICES_PER_SECOND).get(mode)
    if not mode_prices or resolution not in mode_prices:
        raise HTTPException(status_code=400, detail="该超分版本/分辨率组合暂不支持")
    return mode_prices[resolution] * max(math.ceil(float(duration or 0)), 1)


def calculate_image_upscale_credit_cost(
    resolution: str,
    *,
    prices: Optional[Dict[str, int]] = None,
) -> int:
    price = (prices or SITE_IMAGE_UPSCALE_CREDIT_PRICES).get(resolution)
    if price is None:
        raise HTTPException(status_code=400, detail="该放大分辨率暂不支持计费")
    return price


def calculate_multiframe_credit_cost(
    total_duration: float,
    resolution: str,
    *,
    price_per_5_seconds: int = MULTIFRAME_CREDIT_PRICE_PER_5_SECONDS,
    resolution_multipliers: Optional[Dict[str, int]] = None,
) -> int:
    blocks = max(int((float(total_duration) + 4.999) // 5), 1)
    multiplier = (resolution_multipliers or VIDEO_RESOLUTION_CREDIT_MULTIPLIERS).get(
        resolution or "720p", 1
    )
    return blocks * price_per_5_seconds * multiplier


def ark_output_pixels(resolution: str, ratio: str = "") -> Tuple[int, int]:
    """Output size for an Ark request; adaptive/blank ratios use the largest."""
    table = ARK_OUTPUT_PIXELS.get(resolution)
    if not table:
        raise HTTPException(status_code=400, detail="该方舟分辨率暂不支持计费")
    if ratio in table:
        return table[ratio]
    return max(table.values(), key=lambda size: size[0] * size[1])


def ark_billed_seconds(duration: int, input_video_seconds: float = 0.0) -> int:
    """Seconds counted by Ark's token formula (input video + output)."""
    output_seconds = int(duration)
    if input_video_seconds and float(input_video_seconds) > 0:
        # Round sub-second input up so the quote never undercounts.
        input_seconds = max(math.ceil(float(input_video_seconds) - 1e-9), ARK_MIN_INPUT_VIDEO_SECONDS)
        return output_seconds + input_seconds
    return output_seconds


def ark_unit_price(model: str, resolution: str, has_input_video: bool) -> int:
    prices = ARK_TOKEN_PRICES_YUAN_PER_MILLION.get(model, {}).get(resolution)
    if not prices:
        raise HTTPException(status_code=400, detail="该方舟模型/分辨率暂不支持计费")
    return prices[1] if has_input_video else prices[0]


def ark_estimated_tokens(
    resolution: str,
    ratio: str,
    duration: int,
    input_video_seconds: float = 0.0,
) -> float:
    width, height = ark_output_pixels(resolution, ratio)
    return ark_billed_seconds(duration, input_video_seconds) * width * height * ARK_FPS / 1024


def ark_estimated_cost_yuan(
    model: str,
    resolution: str,
    ratio: str,
    duration: int,
    input_video_seconds: float = 0.0,
) -> float:
    has_input_video = bool(input_video_seconds and float(input_video_seconds) > 0)
    unit = ark_unit_price(model, resolution, has_input_video)
    return ark_estimated_tokens(resolution, ratio, duration, input_video_seconds) * unit / 1_000_000


def ark_cost_yuan_from_tokens(model: str, resolution: str, has_input_video: bool, tokens: int) -> float:
    return int(tokens) * ark_unit_price(model, resolution, has_input_video) / 1_000_000


def credits_per_yuan_hundredths(credits_per_yuan: float) -> int:
    # Same rounding as JavaScript Math.round for positive values.
    return int(math.floor(float(credits_per_yuan) * 100 + 0.5))


def calculate_ark_credit_cost(
    model: str,
    resolution: str,
    ratio: str,
    duration: int,
    input_video_seconds: float = 0.0,
    *,
    credits_per_yuan: float = DEFAULT_ARK_CREDITS_PER_YUAN,
    minimum_credits: int = DEFAULT_ARK_MINIMUM_CREDITS,
) -> int:
    """Per-video credit quote; exact integer arithmetic mirrored in creation.js."""
    has_input_video = bool(input_video_seconds and float(input_video_seconds) > 0)
    unit = ark_unit_price(model, resolution, has_input_video)
    width, height = ark_output_pixels(resolution, ratio)
    seconds = ark_billed_seconds(duration, input_video_seconds)
    numerator = seconds * width * height * ARK_FPS * unit * credits_per_yuan_hundredths(credits_per_yuan)
    denominator = 1024 * 1_000_000 * 100
    credits = (numerator + denominator - 1) // denominator
    return max(int(credits), int(minimum_credits))


def minimax_prices(model: str, resolution: str) -> Tuple[int, int, int]:
    prices = MINIMAX_PRICES_FEN.get(model, {}).get(resolution)
    if not prices:
        raise HTTPException(status_code=400, detail="该 MiniMax 模型/分辨率暂不支持计费")
    return prices


def minimax_estimated_cost_fen(
    model: str,
    resolution: str,
    duration: int,
    input_video_seconds: float = 0.0,
    image_count: int = 0,
) -> int:
    """Official MiniMax cost in 分: output + input video seconds + extra images."""
    output_fen, input_fen, image_fen = minimax_prices(model, resolution)
    input_seconds = math.ceil(float(input_video_seconds) - 1e-9) if float(input_video_seconds or 0) > 0 else 0
    free_images = MINIMAX_FREE_IMAGES.get(model, MINIMAX_DEFAULT_FREE_IMAGES)
    billable_images = max(int(image_count or 0) - free_images, 0)
    return output_fen * int(duration) + input_fen * input_seconds + image_fen * billable_images


def minimax_cost_yuan_from_usage(model: str, resolution: str, usage: Dict[str, Any]) -> float:
    output_fen, input_fen, image_fen = minimax_prices(model, resolution)
    free_images = MINIMAX_FREE_IMAGES.get(model, MINIMAX_DEFAULT_FREE_IMAGES)
    images = max(int(usage.get("input_image_count") or 0) - free_images, 0)
    fen = (
        output_fen * int(usage.get("output_seconds") or 0)
        + input_fen * int(usage.get("input_seconds") or 0)
        + image_fen * images
    )
    return fen / 100


def calculate_minimax_credit_cost(
    model: str,
    resolution: str,
    duration: int,
    input_video_seconds: float = 0.0,
    image_count: int = 0,
    *,
    credits_per_yuan: float = DEFAULT_MINIMAX_CREDITS_PER_YUAN,
    minimum_credits: int = DEFAULT_MINIMAX_MINIMUM_CREDITS,
) -> int:
    """Per-video MiniMax quote; exact integer arithmetic mirrored in creation.js."""
    cost_fen = minimax_estimated_cost_fen(model, resolution, duration, input_video_seconds, image_count)
    numerator = cost_fen * credits_per_yuan_hundredths(credits_per_yuan)
    denominator = 100 * 100
    credits = (numerator + denominator - 1) // denominator
    return max(int(credits), int(minimum_credits))
