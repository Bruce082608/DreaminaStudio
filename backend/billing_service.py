"""User persistence, credit ledger and recharge workflows."""
import hashlib
import hmac
import json
import logging
import re
import secrets
import sqlite3
import time
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from pydantic import ValidationError

try:
    from . import app_config
    from . import billing
    from .app_config import (
        DEFAULT_ADMIN_EMAIL,
        DEFAULT_ADMIN_PASSWORD,
        get_state_store,
    )
    from .auth import decode_base64url, encode_base64url, hash_password, user_to_public
    from .billing import (
        BillingOverview,
        CreditTransaction,
        FIRST_REGISTER_BONUS_CREDITS,
        GenerationPricing,
        PricingSnapshot,
        PricingSnapshotImport,
        PublicRechargePackage,
        RechargePackage,
        RechargePackagePricing,
        default_generation_pricing,
    )
    from .file_utils import atomic_write_json
    from .notification_service import create_admin_recharge_notifications, create_user_recharge_notification
    from .roles import ASSIGNABLE_ROLES, SUPER_ADMIN_ROLE, is_admin_role, is_super_admin_role
    from .runtime_state import _data_lock
    from .schemas import *  # noqa: F401,F403
    from .schemas import RechargeRequestRecord, UserRecord
    from .state_store import IdempotencyConflictError, RecordNotFoundError
except ImportError:  # pragma: no cover - flat layout fallback
    import app_config
    import billing
    from app_config import (
        DEFAULT_ADMIN_EMAIL,
        DEFAULT_ADMIN_PASSWORD,
        get_state_store,
    )
    from auth import decode_base64url, encode_base64url, hash_password, user_to_public
    from billing import (
        BillingOverview,
        CreditTransaction,
        FIRST_REGISTER_BONUS_CREDITS,
        GenerationPricing,
        PricingSnapshot,
        PricingSnapshotImport,
        PublicRechargePackage,
        RechargePackage,
        RechargePackagePricing,
        default_generation_pricing,
    )
    from file_utils import atomic_write_json
    from notification_service import create_admin_recharge_notifications, create_user_recharge_notification
    from roles import ASSIGNABLE_ROLES, SUPER_ADMIN_ROLE, is_admin_role, is_super_admin_role
    from runtime_state import _data_lock
    from schemas import *  # noqa: F401,F403
    from schemas import RechargeRequestRecord, UserRecord
    from state_store import IdempotencyConflictError, RecordNotFoundError

logger = logging.getLogger("dreamina_backend")

GENERATION_PRICING_METADATA_KEY = "generation-pricing-v1"
RECHARGE_PRICING_METADATA_KEY = "recharge-package-pricing-v1"


def _read_external_pricing_file() -> Dict[str, Any]:
    path = app_config.get_pricing_file_path()
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.exception("Failed to read external pricing file %s", path)
        raise HTTPException(
            status_code=503,
            detail="外部价格配置文件 pricing.json 读取失败，请联系管理员核对",
        ) from exc
    if not isinstance(raw, dict):
        raise HTTPException(
            status_code=503,
            detail="外部价格配置文件 pricing.json 格式无效，请联系管理员核对",
        )
    return raw


LDXP_ITEM_URL_PATTERN = re.compile(r"^https://(?:www\.)?(?:wzyp\.cn|ldxp\.cn)/item/[a-zA-Z0-9]+$")
PACKAGE_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


def _normalize_package_label(value: Any, *, invalid_status: int = 400) -> str:
    if not isinstance(value, str):
        raise HTTPException(status_code=invalid_status, detail="档位名称不能为空且不超过 40 个字符")
    cleaned = PACKAGE_CONTROL_CHARS.sub("", value).strip()
    if not cleaned or len(cleaned) > 40:
        raise HTTPException(status_code=invalid_status, detail="档位名称不能为空且不超过 40 个字符")
    return cleaned


def _normalize_package_badge(value: Any, *, invalid_status: int = 400) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise HTTPException(status_code=invalid_status, detail="档位角标不能超过 24 个字符")
    cleaned = PACKAGE_CONTROL_CHARS.sub("", value).strip()
    if not cleaned:
        return None
    if len(cleaned) > 24:
        raise HTTPException(status_code=invalid_status, detail="档位角标不能超过 24 个字符")
    return cleaned


def _normalize_purchase_url(value: Any, *, invalid_status: int = 400) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise HTTPException(
            status_code=invalid_status,
            detail="购买链接必须是有效的链动小铺商品链接（https://wzyp.cn/item/... 或 https://ldxp.cn/item/...）",
        )
    cleaned = value.strip()
    if not cleaned:
        return None
    if not LDXP_ITEM_URL_PATTERN.fullmatch(cleaned):
        raise HTTPException(
            status_code=invalid_status,
            detail="购买链接必须是有效的链动小铺商品链接（https://wzyp.cn/item/... 或 https://ldxp.cn/item/...）",
        )
    return cleaned


