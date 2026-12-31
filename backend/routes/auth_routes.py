"""Authentication, registration and user notification routes.

Route bodies were moved verbatim from the legacy monolithic main.py, so this
module imports the domain layers with wildcards to keep bare-name references
resolving exactly as before. Patchable singletons and constants are referenced
through their owning modules at call time.
"""
import asyncio
import json
import logging
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Request, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.responses import Response, StreamingResponse

try:
    from .. import account_service, app_config, email_service
    from ..event_bus import user_topic
    from ..app_config import (
        EMAIL_VERIFICATION_MAX_ATTEMPTS,
        EMAIL_VERIFICATION_MAX_PER_EMAIL,
        EMAIL_VERIFICATION_MAX_PER_IP,
        EMAIL_VERIFICATION_RATE_WINDOW_SECONDS,
        EMAIL_VERIFICATION_RESEND_SECONDS,
        EMAIL_VERIFICATION_TTL_SECONDS,
        MAX_AVATAR_BYTES,
        get_state_store,
    )
    from ..auth import (
        AVATAR_SIGNATURE_PREFIX,
        assert_login_allowed,
        assert_public_registration_enabled,
        assert_registration_allowed,
        avatar_url_signing_key,
        clear_login_failures,
        create_auth_token,
        email_verification_digest,
        email_verification_request_ip_hash,
        hash_password,
        normalize_email_address,
        password_hash_needs_rehash,
        record_login_failure,
        user_to_public,
        verify_dummy_password,
        verify_password,
    )
    from ..security_utils import verify_download_signature
    from ..billing import FIRST_REGISTER_BONUS_CREDITS
    from ..billing_service import create_credit_transaction, revoke_user_sessions
    from ..deps import get_current_user, revalidate_session, session_events
    from ..email_service import EmailDeliveryError
    from ..roles import is_admin_role
    from ..schemas import (
        ADMIN_BANNER_TYPE,
        AccountSettings,
        AccountSettingsUpdate,
        AccountUsage,
        AuthPayload,
        AuthResponse,
        EmailVerificationRequest,
        EmailVerificationResponse,
        PasswordResetPayload,
        LoginEvent,
        NotificationRecord,
        SiteBannerRecord,
        ProfileUpdatePayload,
        PublicUser,
        RegisterPayload,
        SubmissionControlPublic,
        TotpConfirmPayload,
        TotpDisablePayload,
        UserRecord,
    )
    from ..settings_service import load_submission_control
    from ..security_utils import detect_image_type, verify_download_signature
    from ..state_store import RecordNotFoundError, StateStore, UserUpdateConflictError
    from ..totp import (
        build_otpauth_uri,
        consume_recovery_code,
        decrypt_totp_secret,
        encrypt_totp_secret,
        generate_recovery_codes,
        generate_totp_secret,
        hash_recovery_code,
        verify_totp_code,
    )
    from ..runtime_state import _data_lock, event_bus
