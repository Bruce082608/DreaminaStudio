"""User-facing reasons; the raw exception and CLI result remain in task storage."""
import json
import re
from pathlib import Path
from typing import Any

CATALOG = json.loads(Path(__file__).with_name('generation_error_catalog.json').read_text(encoding='utf-8'))
RULES = [(rule['id'], re.compile(rule['pattern'], re.IGNORECASE), rule['message']) for rule in CATALOG]
# Faults of the site's own provider accounts (balance, login, membership). Users
# only read that the service is under maintenance; administrators see the cause.
ACCOUNT_FAULT_KINDS = frozenset(rule['id'] for rule in CATALOG if rule.get('account'))
MAINTENANCE_MESSAGE = '服务器功能维护中，请稍等'
REASON_KEYS = ('fail_reason', 'failure_reason', 'error_message', 'reason', 'detail', 'message', 'error')
GENERIC = re.compile(r'^(?:ok|success|error|failed?|generation failed|生成失败|未知错误|即梦官方未提供失败原因)[。.!]?$', re.I)


def extract_reason(value: Any, depth: int = 0) -> str:
    if depth > 8:
        return ''
    if isinstance(value, dict):
        # Terminal reasons in nested data must win over outer "message=success".
        for key in ('fail_reason', 'failure_reason', 'error_message'):
            result = extract_reason(value.get(key), depth + 1)
            if result and not GENERIC.fullmatch(result):
                return result
        for key in ('data', 'result'):
            result = extract_reason(value.get(key), depth + 1)
            if result and not GENERIC.fullmatch(result):
                return result
        for key in REASON_KEYS:
            result = extract_reason(value.get(key), depth + 1)
            if result and not GENERIC.fullmatch(result):
                if key in ('message', 'error') and value.get('ret') not in (None, 0, '0'):
                    return f"api error: ret={value['ret']}, message={result}"
                return result
        for key, nested in value.items():
            if key not in REASON_KEYS and key not in ('data', 'result') and isinstance(nested, (dict, list)):
                result = extract_reason(nested, depth + 1)
                if result:
                    return result
        return ''
    if isinstance(value, list):
        return next((reason for item in value if (reason := extract_reason(item, depth + 1))), '')
    if not isinstance(value, str):
        return ''
    value = value.strip()
    try:
        decoded = json.loads(value)
    except (ValueError, TypeError):
        decoded = None
    if decoded is not None and decoded != value:
        return extract_reason(decoded, depth + 1)
    # Persisted exceptions may have a Chinese prefix before the result JSON.
    for position, character in enumerate(value):
        if character != '{':
            continue
        try:
            payload, _ = json.JSONDecoder().raw_decode(value[position:])
        except ValueError:
            continue
        reason = extract_reason(payload, depth + 1)
        if reason:
            return reason
    return value


def failure_kind(error: Any) -> str:
    reason = extract_reason(error)
    for kind, pattern, _ in RULES:
        if pattern.search(reason):
            return kind
    return "cli_parameter" if _CLI_INVALID_ARGUMENT.search(reason) else "unknown"


def hide_account_fault(error: str | None) -> str | None:
    """``error`` as a regular user may receive it, raw API payloads included."""
    if not error or failure_kind(error) not in ACCOUNT_FAULT_KINDS:
        return error
    refund = re.search(r'已(?:自动)?退回\s*[\d,]+\s*积分。?', error)
    return f"{MAINTENANCE_MESSAGE}。{refund[0] if refund else ''}"


def hide_run_faults(payload: dict) -> dict:
    """Copy of a run payload whose errors do not reveal account problems."""
    result = dict(payload)
    if result.get('error'):
        result['error'] = viewer_error(result['error'])
    if isinstance(result.get('scenes'), list):
        result['scenes'] = [
            {**scene, 'error': viewer_error(scene['error'])} if isinstance(scene, dict) and scene.get('error') else scene
            for scene in result['scenes']
        ]
    return result


