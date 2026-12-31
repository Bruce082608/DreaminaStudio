"""Detect models in the live 即梦短剧 CLI catalog and add them to the site.

The administrator presses a button: ``start_scan`` reads the official model
list, parameters and quotes with free, read-only commands (``model list``,
``model describe``, ``credit estimate``). ``register_model`` then stores one
reviewed model; ``load_registered_models`` applies the stored ones again when
the server starts. No code change or new front-end build is needed.

``describe`` output is not a documented format. The parser therefore searches
for the known concepts under several names and reports what it did not find;
those fields are left empty for the administrator, next to the raw answer.
"""
import asyncio
import json
import logging
import math
import re
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

try:
    from . import billing, dreamina_capabilities as capabilities, generation_providers, novel_provider
    from .app_config import get_state_store
    from .billing_service import load_generation_pricing_with_source, save_generation_pricing
    from .model_availability import NOVEL_REGISTRY_KEY
except ImportError:  # pragma: no cover - flat layout fallback
    import billing
    import dreamina_capabilities as capabilities
    import generation_providers
    import novel_provider
    from app_config import get_state_store
    from billing_service import load_generation_pricing_with_source, save_generation_pricing
    from model_availability import NOVEL_REGISTRY_KEY

logger = logging.getLogger("dreamina_backend")

SCAN_KEY = "novel-model-scan-v1"
INSTALLER_URL = "https://jimeng.jianying.com/novel-cli"
QUOTE_SECONDS = 5
# Site price over official quote used for the other jimeng-novel models.
SUGGESTED_MARGIN = 1.3
SCAN_CONCURRENCY = 3
RAW_LIMIT = 6000
VIDEO_RESOLUTIONS = ("480p", "720p", "768p", "1080p", "2k", "4k")
IMAGE_RESOLUTIONS = ("1k", "1.5k", "2k", "4k")
# Upper bounds of one submission (``AgentCreatePayload``).
MAX_SECONDS = 60
MAX_REFERENCES = {"image": 50, "video": 10, "audio": 10}
MAX_IMAGE_MODEL_REFERENCES = capabilities.IMAGE2IMAGE_INPUT_RANGE[1]
MODEL_KEY_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._\-]{0,79}$"

_scan: Dict[str, Any] = {"running": False, "done": 0, "total": 0, "startedAt": None, "error": None}
_scan_task: Optional[asyncio.Task] = None


# ---------------------------------------------------------------------------
# Reading the official answers
# ---------------------------------------------------------------------------

def ready_account() -> Optional[Dict[str, Any]]:
    return next(
        (record for record in get_state_store().list_jimeng_accounts() if novel_provider.account_ready(record)),
        None,
    )


def catalog_models(payload: Any) -> List[Dict[str, Any]]:
    """Every entry with a ``modelId`` in a ``model list`` answer."""
    if isinstance(payload, dict):
        if isinstance(payload.get("modelId"), str):
            return [payload]
        return [model for value in payload.values() for model in catalog_models(value)]
    if isinstance(payload, list):
        return [model for value in payload for model in catalog_models(value)]
    return []


def suggested_price(official: float) -> int:
    """Official quote plus the usual margin, rounded up to a multiple of five."""
    return max(math.ceil(round(official * SUGGESTED_MARGIN, 4) / 5) * 5, 1)


def suggested_image_price(official: float) -> int:
    return max(math.ceil(round(official * SUGGESTED_MARGIN, 4)), 1)


def quoted_credits(envelope: "novel_provider.NovelEnvelope") -> Optional[float]:
    value = envelope.items[0].get("estimatedCredits") if envelope.items else None
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0 else None


def _named(payload: Any, names: Iterable[str]) -> List[Any]:
    """Values stored under one of ``names``, also as ``{"name": x, ...}`` entries."""
    wanted = {name.lower() for name in names}
    found: List[Any] = []

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            label = next((value[key] for key in ("name", "key", "param", "id") if isinstance(value.get(key), str)), "")
            if label.lower() in wanted:
                found.append(value)
            for key, nested in value.items():
                if str(key).lower() in wanted:
                    found.append(nested)
                walk(nested)
        elif isinstance(value, list):
            for nested in value:
                walk(nested)

    walk(payload)
    return found