except ImportError:  # pragma: no cover - flat layout fallback
    import account_service, app_config, email_service
    from event_bus import user_topic
    from app_config import (
        EMAIL_VERIFICATION_MAX_ATTEMPTS,
        EMAIL_VERIFICATION_MAX_PER_EMAIL,
        EMAIL_VERIFICATION_MAX_PER_IP,
        EMAIL_VERIFICATION_RATE_WINDOW_SECONDS,
        EMAIL_VERIFICATION_RESEND_SECONDS,
        EMAIL_VERIFICATION_TTL_SECONDS,
        MAX_AVATAR_BYTES,
        get_state_store,
    )
    from auth import (
        AVATAR_SIGNATURE_PREFIX,
        assert_login_allowed,
        assert_public_registration_enabled,
        assert_registration_allowed,
        avatar_url_signing_key,
        clear_login_failures,
        create_auth_token,
        email_verification_digest,
        email_verification_request_ip_hash,
        hash_password,
        normalize_email_address,
        password_hash_needs_rehash,
        record_login_failure,
        user_to_public,
        verify_dummy_password,
        verify_password,
    )
    from billing import FIRST_REGISTER_BONUS_CREDITS
    from billing_service import create_credit_transaction, revoke_user_sessions
    from deps import get_current_user, revalidate_session, session_events
    from email_service import EmailDeliveryError
    from roles import is_admin_role
    from schemas import (
        ADMIN_BANNER_TYPE,
        AccountSettings,
        AccountSettingsUpdate,
        AccountUsage,
        AuthPayload,
        AuthResponse,
        EmailVerificationRequest,
        EmailVerificationResponse,
        PasswordResetPayload,
        LoginEvent,
        NotificationRecord,
        SiteBannerRecord,
        ProfileUpdatePayload,
        PublicUser,
        RegisterPayload,
        SubmissionControlPublic,
        TotpConfirmPayload,
        TotpDisablePayload,
        UserRecord,
    )
    from settings_service import load_submission_control
    from security_utils import detect_image_type, verify_download_signature
    from state_store import RecordNotFoundError, StateStore, UserUpdateConflictError
    from totp import (
        build_otpauth_uri,
        consume_recovery_code,
        decrypt_totp_secret,
        encrypt_totp_secret,
        generate_recovery_codes,
        generate_totp_secret,
        hash_recovery_code,
        verify_totp_code,
    )
    from runtime_state import _data_lock, event_bus

logger = logging.getLogger("dreamina_backend")

router = APIRouter()

AVATAR_IMAGE_SPECS = {
    "image/jpeg": (".jpg", "image/jpeg"),
    "image/png": (".png", "image/png"),
    "image/webp": (".webp", "image/webp"),
}


def _avatar_files(user_id: str, stored_url: Optional[str]) -> Iterator[Path]:
    """Only a server-issued version in committed metadata selects an image.

    Older installations used a timestamp for caching and an unversioned file.
    Never use a client-supplied URL or query parameter to select a path.
    """
    version = re.search(r"[?&]v=([0-9a-f]{32})(?:&|$)", stored_url or "")
    stem = f"{user_id}.{version[1]}" if version else user_id
    for extension, _mime_type in AVATAR_IMAGE_SPECS.values():
        yield app_config.AVATARS_DIR / f"{stem}{extension}"


def avatar_path_for_user(user_id: str) -> Optional[Path]:
    try:
        owner = get_state_store().get_user(user_id=user_id)
    except RecordNotFoundError:
        return None
    for candidate in _avatar_files(user_id, owner.get("avatarUrl")):
        if not candidate.is_symlink() and candidate.is_file():
            return candidate
    return None


