"""Resolve approved platform links to temporary media or public page evidence."""

import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from importlib.util import find_spec
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlsplit

import httpx

try:
    from .security_utils import detect_media_type
except ImportError:  # pragma: no cover - flat layout fallback
    from security_utils import detect_media_type


SNAPANY_KEY = os.getenv("DREAMINA_INSPIRATION_SNAPANY_API_KEY", "").strip()
SNAPANY_ENDPOINT = "https://api.snapany.com/openapi/v1/extract/post"
MEDIA_DOMAINS = ("bilivideo.com", "bilivideo.cn", "douyinvod.com", "douyincdn.com", "bytevcloud.com", "snapany.com")
BILIBILI_AKAMAI_HOST = "upos-hz-mirrorakam.akamaized.net"
VIDEO_SUFFIX = {"video/mp4": ".mp4", "video/quicktime": ".mov", "video/webm": ".webm"}
AUDIO_SUFFIX = {"audio/mp4": ".m4a", "audio/mpeg": ".mp3", "audio/wav": ".wav", "audio/ogg": ".ogg"}
SUBTITLE_HEADING = re.compile(r"(?mi)^#{1,6}\s*(?:视频字幕|字幕|视频逐字稿|台词稿|transcript|captions)\s*[：:]?\s*\n")
TIMED_CUE = re.compile(r"(?m)^\s*\d{1,2}:\d{2}(?::\d{2})?[.,]\d{3}\s+-->\s+\d{1,2}:\d{2}(?::\d{2})?[.,]\d{3}")


class SourceMediaError(Exception):
    """A link provider could not supply a usable video file."""


@dataclass(frozen=True)
class BilibiliVideo:
    title: str
    description: str
    subtitles: str
    video_url: str
    audio_url: str
    headers: dict[str, str]


def bilibili_downloader_available() -> bool:
    return find_spec("yt_dlp") is not None


def bbdown_path() -> str | None:
    return shutil.which("bbdown-next")


def _bilibili_subtitles(info: dict) -> str:
    subtitles = info.get("requested_subtitles") or {}
    # Prefer the original Chinese track, then automatic Chinese and English captions.
    for prefix in ("zh", "ai-zh", "en", "ai-en"):
        for language, track in subtitles.items():
            if language != prefix and not language.startswith(f"{prefix}-"):
                continue
            if isinstance(track, dict) and track.get("ext") == "srt":
                captions = text_value(track.get("data"), 8000)
                if TIMED_CUE.search(captions):
                    return captions
    return ""


