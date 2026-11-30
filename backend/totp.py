"""RFC 6238 TOTP two-factor authentication and recovery code helpers (stdlib only)."""
import base64
import hashlib
import hmac
import re
import secrets
import struct
import time
from typing import Iterable, List, Optional, Tuple
from urllib.parse import quote

try:
    from .security_utils import derive_subkey
except ImportError:  # pragma: no cover - flat layout fallback
    from security_utils import derive_subkey

TOTP_ISSUER = "Dreamina Studio"
TOTP_DIGITS = 6
TOTP_PERIOD = 30
TOTP_WINDOW = 1
RECOVERY_CODE_COUNT = 8
RECOVERY_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def generate_totp_secret(byte_length: int = 20) -> str:
    return base64.b32encode(secrets.token_bytes(byte_length)).decode("ascii").rstrip("=")


def _decode_base32_secret(secret: str) -> bytes:
    cleaned = re.sub(r"[\s-]+", "", secret.strip().upper())
    if not cleaned:
        raise ValueError("Empty TOTP secret")
    padded = cleaned + ("=" * (-len(cleaned) % 8))
    return base64.b32decode(padded, casefold=True)


def normalize_totp_code(value: Optional[str]) -> str:
    if not value:
        return ""
    return re.sub(r"[\s-]+", "", value.strip().upper())


def compute_totp(
    secret: str,
    *,
    for_time: Optional[float] = None,
    step_offset: int = 0,
) -> Tuple[str, int]:
    key = _decode_base32_secret(secret)
    current = time.time() if for_time is None else float(for_time)
    step = int(current // TOTP_PERIOD) + int(step_offset)
    if step < 0:
        raise ValueError("Negative TOTP time step")
    digest = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    binary = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    code = str(binary % (10**TOTP_DIGITS)).zfill(TOTP_DIGITS)
    return code, step


def verify_totp_code(
    secret: str,
    code: Optional[str],
    *,
    for_time: Optional[float] = None,
    last_used_step: Optional[int] = None,
) -> Optional[int]:
    normalized = normalize_totp_code(code)
    if not re.fullmatch(rf"\d{{{TOTP_DIGITS}}}", normalized):
        return None
    for offset in range(-TOTP_WINDOW, TOTP_WINDOW + 1):
        try:
            candidate, step = compute_totp(secret, for_time=for_time, step_offset=offset)
        except ValueError:
            return None
        if hmac.compare_digest(candidate, normalized):
            if last_used_step is not None and step <= int(last_used_step):
                return None
            return step
    return None


def build_otpauth_uri(
    secret: str,
    *,
    account_email: str,
    issuer: str = TOTP_ISSUER,
) -> str:
    label = f"{quote(issuer)}:{quote(account_email)}"
    return (
        f"otpauth://totp/{label}"
        f"?secret={secret}&issuer={quote(issuer)}&algorithm=SHA1&digits={TOTP_DIGITS}&period={TOTP_PERIOD}"
    )


def generate_recovery_codes(count: int = RECOVERY_CODE_COUNT) -> List[str]:
    codes: List[str] = []
    for _ in range(count):
        raw = "".join(secrets.choice(RECOVERY_ALPHABET) for _ in range(8))
        codes.append(f"{raw[:4]}-{raw[4:]}")
    return codes


def hash_recovery_code(code: str, master_secret: str) -> str:
    key = derive_subkey(master_secret, "totp-recovery-code")
    normalized = normalize_totp_code(code)
    return hmac.new(key, normalized.encode("utf-8"), hashlib.sha256).hexdigest()


def consume_recovery_code(
    code: Optional[str],
    stored_hashes: Iterable[str],
    master_secret: str,
) -> Optional[List[str]]:
    normalized = normalize_totp_code(code)
    if not re.fullmatch(r"[A-Z0-9]{8}", normalized):
        return None
    candidate_hash = hash_recovery_code(normalized, master_secret)
    hashes = list(stored_hashes)
    matched_index: Optional[int] = None
    for idx, stored in enumerate(hashes):
        if hmac.compare_digest(stored, candidate_hash):
            matched_index = idx
    if matched_index is None:
        return None
    return [item for idx, item in enumerate(hashes) if idx != matched_index]


def encrypt_totp_secret(secret: str, master_secret: str) -> str:
    enc_key = derive_subkey(master_secret, "totp-secret-enc")
    mac_key = derive_subkey(master_secret, "totp-secret-mac")
    nonce = secrets.token_bytes(16)
    plaintext = secret.encode("utf-8")
    keystream = hmac.new(enc_key, nonce, hashlib.sha256).digest()
    if len(plaintext) > len(keystream):
        raise ValueError("TOTP secret exceeds stream block size")
    ciphertext = bytes(a ^ b for a, b in zip(plaintext, keystream))
    tag = hmac.new(mac_key, nonce + ciphertext, hashlib.sha256).digest()[:16]
    return "enc1:" + base64.urlsafe_b64encode(nonce + ciphertext + tag).decode("ascii").rstrip("=")


def decrypt_totp_secret(stored_value: str, master_secret: str) -> str:
    if not stored_value.startswith("enc1:"):
        return stored_value
    enc_key = derive_subkey(master_secret, "totp-secret-enc")
    mac_key = derive_subkey(master_secret, "totp-secret-mac")
    encoded = stored_value.removeprefix("enc1:")
    raw = base64.urlsafe_b64decode(encoded + ("=" * (-len(encoded) % 4)))
    if len(raw) < 33:
        raise ValueError("Corrupted encrypted TOTP secret")
    nonce = raw[:16]
    tag = raw[-16:]
    ciphertext = raw[16:-16]
    expected_tag = hmac.new(mac_key, nonce + ciphertext, hashlib.sha256).digest()[:16]
    if not hmac.compare_digest(tag, expected_tag):
        raise ValueError("Invalid TOTP secret MAC")
    keystream = hmac.new(enc_key, nonce, hashlib.sha256).digest()
    plaintext = bytes(a ^ b for a, b in zip(ciphertext, keystream))
    return plaintext.decode("utf-8")
