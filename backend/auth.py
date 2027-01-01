"""Authentication primitives: password hashing, tokens, rate limits, signed URLs."""
import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from pathlib import Path
from typing import Optional
from urllib.parse import quote, unquote, urlsplit

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import HTTPException, Request

try:
    from . import app_config
    from .app_config import (
        AUTH_SECRET,
        AUTH_TOKEN_TTL_SECONDS,
        EMAIL_VERIFICATION_SECRET,
        LOGIN_RATE_LIMIT_MAX_KEYS,
        OUTPUT_URL_TTL_SECONDS,
        REGISTER_RATE_LIMIT_MAX_ATTEMPTS,
        REGISTER_RATE_LIMIT_WINDOW_SECONDS,
    )
    from .settings_service import load_submission_control
    from .schemas import PublicUser, UserRecord
    from .security_utils import (
        BoundedFailureLimiter,
        derive_subkey,
        extract_client_ip,
        sign_download_path,
    )
except ImportError:  # pragma: no cover - flat layout fallback
    import app_config
    from app_config import (
        AUTH_SECRET,
        AUTH_TOKEN_TTL_SECONDS,
        EMAIL_VERIFICATION_SECRET,
        LOGIN_RATE_LIMIT_MAX_KEYS,
        OUTPUT_URL_TTL_SECONDS,
        REGISTER_RATE_LIMIT_MAX_ATTEMPTS,
        REGISTER_RATE_LIMIT_WINDOW_SECONDS,
    )
    from settings_service import load_submission_control
    from schemas import PublicUser, UserRecord
    from security_utils import (
        BoundedFailureLimiter,
        derive_subkey,
        extract_client_ip,
        sign_download_path,
    )

logger = logging.getLogger("dreamina_backend")

login_failure_limiter = BoundedFailureLimiter(
    window_seconds=app_config.LOGIN_RATE_LIMIT_WINDOW_SECONDS,
    max_attempts=app_config.LOGIN_RATE_LIMIT_MAX_ATTEMPTS,
    max_keys=LOGIN_RATE_LIMIT_MAX_KEYS,
)
login_ip_failure_limiter = BoundedFailureLimiter(
    window_seconds=app_config.LOGIN_RATE_LIMIT_WINDOW_SECONDS,
    max_attempts=app_config.LOGIN_IP_RATE_LIMIT_MAX_ATTEMPTS,
    max_keys=LOGIN_RATE_LIMIT_MAX_KEYS,
)
login_email_failure_limiter = BoundedFailureLimiter(
    window_seconds=app_config.LOGIN_RATE_LIMIT_WINDOW_SECONDS,
    max_attempts=app_config.LOGIN_EMAIL_RATE_LIMIT_MAX_ATTEMPTS,
    max_keys=LOGIN_RATE_LIMIT_MAX_KEYS,
)
registration_limiter = BoundedFailureLimiter(
    window_seconds=REGISTER_RATE_LIMIT_WINDOW_SECONDS,
    max_attempts=REGISTER_RATE_LIMIT_MAX_ATTEMPTS,
    max_keys=LOGIN_RATE_LIMIT_MAX_KEYS,
)
redeem_failure_limiter = BoundedFailureLimiter(
    window_seconds=app_config.REDEEM_RATE_LIMIT_WINDOW_SECONDS,
    max_attempts=app_config.REDEEM_RATE_LIMIT_MAX_ATTEMPTS,
    max_keys=LOGIN_RATE_LIMIT_MAX_KEYS,
)
redeem_attempt_limiter = BoundedFailureLimiter(
    window_seconds=app_config.REDEEM_RATE_LIMIT_WINDOW_SECONDS,
    max_attempts=max(20, app_config.REDEEM_RATE_LIMIT_MAX_ATTEMPTS * 3),
    max_keys=LOGIN_RATE_LIMIT_MAX_KEYS,
)
# Kept as an alias for backwards-compatible tests and operational introspection.
login_failures = login_failure_limiter._entries


