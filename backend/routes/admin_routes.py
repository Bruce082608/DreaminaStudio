"""Admin console routes.

Route bodies were moved verbatim from the legacy monolithic main.py, so this
module imports the domain layers with wildcards to keep bare-name references
resolving exactly as before. Patchable singletons and constants are referenced
through their owning modules at call time.
"""
import functools
import hashlib
import logging
import sqlite3
import time
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

try:
    from .. import agent_service, manual_reconciliation, runtime_state, video_service
    from ..agent_service import (
        agent_run_with_queue_info,
        agent_settings_to_public,
        jimeng_account_pool,
        load_agent_run_from_store,
        normalize_default_video_model,
        normalize_jimeng_model,
        sync_run_from_shots,
    )
    from ..app_config import get_state_store
    from ..auth import user_to_public
    from ..billing import (
        CreditTransaction,
        GenerationPricing,
        PricingSnapshot,
        PricingSnapshotImport,
        RechargePackage,
        RechargePackageEnabledUpdate,
        RechargePackagePricing,
    )
    from ..billing_service import (
        export_pricing_snapshot,
        grant_admin_self_credits,
        grant_user_credits,
        import_pricing_snapshot,
        load_credit_transactions,
        load_generation_pricing,
        load_users,
        revoke_user_sessions,
        save_generation_pricing,
        save_recharge_package_pricing,
        set_recharge_package_enabled,
        update_user_role,
    )
    from ..deps import require_admin, require_super_admin, revalidate_admin
    from ..jimeng_account_pool import JimengAccountInUse, JimengAccountPoolError, JimengLoginAlreadyRunning
    from ..jimeng_cli import get_account_snapshot
    from ..notification_service import (
        get_qq_bot_access_token,
        publish_account_change,
        publish_site_control,
        publish_notification_event,
        send_qq_group_message,
        validate_qq_notification_settings,
    )
    from ..roles import is_admin_role, is_super_admin_role
    from ..schemas import (
        ADMIN_BANNER_TYPE,
        AdminNotificationSendPayload,
        AdminNotificationSendResult,
        AdminSentBannerPage,
        AdminSelfGrantPayload,
        AdminSelfGrantResult,
        AdminUserGrantResult,
        AdminUserRoleUpdatePayload,
        AdminUserRoleUpdateResult,
        AgentRun,
        AgentSettings,
        AgentSettingsPublic,
        AgentSettingsUpdate,
        ConfirmUndeliveredPayload,
        JimengAccountCreatePayload,
        JimengAccountEnabledUpdate,
        NotificationSettings,
        NotificationSettingsPublic,
        NotificationSettingsUpdate,
        PublicUser,
        RECHARGE_CLOSED_MESSAGE,
        REGISTRATION_CLOSED_MESSAGE,
        SUBMISSION_CONTROL_METADATA_KEY,
        SUBMISSION_PAUSED_MESSAGE,
        SubmissionControlAdminResult,
        SubmissionControlPublic,
        SubmissionControlUpdate,
        UserRecord,
    )
    from ..settings_service import (
        load_agent_settings,
        load_notification_settings,
        load_submission_control,
        notification_id_for,
        notification_settings_public,
        save_agent_settings,
        save_notification_settings,
    )
    from ..state_store import IdempotencyConflictError, RecordNotFoundError
    from ..runtime_state import agent_runs, agent_submission_lock, shots_db
