"""Decode phone photos in a bounded child process before upload admission."""
import hashlib
import io
import os
from pathlib import Path
import subprocess
import sys


def normalize_photo(path: Path, limit: int) -> tuple[int, str]:
    """Replace a private staging file only. Return metadata for the stored JPEG."""
    try:
        result = subprocess.run(
            [sys.executable, "-I", str(Path(__file__).resolve()), str(path), str(limit)],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=25, env={k: os.environ[k] for k in ("SYSTEMROOT", "TEMP", "TMP") if k in os.environ},
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError("照片解码超时，请转为 JPG 后重试") from exc
    if result.returncode == 3:
        raise ValueError("照片尺寸过大，请缩小后重试")
    if result.returncode == 4:
        raise ValueError("照片转为 JPG 后超过大小限制，请压缩后重试")
    if result.returncode:
        raise ValueError("无法解码 HEIC、HEIF 或 AVIF 照片，请检查原图或转为 JPG 后重试")
    data = path.read_bytes()
    return len(data), hashlib.sha256(data).hexdigest()


def _convert(path: Path, limit: int) -> int:
    if sys.platform == "linux":
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (640 * 1024**2,) * 2)

    from PIL import AvifImagePlugin, Image, ImageOps
    from pillow_heif import register_heif_opener

    register_heif_opener(thumbnails=False, depth_images=False, aux_images=False, decode_threads=2)
    AvifImagePlugin.DEFAULT_MAX_THREADS = 2
    with Image.open(path, formats=["AVIF", "HEIF"]) as photo:
        if photo.width * photo.height > 52_000_000:
            return 3
        # libheif selects the primary image and applies container rotation.
        ImageOps.exif_transpose(photo, in_place=True)
        if photo.mode != "RGB":
            photo = photo.convert("RGB")
        for quality in (94, 88, 80):
            output = io.BytesIO()
            photo.save(output, format="JPEG", quality=quality)
            if output.tell() <= limit:
                path.write_bytes(output.getbuffer())
                return 0
        return 4


if __name__ == "__main__":
    sys.exit(_convert(Path(sys.argv[1]), int(sys.argv[2])))