def reset_login_limiters() -> None:
    login_failure_limiter.clear_all()
    login_ip_failure_limiter.clear_all()
    login_email_failure_limiter.clear_all()


def _master_auth_secret() -> str:
    return app_config.AUTH_SECRET or AUTH_SECRET


def auth_token_signing_key() -> bytes:
    return derive_subkey(_master_auth_secret(), "auth-token")


def output_url_signing_key() -> bytes:
    return derive_subkey(_master_auth_secret(), "output-download")


def thumb_url_signing_key() -> bytes:
    return derive_subkey(_master_auth_secret(), "thumb-download")


def asset_thumb_url_signing_key() -> bytes:
    return derive_subkey(_master_auth_secret(), "asset-thumb-download")


def provider_media_signing_key() -> bytes:
    return derive_subkey(_master_auth_secret(), "provider-media")


def avatar_url_signing_key() -> bytes:
    return derive_subkey(_master_auth_secret(), "avatar-download")


# User Auth Helpers
# ==========================================

EMAIL_LOCAL_PATTERN = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+$")
PASSWORD_HASHER = PasswordHasher(
    time_cost=2,
    memory_cost=19 * 1024,
    parallelism=1,
    hash_len=32,
    salt_len=16,
)
_DUMMY_PASSWORD_HASH = PASSWORD_HASHER.hash("dreamina-dummy-constant-time-check-never-matches")


def normalize_email_address(value: str) -> str:
    email = value.strip()
    if not email or len(email) > 254 or email.count("@") != 1:
        raise ValueError("Please enter a valid email")
    local_part, domain = email.rsplit("@", 1)
    if (
        not local_part
        or len(local_part) > 64
        or local_part.startswith(".")
        or local_part.endswith(".")
        or ".." in local_part
        or not EMAIL_LOCAL_PATTERN.fullmatch(local_part)
    ):
        raise ValueError("Please enter a valid email")
    try:
        ascii_domain = domain.rstrip(".").encode("idna").decode("ascii").lower()
    except UnicodeError as error:
        raise ValueError("Please enter a valid email") from error
    labels = ascii_domain.split(".")
    if (
        len(labels) < 2
        or any(
            not label
            or len(label) > 63
            or label.startswith("-")
            or label.endswith("-")
            or not re.fullmatch(r"[a-z0-9-]+", label)
            for label in labels
        )
    ):
        raise ValueError("Please enter a valid email")
    normalized = f"{local_part.lower()}@{ascii_domain}"
    if len(normalized) > 254:
        raise ValueError("Please enter a valid email")
    return normalized


def hash_password(password: str, salt: Optional[str] = None) -> str:
    if salt is not None:
        # Retained only for deterministic compatibility with older maintenance tooling.
        iterations = 600000
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), iterations)
        encoded_digest = base64.b64encode(digest).decode("ascii")
        return f"pbkdf2_sha256${iterations}${salt}${encoded_digest}"
    return PASSWORD_HASHER.hash(password)

def verify_password(password: str, password_hash: str) -> bool:
    if password_hash.startswith("$argon2"):
        try:
            return PASSWORD_HASHER.verify(password_hash, password)
        except (InvalidHashError, VerificationError, VerifyMismatchError):
            return False
    try:
        algorithm, iterations, salt, expected_digest = password_hash.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt.encode("utf-8"),
            int(iterations),
        )
        actual_digest = base64.b64encode(digest).decode("ascii")
        return secrets.compare_digest(actual_digest, expected_digest)
    except ValueError:
        return False


def verify_dummy_password(password: str) -> None:
    """Spend the same Argon2id verification cost when an email does not exist."""
    verify_password(password, _DUMMY_PASSWORD_HASH)


def password_hash_needs_rehash(password_hash: str) -> bool:
    if not password_hash.startswith("$argon2"):
        return True
    try:
        return PASSWORD_HASHER.check_needs_rehash(password_hash)
    except InvalidHashError:
        return True