except ImportError:  # pragma: no cover - flat layout fallback
    import agent_service, manual_reconciliation, runtime_state, video_service
    from agent_service import (
        agent_run_with_queue_info,
        agent_settings_to_public,
        jimeng_account_pool,
        load_agent_run_from_store,
        normalize_default_video_model,
        normalize_jimeng_model,
        sync_run_from_shots,
    )
    from app_config import get_state_store
    from auth import user_to_public
    from billing import (
        CreditTransaction,
        GenerationPricing,
        PricingSnapshot,
        PricingSnapshotImport,
        RechargePackage,
        RechargePackageEnabledUpdate,
        RechargePackagePricing,
    )
    from billing_service import (
        export_pricing_snapshot,
        grant_admin_self_credits,
        grant_user_credits,
        import_pricing_snapshot,
        load_credit_transactions,
        load_generation_pricing,
        load_users,
        revoke_user_sessions,
        save_generation_pricing,
        save_recharge_package_pricing,
        set_recharge_package_enabled,
        update_user_role,
    )
    from deps import require_admin, require_super_admin, revalidate_admin
    from jimeng_account_pool import JimengAccountInUse, JimengAccountPoolError, JimengLoginAlreadyRunning
    from jimeng_cli import get_account_snapshot
    from notification_service import (
        get_qq_bot_access_token,
        publish_account_change,
        publish_site_control,
        publish_notification_event,
        send_qq_group_message,
        validate_qq_notification_settings,
    )
    from roles import is_admin_role, is_super_admin_role
    from schemas import (
        ADMIN_BANNER_TYPE,
        AdminNotificationSendPayload,
        AdminNotificationSendResult,
        AdminSentBannerPage,
        AdminSelfGrantPayload,
        AdminSelfGrantResult,
        AdminUserGrantResult,
        AdminUserRoleUpdatePayload,
        AdminUserRoleUpdateResult,
        AgentRun,
        AgentSettings,
        AgentSettingsPublic,
        AgentSettingsUpdate,
        ConfirmUndeliveredPayload,
        JimengAccountCreatePayload,
        JimengAccountEnabledUpdate,
        NotificationSettings,
        NotificationSettingsPublic,
        NotificationSettingsUpdate,
        PublicUser,
        RECHARGE_CLOSED_MESSAGE,
        REGISTRATION_CLOSED_MESSAGE,
        SUBMISSION_CONTROL_METADATA_KEY,
        SUBMISSION_PAUSED_MESSAGE,
        SubmissionControlAdminResult,
        SubmissionControlPublic,
        SubmissionControlUpdate,
        UserRecord,
    )
    from settings_service import (
        load_agent_settings,
        load_notification_settings,
        load_submission_control,
        notification_id_for,
        notification_settings_public,
        save_agent_settings,
        save_notification_settings,
    )
    from state_store import IdempotencyConflictError, RecordNotFoundError
    from runtime_state import agent_runs, agent_submission_lock, shots_db

logger = logging.getLogger("dreamina_backend")

router = APIRouter()

try:
    from .. import novel_model_catalog, provider_health
    from ..performance import run_blocking
    from ..model_availability import ModelAvailability, ModelAvailabilityUpdate, load_model_availability, set_model_availability
except ImportError:  # pragma: no cover
    import novel_model_catalog
    import provider_health
    from performance import run_blocking
    from model_availability import ModelAvailability, ModelAvailabilityUpdate, load_model_availability, set_model_availability


@router.get("/admin/models/availability", response_model=ModelAvailability)
def get_admin_model_availability(_: UserRecord = Depends(require_admin)):
    return load_model_availability()


@router.patch("/admin/models/availability/{model}", response_model=ModelAvailability)
async def update_model_availability(
    model: str, payload: ModelAvailabilityUpdate, admin: UserRecord = Depends(require_admin),
):
    # Serialize listing changes with new submissions; already accepted work
    # keeps its original model and is allowed to finish.
    async with agent_submission_lock:
        return set_model_availability(
            model, payload.enabled,
            authorize=lambda store, connection: revalidate_admin(store, admin, connection),
        )


@router.get("/admin/models/official")
def get_official_model_catalog(_: UserRecord = Depends(require_admin)):
    """Progress and last result of the official catalog check."""
    return novel_model_catalog.catalog_status()


@router.post("/admin/models/official/scan", status_code=202)
async def scan_official_model_catalog(_: UserRecord = Depends(require_admin)):
    """Read the official 即梦短剧 CLI catalog in the background."""
    return novel_model_catalog.start_scan()


@router.post("/admin/models/official")
async def register_official_model(
    payload: novel_model_catalog.ModelRegistration, admin: UserRecord = Depends(require_admin),
):
    """Add a detected model (unlisted), or update one the site already has."""
    # New submissions wait, so none can see half-updated tables.
    async with agent_submission_lock:
        return await run_blocking(
            'model_register', functools.partial(novel_model_catalog.register_model, payload, actor=admin.email),
        )


class ProviderLockTarget(BaseModel):
    key: str = Field(min_length=1, max_length=160)


@router.get("/admin/provider-locks")
def get_provider_locks(_: UserRecord = Depends(require_admin)):
    """Generation channels users cannot select right now, with the real reason."""
    return {"locks": provider_health.describe_locks()}


@router.post("/admin/provider-locks/clear")
async def clear_provider_lock(payload: ProviderLockTarget, _: UserRecord = Depends(require_admin)):
    """The cause is fixed: let users select the models again."""
    if not await run_blocking('provider_lock_clear', provider_health.clear_lock, payload.key):
        raise HTTPException(status_code=404, detail="该通道已经恢复，无需重复操作")
    return {"locks": await run_blocking('provider_locks', provider_health.describe_locks)}


@router.put("/admin/recharge-packages/{package_id}", response_model=RechargePackage)
def update_recharge_package_pricing(
    package_id: str, payload: RechargePackagePricing, actor: UserRecord = Depends(require_admin),
):
    return save_recharge_package_pricing(package_id, payload, actor)