def extract_bilibili_video(link: str, max_seconds: int) -> BilibiliVideo:
    """Read a single public Bilibili video's media URLs and available subtitles."""
    # The caller already resolved and validated the watch URL. Generic extraction,
    # user's local yt-dlp settings, plug-ins, and playlist downloads stay disabled.
    command = [
        sys.executable, "-E", "-m", "yt_dlp", "--ignore-config", "--no-plugin-dirs", "--no-cache-dir",
        "--simulate", "--no-playlist", "--playlist-items", "1", "--use-extractors", "BiliBili",
        "--socket-timeout", "8", "--extractor-retries", "0", "--encoding", "utf-8",
        "--print", "%(.{title,description,duration,requested_formats,url,requested_subtitles,http_headers,ext})j",
        "--write-subs", "--write-auto-subs", "--sub-langs", "zh.*,ai-zh.*,en.*,ai-en.*", "--sub-format", "srt",
        "-f", "bv[ext=mp4][protocol=https]+ba[ext=m4a][protocol=https]/b[ext=mp4][protocol=https]/bv[ext=mp4][protocol=https]",
        "-S", "res:720,vcodec:h264", "--", link,
    ]
    try:
        result = subprocess.run(command, cwd=Path(sys.executable).parent, capture_output=True,
                                encoding="utf-8", errors="replace", timeout=25)
    except subprocess.TimeoutExpired as exc:
        raise SourceMediaError("B 站视频解析超时，可以稍后重试") from exc
    if result.returncode:
        error = result.stderr.lower()
        if "http error 412" in error or "http error 429" in error:
            raise SourceMediaError("B 站暂时限制了视频读取，可以稍后重试")
        if any(marker in error for marker in ("geo-restricted", "login", "premium", "private", "deleted")):
            raise SourceMediaError("B 站未开放此视频的匿名读取，请检查视频是否公开且可播放")
        raise SourceMediaError("B 站没有提供可下载的音画")
    try:
        info = json.loads(result.stdout)
    except ValueError as exc:
        raise SourceMediaError("无法读取 B 站视频信息") from exc
    duration = info.get("duration")
    if isinstance(duration, (int, float)) and math.isfinite(duration) and duration > max_seconds:
        raise SourceMediaError(f"链接视频超过 {max_seconds} 秒，可换用短视频或上传剪好的片段")

    tracks = info.get("requested_formats") or [info]
    video = next((track for track in tracks if track.get("ext") == "mp4" and track.get("url")), None)
    audio = next((track for track in tracks if track.get("ext") == "m4a" and track.get("url")), None)
    if not video:
        raise SourceMediaError("B 站没有返回可下载的视频轨道")
    video_url = text_value(video["url"], 8192)
    audio_url = text_value(audio["url"], 8192) if audio else ""
    if not _media_url(video_url) or (audio_url and not _media_url(audio_url)):
        raise SourceMediaError("B 站返回了无法验证的下载地址")
    supplied_headers = video.get("http_headers") or info.get("http_headers") or {}
    headers = {"Referer": link}
    if user_agent := text_value(supplied_headers.get("User-Agent"), 512):
        headers["User-Agent"] = user_agent
    return BilibiliVideo(text_value(info.get("title"), 300), text_value(info.get("description"), 12_000),
                         _bilibili_subtitles(info), video_url, audio_url, headers)


def extract_bilibili_with_bbdown(command: str, link: str, max_seconds: int) -> BilibiliVideo:
    """Read one part with BBDown Next 2.3's anonymous app extractor."""
    part = int(parse_qs(urlsplit(link).query).get("p", ["1"])[0])
    if part < 1:
        raise SourceMediaError("B 站视频分 P 无效")
    with tempfile.TemporaryDirectory(prefix="dreamina-bbdown-") as folder:
        try:
            result = subprocess.run(
                [command, link, "--info-only", "--api", "app", "--get", "av", "--pages", str(part),
                 "--max-retry", "0", "--no-force-http", "--no-force-host", "--work-dir", folder],
                cwd=folder, capture_output=True, encoding="utf-8", errors="replace", timeout=25,
            )
        except subprocess.TimeoutExpired as exc:
            raise SourceMediaError("备用下载器读取 B 站视频超时") from exc
    if result.returncode:
        raise SourceMediaError("备用下载器也未能读取这条 B 站视频")

    lines = result.stdout.splitlines()
    started = [match[1] for line in lines if (match := re.search(r"开始解析 P(\d+)[：:]", line))]
    if started != [str(part)]:
        raise SourceMediaError("备用下载器未找到链接指定的分 P")
    title = next((line.split("视频标题：", 1)[1] for line in lines if "视频标题：" in line), "")
    for line in lines:
        duration = re.search(rf"P{part}:\s+\[\d+\].*\[(?:(\d+)h)?(?:(\d+)m)?(\d+)s\]\s*$", line)
        if duration:
            hours, minutes, seconds = (int(value or 0) for value in duration.groups())
            if hours * 3600 + minutes * 60 + seconds > max_seconds:
                raise SourceMediaError(f"链接视频超过 {max_seconds} 秒，可换用短视频或上传剪好的片段")
            break

    video_url, audio_url = "", ""
    kind = ""
    for line in lines:
        if re.search(r"共计\s*\d+\s*条视频流", line):
            kind = "video"
        elif re.search(r"共计\s*\d+\s*条音频流", line):
            kind = "audio"
        elif kind and (stream := re.search(r"-\s+(https://\S+)\s*$", line)):
            url = stream[1]
            if _media_url(url):
                if kind == "video" and not video_url:
                    video_url = url
                elif kind == "audio" and not audio_url:
                    audio_url = url
    if not video_url:
        raise SourceMediaError("备用下载器未找到可用的视频轨道")
    # BBDown uses this UA for media and omits the web Referer on Android streams.
    return BilibiliVideo(text_value(title, 300), "", "", video_url, audio_url, {"User-Agent": "Mozilla/5.0"})


