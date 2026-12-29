"""Permissions derived only from the latest human chat message, never model arguments."""

import hashlib
import json
import re
import secrets
import unicodedata
from dataclasses import dataclass


@dataclass(frozen=True)
class DirectorTurn:
    """A request instance and the normalized user input it may act on."""

    request_id: str
    message_digest: str
    brief_digest: str

    @classmethod
    def from_chat(cls, message_id: str, text: str, ordered_ids: list[str]):
        brief = json.dumps([text.strip().replace("\r\n", "\n"), ordered_ids], ensure_ascii=False)
        return cls(
            secrets.token_hex(16),
            hashlib.sha256(message_id.encode()).hexdigest() if message_id else "",
            hashlib.sha256(brief.encode()).hexdigest(),
        )


class DirectorReplay(Exception):
    def __init__(self, receipt: dict):
        super().__init__("本轮创作请求已受理，未重复扣费。")
        self.receipt = receipt

# A quoted prompt or a pasted tool example isn't consent. Ambiguous creative
# requests can still produce a proposal, but require a click on its existing card.
_QUOTED = re.compile(r'「[^」]*」|“[^”]*”|"[^"]*"|\x60[^\x60]*\x60')
_QUERY = re.compile(
    r"[?？]|进度|进展|怎么|如何|为何|为什么|是否|什么时候|还要多久|好了[吗没]|分析一下|解释一下|"
    r"在哪|发给?我|取回|下载|收到了|做得|已完成|生成完|失败了|失败原因|等我确认|等我同意|"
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
# Look for an instruction at a clause boundary. A mention of a verb in
# "the video you generated" or a past-tense report is not a new order.
_COMMAND = (
    r"(?:^|[\s，。；：！,:;!])(?:请|麻烦|帮我|给我|我想要?|我需要|直接|马上|现在|再|先|只|就|继续)*"
    r"(?:(?:使用|用|拿|按|根据|以|把|将|为|照着|给|替|给第|对|第一镜|第[一二三四五六七八九0-9]+镜)"
    r"[^，。；：！,:;!\n]{0,60})?"
)
_NOT_REPORT = r"(?![的过了得完]|失败|成功|需要|已经|结束|完成|出来的|花费|异常)"
_CREATE = re.compile(
    _COMMAND + r"(?:生成|拍|做|制作|创作|画(?:个|一|张|幅|出)|绘制|出图|纯?文生图|纯?文生视频|图生图|图生视频|"
    r"(?:来|要|给我)(?:一|个|条|张|部|支).{0,20}(?:片|图|海报|视频|广告))" + _NOT_REPORT +
    r"|^(?:please\s+)?(?:create|make|generate|render|draw|film)\b", re.I,
)
_DRAFT = re.compile(r"(?:先|只|仅).{0,16}(?:草稿|分镜|文案|方案|脚本|提示词)|(?:写|设计|拟|给).{0,8}(?:方案|脚本|提示词)")
_EDIT = re.compile(r"改|调整|加入|加上|追加|添加|补充|增加|换成|替换|编辑|缩短|延长")
_AUTO_ON = re.compile(_COMMAND + r"(?:开启|启用|打开|恢复|重新启动|重新开始|继续|开始).{0,20}自动(?:跟进|重试|重提|重新提交)" + _NOT_REPORT)
_AUTO_OFF = re.compile(r"(?:停|关闭|取消|不要|别|禁止).{0,16}(?:重试|跟进|重提)")
_TAKE = re.compile(r"试拍|预览图|备选版本")
_REQUEST_TAKE = re.compile(_COMMAND + r"(?:试拍|(?:生成|做|拍).{0,12}(?:预览图|备选版本))" + _NOT_REPORT)
_CONVERT = {kind: re.compile(_COMMAND + verb + _NOT_REPORT)
            for kind, verb in (("upscale", "超分"), ("finalize", "转正片"))}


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
        return not self.question and not self.stopped and bool(_REQUEST_TAKE.search(self.text))

    def permits_conversion(self, kind: str) -> bool:
        return not self.question and not self.stopped and bool(_CONVERT[kind].search(self.text))

    def permits_retry_switch(self, enabled: bool) -> bool:
        if self.question:
            return False
        if enabled:
            return not self.stopped and bool(_AUTO_ON.search(self.text))
        return bool(_AUTO_OFF.search(self.text))

    def permits_retry(self) -> bool:
        return not self.question and not self.stopped and bool(re.search(r"重试|再试|重新提交|重提", self.text))