@router.patch("/admin/recharge-packages/{package_id}/enabled", response_model=RechargePackage)
def update_recharge_package_enabled(
    package_id: str, payload: RechargePackageEnabledUpdate, actor: UserRecord = Depends(require_admin),
):
    return set_recharge_package_enabled(package_id, payload.enabled, actor)


@router.get("/admin/credit-transactions", response_model=List[CreditTransaction])
def get_admin_credit_transactions(
    transaction_type: Optional[str] = None,
    user_id: Optional[str] = None,
    limit: int = 200,
    funding_only: bool = False,
    before: Optional[str] = Query(default=None, max_length=128),
    _: UserRecord = Depends(require_admin),
):
    if before and not (funding_only or user_id):
        raise HTTPException(status_code=400, detail="请指定用户或切换到充值与加分流水")
    bounded_limit = min(max(int(limit), 1), 500)
    return [
        CreditTransaction(**item)
        for item in get_state_store().list_credit_transactions(
            user_id=user_id,
            transaction_type=transaction_type,
            limit=bounded_limit,
            funding_only=funding_only,
            before_id=before or None,
        )
    ]


@router.get("/admin/pricing", response_model=GenerationPricing)
def get_generation_pricing(_: UserRecord = Depends(require_admin)):
    return load_generation_pricing()


@router.put("/admin/pricing", response_model=GenerationPricing)
def update_generation_pricing(
    payload: GenerationPricing,
    actor: UserRecord = Depends(require_admin),
):
    payload.updatedAt = time.time()
    return save_generation_pricing(payload, actor=actor)


@router.get("/admin/pricing/snapshot", response_model=PricingSnapshot)
def get_pricing_snapshot(
    response: Response,
    _: UserRecord = Depends(require_admin),
):
    response.headers["Cache-Control"] = "no-store"
    return export_pricing_snapshot()


@router.put("/admin/pricing/snapshot", response_model=PricingSnapshot)
def put_pricing_snapshot(
    payload: PricingSnapshotImport,
    response: Response,
    actor: UserRecord = Depends(require_admin),
):
    response.headers["Cache-Control"] = "no-store"
    return import_pricing_snapshot(payload, actor)


@router.post("/admin/billing/self-grant", response_model=AdminSelfGrantResult)
def create_admin_self_grant(
    payload: AdminSelfGrantPayload,
    admin: UserRecord = Depends(require_super_admin),
):
    result = grant_admin_self_credits(admin, payload)
    publish_account_change(admin.id)
    return result


@router.get("/admin/users", response_model=List[PublicUser])
def get_users(_: UserRecord = Depends(require_admin)):
    users = load_users()
    return sorted(
        [user_to_public(user) for user in users.values()],
        key=lambda user: user.createdAt,
        reverse=True,
    )


@router.get("/admin/notifications/banners", response_model=AdminSentBannerPage)
def get_sent_banners(
    response: Response,
    limit: int = Query(default=10, ge=1, le=50),
    offset: int = Query(default=0, ge=0, le=2**63 - 1),
    _: UserRecord = Depends(require_admin),
):
    response.headers["Cache-Control"] = "no-store"
    banners = get_state_store().list_sent_banners(limit=limit + 1, offset=offset)
    return {"items": banners[:limit], "hasMore": len(banners) > limit}


@router.post("/admin/notifications", response_model=AdminNotificationSendResult)
def send_admin_notification(
    payload: AdminNotificationSendPayload,
    admin: UserRecord = Depends(require_admin),
):
    store = get_state_store()
    batch_digest = hashlib.sha256(
        f"{admin.id}:{payload.idempotencyKey}".encode("utf-8")
    ).hexdigest()[:24]
    batch_id = f"admin-message-{batch_digest}"
    notification_type = ADMIN_BANNER_TYPE if payload.presentation == "banner" else "admin_message"

    with store.transaction() as connection:
        revalidate_admin(store, admin, connection)
        if payload.audience == "user":
            try:
                recipients = [
                    store.get_user(
                        user_id=payload.recipientUserId,
                        connection=connection,
                    )
                ]
            except RecordNotFoundError as exc:
                raise HTTPException(status_code=404, detail="接收用户不存在") from exc
        else:
            recipients = store.list_users(status="active", connection=connection)
            if payload.expectedRecipientCount is not None and payload.expectedRecipientCount != len(recipients):
                raise HTTPException(status_code=409, detail="正常账号数量已变化，请同步数据并重新确认接收范围")

        if not recipients:
            raise HTTPException(status_code=400, detail="没有可接收通知的用户")

        sent_at = time.time()
        created_notifications = []
        for recipient in recipients:
            event_key = f"admin-message:{batch_id}:{recipient['id']}"
            created_notification = store.create_notification(
                    {
                        "id": notification_id_for(event_key),
                        "eventKey": event_key,
                        "recipientUserId": recipient["id"],
                        "type": notification_type,
                        "severity": "info",
                        "title": payload.title,
                        "message": payload.message,
                        "actionPath": payload.actionPath,
                        "actionLabel": payload.actionLabel,
                        "bannerColor": payload.bannerColor,
                        "entityId": batch_id,
                        "createdAt": sent_at,
                        "senderAdminId": admin.id,
                    },
                    connection=connection,
                )
            created_notifications.append(created_notification)
    for notification in created_notifications:
        if notification.get("bannerDismissedAt") is None:
            publish_notification_event(notification)

    return AdminNotificationSendResult(
        audience=payload.audience,
        recipientUserId=payload.recipientUserId if payload.audience == "user" else None,
        batchId=batch_id,
        notifiedUsers=len(created_notifications),
        sentAt=float(created_notifications[0]["createdAt"]),
    )


