"""Permissions derived only from the latest human chat message, never model arguments."""

import hashlib
import json
import re
import secrets
import unicodedata
from dataclasses import dataclass


_UUID = re.compile(r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}")


@dataclass(frozen=True)
class DirectorTurn:
    """A request instance and the normalized user input it may act on."""

    request_id: str
    message_digest: str
    brief_digest: str
    stable_message_id: bool = False
    conversation_id: str = ""
    conversation_created_at: float | None = None
    execution_mode: str = "confirm"
    conversation_updated_at: float | None = None
    target: tuple[str, float] | tuple[str, float, int] | None = None

    def check_target(self, resource_id: str, updated_at: float, *, retry_revision: int | None = None) -> None:
        """Match the human's selection before applying the model's suggested tool arguments."""
        target = (resource_id, updated_at) if retry_revision is None else (resource_id, updated_at, retry_revision)
        if self.target != target:
            raise DirectorConflict("目标不明确或版本已变化，未提交。请核对任务编号或在方案卡片上确认。")

    @classmethod
    def from_chat(cls, message_id: str, text: str, ordered_ids: list[str], *, transport_id: str = ""):
        # Current clients keep a UUID across reconnects. Older SDKs reuse a
        # placeholder such as "m-user" even for unrelated original messages.
        if _UUID.fullmatch(transport_id):
            if _UUID.fullmatch(message_id) and transport_id.lower() != message_id.lower():
                raise DirectorConflict("消息编号不一致，请重新发送。")
            message_id = transport_id
        stable = bool(_UUID.fullmatch(message_id))
        if stable:
            message_id = message_id.lower()
        brief = json.dumps([text.strip().replace("\r\n", "\n"), ordered_ids], ensure_ascii=False)
        return cls(
            secrets.token_hex(16),
            hashlib.sha256(message_id.encode()).hexdigest() if message_id else "",
            hashlib.sha256(brief.encode()).hexdigest(),
            stable_message_id=stable,
        )


class DirectorReplay(Exception):
    def __init__(self, receipt: dict):
        super().__init__("本轮创作请求已受理，未重复扣费。")
        self.receipt = receipt


class DirectorConflict(Exception):
    """The user's conversation or authorization changed before commit."""