def text_value(value: object, limit: int) -> str:
    return value.strip()[:limit] if isinstance(value, str) else ""


def public_subtitles(markdown: str) -> str:
    heading = SUBTITLE_HEADING.search(markdown)
    if heading:
        return re.split(r"(?m)^#{1,6}\s+", markdown[heading.end():], maxsplit=1)[0].strip()[:8000]
    if TIMED_CUE.search(markdown):
        return markdown.strip()[:8000]
    return ""


def _media_url(url: str) -> bool:
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or ""
        return (parsed.scheme == "https" and parsed.port in (None, 443) and not parsed.username and not parsed.password
                and (host == BILIBILI_AKAMAI_HOST or
                     any(host == suffix or host.endswith(f".{suffix}") for suffix in MEDIA_DOMAINS)))
    except ValueError:
        return False


async def resolve_post(client: httpx.AsyncClient, link: str) -> dict:
    response = await client.post(SNAPANY_ENDPOINT, headers={"Authorization": f"Bearer {SNAPANY_KEY}"}, json={"url": link})
    response.raise_for_status()
    post = response.json()
    if not isinstance(post, dict):
        raise SourceMediaError("素材服务返回了无效数据")
    return post


def media_urls(post: dict) -> tuple[str, str, dict[str, str]]:
    medias = post.get("medias")
    if not isinstance(medias, list):
        raise SourceMediaError("素材服务未找到可读取的视频")
    for media in medias:
        if not isinstance(media, dict) or media.get("media_type") != "video":
            continue
        supplied_headers = media.get("headers")
        headers = {key: value for key, value in supplied_headers.items()
                   if key.lower() in {"referer", "user-agent"} and isinstance(value, str)} if isinstance(supplied_headers, dict) else {}
        variants = media.get("variants")
        if isinstance(variants, list):
            pairs = [(text_value(item.get("video_url"), 8192), text_value(item.get("audio_url"), 8192), item.get("quality"))
                     for item in variants if isinstance(item, dict)]
            pairs = [(video, audio, quality) for video, audio, quality in pairs if _media_url(video) and _media_url(audio)]
            if pairs:
                video, audio, _ = min(pairs, key=lambda pair: abs(pair[2] - 720) if isinstance(pair[2], (int, float)) else 10000)
                return video, audio, headers
        video = text_value(media.get("resource_url"), 8192)
        if _media_url(video):
            return video, "", headers
    raise SourceMediaError("素材服务未找到可读取的视频")


async def download_media(client: httpx.AsyncClient, url: str, headers: dict[str, str], output: Path, limit: int, *, audio: bool = False) -> Path:
    for _ in range(4):
        if not _media_url(url):
            raise SourceMediaError("链接返回了无法验证的素材地址")
        async with client.stream("GET", url, headers=headers, follow_redirects=False) as response:
            if response.is_redirect:
                url = urljoin(url, response.headers.get("location", ""))
                continue
            response.raise_for_status()
            length = response.headers.get("content-length", "")
            if length.isascii() and length.isdigit() and int(length) > limit:
                raise SourceMediaError("链接视频超过素材大小限制")
            total = 0
            prefix = bytearray()
            with output.open("wb") as file:
                async for chunk in response.aiter_bytes(64 * 1024):
                    total += len(chunk)
                    if total > limit:
                        raise SourceMediaError("链接视频超过素材大小限制")
                    if len(prefix) < 16:
                        prefix.extend(chunk[:16 - len(prefix)])
                    file.write(chunk)
            suffixes = AUDIO_SUFFIX if audio else VIDEO_SUFFIX
            media_type = detect_media_type(bytes(prefix))
            if audio and media_type == "video/mp4":
                media_type = "audio/mp4"  # Some DASH audio streams use generic ISO media brands.
            suffix = suffixes.get(media_type)
            if suffix is None:
                raise SourceMediaError("链接未返回可拆解的视频或音频文件")
            return output.rename(output.with_suffix(suffix))
    raise SourceMediaError("链接素材跳转过多")
