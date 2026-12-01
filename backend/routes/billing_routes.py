"""Billing and recharge routes.

Route bodies were moved verbatim from the legacy monolithic main.py, so this
module imports the domain layers with wildcards to keep bare-name references
resolving exactly as before. Patchable singletons and constants are referenced
through their owning modules at call time.
"""
import logging
from typing import List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response

try:
    from .. import app_config, recharge_codes
    from ..auth import assert_recharge_enabled, assert_redeem_allowed, record_redeem_failure
    from ..billing import BillingOverview, GenerationPricing, PublicRechargePackage, RechargePayload
    from ..billing_service import (
        build_billing_overview,
        get_state_store,
        list_public_recharge_packages,
        load_users,
        load_generation_pricing,
        recharge_user_credits,
        submit_recharge_request,
    )
    from ..deps import get_current_user, require_super_admin
    from ..roles import is_admin_role
    from ..schemas import RechargeRequestRecord, RechargeSubmission, UserRecord
except ImportError:  # pragma: no cover - flat layout fallback
    import app_config
    import recharge_codes
    from auth import assert_recharge_enabled, assert_redeem_allowed, record_redeem_failure
    from billing import BillingOverview, GenerationPricing, PublicRechargePackage, RechargePayload
    from billing_service import (
        build_billing_overview,
        get_state_store,
        list_public_recharge_packages,
        load_users,
        load_generation_pricing,
        recharge_user_credits,
        submit_recharge_request,
    )
    from deps import get_current_user, require_super_admin
    from roles import is_admin_role
    from schemas import RechargeRequestRecord, RechargeSubmission, UserRecord

logger = logging.getLogger("dreamina_backend")

router = APIRouter()

try:
    from ..dreamina_capabilities import is_admin_only_model
    from ..generation_providers import provider_configured
    from ..model_availability import ModelAvailability, load_model_availability
    from ..settings_service import configured_default_video_model
except ImportError:  # pragma: no cover
    from dreamina_capabilities import is_admin_only_model
    from generation_providers import provider_configured
    from model_availability import ModelAvailability, load_model_availability
    from settings_service import configured_default_video_model


class WorkspaceModelSettings(ModelAvailability):
    defaultVideoModel: str


def _optional_user(authorization: Optional[str]) -> Optional[UserRecord]:
    if not authorization:
        return None
    try:
        return get_current_user(authorization)
    except HTTPException:
        return None


@router.get("/models/availability", response_model=WorkspaceModelSettings)
def get_public_model_availability(authorization: Optional[str] = Header(default=None)):
    # Only publish the model preference, never the administrator's service
    # settings, API URL, credentials, region or CLI/account status.
    settings = load_model_availability().model_dump()
    # The local ComfyUI lane is admin-only: other visitors always see it off.
    # Per-video API models stay hidden until their provider has an API key.
    viewer = _optional_user(authorization)
    is_admin = bool(viewer and is_admin_role(viewer.role))
    settings["enabled"] = {
        model: (
            enabled
            and (is_admin or not is_admin_only_model(model))
            and provider_configured(model)
        )
        for model, enabled in settings["enabled"].items()
    }
    return WorkspaceModelSettings(
        **settings,
        defaultVideoModel=configured_default_video_model(),
    )


@router.get("/pricing", response_model=GenerationPricing)
def get_public_generation_pricing():
    """Return the active model pricing for public pages such as the homepage."""
    return load_generation_pricing()


@router.get("/billing/packages", response_model=List[PublicRechargePackage])
def get_public_recharge_packages():
    """Return the active public recharge tiers without user-private data."""
    return list_public_recharge_packages()


@router.get("/billing/me", response_model=BillingOverview)
def get_billing_overview(current_user: UserRecord = Depends(get_current_user)):
    return build_billing_overview(current_user)


@router.post("/billing/recharge", response_model=RechargeSubmission)
def create_recharge(payload: RechargePayload, current_user: UserRecord = Depends(get_current_user)):
    if app_config.ENABLE_REDEEM_RECHARGE:
        raise HTTPException(status_code=409, detail="充值已改用兑换码，请前往积分页。旧收款码付款请联系客服核实。")
    assert_recharge_enabled()
    request_record: Optional[RechargeRequestRecord] = None
    if app_config.ENABLE_SELF_SERVICE_RECHARGE:
        recharge_user_credits(current_user.email, payload.packageId, quote=payload.quote)
    else:
        request_record = submit_recharge_request(current_user, payload.packageId, quote=payload.quote)
    refreshed_user = load_users()[current_user.email.lower()]
    return RechargeSubmission(
        billing=build_billing_overview(refreshed_user),
        request=request_record,
    )


@router.get("/billing/recharge-requests", response_model=List[RechargeRequestRecord])
def get_my_recharge_requests(current_user: UserRecord = Depends(get_current_user)):
    return [
        RechargeRequestRecord(**item)
        for item in get_state_store().list_recharge_requests(user_id=current_user.id, limit=50)
    ]


@router.post("/billing/redeem", response_model=recharge_codes.RechargeCodeResult)
def redeem_credits(
    payload: recharge_codes.RechargeCodeInput,
    request: Request,
    current_user: UserRecord = Depends(get_current_user),
):
    assert_redeem_allowed(request, current_user.id)
    try:
        return recharge_codes.redeem_recharge_code(payload, current_user)
    except HTTPException as exc:
        if exc.status_code in {400, 404, 409}:
            record_redeem_failure(request, current_user.id)
        raise


@router.post("/billing/first-trial/checkout", response_model=recharge_codes.FirstTrialCheckout)
def first_trial_checkout(response: Response, current_user: UserRecord = Depends(get_current_user)):
    if not app_config.ENABLE_REDEEM_RECHARGE:
        raise HTTPException(status_code=409, detail="旧首充名额暂不可查看")
    response.headers["Cache-Control"] = "no-store"
    return recharge_codes.get_first_trial_checkout(current_user)


@router.get("/admin/recharge-codes/batches")
def list_code_batches(_: UserRecord = Depends(require_super_admin)):
    return recharge_codes.list_recharge_code_batches()


@router.post("/admin/recharge-codes/batches", status_code=201)
def create_code_batch(
    payload: recharge_codes.RechargeCodeBatchInput,
    response: Response,
    admin: UserRecord = Depends(require_super_admin),
):
    response.headers["Cache-Control"] = "no-store"
    return recharge_codes.create_recharge_code_batch(payload, admin)


@router.post("/admin/recharge-codes/lookup")
def lookup_code(payload: recharge_codes.RechargeCodeInput, _: UserRecord = Depends(require_super_admin)):
    return recharge_codes.inspect_recharge_code(payload)


@router.post("/admin/recharge-codes/revoke")
def revoke_code(payload: recharge_codes.RechargeCodeInput, admin: UserRecord = Depends(require_super_admin)):
    return recharge_codes.revoke_recharge_code(payload, admin)