@router.post("/admin/users/{user_id}/credits", response_model=AdminUserGrantResult)
def create_admin_user_grant(
    user_id: str,
    payload: AdminSelfGrantPayload,
    admin: UserRecord = Depends(require_admin),
):
    result = grant_user_credits(admin, user_id, payload)
    publish_account_change(user_id)
    return result


@router.put("/admin/users/{user_id}/role", response_model=AdminUserRoleUpdateResult)
def update_admin_user_role(
    user_id: str,
    payload: AdminUserRoleUpdatePayload,
    super_admin: UserRecord = Depends(require_super_admin),
):
    updated = update_user_role(super_admin, user_id, payload.role)
    publish_account_change(user_id)
    return AdminUserRoleUpdateResult(user=user_to_public(updated))


@router.post("/admin/users/{user_id}/revoke-sessions")
def admin_revoke_user_sessions(
    user_id: str,
    admin: UserRecord = Depends(require_admin),
):
    """Bumps the target user's token version, invalidating every device."""
    store = get_state_store()
    try:
        with store.transaction() as connection:
            actor = revalidate_admin(store, admin, connection)
            target = store.get_user(user_id=user_id, connection=connection)
            if is_super_admin_role(target.get("role")) and not is_super_admin_role(actor.role):
                raise HTTPException(status_code=403, detail="只有超级管理员可以操作超级管理员账号")
            updated = revoke_user_sessions(user_id, connection=connection)
    except RecordNotFoundError as exc:
        raise HTTPException(status_code=404, detail="用户不存在") from exc
    publish_account_change(user_id)
    return {"user": user_to_public(updated), "tokenVersion": updated.tokenVersion}


@router.get("/admin/agent/runs", response_model=List[AgentRun])
def get_admin_agent_runs(
    status: Optional[str] = None,
    user_id: Optional[str] = None,
    limit: int = 500,
    before: Optional[str] = Query(default=None, max_length=160),
    q: str = Query(default="", max_length=200),
    _: UserRecord = Depends(require_super_admin),
):
    allowed_statuses = {
        "queued",
        "generating",
        "reconciling",
        "completed",
        "failed",
        "cancelled",
        "active",
    }
    if status and status not in allowed_statuses:
        raise HTTPException(status_code=400, detail="不支持的任务状态")
    bounded_limit = min(max(int(limit), 1), 1000)
    persisted_runs = get_state_store().list_agent_runs(
        user_id=user_id,
        statuses=["queued", "generating", "reconciling"] if status == "active" else [status] if status else None,
        limit=bounded_limit,
        order_by_created=True,
        before_id=before,
        search=q,
    )
    return video_service.hydrate_runs(persisted_runs)


@router.post("/admin/agent/runs/{run_id}/stop-reconciliation", response_model=AgentRun)
def stop_agent_run_reconciliation(
    run_id: str,
    admin: UserRecord = Depends(require_super_admin),
):
    return agent_service.stop_reconciling_run(
        run_id, authorize=lambda store, connection: revalidate_admin(store, admin, connection, super_admin=True),
    )


@router.post("/admin/agent/runs/{run_id}/confirm-undelivered", response_model=AgentRun)
def confirm_undelivered_run(
    run_id: str,
    payload: ConfirmUndeliveredPayload,
    admin: UserRecord = Depends(require_super_admin),
):
    return manual_reconciliation.confirm_undelivered(run_id, payload, admin)


@router.get("/admin/submission-control", response_model=SubmissionControlAdminResult)
def get_admin_submission_control(_: UserRecord = Depends(require_admin)):
    return SubmissionControlAdminResult(**load_submission_control().model_dump())