# Preserve user intent. Identical retries cannot repair rejected request
# parameters, unsupported input or missing source metadata. A verdict on a
# generated output, on the other hand, does not rule out a later attempt.
INPUT_CHANGE_KINDS = frozenset({
    "ark_parameter", "minimax_parameter", "novel_parameter", "zexi_parameter", "cli_parameter", "duration_metadata",
    "video_edit_parameters", "novel_reference_video_total", "novel_reference_video_length",
    "ark_real_person", "input_text_block", "pre_moderation", "ark_input_moderation", "ark_input_copyright",
    "zexi_input_moderation",
    "minimax_moderation", "minimax_identity",
})
INPUT_CHANGE_NOTICE = "原样提交无法解决此问题，自动重试已暂停。请修改生成参数、提示词或参考素材后重新确认。"


def retry_blocking_failure(*errors: str | None) -> str | None:
    """Prefer unknown settlement over input errors, even with a generic summary."""
    rejected = None
    for error in errors:
        if not error:
            continue
        kind = failure_kind(error)
        if kind == "submission_uncertain":
            return error
        if not rejected and kind in INPUT_CHANGE_KINDS:
            rejected = error
    return rejected


def failure_allows_auto_retry(error: Any) -> bool:
    return retry_blocking_failure(error) is None


PARAMETERS = {'model_version': '模型', 'video_resolution': '视频分辨率', 'resolution_type': '图片分辨率', 'duration': '时长', 'ratio': '画幅比例', 'prompt': '提示词', 'generate_num': '生成数量', 'image': '参考图片', 'images': '参考图片', 'video': '参考视频', 'audio': '参考音频', 'width': '宽度', 'height': '高度', 'first': '首帧图片', 'last': '尾帧图片', 'submit_id': '任务编号'}


# Match a direct validation of a user-controlled field, not a later
# diagnostic such as "image download failed: invalid response".
_CLI_INVALID_ARGUMENT = re.compile(
    r"(?<!\w)(?:--)?(?:" + "|".join(key for key in PARAMETERS if key != "submit_id") +
    r")\b[\s=:]+(?:is\s+)?(?:required|invalid|unsupported|not supported|empty|must (?:be|not be|lie between))\b",
    re.I,
)


# The CLI returns the actual rejection in upstream.data.items[].error_message.
# fail_reason is our own classification, still used for retry and account policy.
_FEEDBACK = '即梦反馈：'
_MODERATION = re.compile(r'(?:输入内容|生成结果|内容)未通过即梦(?:内容)?审核[，, ]*(?:请调整提示词或参考素材)?[。.]?')
_REFUND = re.compile(r'已(?:自动)?退回\s*[\d,]+\s*积分。?')
_PRIVATE_SUFFIX = re.compile(r'[\s,，;；]*\b(?:log_?id|request_?id|invocation_?id)\s*[:=：].*', re.I)
_PRIVATE = re.compile(
    r'(?i)\b(?:log_?id|request_?id|invocation_?id|run_?id|thread_?id|project_?id|node_?id|'
    r'user_?id|token|authorization|bearer|api[_-]?key|cookie|traceback)\b|https?://|'
    r'(?:/[\w.-]+){2,}|[A-Za-z]:[\\/]|[{}<>]'
)


def _jimeng_feedback(error: Any, reason: str) -> str:
    """Read only the failed item's message. Do not expose the CLI envelope."""
    if re.search(r'方舟|MiniMax|ComfyUI|泽西', reason, re.I):
        return ''
    raw = error if isinstance(error, str) else json.dumps(error, ensure_ascii=False, default=str)
    # Older records include a text prefix and may end partway through JSON.
    # Decode the complete quoted field, including escaped quotes and newlines.
    messages = re.findall(r'"error_message"\s*:\s*("(?:[^"\\]|\\.)*")', raw)
    detail = ''
    if len(messages) == 1:
        try:
            detail = json.loads(messages[0])
        except ValueError:
            pass
    if not detail:
        # Also support the plain-text exception and old shortened shot cards.
        lines = raw.split('{', 1)[0].splitlines()
        detail = next((line.strip() for i, line in enumerate(lines) if i and _MODERATION.search(lines[i-1])), '')
    if not detail and (reason.startswith(_FEEDBACK) or re.search(r'版权审核|第三方享有权利|涉及游戏\s*IP', reason, re.I)):
        detail = reason.removeprefix(_FEEDBACK)
    detail = ' '.join(_REFUND.sub('', detail).split()).strip()
    detail = _PRIVATE_SUFFIX.sub('', detail).strip()
    if not detail or _MODERATION.fullmatch(detail) or GENERIC.fullmatch(detail):
        return ''
    if not re.search(r'[\u4e00-\u9fff]|copyright|intellectual property|reference image', detail, re.I) or _PRIVATE.search(detail):
        return ''
    if any(pattern.search(detail) for kind, pattern, _ in RULES if kind in ACCOUNT_FAULT_KINDS):
        return MAINTENANCE_MESSAGE + '。'
    return _FEEDBACK + detail[:1000]


