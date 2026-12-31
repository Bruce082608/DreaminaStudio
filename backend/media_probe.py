"""Dependency-free media duration probing for MP4 / MOV reference videos.

Per-video pricing on external providers counts reference-video seconds, so
the backend must know the duration itself instead of trusting the client.
MP4 and QuickTime files share the ISO base media box layout; the movie
header box (``moov/mvhd``) carries the timescale and total duration.
"""
from __future__ import annotations

import struct
from pathlib import Path
from typing import BinaryIO, Optional

try:
    from .security_utils import detect_media_type
except ImportError:  # pragma: no cover - flat layout fallback
    from security_utils import detect_media_type

_MAX_BOXES = 4096


def _read_box_header(stream: BinaryIO, end: int) -> Optional[tuple[str, int, int]]:
    """Return (type, payload_start, box_end) for the box at the cursor."""
    start = stream.tell()
    if start + 8 > end:
        return None
    header = stream.read(8)
    if len(header) < 8:
        return None
    size, box_type = struct.unpack(">I4s", header)
    payload_start = start + 8
    if size == 1:
        large = stream.read(8)
        if len(large) < 8:
            return None
        size = struct.unpack(">Q", large)[0]
        payload_start += 8
    elif size == 0:
        size = end - start
    if size < payload_start - start or start + size > end:
        return None
    return box_type.decode("latin-1"), payload_start, start + size


def _find_child(stream: BinaryIO, start: int, end: int, wanted: str) -> Optional[tuple[int, int]]:
    stream.seek(start)
    for _ in range(_MAX_BOXES):
        box = _read_box_header(stream, end)
        if box is None:
            return None
        box_type, payload_start, box_end = box
        if box_type == wanted:
            return payload_start, box_end
        stream.seek(box_end)
    return None


def has_iso_video_payload(stream: BinaryIO, end: int) -> bool:
    """Require media bytes and a video handler, without decoding or reading mdat.

    A shared box budget bounds fragmented files and nested metadata. Only
    descend through moov/trak/mdia, never search raw bytes for a codec tag.
    """
    containers = ("moov", "trak", "mdia")
    remaining = _MAX_BOXES
    media = video = False

    def inspect(offset: int, limit: int, depth: int) -> bool:
        nonlocal remaining, media, video
        while offset < limit:
            if remaining <= 0:
                return False
            remaining -= 1
            stream.seek(offset)
            header = _read_box_header(stream, limit)
            if header is None:
                return False
            kind, start, offset = header
            if depth == 0 and kind == "mdat" and offset > start:
                media = True
            elif depth < len(containers) and kind == containers[depth]:
                if not inspect(start, offset, depth + 1):
                    return False
            elif depth == len(containers) and kind == "hdlr" and offset - start >= 24:
                # FullBox version/flags, pre_defined, handler_type, reserved[3].
                stream.seek(start + 8)
                if stream.read(4) == b"vide":
                    video = True
        return True

    return inspect(0, end, 0) and video and media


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


def probe_iso_media_duration(path: Path) -> Optional[float]:
    """Duration in seconds of an MP4 / MOV file, or ``None`` if unknown."""
    try:
        with Path(path).open("rb") as stream:
            stream.seek(0, 2)
            file_end = stream.tell()
            moov = _find_child(stream, 0, file_end, "moov")
            if moov is None:
                return None
            mvhd = _find_child(stream, moov[0], moov[1], "mvhd")
            if mvhd is None:
                return None
            stream.seek(mvhd[0])
            version_flags = stream.read(4)
            if len(version_flags) < 4:
                return None
            if version_flags[0] == 1:
                body = stream.read(28)
                if len(body) < 28:
                    return None
                timescale, duration = struct.unpack(">IQ", body[16:28])
            else:
                body = stream.read(16)
                if len(body) < 16:
                    return None
                timescale, duration = struct.unpack(">II", body[8:16])
            if not timescale or not duration or duration in {0xFFFFFFFF, 0xFFFFFFFFFFFFFFFF}:
                return None
            seconds = duration / timescale
            return round(seconds, 3) if seconds > 0 else None
    except (OSError, struct.error, ValueError):
        return None


def probe_image_size(path: Path) -> Optional[tuple[int, int]]:
    """(width, height) of a PNG / JPEG / WebP image from its header, or None."""
    try:
        with Path(path).open("rb") as stream:
            head = stream.read(32)
            if head.startswith(b"\x89PNG\r\n\x1a\n") and head[12:16] == b"IHDR":
                return struct.unpack(">II", head[16:24])
            if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
                chunk = head[12:16]
                stream.seek(12)
                data = stream.read(30)
                if chunk == b"VP8 " and len(data) >= 18:
                    width, height = struct.unpack("<HH", data[14:18])
                    return width & 0x3FFF, height & 0x3FFF
                if chunk == b"VP8L" and len(data) >= 13:
                    bits = int.from_bytes(data[9:13], "little")
                    return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
                if chunk == b"VP8X" and len(data) >= 18:
                    width = int.from_bytes(data[12:15], "little") + 1
                    height = int.from_bytes(data[15:18], "little") + 1
                    return width, height
                return None
            if head[:2] == b"\xff\xd8":
                stream.seek(2)
                for _ in range(_MAX_BOXES):
                    marker = stream.read(2)
                    if len(marker) < 2 or marker[0] != 0xFF:
                        return None
                    code = marker[1]
                    if code in (0xD8, 0x01) or 0xD0 <= code <= 0xD7:
                        continue
                    length_bytes = stream.read(2)
                    if len(length_bytes) < 2:
                        return None
                    length = struct.unpack(">H", length_bytes)[0]
                    if code in {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}:
                        data = stream.read(5)
                        if len(data) < 5:
                            return None
                        height, width = struct.unpack(">HH", data[1:5])
                        return width, height
                    stream.seek(length - 2, 1)
    except (OSError, struct.error, ValueError):
        return None
    return None
