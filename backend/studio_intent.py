"""Permissions derived only from the latest human chat message, never model arguments."""

import re
import unicodedata
from dataclasses import dataclass

# A quoted prompt or a pasted tool example isn't consent. Ambiguous creative
# requests can still produce a proposal, but require a click on its existing card.
_QUOTED = re.compile(r'「[^」]*」|“[^”]*”|"[^"]*"|\x60[^\x60]*\x60')
_QUERY = re.compile(
    r"[?？]|进度|进展|怎么|如何|为何|为什么|是否|什么时候|还要多久|好了[吗没]|分析一下|解释一下|"
    r"多少(?:钱|分|积分)|费用|报价|询价|估价|价格|多少钱|值不值|只(?:想|是)?(?:问|看|查|要了解)|"
    r"(?<!自动)跟进(?:一下)?(?:[，。！\s]|$)|(?:吗|么|了吗|了没)[。！\s]*$|"
    r"\b(?:status|progress|cost|price|quote|how|why|when|what|would|could|can)\b", re.I,
)
_STOP = re.compile(
    r"(?:停止|取消|关闭|暂停|终止|停掉|撤回|算了|拒绝|不行|不同意|不确认|等一下|先等等|稍等)|"
    r"(?:不要|不用|不必|无需|不许|禁止|不能|别|暂不|先不|不想|不再|不准|不是要|不需要)"
    r"(?!重复提交)[^，。；,;!?\n]{0,12}"
    r"(?:生成|创作|制作|做|下单|启动|开启|启用|恢复|拍|提交|出图|执行|扣|收费|付费|试拍|超分|转正片|重试|修改|替换|删除|任务|视频)|"
    r"\b(?:no|not|never|don['’]?t|cancel|stop|pause|wait)\b", re.I,
)
_CREATE = re.compile(
    r"生成|拍|做|制作|创作|画(?:个|一|张|幅|出)|绘制|出图|文生图|文生视频|图生图|图生视频|"
    r"(?:来|要|给我)(?:一|个|条|张|部|支).{0,20}(?:片|图|海报|视频|广告)|"
    r"\b(?:create|make|generate|render|draw|film)\b", re.I,
)
_DRAFT = re.compile(r"(?:先|只|仅).{0,16}(?:草稿|分镜|文案|方案|脚本|提示词)|(?:写|设计|拟|给).{0,8}(?:方案|脚本|提示词)")
_EDIT = re.compile(r"改|调整|加入|加上|追加|添加|补充|增加|换成|替换|编辑|缩短|延长")
_AUTO_ON = re.compile(r"(?:开启|启用|打开|恢复|重新启动|重新开始|继续|开始).{0,20}自动(?:跟进|重试|重提|重新提交)")
_AUTO_OFF = re.compile(r"(?:停|关闭|取消|不要|别|禁止).{0,16}(?:重试|跟进|重提)")
_TAKE = re.compile(r"试拍|预览图|备选版本")
_CONVERT = {"upscale": "超分", "finalize": "转正片"}


@dataclass(frozen=True)
class DirectorIntent:
    text: str
    question: bool
    stopped: bool
    create: bool
    edit: bool
    draft: bool

    @classmethod
    def from_message(cls, text: str, *, has_images: bool):
        text = _QUOTED.sub("", unicodedata.normalize("NFKC", text)).strip()
        question = bool(_QUERY.search(text))
        stopped = bool(_STOP.search(text))
        edit = bool(_EDIT.search(text) and not question and not re.search(r"(?:别|不要|禁止|不用|不许|不能).{0,5}(?:改|调|加|换|编辑)", text))
        # Short replies to the director's image selection question carry the
        # server-resolved images, not an image ID supplied by the model.
        choice = has_images and re.fullmatch(r"(?:请)?(?:只用第[一二三四五六七八九1-9]张图|(?:我选择)?(?:海报|视频|图片))[。！!]?", text)
        draft = bool(not question and _DRAFT.search(text) and not re.search(r"(?:别|不要|不用|禁止).{0,5}(?:草稿|分镜|方案)", text))
        create = bool(not (question or stopped or draft or _TAKE.search(text)
                           or "超分" in text or "转正片" in text) and (_CREATE.search(text) or choice))
        return cls(text, question, stopped, create, edit, draft)

    def permits_take(self) -> bool:
        return not self.question and not self.stopped and bool(_TAKE.search(self.text))

    def permits_conversion(self, kind: str) -> bool:
        return not self.question and not self.stopped and _CONVERT[kind] in self.text

    def permits_retry_switch(self, enabled: bool) -> bool:
        if self.question:
            return False
        if enabled:
            return not self.stopped and bool(_AUTO_ON.search(self.text))
        return bool(_AUTO_OFF.search(self.text))

    def permits_retry(self) -> bool:
        return not self.question and not self.stopped and bool(re.search(r"重试|再试|重新提交|重提", self.text))
