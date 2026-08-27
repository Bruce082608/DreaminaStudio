"""Billing constants, models and small pure helpers.

Persistence and balance mutations live in billing_service.py (backed by
StateStore). This module only keeps pricing/model definitions and small
pure helpers that billing_service reuses.
"""
import copy
import secrets
import time
from typing import Any, Callable, Dict, List, Optional

from fastapi import HTTPException
from pydantic import BaseModel, Field

FIRST_REGISTER_BONUS_CREDITS = 15
FIRST_TRIAL_PACKAGE_ID = "first_trial_50"

SITE_CREDIT_PRICES_PER_5_SECONDS: Dict[str, int] = {
    "seedance2.5": 130,
    "seedance2.0": 15,
    "seedance2.0fast": 10,
    "seedance2.0_vip": 70,
    "seedance2.0fast_vip": 45,
    "seedance2.0mini": 30,
    # Seedance 1.x models are only selectable on image2video / frames2video.
    "seedance1.0fast": 8,
    "seedance1.5pro": 12,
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
    "3.0": {"1k": 1, "2k": 2},
    "3.1": {"1k": 1, "2k": 2},
    "4.0": {"2k": 2, "4k": 4},
    "4.1": {"2k": 2, "4k": 4},
    "4.5": {"2k": 3, "4k": 6},
    "4.6": {"2k": 3, "4k": 6},
    "4.7": {"2k": 3, "4k": 6},
    "5.0": {"2k": 4, "4k": 8},
    "5.0Pro": {"1.5k": 6, "2k": 8, "4k": 16},
}

# Image upscale credits per task, by resolution_type (4k/8k are官方 VIP tiers).
SITE_IMAGE_UPSCALE_CREDIT_PRICES: Dict[str, int] = {
    "2k": 2,
    "4k": 6,
    "8k": 12,
}


class RechargePayload(BaseModel):
    packageId: str


class RechargePackage(BaseModel):
    id: str
    label: str
    credits: int
    priceCny: float
    originalPriceCny: Optional[float] = None
    firstPurchaseOnly: bool = False
    badge: Optional[str] = None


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
    multiframePer5Seconds: int = MULTIFRAME_CREDIT_PRICE_PER_5_SECONDS
    updatedAt: Optional[float] = None


class BillingOverview(BaseModel):
    balance: int
    firstRechargeAvailable: bool
    pricing: GenerationPricing
    packages: List[RechargePackage]
    transactions: List[CreditTransaction] = Field(default_factory=list)


RECHARGE_PACKAGES: List[RechargePackage] = [
    RechargePackage(
        id=FIRST_TRIAL_PACKAGE_ID,
        label="首充体验",
        credits=50,
        priceCny=3,
        originalPriceCny=6,
        firstPurchaseOnly=True,
        badge="首充专享",
    ),
    RechargePackage(
        id="starter_100",
        label="轻量补给",
        credits=100,
        priceCny=8,
        originalPriceCny=12,
    ),
    RechargePackage(
        id="creator_500",
        label="创作包",
        credits=500,
        priceCny=38,
        originalPriceCny=50,
    ),
    RechargePackage(
        id="studio_1000",
        label="工作室包",
        credits=1000,
        priceCny=74,
        originalPriceCny=100,
    ),
    RechargePackage(
        id="team_3000",
        label="尊享包",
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


def get_recharge_package(package_id: str) -> RechargePackage:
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