@router.put("/admin/submission-control", response_model=SubmissionControlAdminResult)
async def update_submission_control(
    payload: SubmissionControlUpdate,
    admin: UserRecord = Depends(require_admin),
):
    notified_users = 0
    pause_notices = []
    async with agent_submission_lock:
        store = get_state_store()
        with store.transaction() as connection:
            revalidate_admin(store, admin, connection)
            current = load_submission_control(connection=connection)
            next_paused = current.paused if payload.paused is None else payload.paused
            next_registration_enabled = (
                current.registrationEnabled
                if payload.registrationEnabled is None
                else payload.registrationEnabled
            )
            next_recharge_enabled = (
                current.rechargeEnabled
                if payload.rechargeEnabled is None
                else payload.rechargeEnabled
            )
            if (
                current.paused == next_paused
                and current.registrationEnabled == next_registration_enabled
                and current.rechargeEnabled == next_recharge_enabled
            ):
                return SubmissionControlAdminResult(
                    **current.model_dump(),
                    notifiedUsers=0,
                )

            updated_at = time.time()
            next_control = SubmissionControlPublic(
                paused=next_paused,
                message=SUBMISSION_PAUSED_MESSAGE,
                updatedAt=(
                    updated_at
                    if current.paused != next_paused
                    else current.updatedAt
                ),
                registrationEnabled=next_registration_enabled,
                registrationMessage=REGISTRATION_CLOSED_MESSAGE,
                registrationUpdatedAt=(
                    updated_at
                    if current.registrationEnabled != next_registration_enabled
                    else current.registrationUpdatedAt
                ),
                rechargeEnabled=next_recharge_enabled,
                rechargeMessage=RECHARGE_CLOSED_MESSAGE,
                rechargeUpdatedAt=(
                    updated_at
                    if current.rechargeEnabled != next_recharge_enabled
                    else current.rechargeUpdatedAt
                ),
            )
            store.set_metadata(
                SUBMISSION_CONTROL_METADATA_KEY,
                {
                    **next_control.model_dump(),
                    "updatedBy": admin.id,
                },
                connection=connection,
            )
            if current.paused != next_paused and next_paused:
                pause_event = int(updated_at * 1000)
                recipients = [
                    user
                    for user in store.list_users(status="active", connection=connection)
                    if not is_admin_role(user.get("role"))
                ]
                for user in recipients:
                    event_key = f"submission-control:paused:{pause_event}:{user['id']}"
                    created_pause_notification = store.create_notification(
                        {
                            "id": notification_id_for(event_key),
                            "eventKey": event_key,
                            "recipientUserId": user["id"],
                            "type": "submission_paused",
                            "severity": "warning",
                            "title": "任务提交功能暂时关闭",
                            "message": SUBMISSION_PAUSED_MESSAGE,
                            "actionPath": "#/create",
                            "entityId": "submission-control",
                            "createdAt": updated_at,
                        },
                        connection=connection,
                    )
                    pause_notices.append(created_pause_notification)
                notified_users = len(recipients)

    # Clients should only see changes that were committed successfully.
    for notice in pause_notices:
        publish_notification_event(notice)
    publish_site_control(next_control.model_dump())
    return SubmissionControlAdminResult(
        **next_control.model_dump(),
        notifiedUsers=notified_users,
    )

@router.get("/admin/stats")
def get_admin_stats(_: UserRecord = Depends(require_admin)):
    scheduler_status = agent_service.generation_scheduler.snapshot()
    summary = get_state_store().get_admin_stats_summary(week_ago=time.time() - 86400 * 7)

    return {
        **summary,
        "queueSize": scheduler_status["pending"],
        "generationQueueSize": scheduler_status["pending"],
        "queueActive": scheduler_status["active"],
        "queueConcurrency": scheduler_status["totalConcurrency"],
    }


@router.get("/admin/notification-config", response_model=NotificationSettingsPublic)
def get_notification_config(_: UserRecord = Depends(require_admin)):
    return notification_settings_public(load_notification_settings())


@router.put("/admin/notification-config", response_model=NotificationSettingsPublic)
async def update_notification_config(
    payload: NotificationSettingsUpdate,
    admin: UserRecord = Depends(require_admin),
):
    current = load_notification_settings()
    settings = NotificationSettings(
        qqBotEnabled=payload.qqBotEnabled,
        qqBotAppId=payload.qqBotAppId or current.qqBotAppId,
        qqBotClientSecret=payload.qqBotClientSecret or current.qqBotClientSecret,
        qqBotGroupOpenId=payload.qqBotGroupOpenId or current.qqBotGroupOpenId,
        updatedAt=time.time(),
    )
    try:
        validate_qq_notification_settings(settings)
        if settings.qqBotEnabled:
            await get_qq_bot_access_token(settings, force_refresh=True)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    # Token validation may take time. Hold the write lock only for the final
    # authorization check and atomic file replacement, never for the network.
    store = get_state_store()
    with store.transaction() as connection:
        revalidate_admin(store, admin, connection)
        save_notification_settings(settings)
    return notification_settings_public(settings)