_OPTION_KEYS = ("values", "options", "enum", "choices", "supported", "allowed", "items")


def _texts(value: Any) -> List[str]:
    """Option values from ``["a"]``, ``[{"value": "a"}]`` or ``{"options": [...]}``."""
    if isinstance(value, str):
        return [part for part in re.split(r"[\s,，、/|]+", value) if part]
    if isinstance(value, list):
        texts: List[str] = []
        for item in value:
            if isinstance(item, dict):
                item = next((item[key] for key in ("value", "id", "key", "name", "label") if isinstance(item.get(key), str)), None)
            if isinstance(item, str):
                texts.append(item)
        return texts
    if isinstance(value, dict):
        for key in _OPTION_KEYS:
            if key in value:
                return _texts(value[key])
    return []


def _options(payload: Any, names: Iterable[str], allowed: Iterable[str]) -> Tuple[List[str], List[str]]:
    """(known options in site order, options the site has no name for)."""
    allowed = tuple(allowed)
    best: List[str] = []
    for value in _named(payload, names):
        texts = [text.strip().lower() for text in _texts(value)]
        if len(texts) > len(best):
            best = texts
    known = [item for item in allowed if item in best]
    ignored = {"auto", "adaptive", "smart", "智能", "自适应"}
    return known, sorted({text for text in best if text not in allowed and text not in ignored})


def _number(value: Any) -> Optional[int]:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    match = re.fullmatch(r"\s*(\d+)(?:\.\d+)?\s*(?:s|秒)?\s*", value) if isinstance(value, str) else None
    return int(match.group(1)) if match else None


_LOW_KEYS = ("min", "minimum", "minvalue", "min_value", "minduration", "minseconds", "from", "start")
_HIGH_KEYS = ("max", "maximum", "maxvalue", "max_value", "maxduration", "maxseconds", "to", "end")


def _range(value: Any) -> Optional[Tuple[int, int]]:
    if isinstance(value, dict):
        lowered = {str(key).lower(): nested for key, nested in value.items()}
        low = next((number for key in _LOW_KEYS if (number := _number(lowered.get(key))) is not None), None)
        high = next((number for key in _HIGH_KEYS if (number := _number(lowered.get(key))) is not None), None)
        if low is not None and high is not None:
            return (low, high)
        for key in ("range", *_OPTION_KEYS):
            if key in lowered and (nested := _range(lowered[key])):
                return nested
        return None
    if isinstance(value, list):
        numbers = [number for item in value if (number := _number(item.get("value") if isinstance(item, dict) else item)) is not None]
        return (min(numbers), max(numbers)) if len(numbers) >= 2 else None
    if isinstance(value, str) and (match := re.search(r"(\d+)\s*(?:-|–|~|至|到)\s*(\d+)", value)):
        return (int(match.group(1)), int(match.group(2)))
    return None


def _duration(payload: Any) -> Optional[Tuple[int, int]]:
    for value in _named(payload, ("duration", "durations", "durationRange", "duration_range", "durationSeconds", "seconds")):
        if (found := _range(value)) and 0 < found[0] <= found[1]:
            return found
    return None


def _limit(value: Any) -> Optional[int]:
    if isinstance(value, dict):
        lowered = {str(key).lower(): nested for key, nested in value.items()}
        return next((number for key in (*_HIGH_KEYS, "maxcount", "max_count", "count", "limit") if (number := _number(lowered.get(key))) is not None), None)
    return _number(value)