def _discard_avatar(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        logger.warning("Could not remove a retired avatar file", exc_info=True)


@router.get("/submission-control", response_model=SubmissionControlPublic)
def get_submission_control():
    return load_submission_control()


@router.post("/auth/register/code", response_model=EmailVerificationResponse)
def request_registration_verification_code(payload: EmailVerificationRequest, request: Request):
    assert_public_registration_enabled()
    return _request_email_code(payload, request, purpose="register")


@router.post("/auth/password-reset/code", response_model=EmailVerificationResponse)
def request_password_reset_code(
    payload: EmailVerificationRequest, request: Request, background_tasks: BackgroundTasks,
):
    return _request_email_code(payload, request, purpose="reset_password", background_tasks=background_tasks)


def _reset_purpose(user: dict) -> str:
    # A password change or session revocation also invalidates outstanding codes.
    return f"reset_password:{user['id']}:{user.get('tokenVersion', 0)}"


def _request_email_code(
    payload: EmailVerificationRequest, request: Request, *, purpose: str,
    background_tasks: Optional[BackgroundTasks] = None,
):
    try:
        email = normalize_email_address(payload.email)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    now = time.time()
    challenge_id = f"verify-{secrets.token_urlsafe(24)}"
    verification_code = f"{secrets.randbelow(1_000_000):06d}"
    request_ip_hash = email_verification_request_ip_hash(request)
    store = get_state_store()
    resetting = purpose == "reset_password"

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
            account = store.get_user(email=email, connection=connection)
        except RecordNotFoundError:
            account = None
        eligible = account and account.get("status") == "active" and account.get("emailVerifiedAt")
        digest_purpose = _reset_purpose(account) if resetting and eligible else purpose

        store.create_email_verification_challenge(
            {
                "id": challenge_id,
                "email": email,
                "purpose": purpose,
                "codeDigest": email_verification_digest(
                    challenge_id=challenge_id,
                    email=email,
                    purpose=digest_purpose,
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

    def deliver():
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
            if resetting:
                logger.warning("Password reset mail failed for challenge %s", challenge_id)
                return
            raise HTTPException(
                status_code=503,
                detail="验证码邮件暂时无法发送，请稍后再试",
            ) from error
    # Do not expose account existence through response time or delivery errors.
    if resetting:
        if eligible:
            background_tasks.add_task(deliver)
    elif account is None:
        deliver()
    elif app_config.IS_PRODUCTION:
        time.sleep(0.15 + secrets.randbelow(200) / 1000.0)

    return EmailVerificationResponse(
        challengeId=challenge_id,
        expiresIn=EMAIL_VERIFICATION_TTL_SECONDS,
        retryAfter=EMAIL_VERIFICATION_RESEND_SECONDS,
        message="如果该邮箱已注册并通过验证，请查收重置验证码" if resetting else "如果该邮箱可用于注册，验证码已发送",
    )


def _check_new_password(password: str) -> None:
    if len(password) < 8:
        raise HTTPException(status_code=400, detail="密码至少需要 8 个字符")
    if not password.strip():
        raise HTTPException(status_code=400, detail="密码不能全为空格")


@contextmanager
def _session_write(store: StateStore, user: UserRecord) -> Iterator[sqlite3.Connection]:
    """Do not carry an earlier authentication decision across a revocation."""
    with store.transaction() as connection:
        try:
            current = store.get_user(user_id=user.id, connection=connection)
        except RecordNotFoundError as exc:
            raise HTTPException(status_code=401, detail="账号不可用，请重新登录") from exc
        if current["status"] != "active" or int(current.get("tokenVersion") or 0) != user.tokenVersion:
            raise HTTPException(status_code=409, detail="登录状态已变更，请重新登录")
        yield connection


@router.post("/auth/password-reset", status_code=204)
def reset_password(payload: PasswordResetPayload):
    _check_new_password(payload.newPassword)
    try:
        email = normalize_email_address(payload.email)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    store = get_state_store()
    changed = False
    with store.transaction() as connection:
        now = time.time()
        challenge = store.get_email_verification_challenge(
            payload.challengeId, email=email, purpose="reset_password", connection=connection,
        )
        if (challenge and challenge["consumedAt"] is None and challenge["expiresAt"] > now
                and challenge["attemptCount"] < challenge["maxAttempts"]):
            try:
                account = store.get_user(email=email, connection=connection)
            except RecordNotFoundError:
                account = None
            if account and account.get("status") == "active" and account.get("emailVerifiedAt"):
                digest = email_verification_digest(
                    challenge_id=payload.challengeId, email=email,
                    purpose=_reset_purpose(account), code=payload.verificationCode,
                )
                if secrets.compare_digest(digest, challenge["codeDigest"]):
                    store.update_user_metadata(
                        account["id"], changes={"passwordHash": hash_password(payload.newPassword)},
                        increments=("tokenVersion",), require_active=True, connection=connection,
                    )
                    changed = True
            store.record_email_verification_attempt(
                payload.challengeId, consumed_at=now if changed else None, connection=connection,
            )
    # Raise after commit so failed attempts count towards the limit.
    if not changed:
        raise HTTPException(status_code=400, detail="验证码无效或已过期")
    return Response(status_code=204)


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
        raise HTTPException(status_code=400, detail="昵称至少需要 2 个字符")
    _check_new_password(payload.password)
    if not re.fullmatch(r"\d{6}", verification_code):
        raise HTTPException(status_code=400, detail="验证码无效或已过期")

    now = time.time()
    purpose = "register"
    registration_error: Optional[str] = None
    user: Optional[UserRecord] = None
    password_hash = hash_password(payload.password)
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
                            passwordHash=password_hash,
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
    account_service.record_login(user.id, request, "register", now)
    return AuthResponse(token=create_auth_token(email, user.tokenVersion), user=user_to_public(user))

@router.post("/auth/login", response_model=AuthResponse)
def login_user(payload: AuthPayload, request: Request):
    email = payload.email.strip().lower()
    assert_login_allowed(request, email)
    store = get_state_store()
    try:
        user = UserRecord(**store.get_user(email=email))
    except RecordNotFoundError:
        user = None
    if user is None:
        verify_dummy_password(payload.password)
        record_login_failure(request, email)
        raise HTTPException(status_code=401, detail="Invalid email or password")
    if not verify_password(payload.password, user.passwordHash):
        record_login_failure(request, email)
        raise HTTPException(status_code=401, detail="Invalid email or password")
    if user.status != "active":
        record_login_failure(request, email)
        raise HTTPException(status_code=403, detail="User has been disabled")

    totp_record = store.get_user_totp(user.id)
    verification = {}
    if totp_record and totp_record["enabled"]:
        if not payload.totpCode:
            raise HTTPException(
                status_code=401,
                detail="请输入两步验证码",
                headers={"X-MFA-Required": "totp"},
            )
        secret = decrypt_totp_secret(totp_record["secretEnc"], app_config.AUTH_SECRET)
        matched_step = verify_totp_code(
            secret,
            payload.totpCode,
            last_used_step=totp_record.get("lastUsedStep"),
        )
        if matched_step is not None:
            verification["last_used_step"] = matched_step
        else:
            remaining_recovery = consume_recovery_code(
                payload.totpCode,
                totp_record.get("recoveryHashes") or [],
                app_config.AUTH_SECRET,
            )
            if remaining_recovery is None:
                record_login_failure(request, email)
                raise HTTPException(
                    status_code=401,
                    detail="两步验证码或备用恢复码无效",
                    headers={"X-MFA-Required": "totp"},
                )
            verification["recovery_hashes"] = remaining_recovery

    changes = {}
    if password_hash_needs_rehash(user.passwordHash):
        changes["passwordHash"] = hash_password(payload.password)
    logged_in_at = time.time()
    changes["lastLoginAt"] = logged_in_at
    try:
        # Verification is computed outside the write lock. Consume exactly
        # the snapshot we verified and commit it with the successful login.
        with _session_write(store, user) as connection:
            if verification:
                if store.get_user_totp(user.id, connection=connection) != totp_record:
                    raise HTTPException(status_code=401, detail="两步验证状态已更新，请重新验证",
                                        headers={"X-MFA-Required": "totp"})
                store.update_user_totp_verification(user.id, connection=connection, **verification)
            user = UserRecord(**store.update_user_metadata(
                user.id, changes=changes, increments=("loginCount",), connection=connection,
                expected_password_hash=user.passwordHash, require_active=True,
            ))
    except UserUpdateConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    clear_login_failures(request, email)
    account_service.record_login(user.id, request, "password", logged_in_at)

    return AuthResponse(token=create_auth_token(email, user.tokenVersion), user=user_to_public(user))

@router.get("/auth/me", response_model=PublicUser)
def get_me(current_user: UserRecord = Depends(get_current_user)):
    return user_to_public(current_user)


class AccountSettingsResponse(AccountSettings):
    """Older servers reset omitted notification switches to their defaults."""
    supportsNotificationPatch: bool = True


@router.get("/auth/me/settings", response_model=AccountSettingsResponse)
def get_my_settings(current_user: UserRecord = Depends(get_current_user)):
    return account_service.load_settings(get_state_store().get_user(user_id=current_user.id))


@router.patch("/auth/me/settings", response_model=AccountSettingsResponse)
def update_my_settings(
    payload: AccountSettingsUpdate,
    current_user: UserRecord = Depends(get_current_user),
):
    return account_service.save_settings(current_user, payload)


@router.get("/auth/me/logins", response_model=List[LoginEvent])
def get_my_logins(current_user: UserRecord = Depends(get_current_user)):
    return account_service.list_logins(current_user.id)


@router.get("/auth/me/usage", response_model=AccountUsage)
def get_my_usage(current_user: UserRecord = Depends(get_current_user)):
    return account_service.account_usage(current_user.id)


@router.patch("/auth/me", response_model=AuthResponse)
def update_me(
    payload: ProfileUpdatePayload,
    current_user: UserRecord = Depends(get_current_user),
):
    """Update the signed-in user's display name and, optionally, password."""
    next_name = payload.name.strip() if payload.name is not None else current_user.name
    if len(next_name) < 2:
        raise HTTPException(status_code=400, detail="昵称至少需要 2 个字符")

    wants_password_change = bool(payload.newPassword)
    if wants_password_change:
        _check_new_password(payload.newPassword)
        if not payload.currentPassword or not verify_password(
            payload.currentPassword,
            current_user.passwordHash,
        ):
            raise HTTPException(status_code=400, detail="当前密码不正确")

    changes = {"name": next_name} if payload.name is not None else {}
    if wants_password_change:
        changes["passwordHash"] = hash_password(payload.newPassword or "")
    store = get_state_store()
    try:
        with _session_write(store, current_user) as connection:
            stored = UserRecord(**store.update_user_metadata(
                current_user.id, changes=changes, require_active=True, connection=connection,
                expected_password_hash=current_user.passwordHash if wants_password_change else None,
                increments=("tokenVersion",) if wants_password_change else (),
            ))
    except UserUpdateConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    return AuthResponse(
        token=create_auth_token(stored.email, stored.tokenVersion),
        user=user_to_public(stored),
    )


@router.post("/auth/me/avatar", response_model=AuthResponse)
async def upload_my_avatar(
    avatar: UploadFile = File(...),
    current_user: UserRecord = Depends(get_current_user),
):
    content = await avatar.read(MAX_AVATAR_BYTES + 1)
    await avatar.close()
    if not content:
        raise HTTPException(status_code=400, detail="头像文件为空")
    if len(content) > MAX_AVATAR_BYTES:
        raise HTTPException(status_code=413, detail="头像不能超过 5 MB")
    detected_type = detect_image_type(content)
    spec = AVATAR_IMAGE_SPECS.get(detected_type or "")
    if not spec:
        raise HTTPException(status_code=400, detail="头像仅支持 JPG、PNG 或 WebP 图片")

    extension, _mime_type = spec
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", current_user.id):
        raise HTTPException(status_code=400, detail="账号不支持上传头像")
    app_config.AVATARS_DIR.mkdir(parents=True, exist_ok=True)
    version = secrets.token_hex(16)
    next_path = app_config.AVATARS_DIR / f"{current_user.id}.{version}{extension}"
    store = get_state_store()
    # Write a new immutable file. The metadata commit is its publication point.
    stream = next_path.open("xb")
    try:
        with stream:
            stream.write(content)
        with _session_write(store, current_user) as connection:
            previous = store.get_user(user_id=current_user.id, connection=connection).get("avatarUrl")
            stored = UserRecord(**store.update_user_metadata(
                current_user.id, changes={
                    "avatarUpdatedAt": time.time(),
                    "avatarUrl": f"/api/auth/avatars/{current_user.id}?v={version}",
                }, connection=connection,
            ))
    except BaseException:
        _discard_avatar(next_path)
        raise
    # A concurrent update may already have published its own new file. Remove
    # only the version this transaction replaced, never every matching file.
    for old_path in _avatar_files(current_user.id, previous):
        if old_path != next_path:
            _discard_avatar(old_path)
    return AuthResponse(
        token=create_auth_token(stored.email, stored.tokenVersion),
        user=user_to_public(stored),
    )


@router.get("/auth/avatars/{user_id}")
def get_user_avatar(user_id: str, expires: int, signature: str):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", user_id):
        raise HTTPException(status_code=404, detail="头像不存在")
    if not verify_download_signature(
        f"{AVATAR_SIGNATURE_PREFIX}{user_id}",
        expires,
        signature,
        avatar_url_signing_key(),
    ):
        raise HTTPException(status_code=403, detail="Avatar link is invalid or expired")
    # Replacing an avatar can retire the old file between lookup and open.
    # Read at most one bounded avatar and retry a single concurrent change.
    for _ in range(2):
        avatar_path = avatar_path_for_user(user_id)
        if avatar_path:
            try:
                with avatar_path.open("rb") as stream:
                    content = stream.read(MAX_AVATAR_BYTES + 1)
                if len(content) > MAX_AVATAR_BYTES:
                    raise HTTPException(status_code=404, detail="头像不存在")
                break
            except FileNotFoundError:
                continue
    else:
        raise HTTPException(status_code=404, detail="头像不存在")
    media_type = next(
        mime_type
        for extension, mime_type in AVATAR_IMAGE_SPECS.values()
        if avatar_path.suffix == extension
    )
    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Cache-Control": "private, max-age=86400",
            "X-Content-Type-Options": "nosniff",
        },
    )

@router.post("/auth/refresh", response_model=AuthResponse)
def refresh_auth(current_user: UserRecord = Depends(get_current_user)):
    return AuthResponse(token=create_auth_token(current_user.email, current_user.tokenVersion), user=user_to_public(current_user))


@router.post("/auth/revoke-sessions", response_model=AuthResponse)
def revoke_own_sessions(current_user: UserRecord = Depends(get_current_user)):
    """Revokes every outstanding session for this user, then issues a fresh
    token so the calling device stays signed in."""
    with _session_write(get_state_store(), current_user) as connection:
        updated = revoke_user_sessions(current_user.id, connection=connection)
    return AuthResponse(
        token=create_auth_token(updated.email, updated.tokenVersion),
        user=user_to_public(updated),
    )


@router.get("/auth/me/mfa")
def get_my_mfa_status(current_user: UserRecord = Depends(get_current_user)):
    record = get_state_store().get_user_totp(current_user.id)
    enabled = bool(record and record["enabled"])
    return {
        "enabled": enabled,
        "recoveryRemaining": len(record["recoveryHashes"]) if enabled and record else 0,
        "requiredForRole": bool(app_config.REQUIRE_ADMIN_2FA and is_admin_role(current_user.role)),
    }


@router.post("/auth/me/mfa/setup")
def setup_my_mfa(response: Response, current_user: UserRecord = Depends(get_current_user)):
    store = get_state_store()
    existing = store.get_user_totp(current_user.id)
    if existing and existing["enabled"]:
        raise HTTPException(status_code=409, detail="已开启两步验证，如需重新绑定请先关闭当前验证器")
    secret = generate_totp_secret()
    recovery_codes = generate_recovery_codes()
    recovery_hashes = [hash_recovery_code(code, app_config.AUTH_SECRET) for code in recovery_codes]
    secret_enc = encrypt_totp_secret(secret, app_config.AUTH_SECRET)
    with _session_write(store, current_user) as connection:
        if store.get_user_totp(current_user.id, connection=connection) != existing:
            raise HTTPException(status_code=409, detail="两步验证设置已更新，请刷新后重试")
        store.upsert_user_totp_setup(
            current_user.id, secret_enc=secret_enc, recovery_hashes=recovery_hashes,
            now=time.time(), connection=connection,
        )
    response.headers["Cache-Control"] = "no-store"
    return {
        "secret": secret,
        "otpauthUri": build_otpauth_uri(secret, account_email=current_user.email),
        "recoveryCodes": recovery_codes,
    }


@router.post("/auth/me/mfa/enable", response_model=AuthResponse)
def enable_my_mfa(payload: TotpConfirmPayload, current_user: UserRecord = Depends(get_current_user)):
    store = get_state_store()
    record = store.get_user_totp(current_user.id)
    if not record:
        raise HTTPException(status_code=400, detail="请先生成两步验证密钥")
    if record["enabled"]:
        raise HTTPException(status_code=409, detail="两步验证已处于开启状态")
    secret = decrypt_totp_secret(record["secretEnc"], app_config.AUTH_SECRET)
    matched_step = verify_totp_code(secret, payload.code)
    if matched_step is None:
        raise HTTPException(status_code=400, detail="验证码无效，请核对验证器当前 6 位数字")
    with _session_write(store, current_user) as connection:
        if store.get_user_totp(current_user.id, connection=connection) != record:
            raise HTTPException(status_code=409, detail="两步验证设置已更新，请刷新后重试")
        store.enable_user_totp(current_user.id, last_used_step=matched_step, now=time.time(), connection=connection)
        updated = revoke_user_sessions(current_user.id, connection=connection)
    return AuthResponse(
        token=create_auth_token(updated.email, updated.tokenVersion),
        user=user_to_public(updated),
    )


@router.post("/auth/me/mfa/disable", response_model=AuthResponse)
def disable_my_mfa(payload: TotpDisablePayload, current_user: UserRecord = Depends(get_current_user)):
    if not verify_password(payload.password, current_user.passwordHash):
        raise HTTPException(status_code=400, detail="当前密码不正确")
    store = get_state_store()
    record = store.get_user_totp(current_user.id)
    if not record or not record["enabled"]:
        raise HTTPException(status_code=400, detail="当前未开启两步验证")
    secret = decrypt_totp_secret(record["secretEnc"], app_config.AUTH_SECRET)
    matched_step = verify_totp_code(
        secret,
        payload.code,
        last_used_step=record.get("lastUsedStep"),
    )
    if matched_step is None:
        remaining = consume_recovery_code(
            payload.code,
            record.get("recoveryHashes") or [],
            app_config.AUTH_SECRET,
        )
        if remaining is None:
            raise HTTPException(status_code=400, detail="两步验证码或备用恢复码无效")
    with _session_write(store, current_user) as connection:
        if store.get_user_totp(current_user.id, connection=connection) != record:
            raise HTTPException(status_code=409, detail="两步验证设置已更新，请刷新后重试")
        store.delete_user_totp(current_user.id, connection=connection)
        updated = revoke_user_sessions(current_user.id, connection=connection)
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
    return {"updated": account_service.mark_all_notifications_read(current_user)}


@router.get("/notifications/banner", response_model=Optional[SiteBannerRecord])
def get_my_banner(response: Response, current_user: UserRecord = Depends(get_current_user)):
    response.headers["Cache-Control"] = "no-store"
    return get_state_store().get_pending_banner(current_user.id)


@router.post("/notifications/banner/{notification_id}/dismiss", status_code=204)
def dismiss_my_banner(notification_id: str, current_user: UserRecord = Depends(get_current_user)):
    store = get_state_store()
    try:
        with store.transaction() as connection:
            revalidate_session(store, current_user, connection)
            store.dismiss_banner(notification_id, current_user.id, connection=connection)
    except RecordNotFoundError as exc:
        raise HTTPException(status_code=404, detail="横幅不存在") from exc
    event_bus.publish(user_topic(current_user.id), {"type": "banner_changed"})
    return Response(status_code=204)


@router.post("/notifications/{notification_id}/read", response_model=NotificationRecord)
def read_notification(
    notification_id: str,
    current_user: UserRecord = Depends(get_current_user),
):
    try:
        notification = account_service.mark_notification_read(current_user, notification_id)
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

    The in-process event bus pushes updates without polling the inbox.
    """
    user_id = current_user.id
    session: Dict[str, Any] = {}

    def capture_session(verified: UserRecord) -> None:
        # The first check runs after subscription. Earlier grants may have
        # missed our queue and won't be reflected in the request's user.
        session.update(creditBalance=verified.creditBalance, role=verified.role)

    def encode(notification: Dict[str, Any]) -> str:
        return json.dumps(
            jsonable_encoder(NotificationRecord(**notification)),
            ensure_ascii=False,
            separators=(",", ":"),
        )

    async def replay(cursor: float):
        store = get_state_store()
        recent = await asyncio.to_thread(
            store.list_notifications, recipient_user_id=user_id,
            after_created_at=cursor, limit=101 if cursor > 0 else 100,
        )
        if len(recent) <= 100:
            for item in reversed(recent):
                yield item
            return
        # A reconnect with a real cursor must start at the oldest unseen item.
        # Bound the scan at the original high-water mark; live writes are queued.
        through = recent[0]["createdAt"]
        last_id = None
        while True:
            page = await asyncio.to_thread(
                store.notification_replay_page, user_id, after=cursor, after_id=last_id, through=through,
            )
            for item in page:
                yield item
            if len(page) < 100:
                return
            cursor, last_id = page[-1]["createdAt"], page[-1]["id"]

    async def event_stream():
        topic = user_topic(user_id)
        queue = event_bus.subscribe(
            topic, types={"notification", "account_changed", "site_control", "banner_changed"},
            reconnect_on_overflow=True,
        )
        cursor = max(float(after), 0.0)
        try:
            yield "retry: 2000\n\n"
            yield "event: banner\ndata: {}\n\n"
            async for notification in replay(cursor):
                cursor = max(cursor, float(notification["createdAt"]))
                yield f"event: notification\ndata: {encode(notification)}\n\n"
            # A resume has no inbox notice. Resync on every reconnect, after
            # replaying any older pause notifications from the catch-up list.
            control = await asyncio.to_thread(load_submission_control)
            yield f"event: control\ndata: {control.model_dump_json()}\n\n"
            # Grants and role changes need not create an inbox record. Allow
            # this authenticated client to detect missed changes on reconnect,
            # without forcing a token refresh on every healthy new connection.
            yield f"event: session\ndata: {json.dumps(session)}\n\n"
            while not await request.is_disconnected():
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15)
                except asyncio.TimeoutError:
                    yield ": heartbeat\n\n"
                    continue
                if event is None:
                    return
                notification = event.get("notification") or {}
                if event.get("type") == "account_changed":
                    yield "event: account\ndata: {}\n\n"
                    continue
                if event.get("type") == "site_control":
                    yield f"event: control\ndata: {json.dumps(event['control'], ensure_ascii=False)}\n\n"
                    continue
                if event.get("type") == "banner_changed" or notification.get("type") == ADMIN_BANNER_TYPE:
                    yield "event: banner\ndata: {}\n\n"
                    continue
                if event.get("type") != "notification":
                    continue
                created_at = float(notification.get("createdAt") or 0)
                if created_at <= cursor:
                    continue
                cursor = max(cursor, created_at)
                yield f"event: notification\ndata: {encode(notification)}\n\n"
        finally:
            event_bus.unsubscribe(topic, queue)

    return StreamingResponse(
        session_events(request, current_user, event_stream(), on_verified=capture_session),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