@router.post("/admin/notification-config/qq/test")
async def test_qq_notification_config(_: UserRecord = Depends(require_admin)):
    settings = load_notification_settings()
    try:
        result = await send_qq_group_message(
            "【Dreamina Studio 测试通知】\nQQ 群充值提醒配置成功。",
            settings=settings,
        )
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"status": "sent", "messageId": result.get("id")}

@router.get("/admin/agent/config", response_model=AgentSettingsPublic)
def get_agent_config(_: UserRecord = Depends(require_admin)):
    return agent_settings_to_public(load_agent_settings())

@router.put("/admin/agent/config", response_model=AgentSettingsPublic)
def update_agent_config(payload: AgentSettingsUpdate, admin: UserRecord = Depends(require_admin)):
    jimeng_mode = payload.jimengMode.strip().lower()
    if jimeng_mode not in {"cli", "mock"}:
        raise HTTPException(status_code=400, detail="即梦接入模式仅支持 cli 或 mock")
    jimeng_region = payload.jimengRegion.strip().lower()
    if jimeng_region not in {"cn", "us", "hk", "jp", "sg"}:
        raise HTTPException(status_code=400, detail="不支持的即梦区域")

    settings = AgentSettings(
        jimengMode=jimeng_mode,
        jimengApiUrl=payload.jimengApiUrl,
        jimengModel=normalize_default_video_model(payload.jimengModel),
        jimengRegion=jimeng_region,
        updatedAt=time.time(),
    )
    store = get_state_store()
    with store.transaction() as connection:
        revalidate_admin(store, admin, connection)
        save_agent_settings(settings)
    return agent_settings_to_public(settings)

@router.get("/admin/agent/status")
def get_agent_status(current_user: UserRecord = Depends(require_admin)):
    settings = load_agent_settings()
    scheduler_status = agent_service.generation_scheduler.snapshot()
    store = get_state_store()
    run_counts = store.get_run_status_counts()
    recent_runs = (
        video_service.hydrate_runs(store.list_agent_runs(limit=8, order_by_created=True))
        if is_super_admin_role(current_user.role)
        else []
    )
    return {
        "config": agent_settings_to_public(settings),
        "queueSize": scheduler_status["pending"],
        "queuedScenes": scheduler_status["queued"],
        "activeScenes": scheduler_status["active"],
        "generationScheduler": scheduler_status,
        "activeCookies": scheduler_status.get("availableAccountCount", scheduler_status["accountCount"]),
        "busyCookies": len([
            account for account in scheduler_status["accounts"]
            if account["active"] > 0 and account.get("available", True)
        ]),
        "runningRuns": run_counts["active"],
        "failedRuns": run_counts["failed"],
        "recentRuns": recent_runs,
    }

@router.get("/admin/jimeng/account")
async def get_jimeng_account(_: UserRecord = Depends(require_super_admin), limit: int = 10):
    task_limit = max(1, min(limit, 30))
    return await get_account_snapshot(task_limit=task_limit)


@router.get("/admin/jimeng/accounts")
def get_jimeng_accounts(_: UserRecord = Depends(require_super_admin)):
    return jimeng_account_pool.snapshot(agent_service.generation_scheduler.snapshot())


@router.post("/admin/jimeng/accounts", status_code=201)
def create_jimeng_account(
    payload: JimengAccountCreatePayload,
    current_user: UserRecord = Depends(require_super_admin),
):
    try:
        record = jimeng_account_pool.create_account(
            display_name=payload.displayName,
            region=payload.region,
            actor=current_user.email,
            authorize=lambda store, connection: revalidate_admin(store, current_user, connection, super_admin=True),
        )
        agent_service.generation_scheduler.register_account(jimeng_account_pool.runtime_account(record))
        agent_service.generation_scheduler.register_account(agent_service.novel_lane_account(record["id"]))
    except IdempotencyConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (sqlite3.Error, OSError) as exc:
        raise HTTPException(status_code=503, detail="创建账号失败，请刷新后确认账号列表") from exc
    return jimeng_account_pool.snapshot(agent_service.generation_scheduler.snapshot())