def _references(payload: Any) -> Optional[Dict[str, int]]:
    names = {
        "image": ("image", "images", "maxImages", "imageCount", "图片"),
        "video": ("video", "videos", "maxVideos", "videoCount", "视频"),
        "audio": ("audio", "audios", "maxAudios", "audioCount", "音频"),
        "total": ("total", "maxTotal", "all", "总数"),
    }
    for container in _named(payload, ("referenceLimits", "reference_limits", "references", "referenceLimit", "参考上限")):
        limits: Dict[str, int] = {}
        entries = container if isinstance(container, list) else None
        for kind, aliases in names.items():
            lowered = {alias.lower() for alias in aliases}
            if entries is not None:
                candidates = [
                    entry for entry in entries if isinstance(entry, dict)
                    and any(str(entry.get(key) or "").lower() in lowered for key in ("type", "kind", "name", "key"))
                ]
            elif isinstance(container, dict):
                candidates = [nested for key, nested in container.items() if str(key).lower() in lowered]
            else:
                candidates = []
            values = [number for candidate in candidates if (number := _limit(candidate)) is not None]
            if values:
                limits[kind] = max(values)
        if limits:
            counted = sum(limits.get(kind, 0) for kind in ("image", "video", "audio"))
            return {
                **{kind: limits.get(kind, 0) for kind in ("image", "video", "audio")},
                "total": limits.get("total") or counted,
            }
    return None


def _frame(payload: Any, names: Iterable[str]) -> Optional[bool]:
    """Whether first / last frames are mentioned as supported, refused or not at all."""
    answers = []
    for value in _named(payload, names):
        if isinstance(value, bool):
            answers.append(value)
        elif isinstance(value, dict):
            flag = next((value[key] for key in ("supported", "enabled", "support") if isinstance(value.get(key), bool)), None)
            limit = _limit(value)
            answers.append(flag if flag is not None else limit is None or limit > 0)
        elif (number := _number(value)) is not None:
            answers.append(number > 0)
    if answers:
        return any(answers)
    # Usages are often plain values: ["reference", "first_frame", "last_frame"].
    wanted = {name.lower() for name in names}

    def mentioned(value: Any) -> bool:
        if isinstance(value, str):
            return value.lower() in wanted
        if isinstance(value, dict):
            return any(mentioned(nested) for nested in value.values())
        return isinstance(value, list) and any(mentioned(nested) for nested in value)

    return True if mentioned(payload) else None


def parse_description(kind: str, payload: Any) -> Dict[str, Any]:
    """Site fields read from ``model describe``; ``missing`` names the unknown ones."""
    if kind == "image":
        allowed_resolutions, allowed_ratios = IMAGE_RESOLUTIONS, capabilities.IMAGE_RATIOS
    else:
        allowed_resolutions, allowed_ratios = VIDEO_RESOLUTIONS, capabilities.VIDEO_RATIOS
    resolutions, other_resolutions = _options(
        payload, ("resolution", "resolutions", "resolutionOptions", "supportedResolutions", "分辨率"), allowed_resolutions,
    )
    ratios, other_ratios = _options(
        payload, ("ratio", "ratios", "aspectRatio", "aspectRatios", "ratioOptions", "supportedRatios", "比例"), allowed_ratios,
    )
    references = _references(payload)
    result: Dict[str, Any] = {
        "resolutions": resolutions or None,
        "ratios": ratios or None,
        "references": references,
        "unsupported": other_resolutions + other_ratios,
    }
    notes = []
    if kind == "video":
        duration = _duration(payload)
        if duration and duration[1] > MAX_SECONDS:
            notes.append(f"官方最长 {duration[1]} 秒，站内一次最多 {MAX_SECONDS} 秒")
            duration = (min(duration[0], MAX_SECONDS), MAX_SECONDS)
        result["duration"] = list(duration) if duration else None
        result["firstFrame"] = _frame(payload, ("firstFrame", "first_frame", "first-frame", "首帧"))
        result["lastFrame"] = _frame(payload, ("lastFrame", "last_frame", "last-frame", "尾帧"))
        caps = MAX_REFERENCES
    else:
        caps = {"image": MAX_IMAGE_MODEL_REFERENCES, "video": 0, "audio": 0}
    if references:
        for name, cap in caps.items():
            if references[name] > cap:
                if cap:
                    notes.append(f"官方最多 {references[name]} 个参考{ {'image': '图片', 'video': '视频', 'audio': '音频'}[name] }，站内最多 {cap} 个")
                references[name] = cap
        references["total"] = min(references["total"], sum(references[name] for name in caps))
    result["notes"] = notes
    fields = {"resolutions": "分辨率", "ratios": "画幅", "references": "参考素材上限"}
    if kind == "video":
        fields.update(duration="时长", firstFrame="首帧", lastFrame="尾帧")
    result["missing"] = [label for name, label in fields.items() if result.get(name) is None]
    return result


