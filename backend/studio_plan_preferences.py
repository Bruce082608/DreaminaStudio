"""Apply account presets and explicit timing requirements before pricing a plan."""

import re
import unicodedata
from typing import Any, Dict, List, Literal, Optional, Sequence

from pydantic import BaseModel, Field

try:
    from .dreamina_capabilities import TASK_TYPE_LABELS, task_media_kind, task_models, task_ratios
    from .studio_actions import MAX_PLAN_SHOTS, PlanShotInput, planned_video_duration
except ImportError:  # pragma: no cover - flat layout fallback
    from dreamina_capabilities import TASK_TYPE_LABELS, task_media_kind, task_models, task_ratios
    from studio_actions import MAX_PLAN_SHOTS, PlanShotInput, planned_video_duration


class PresetOverride(BaseModel):
    field: Literal["taskType", "model", "ratio", "resolution", "duration"]
    user_quote: str = Field(min_length=1, max_length=200, description="用户明确要求覆盖该项预设的原话")
    shot_number: Optional[int] = Field(default=None, ge=1, le=MAX_PLAN_SHOTS, description="仅更改某镜时填序号")


class TotalDuration(BaseModel):
    seconds: float = Field(gt=0, allow_inf_nan=False)
    user_quote: str = Field(min_length=1, max_length=200, description="用户明确要求精确整片时长的原话")


PRESET_FIELDS = (
    ("taskType", "task_type", "分镜生成方式"),
    ("model", "model", "模型"),
    ("ratio", "ratio", "画幅"),
    ("resolution", "resolution", "分辨率"),
    ("duration", "duration", "单镜头时长"),
)
_DIGITS = "零一二三四五六七八九"
_NUMBER = rf"[0-9]+(?:\.[0-9]+)?|[{_DIGITS}〇两十百]+"
_TIME = rf"(?P<number>{_NUMBER})\s*(?P<unit>秒(?:钟)?|分钟)"
_TIMES = re.compile(_TIME, re.IGNORECASE)
# Only recognize unambiguous, exact requests here. Other phrasing can be
# resolved by the director with a quote from the conversation.
_ASSIGN = r"\s*(?:设为|改成|改为|改到|调到|调整为|缩短到|延长到|改|为|是|要|做|:)?\s*"
_TOTAL = re.compile(rf"(?:总时长|总长|片长|全片(?:时长)?|整片(?:时长)?|整条视频(?:时长)?){_ASSIGN}{_TIME}")
_EACH = re.compile(rf"(?:每(?:个)?镜头|每镜|单(?:个)?镜头|单镜)(?:的?时长)?{_ASSIGN}{_TIME}")
_SHOT_COUNT = re.compile(rf"(?:拆成|分成|分为|共|要)\s*(?P<number>{_NUMBER})\s*个?镜头")
_SINGLE_SHOT = re.compile(rf"第\s*(?P<number>{_NUMBER})\s*个?镜")
_NUMBERED_DURATION = re.compile(rf"第\s*(?:{_NUMBER})\s*个?镜(?:头)?(?:的?时长)?{_ASSIGN}{_TIME}")
_FLEXIBLE = re.compile(r"(?:单镜头时长不限|按总时长分配|允许调整单镜头时长|不按时长预设|不用固定单镜头时长)")
_VAGUE_OR_LIMIT = re.compile(r"大约|大概|左右|上下|±|不超过|不少于|至少|至多|以内|约\s*[0-9]")
_NEGATED = re.compile(r"不要|不能|不许|禁止|别改|不想|不再|不是")


def _text(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).split()).strip()


def _number(value: str) -> float:
    if value.isascii():
        return float(value)
    total = digit = 0
    for char in value.replace("两", "二").replace("〇", "零"):
        if char in ("十", "百"):
            total += (digit or 1) * (10 if char == "十" else 100)
            digit = 0
        else:
            digit = _DIGITS.index(char)
    return total + digit


def _seconds(match: re.Match) -> float:
    return _number(match["number"]) * (60 if match["unit"] == "分钟" else 1)