@router.post("/admin/jimeng/accounts/{account_id}/login", status_code=202)
async def login_jimeng_account(
    account_id: str,
    current_user: UserRecord = Depends(require_super_admin),
):
    try:
        await jimeng_account_pool.start_login(account_id, actor=current_user.email)
    except RecordNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except JimengLoginAlreadyRunning as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except JimengAccountPoolError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return jimeng_account_pool.snapshot(agent_service.generation_scheduler.snapshot())


@router.post("/admin/jimeng/accounts/{account_id}/login/restart", status_code=202)
async def restart_jimeng_account_login(
    account_id: str,
    current_user: UserRecord = Depends(require_super_admin),
):
    try:
        await jimeng_account_pool.start_login(
            account_id,
            actor=current_user.email,
            restart=True,
        )
    except RecordNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except JimengAccountPoolError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return jimeng_account_pool.snapshot(agent_service.generation_scheduler.snapshot())


@router.post("/admin/jimeng/accounts/{account_id}/official-login", status_code=202)
async def official_login_jimeng_account(
    account_id: str,
    current_user: UserRecord = Depends(require_super_admin),
):
    """Start the official dreamina OAuth Device Flow for one pool account."""
    try:
        await jimeng_account_pool.start_official_login(account_id, actor=current_user.email)
    except RecordNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except JimengLoginAlreadyRunning as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except JimengAccountPoolError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return jimeng_account_pool.snapshot(agent_service.generation_scheduler.snapshot())


@router.post("/admin/jimeng/accounts/{account_id}/official-login/restart", status_code=202)
async def restart_official_login_jimeng_account(
    account_id: str,
    current_user: UserRecord = Depends(require_super_admin),
):
    """Force a fresh official OAuth authorization (clears stale local state)."""
    try:
        await jimeng_account_pool.start_official_login(
            account_id,
            actor=current_user.email,
            restart=True,
        )
    except RecordNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except JimengAccountPoolError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return jimeng_account_pool.snapshot(agent_service.generation_scheduler.snapshot())


@router.post("/admin/jimeng/accounts/{account_id}/novel-login", status_code=202)
async def novel_login_jimeng_account(
    account_id: str,
    current_user: UserRecord = Depends(require_super_admin),
):
    """Start the jimeng-novel (即梦短剧 CLI) web authorization for one account."""
    try:
        await jimeng_account_pool.start_novel_login(account_id, actor=current_user.email)
    except RecordNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except JimengLoginAlreadyRunning as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except JimengAccountPoolError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return jimeng_account_pool.snapshot(agent_service.generation_scheduler.snapshot())


@router.post("/admin/jimeng/accounts/{account_id}/novel-login/restart", status_code=202)
async def restart_novel_login_jimeng_account(
    account_id: str,
    current_user: UserRecord = Depends(require_super_admin),
):
    """Sign the account out of jimeng-novel and start a fresh authorization."""
    try:
        await jimeng_account_pool.start_novel_login(
            account_id,
            actor=current_user.email,
            restart=True,
        )
    except RecordNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except JimengAccountPoolError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return jimeng_account_pool.snapshot(agent_service.generation_scheduler.snapshot())


@router.post("/admin/jimeng/accounts/{account_id}/health")
async def check_jimeng_account_health(
    account_id: str,
    current_user: UserRecord = Depends(require_super_admin),
):
    try:
        await jimeng_account_pool.refresh_account(account_id, actor=current_user.email)
    except RecordNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return jimeng_account_pool.snapshot(agent_service.generation_scheduler.snapshot())


@router.put("/admin/jimeng/accounts/{account_id}/enabled")
def update_jimeng_account_enabled(
    account_id: str,
    payload: JimengAccountEnabledUpdate,
    current_user: UserRecord = Depends(require_super_admin),
):
    try:
        jimeng_account_pool.set_enabled(
            account_id,
            enabled=payload.enabled,
            actor=current_user.email,
            authorize=lambda store, connection: revalidate_admin(store, current_user, connection, super_admin=True),
        )
    except RecordNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except sqlite3.Error as exc:
        raise HTTPException(status_code=503, detail="保存账号状态失败，请刷新后重试") from exc
    return jimeng_account_pool.snapshot(agent_service.generation_scheduler.snapshot())


@router.delete("/admin/jimeng/accounts/{account_id}")
async def delete_jimeng_account(
    account_id: str,
    current_user: UserRecord = Depends(require_super_admin),
):
    """Delete a disabled account that no task depends on, with its saved logins."""
    try:
        await agent_service.delete_jimeng_account(
            account_id, actor=current_user.email,
            authorize=lambda store, connection: revalidate_admin(store, current_user, connection, super_admin=True),
        )
    except RecordNotFoundError as exc:
        raise HTTPException(status_code=404, detail="账号不存在或已被删除") from exc
    except JimengAccountInUse as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except sqlite3.Error as exc:
        raise HTTPException(status_code=503, detail="删除账号失败，请刷新后确认账号列表") from exc
    except JimengAccountPoolError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return jimeng_account_pool.snapshot(agent_service.generation_scheduler.snapshot())