# ---------------------------------------------------------------------------
# Site side
# ---------------------------------------------------------------------------

def site_model_for(key: str) -> Optional[str]:
    lowered = key.lower()
    tables = {**capabilities.NOVEL_VIDEO_MODEL_KEYS, **capabilities.NOVEL_IMAGE_MODEL_KEYS}
    return next((model for model, official in tables.items() if official.lower() == lowered), None)


def new_site_model(key: str) -> str:
    return f"novel_{key.lower()}"


def is_draft_model(key: str, name: str = "") -> bool:
    return bool(re.search(r"draft|sample", key, re.I)) or "样片" in name


def site_parameters(model: str) -> Dict[str, Any]:
    """What the site currently allows for one jimeng-novel model."""
    if model in capabilities.NOVEL_IMAGE_MODEL_KEYS:
        return {
            "resolutions": list(capabilities.TEXT2IMAGE_RESOLUTIONS[model]),
            "ratios": list(capabilities.task_ratios("text2image", model)),
            "references": {
                "image": capabilities.IMAGE_MODEL_REFERENCE_LIMITS.get(model, MAX_IMAGE_MODEL_REFERENCES),
                "video": 0, "audio": 0,
                "total": capabilities.IMAGE_MODEL_REFERENCE_LIMITS.get(model, MAX_IMAGE_MODEL_REFERENCES),
            },
        }
    limits = capabilities.multimodal_reference_limits(model) if model in capabilities.MULTIMODAL2VIDEO_MODELS else {}
    return {
        "resolutions": list(capabilities.TEXT2VIDEO_MODELS[model]["resolutions"]),
        "ratios": list(capabilities.task_ratios("text2video", model)),
        "duration": list(capabilities.TEXT2VIDEO_MODELS[model]["duration"]),
        "firstFrame": model in capabilities.IMAGE2VIDEO_MODELS,
        "lastFrame": model in capabilities.FRAMES2VIDEO_MODELS,
        "references": {name: int(limits.get(name) or 0) for name in ("image", "video", "audio", "total")},
        "ratioRequired": model in capabilities.RATIO_REQUIRED_MODELS,
        "draft": model in capabilities.NOVEL_DRAFT_FINAL_MODELS,
    }


_FIELD_LABELS = {
    "resolutions": "分辨率", "ratios": "画幅", "duration": "时长", "firstFrame": "首帧", "lastFrame": "尾帧", "references": "参考素材",
}


def _show(value: Any) -> str:
    if isinstance(value, bool):
        return "支持" if value else "不支持"
    if isinstance(value, dict):
        return " + ".join(f"{value[name]} {label}" for name, label in (("image", "图"), ("video", "视频"), ("audio", "音频")) if value.get(name)) or "不支持"
    return "-".join(map(str, value)) + " 秒" if value and isinstance(value[0], int) else " / ".join(value)


def differences(parsed: Dict[str, Any], site: Dict[str, Any]) -> List[str]:
    """Official parameters that disagree with the site; unknown ones are skipped."""
    lines = []
    for name, label in _FIELD_LABELS.items():
        official, current = parsed.get(name), site.get(name)
        if official is None or current is None:
            continue
        if name == "references":
            same = all(official[kind] == current[kind] for kind in ("image", "video", "audio"))
        elif name in {"resolutions", "ratios"}:
            same = set(official) == set(current)
        else:
            same = official == current
        if not same:
            lines.append(f"{label}：官方 {_show(official)}，站内 {_show(current)}")
    return lines


# ---------------------------------------------------------------------------
# Scan
# ---------------------------------------------------------------------------

