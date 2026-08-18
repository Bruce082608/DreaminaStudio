"""Authentication, registration and user notification routes.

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
    from ..event_bus import user_topic
    from ..runtime_state import event_bus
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


@router.get("/submission-control", response_model=SubmissionControlPublic)
def get_submission_control():
    return load_submission_control()


@router.post("/auth/register/code", response_model=EmailVerificationResponse)
def request_registration_verification_code(payload: EmailVerificationRequest, request: Request):
    assert_public_registration_enabled()
    try:
        email = normalize_email_address(payload.email)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    now = time.time()
    purpose = "register"
    challenge_id = f"verify-{secrets.token_urlsafe(24)}"
    verification_code = f"{secrets.randbelow(1_000_000):06d}"
    request_ip_hash = email_verification_request_ip_hash(request)
    store = get_state_store()
    already_registered = False

    with store.transaction() as connection:
        latest = store.latest_email_verification_challenge(
            email=email,
            purpose=purpose,
            connection=connection,
        )
        if latest is not None:
            retry_after = int(
                max(
                    0,
                    EMAIL_VERIFICATION_RESEND_SECONDS - (now - float(latest["lastSentAt"])),
                )
            )
            if retry_after > 0:
                raise HTTPException(
                    status_code=429,
                    detail="请稍后再获取验证码",
                    headers={"Retry-After": str(retry_after)},
                )

        window_start = now - EMAIL_VERIFICATION_RATE_WINDOW_SECONDS
        email_count = store.count_email_verification_challenges(
            created_after=window_start,
            email=email,
            purpose=purpose,
            connection=connection,
        )
        ip_count = store.count_email_verification_challenges(
            created_after=window_start,
            request_ip_hash=request_ip_hash,
            purpose=purpose,
            connection=connection,
        )
        if email_count >= EMAIL_VERIFICATION_MAX_PER_EMAIL or ip_count >= EMAIL_VERIFICATION_MAX_PER_IP:
            raise HTTPException(
                status_code=429,
                detail="验证码发送过于频繁，请稍后再试",
                headers={"Retry-After": str(EMAIL_VERIFICATION_RATE_WINDOW_SECONDS)},
            )

        try:
            store.get_user(email=email, connection=connection)
            already_registered = True
        except RecordNotFoundError:
            already_registered = False

        store.create_email_verification_challenge(
            {
                "id": challenge_id,
                "email": email,
                "purpose": purpose,
                "codeDigest": email_verification_digest(
                    challenge_id=challenge_id,
                    email=email,
                    purpose=purpose,
                    code=verification_code,
                ),
                "expiresAt": now + EMAIL_VERIFICATION_TTL_SECONDS,
                "maxAttempts": EMAIL_VERIFICATION_MAX_ATTEMPTS,
                "createdAt": now,
                "lastSentAt": now,
                "requestIpHash": request_ip_hash,
            },
            connection=connection,
        )

    if not already_registered:
        try:
            delivery_receipt = email_service.send_verification_email(
                recipient=email,
                code=verification_code,
                expires_minutes=max(1, EMAIL_VERIFICATION_TTL_SECONDS // 60),
                purpose=purpose,
                production=app_config.IS_PRODUCTION,
            )
            if delivery_receipt is not None:
                store.record_email_verification_delivery(
                    challenge_id,
                    provider=delivery_receipt.provider,
                    message_id=delivery_receipt.message_id,
                    request_id=delivery_receipt.request_id,
                )
                logger.info(
                    "Verification email accepted provider=%s challenge_id=%s "
                    "message_id=%s request_id=%s",
                    delivery_receipt.provider,
                    challenge_id,
                    delivery_receipt.message_id or "none",
                    delivery_receipt.request_id or "none",
                )
        except EmailDeliveryError as error:
            store.invalidate_email_verification_challenge(challenge_id)
            raise HTTPException(
                status_code=503,
                detail="验证码邮件暂时无法发送，请稍后再试",
            ) from error

    return EmailVerificationResponse(
        challengeId=challenge_id,
        expiresIn=EMAIL_VERIFICATION_TTL_SECONDS,
        retryAfter=EMAIL_VERIFICATION_RESEND_SECONDS,
        message="如果该邮箱可用于注册，验证码已发送",
    )


@router.post("/auth/register", response_model=AuthResponse)
def register_user(payload: RegisterPayload, request: Request):
    assert_registration_allowed(request)
    try:
        email = normalize_email_address(payload.email)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    name = payload.name.strip()
    verification_code = payload.verificationCode.strip()

    if len(name) < 2:
        raise HTTPException(status_code=400, detail="Name must be at least 2 characters")
    if len(payload.password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters")
    if not re.fullmatch(r"\d{6}", verification_code):
        raise HTTPException(status_code=400, detail="验证码无效或已过期")

    now = time.time()
    purpose = "register"
    registration_error: Optional[str] = None
    user: Optional[UserRecord] = None
    with _data_lock:
        store = get_state_store()
        with store.transaction() as connection:
            challenge = store.get_email_verification_challenge(
                payload.challengeId,
                email=email,
                purpose=purpose,
                connection=connection,
            )
            if (
                challenge is None
                or challenge["consumedAt"] is not None
                or float(challenge["expiresAt"]) <= now
                or int(challenge["attemptCount"]) >= int(challenge["maxAttempts"])
            ):
                registration_error = "验证码无效或已过期"
            else:
                presented_digest = email_verification_digest(
                    challenge_id=payload.challengeId,
                    email=email,
                    purpose=purpose,
                    code=verification_code,
                )
                if not secrets.compare_digest(presented_digest, str(challenge["codeDigest"])):
                    store.record_email_verification_attempt(
                        payload.challengeId,
                        connection=connection,
                    )
                    registration_error = "验证码无效或已过期"
                else:
                    try:
                        store.get_user(email=email, connection=connection)
                        registration_error = "该邮箱已注册，请直接登录"
                    except RecordNotFoundError:
                        user = UserRecord(
                            id=f"user-{secrets.token_hex(8)}",
                            name=name,
                            email=email,
                            passwordHash=hash_password(payload.password),
                            role="user",
                            status="active",
                            creditBalance=FIRST_REGISTER_BONUS_CREDITS,
                            createdAt=now,
                            emailVerifiedAt=now,
                            lastLoginAt=now,
                            loginCount=1,
                        )
                        bonus_transaction = create_credit_transaction(
                            user,
                            "bonus",
                            FIRST_REGISTER_BONUS_CREDITS,
                            user.creditBalance,
                            "首次注册赠送积分",
                            run_id=f"registration:{user.id}",
                        )
                        store.record_email_verification_attempt(
                            payload.challengeId,
                            consumed_at=now,
                            connection=connection,
                        )
                        store.upsert_user(jsonable_encoder(user), connection=connection)
                        store.append_credit_transaction(
                            jsonable_encoder(bonus_transaction),
                            connection=connection,
                        )

    if registration_error is not None or user is None:
        raise HTTPException(status_code=400, detail=registration_error or "注册失败")
    return AuthResponse(token=create_auth_token(email, user.tokenVersion), user=user_to_public(user))

@router.post("/auth/login", response_model=AuthResponse)
def login_user(payload: AuthPayload, request: Request):
    email = payload.email.strip().lower()
    assert_login_allowed(request, email)
    with _data_lock:
        users = load_users()
        user = users.get(email)

        if not user or not verify_password(payload.password, user.passwordHash):
            record_login_failure(request, email)
            raise HTTPException(status_code=401, detail="Invalid email or password")
        if user.status != "active":
            record_login_failure(request, email)
            raise HTTPException(status_code=403, detail="User has been disabled")

        if password_hash_needs_rehash(user.passwordHash):
            user.passwordHash = hash_password(payload.password)
        user.lastLoginAt = time.time()
        user.loginCount += 1
        users[email] = user
        save_users(users)
        clear_login_failures(request, email)

    return AuthResponse(token=create_auth_token(email, user.tokenVersion), user=user_to_public(user))

@router.get("/auth/me", response_model=PublicUser)
def get_me(current_user: UserRecord = Depends(get_current_user)):
    return user_to_public(current_user)

@router.post("/auth/refresh", response_model=AuthResponse)
def refresh_auth(current_user: UserRecord = Depends(get_current_user)):
    return AuthResponse(token=create_auth_token(current_user.email, current_user.tokenVersion), user=user_to_public(current_user))


@router.post("/auth/revoke-sessions", response_model=AuthResponse)
def revoke_own_sessions(current_user: UserRecord = Depends(get_current_user)):
    """Revokes every outstanding session for this user, then issues a fresh
    token so the calling device stays signed in."""
    updated = revoke_user_sessions(current_user.id)
    return AuthResponse(
        token=create_auth_token(updated.email, updated.tokenVersion),
        user=user_to_public(updated),
    )


@router.get("/notifications", response_model=List[NotificationRecord])
def get_my_notifications(
    unread_only: bool = False,
    limit: int = 50,
    current_user: UserRecord = Depends(get_current_user),
):
    return [
        NotificationRecord(**item)
        for item in get_state_store().list_notifications(
            recipient_user_id=current_user.id,
            unread_only=unread_only,
            limit=min(max(int(limit), 1), 200),
        )
    ]


@router.post("/notifications/read-all")
def read_all_notifications(current_user: UserRecord = Depends(get_current_user)):
    count = get_state_store().mark_all_notifications_read(recipient_user_id=current_user.id)
    return {"updated": count}


@router.post("/notifications/{notification_id}/read", response_model=NotificationRecord)
def read_notification(
    notification_id: str,
    current_user: UserRecord = Depends(get_current_user),
):
    try:
        notification = get_state_store().mark_notification_read(
            notification_id,
            recipient_user_id=current_user.id,
        )
    except RecordNotFoundError as exc:
        raise HTTPException(status_code=404, detail="通知不存在") from exc
    return NotificationRecord(**notification)


@router.get("/notifications/stream")
async def stream_notifications(
    request: Request,
    after: float = 0,
    current_user: UserRecord = Depends(get_current_user),
):
    """Server-sent notifications.

    Uses the in-process event bus for live delivery and only touches the
    database once, for the initial catch-up from the client's cursor.
    """
    user_id = current_user.id

    def encode(notification: Dict[str, Any]) -> str:
        return json.dumps(
            jsonable_encoder(NotificationRecord(**notification)),
            ensure_ascii=False,
            separators=(",", ":"),
        )

    async def event_stream():
        topic = user_topic(user_id)
        queue = event_bus.subscribe(topic)
        cursor = max(float(after), 0.0)
        heartbeat_at = time.monotonic()
        try:
            yield "retry: 2000\n\n"
            catch_up = get_state_store().list_notifications(
                recipient_user_id=user_id,
                after_created_at=cursor,
                limit=100,
            )
            for notification in reversed(catch_up):
                cursor = max(cursor, float(notification["createdAt"]))
                yield f"event: notification\ndata: {encode(notification)}\n\n"
                heartbeat_at = time.monotonic()
            while not await request.is_disconnected():
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15)
                except asyncio.TimeoutError:
                    yield ": heartbeat\n\n"
                    heartbeat_at = time.monotonic()
                    continue
                if event.get("type") != "notification":
                    continue
                notification = event.get("notification") or {}
                created_at = float(notification.get("createdAt") or 0)
                if created_at <= cursor:
                    continue
                cursor = max(cursor, created_at)
                yield f"event: notification\ndata: {encode(notification)}\n\n"
                heartbeat_at = time.monotonic()
        finally:
            event_bus.unsubscribe(topic, queue)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


