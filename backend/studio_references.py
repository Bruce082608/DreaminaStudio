"""Keep the director's image choices tied to the user's current brief."""

import re
from dataclasses import dataclass
from typing import Iterable, Sequence

from pydantic_ai.messages import ModelMessage, ModelRequest, ToolReturnPart, UserPromptPart


ATTACHMENT_MARKER = "〔参考素材〕"
VISUAL_ATTACHMENT_LINE = re.compile(
    rf"^\s*{re.escape(ATTACHMENT_MARKER)}(\S+) \| (image|video) \| (.*)$", re.MULTILINE,
)
_REUSE = re.compile(r"(?:沿用|继续用|用|按|根据|参考)(?:刚才|刚刚|上面|之前|上次|上条|前面|这些|这几|这张)的?.{0,8}(?:图|照片|素材)")
_NEGATIVE_REUSE = re.compile(r"(?:不要|不必|不用|无需|不|别)(?:再)?(?:使用|用|沿用|参考)?(?:刚才|刚刚|上面|之前|上次|上条|前面)的?.{0,8}(?:图|照片|素材)")
_NO_IMAGES = re.compile(
    r"(?:^|[，。！？,!?；;：:\n])\s*(?:这次|本次|这回|生成时)?\s*"
    r"(?:(?:不要|不必|无需|不|别)(?:再)?(?:用|使用|带|挂载|上传|传入|引用|添加|附加)(?:任何|这些|这张|我上传的|我的|所附)?(?:参考图|图片|附图|照片)"
    r"|(?:只|仅)(?:做|用)?(?:纯)?文生(?:图|视频)|(?:图片|附图|参考图)(?:只|仅)(?:供|用于)(?:分析|理解))"
    r"(?=$|[\s，。！？,!?；;])"
)
_ONLY_IMAGE = re.compile(
    r"(?:^|[，。！？,!?；;：:\n])\s*(?:这次|本次|请)?(?:只|仅)(?:用|使用|保留|参考)\s*"
    r"(?:第\s*([1-9一二三四五六七八九])\s*张|图(?:片)?\s*([1-9一二三四五六七八九]))"
    r"(?:图(?:片)?|照片)?(?=$|[，。！？,!?；;\n])"
)
_IMAGE_NUMBER = re.compile(r"(?:第\s*[1-9一二三四五六七八九]\s*张|图(?:片)?\s*[1-9一二三四五六七八九])")


@dataclass(frozen=True)
class ImageSelection:
    required: tuple[str, ...] = ()
    excluded: tuple[str, ...] = ()

    def check(self, used_ids: Iterable[str]) -> dict:
        used = {item.strip() for item in used_ids}
        missing = [item for item in self.required if item not in used]
        excluded = [item for item in self.excluded if item in used]
        if not missing and not excluded:
            return {}
        return {
            "error": (
                "参考图绑定与本次要求不符，未提交生成。请核对 missingImageIds 与 excludedImageIds，"
                "在相关分镜或补图的 image_ids 填入所需原图 id，选择支持这些图片的任务类型。"
                "只写提示词、文件名或 @名称 不会传图。若用途不明请先向用户确认。"
            ),
            "missingImageIds": missing,
            "excludedImageIds": excluded,
        }


def _previous_images(history: Sequence[ModelMessage], reuse: bool) -> tuple[tuple[str, ...], str]:
    """Follow clarification turns, without grabbing unrelated old uploads."""
    clarification = False
    for message in reversed(history):
        if not isinstance(message, ModelRequest):
            continue
        for part in reversed(message.parts):
            if (isinstance(part, ToolReturnPart) and part.tool_name == "ask_clarification"
                    and isinstance(part.content, dict) and part.content.get("question")):
                clarification = True
            if not isinstance(part, UserPromptPart) or not isinstance(part.content, str):
                continue
            if part.content.startswith("〔生成进度〕"):
                continue
            matches = VISUAL_ATTACHMENT_LINE.findall(part.content)
            ids = tuple(key for key, kind, _ in matches if kind == "image")
            if ids:
                brief = VISUAL_ATTACHMENT_LINE.sub("", part.content).strip()
                if reuse or clarification or not brief:
                    return ids, brief if clarification else ""
                return (), ""
            if not reuse and not clarification:
                return (), ""
            clarification = False
    return (), ""


def _named_assets(text: str, library: Iterable[tuple[str, str]]) -> tuple[str, ...]:
    """Only consider unique, explicitly named assets. Never guess from prose."""
    clauses = [part for part in re.split(r"[，。！？,!?；;\n]", text)
               if re.search(r"(?:使用|用|选|调用|参考|从)(?:我的|我)?(?:资产库|素材库)", part)
               and not re.search(r"不要|不必|不用|无需|别用|不使用|禁止|任选|或者|二选一", part)]
    if not clauses:
        return ()
    text = "\n".join(clauses)
    matches: dict[str, list[str]] = {}
    for name, key in library:
        if name and (f"「{name}」" in text or f"“{name}”" in text or
                     re.search(rf"@{re.escape(name)}(?=$|[\s，。！？,!?、；;])", text)):
            matches.setdefault(name, []).append(key)
    return tuple(keys[0] for keys in matches.values() if len(keys) == 1)


def select_images(
    text: str, attachments: Sequence[str], history: Sequence[ModelMessage],
    library: Iterable[tuple[str, str]] = (),
) -> ImageSelection:
    """Use only server-authored attachment lines, never IDs in the typed text."""
    images = tuple(key for key, kind, _ in VISUAL_ATTACHMENT_LINE.findall("\n".join(attachments)) if kind == "image")
    if not images and not attachments and _NEGATIVE_REUSE.search(text):
        previous, _ = _previous_images(history, True)
        return ImageSelection(excluded=previous)
    only = _ONLY_IMAGE.search(text)
    if not images and not attachments:
        images, brief = _previous_images(history, bool(only or _REUSE.search(text)))
        if brief and not only and not _NO_IMAGES.search(text):
            # A reply to a clarification ("选视频") does not reset an
            # explicit image choice from the brief that prompted it.
            text = brief + "\n" + text
            only = _ONLY_IMAGE.search(text)
    named = _named_assets(text, library)
    if _NO_IMAGES.search(text):
        return ImageSelection(excluded=tuple(dict.fromkeys((*images, *named))))
    if only and len(_IMAGE_NUMBER.findall(text)) == 1:
        number = only[1] or only[2]
        index = int(number) - 1 if number.isdigit() else "一二三四五六七八九".index(number)
        if index < len(images):
            return ImageSelection((images[index],), images[:index] + images[index + 1:])
    return ImageSelection(tuple(dict.fromkeys((*images, *named))))