async def latest_cli_version() -> Optional[str]:
    """Version the official installer currently ships; None when unreachable."""
    try:
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
            response = await client.get(INSTALLER_URL)
        match = re.search(r"/versions/(\d+(?:\.\d+)+)/", response.text) if response.status_code == 200 else None
        return match.group(1) if match else None
    except httpx.HTTPError:
        return None


async def installed_cli_version(context: Dict[str, Any]) -> Optional[str]:
    envelope = await novel_provider.run_novel(["--version"], json_output=False, **context)
    match = re.search(r"\d+(?:\.\d+)+", envelope.stdout)
    return match.group(0) if match else None


async def quote(context: Dict[str, Any], key: str, kind: str, resolution: str, *, draft: bool, seconds: int = QUOTE_SECONDS) -> Optional[float]:
    """Official credits per five seconds of video, or per image."""
    arguments = ["credit", "estimate", "--model", key]
    arguments += ["--param", "count=1"] if kind == "image" else ["--param", f"duration={seconds}"]
    if not draft:
        arguments += ["--param", f"resolution={novel_provider.novel_resolution(resolution, kind)}"]
    credits = quoted_credits(await novel_provider.run_novel(arguments, **context))
    if credits is None or kind == "image":
        return credits
    per_block = round(credits * QUOTE_SECONDS / seconds, 2)
    return int(per_block) if per_block == int(per_block) else per_block


async def _scan_model(context: Dict[str, Any], entry: Dict[str, Any], kind: str) -> Dict[str, Any]:
    key = entry["modelId"]
    name = str(entry.get("name") or key)[:80]
    model = site_model_for(key)
    described = await novel_provider.run_novel(["model", "describe", "--model-id", key], **context)
    failed = described.status != "success"
    parsed = parse_description(kind, {} if failed else described.data)
    site = site_parameters(model) if model else None
    draft = site.get("draft", False) if site else kind == "video" and is_draft_model(key, name)
    effective = {**(site or {}), **{field: value for field, value in parsed.items() if value is not None}}
    resolutions = list(effective.get("resolutions") or (["480p"] if draft else []))
    if draft:
        resolutions = resolutions[:1]
    seconds = QUOTE_SECONDS
    if kind == "video" and effective.get("duration"):
        low, high = effective["duration"]
        seconds = min(max(QUOTE_SECONDS, low), high)
    quotes = {
        resolution: await quote(context, key, kind, resolution, draft=draft, seconds=seconds) for resolution in resolutions
    }
    final_quote = None
    base_key = re.sub(r"[_\-.]?(?:draft|sample)$", "", key, flags=re.I)
    if draft and base_key != key:
        # The final video is billed like the normal model at 1080p.
        final_quote = await quote(context, base_key, kind, capabilities.VIDEO_FINALIZE_RESOLUTION, draft=False, seconds=seconds)
    suggest = suggested_image_price if kind == "image" else suggested_price
    return {
        "key": key, "name": name, "kind": kind, "siteModel": model, "draft": draft,
        "parsed": {**parsed, "resolutions": resolutions or None},
        "site": site,
        "differences": differences({**parsed, "resolutions": None if draft else parsed["resolutions"]}, site) if site else [],
        "quotes": quotes,
        "suggested": {resolution: suggest(value) for resolution, value in quotes.items() if value is not None},
        "finalQuote": final_quote,
        "suggestedFinal": suggest(final_quote) if final_quote is not None else None,
        "describeError": described.raw_detail()[:400] if failed else None,
        "raw": json.dumps(described.data, ensure_ascii=False, indent=1)[:RAW_LIMIT] if not failed else "",
    }