def public_generation_error(error: Any) -> str:
    reason = extract_reason(error)
    rule = next(((kind, text) for kind, pattern, text in RULES if pattern.search(reason)), None)
    if rule and (rule[0] in ACCOUNT_FAULT_KINDS or rule[0] in {'submission_uncertain', 'video_edit_parameters'}):
        return rule[1]
    if feedback := _jimeng_feedback(error, reason):
        return feedback
    if _MODERATION.fullmatch(reason) or _MODERATION.fullmatch(reason.split('\n', 1)[0]):
        return '未通过即梦审核，平台未提供更具体的原因。'
    if 'node writeback could not be confirmed' in reason:
        return '即梦未能确认生成结果已写回画布，请先核对任务状态。'
    if rule:
        return rule[1]
    parameter = re.search(r'(?:--)?(' + '|'.join(PARAMETERS) + r')\b[\s=:]*(.*)', reason, re.I)
    if parameter:
        label, detail = PARAMETERS[parameter[1].lower()], parameter[2]
        if re.search(r'required|must (?:be provided|not be empty)|is empty', detail, re.I):
            return f'缺少{label}，请补充后重试。'
        if re.search(r'must be an? int(?:eger)?', detail, re.I):
            return f'{label}必须为整数，请调整后重试。'
        if re.search(r'not supported|unsupported|invalid|must be|must .*between', detail, re.I):
            limit = re.search(r'(?:between|range[: ]|must be)\s*(\d+(?:\.\d+)?\s*(?:-|and|to)\s*\d+(?:\.\d+)?)', detail, re.I)
            if limit:
                bounds = re.sub(r'and|to', '至', limit[1])
                return f'{label}超出允许范围（{bounds}），请调整后重试。'
            return f'{label}不符合所选模型要求，请调整后重试。'
    # Preserve precise Chinese messages and unknown upstream identifiers; never guess a cause.
    reason = re.sub(r'(?:视频|图像|图片)?生成失败[：:]|即梦 CLI (?:命令|生成)失败[：:]|即梦生成失败[：:]|generation failed[：:]?', '', reason, flags=re.I).strip()
    reason = re.sub(r'[,，;；]?\s*logid\s*[=:]\s*[A-Za-z0-9_-]+', '', reason, flags=re.I).strip()
    reason = re.sub(r'https?://\S+|(?:/[\w.-]+){2,}|[A-Za-z]:[\\/][^\s"<>]+', '（内部路径已省略）', reason)
    reason = reason.split('Traceback')[0].strip()
    if _PRIVATE.search(reason):
        return '即梦未提供具体失败原因，请联系管理员查询任务详情。'
    if not reason or GENERIC.fullmatch(reason) or reason in ('}', '{'):
        return '即梦未提供具体失败原因，请联系管理员查询任务详情。'
    api = re.search(r'(?:api error:\s*)?(?:ret|code)\s*[=:]\s*([\w-]+).*?(?:message|msg)\s*[=:]\s*([^\n]+)', reason, re.I)
    if api:
        return f'即梦返回错误 {api[1]}：{api[2][:180].strip()}'
    return reason[:300] if re.search(r'[\u4e00-\u9fff]', reason) else f'即梦返回的失败原因：{reason[:240]}'


def viewer_error(error: str | None) -> str | None:
    """Display only. Keep the original account, refund and retry records intact."""
    if not error:
        return None
    message = public_generation_error(error)
    refund = _REFUND.search(error)
    if refund and refund[0] not in message:
        message += ('' if message.endswith(('。', '！', '？')) else '。') + refund[0]
    return message