# A quoted prompt or a pasted tool example isn't consent. Ambiguous creative
# requests can still produce a proposal, but require a click on its existing card.
_QUOTED = re.compile(r'「[^」]*」|『[^』]*』|“[^”]*”|‘[^’]*’|"[^"]*"|\x60[^\x60]*\x60|^\s*>.*$', re.M)
_QUERY = re.compile(
    r"[?？]|进度|进展|怎么|如何|为何|为什么|是否|什么时候|还要多久|好了[吗没]|分析一下|解释一下|"
    r"在哪|发给?我|取回|下载|收到了|做得|已完成|生成完|失败了|失败原因|"
    r"几个积分|多少点|几个点|贵不贵|支持哪些|了解一下|仅讨论|报价|询问|请问|原文如下|翻译|润色|检查错别字|"
    r"将来|放一放|缓缓(?:吧|再说)?(?:[，。！!,.；;\s]|$)|到此为止|暂缓|暂时不|这次不|不打算|没让你|以后再|先别急|"
    r"多少(?:钱|分|积分)|费用|报价|询价|估价|价格|多少钱|值不值|只(?:想|是)?(?:问|看|查|要了解)|"
    r"(?<!自动)跟进(?:一下)?(?:[，。！\s]|$)|(?:吗|么|了吗|了没)[。！\s]*$|"
    r"\b(?:status|progress|cost|price|quote|how|why|when|what|would|could|can)\b", re.I,
)
_WAIT_FOR_APPROVAL = re.compile(r"等我确认|等我同意|确认后再|等我回复")
_REQUEST_DRAFT_FIRST = re.compile(
    r"(?:^|[，。；：！,:;!\n])\s*(?:请|麻烦|请帮我|帮我)?先(?:给我(?!看|发|调出)|整理|起草|拟|写|设计|做|出)"
    r"[^，。；：！,:;!\n]{0,16}(?:草稿|分镜|文案|方案|脚本|提示词)"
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
    _COMMAND + r"(?:生成|开拍|拍|做|制作|创作|画(?:个|一|张|幅|出)|绘制|出图|出片|出一条|开始正式渲染|纯?文生图|纯?文生视频|图生图|图生视频|"
    r"(?:来|要|给我)(?:一|个|条|张|部|支).{0,20}(?:片|图|海报|视频|广告))" + _NOT_REPORT +
    r"|^(?:please\s+)?(?:create|make|generate|render|draw|film)\b", re.I,
)
_DRAFT = re.compile(r"(?:先|只|仅).{0,16}(?:草稿|分镜|文案|方案|脚本|提示词)|(?:生成|写|设计|拟|给).{0,8}(?:方案|脚本|提示词|文案)")
_POLITE_BRIEF = re.compile(r"(?:请问)?(?:能|能不能|可以)(?:帮我|给我)(?:拍|做|生成|制作|画)[^,，。？！?!]{1,50}吗[?？]?")
_EDIT = re.compile(r"改|调整|加入|加上|追加|添加|补充|增加|换成|替换|编辑|缩短|延长")
_AUTO_ON = re.compile(_COMMAND + r"(?:开启|启用|打开|恢复|重新启动|重新开始|继续|开始).{0,20}自动(?:跟进|重试|重提|重新提交)" + _NOT_REPORT)
# Full task IDs exceed the short free-text gap above. Only allow the
# longer form for a single, explicit command naming a concrete task.
_NAMED_AUTO_ON = re.compile(
    r"(?:请(?:帮我)?|帮我)?(?:开启|启用|打开|恢复)\s*(?:任务|方案|视频)\s*"
    r"(?:agent|act)-[A-Za-z0-9_-]+\s*的?自动(?:重试|跟进|重提|重新提交)[。！!]*"
)
_AUTO_OFF = re.compile(r"(?:停|关闭|取消|不要|别|禁止).{0,16}(?:重试|跟进|重提)")
_KEEP_RETRY_SETTING = re.compile(
    r"(?:不要|不用|无需|不必|不许|不能|不准|不想|别|禁止|不是要|没让你)"
    r"\s*(?:现在|再|直接|帮我|替我)?\s*(?:停|暂停|关闭|关掉|取消)"
)
_TAKE = re.compile(r"试拍|预览图|备选版本")
_REQUEST_TAKE = re.compile(_COMMAND + r"(?:试拍|(?:生成|做|拍).{0,12}(?:预览图|备选版本))" + _NOT_REPORT)
_REQUEST_RETRY = re.compile(_COMMAND + r"(?:重试|再试|重新提交|重提)(?!次数|上限|历史|记录)" + _NOT_REPORT)
_CONVERT = {kind: re.compile(_COMMAND + verb + _NOT_REPORT)
            for kind, verb in (("upscale", "超分"), ("finalize", "转正片"))}
_NUMBER = r"([0-9]{1,8}|[一二两三四五六七八九十]{1,3})"
_SHOT = re.compile(r"第\s*" + _NUMBER + r"\s*(?:个)?镜")
_SELECT_TAKE = re.compile(
    r"(?:请|麻烦|帮我|直接|确认|就|我决定|\s)*(?:采用|选用|选择)\s*"
    r"(?:(?:最新的?|这个)?方案\s*(?:act-[a-zA-Z0-9_-]+)?\s*)?"
    r"(?:第\s*(?P<shot>" + _NUMBER + r")\s*(?:个)?镜(?:头)?\s*的?\s*)?"
    r"(?:第\s*(?P<version>" + _NUMBER + r")\s*(?:个)?版(?:本)?|"
    r"(?:视频|版本)\s*(?P<ordinal>" + _NUMBER + r")|"
    r"(?:(?:视频|版本|任务|编号)\s*)?(?P<run>agent-[a-zA-Z0-9_-]+))"
    r"\s*(?:吧|作为最终版本|作为成片)?[。！!.]?"
)
_COST = re.compile(r"(?:预算|限额|上限|最多|不超过|不得超过|只花|只用|不高于|至多)[^，。；,;\d\n]{0,7}?"
                   + _NUMBER + r"\s*(?:个)?(?:积分|分(?!钟))")