async def run_scan() -> Dict[str, Any]:
    account = await asyncio.to_thread(ready_account)
    if not novel_provider.novel_cli_available():
        raise RuntimeError("服务器未安装即梦短剧 CLI（jimeng-novel）")
    if not account:
        raise RuntimeError("没有已完成「短剧 CLI 授权」的即梦账号，请先在「即梦账号」页授权")
    home = Path(account["homeDir"]).expanduser().resolve()
    context = {"env": novel_provider.novel_account_env(home), "cwd": novel_provider.novel_work_directory(home)}
    entries: Dict[str, Tuple[str, Dict[str, Any]]] = {}
    for kind in ("video", "image"):
        catalog = await novel_provider.run_novel(["model", "list", "--type", kind], **context)
        if catalog.status != "success":
            raise RuntimeError(f"读取官方模型目录失败：{catalog.raw_detail()[:300]}")
        for entry in catalog_models(catalog.data):
            if str(entry.get("kind") or kind).lower() == kind and re.match(MODEL_KEY_PATTERN, entry["modelId"]):
                entries.setdefault(entry["modelId"], (kind, entry))
    if not entries:
        raise RuntimeError("官方模型目录为空，可能是账号权限或 CLI 版本问题")
    _scan["total"] = len(entries)
    gate = asyncio.Semaphore(SCAN_CONCURRENCY)

    async def scan_one(kind: str, entry: Dict[str, Any]) -> Dict[str, Any]:
        async with gate:
            try:
                return await _scan_model(context, entry, kind)
            except (novel_provider.NovelCommandTimeout, OSError) as exc:
                empty = parse_description(kind, {})
                model = site_model_for(entry["modelId"])
                return {
                    "key": entry["modelId"], "name": str(entry.get("name") or entry["modelId"])[:80], "kind": kind,
                    "siteModel": model, "draft": False, "parsed": empty, "site": site_parameters(model) if model else None,
                    "differences": [], "quotes": {}, "suggested": {}, "finalQuote": None, "suggestedFinal": None,
                    "describeError": str(exc)[:400], "raw": "",
                }
            finally:
                _scan["done"] += 1

    models = await asyncio.gather(*(scan_one(kind, entry) for kind, entry in entries.values()))
    installed, latest = await asyncio.gather(installed_cli_version(context), latest_cli_version())
    official = {key.lower() for key in entries}
    withdrawn = [
        model for model, key in {**capabilities.NOVEL_VIDEO_MODEL_KEYS, **capabilities.NOVEL_IMAGE_MODEL_KEYS}.items()
        if key.lower() not in official
    ]
    result = {
        "scannedAt": time.time(), "cliVersion": installed, "latestCliVersion": latest,
        "models": models, "withdrawn": withdrawn,
    }
    await asyncio.to_thread(get_state_store().set_metadata, SCAN_KEY, result)
    return result


async def _scan_in_background() -> None:
    try:
        await run_scan()
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        if not isinstance(exc, RuntimeError):
            logger.exception("Reading the official jimeng-novel catalog failed")
        _scan["error"] = str(exc)[:500] or "检测失败，请稍后重试"
    finally:
        _scan["running"] = False


def start_scan() -> Dict[str, Any]:
    """Start one scan (a second click joins the running one)."""
    global _scan_task
    if not _scan["running"]:
        _scan.update(running=True, done=0, total=0, startedAt=time.time(), error=None)
        _scan_task = asyncio.create_task(_scan_in_background(), name="novel-model-scan")
    return catalog_status()


def catalog_status() -> Dict[str, Any]:
    """Progress plus the last result, with the site state as it is now."""
    stored = get_state_store().get_metadata(SCAN_KEY) or {}
    models = []
    for entry in stored.get("models") or []:
        model = site_model_for(entry["key"])
        site = site_parameters(model) if model else None
        parsed = entry["parsed"]
        models.append({
            **entry, "siteModel": model, "site": site,
            "differences": differences({**parsed, "resolutions": None if entry["draft"] else parsed["resolutions"]}, site) if site else [],
        })
    return {
        "scan": dict(_scan),
        "scannedAt": stored.get("scannedAt"), "cliVersion": stored.get("cliVersion"),
        "latestCliVersion": stored.get("latestCliVersion"),
        "withdrawn": stored.get("withdrawn") or [], "models": models,
    }


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

