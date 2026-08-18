"""Billing and recharge routes.

Route bodies were moved verbatim from the legacy monolithic main.py, so this
module imports the domain layers with wildcards to keep bare-name references
resolving exactly as before. Patchable singletons and constants are referenced
through their owning modules at call time.
"""
import asyncio
import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote, unquote, urlsplit

import httpx
from fastapi import APIRouter, Depends, File, Header, HTTPException, Request, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

try:
    from .. import agent_service, app_config, email_service, runtime_state
    from ..agent_service import *  # noqa: F401,F403
    from ..app_config import *  # noqa: F401,F403
    from ..auth import *  # noqa: F401,F403
    from ..billing import *  # noqa: F401,F403
    from ..billing_service import *  # noqa: F401,F403
    from ..deps import *  # noqa: F401,F403
    from ..email_service import EmailDeliveryError
    from ..file_utils import *  # noqa: F401,F403
    from ..generation_scheduler import *  # noqa: F401,F403
    from ..jimeng_account_pool import *  # noqa: F401,F403
    from ..jimeng_cli import *  # noqa: F401,F403
    from ..legacy_mock_worker import legacy_queue_worker, simulate_mock_video_generation
    from ..notification_service import *  # noqa: F401,F403
    from ..schemas import *  # noqa: F401,F403
    from ..security_utils import *  # noqa: F401,F403
    from ..settings_service import *  # noqa: F401,F403
    from ..state_store import (  # noqa: F401
        IdempotencyConflictError,
        InsufficientBalanceError,
        RecordNotFoundError,
        StateStore,
    )
    from ..runtime_state import (  # noqa: F401
        _data_lock,
        active_workers,
        agent_run_idempotency,
        agent_runs,
        agent_submission_lock,
        cookie_pool,
        shots_db,
        uploaded_references,
    )
except ImportError:  # pragma: no cover - flat layout fallback
    import agent_service, app_config, email_service, runtime_state
    from agent_service import *  # noqa: F401,F403
    from app_config import *  # noqa: F401,F403
    from auth import *  # noqa: F401,F403
    from billing import *  # noqa: F401,F403
    from billing_service import *  # noqa: F401,F403
    from deps import *  # noqa: F401,F403
    from email_service import EmailDeliveryError
    from file_utils import *  # noqa: F401,F403
    from generation_scheduler import *  # noqa: F401,F403
    from jimeng_account_pool import *  # noqa: F401,F403
    from jimeng_cli import *  # noqa: F401,F403
    from legacy_mock_worker import legacy_queue_worker, simulate_mock_video_generation
    from notification_service import *  # noqa: F401,F403
    from schemas import *  # noqa: F401,F403
    from security_utils import *  # noqa: F401,F403
    from settings_service import *  # noqa: F401,F403
    from state_store import (  # noqa: F401
        IdempotencyConflictError,
        InsufficientBalanceError,
        RecordNotFoundError,
        StateStore,
    )
    from runtime_state import (  # noqa: F401
        _data_lock,
        active_workers,
        agent_run_idempotency,
        agent_runs,
        agent_submission_lock,
        cookie_pool,
        shots_db,
        uploaded_references,
    )

logger = logging.getLogger("dreamina_backend")

router = APIRouter()


@router.get("/billing/me", response_model=BillingOverview)
def get_billing_overview(current_user: UserRecord = Depends(get_current_user)):
    return build_billing_overview(current_user)

@router.post("/billing/recharge", response_model=RechargeSubmission)
def create_recharge(payload: RechargePayload, current_user: UserRecord = Depends(get_current_user)):
    assert_recharge_enabled()
    request_record: Optional[RechargeRequestRecord] = None
    if app_config.ENABLE_SELF_SERVICE_RECHARGE:
        recharge_user_credits(current_user.email, payload.packageId)
    else:
        request_record = submit_recharge_request(current_user, payload.packageId)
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



