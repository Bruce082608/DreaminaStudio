import hashlib
import hmac
import ipaddress
import threading
import time
from collections import OrderedDict
from typing import Optional, Union

_HKDF_SALT = b"dreamina-studio-hkdf-v1"


def derive_subkey(master_secret: str, purpose: str, *, length: int = 32) -> bytes:
    """Derive a domain-separated subkey using RFC 5869 HKDF-SHA256."""
    if not master_secret:
        raise ValueError("master_secret must not be empty")
    if length <= 0 or length > 255 * 32:
        raise ValueError("Invalid derived key length")
    prk = hmac.new(_HKDF_SALT, master_secret.encode("utf-8"), hashlib.sha256).digest()
    info = purpose.encode("utf-8")
    blocks: list[bytes] = []
    previous = b""
    counter = 1
    while sum(len(block) for block in blocks) < length:
        previous = hmac.new(prk, previous + info + bytes([counter]), hashlib.sha256).digest()
        blocks.append(previous)
        counter += 1
    return b"".join(blocks)[:length]


def parse_bool(value: Optional[str], default: bool = False) -> bool:
    if value is None:
        return default
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    return default


def extract_client_ip(
    peer_ip: Optional[str],
    real_ip_header: Optional[str],
    *,
    trust_proxy_headers: bool,
) -> str:
    candidate = real_ip_header.strip() if trust_proxy_headers and real_ip_header else (peer_ip or "")
    try:
        return str(ipaddress.ip_address(candidate.strip()))
    except ValueError:
        return "unknown"


class BoundedFailureLimiter:
    def __init__(self, *, window_seconds: int, max_attempts: int, max_keys: int = 10000) -> None:
        self.window_seconds = max(1, int(window_seconds))
        self.max_attempts = max(1, int(max_attempts))
        self.max_keys = max(1, int(max_keys))
        self._entries: OrderedDict[str, list[float]] = OrderedDict()
        self._lock = threading.Lock()

    def _active(self, key: str, now: float) -> list[float]:
        cutoff = now - self.window_seconds
        return [timestamp for timestamp in self._entries.get(key, []) if timestamp >= cutoff]

    def is_allowed(self, key: str, *, now: Optional[float] = None) -> tuple[bool, int]:
        current = time.time() if now is None else now
        with self._lock:
            attempts = self._active(key, current)
            if attempts:
                self._entries[key] = attempts
                self._entries.move_to_end(key)
            else:
                self._entries.pop(key, None)
            if len(attempts) < self.max_attempts:
                return True, 0
            retry_after = max(1, int(attempts[0] + self.window_seconds - current))
            return False, retry_after

    def _prune_expired(self, now: float) -> None:
        cutoff = now - self.window_seconds
        expired = [
            key
            for key, timestamps in self._entries.items()
            if not any(timestamp >= cutoff for timestamp in timestamps)
        ]
        for key in expired:
            self._entries.pop(key, None)

    def record_failure(self, key: str, *, now: Optional[float] = None) -> None:
        current = time.time() if now is None else now
        with self._lock:
            attempts = self._active(key, current)
            attempts.append(current)
            self._entries[key] = attempts
            self._entries.move_to_end(key)
            if len(self._entries) > self.max_keys:
                self._prune_expired(current)
            while len(self._entries) > self.max_keys:
                evict_key = next(
                    (
                        candidate
                        for candidate, candidate_attempts in self._entries.items()
                        if candidate != key and len(candidate_attempts) < self.max_attempts
                    ),
                    None,
                )
                if evict_key is not None:
                    self._entries.pop(evict_key, None)
                else:
                    self._entries.popitem(last=False)

    def clear(self, key: str) -> None:
        with self._lock:
            self._entries.pop(key, None)

    def clear_all(self) -> None:
        with self._lock:
            self._entries.clear()

    @property
    def key_count(self) -> int:
        with self._lock:
            return len(self._entries)


def _secret_bytes(secret: Union[str, bytes, bytearray]) -> bytes:
    if isinstance(secret, (bytes, bytearray)):
        return bytes(secret)
    return secret.encode("utf-8")


def sign_download_path(path: str, expires_at: int, secret: Union[str, bytes, bytearray]) -> str:
    message = f"{path}\n{int(expires_at)}".encode("utf-8")
    return hmac.new(_secret_bytes(secret), message, hashlib.sha256).hexdigest()


def verify_download_signature(
    path: str,
    expires_at: int,
    signature: str,
    secret: Union[str, bytes, bytearray],
) -> bool:
    if int(expires_at) < int(time.time()):
        return False
    expected = sign_download_path(path, expires_at, secret)
    return hmac.compare_digest(expected, signature)


def detect_image_type(content: bytes) -> Optional[str]:
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "image/webp"
    return None


_MP4_AUDIO_BRANDS = {b"M4A ", b"M4B ", b"M4P "}
_HEIC_BRANDS = {b"heic", b"heix", b"heim", b"heis", b"hevc", b"hevx", b"hevm", b"hevs"}
_HEIF_BRANDS = {b"mif1", b"msf1", b"miaf"}
_AVIF_BRANDS = {b"avif", b"avis"}
PHOTO_UPLOAD_TYPES = {"image/heic", "image/heif", "image/avif"}


def detect_media_type(content: bytes) -> Optional[str]:
    """Detect the MIME type of an uploaded reference asset via magic bytes.

    Supports the image, video and audio formats accepted as official Dreamina
    CLI reference inputs. Returns None for unknown content.
    """
    image_type = detect_image_type(content)
    if image_type:
        return image_type
    if len(content) >= 12 and content[4:8] == b"ftyp":
        brand = content[8:12]
        if brand in _MP4_AUDIO_BRANDS:
            return "audio/mp4"
        if brand == b"qt  ":
            return "video/quicktime"
        # ISO BMFF photos share the ftyp box with MP4. Skip the minor version
        # and never read compatible brands from the next box (e.g. mdat).
        end = min(len(content), int.from_bytes(content[:4], "big"))
        brands = {brand} | {content[i:i + 4] for i in range(16, end - 3, 4)}
        if brands & _AVIF_BRANDS:
            return "image/avif"
        if brands & _HEIC_BRANDS:
            return "image/heic"
        if brands & _HEIF_BRANDS:
            return "image/heif"
        return "video/mp4"
    if content.startswith(b"\x1a\x45\xdf\xa3"):
        return "video/webm"
    if content.startswith(b"ID3") or content[:2] in {b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"}:
        return "audio/mpeg"
    if len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WAVE":
        return "audio/wav"
    if content.startswith(b"OggS"):
        return "audio/ogg"
    if content.startswith(b"fLaC"):
        return "audio/flac"
    return None


def media_kind_for_mime(mime_type: str) -> Optional[str]:
    if mime_type.startswith("image/"):
        return "image"
    if mime_type.startswith("video/"):
        return "video"
    if mime_type.startswith("audio/"):
        return "audio"
    return None
