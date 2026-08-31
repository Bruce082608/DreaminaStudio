"""User persistence, credit ledger and recharge workflows."""
import logging
import secrets
import time
from typing import Dict, List, Optional

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder

try:
    from . import app_config
    from . import billing
    from .app_config import (
        DEFAULT_ADMIN_EMAIL,
        DEFAULT_ADMIN_PASSWORD,
        get_state_store,
    )
    from .auth import hash_password, user_to_public
    from .billing import (
        BillingOverview,
        CreditTransaction,
        FIRST_REGISTER_BONUS_CREDITS,
        GenerationPricing,
        RechargePackage,
        default_generation_pricing,
    )
    from .notification_service import create_admin_recharge_notifications, create_user_recharge_notification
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
    from auth import hash_password, user_to_public
    from billing import (
        BillingOverview,
        CreditTransaction,
        FIRST_REGISTER_BONUS_CREDITS,
        GenerationPricing,
        RechargePackage,
        default_generation_pricing,
    )
    from notification_service import create_admin_recharge_notifications, create_user_recharge_notification
    from runtime_state import _data_lock
    from schemas import *  # noqa: F401,F403
    from schemas import RechargeRequestRecord, UserRecord
    from state_store import IdempotencyConflictError, RecordNotFoundError

logger = logging.getLogger("dreamina_backend")

GENERATION_PRICING_METADATA_KEY = "generation-pricing-v1"


def load_generation_pricing() -> GenerationPricing:
    stored = get_state_store().get_metadata(GENERATION_PRICING_METADATA_KEY)
    if not stored:
        return default_generation_pricing()
    try:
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
        return validate_generation_pricing(pricing)
    except Exception:
        logger.exception("Invalid generation pricing metadata; using defaults")
        return default_generation_pricing()


def validate_generation_pricing(pricing: GenerationPricing) -> GenerationPricing:
    defaults = default_generation_pricing()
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
    return pricing


def save_generation_pricing(pricing: GenerationPricing) -> GenerationPricing:
    validated = validate_generation_pricing(pricing)
    get_state_store().set_metadata(
        GENERATION_PRICING_METADATA_KEY,
        jsonable_encoder(validated),
    )
    return validated

def load_users() -> Dict[str, UserRecord]:
    users = get_state_store().list_users()
    return {str(data["email"]).lower(): UserRecord(**data) for data in users}


def save_users(users: Dict[str, UserRecord]) -> None:
    store = get_state_store()
    with store.transaction() as connection:
        for user in users.values():
            store.upsert_user(jsonable_encoder(user), connection=connection)

def revoke_user_sessions(user_id: str) -> UserRecord:
    """Bump the user's token version so every previously issued token fails."""
    store = get_state_store()
    user = UserRecord(**store.get_user(user_id=user_id))
    user.tokenVersion = int(getattr(user, "tokenVersion", 0) or 0) + 1
    store.upsert_user(jsonable_encoder(user))
    logger.info("Revoked all sessions for user %s (tokenVersion=%s)", user.id, user.tokenVersion)
    return user


def load_credit_transactions() -> List[CreditTransaction]:
    return [
        CreditTransaction(**transaction)
        for transaction in get_state_store().list_credit_transactions()
    ]




def user_has_purchased_package(user: UserRecord, package_id: str) -> bool:
    return any(
        transaction.get("packageId") == package_id
        for transaction in get_state_store().list_credit_transactions(
            user_id=user.id,
            transaction_type="recharge",
        )
    )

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


def build_billing_overview(user: UserRecord) -> BillingOverview:
    return BillingOverview(
        balance=user.creditBalance,
        firstRechargeAvailable=not user_has_purchased_package(
            user,
            billing.FIRST_TRIAL_PACKAGE_ID,
        ),
        pricing=load_generation_pricing(),
        packages=billing.RECHARGE_PACKAGES,
        transactions=get_user_transactions(user),
    )

def get_recharge_package(package_id: str) -> RechargePackage:
    return billing.get_recharge_package(package_id)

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


def calculate_generation_credit_cost(request) -> int:
    """Credit cost for a validated official-CLI :class:`GenerationRequest`."""
    try:
        from .dreamina_capabilities import multiframe_total_duration
    except ImportError:  # pragma: no cover - flat layout fallback
        from dreamina_capabilities import multiframe_total_duration

    task_type = request.task_type
    pricing = load_generation_pricing()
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
) -> CreditTransaction:
    with _data_lock:
        try:
            user_data = get_state_store().get_user(email=email)
        except RecordNotFoundError as exc:
            raise HTTPException(status_code=404, detail="用户不存在") from exc
        user = UserRecord(**user_data)
        package = get_recharge_package(package_id)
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
        result = get_state_store().apply_credit_change(
            user_id=user.id,
            amount=package.credits,
            transaction=jsonable_encoder(transaction),
            user_updates={
                "rechargeCount": user.rechargeCount + 1,
                "lifetimeRechargeCny": round(user.lifetimeRechargeCny + package.priceCny, 2),
            },
        )
        return CreditTransaction(**result["transaction"])


def submit_recharge_request(user: UserRecord, package_id: str) -> RechargeRequestRecord:
    package = get_recharge_package(package_id)
    store = get_state_store()
    if package.firstPurchaseOnly and user_has_purchased_package(user, package.id):
        raise HTTPException(status_code=400, detail="首充体验每位用户限购一次")
    for existing in store.list_recharge_requests(user_id=user.id, status="pending", limit=50):
        if existing["packageId"] == package.id:
            return RechargeRequestRecord(**existing)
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
    with store.transaction() as connection:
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

        package = get_recharge_package(request_record.packageId)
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
        if current_admin.role != "admin":
            raise HTTPException(status_code=403, detail="需要管理员权限")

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
        if current_admin.role != "admin":
            raise HTTPException(status_code=403, detail="需要管理员权限")

        try:
            target_user = UserRecord(**store.get_user(user_id=user_id))
        except RecordNotFoundError as exc:
            raise HTTPException(status_code=404, detail="用户不存在") from exc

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
        users = load_users()
        if DEFAULT_ADMIN_EMAIL in users:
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
            role="admin",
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
        store = get_state_store()
        with store.transaction() as connection:
            store.upsert_user(
                jsonable_encoder(users[DEFAULT_ADMIN_EMAIL]),
                connection=connection,
            )
            store.append_credit_transaction(
                jsonable_encoder(bonus_transaction),
                connection=connection,
            )
    logger.info("Default admin user created: %s", DEFAULT_ADMIN_EMAIL)