def _exact_time(pattern: re.Pattern, text: str) -> Optional[float]:
    for clause in reversed(re.split(r"[，。！？,!?;；\n]", text)):
        if not _VAGUE_OR_LIMIT.search(clause) and not _NEGATED.search(clause):
            matches = list(pattern.finditer(clause))
            if matches:
                return _seconds(matches[-1])
    return None


def verified_quote(quote: str, user_messages: Sequence[str]) -> str:
    value = _text(quote)
    return value if value and any(value in _text(message) for message in user_messages) else ""


def override_clause(quote: str, user_messages: Sequence[str]) -> str:
    # Keep scope and negation even when the tool quotes just the value.
    value = _text(quote).strip("，。！？,!?;； ")
    if value:
        for message in user_messages:
            for clause in re.split(r"[，。！？,!?;；\n]", unicodedata.normalize("NFKC", message)):
                if value in _text(clause):
                    return _text(clause)
    return ""


def _same_duration(actual: float, expected: float) -> bool:
    return abs(actual - expected) < 1e-6


def _matches_shot(quote: str, shot_number: int) -> bool:
    scope = _SINGLE_SHOT.search(quote)
    return scope is None or _number(scope["number"]) == shot_number


def quote_allows_duration(quote: str, actual: float, shot_number: int) -> bool:
    if not _matches_shot(quote, shot_number) or _NEGATED.search(quote):
        return False
    if _FLEXIBLE.search(quote):
        return True
    if _VAGUE_OR_LIMIT.search(quote) or _TOTAL.search(quote) and not _EACH.search(quote):
        return False
    seconds = _exact_time(_NUMBERED_DURATION, quote)
    if seconds is None:
        seconds = _exact_time(_EACH, quote)
    return seconds is not None and _same_duration(seconds, actual)


def _quote_allows_setting(field: str, quote: str, value: str, shot_number: int) -> bool:
    if not value or not quote or not _matches_shot(quote, shot_number) or _NEGATED.search(quote):
        return False
    if field == "ratio":
        ratios = re.findall(r"[0-9]+\s*:\s*[0-9]+", quote)
        if ratios:
            return value in [re.sub(r"\s+", "", ratio) for ratio in ratios]
        orientation = {"16:9": r"横屏|横版", "9:16": r"竖屏|竖版", "1:1": r"方形|方图"}
        return value in orientation and bool(re.search(orientation[value], quote))
    if field == "resolution":
        resolutions = re.findall(r"[0-9]+\s*[pk]", quote.lower())
        return value in [re.sub(r"\s+", "", resolution) for resolution in resolutions]
    if field == "taskType":
        return value in quote or bool(TASK_TYPE_LABELS.get(value) and TASK_TYPE_LABELS[value] in quote)
    # Ignore spacing in display names, but distinguish e.g. Seedance 2.0 and 2.0 Fast.
    model = re.sub(r"[\s_-]", "", value.casefold())
    requested = re.sub(r"[\s_-]", "", quote.casefold().replace("方舟", "ark"))
    return bool(re.search(r"(?<![a-z0-9])" + re.escape(model) + r"(?![a-z0-9.])", requested))


def _quoted_total(quote: str) -> Optional[float]:
    if _VAGUE_OR_LIMIT.search(quote):
        return None
    explicit_total = _exact_time(_TOTAL, quote)
    if explicit_total is not None:
        return explicit_total
    times = list(_TIMES.finditer(quote))
    if len(times) == 1 and not (_EACH.search(quote) or _SINGLE_SHOT.search(quote)):
        return _seconds(times[0])
    return None