class ModelReferences(BaseModel):
    model_config = ConfigDict(extra="forbid")

    image: int = Field(default=0, ge=0, le=MAX_REFERENCES["image"])
    video: int = Field(default=0, ge=0, le=MAX_REFERENCES["video"])
    audio: int = Field(default=0, ge=0, le=MAX_REFERENCES["audio"])
    total: int = Field(default=0, ge=0, le=sum(MAX_REFERENCES.values()))


class ModelRegistration(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str = Field(pattern=MODEL_KEY_PATTERN)
    label: str = Field(min_length=1, max_length=40)
    resolutions: List[str] = Field(min_length=1, max_length=8)
    ratios: List[str] = Field(min_length=1, max_length=8)
    ratioRequired: bool = False
    durationMin: int = Field(default=5, ge=1, le=MAX_SECONDS)
    durationMax: int = Field(default=5, ge=1, le=MAX_SECONDS)
    firstFrame: bool = False
    lastFrame: bool = False
    references: ModelReferences = Field(default_factory=ModelReferences)
    draft: bool = False
    # Site credits: per five seconds of video, or per image.
    prices: Dict[str, int]
    finalPrice: Optional[int] = Field(default=None, ge=1, le=1_000_000)


def _specification(record: Dict[str, Any]) -> capabilities.NovelModelSpec:
    return capabilities.NovelModelSpec(
        model=record["model"], key=record["key"], kind=record["kind"], label=record["label"],
        resolutions=tuple(record["resolutions"]), ratios=tuple(record["ratios"]),
        ratio_required=bool(record.get("ratioRequired")),
        duration=(int(record["durationMin"]), int(record["durationMax"])),
        first_frame=bool(record.get("firstFrame")), last_frame=bool(record.get("lastFrame")),
        references=record.get("references") or {}, draft=bool(record.get("draft")),
    )


def _apply(record: Dict[str, Any]) -> None:
    """Put one stored model into the capability, price and note tables."""
    model = record["model"]
    prices = {resolution: int(record["prices"][resolution]) for resolution in record["resolutions"]}
    # Prices first: a model must never be selectable before it has one.
    if record["kind"] == "image":
        billing.SITE_IMAGE_CREDIT_PRICES_PER_IMAGE[model] = prices
    else:
        billing.NOVEL_VIDEO_CREDIT_PRICES_PER_5_SECONDS[model] = prices
        if record.get("draft"):
            final_model = capabilities.NOVEL_DRAFT_FINAL_MODELS.get(model, f"{model}_final")
            billing.NOVEL_VIDEO_CREDIT_PRICES_PER_5_SECONDS[final_model] = {
                capabilities.VIDEO_FINALIZE_RESOLUTION: int(record["finalPrice"]),
            }
    if record["kind"] == "image":
        summary = f"{' / '.join(record['resolutions'])}，一次最多 4 张"
    else:
        summary = f"{' / '.join(record['resolutions'])}，{record['durationMin']}-{record['durationMax']} 秒"
    generation_providers.MODEL_NOTES[model] = f"即梦短剧 CLI 通道，{record['label']}，{summary}"
    capabilities.register_novel_model(_specification(record))


def _registry(connection=None) -> Dict[str, Any]:
    stored = get_state_store().get_metadata(NOVEL_REGISTRY_KEY, connection=connection) or {}
    return stored if isinstance(stored.get("models"), dict) else {"models": {}}


def load_registered_models() -> int:
    """Apply every stored model; a damaged record must not stop the server."""
    applied = 0
    for model, record in _registry()["models"].items():
        try:
            _apply(record)
            applied += 1
        except (KeyError, TypeError, ValueError):
            logger.exception("Ignoring the damaged registration of model %s", model)
    return applied


def _validated(payload: ModelRegistration, kind: str) -> Dict[str, Any]:
    allowed = (IMAGE_RESOLUTIONS, capabilities.IMAGE_RATIOS) if kind == "image" else (VIDEO_RESOLUTIONS, capabilities.VIDEO_RATIOS)
    record = payload.model_dump()
    record["label"] = " ".join(payload.label.split())
    for name, options, label in (("resolutions", allowed[0], "分辨率"), ("ratios", allowed[1], "画幅")):
        unknown = [value for value in record[name] if value not in options]
        if unknown:
            raise HTTPException(status_code=400, detail=f"站内不支持的{label}：{'、'.join(unknown)}")
        record[name] = [value for value in options if value in record[name]]
    if not record["label"]:
        raise HTTPException(status_code=400, detail="请填写显示名称")
    prices = {resolution: payload.prices.get(resolution) for resolution in record["resolutions"]}
    if any(not isinstance(value, int) or not 1 <= value <= 1_000_000 for value in prices.values()):
        raise HTTPException(status_code=400, detail="每个分辨率都需要 1 到 1,000,000 的整数价格")
    record["prices"] = prices
    references = record["references"]
    counted = references["image"] + references["video"] + references["audio"]
    references["total"] = min(references["total"] or counted, counted)
    if kind == "image":
        if references["image"] > MAX_IMAGE_MODEL_REFERENCES:
            raise HTTPException(status_code=400, detail=f"图片模型最多 {MAX_IMAGE_MODEL_REFERENCES} 张参考图")
        record.update(draft=False, firstFrame=False, lastFrame=False, finalPrice=None)
        references.update(video=0, audio=0, total=references["image"])
        return record
    if payload.durationMin > payload.durationMax:
        raise HTTPException(status_code=400, detail="最短时长不能大于最长时长")
    if payload.lastFrame and not payload.firstFrame:
        raise HTTPException(status_code=400, detail="支持尾帧的模型也必须支持首帧")
    if payload.draft:
        if len(record["resolutions"]) != 1:
            raise HTTPException(status_code=400, detail="样片模型只有一个固定分辨率")
        if payload.finalPrice is None:
            raise HTTPException(status_code=400, detail="样片模型需要填写转正片的价格")
    else:
        record["finalPrice"] = None
    return record


def register_model(payload: ModelRegistration, *, actor: str = "") -> Dict[str, Any]:
    """Add a detected model, or bring one the site already has up to date."""
    scanned = next(
        (entry for entry in (get_state_store().get_metadata(SCAN_KEY) or {}).get("models") or [] if entry["key"] == payload.key),
        None,
    )
    if scanned is None:
        raise HTTPException(status_code=409, detail="请先检测官方模型，再添加检测到的模型")
    kind = scanned["kind"]
    record = _validated(payload, kind)
    existing = site_model_for(payload.key)
    model = existing or new_site_model(payload.key)
    if existing is None and model in capabilities.MODEL_PROVIDERS:
        raise HTTPException(status_code=409, detail="站内已有同名模型，无法添加")
    if existing and record["draft"] != (existing in capabilities.NOVEL_DRAFT_FINAL_MODELS):
        raise HTTPException(status_code=400, detail="不能更改已有模型的样片设置")
    now = time.time()
    record.update(model=model, kind=kind, updatedAt=now, updatedBy=actor)
    store = get_state_store()
    # Read the prices while the tables still match them.
    pricing, source = load_generation_pricing_with_source()
    with store.transaction() as connection:
        registry = _registry(connection)
        record["addedAt"] = (registry["models"].get(model) or {}).get("addedAt") or now
        registry["models"][model] = record
        registry["updatedAt"] = now
        store.set_metadata(NOVEL_REGISTRY_KEY, registry, connection=connection)
    _apply(record)
    if source != "bootstrap":
        # Saved prices win over the defaults, so the new ones are saved as well.
        if kind == "image":
            pricing.imageModels[model] = dict(record["prices"])
        else:
            pricing.novelVideoModels[model] = dict(record["prices"])
            if record["draft"]:
                pricing.novelVideoModels[capabilities.NOVEL_DRAFT_FINAL_MODELS[model]] = {
                    capabilities.VIDEO_FINALIZE_RESOLUTION: record["finalPrice"],
                }
        pricing.updatedAt = now
        save_generation_pricing(pricing)
    logger.info("Model %s (%s) %s by %s", model, payload.key, "updated" if existing else "added", actor or "administrator")
    return {"model": model, "created": existing is None}