@router.get("/admin/jimeng/accounts/{account_id}/login-qr", response_class=FileResponse)
def get_jimeng_account_login_qr(
    account_id: str,
    _: UserRecord = Depends(require_super_admin),
):
    try:
        qr_path = jimeng_account_pool.login_qr_path(account_id)
    except RecordNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if qr_path is None:
        raise HTTPException(status_code=404, detail="登录二维码尚未生成")
    return FileResponse(
        path=str(qr_path),
        media_type="image/png",
        headers={"Cache-Control": "no-store, max-age=0"},
    )



# ---------------------------------------------------------------------------
# External generation providers (Volcengine Ark, home-PC ComfyUI)
# ---------------------------------------------------------------------------

try:
    from .. import ark_provider as _ark_provider
    from .. import zexi_settings
    from .. import minimax_provider as _minimax_provider
    from ..generation_providers import provider_status_summary as _provider_status_summary
except ImportError:  # pragma: no cover
    import ark_provider as _ark_provider
    import zexi_settings
    import minimax_provider as _minimax_provider
    from generation_providers import provider_status_summary as _provider_status_summary

from pydantic import BaseModel as _BaseModel, ConfigDict as _ConfigDict, Field as _Field


class ZexiGroup(_BaseModel):
    model_config = _ConfigDict(extra="forbid")
    group: str


class ZexiSettingsUpdate(ZexiGroup):
    apiKey: Optional[str] = _Field(default=None, max_length=1024)
    clearApiKey: bool = False


@router.get("/admin/providers/zexi")
def get_zexi_config(_: UserRecord = Depends(require_super_admin)):
    return zexi_settings.zexi_lane_status()


@router.put("/admin/providers/zexi")
def update_zexi_config(payload: ZexiSettingsUpdate, _: UserRecord = Depends(require_super_admin)):
    zexi_settings.save_group(payload.group, payload.apiKey, clear=payload.clearApiKey)
    return zexi_settings.zexi_lane_status()


@router.post("/admin/providers/zexi/check")
async def test_zexi_config(payload: ZexiGroup, _: UserRecord = Depends(require_super_admin)):
    return await zexi_settings.check_group(payload.group)


class ArkSettingsUpdate(_BaseModel):
    model_config = _ConfigDict(extra="forbid")

    # Empty keeps the stored key; the key is write-only and never returned.
    arkApiKey: Optional[str] = _Field(default=None, max_length=512)
    clearApiKey: bool = False


@router.get("/admin/providers/status")
def get_provider_status(_: UserRecord = Depends(require_super_admin)):
    return _provider_status_summary()


@router.get("/admin/ark/config")
def get_ark_config(_: UserRecord = Depends(require_super_admin)):
    return _ark_provider.ark_lane_status()


@router.put("/admin/ark/config")
def update_ark_config(payload: ArkSettingsUpdate, _: UserRecord = Depends(require_super_admin)):
    try:
        _ark_provider.save_ark_settings(
            (payload.arkApiKey or "").strip() or None,
            clear_api_key=payload.clearApiKey,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _ark_provider.ark_lane_status()


@router.post("/admin/ark/config/test")
async def test_ark_config(_: UserRecord = Depends(require_super_admin)):
    return await _ark_provider.check_ark_connection()


class MinimaxSettingsUpdate(_BaseModel):
    model_config = _ConfigDict(extra="forbid")

    # Empty keeps the stored key; the key is write-only and never returned.
    minimaxApiKey: Optional[str] = _Field(default=None, max_length=1024)
    clearApiKey: bool = False


@router.get("/admin/minimax/config")
def get_minimax_config(_: UserRecord = Depends(require_super_admin)):
    return _minimax_provider.minimax_lane_status()


@router.put("/admin/minimax/config")
def update_minimax_config(payload: MinimaxSettingsUpdate, _: UserRecord = Depends(require_super_admin)):
    try:
        _minimax_provider.save_minimax_settings(
            (payload.minimaxApiKey or "").strip() or None,
            clear_api_key=payload.clearApiKey,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _minimax_provider.minimax_lane_status()


@router.post("/admin/minimax/config/test")
async def test_minimax_config(_: UserRecord = Depends(require_super_admin)):
    return await _minimax_provider.check_minimax_connection()