def encode_base64url(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")

def decode_base64url(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(f"{value}{padding}")

def create_auth_token(email: str, token_version: int = 0) -> str:
    issued_at = time.time()
    payload = {
        "email": email.lower(),
        "iat": issued_at,
        "exp": issued_at + AUTH_TOKEN_TTL_SECONDS,
        "nonce": secrets.token_hex(8),
        "tv": int(token_version),
    }
    encoded_payload = encode_base64url(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signature = hmac.new(auth_token_signing_key(), encoded_payload.encode("ascii"), hashlib.sha256).digest()
    return f"{encoded_payload}.{encode_base64url(signature)}"

def parse_auth_token_payload(token: str) -> dict:
    try:
        encoded_payload, encoded_signature = token.split(".", 1)
        expected_signature = hmac.new(
            auth_token_signing_key(),
            encoded_payload.encode("ascii"),
            hashlib.sha256,
        ).digest()
        actual_signature = decode_base64url(encoded_signature)
        if not hmac.compare_digest(actual_signature, expected_signature):
            raise ValueError("Invalid signature")

        payload = json.loads(decode_base64url(encoded_payload).decode("utf-8"))
        now = time.time()
        expires_at = float(payload.get("exp", 0))
        issued_at = float(payload.get("iat", 0))
        if expires_at <= now or issued_at > now + 300:
            raise ValueError("Expired token")
        try:
            token_version = int(payload.get("tv", 0))
        except (TypeError, ValueError):
            token_version = 0
        return {"email": str(payload["email"]).lower(), "tv": token_version, "exp": expires_at}
    except (KeyError, TypeError, ValueError, json.JSONDecodeError):
        raise HTTPException(status_code=401, detail="Invalid or expired session") from None


def user_to_public(user: UserRecord) -> PublicUser:
    data = user.model_dump(exclude={"passwordHash", "lastActiveAt"})
    data["avatarUrl"] = sign_avatar_url(user.id, user.avatarUrl)
    try:
        totp_enabled = app_config.get_state_store().has_user_totp(user.id)
    except Exception:
        totp_enabled = False
    return PublicUser(
        **data,
        lastActiveAt=user.latest_activity_at,
        totpEnabled=totp_enabled,
    )

def request_client_ip(request: Request) -> str:
    peer_ip = request.client.host if request.client else None
    return extract_client_ip(
        peer_ip,
        request.headers.get("x-real-ip"),
        trust_proxy_headers=app_config.TRUST_PROXY_HEADERS,
    )


def email_verification_digest(*, challenge_id: str, email: str, purpose: str, code: str) -> str:
    value = f"{challenge_id}:{purpose}:{email}:{code}".encode("utf-8")
    return hmac.new(
        EMAIL_VERIFICATION_SECRET.encode("utf-8"),
        value,
        hashlib.sha256,
    ).hexdigest()


def email_verification_request_ip_hash(request: Request) -> str:
    value = f"email-verification-ip:{request_client_ip(request)}".encode("utf-8")
    return hmac.new(
        EMAIL_VERIFICATION_SECRET.encode("utf-8"),
        value,
        hashlib.sha256,
    ).hexdigest()


def assert_public_registration_enabled() -> None:
    if not app_config.ALLOW_PUBLIC_REGISTRATION:
        raise HTTPException(status_code=403, detail="Public registration is disabled")
    control = load_submission_control()
    if not control.registrationEnabled:
        raise HTTPException(
            status_code=503,
            detail=control.registrationMessage,
            headers={"Retry-After": "3600"},
        )


def login_rate_limit_key(request: Request, email: str) -> str:
    return f"{request_client_ip(request)}:{email.lower()}"


def assert_login_allowed(request: Request, email: str) -> None:
    ip = request_client_ip(request)
    normalized_email = email.lower()
    pair_key = f"{ip}:{normalized_email}"
    login_failure_limiter.window_seconds = app_config.LOGIN_RATE_LIMIT_WINDOW_SECONDS
    login_failure_limiter.max_attempts = app_config.LOGIN_RATE_LIMIT_MAX_ATTEMPTS
    login_ip_failure_limiter.window_seconds = app_config.LOGIN_RATE_LIMIT_WINDOW_SECONDS
    login_ip_failure_limiter.max_attempts = app_config.LOGIN_IP_RATE_LIMIT_MAX_ATTEMPTS
    login_email_failure_limiter.window_seconds = app_config.LOGIN_RATE_LIMIT_WINDOW_SECONDS
    login_email_failure_limiter.max_attempts = app_config.LOGIN_EMAIL_RATE_LIMIT_MAX_ATTEMPTS
    for limiter, key in (
        (login_failure_limiter, pair_key),
        (login_ip_failure_limiter, ip),
        (login_email_failure_limiter, normalized_email),
    ):
        allowed, retry_after = limiter.is_allowed(key)
        if not allowed:
            raise HTTPException(
                status_code=429,
                detail="Too many failed login attempts. Please try again later.",
                headers={"Retry-After": str(retry_after)},
            )


def record_login_failure(request: Request, email: str) -> None:
    ip = request_client_ip(request)
    normalized_email = email.lower()
    login_failure_limiter.record_failure(f"{ip}:{normalized_email}")
    login_ip_failure_limiter.record_failure(ip)
    login_email_failure_limiter.record_failure(normalized_email)


def clear_login_failures(request: Request, email: str) -> None:
    ip = request_client_ip(request)
    normalized_email = email.lower()
    login_failure_limiter.clear(f"{ip}:{normalized_email}")
    login_email_failure_limiter.clear(normalized_email)


def assert_redeem_allowed(request: Request, user_id: str) -> None:
    ip = request_client_ip(request)
    redeem_failure_limiter.window_seconds = app_config.REDEEM_RATE_LIMIT_WINDOW_SECONDS
    redeem_failure_limiter.max_attempts = app_config.REDEEM_RATE_LIMIT_MAX_ATTEMPTS
    redeem_attempt_limiter.window_seconds = app_config.REDEEM_RATE_LIMIT_WINDOW_SECONDS
    redeem_attempt_limiter.max_attempts = max(20, app_config.REDEEM_RATE_LIMIT_MAX_ATTEMPTS * 3)
    for limiter, key in (
        (redeem_failure_limiter, f"fail:user:{user_id}"),
        (redeem_failure_limiter, f"fail:ip:{ip}"),
        (redeem_attempt_limiter, f"try:user:{user_id}"),
    ):
        allowed, retry_after = limiter.is_allowed(key)
        if not allowed:
            raise HTTPException(
                status_code=429,
                detail="兑换尝试过于频繁，请稍后再试",
                headers={"Retry-After": str(retry_after)},
            )
    redeem_attempt_limiter.record_failure(f"try:user:{user_id}")


def record_redeem_failure(request: Request, user_id: str) -> None:
    ip = request_client_ip(request)
    redeem_failure_limiter.record_failure(f"fail:user:{user_id}")
    redeem_failure_limiter.record_failure(f"fail:ip:{ip}")


def assert_registration_allowed(request: Request) -> None:
    assert_public_registration_enabled()
    key = request_client_ip(request)
    allowed, retry_after = registration_limiter.is_allowed(key)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Too many registration attempts. Please try again later.",
            headers={"Retry-After": str(retry_after)},
        )
    registration_limiter.record_failure(key)


def normalize_output_relative_path(value: str) -> str:
    decoded = unquote(value).replace("\\", "/").lstrip("/")
    path = Path(decoded)
    if not decoded or path.is_absolute() or ".." in path.parts:
        raise ValueError("Invalid output path")
    return path.as_posix()


def sign_output_url(url: Optional[str]) -> Optional[str]:
    if not url:
        return url
    parsed = urlsplit(url)
    prefixes = ("/api/outputs/", "/outputs/")
    prefix = next((item for item in prefixes if parsed.path.startswith(item)), None)
    if not prefix:
        return url
    relative_path = normalize_output_relative_path(parsed.path.removeprefix(prefix))
    expires_at = int(time.time()) + OUTPUT_URL_TTL_SECONDS
    signature = sign_download_path(relative_path, expires_at, output_url_signing_key())
    encoded_path = "/".join(quote(part) for part in Path(relative_path).parts)
    return f"/api/outputs/{encoded_path}?expires={expires_at}&signature={signature}"


THUMB_SIGNATURE_PREFIX = "thumbs/"
ASSET_THUMB_SIGNATURE_PREFIX = "asset-thumbs/"
AVATAR_SIGNATURE_PREFIX = "avatars/"


def sign_output_thumb_url(url: Optional[str]) -> Optional[str]:
    """Cover-image link for an output URL, or None for anything not stored locally.

    Unlike output links it stays identical for a whole bucket, so a history card
    loads its cover from the browser cache on later visits. The signature covers
    ``thumbs/<path>`` and cannot open the original file.
    """
    if not url:
        return None
    parsed = urlsplit(url)
    prefix = next((item for item in ("/api/outputs/", "/outputs/") if parsed.path.startswith(item)), None)
    if not prefix:
        return None
    try:
        relative_path = normalize_output_relative_path(parsed.path.removeprefix(prefix))
    except ValueError:
        return None
    bucket = app_config.THUMB_URL_BUCKET_SECONDS
    expires_at = (int(time.time()) // bucket + 2) * bucket
    signature = sign_download_path(THUMB_SIGNATURE_PREFIX + relative_path, expires_at, thumb_url_signing_key())
    encoded_path = "/".join(quote(part) for part in Path(relative_path).parts)
    return f"/api/thumbs/{encoded_path}?expires={expires_at}&signature={signature}"


def sign_run_preview_url(
    media_type: Optional[str], final_url: Optional[str], scene_url: Optional[str], media_urls: list[str],
) -> Optional[str]:
    first_media = media_urls[0] if media_urls else None
    sources = (first_media, final_url, scene_url) if media_type == "image" else (final_url, scene_url, first_media)
    return next((cover for source in sources if (cover := sign_output_thumb_url(source))), None)


def sign_upload_thumb_url(image_id: Optional[str]) -> Optional[str]:
    """Bucketed signed thumbnail URL for an uploaded reference image.

    Stays identical for a whole bucket (default 24h) so browser HTTP cache serves
    asset library thumbnails directly without re-downloading full originals. The
    signature uses a dedicated subkey and cannot open the original upload.
    """
    cleaned = str(image_id or "").strip()
    if not cleaned or "/" in cleaned or "\\" in cleaned or ".." in cleaned:
        return None
    bucket = app_config.THUMB_URL_BUCKET_SECONDS
    expires_at = (int(time.time()) // bucket + 2) * bucket
    signature = sign_download_path(
        ASSET_THUMB_SIGNATURE_PREFIX + cleaned,
        expires_at,
        asset_thumb_url_signing_key(),
    )
    return f"/api/thumbs/_assets/{quote(cleaned, safe='')}?expires={expires_at}&signature={signature}"


def sign_avatar_url(user_id: str, url: Optional[str]) -> Optional[str]:
    if not url:
        return url
    parsed = urlsplit(url)
    if parsed.path not in {f"/api/auth/avatars/{user_id}", f"/auth/avatars/{user_id}"}:
        return url
    bucket = max(3600, int(app_config.AVATAR_URL_BUCKET_SECONDS))
    expires_at = (int(time.time()) // bucket + 2) * bucket
    signature = sign_download_path(f"{AVATAR_SIGNATURE_PREFIX}{user_id}", expires_at, avatar_url_signing_key())
    query_parts = [part for part in parsed.query.split("&") if part and not part.startswith(("expires=", "signature="))]
    query_parts.extend([f"expires={expires_at}", f"signature={signature}"])
    return f"/api/auth/avatars/{quote(user_id, safe='')}?{'&'.join(query_parts)}"