def _validate_package_pricing_values(
    package_id: str,
    raw: Any,
    *,
    invalid_status: int = 400,
    existing: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    try:
        billing.get_recharge_package(package_id)
    except HTTPException as exc:
        raise HTTPException(status_code=invalid_status, detail=f"充值套餐不存在：{package_id}") from exc
    provided_fields: set[str]
    try:
        if isinstance(raw, RechargePackagePricing):
            entry = raw
            provided_fields = set(raw.model_fields_set)
        elif isinstance(raw, dict):
            provided_fields = set(raw.keys())
            entry = RechargePackagePricing(
                credits=raw.get("credits"),
                priceCny=raw.get("priceCny"),
                originalPriceCny=raw.get("originalPriceCny"),
                label=raw.get("label") if "label" in raw else None,
                badge=raw.get("badge") if "badge" in raw else None,
                enabled=raw.get("enabled") if "enabled" in raw else None,
                purchaseUrl=raw.get("purchaseUrl") if "purchaseUrl" in raw else None,
            )
        else:
            raise ValueError("invalid package pricing payload")
    except (ValidationError, ValueError, TypeError) as exc:
        raise HTTPException(
            status_code=invalid_status,
            detail=f"充值套餐 {package_id} 定价格式无效",
        ) from exc
    if entry.originalPriceCny is not None and entry.originalPriceCny < entry.priceCny:
        raise HTTPException(status_code=invalid_status, detail="原价不能低于实际支付金额")

    values: Dict[str, Any] = {
        "credits": int(entry.credits),
        "priceCny": float(entry.priceCny),
        "originalPriceCny": float(entry.originalPriceCny) if entry.originalPriceCny is not None else None,
    }
    base = existing if isinstance(existing, dict) else {}

    if "label" in provided_fields and entry.label is not None:
        values["label"] = _normalize_package_label(entry.label, invalid_status=invalid_status)
    elif "label" in base and base["label"] is not None:
        values["label"] = _normalize_package_label(base["label"], invalid_status=invalid_status)

    if "badge" in provided_fields:
        values["badge"] = _normalize_package_badge(entry.badge, invalid_status=invalid_status)
    elif "badge" in base:
        values["badge"] = _normalize_package_badge(base["badge"], invalid_status=invalid_status)

    if "enabled" in provided_fields and entry.enabled is not None:
        values["enabled"] = bool(entry.enabled)
    elif "enabled" in base and isinstance(base["enabled"], bool):
        values["enabled"] = base["enabled"]

    if "purchaseUrl" in provided_fields:
        values["purchaseUrl"] = _normalize_purchase_url(entry.purchaseUrl, invalid_status=invalid_status)
    elif "purchaseUrl" in base:
        values["purchaseUrl"] = _normalize_purchase_url(base["purchaseUrl"], invalid_status=invalid_status)

    return values


def _extract_packages_map(
    raw_packages: Any,
    *,
    invalid_status: int = 400,
) -> Dict[str, Dict[str, Any]]:
    if raw_packages is None:
        return {}
    result: Dict[str, Dict[str, Any]] = {}
    if isinstance(raw_packages, dict):
        for package_id, entry in raw_packages.items():
            key = str(package_id)
            result[key] = _validate_package_pricing_values(key, entry, invalid_status=invalid_status)
        return result
    if isinstance(raw_packages, list):
        for item in raw_packages:
            package_id = item.id if hasattr(item, "id") else (item.get("id") if isinstance(item, dict) else None)
            if not package_id:
                raise HTTPException(status_code=invalid_status, detail="充值套餐配置缺少 id")
            key = str(package_id)
            if key in result:
                raise HTTPException(status_code=invalid_status, detail=f"充值套餐 {key} 重复")
            result[key] = _validate_package_pricing_values(key, item, invalid_status=invalid_status)
        return result
    raise HTTPException(status_code=invalid_status, detail="充值套餐配置格式无效")


def _sync_pricing_file_mirror(*, connection: Optional[sqlite3.Connection] = None) -> None:
    """Best-effort atomic mirror of configured runtime pricing to DATA_DIR/pricing.json."""
    try:
        pricing, pricing_source = load_generation_pricing_with_source(connection=connection)
        packages, _packages_source, unconfigured = load_recharge_packages_with_source(connection=connection)
    except HTTPException:
        return
    unconfigured_set = set(unconfigured)
    payload: Dict[str, Any] = {"version": 1, "exportedAt": time.time()}
    if pricing_source != "bootstrap":
        payload["pricing"] = jsonable_encoder(pricing)
    configured_packages = [
        jsonable_encoder(pkg) for pkg in packages if pkg.id not in unconfigured_set
    ]
    if configured_packages:
        payload["packages"] = configured_packages
    if len(payload) <= 2:
        return
    path = app_config.get_pricing_file_path()
    try:
        atomic_write_json(path, payload)
    except OSError:
        logger.warning("Could not write pricing mirror to %s", path, exc_info=True)


def save_recharge_package_pricing(package_id: str, pricing: RechargePackagePricing) -> RechargePackage:
    package = billing.get_recharge_package(package_id)
    store = get_state_store()
    with store.transaction() as connection:
        prices = store.get_metadata(RECHARGE_PRICING_METADATA_KEY, connection=connection) or {}
        if not isinstance(prices, dict):
            prices = {}
        existing = prices.get(package_id) if isinstance(prices.get(package_id), dict) else None
        values = _validate_package_pricing_values(
            package_id,
            pricing,
            invalid_status=400,
            existing=existing,
        )
        prices[package_id] = values
        store.set_metadata(RECHARGE_PRICING_METADATA_KEY, prices, connection=connection)
    _sync_pricing_file_mirror()
    return package.model_copy(update=values)


def set_recharge_package_enabled(package_id: str, enabled: bool) -> RechargePackage:
    billing.get_recharge_package(package_id)
    store = get_state_store()
    with store.transaction() as connection:
        current = get_recharge_package(package_id, connection=connection)
        prices = store.get_metadata(RECHARGE_PRICING_METADATA_KEY, connection=connection) or {}
        if not isinstance(prices, dict):
            prices = {}
        entry = {
            "credits": int(current.credits),
            "priceCny": float(current.priceCny),
            "originalPriceCny": float(current.originalPriceCny) if current.originalPriceCny is not None else None,
            "label": current.label,
            "badge": current.badge,
            "enabled": bool(enabled),
            "purchaseUrl": current.purchaseUrl,
        }
        prices[package_id] = entry
        store.set_metadata(RECHARGE_PRICING_METADATA_KEY, prices, connection=connection)
        updated = current.model_copy(update={"enabled": bool(enabled)})
    _sync_pricing_file_mirror()
    return updated


def _recharge_quote_signature(payload: str) -> str:
    try:
        from .auth import recharge_quote_signing_key
    except ImportError:  # pragma: no cover - flat layout fallback
        from auth import recharge_quote_signing_key

    message = f"recharge-quote:{payload}".encode("utf-8")
    return hmac.new(recharge_quote_signing_key(), message, hashlib.sha256).hexdigest()


def _create_recharge_quote(user: UserRecord, package: RechargePackage) -> str:
    values = package.model_dump(include={"credits", "priceCny", "originalPriceCny"})
    expires_at = int(time.time()) + 3600
    payload = encode_base64url(json.dumps([user.id, package.id, values, expires_at]).encode("utf-8"))
    return f"{payload}.{_recharge_quote_signature(payload)}"


def _read_recharge_quote(user: UserRecord, package: RechargePackage, quote: str) -> RechargePackage:
    payload, _, signature = quote.partition(".")
    if not hmac.compare_digest(_recharge_quote_signature(payload).encode("ascii"), signature.encode("utf-8")):
        raise HTTPException(status_code=400, detail="充值报价无效，请刷新充值页面")
    user_id, package_id, values, expires_at = json.loads(decode_base64url(payload))
    if user_id != user.id or package_id != package.id:
        raise HTTPException(status_code=400, detail="充值报价与当前套餐或账号不匹配")
    if expires_at <= time.time():
        raise HTTPException(status_code=409, detail="充值报价已过期。若已付款，请联系客服核对到账")
    return package.model_copy(update=values)


def _coerce_stored_generation_pricing(stored: Any, *, source_label: str) -> GenerationPricing:
    try:
        if not isinstance(stored, dict):
            raise ValueError("pricing metadata must be a JSON object")
        pricing = GenerationPricing(**stored)
        defaults = default_generation_pricing()
        pricing.videoModels = {
            model: pricing.videoModels.get(model, default_price)
            for model, default_price in defaults.videoModels.items()
        }
        pricing.videoResolutionMultipliers = {
            resolution: pricing.videoResolutionMultipliers.get(resolution, default_price)
            for resolution, default_price in defaults.videoResolutionMultipliers.items()
        }
        pricing.imageModels = {
            model: {
                resolution: (pricing.imageModels.get(model) or {}).get(
                    resolution,
                    default_price,
                )
                for resolution, default_price in default_resolutions.items()
            }
            for model, default_resolutions in defaults.imageModels.items()
        }
        pricing.imageUpscale = {
            resolution: pricing.imageUpscale.get(resolution, default_price)
            for resolution, default_price in defaults.imageUpscale.items()
        }
        pricing.novelVideoModels = _merge_nested_prices(pricing.novelVideoModels, defaults.novelVideoModels)
        pricing.videoUpscale = _merge_nested_prices(pricing.videoUpscale, defaults.videoUpscale)
        return validate_generation_pricing(pricing)
    except Exception as exc:
        logger.exception("Invalid generation pricing in %s", source_label)
        if app_config.IS_PRODUCTION or app_config.REQUIRE_STORED_PRICING:
            raise HTTPException(
                status_code=503,
                detail=f"{source_label}模型定价配置无效，已拒绝回退默认价格，请联系管理员核对",
            ) from exc
        return default_generation_pricing()


def load_generation_pricing_with_source(
    *,
    connection: Optional[sqlite3.Connection] = None,
) -> Tuple[GenerationPricing, str]:
    stored = get_state_store().get_metadata(GENERATION_PRICING_METADATA_KEY, connection=connection)
    if stored is not None:
        return _coerce_stored_generation_pricing(stored, source_label="数据库"), "database"
    external = _read_external_pricing_file()
    if external.get("pricing") is not None:
        return _coerce_stored_generation_pricing(external["pricing"], source_label="外部文件"), "file"
    if app_config.REQUIRE_STORED_PRICING:
        raise HTTPException(
            status_code=503,
            detail="模型定价尚未配置，请在后台保存或导入价格配置",
        )
    return default_generation_pricing(), "bootstrap"


def load_generation_pricing() -> GenerationPricing:
    return load_generation_pricing_with_source()[0]


def load_recharge_packages_with_source(
    *,
    connection: Optional[sqlite3.Connection] = None,
) -> Tuple[List[RechargePackage], str, List[str]]:
    raw_db_prices = get_state_store().get_metadata(RECHARGE_PRICING_METADATA_KEY, connection=connection)
    db_prices: Dict[str, Any] = {}
    if raw_db_prices is not None:
        if not isinstance(raw_db_prices, dict):
            if app_config.IS_PRODUCTION or app_config.REQUIRE_STORED_PRICING:
                raise HTTPException(
                    status_code=503,
                    detail="数据库充值套餐定价配置无效，已拒绝回退默认价格，请联系管理员核对",
                )
        else:
            db_prices = raw_db_prices

    external = _read_external_pricing_file()
    file_prices = _extract_packages_map(external.get("packages"), invalid_status=503) if external.get("packages") is not None else {}

    packages: List[RechargePackage] = []
    unconfigured: List[str] = []
    db_count = 0
    file_count = 0
    for package in billing.RECHARGE_PACKAGES:
        if package.id in db_prices:
            try:
                values = _validate_package_pricing_values(package.id, db_prices[package.id], invalid_status=503)
                packages.append(package.model_copy(update=values))
                db_count += 1
                continue
            except HTTPException:
                logger.exception("Invalid stored recharge pricing for %s", package.id)
                if app_config.IS_PRODUCTION or app_config.REQUIRE_STORED_PRICING:
                    raise
        if package.id in file_prices:
            packages.append(package.model_copy(update=file_prices[package.id]))
            file_count += 1
            continue
        unconfigured.append(package.id)
        if app_config.REQUIRE_STORED_PRICING:
            raise HTTPException(
                status_code=503,
                detail=f"充值套餐 {package.id} 定价尚未配置，请在后台保存或导入价格配置",
            )
        packages.append(package)

    if not unconfigured:
        source = "database" if db_count == len(packages) else ("file" if file_count == len(packages) else "database")
    elif len(unconfigured) == len(packages):
        source = "bootstrap"
    else:
        source = "partial"
    return packages, source, unconfigured


def load_recharge_packages(*, connection: Optional[sqlite3.Connection] = None) -> List[RechargePackage]:
    return load_recharge_packages_with_source(connection=connection)[0]


def list_public_recharge_packages() -> List[PublicRechargePackage]:
    return [
        PublicRechargePackage(
            **package.model_dump(
                include={"id", "label", "credits", "priceCny", "originalPriceCny", "badge", "enabled"}
            )
        )
        for package in load_recharge_packages()
        if not package.firstPurchaseOnly
    ]


def _merge_nested_prices(
    stored: Dict[str, Dict[str, int]],
    defaults: Dict[str, Dict[str, int]],
) -> Dict[str, Dict[str, int]]:
    """Stored two-level prices restricted to (and completed from) the defaults."""
    return {
        group: {
            key: (stored.get(group) or {}).get(key, default_price)
            for key, default_price in default_values.items()
        }
        for group, default_values in defaults.items()
    }


def _validate_nested_prices(
    label: str,
    values: Dict[str, Dict[str, int]],
    expected: Dict[str, Dict[str, int]],
) -> None:
    if set(values) != set(expected):
        raise HTTPException(status_code=400, detail=f"{label}定价项目不完整")
    for group, expected_values in expected.items():
        group_values = values.get(group) or {}
        if set(group_values) != set(expected_values):
            raise HTTPException(status_code=400, detail=f"{label} {group} 的定价项目不完整")
        if any(not isinstance(value, int) or value < 1 or value > 1_000_000 for value in group_values.values()):
            raise HTTPException(status_code=400, detail=f"{label}定价必须是 1 到 1,000,000 的整数")


def validate_generation_pricing(pricing: GenerationPricing) -> GenerationPricing:
    defaults = default_generation_pricing()
    _validate_nested_prices("即梦短剧 CLI 视频模型", pricing.novelVideoModels, defaults.novelVideoModels)
    _validate_nested_prices("视频超分", pricing.videoUpscale, defaults.videoUpscale)
    keyed_groups = (
        ("视频模型", pricing.videoModels, defaults.videoModels),
        ("视频分辨率倍率", pricing.videoResolutionMultipliers, defaults.videoResolutionMultipliers),
        ("图片放大", pricing.imageUpscale, defaults.imageUpscale),
    )
    for label, values, expected in keyed_groups:
        if set(values) != set(expected):
            raise HTTPException(status_code=400, detail=f"{label}定价项目不完整")
        if any(not isinstance(value, int) or value < 1 or value > 1_000_000 for value in values.values()):
            raise HTTPException(status_code=400, detail=f"{label}定价必须是 1 到 1,000,000 的整数")
    if set(pricing.imageModels) != set(defaults.imageModels):
        raise HTTPException(status_code=400, detail="图片模型定价项目不完整")
    for model, expected_resolutions in defaults.imageModels.items():
        values = pricing.imageModels.get(model) or {}
        if set(values) != set(expected_resolutions):
            raise HTTPException(status_code=400, detail=f"图片模型 {model} 的分辨率定价不完整")
        if any(not isinstance(value, int) or value < 1 or value > 1_000_000 for value in values.values()):
            raise HTTPException(status_code=400, detail="图片模型定价必须是 1 到 1,000,000 的整数")
    if not isinstance(pricing.multiframePer5Seconds, int) or not 1 <= pricing.multiframePer5Seconds <= 1_000_000:
        raise HTTPException(status_code=400, detail="智能多帧定价必须是 1 到 1,000,000 的整数")
    try:
        credits_per_yuan = float(pricing.arkCreditsPerYuan)
    except (TypeError, ValueError):
        credits_per_yuan = 0.0
    if not 1 <= credits_per_yuan <= 1000:
        raise HTTPException(status_code=400, detail="方舟按条计费倍率必须在 1 到 1000 之间")
    pricing.arkCreditsPerYuan = billing.credits_per_yuan_hundredths(credits_per_yuan) / 100
    if not isinstance(pricing.arkMinimumCredits, int) or not 1 <= pricing.arkMinimumCredits <= 1_000_000:
        raise HTTPException(status_code=400, detail="方舟按条最低积分必须是 1 到 1,000,000 的整数")
    try:
        minimax_credits_per_yuan = float(pricing.minimaxCreditsPerYuan)
    except (TypeError, ValueError):
        minimax_credits_per_yuan = 0.0
    if not 1 <= minimax_credits_per_yuan <= 1000:
        raise HTTPException(status_code=400, detail="MiniMax 按条计费倍率必须在 1 到 1000 之间")
    pricing.minimaxCreditsPerYuan = billing.credits_per_yuan_hundredths(minimax_credits_per_yuan) / 100
    if not isinstance(pricing.minimaxMinimumCredits, int) or not 1 <= pricing.minimaxMinimumCredits <= 1_000_000:
        raise HTTPException(status_code=400, detail="MiniMax 按条最低积分必须是 1 到 1,000,000 的整数")
    if not isinstance(pricing.localVideoPerVideo, int) or not 1 <= pricing.localVideoPerVideo <= 1_000_000:
        raise HTTPException(status_code=400, detail="本地 Wan2.2 每条积分必须是 1 到 1,000,000 的整数")
    try:
        yuan_hint = float(pricing.creditYuanHint)
    except (TypeError, ValueError):
        yuan_hint = 0.0
    if not 0 < yuan_hint <= 100:
        raise HTTPException(status_code=400, detail="积分折合人民币提示必须大于 0 且不超过 100")
    return pricing


def save_generation_pricing(pricing: GenerationPricing) -> GenerationPricing:
    validated = validate_generation_pricing(pricing)
    get_state_store().set_metadata(
        GENERATION_PRICING_METADATA_KEY,
        jsonable_encoder(validated),
    )
    _sync_pricing_file_mirror()
    return validated


def export_pricing_snapshot(*, connection: Optional[sqlite3.Connection] = None) -> PricingSnapshot:
    pricing, pricing_source = load_generation_pricing_with_source(connection=connection)
    packages, packages_source, unconfigured = load_recharge_packages_with_source(connection=connection)
    return PricingSnapshot(
        version=1,
        exportedAt=time.time(),
        pricingSource=pricing_source,
        packagesSource=packages_source,
        unconfiguredPackages=unconfigured,
        strictMode=bool(app_config.REQUIRE_STORED_PRICING),
        pricingFileConfigured=app_config.get_pricing_file_path().is_file(),
        envPurchaseUrls=env_ldxp_product_urls(),
        pricing=pricing,
        packages=packages,
    )


def import_pricing_snapshot(payload: PricingSnapshotImport) -> PricingSnapshot:
    if payload.pricing is None and payload.packages is None:
        raise HTTPException(status_code=400, detail="请至少提供模型定价或充值套餐配置")
    validated_pricing: Optional[GenerationPricing] = None
    if payload.pricing is not None:
        validated_pricing = validate_generation_pricing(payload.pricing.model_copy(deep=True))
        validated_pricing.updatedAt = time.time()
    validated_packages: Dict[str, Dict[str, Any]] = {}
    if payload.packages is not None:
        validated_packages = _extract_packages_map(payload.packages, invalid_status=400)
        if not validated_packages:
            raise HTTPException(status_code=400, detail="充值套餐配置不能为空")

    store = get_state_store()
    with store.transaction() as connection:
        if validated_pricing is not None:
            store.set_metadata(
                GENERATION_PRICING_METADATA_KEY,
                jsonable_encoder(validated_pricing),
                connection=connection,
            )
        if validated_packages:
            existing = store.get_metadata(RECHARGE_PRICING_METADATA_KEY, connection=connection) or {}
            if not isinstance(existing, dict):
                existing = {}
            existing.update(validated_packages)
            store.set_metadata(
                RECHARGE_PRICING_METADATA_KEY,
                existing,
                connection=connection,
            )
    _sync_pricing_file_mirror()
    return export_pricing_snapshot()


def pricing_readiness_status() -> Dict[str, Any]:
    try:
        _pricing, pricing_source = load_generation_pricing_with_source()
        _packages, packages_source, unconfigured = load_recharge_packages_with_source()
        configured = pricing_source in {"database", "file"} and not unconfigured
        return {
            "ok": True,
            "pricingConfigured": configured,
            "pricingSource": pricing_source,
            "packagesSource": packages_source,
        }
    except HTTPException:
        return {
            "ok": False,
            "pricingConfigured": False,
            "pricingSource": "invalid",
            "packagesSource": "invalid",
        }

def load_users() -> Dict[str, UserRecord]:
    users = get_state_store().list_users()
    return {str(data["email"]).lower(): UserRecord(**data) for data in users}


def save_users(users: Dict[str, UserRecord]) -> None:
    """Initialization/migration/test helper; never use for online profile edits."""
    store = get_state_store()
    with store.transaction() as connection:
        for user in users.values():
            store.upsert_user(jsonable_encoder(user), connection=connection)

def revoke_user_sessions(user_id: str) -> UserRecord:
    """Bump the user's token version so every previously issued token fails."""
    store = get_state_store()
    user = UserRecord(**store.update_user_metadata(user_id, increments=("tokenVersion",)))
    logger.info("Revoked all sessions for user %s (tokenVersion=%s)", user.id, user.tokenVersion)
    return user


def load_credit_transactions() -> List[CreditTransaction]:
    return [
        CreditTransaction(**transaction)
        for transaction in get_state_store().list_credit_transactions()
    ]




def user_has_purchased_package(
    user: UserRecord, package_id: str, *, connection: Optional[sqlite3.Connection] = None,
) -> bool:
    return any(
        transaction.get("packageId") == package_id
        for transaction in get_state_store().list_credit_transactions(
            user_id=user.id,
            transaction_type="recharge",
            connection=connection,
        )
    )


def user_has_paid_director_tier(user_id: str) -> bool:
    """Require a completed Plus, Pro or Max purchase through a verified recharge route."""
    eligible_packages = ("creator_500", "studio_1000", "team_3000")
    with get_state_store().connection() as connection:
        return connection.execute(
            """SELECT 1 FROM recharge_requests
               WHERE user_id = ? AND status = 'approved' AND price_cny > 0
                 AND package_id IN (?, ?, ?)
               UNION ALL
               SELECT 1 FROM recharge_codes code JOIN recharge_code_batches batch ON batch.id = code.batch_id
               WHERE code.redeemed_by = ? AND code.redeemed_at IS NOT NULL
                 AND batch.package_id IN (?, ?, ?)
               LIMIT 1""",
            (user_id, *eligible_packages, user_id, *eligible_packages),
        ).fetchone() is not None


def create_credit_transaction(
    user: UserRecord,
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
    return billing.create_credit_transaction(
        user,
        transaction_type,
        amount,
        balance_after,
        description,
        package_id=package_id,
        run_id=run_id,
        price_cny=price_cny,
        original_price_cny=original_price_cny,
    )

def get_user_transactions(user: UserRecord, limit: int = 20) -> List[CreditTransaction]:
    return [
        CreditTransaction(**transaction)
        for transaction in get_state_store().list_credit_transactions(
            user_id=user.id,
            limit=limit,
        )
    ]


def env_ldxp_product_urls() -> Dict[str, str]:
    """All valid shop item URLs declared in DREAMINA_LDXP_PRODUCTS (admin helper)."""
    try:
        products = json.loads(app_config.LDXP_PRODUCTS)
    except ValueError:
        return {}
    if not isinstance(products, dict):
        return {}
    urls: Dict[str, str] = {}
    for package_id, product in products.items():
        if not isinstance(product, dict):
            continue
        url = product.get("url")
        if isinstance(url, str) and LDXP_ITEM_URL_PATTERN.fullmatch(url.strip()):
            urls[str(package_id)] = url.strip()
    return urls


def recharge_product_urls(packages: List[RechargePackage]) -> Dict[str, str]:
    try:
        products = json.loads(app_config.LDXP_PRODUCTS)
    except ValueError:
        products = {}
    if not isinstance(products, dict):
        products = {}
    urls: Dict[str, str] = {}
    for package in packages:
        if package.firstPurchaseOnly or not package.enabled:
            continue
        # 1. Admin-saved purchase URL in SQLite / pricing.json takes precedence.
        if package.purchaseUrl and LDXP_ITEM_URL_PATTERN.fullmatch(package.purchaseUrl):
            urls[package.id] = package.purchaseUrl
            continue
        # 2. Fallback to DREAMINA_LDXP_PRODUCTS env config (requires matching price & credits).
        product = products.get(package.id)
        if not isinstance(product, dict):
            continue
        url = product.get("url")
        if (
            product.get("credits") == package.credits
            and product.get("priceCny") == package.priceCny
            and isinstance(url, str)
            and LDXP_ITEM_URL_PATTERN.fullmatch(url)
        ):
            urls[package.id] = url
    return urls


def build_billing_overview(user: UserRecord) -> BillingOverview:
    store = get_state_store()
    packages = load_recharge_packages()
    trial_available = not user_has_purchased_package(user, billing.FIRST_TRIAL_PACKAGE_ID)
    has_trial_checkout = False
    if trial_available and app_config.ENABLE_REDEEM_RECHARGE:
        with store.connection() as connection:
            has_trial_checkout = find_assigned_trial_checkout(connection, user.id) is not None
    visible_packages = (
        packages
        if is_admin_role(user.role)
        else [package.model_copy(update={"purchaseUrl": None}) for package in packages]
    )
    return BillingOverview(
        balance=user.creditBalance,
        workspacePetAwake=user.lifetimeRechargeCny > 0,
        firstRechargeAvailable=trial_available,
        firstTrialCheckoutAvailable=has_trial_checkout,
        pricing=load_generation_pricing(),
        packages=visible_packages,
        rechargeQuotes=(
            {} if app_config.ENABLE_REDEEM_RECHARGE
            else {
                package.id: _create_recharge_quote(user, package)
                for package in packages
                if package.enabled
            }
        ),
        redeemRechargeEnabled=app_config.ENABLE_REDEEM_RECHARGE,
        rechargeProductUrls=recharge_product_urls(packages) if app_config.ENABLE_REDEEM_RECHARGE else {},
        transactions=get_user_transactions(user),
    )

def find_assigned_trial_checkout(connection: sqlite3.Connection, user_id: str) -> Optional[sqlite3.Row]:
    return connection.execute(
        """SELECT slot.product_url, slot.purchase_pass, batch.credits, batch.price_fen
           FROM first_trial_checkout_slots slot
           JOIN recharge_codes code ON code.id = slot.code_id
           JOIN recharge_code_batches batch ON batch.id = code.batch_id
           WHERE slot.user_id = ? AND slot.active_at IS NOT NULL
             AND code.revoked_at IS NULL AND code.redeemed_at IS NULL""",
        (user_id,),
    ).fetchone()


def get_recharge_package(package_id: str, *, connection: Optional[sqlite3.Connection] = None) -> RechargePackage:
    billing.get_recharge_package(package_id)
    for package in load_recharge_packages(connection=connection):
        if package.id == package_id:
            return package
    raise HTTPException(status_code=400, detail="充值档位不存在")

def calculate_video_credit_cost(
    model: str,
    durations: List[int],
    resolution: str = "720p",
) -> int:
    try:
        from .agent_service import normalize_jimeng_model  # local import: avoids circular dependency
    except ImportError:  # pragma: no cover - flat layout fallback
        from agent_service import normalize_jimeng_model
    pricing = load_generation_pricing()
    return billing.calculate_video_credit_cost(
        model,
        durations,
        normalize_jimeng_model,
        resolution,
        prices=pricing.videoModels,
        resolution_multipliers=pricing.videoResolutionMultipliers,
    )


def calculate_external_provider_credit_cost(request, pricing: Optional[GenerationPricing] = None) -> int:
    """Per-video quote for Ark / local ComfyUI models."""
    try:
        from .dreamina_capabilities import (
            ARK_PROVIDER,
            COMFYUI_PROVIDER,
            MINIMAX_PROVIDER,
            provider_for_model,
            reference_video_total_seconds,
        )
    except ImportError:  # pragma: no cover - flat layout fallback
        from dreamina_capabilities import (
            ARK_PROVIDER,
            COMFYUI_PROVIDER,
            MINIMAX_PROVIDER,
            provider_for_model,
            reference_video_total_seconds,
        )

    pricing = pricing or load_generation_pricing()
    provider = provider_for_model(request.model)
    if provider == ARK_PROVIDER:
        return billing.calculate_ark_credit_cost(
            request.model,
            request.resolution,
            request.ratio,
            int(request.duration or 5),
            reference_video_total_seconds(request),
            credits_per_yuan=pricing.arkCreditsPerYuan,
            minimum_credits=pricing.arkMinimumCredits,
        )
    if provider == MINIMAX_PROVIDER:
        return billing.calculate_minimax_credit_cost(
            request.model,
            request.resolution,
            int(request.duration or 5),
            reference_video_total_seconds(request),
            request.image_count,
            credits_per_yuan=pricing.minimaxCreditsPerYuan,
            minimum_credits=pricing.minimaxMinimumCredits,
        )
    if provider == COMFYUI_PROVIDER:
        return int(pricing.localVideoPerVideo)
    raise HTTPException(status_code=400, detail="该模型不是按条计费模型")


def calculate_generation_credit_cost(request) -> int:
    """Credit cost for a validated :class:`GenerationRequest`."""
    try:
        from .dreamina_capabilities import (
            NOVEL_VIDEO_MODELS,
            is_per_video_priced_model,
            multiframe_total_duration,
        )
    except ImportError:  # pragma: no cover - flat layout fallback
        from dreamina_capabilities import (
            NOVEL_VIDEO_MODELS,
            is_per_video_priced_model,
            multiframe_total_duration,
        )

    task_type = request.task_type
    pricing = load_generation_pricing()
    if is_per_video_priced_model(request.model):
        return calculate_external_provider_credit_cost(request, pricing)
    if request.model in NOVEL_VIDEO_MODELS:
        # jimeng-novel: priced from the site's own table like the dreamina
        # lane, but per model x resolution and linear per second.
        return billing.calculate_novel_video_credit_cost(
            request.model,
            request.resolution,
            int(request.duration or 5),
            prices=pricing.novelVideoModels,
        )
    if task_type in {"text2image", "image2image"}:
        return billing.calculate_image_credit_cost(
            request.model,
            request.resolution,
            request.generate_num,
            prices=pricing.imageModels,
        )
    if task_type == "image_upscale":
        return billing.calculate_image_upscale_credit_cost(
            request.resolution,
            prices=pricing.imageUpscale,
        )
    if task_type == "multiframe2video":
        return billing.calculate_multiframe_credit_cost(
            multiframe_total_duration(request),
            request.resolution,
            price_per_5_seconds=pricing.multiframePer5Seconds,
            resolution_multipliers=pricing.videoResolutionMultipliers,
        )
    duration = int(request.duration or 5)
    return calculate_video_credit_cost(
        request.model,
        [duration],
        request.resolution,
    )

def recharge_user_credits(
    email: str,
    package_id: str,
    *,
    request_id: Optional[str] = None,
    quote: Optional[str] = None,
) -> CreditTransaction:
    store = get_state_store()
    with _data_lock, store.transaction() as connection:
        try:
            user_data = store.get_user(email=email, connection=connection)
        except RecordNotFoundError as exc:
            raise HTTPException(status_code=404, detail="用户不存在") from exc
        user = UserRecord(**user_data)
        package = get_recharge_package(package_id, connection=connection)
        if not package.enabled:
            raise HTTPException(status_code=409, detail="该充值档位暂未开放购买")
        if quote and _read_recharge_quote(user, package, quote) != package:
            raise HTTPException(status_code=409, detail="套餐定价已更新，请关闭付款窗口并刷新后重试")
        if package.firstPurchaseOnly and user_has_purchased_package(user, package.id):
            raise HTTPException(status_code=400, detail="首充体验每位用户限购一次")
        next_balance = user.creditBalance + package.credits
        transaction = create_credit_transaction(
            user,
            "recharge",
            package.credits,
            next_balance,
            f"{package.label}：{package.credits} 积分",
            package_id=package.id,
            run_id=f"recharge:{request_id}" if request_id else None,
            price_cny=package.priceCny,
            original_price_cny=package.originalPriceCny,
        )
        result = store.apply_credit_change(
            user_id=user.id,
            amount=package.credits,
            transaction=jsonable_encoder(transaction),
            user_updates={
                "rechargeCount": user.rechargeCount + 1,
                "lifetimeRechargeCny": round(user.lifetimeRechargeCny + package.priceCny, 2),
            },
            connection=connection,
        )
        return CreditTransaction(**result["transaction"])


def submit_recharge_request(user: UserRecord, package_id: str, quote: Optional[str] = None) -> RechargeRequestRecord:
    store = get_state_store()
    with store.transaction() as connection:
        package = get_recharge_package(package_id, connection=connection)
        if package.firstPurchaseOnly and user_has_purchased_package(user, package.id):
            raise HTTPException(status_code=400, detail="首充体验每位用户限购一次")
        # Users may already have paid the amount displayed before an administrator changed it.
        existing = store.get_pending_recharge_request(user.id, package.id, connection=connection)
        if existing:
            return RechargeRequestRecord(**existing)
        if not package.enabled:
            raise HTTPException(status_code=409, detail="该充值档位暂未开放购买")
        if quote:
            package = _read_recharge_quote(user, package, quote)
        request = RechargeRequestRecord(
            id=f"recharge-request-{int(time.time() * 1000)}-{secrets.token_hex(4)}",
            userId=user.id,
            userEmail=user.email,
            packageId=package.id,
            packageLabel=package.label,
            credits=package.credits,
            priceCny=package.priceCny,
            originalPriceCny=package.originalPriceCny,
            createdAt=time.time(),
        )
        persisted = RechargeRequestRecord(**store.create_recharge_request(
            jsonable_encoder(request),
            connection=connection,
        ))
        if persisted.id == request.id:
            create_admin_recharge_notifications(persisted, connection=connection)
        return persisted


def decide_recharge_request(
    request_id: str,
    decision: RechargeDecision,
    admin: UserRecord,
) -> RechargeRequestRecord:
    store = get_state_store()
    with _data_lock, store.transaction() as connection:
        try:
            request_data = store.get_recharge_request(request_id, connection=connection)
        except RecordNotFoundError as exc:
            raise HTTPException(status_code=404, detail="充值申请不存在") from exc
        request_record = RechargeRequestRecord(**request_data)
        if request_record.status != "pending":
            return request_record
        if decision.approved and request_record.userId == admin.id:
            try:
                acting_admin_data = store.get_user(user_id=admin.id, connection=connection)
            except RecordNotFoundError as exc:
                raise HTTPException(status_code=404, detail="管理员账号不存在") from exc
            if not is_super_admin_role(acting_admin_data.get("role")):
                raise HTTPException(status_code=403, detail="只有超级管理员才能通过自己的充值申请")
        if not decision.approved:
            rejected = store.update_recharge_request(
                request_id,
                status="rejected",
                handled_by=admin.id,
                admin_note=decision.adminNote,
                connection=connection,
            )
            rejected_record = RechargeRequestRecord(**rejected)
            create_user_recharge_notification(
                rejected_record,
                approved=False,
                connection=connection,
            )
            return rejected_record

        package = billing.get_recharge_package(request_record.packageId, include_legacy=True)
        try:
            user_data = store.get_user(user_id=request_record.userId)
        except RecordNotFoundError as exc:
            raise HTTPException(status_code=404, detail="充值用户不存在") from exc
        user = UserRecord(**user_data)
        if package.firstPurchaseOnly and user_has_purchased_package(user, package.id):
            raise HTTPException(status_code=409, detail="首充体验每位用户限购一次")
        transaction = create_credit_transaction(
            user,
            "recharge",
            request_record.credits,
            user.creditBalance + request_record.credits,
            f"管理员确认充值：{request_record.packageLabel} / {request_record.credits} 积分",
            package_id=package.id,
            run_id=f"recharge:{request_record.id}",
            price_cny=request_record.priceCny,
            original_price_cny=request_record.originalPriceCny,
        )
        store.apply_credit_change(
            user_id=user.id,
            amount=request_record.credits,
            transaction=jsonable_encoder(transaction),
            user_updates={
                "rechargeCount": user.rechargeCount + 1,
                "lifetimeRechargeCny": round(user.lifetimeRechargeCny + request_record.priceCny, 2),
            },
            connection=connection,
        )
        approved = store.update_recharge_request(
            request_id,
            status="approved",
            handled_by=admin.id,
            admin_note=decision.adminNote,
            connection=connection,
        )
        approved_record = RechargeRequestRecord(**approved)
        create_user_recharge_notification(
            approved_record,
            approved=True,
            connection=connection,
        )
        return approved_record


def grant_admin_self_credits(
    admin: UserRecord,
    payload: AdminSelfGrantPayload,
) -> AdminSelfGrantResult:
    store = get_state_store()
    with _data_lock:
        try:
            admin_data = store.get_user(user_id=admin.id)
        except RecordNotFoundError as exc:
            raise HTTPException(status_code=404, detail="管理员账号不存在") from exc
        current_admin = UserRecord(**admin_data)
        if not is_super_admin_role(current_admin.role):
            raise HTTPException(status_code=403, detail="只有超级管理员才能给自己增加积分")

        run_id = f"admin-grant:{current_admin.id}:{payload.idempotencyKey}"
        transaction = create_credit_transaction(
            current_admin,
            "admin_grant",
            payload.amount,
            current_admin.creditBalance + payload.amount,
            f"管理员自助加分：{payload.reason}",
            run_id=run_id,
        )
        result = store.apply_credit_change(
            user_id=current_admin.id,
            amount=payload.amount,
            transaction=jsonable_encoder(transaction),
        )
        refreshed_admin = UserRecord(**store.get_user(user_id=current_admin.id))
        return AdminSelfGrantResult(
            billing=build_billing_overview(refreshed_admin),
            transaction=CreditTransaction(**result["transaction"]),
        )


def grant_user_credits(
    admin: UserRecord,
    user_id: str,
    payload: AdminSelfGrantPayload,
) -> AdminUserGrantResult:
    store = get_state_store()
    with _data_lock:
        try:
            current_admin = UserRecord(**store.get_user(user_id=admin.id))
        except RecordNotFoundError as exc:
            raise HTTPException(status_code=404, detail="管理员账号不存在") from exc
        if not is_admin_role(current_admin.role):
            raise HTTPException(status_code=403, detail="需要管理员权限")

        try:
            target_user = UserRecord(**store.get_user(user_id=user_id))
        except RecordNotFoundError as exc:
            raise HTTPException(status_code=404, detail="用户不存在") from exc

        if target_user.id == current_admin.id and not is_super_admin_role(current_admin.role):
            raise HTTPException(status_code=403, detail="只有超级管理员才能给自己增加积分")

        run_id = (
            f"admin-user-grant:{current_admin.id}:{target_user.id}:"
            f"{payload.idempotencyKey}"
        )
        transaction = create_credit_transaction(
            target_user,
            "admin_grant",
            payload.amount,
            target_user.creditBalance + payload.amount,
            (
                f"管理员加分：{payload.reason}"
                f"（操作人：{current_admin.email}）"
            ),
            run_id=run_id,
        )
        try:
            result = store.apply_credit_change(
                user_id=target_user.id,
                amount=payload.amount,
                transaction=jsonable_encoder(transaction),
            )
        except IdempotencyConflictError as exc:
            raise HTTPException(status_code=409, detail="该加分请求与已完成操作冲突") from exc

        refreshed_user = UserRecord(**store.get_user(user_id=target_user.id))
        return AdminUserGrantResult(
            user=user_to_public(refreshed_user),
            transaction=CreditTransaction(**result["transaction"]),
        )


def update_user_role(
    actor: UserRecord,
    user_id: str,
    target_role: str,
) -> UserRecord:
    """Promote or demote a regular user between ``user`` and ``admin`` (super_admin only)."""
    store = get_state_store()
    with _data_lock:
        try:
            current_actor = UserRecord(**store.get_user(user_id=actor.id))
        except RecordNotFoundError as exc:
            raise HTTPException(status_code=404, detail="管理员账号不存在") from exc
        if not is_super_admin_role(current_actor.role):
            raise HTTPException(status_code=403, detail="只有超级管理员可以修改用户角色")

        normalized_role = (target_role or "").strip()
        if normalized_role not in ASSIGNABLE_ROLES:
            raise HTTPException(status_code=400, detail="只能将用户设置为普通用户或管理员")

        try:
            target_user = UserRecord(**store.get_user(user_id=user_id))
        except RecordNotFoundError as exc:
            raise HTTPException(status_code=404, detail="用户不存在") from exc

        if target_user.id == current_actor.id or is_super_admin_role(target_user.role):
            raise HTTPException(status_code=403, detail="超级管理员角色唯一且不可修改")

        updated = UserRecord(**store.update_user_role(target_user.id, normalized_role))
        logger.info(
            "Super admin %s updated user %s role from %s to %s",
            current_actor.email,
            updated.email,
            target_user.role,
            updated.role,
        )
        return updated






def settle_run_refund(run: AgentRun, amount: int, description: str) -> CreditTransaction:
    if amount <= 0:
        raise ValueError("Refund amount must be positive")
    store = get_state_store()
    try:
        user_data = store.get_user(user_id=run.userId)
    except RecordNotFoundError as exc:
        raise HTTPException(status_code=404, detail="用户不存在") from exc
    user = UserRecord(**user_data)
    settled_run = run.model_copy(deep=True)
    settled_run.creditRefund = amount
    settled_run.creditRefundedAt = time.time()
    settled_run.updatedAt = time.time()
    transaction = create_credit_transaction(
        user,
        "refund",
        amount,
        user.creditBalance + amount,
        description,
        run_id=run.id,
    )

    with store.transaction() as connection:
        result = store.apply_credit_change(
            user_id=run.userId,
            amount=amount,
            transaction=jsonable_encoder(transaction),
            run=jsonable_encoder(settled_run),
            connection=connection,
        )
        if not result["applied"]:
            # Repair the run marker if an older process committed the refund
            # transaction but crashed before persisting creditRefundedAt.
            settled_run.creditRefund = int(result["transaction"]["amount"])
            try:
                from .agent_service import agent_run_storage_payload  # local import: avoids circular dependency
            except ImportError:  # pragma: no cover - flat layout fallback
                from agent_service import agent_run_storage_payload

            store.upsert_agent_run(agent_run_storage_payload(settled_run), connection=connection)

    run.creditRefund = settled_run.creditRefund
    run.creditRefundedAt = settled_run.creditRefundedAt
    run.updatedAt = settled_run.updatedAt
    try:
        from .agent_service import agent_run_storage_payload, publish_run_event  # local import: avoids circular dependency
        from .runtime_state import agent_runs  # local import keeps module import graph acyclic
    except ImportError:  # pragma: no cover - flat layout fallback
        from agent_service import agent_run_storage_payload, publish_run_event
        from runtime_state import agent_runs

    agent_runs[run.id] = run
    publish_run_event(agent_run_storage_payload(run))
    return CreditTransaction(**result["transaction"])

def ensure_default_admin() -> None:
    with _data_lock:
        store = get_state_store()
        users = load_users()
        if DEFAULT_ADMIN_EMAIL in users:
            promoted = store.ensure_sole_super_admin(DEFAULT_ADMIN_EMAIL)
            if promoted and users[DEFAULT_ADMIN_EMAIL].role != SUPER_ADMIN_ROLE:
                logger.info("Promoted default admin %s to sole super_admin.", DEFAULT_ADMIN_EMAIL)
            return
        if not DEFAULT_ADMIN_PASSWORD:
            message = "DREAMINA_ADMIN_PASSWORD must be set before creating the default admin user"
            if app_config.IS_PRODUCTION:
                raise RuntimeError(message)
            logger.warning("%s. Skipping default admin creation in development.", message)
            return

        created_at = time.time()
        users[DEFAULT_ADMIN_EMAIL] = UserRecord(
            id=f"user-{secrets.token_hex(8)}",
            name="Dreamina 管理员",
            email=DEFAULT_ADMIN_EMAIL,
            passwordHash=hash_password(DEFAULT_ADMIN_PASSWORD),
            role=SUPER_ADMIN_ROLE,
            status="active",
            creditBalance=FIRST_REGISTER_BONUS_CREDITS,
            createdAt=created_at,
            emailVerifiedAt=created_at,
        )
        bonus_transaction = create_credit_transaction(
            users[DEFAULT_ADMIN_EMAIL],
            "bonus",
            FIRST_REGISTER_BONUS_CREDITS,
            FIRST_REGISTER_BONUS_CREDITS,
            "首次注册赠送积分",
            run_id=f"registration:{users[DEFAULT_ADMIN_EMAIL].id}",
        )
        with store.transaction() as connection:
            store.upsert_user(
                jsonable_encoder(users[DEFAULT_ADMIN_EMAIL]),
                connection=connection,
            )
            store.append_credit_transaction(
                jsonable_encoder(bonus_transaction),
                connection=connection,
            )
        store.ensure_sole_super_admin(DEFAULT_ADMIN_EMAIL)
    logger.info("Default super admin user created: %s", DEFAULT_ADMIN_EMAIL)