def apply_presets(
    shots: List[PlanShotInput],
    defaults: Dict[str, Any],
    user_messages: Sequence[str],
    overrides: Sequence[PresetOverride],
    total_duration: Optional[TotalDuration],
    *,
    use_first_last_frames: bool = False,
) -> tuple[List[PlanShotInput], Dict[str, Any]]:
    """Fill omitted values and reject conflicting drafts before creating a card."""
    if use_first_last_frames:
        defaults = {**defaults, "taskType": "frames2video"}
        if defaults.get("model") not in task_models("frames2video"):
            defaults.pop("model", None)
    latest = _text(user_messages[0]) if user_messages else ""
    target_total = _exact_time(_TOTAL, latest)
    if total_duration is not None and target_total is None:
        quote = verified_quote(total_duration.user_quote, user_messages)
        quoted_total = _quoted_total(quote)
        if quoted_total is None or not _same_duration(quoted_total, total_duration.seconds):
            return shots, {"error": "整片时长必须来自用户原话，请核对原文和秒数。"}
        target_total = total_duration.seconds

    each = _exact_time(_EACH, latest)
    count_match = _SHOT_COUNT.search(latest)
    target_count = _number(count_match["number"]) if count_match else None
    evidence = {(item.field, item.shot_number): override_clause(item.user_quote, user_messages) for item in overrides}
    prepared = []
    shot_errors = []
    actual_total = 0.0
    video_count = 0
    for number, shot in enumerate(shots, 1):
        if shot.task_type not in TASK_TYPE_LABELS or task_media_kind(shot.task_type) != "video":
            prepared.append(shot)
            continue
        video_count += 1
        changes = {}
        conflicts = []
        for field, attribute, label in PRESET_FIELDS:
            preferred = each if field == "duration" and each is not None else defaults.get(field)
            if preferred is None or preferred == "":
                continue
            quote = evidence.get((field, number)) or evidence.get((field, None)) or ""
            value = getattr(shot, attribute)
            if isinstance(value, str):
                value = value.strip()
            if field == "taskType" and use_first_last_frames and value != preferred:
                conflicts.append("当前对话已选择首尾帧，请使用 frames2video 并为这个分镜依次安排首帧与尾帧")
                continue
            if field == "duration":
                if shot.task_type == "multiframe2video":
                    value = planned_video_duration(shot.task_type, 0, shot.transition_durations, len(shot.image_ids))
                if value is not None and each is None and quote_allows_duration(quote, value, number):
                    continue
            elif _quote_allows_setting(field, quote, value, number):
                continue
            # frames2video takes its aspect ratio from the images. Keep it
            # on the storyboard so the preparation stage can size those images.
            if field == "ratio" and shot.task_type != "frames2video" and not task_ratios(shot.task_type):
                conflicts.append(f"{label}预设为 {preferred}，当前方式由参考图决定画幅，请选择支持指定画幅的方式或向用户确认")
            elif value is None or value == "":
                if field == "duration" and preferred != int(preferred):
                    conflicts.append(f"当前生成方式的时长须为整数秒，不能设为 {preferred:g} 秒")
                else:
                    changes[attribute] = int(preferred) if field == "duration" else preferred
            elif not (_same_duration(value, preferred) if field == "duration" else value == preferred):
                unit = " 秒" if field == "duration" else ""
                conflicts.append(f"{label}应为 {preferred}{unit}，当前为 {value}{unit}")
        if conflicts:
            shot_errors.append({"shot": number, "error": "；".join(conflicts)})
        shot = shot.model_copy(update=changes)
        actual_total += planned_video_duration(
            shot.task_type, shot.duration or 5, shot.transition_durations, len(shot.image_ids),
        )
        prepared.append(shot)

    if shot_errors:
        return shots, {
            "error": "方案未遵循创作预设或本次要求，请按分镜修改后再提交。确有冲突时先询问用户。",
            "shotErrors": shot_errors,
        }
    if target_count is not None and video_count != target_count:
        return shots, {"error": f"用户要求 {target_count:g} 个镜头，当前有 {video_count} 个，请重新拆分。"}
    if target_total is not None and not _same_duration(actual_total, target_total):
        return shots, {"error": f"用户要求整片 {target_total:g} 秒，当前为 {actual_total:g} 秒，请重新分配时长。"}
    return prepared, {}
