"""Shared reference-media and download helpers for external video providers.

Images are sent inline as base64 data URLs when small; reference videos and
audio (and oversized images) are exposed through short-lived signed URLs under
``/api/provider-media/...`` so providers can fetch private uploads.
"""
import base64
import logging
import re
import tempfile
import time
from contextlib import asynccontextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Iterable, List, Optional
from urllib.parse import quote

import httpx

try:
    from . import app_config
    from .auth import provider_media_signing_key
    from .media_probe import has_iso_video_payload
    from .performance import run_blocking
    from .provider_errors import ExternalProviderError
    from .security_utils import detect_image_type, detect_media_type, sign_download_path
except ImportError:  # pragma: no cover - flat layout fallback
    import app_config
    from auth import provider_media_signing_key
    from media_probe import has_iso_video_payload
    from performance import run_blocking
    from provider_errors import ExternalProviderError
    from security_utils import detect_image_type, detect_media_type, sign_download_path

PROVIDER_MEDIA_TTL_SECONDS = 1800
INLINE_IMAGE_MAX_BYTES = 8 * 1024 * 1024
INLINE_TOTAL_MAX_BYTES = 40 * 1024 * 1024
DOWNLOAD_TIMEOUT = httpx.Timeout(180.0, connect=15.0)
IMAGE_DATA_TYPES = {
    ".jpg": "jpeg", ".jpeg": "jpeg", ".jfif": "jpeg", ".png": "png", ".webp": "webp",
    ".bmp": "bmp", ".tif": "tiff", ".tiff": "tiff", ".gif": "gif", ".heic": "heic", ".heif": "heif",
}


def provider_media_relative_path(path: Path) -> str:
    uploads_root = app_config.UPLOADS_DIR.resolve()
    target = Path(path).resolve()
    return target.relative_to(uploads_root).as_posix()


def signed_provider_media_url(path: Path, *, now: Optional[float] = None) -> str:
    """Short-lived public URL a provider can download a private reference file from."""
    base_url = app_config.PUBLIC_BASE_URL
    if not base_url:
        raise ExternalProviderError(
            "服务器未配置公网地址（DREAMINA_PUBLIC_BASE_URL），无法向生成服务提供参考素材",
            code="PublicBaseUrlMissing",
        )
    relative_path = provider_media_relative_path(path)
    expires_at = int((now if now is not None else time.time()) + PROVIDER_MEDIA_TTL_SECONDS)
    signature = sign_download_path(f"provider-media/{relative_path}", expires_at, provider_media_signing_key())
    encoded = "/".join(quote(part) for part in relative_path.split("/"))
    return f"{base_url}/api/provider-media/{encoded}?expires={expires_at}&signature={signature}"


def image_url_for(path: Path, inline_budget: List[int]) -> str:
    suffix = Path(path).suffix.lower()
    data_type = IMAGE_DATA_TYPES.get(suffix)
    size = Path(path).stat().st_size
    if data_type and size <= INLINE_IMAGE_MAX_BYTES and inline_budget[0] + size <= INLINE_TOTAL_MAX_BYTES:
        inline_budget[0] += size
        encoded = base64.b64encode(Path(path).read_bytes()).decode("ascii")
        return f"data:image/{data_type};base64,{encoded}"
    return signed_provider_media_url(Path(path))


_private_media_request = ContextVar("private_media_request", default=False)


def _public_httpx_event(_record: logging.LogRecord) -> bool:
    # HTTPX logs the entire URL at INFO. Tokens may also live in a redirect
    # target's path. Keep diagnostics for other requests running concurrently.
    return not _private_media_request.get()


logging.getLogger("httpx").addFilter(_public_httpx_event)


@asynccontextmanager
async def private_media_stream(client: httpx.AsyncClient, url, **options):
    token = _private_media_request.set(True)
    try:
        async with client.stream("GET", url, **options) as response:
            logging.getLogger(__name__).info("Provider media response HTTP %s", response.status_code)
            yield response
    finally:
        _private_media_request.reset(token)


async def download_to(url: str, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    async with httpx.AsyncClient(timeout=DOWNLOAD_TIMEOUT, follow_redirects=True) as client:
        async with private_media_stream(client, url) as response:
            await publish_download(response, destination)


async def publish_download(response: httpx.Response, destination: Path) -> None:
    """Publish only a complete response. Concurrent attempts own distinct files."""
    # These clients request the whole object, never a byte range.
    if response.status_code != 200 or "content-range" in response.headers:
        raise httpx.ReadError(f"Expected a complete media response (HTTP {response.status_code})")
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=destination.parent, suffix=".part", delete=False) as handle:
            temporary = Path(handle.name)
            async for chunk in response.aiter_bytes(1024 * 1024):
                handle.write(chunk)
            size = handle.tell()
        # Content-Length counts encoded bytes, while aiter_bytes transparently
        # decompresses the response. Compare only like-for-like byte counts.
        length = response.headers.get("content-length")
        if length is not None and response.headers.get("content-encoding", "identity").lower() == "identity":
            if not length.isdecimal() or length.lstrip("0") != str(size):
                raise httpx.ReadError("Incomplete media download")
        if not size or (
            destination.suffix.lower() == ".mp4"
            and not await run_blocking("provider_video_check", is_mp4, temporary)
        ):
            raise httpx.ReadError("Invalid or empty media download")
        if destination.suffix.lower() == ".png":
            with temporary.open("rb") as frame:
                if not detect_image_type(frame.read(12)):
                    raise httpx.ReadError("Invalid last frame")
        temporary.replace(destination)
        temporary = None
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                logging.getLogger(__name__).warning("Unable to remove a partial media download")


def is_mp4(path: Path) -> bool:
    """Check container boundaries and a video track before publishing a paid result."""
    try:
        with path.open("rb") as handle:
            header = handle.read(4096)
            size = handle.seek(0, 2)
            return _has_video_brand(header, size) and has_iso_video_payload(handle, size)
    except OSError:
        return False


def _has_video_brand(header: bytes, size: int) -> bool:
    if len(header) < 16 or header[4:8] != b"ftyp":
        return False
    box_size = int.from_bytes(header[:4], "big")
    extended = box_size == 1
    if extended:
        box_size = int.from_bytes(header[8:16], "big")
    # Size, type, optional 64-bit size, major brand, minor version and
    # zero or more four-byte compatible brands.
    minimum_size = 24 if extended else 16
    if not minimum_size <= box_size <= size - 8 or box_size % 4:
        return False
    # Photos and audio can use ftyp too. Normalize the extended header for
    # the same bounded brand inspection used by the reference-media API.
    if extended:
        header = (min(box_size, len(header)) - 8).to_bytes(4, "big") + b"ftyp" + header[16:]
    return detect_media_type(header) == "video/mp4"


def reference_prompt(prompt: str, task_type: str, image_labels: Iterable[str] = ()) -> str:
    """Convert the site's ``@image_file_N`` slots into 图片N wording for providers."""
    text = re.sub(r"@image_file_(\d+)", lambda match: f"（图片{match.group(1)}）", prompt or "").strip()
    labels = [label for label in image_labels if label]
    if task_type == "multimodal2video" and labels:
        mapping = "、".join(f"{label}=图片{index}" for index, label in enumerate(labels, start=1))
        text = f"参考素材对应关系：{mapping}。{text}"
    return text