_DURATION = re.compile(_NUMBER + r"\s*秒")
_CAPTION = re.compile(r"(?:字幕|台词|旁白)(?:上|里|中|内容|显示|写着?|为|是|说|打出|[:：\s])[^,，。；;!\n]*")
_OUTPUT_IMAGES = re.compile(r"(?:生成|制作|做|创作|出|画|绘制|要|来|给我)\s*(?:共|仅|只)?\s*" + _NUMBER + r"\s*张")
_ONLY_IMAGES = re.compile(r"(?:只|仅)(?:用|使用|保留|参考)|只允许.{0,5}图")
_REPLACE = re.compile(r"(?:替换|换掉|换成|更换|改用).{0,8}(?:图|照片|素材)|(?:图|素材|照片).{0,6}(?:换成|替换|换掉)")


def _number(token: str) -> int:
    if token.isdigit():
        return int(token)
    token = token.replace("两", "二")
    digits = "零一二三四五六七八九"
    if "十" in token:
        tens, _, units = token.partition("十")
        return (digits.find(tens) if tens else 1) * 10 + digits.find(units)
    return digits.find(token)


@dataclass(frozen=True)
class DirectorIntent:
    text: str
    question: bool
    stopped: bool
    create: bool
    edit: bool
    draft: bool

    @classmethod
    def from_message(cls, text: str, *, has_images: bool, answering: bool = False, quality_first: bool = False):
        text = _QUOTED.sub("", unicodedata.normalize("NFKC", text)).strip()
        if quality_first:
            # A preference for quality isn't an unreadable numeric cap. Remove
            # only a whole, unambiguous clause; every other limit still applies.
            text = re.sub(
                r"(^|[\n,。;!])\s*(?:请)?(?:不用省积分|无需节省积分|不用节省积分|不要省积分|"
                r"不以省积分为目标|不以节省积分为目标|不必省积分|不需要省积分|不需要节省积分)"
                r"\s*(?=[\n,。;!]|$)", r"\1", text,
            ).strip()
        inquiry = bool(_QUERY.search(text))
        waiting = bool(_WAIT_FOR_APPROVAL.search(text))
        question = inquiry or waiting
        stopped = bool(_STOP.search(text))
        edit = bool(_EDIT.search(text) and not question and not re.search(r"(?:别|不要|禁止|不用|不许|不能).{0,5}(?:改|调|加|换|编辑)", text))
        # Short replies to the director's image selection question carry the
        # server-resolved images, not an image ID supplied by the model.
        choice = has_images and (re.fullmatch(r"(?:请)?只用第[一二三四五六七八九1-9]张图[。！!]?", text)
                                 or (answering and re.fullmatch(r"(?:我选择)?(?:海报|视频|图片)[。！!]?", text)))
        # Waiting still blocks every paid call. Only an explicit request for a
        # new draft may create an unpaid card before the user's confirmation.
        draft = bool((not inquiry and (not waiting or _REQUEST_DRAFT_FIRST.search(text)) and _DRAFT.search(text)
                      and not re.search(r"(?:别|不要|不用|禁止).{0,5}(?:草稿|分镜|方案)", text))
                     or (not stopped and _POLITE_BRIEF.fullmatch(text)))
        create = bool(not (question or stopped or draft or _TAKE.search(text)
                           or "超分" in text or "转正片" in text) and (_CREATE.search(text) or choice))
        return cls(text, question, stopped, create, edit, draft)

    @property
    def budget(self):
        amounts = [_number(value) for value in _COST.findall(self.text)]
        # Recognizing one limit cannot waive a second, unreadable one.
        if re.search(r"预算|积分|花费上限|限额", _COST.sub("", self.text)):
            return 0
        return min(amounts) if amounts else None

    def within_budget(self, credits: int) -> bool:
        return self.budget is None or credits <= self.budget

    def permits_shot(self, number: int) -> bool:
        specified = {_number(value) for value in _SHOT.findall(self.text)}
        return not specified or specified == {number}

    def permits_take(self, kind: str) -> bool:
        frame = bool(re.search(r"预览图|静态构图|构图预览|静帧", self.text))
        return (not self.question and not self.stopped and bool(_REQUEST_TAKE.search(self.text))
                and kind == ("frame" if frame else "video"))

    def permits_image_change(self, original: list[str], proposed: list[str]) -> bool:
        if _REPLACE.search(self.text) and original and any(key in proposed for key in original):
            return False
        return True

    def permits_inputs(self, selected, used) -> bool:
        return not _ONLY_IMAGES.search(self.text) or set(used).issubset(selected)

    def permits_output(self, outputs: list[tuple[str, int, float]]) -> bool:
        """Check media, item count and duration against the human's request."""
        brief = _CAPTION.sub("", self.text)
        video = bool(re.search(r"视频|短片|影片|文生视频|图生视频", brief))
        image = bool(re.search(r"海报|文生图|图生图|出图|生成.{0,6}张.{0,6}(?:图|照片)", brief))
        if video != image and any(kind != ("image" if image else "video") for kind, _, _ in outputs):
            return False
        if len(outputs) > 1 and re.search(r"只(?:要|生成|做|拍).{0,5}(?:一|1)[支条个张部]|不要其他版本", self.text):
            return False
        if image:
            # "用两张图生成一张海报" has two inputs, one output.
            counts = {_number(value) for value in _OUTPUT_IMAGES.findall(brief)}
            if counts and counts != {sum(n for _, n, _ in outputs)}:
                return False
        durations = _DURATION.findall(brief)
        if video and len(durations) == 1 and not re.search(r"每(?:个)?镜|第.+镜", brief):
            return sum(seconds for _, _, seconds in outputs) == _number(durations[0])
        return True

    def permits_conversion(self, kind: str) -> bool:
        return not self.question and not self.stopped and bool(_CONVERT[kind].search(self.text))

    def permits_retry_switch(self, enabled: bool) -> bool:
        if self.question or _KEEP_RETRY_SETTING.search(self.text):
            return False
        if enabled:
            return not self.stopped and bool(_AUTO_ON.search(self.text) or _NAMED_AUTO_ON.fullmatch(self.text))
        return bool(_AUTO_OFF.search(self.text))

    @property
    def limits_retries(self) -> bool:
        return self.budget is not None or bool(re.search(
            _NUMBER + r"\s*(?:次|轮)|次数上限|限制次数|只试|仅试|不再重试|不重试", self.text,
        ))

    def permits_recurring_retry(self) -> bool:
        # The switches apply to a whole plan or workspace job. Neither can
        # enforce a cumulative budget, exact retry count or a specific shot.
        return not self.limits_retries and not _SHOT.search(self.text)

    def permits_retry(self) -> bool:
        return not self.question and not self.stopped and bool(_REQUEST_RETRY.search(self.text))

    def requested_selection(self) -> tuple[int | None, int | None, str | None] | None:
        if self.stopped or self.question or not (match := _SELECT_TAKE.fullmatch(self.text)):
            return None
        version = match["version"] or match["ordinal"]
        return (_number(match["shot"]) if match["shot"] else None,
                _number(version) if version else None, match["run"])

    def needs_task_target(self) -> bool:
        return (self.edit or self.permits_take("video") or self.permits_take("frame")
                or self.permits_retry() or self.permits_retry_switch(True) or self.requested_selection() is not None)
