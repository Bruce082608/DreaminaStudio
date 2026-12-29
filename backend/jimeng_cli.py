import asyncio
import inspect
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
from urllib.parse import quote
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Iterable, Optional

try:
    from .cli_json import generation_objects, generation_receipt
    from .media_probe import is_mp4
    from .performance import run_blocking
    from .dreamina_capabilities import (
        CapabilityError,
        GenerationRequest,
        validate_generation_request_params,
        task_media_kind,
    )
except ImportError:  # pragma: no cover - flat layout fallback
    from cli_json import generation_objects, generation_receipt
    from media_probe import is_mp4
    from performance import run_blocking
    from dreamina_capabilities import (
        CapabilityError,
        GenerationRequest,
        validate_generation_request_params,
        task_media_kind,
    )


logger = logging.getLogger(__name__)


class JimengCliError(RuntimeError):
    def __init__(self, message: str, *, detail: Optional[str] = None, result: Any = None) -> None:
        super().__init__(message)
        self.detail = detail
        self.result = result


def is_compliance_confirmation_required(message: str) -> bool:
    normalized = message.lower()
    return (
        "aigccomplianceconfirmationrequired" in normalized
        or "aigc compliance confirmation required" in normalized
    )


def compliance_confirmation_detail(message: str) -> str:
    detail = (
        "即梦生成账号尚未完成 AIGC 合规确认（错误码 4010）。请管理员使用"
        "本次任务实际调用的即梦账号，在对应模型的生成页面按提示完成首次生成及"
        "一次性合规授权，再重新提交任务"
    )
    log_id = re.search(r"\blogid\s*[=:]\s*([A-Za-z0-9_-]+)", message, re.IGNORECASE)
    if log_id:
        detail += f"（logid={log_id.group(1)}）"
    return detail


class JimengCliComplianceConfirmationRequired(JimengCliError):
    """The generation account needs an explicit first-use confirmation."""

    def __init__(self, detail: str) -> None:
        super().__init__(compliance_confirmation_detail(detail))
        self.detail = detail


class JimengCliConcurrencyLimited(JimengCliError):
    retry_without_attempt_limit = True
    requeue_immediately = True
    # A full upstream quota is normal back-pressure, not an account fault: it
    # cools the account down but never trips the circuit breaker, and the task
    # keeps its place at the head of the studio queue.
    counts_as_account_failure = False
    preserve_queue_position = True
    # On the parallel lane the scheduler lowers this account's limit to what
    # it had already accepted.
    shrinks_account_capacity = True

    def __init__(self, detail: str, retry_delay_seconds: float = 15.0) -> None:
        super().__init__("即梦官方当前并发已满，任务已进入站内排队")
        self.detail = detail.strip()
        self.retry_delay_seconds = max(float(retry_delay_seconds), 0.1)


class JimengAccountLeaseBusy(JimengCliError):
    """Another (possibly dead) executor still holds this scene's lease.

    Nothing about the task is wrong: wait for the lease to be released or to
    expire, keep every upstream reference, and do not cool the account down.
    """

    retry_without_attempt_limit = True
    counts_as_account_failure = False
    cooldown_account = False

    def __init__(self, detail: str = "", retry_delay_seconds: float = 30.0) -> None:
        super().__init__("该任务仍由另一个执行进程持有，稍后自动继续")
        self.detail = detail.strip()
        self.retry_delay_seconds = max(float(retry_delay_seconds), 0.1)


class JimengAccountUnavailable(JimengCliError):
    """The account turned out unusable before submission; try another one."""

    retry_without_attempt_limit = True
    requeue_immediately = True
    counts_as_account_failure = False
    preserve_queue_position = True

    def __init__(self, detail: str = "") -> None:
        super().__init__("生成账号暂时不可用，任务已回到站内排队并改用其他账号")
        self.detail = detail.strip()


class JimengCliSpawnError(JimengCliError):
    """The CLI process could not be started (EAGAIN, ENOMEM, missing binary).

    The command never ran, so nothing was submitted upstream and the step is
    safe to retry.
    """


class JimengCliGenerationFailed(JimengCliError):
    def __init__(
        self,
        *,
        submit_id: Optional[str],
        reason: str,
        result: Any,
    ) -> None:
        normalized_reason = reason.strip() or "即梦官方未提供失败原因"
        normalized_lower = normalized_reason.lower()
        resource_store_failure = any(
            marker in normalized_lower
            for marker in (
                "saveresourceref",
                "resource store",
                "ret=10017",
            )
        )
        compliance_required = is_compliance_confirmation_required(normalized_reason)
        if compliance_required:
            message = compliance_confirmation_detail(normalized_reason)
        elif "post-tns check did not pass" in normalized_lower:
            # A content verdict says nothing about the health of the account.
            # Do not stall unrelated creators behind a 30-second circuit break.
            self.counts_as_account_failure = False
            message = "即梦内容安全后检未通过"
        elif "upload phase, no file upload" in normalized_lower:
            message = "即梦参考图上传服务暂时异常"
        elif resource_store_failure:
            message = "即梦参考图资源保存服务暂时异常"
        else:
            message = f"即梦生成失败：{normalized_reason}"
        super().__init__(message)
        self.submit_id = submit_id
        self.reason = normalized_reason
        self.result = result
        self.retry_with_new_submission = not compliance_required and any(
            marker in normalized_lower
            for marker in (
                "post-tns check did not pass",
                "upload phase, no file upload",
            )
        )
        # Dreamina can briefly report saveResourceRef as failed and later
        # expose the same submit id as querying again. Verify the existing
        # submission once before creating a replacement to avoid duplicates.
        self.retry_with_same_submission = resource_store_failure and not compliance_required
        if "upload phase, no file upload" in normalized_lower:
            self.retry_delay_seconds = 15.0
        elif resource_store_failure:
            self.retry_delay_seconds = 30.0


class JimengCliTaskPending(JimengCliError):
    def __init__(
        self,
        submit_id: str,
        status: Optional[str] = None,
        queue_info: Optional["JimengCliQueueInfo"] = None,
        detail: Optional[str] = None,
    ) -> None:
        message = "即梦任务仍在处理中；将继续查询同一任务"
        if detail:
            message = f"即梦官方状态查询暂时异常，将继续查询原任务：{detail}"
        super().__init__(message)
        self.submit_id = submit_id
        self.status = status or "querying"
        self.queue_info = queue_info
        self.detail = detail
        self.retry_without_attempt_limit = True


class JimengCliSubmissionUncertain(JimengCliError):
    pass


def _submission_response_lost(message: str) -> bool:
    # Only for commands that can create a paid task. A query can be repeated.
    text = message.lower()
    return any(marker in text for marker in (
        "超时", "timeout", "timed out", "connection", "econnreset", "unexpected eof",
        "未返回可解析的 json", "未返回 json object", "bad gateway", "service unavailable",
    )) or bool(re.search(r"\b50[234]\b", text))


class JimengCliOfficialLoginRequired(JimengCliError):
    """The official dreamina CLI has no usable OAuth login for this account."""


# Task types the legacy npm jimeng-cli can still execute. Every other official
# task type is only implemented by the official ``dreamina`` binary.
LEGACY_COMPATIBLE_TASK_TYPES = {"text2video", "multimodal2video"}

# Exact stderr line printed by the official CLI when the local OAuth state is
# missing or expired (verified against dreamina CLI v1.4.17 behaviour).
OFFICIAL_LOGIN_REQUIRED_MARKER = "未检测到有效登录态"
OFFICIAL_LOGIN_REQUIRED_GUIDANCE = (
    "官方 dreamina CLI 登录已失效或未完成，请管理员在后台"
    "【即梦账号】页对该账号重新完成官方 CLI 授权后重试"
)


LEGACY_CLI_MODEL_IDS = {
    "seedance2.5": "jimeng-video-seedance-2.5",
    "seedance2.0": "jimeng-video-seedance-2.0",
    "seedance2.0_vip": "jimeng-video-seedance-2.0-vip",
    "seedance2.0fast": "jimeng-video-seedance-2.0-fast",
    "seedance2.0fast_vip": "jimeng-video-seedance-2.0-fast-vip",
    "seedance2.0mini": "jimeng-video-seedance-2.0-mini",
}
REFERENCE_CAPABLE_MODELS = {
    "seedance2.5",
    "seedance2.0",
    "seedance2.0_vip",
    "seedance2.0fast",
    "seedance2.0fast_vip",
    "seedance2.0mini",
}


VIDEO_MEDIA_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm"}
IMAGE_MEDIA_EXTENSIONS = {".png", ".jpg", ".jpeg", ".jfif", ".webp", ".gif"}


def media_extensions(media_kind: str) -> set[str]:
    return IMAGE_MEDIA_EXTENSIONS if media_kind == "image" else VIDEO_MEDIA_EXTENSIONS


@dataclass
class JimengCliResult:
    video_url: str
    files: list[str]
    submit_id: Optional[str] = None
    media_type: str = "video"
    media_urls: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class JimengCliQueueInfo:
    tasks_ahead: Optional[int] = None
    position: Optional[int] = None
    total: Optional[int] = None
    estimated_wait_seconds: Optional[int] = None


@dataclass(frozen=True)
class JimengCliTaskUpdate:
    submit_id: str
    status: str
    queue_info: Optional[JimengCliQueueInfo] = None


def resolve_dreamina_command() -> Optional[list[str]]:
    configured_command = os.getenv("DREAMINA_CLI")
    if configured_command:
        configured_path = Path(configured_command).expanduser()
        if configured_path.is_file():
            return [str(configured_path.resolve())]
        return [configured_command]

    wrapper = shutil.which("dreamina")
    if wrapper:
        return [wrapper]

    fallback_path = Path.home() / ".local" / "bin" / "dreamina"
    if fallback_path.is_file():
        return [str(fallback_path)]

    return None


def resolve_legacy_cli_command() -> Optional[list[str]]:
    node_path = shutil.which("node")
    if not node_path:
        return None

    configured_entry = os.getenv("JIMENG_CLI_ENTRY")
    project_root = Path(__file__).resolve().parent.parent
    candidates = [
        Path(configured_entry) if configured_entry else None,
        project_root / "node_modules" / "jimeng-cli" / "dist" / "cli" / "index.js",
    ]

    wrapper = shutil.which("jimeng.cmd") or shutil.which("jimeng")
    if wrapper:
        wrapper_path = Path(wrapper).resolve()
        if wrapper_path.is_file():
            return [str(wrapper_path)]
        candidates.append(wrapper_path.parent / "node_modules" / "jimeng-cli" / "dist" / "cli" / "index.js")

    for candidate in candidates:
        if candidate and candidate.is_file():
            return [node_path, str(candidate)]
    return None


def home_directory_from_env(env_overrides: Optional[dict[str, str]] = None) -> Path:
    """HOME the CLI subprocess will observe for the given env overrides."""
    configured = (env_overrides or {}).get("HOME") or os.getenv("HOME")
    return Path(configured).expanduser() if configured else Path.home()


def official_credentials_file_for_home(home_dir: Optional[Path] = None) -> Path:
    """Official OAuth token file for one CLI HOME.

    The official ``dreamina`` binary ignores ``XDG_DATA_HOME`` and always
    persists its login state to ``$HOME/.local/share/dreamina`` (verified
    empirically against the released binary).
    """
    base = Path(home_dir).expanduser() if home_dir else home_directory_from_env()
    return base / ".local" / "share" / "dreamina" / "byted_cli_user_token.json"


def official_credentials_file() -> Path:
    return official_credentials_file_for_home(None)


def _find_non_empty_text(value: Any, key: str) -> Optional[str]:
    if isinstance(value, dict):
        candidate = value.get(key)
        if isinstance(candidate, str) and candidate.strip():
            return candidate.strip()
        for nested in value.values():
            found = _find_non_empty_text(nested, key)
            if found:
                return found
    elif isinstance(value, list):
        for nested in value:
            found = _find_non_empty_text(nested, key)
            if found:
                return found
    return None


def official_login_state(home_dir: Optional[Path] = None) -> str:
    """Official OAuth login state for one CLI HOME.

    ``dreamina login --headless`` writes the device-flow material to the token
    file before authorization completes, so file presence alone never proves a
    valid login. Only a persisted ``access_token`` counts as logged in;
    device-flow material without a token means an authorization is pending.
    Returns one of ``logged_in`` / ``authorizing`` / ``not_logged_in``.
    """
    credentials = official_credentials_file_for_home(home_dir)
    try:
        raw = credentials.read_text(encoding="utf-8-sig")
    except OSError:
        return "not_logged_in"
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return "not_logged_in"
    if _find_non_empty_text(data, "access_token"):
        return "logged_in"
    if _find_non_empty_text(data, "device_code"):
        return "authorizing"
    return "not_logged_in"


def legacy_token_pool_file(env_overrides: Optional[dict[str, str]] = None) -> Path:
    configured = (env_overrides or {}).get("TOKEN_POOL_FILE") or os.getenv("TOKEN_POOL_FILE")
    if configured:
        return Path(configured).expanduser()
    return home_directory_from_env(env_overrides) / ".jimeng" / "token-pool.json"


def legacy_token_count(env_overrides: Optional[dict[str, str]] = None) -> int:
    token_pool = legacy_token_pool_file(env_overrides)
    if not token_pool.is_file():
        return 0
    try:
        data = json.loads(token_pool.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return 0
    tokens = data.get("tokens", []) if isinstance(data, dict) else data
    return len(tokens) if isinstance(tokens, list) else 0


def legacy_credentials_ready(env_overrides: Optional[dict[str, str]] = None) -> bool:
    return legacy_token_count(env_overrides) > 0


def cli_public_status() -> dict[str, Any]:
    official_command = resolve_dreamina_command()
    legacy_command = resolve_legacy_cli_command()
    command = official_command or legacy_command
    official_state = official_login_state()
    token_count = legacy_token_count()

    return {
        "available": bool(command),
        "command": " ".join(command) if command else None,
        "officialCliAvailable": bool(official_command),
        "officialLoginState": official_state,
        "officialCredentialsConfigured": official_state == "logged_in",
        "legacyCliAvailable": bool(legacy_command),
        "tokenPoolConfigured": token_count > 0,
        "tokenCount": token_count,
    }


def _json_objects(output: str) -> list[Any]:
    """Read top-level JSON blocks, skipping CLI log text and nested objects."""
    decoder = json.JSONDecoder()
    parsed_objects = []
    end = 0
    for index, character in enumerate(output):
        if index < end or character not in "{[":
            continue
        try:
            value, end = decoder.raw_decode(output, index)
        except json.JSONDecodeError:
            continue
        parsed_objects.append(value)
    return parsed_objects


def parse_json_value(output: str) -> Any:
    parsed_objects = _json_objects(output)
    if not parsed_objects:
        raise JimengCliError("即梦 CLI 未返回可解析的 JSON 结果")
    return parsed_objects[-1]


def parse_json_output(output: str) -> dict[str, Any]:
    value = parse_json_value(output)
    if not isinstance(value, dict):
        raise JimengCliError("即梦 CLI 未返回 JSON object")
    return value


def cli_error_detail(stdout: str, stderr: str) -> str:
    combined = "\n".join(part.strip() for part in (stdout, stderr) if part.strip())
    try:
        value = parse_json_value(combined)
    except JimengCliError:
        value = None

    if isinstance(value, (dict, list)):
        reason = find_generation_failure_reason(value)
        if reason:
            return reason

    meaningful_lines = [
        line.strip()
        for line in combined.splitlines()
        if line.strip() and line.strip() not in {"{", "}", "[", "]"}
    ]
    # Keep all stderr context: the final line may only be a help hint.
    return "\n".join(meaningful_lines) if meaningful_lines else "未知错误"


def collect_files_recursive(value: Any) -> list[str]:
    files = []
    if isinstance(value, dict):
        for key, nested in value.items():
            if key in {"file", "path", "download_path", "downloaded_path"} and isinstance(nested, str):
                files.append(nested)
            elif key in {"files", "downloaded_files"} and isinstance(nested, list):
                files.extend(str(item) for item in nested if isinstance(item, str))
            else:
                files.extend(collect_files_recursive(nested))
    elif isinstance(value, list):
        for nested in value:
            files.extend(collect_files_recursive(nested))
    return files


def find_first_url(value: Any) -> Optional[str]:
    if isinstance(value, dict):
        for key in ("url", "video_url", "videoUrl"):
            candidate = value.get(key)
            if isinstance(candidate, str) and candidate.startswith(("http://", "https://")):
                return candidate
        for nested in value.values():
            found = find_first_url(nested)
            if found:
                return found
    elif isinstance(value, list):
        for nested in value:
            found = find_first_url(nested)
            if found:
                return found
    return None


def collect_files(value: Any) -> list[str]:
    recursive_files = collect_files_recursive(value)
    if recursive_files:
        return recursive_files
    if not isinstance(value, dict):
        return []
    data = value.get("data")
    if isinstance(data, dict) and isinstance(data.get("files"), list):
        return [str(item) for item in data["files"] if isinstance(item, str)]
    if isinstance(value.get("files"), list):
        return [str(item) for item in value["files"] if isinstance(item, str)]
    return []


def _verified_downloads(result: Any, download_dir: Path, media_kind: str, submit_id: Optional[str]) -> list[str]:
    """Only trust files inside the CLI command's designated output directory."""
    extensions = media_extensions(media_kind)
    files = []
    for file_name in dict.fromkeys(collect_files(result)):
        try:
            file_path = Path(file_name)
            if not file_path.is_absolute():
                file_path = download_dir / file_path
            file_path = file_path.resolve()
            if (not file_path.is_relative_to(download_dir) or file_path.suffix.lower() not in extensions
                    or not file_path.is_file()):
                continue
            size = file_path.stat().st_size
        except (OSError, ValueError, RuntimeError):
            # Invalid paths and vanished files do not prove generation failed.
            continue
        # A broken local download is not proof of delivery. Do not silently
        # switch to a different URL from the same response. Raise outside the
        # path handling block because JimengCliTaskPending is a RuntimeError.
        if file_path.suffix.lower() == ".mp4" and not is_mp4(file_path):
            if not submit_id:
                raise JimengCliSubmissionUncertain("视频文件不完整且没有任务编号，已停止自动重试")
            raise JimengCliTaskPending(submit_id, detail="视频文件不完整，将重新查询原任务")
        if size > 0:
            files.append(str(file_path))
    return files


_MEDIA_URL_KEY_EXCLUDES = ("cover", "thumb", "avatar", "icon", "preview", "input", "reference")


def _collect_url_entries(value: Any, entries: list[tuple[str, str]]) -> None:
    if isinstance(value, dict):
        for key, nested in value.items():
            if any(marker in str(key).lower() for marker in _MEDIA_URL_KEY_EXCLUDES):
                continue
            if (
                isinstance(nested, str)
                and "url" in str(key).lower()
                and nested.startswith(("http://", "https://"))
            ):
                entries.append((str(key).lower(), nested))
            else:
                _collect_url_entries(nested, entries)
    elif isinstance(value, list):
        for nested in value:
            _collect_url_entries(nested, entries)


def find_media_urls(value: Any, media_kind: str = "video") -> list[str]:
    """Collect result media URLs, preferring keys that match the media kind."""
    entries: list[tuple[str, str]] = []
    _collect_url_entries(value, entries)
    other_kind = "image" if media_kind == "video" else "video"
    preferred: list[str] = []
    generic: list[str] = []
    for key, url in entries:
        if any(marker in key for marker in _MEDIA_URL_KEY_EXCLUDES):
            continue
        if other_kind in key:
            continue
        if media_kind in key or (media_kind == "image" and "large" in key):
            preferred.append(url)
        else:
            generic.append(url)
    ordered: list[str] = []
    for url in preferred + generic:
        if url not in ordered:
            ordered.append(url)
    return ordered


def find_submit_id(value: Any, *, submission: bool = False) -> Optional[str]:
    """Status, media and failure details must belong to a single receipt."""
    try:
        return generation_receipt(value)
    except ValueError:
        if submission:
            raise JimengCliSubmissionUncertain("即梦提交响应包含冲突或无效的任务编号，已停止自动重试") from None
        return None


def _generation_blocks(stdout: str, stderr: str) -> tuple[list, Optional[str]]:
    # Parse each stream first. Joining two incomplete fragments can manufacture
    # a new task ID that neither stream ever reported.
    try:
        replies = generation_objects(stdout)
        diagnostics = generation_objects(stderr)
    except ValueError:
        raise JimengCliSubmissionUncertain("即梦提交响应不完整或存在冲突，已停止自动重试") from None
    return replies, find_submit_id(replies + diagnostics, submission=True)


def _generation_reply(stdout: str, stderr: str) -> Any:
    """Never let a trailing diagnostic hide an accepted task or replace its identity."""
    replies, receipt = _generation_blocks(stdout, stderr)
    if receipt and (not replies or find_submit_id(replies[-1]) != receipt):
        # Route through the same receipt callback as a nonzero exit.
        raise JimengCliError("即梦命令末尾缺少已受理的任务编号", detail=f"{stdout}\n{stderr}")
    if not replies:
        raise JimengCliError("即梦 CLI 未返回可解析的 JSON 结果")
    return replies[-1]


async def _preserve_failed_command_receipt(
    output: str, on_submit: Optional[Callable[[str], Any]], *, stderr: str = "",
) -> None:
    """A nonzero process exit cannot invalidate an already issued receipt."""
    _, receipt = _generation_blocks(output, stderr)
    if receipt:
        if on_submit:
            callback = on_submit(receipt)
            if inspect.isawaitable(callback):
                await callback
        raise JimengCliTaskPending(receipt, detail="命令异常退出，已取得任务编号，将继续查询原任务")


def find_generation_status(value: Any) -> Optional[str]:
    if isinstance(value, dict):
        for key in ("gen_status", "status", "task_status"):
            candidate = value.get(key)
            if isinstance(candidate, str):
                return candidate.lower()
            if isinstance(candidate, int):
                return {
                    10: "success",
                    20: "processing",
                    30: "failed",
                    40: "failed",
                    50: "completed",
                }.get(candidate, str(candidate))
        for nested in value.values():
            found = find_generation_status(nested)
            if found:
                return found
    elif isinstance(value, list):
        for nested in value:
            found = find_generation_status(nested)
            if found:
                return found
    return None


def find_generation_failure_reason(value: Any) -> Optional[str]:
    try:
        from .generation_errors import extract_reason
    except ImportError:  # pragma: no cover - flat container layout
        from generation_errors import extract_reason
    reason = extract_reason(value)
    return reason or None


def _normalized_key(value: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value).lower())


def _non_negative_int(value: Any) -> Optional[int]:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)) and value >= 0:
        return int(value)
    if isinstance(value, str):
        normalized = value.strip().replace(",", "")
        if re.fullmatch(r"\d+(?:\.\d+)?", normalized):
            return int(float(normalized))
    return None


def is_concurrency_limit_message(value: Any) -> bool:
    normalized = re.sub(r"[^a-z0-9]", "", str(value).lower())
    return "exceedconcurrencylimit" in normalized or "ret1310" in normalized


def find_concurrency_limit_detail(value: Any) -> Optional[str]:
    if isinstance(value, str):
        return value.strip() if is_concurrency_limit_message(value) else None
    if isinstance(value, dict):
        code = next(
            (
                nested
                for key, nested in value.items()
                if _normalized_key(key) in {"ret", "code", "errorcode", "errcode"}
            ),
            None,
        )
        try:
            is_code_1310 = int(code) == 1310
        except (TypeError, ValueError):
            is_code_1310 = False
        message = find_generation_failure_reason(value)
        if is_code_1310 or (message and is_concurrency_limit_message(message)):
            return message or f"ret={code}, message=ExceedConcurrencyLimit"
        for nested in value.values():
            detail = find_concurrency_limit_detail(nested)
            if detail:
                return detail
    elif isinstance(value, list):
        for nested in value:
            detail = find_concurrency_limit_detail(nested)
            if detail:
                return detail
    return None


def _find_numeric_field(value: Any, keys: set[str]) -> Optional[int]:
    if isinstance(value, dict):
        for key, nested in value.items():
            if _normalized_key(key) in keys:
                parsed = _non_negative_int(nested)
                if parsed is not None:
                    return parsed
        for nested in value.values():
            found = _find_numeric_field(nested, keys)
            if found is not None:
                return found
    elif isinstance(value, list):
        for nested in value:
            found = _find_numeric_field(nested, keys)
            if found is not None:
                return found
    return None


def _collect_text_values(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        values: list[str] = []
        for nested in value.values():
            values.extend(_collect_text_values(nested))
        return values
    if isinstance(value, list):
        values = []
        for nested in value:
            values.extend(_collect_text_values(nested))
        return values
    return []


def find_official_queue_info(value: Any) -> Optional[JimengCliQueueInfo]:
    tasks_ahead = _find_numeric_field(
        value,
        {
            "queueahead",
            "aheadcount",
            "tasksahead",
            "taskahead",
            "jobsahead",
            "pendingahead",
            "waitcount",
            "waitingcount",
            "queuenum",
        },
    )
    position = _find_numeric_field(
        value,
        {
            "queueposition",
            "positioninqueue",
            "queuerank",
            "waitingposition",
            "queueidx",
            "queueindex",
        },
    )
    total = _find_numeric_field(
        value,
        {
            "queuetotal",
            "totalqueue",
            "queuesize",
            "totalwaiting",
            "waitingtotal",
            "queuelength",
        },
    )
    estimated_wait_seconds = _find_numeric_field(
        value,
        {
            "estimatedwaitseconds",
            "estimatedwaitingseconds",
            "waitseconds",
            "waitingseconds",
            "etaseconds",
            "remainingseconds",
        },
    )

    for text in _collect_text_values(value):
        if tasks_ahead is None:
            matched = re.search(
                r"(?:前方|前面)(?:还有|有)?\s*([\d,]+)\s*(?:个|人|项|条)?(?:任务|队列)?",
                text,
            )
            if matched:
                tasks_ahead = _non_negative_int(matched.group(1))
        if position is None or total is None:
            matched = re.search(r"(?:排队|队列)[^\d]{0,12}([\d,]+)\s*/\s*([\d,]+)", text)
            if matched:
                position = position if position is not None else _non_negative_int(matched.group(1))
                total = total if total is not None else _non_negative_int(matched.group(2))

    if tasks_ahead is None and position is not None:
        tasks_ahead = max(position - 1, 0)
    if position is None and tasks_ahead is not None:
        position = tasks_ahead + 1
    if all(item is None for item in (tasks_ahead, position, total, estimated_wait_seconds)):
        return None
    return JimengCliQueueInfo(
        tasks_ahead=tasks_ahead,
        position=position,
        total=total,
        estimated_wait_seconds=estimated_wait_seconds,
    )


async def notify_task_update(
    value: Any,
    callback: Optional[Callable[[JimengCliTaskUpdate], Any]],
) -> Optional[JimengCliTaskUpdate]:
    submit_id = find_submit_id(value)
    if not submit_id:
        return None
    update = JimengCliTaskUpdate(
        submit_id=submit_id,
        status=find_generation_status(value) or "querying",
        queue_info=find_official_queue_info(value),
    )
    if callback:
        callback_result = callback(update)
        if inspect.isawaitable(callback_result):
            await callback_result
    return update


def file_to_public_url(file_path: Path, public_root: Path, public_url_prefix: str) -> Optional[str]:
    try:
        resolved_file = file_path.resolve()
        resolved_root = public_root.resolve()
        relative_path = resolved_file.relative_to(resolved_root)
    except ValueError:
        return None

    encoded_parts = [quote(part) for part in relative_path.parts]
    return f"{public_url_prefix.rstrip('/')}/{'/'.join(encoded_parts)}"


def normalize_model_version(model: str) -> str:
    normalized = (model or "").strip()
    aliases = {
        "jimeng-video-seedance-2.5": "seedance2.5",
        "jimeng-video-seedance-2.0": "seedance2.0",
        "jimeng-video-seedance-2.0-vip": "seedance2.0_vip",
        "jimeng-video-seedance-2.0-fast": "seedance2.0fast",
        "jimeng-video-seedance-2.0-fast-vip": "seedance2.0fast_vip",
        "jimeng-video-seedance-2.0-mini": "seedance2.0mini",
    }
    return aliases.get(normalized, normalized or "seedance2.0fast")


def legacy_cli_model_id(model: str) -> str:
    normalized = normalize_model_version(model)
    model_id = LEGACY_CLI_MODEL_IDS.get(normalized)
    if not model_id:
        raise JimengCliError(f"当前即梦 CLI 不支持模型：{model or '未指定'}")
    return model_id


def validate_generation_request(model: str, has_references: bool = False) -> None:
    normalized = normalize_model_version(model)
    if normalized not in LEGACY_CLI_MODEL_IDS:
        raise JimengCliError(f"当前平台不支持即梦模型：{model or '未指定'}")
    if has_references and normalized not in REFERENCE_CAPABLE_MODELS:
        raise JimengCliError(
            "当前模型暂不支持参考图生成，请选择平台提供的 Seedance 2.0 或 2.5 模型"
        )


def is_model_capability_cache_miss(message: str) -> bool:
    normalized = (message or "").strip().lower()
    return (
        "region" in normalized
        and (
            "无 token 支持模型" in normalized
            or ("no token" in normalized and "support" in normalized and "model" in normalized)
        )
    )


def friendly_generation_failure_detail(message: str) -> str:
    detail = (message or "").strip() or "未知错误"
    normalized = detail.lower()
    if is_compliance_confirmation_required(detail):
        return compliance_confirmation_detail(detail)
    if "4013" in normalized or "疑似存在异常行为" in detail:
        # A numeric code alone is not evidence of a particular account condition.
        if "疑似存在异常行为" in detail:
            return "即梦官方拒绝本次生成：检测到疑似异常行为（错误码 4013）：" + detail
    return detail


def _bounded_environment_integer(name: str, default: int, minimum: int, maximum: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        value = default
    return max(minimum, min(value, maximum))


def reference_image_cache_root() -> Path:
    configured = os.getenv("DREAMINA_REFERENCE_IMAGE_CACHE_DIR")
    root = (
        Path(configured).expanduser()
        if configured
        else Path(tempfile.gettempdir()) / "dreamina-studio-reference-cache"
    )
    root.mkdir(parents=True, exist_ok=True)
    try:
        root.chmod(0o700)
    except OSError:
        pass
    return root.resolve()


async def prepare_reference_images(
    reference_paths: Iterable[Path],
    staging_dir: Path,
) -> list[Path]:
    """Create smaller private JPEG copies for the official CLI upload phase.

    Dreamina's official CLI uploads all multimodal references during the initial
    submission. Large lossless PNG batches are prone to intermittent per-file
    upload timeouts, so images above the threshold are downscaled and encoded
    as high-quality JPEGs before submission.
    Originals are always retained and used as a safe fallback if conversion
    fails or does not reduce the payload.
    """

    references = [Path(path).resolve() for path in reference_paths]
    if not references:
        return []

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        logger.warning("Reference image optimization skipped because ffmpeg is unavailable.")
        return references

    optimize_above_bytes = _bounded_environment_integer(
        "DREAMINA_REFERENCE_IMAGE_OPTIMIZE_BYTES",
        500_000,
        1,
        100_000_000,
    )
    max_edge = _bounded_environment_integer(
        "DREAMINA_REFERENCE_IMAGE_MAX_EDGE",
        1280,
        720,
        4096,
    )
    staging_dir.mkdir(parents=True, exist_ok=True)
    prepared: list[Path] = []

    for index, source in enumerate(references, start=1):
        try:
            source_size = source.stat().st_size
        except OSError:
            prepared.append(source)
            continue
        if source_size <= optimize_above_bytes:
            prepared.append(source)
            continue

        destination = staging_dir / f"reference-{index:02d}.jpg"
        scale_filter = (
            f"scale='min({max_edge},iw)':'min({max_edge},ih)':"
            "force_original_aspect_ratio=decrease,format=yuvj420p"
        )
        creation_flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        process = await asyncio.create_subprocess_exec(
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(source),
            "-vf",
            scale_filter,
            "-frames:v",
            "1",
            "-q:v",
            "2",
            str(destination),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            creationflags=creation_flags,
        )
        try:
            _stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=45)
        except asyncio.CancelledError:
            if process.returncode is None:
                process.kill()
                await process.communicate()
            destination.unlink(missing_ok=True)
            raise
        except asyncio.TimeoutError:
            if process.returncode is None:
                process.kill()
                await process.communicate()
            destination.unlink(missing_ok=True)
            prepared.append(source)
            logger.warning("Reference image optimization timed out for %s.", source)
            continue

        try:
            destination_size = destination.stat().st_size
        except OSError:
            destination_size = 0
        if process.returncode != 0 or not destination_size or destination_size >= source_size:
            destination.unlink(missing_ok=True)
            prepared.append(source)
            detail = stderr.decode("utf-8", errors="replace").strip().splitlines()
            if process.returncode != 0:
                logger.warning(
                    "Reference image optimization failed for %s: %s",
                    source,
                    detail[-1][:300] if detail else "unknown ffmpeg error",
                )
            continue

        prepared.append(destination.resolve())
        logger.info(
            "Prepared reference image %s for upload (%s -> %s bytes).",
            index,
            source_size,
            destination_size,
        )

    return prepared


def build_process_env(env_overrides: Optional[dict[str, str]] = None) -> dict[str, str]:
    return {**os.environ, **(env_overrides or {}), "NO_COLOR": "1"}


def cli_working_directory() -> Path:
    configured = os.getenv("DREAMINA_CLI_WORKDIR")
    directory = Path(configured).expanduser() if configured else Path.home()
    directory.mkdir(parents=True, exist_ok=True)
    return directory.resolve()


class CliCommunicationError(JimengCliError):
    """Process started, but a deadline or pipe failure interrupted its response."""

    def __init__(self, message: str, stdout: str, stderr: str) -> None:
        super().__init__(message)
        self.stdout, self.stderr = stdout, stderr


class CliProcessCancelled(asyncio.CancelledError):
    """Let a paid command save a receipt already written before cancellation."""

    def __init__(self, stdout: str, stderr: str) -> None:
        super().__init__()
        self.stdout, self.stderr = stdout, stderr


async def _read_pipe(stream: asyncio.StreamReader, buffer: bytearray) -> None:
    while chunk := await stream.read(64 * 1024):
        buffer.extend(chunk)


async def _interrupted_submission(
    exc: CliCommunicationError | CliProcessCancelled, on_submit: Optional[Callable[[str], Any]],
) -> None:
    try:
        await _preserve_failed_command_receipt(exc.stdout, on_submit, stderr=exc.stderr)
    except (JimengCliTaskPending, JimengCliSubmissionUncertain):
        if not isinstance(exc, CliProcessCancelled):
            raise
    if isinstance(exc, CliProcessCancelled):
        raise exc
    raise JimengCliSubmissionUncertain(f"{exc}，提交结果待人工核对") from exc


async def communicate_cli_process(
    process: asyncio.subprocess.Process, timeout_seconds: float, *, capture_receipt: bool = False,
) -> tuple[bytes, bytes]:
    # A second communicate() cannot recover bytes already read by the first one.
    # Keep the original readers alive through termination so an accepted task's
    # receipt survives a CLI that never closes its pipes.
    stdout, stderr = bytearray(), bytearray()
    if (capture_receipt and isinstance(getattr(process, "stdout", None), asyncio.StreamReader)
            and isinstance(getattr(process, "stderr", None), asyncio.StreamReader)):
        # read(-1) / communicate() discard already received bytes when the
        # opposite pipe breaks, or when a descendant inherits an open handle.
        readers = [asyncio.create_task(_read_pipe(process.stdout, stdout)),
                   asyncio.create_task(_read_pipe(process.stderr, stderr)),
                   asyncio.create_task(process.wait())]
    else:
        async def read_all() -> None:
            out, err = await process.communicate()
            stdout.extend(out)
            stderr.extend(err)

        readers = [asyncio.create_task(read_all())]
    read = asyncio.gather(*readers)
    try:
        await asyncio.wait_for(asyncio.shield(read), timeout=timeout_seconds)
        return bytes(stdout), bytes(stderr)
    except (asyncio.CancelledError, asyncio.TimeoutError, OSError) as exc:
        if process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass  # exited between the deadline and the signal
            except OSError:
                logger.warning("Could not terminate an interrupted CLI process.", exc_info=True)
        try:
            # A descendant may keep a pipe open even after the CLI has exited.
            await asyncio.wait_for(asyncio.gather(read, *readers, return_exceptions=True), timeout=2)
        except asyncio.TimeoutError:
            pass
        out = stdout.decode("utf-8", errors="replace") if capture_receipt else ""
        err = stderr.decode("utf-8", errors="replace") if capture_receipt else ""
        if isinstance(exc, asyncio.CancelledError):
            if out or err:
                raise CliProcessCancelled(out, err) from exc
            raise
        message = "即梦 CLI 命令超时" if isinstance(exc, (TimeoutError, asyncio.TimeoutError)) else "即梦 CLI 响应中断"
        raise CliCommunicationError(message, out, err) from exc


async def run_cli_json(
    command: list[str],
    timeout_seconds: int = 120,
    env_overrides: Optional[dict[str, str]] = None,
    *,
    generation_response: bool = False,
) -> Any:
    creation_flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        process = await asyncio.create_subprocess_exec(
            *command,
            cwd=str(cli_working_directory()),
            env=build_process_env(env_overrides),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            creationflags=creation_flags,
        )
    except OSError as exc:
        # Container pid/memory limits surface here as EAGAIN/ENOMEM.
        raise JimengCliSpawnError(f"即梦 CLI 进程暂时无法启动：{exc}") from exc

    stdout, stderr = await communicate_cli_process(process, timeout_seconds, capture_receipt=generation_response)

    stdout_text = stdout.decode("utf-8", errors="replace")
    stderr_text = stderr.decode("utf-8", errors="replace")
    if process.returncode != 0:
        if generation_response:
            _generation_blocks(stdout_text, stderr_text)
        detail = cli_error_detail(stdout_text, stderr_text)
        raw_detail = "\n".join(part for part in (stdout_text, stderr_text) if part.strip())
        if is_compliance_confirmation_required(detail):
            raise JimengCliComplianceConfirmationRequired(raw_detail or detail)
        if is_concurrency_limit_message(detail):
            raise JimengCliConcurrencyLimited(raw_detail or detail)
        if OFFICIAL_LOGIN_REQUIRED_MARKER in detail:
            raise JimengCliOfficialLoginRequired(
                OFFICIAL_LOGIN_REQUIRED_GUIDANCE,
                detail="\n".join(part for part in (stdout_text, stderr_text) if part.strip()),
            )
        raise JimengCliError(
            f"即梦 CLI 命令失败：{detail}",
            detail="\n".join(part for part in (stdout_text, stderr_text) if part.strip()),
        )

    if generation_response:
        return _generation_reply(stdout_text, stderr_text)
    return parse_json_value(stdout_text)


async def get_account_snapshot(task_limit: int = 10) -> dict[str, Any]:
    command = resolve_dreamina_command()
    status = cli_public_status()
    snapshot: dict[str, Any] = {
        "cli": status,
        "account": None,
        "version": None,
        "tasks": [],
        "summary": {
            "totalTasks": 0,
            "successTasks": 0,
            "failedTasks": 0,
            "recentCreditUsed": 0,
        },
        "error": None,
    }

    if not command:
        snapshot["error"] = "未找到官方 dreamina CLI"
        return snapshot

    try:
        version = await run_cli_json([*command, "version"], timeout_seconds=30)
        account = await run_cli_json([*command, "user_credit"], timeout_seconds=60)
        tasks = await run_cli_json([*command, "list_task", f"--limit={task_limit}"], timeout_seconds=90)
        if not isinstance(tasks, list):
            tasks = []

        snapshot["version"] = version
        snapshot["account"] = account
        normalized_tasks = [task for task in tasks if isinstance(task, dict)]
        snapshot["tasks"] = normalized_tasks
        snapshot["summary"] = {
            "totalTasks": len(normalized_tasks),
            "successTasks": len([task for task in normalized_tasks if task.get("gen_status") == "success"]),
            "failedTasks": len([task for task in normalized_tasks if task.get("gen_status") == "fail"]),
            "recentCreditUsed": sum(
                int(((task.get("commerce_info") or {}).get("credit_count") or 0))
                for task in normalized_tasks
            ),
        }
    except JimengCliError as exc:
        snapshot["error"] = str(exc)

    return snapshot


def result_to_video_url(result: Any, output_dir: Path, public_root: Optional[Path], public_url_prefix: str) -> Optional[str]:
    video_url = find_first_url(result)
    if video_url:
        return video_url
    if not public_root:
        return None

    for file_name in collect_files(result):
        file_path = Path(file_name)
        if not file_path.is_absolute():
            file_path = output_dir / file_path
        if file_path.is_file():
            public_url = file_to_public_url(file_path, public_root, public_url_prefix)
            if public_url:
                return public_url
    return None


def result_to_media_urls(
    result: Any,
    files: list[str],
    public_root: Optional[Path],
    public_url_prefix: str,
    media_kind: str = "video",
) -> list[str]:
    """All result URLs for the media kind; local downloads take precedence."""
    urls: list[str] = []
    if public_root:
        for file_name in files:
            public_url = file_to_public_url(Path(file_name), public_root, public_url_prefix)
            if public_url and public_url not in urls:
                urls.append(public_url)
    for url in find_media_urls(result, media_kind):
        if url not in urls:
            urls.append(url)
    return urls


def _format_cli_float(value: float) -> str:
    return f"{float(value):g}"


def build_generation_arguments(
    request: GenerationRequest,
    *,
    image_paths: Iterable[Path] = (),
    video_paths: Iterable[Path] = (),
    audio_paths: Iterable[Path] = (),
) -> list[str]:
    """Build official dreamina CLI argv (without the executable prefix).

    The request must already be validated by
    :func:`dreamina_capabilities.validate_generation_request_params`.
    Only官方 flags are used: --prompt / --images / --image / --first / --last /
    --video / --audio / --ratio / --width / --height / --resolution_type /
    --video_resolution / --duration / --generate_num / --model_version /
    --transition-prompt / --transition-duration / --poll.
    """
    images = [str(path) for path in image_paths]
    videos = [str(path) for path in video_paths]
    audios = [str(path) for path in audio_paths]
    task_type = request.task_type
    arguments: list[str] = [task_type]

    if task_type == "text2image":
        arguments += ["--prompt", request.prompt]
        arguments += ["--model_version", request.model]
        if request.width is not None and request.height is not None:
            arguments += ["--width", str(request.width), "--height", str(request.height)]
        elif request.ratio:
            arguments += ["--ratio", request.ratio]
        arguments += ["--resolution_type", request.resolution]
        arguments += ["--generate_num", str(request.generate_num)]
    elif task_type == "image2image":
        for path in images:
            arguments += ["--images", path]
        arguments += ["--prompt", request.prompt]
        arguments += ["--model_version", request.model]
        if request.width is not None and request.height is not None:
            arguments += ["--width", str(request.width), "--height", str(request.height)]
        elif request.ratio:
            arguments += ["--ratio", request.ratio]
        arguments += ["--resolution_type", request.resolution]
        arguments += ["--generate_num", str(request.generate_num)]
    elif task_type == "image_upscale":
        arguments += ["--image", images[0]]
        arguments += ["--resolution_type", request.resolution]
    elif task_type == "text2video":
        arguments += ["--prompt", request.prompt]
        arguments += ["--duration", str(request.duration)]
        if request.ratio:
            arguments += ["--ratio", request.ratio]
        arguments += ["--video_resolution", request.resolution]
        arguments += ["--model_version", request.model]
    elif task_type == "image2video":
        arguments += ["--image", images[0]]
        arguments += ["--prompt", request.prompt]
        arguments += ["--duration", str(request.duration)]
        arguments += ["--video_resolution", request.resolution]
        arguments += ["--model_version", request.model]
    elif task_type == "frames2video":
        arguments += ["--first", images[0], "--last", images[1]]
        if request.prompt:
            arguments += ["--prompt", request.prompt]
        arguments += ["--duration", str(request.duration)]
        arguments += ["--video_resolution", request.resolution]
        arguments += ["--model_version", request.model]
    elif task_type == "multimodal2video":
        for path in images:
            arguments += ["--image", path]
        for path in videos:
            arguments += ["--video", path]
        for path in audios:
            arguments += ["--audio", path]
        if request.prompt:
            arguments += ["--prompt", request.prompt]
        arguments += ["--duration", str(request.duration)]
        if request.ratio:
            arguments += ["--ratio", request.ratio]
        arguments += ["--video_resolution", request.resolution]
        arguments += ["--model_version", request.model]
    elif task_type == "multiframe2video":
        for path in images:
            arguments += ["--images", path]
        if len(images) == 2:
            arguments += ["--prompt", request.prompt]
            segment_duration = (
                request.transition_durations[0]
                if request.transition_durations
                else 3.0
            )
            arguments += ["--duration", _format_cli_float(segment_duration)]
        else:
            for prompt in request.transition_prompts:
                arguments += ["--transition-prompt", prompt]
            for duration_value in request.transition_durations:
                arguments += ["--transition-duration", _format_cli_float(duration_value)]
        arguments += ["--video_resolution", request.resolution]
    else:  # pragma: no cover - guarded by validation
        raise JimengCliError(f"不支持的任务类型：{task_type}")

    arguments += ["--poll", "0"]
    return arguments


def _verify_media_files(paths: Iterable[Path], label: str) -> list[Path]:
    resolved = [Path(path).resolve() for path in paths]
    missing = [str(path) for path in resolved if not path.is_file()]
    if missing:
        raise JimengCliError(f"{label}文件不存在，无法提交即梦任务")
    return resolved


async def generate_media_with_dreamina(
    *,
    request: GenerationRequest,
    output_dir: Path,
    image_paths: Iterable[Path] = (),
    video_paths: Iterable[Path] = (),
    audio_paths: Iterable[Path] = (),
    public_root: Optional[Path] = None,
    public_url_prefix: str = "/api/outputs",
    timeout_seconds: int = 1800,
    command_override: Iterable[str] = (),
    env_overrides: Optional[dict[str, str]] = None,
    before_submit: Optional[Callable[[], Awaitable[None]]] = None,
    on_submit: Optional[Callable[[str], Any]] = None,
    on_update: Optional[Callable[[JimengCliTaskUpdate], Any]] = None,
) -> JimengCliResult:
    """Submit one validated official-CLI generation task and await its result."""
    command = list(command_override) or resolve_dreamina_command()
    if not command:
        raise JimengCliError("未找到官方 dreamina CLI")

    try:
        request = validate_generation_request_params(request)
    except CapabilityError as exc:
        raise JimengCliError(str(exc)) from exc

    images = _verify_media_files(image_paths, "参考图片")
    videos = _verify_media_files(video_paths, "参考视频")
    audios = _verify_media_files(audio_paths, "参考音频")
    output_dir.mkdir(parents=True, exist_ok=True)
    media_kind = task_media_kind(request.task_type)
    reference_cache: Optional[tempfile.TemporaryDirectory] = None

    # Only multimodal reference images tolerate lossy downscaling; image
    # editing / upscaling / multiframe inputs must keep their original pixels.
    if images and request.task_type == "multimodal2video":
        cache_root = reference_image_cache_root()
        reference_cache = tempfile.TemporaryDirectory(prefix="submission-", dir=cache_root)
        try:
            images = await prepare_reference_images(
                images,
                Path(reference_cache.name),
            )
        except Exception:
            reference_cache.cleanup()
            raise

    arguments = [
        *command,
        *build_generation_arguments(
            request,
            image_paths=images,
            video_paths=videos,
            audio_paths=audios,
        ),
    ]

    try:
        if before_submit:
            await before_submit()
        try:
            result = await run_cli_json(
                arguments,
                timeout_seconds=min(max(timeout_seconds, 30), 120),
                env_overrides=env_overrides,
                generation_response=True,
            )
        except (CliCommunicationError, CliProcessCancelled) as exc:
            await _interrupted_submission(exc, on_submit)
        except JimengCliError as exc:
            await _preserve_failed_command_receipt(exc.detail or "", on_submit)
            if type(exc) is JimengCliError and _submission_response_lost(str(exc)):
                raise JimengCliSubmissionUncertain(
                    "即梦提交响应不确定；为避免重复扣费，已停止自动重试", detail=str(exc),
                ) from exc
            raise
    finally:
        if reference_cache:
            reference_cache.cleanup()

    submit_id = find_submit_id(result, submission=True)
    if submit_id and on_submit:
        callback_result = on_submit(submit_id)
        if inspect.isawaitable(callback_result):
            await callback_result
    concurrency_detail = find_concurrency_limit_detail(result)
    if concurrency_detail:
        if submit_id:
            raise JimengCliTaskPending(submit_id, detail="并发受限但已取得任务编号，将继续查询原任务")
        raise JimengCliConcurrencyLimited(concurrency_detail)
    return await wait_for_dreamina_result(
        command=command,
        initial_result=result,
        output_dir=output_dir,
        public_root=public_root,
        public_url_prefix=public_url_prefix,
        timeout_seconds=timeout_seconds,
        env_overrides=env_overrides,
        on_update=on_update,
        media_kind=media_kind,
    )


async def generate_video_with_dreamina(
    *,
    prompt: str,
    duration: int,
    ratio: str,
    model: str,
    output_dir: Path,
    reference_paths: Iterable[Path],
    public_root: Optional[Path],
    public_url_prefix: str,
    timeout_seconds: int,
    command_override: Iterable[str] = (),
    env_overrides: Optional[dict[str, str]] = None,
    on_submit: Optional[Callable[[str], Any]] = None,
    on_update: Optional[Callable[[JimengCliTaskUpdate], Any]] = None,
) -> JimengCliResult:
    """Legacy single-clip entry: text2video, or multimodal2video with images."""
    references = tuple(reference_paths)
    model_version = normalize_model_version(model)
    task_type = "multimodal2video" if references else "text2video"
    try:
        from .dreamina_capabilities import task_duration_range
    except ImportError:  # pragma: no cover - flat layout fallback
        from dreamina_capabilities import task_duration_range
    duration_range = task_duration_range(task_type, model_version) or (4, 15)
    clipped_duration = max(duration_range[0], min(int(duration), duration_range[1]))
    request = GenerationRequest(
        task_type=task_type,
        prompt=prompt,
        model=model_version,
        ratio=ratio,
        resolution="720p",
        duration=clipped_duration,
        image_count=len(references),
    )
    return await generate_media_with_dreamina(
        request=request,
        output_dir=output_dir,
        image_paths=references,
        public_root=public_root,
        public_url_prefix=public_url_prefix,
        timeout_seconds=timeout_seconds,
        command_override=command_override,
        env_overrides=env_overrides,
        on_submit=on_submit,
        on_update=on_update,
    )


# Transient query_result failures are retried in place, on the account that
# owns the submit id, before the task goes back to the scheduler (about 2.5
# minutes of back-off in total).
QUERY_RETRY_ATTEMPTS = 8
QUERY_RETRY_MAX_DELAY_SECONDS = 30.0


def query_retry_delay(failures: int) -> float:
    return min(5.0 * (2 ** max(failures - 1, 0)), QUERY_RETRY_MAX_DELAY_SECONDS)


async def wait_for_dreamina_result(
    *,
    command: list[str],
    initial_result: Any,
    output_dir: Path,
    public_root: Optional[Path],
    public_url_prefix: str,
    timeout_seconds: int,
    env_overrides: Optional[dict[str, str]] = None,
    on_update: Optional[Callable[[JimengCliTaskUpdate], Any]] = None,
    media_kind: str = "video",
) -> JimengCliResult:
    result = initial_result
    submit_id = find_submit_id(initial_result, submission=True)
    deadline = asyncio.get_running_loop().time() + max(timeout_seconds, 1)
    pending_statuses = {None, "pending", "processing", "querying", "running", "queued", "queueing", "in_progress"}
    success_statuses = {"success", "done", "completed"}
    failed_statuses = {"fail", "failed", "error"}
    queried_result = False
    files: list[str] = []
    latest_update: Optional[JimengCliTaskUpdate] = None
    while True:
        # Validate identity before notifying the caller or acting on a refusal.
        # A mismatched failure could otherwise trigger a second paid submission.
        if queried_result and find_submit_id(result) != submit_id:
            raise JimengCliTaskPending(submit_id, detail="查询返回的任务编号缺失或不匹配")
        # Some versions return API rejections as JSON with exit code zero.
        if isinstance(result, dict) and result.get("ret") not in (None, 0, "0"):
            if submit_id:
                raise JimengCliTaskPending(submit_id, detail="接口返回错误，将继续查询原任务")
            raise JimengCliGenerationFailed(
                submit_id=submit_id,
                reason=find_generation_failure_reason(result) or "",
                result=result,
            )
        status = find_generation_status(result)
        # URLs may also belong to inputs and previews on unfinished tasks.
        if status not in success_statuses | failed_statuses:
            if not submit_id:
                raise JimengCliSubmissionUncertain("即梦未返回任务编号或明确结果，已停止自动重试")
            if status not in pending_statuses:
                raise JimengCliTaskPending(submit_id, detail="查询返回了无法识别的任务状态")
        latest_update = await notify_task_update(result, on_update) or latest_update
        media_urls = result_to_media_urls(
            result,
            files,
            public_root,
            public_url_prefix,
            media_kind,
        )
        primary_url = media_urls[0] if media_urls else None
        # A failed task must never be reported as querying again; terminal
        # failure states always exit the polling loop immediately.
        if status in failed_statuses:
            break
        if status in success_statuses and (
            files or not submit_id or (queried_result and bool(primary_url))
        ):
            break
        remaining = deadline - asyncio.get_running_loop().time()
        if remaining <= 0:
            raise JimengCliTaskPending(
                submit_id,
                status,
                latest_update.queue_info if latest_update else None,
            )
        if status in pending_statuses:
            await asyncio.sleep(min(5, remaining))
            remaining = deadline - asyncio.get_running_loop().time()
        elif queried_result:
            # Success reported but the media is not downloadable yet; back off
            # briefly so repeated query_result calls never become a busy loop.
            await asyncio.sleep(min(2, remaining))
            remaining = deadline - asyncio.get_running_loop().time()
        transient_failures = 0
        while True:
            query_timeout = max(1, min(60, int(max(remaining, 1))))
            # query_result writes before it reports which task it looked up.
            # A later response must not pick up an earlier query's files.
            try:
                download_dir = Path(tempfile.mkdtemp(prefix="query-", dir=output_dir)).resolve()
            except (OSError, RuntimeError) as exc:
                raise JimengCliTaskPending(submit_id, detail="暂时无法创建下载目录，继续核对原任务") from exc
            files = []
            try:
                result = await run_cli_json(
                    [
                        *command,
                        "query_result",
                        f"--submit_id={submit_id}",
                        "--download_dir",
                        str(download_dir),
                    ],
                    timeout_seconds=query_timeout,
                    env_overrides=env_overrides,
                    generation_response=True,
                )
                if (
                    find_submit_id(result) == submit_id and find_generation_status(result) in success_statuses
                    and (not isinstance(result, dict) or result.get("ret") in (None, 0, "0"))
                ):
                    files = await run_blocking(
                        "generation_media_check", _verified_downloads, result, download_dir, media_kind, submit_id,
                    )
                break
            except JimengCliTaskPending:
                raise
            except JimengCliSubmissionUncertain as exc:
                raise JimengCliTaskPending(submit_id, detail="查询响应包含冲突或无效的任务编号") from exc
            except (JimengCliComplianceConfirmationRequired, JimengCliOfficialLoginRequired) as exc:
                try:
                    replies = generation_objects(exc.detail or "")
                except ValueError:
                    raise JimengCliTaskPending(submit_id, detail="查询错误响应不完整或存在冲突") from None
                if replies and (find_submit_id(replies) != submit_id or find_submit_id(replies[-1]) != submit_id):
                    raise JimengCliTaskPending(submit_id, detail="查询错误的任务编号缺失或不匹配") from exc
                if isinstance(exc, JimengCliOfficialLoginRequired):
                    # The account pool stores and logs this exception's detail.
                    raise JimengCliOfficialLoginRequired(OFFICIAL_LOGIN_REQUIRED_GUIDANCE) from None
                # The generic "status" describes the unsuccessful CLI call.
                # Only the accepted generation's explicit failure is terminal.
                reply = replies[-1] if replies and isinstance(replies[-1], dict) else {}
                statuses = [find_generation_status({key: reply[key]}) for key in ("gen_status", "task_status")
                            if key in reply]
                if statuses and all(value in failed_statuses for value in statuses):
                    raise JimengCliGenerationFailed(
                        submit_id=submit_id, reason="AigcComplianceConfirmationRequired", result={},
                    ) from None
                raise
            except JimengCliError as exc:
                # A network blip, command timeout or failed spawn must not
                # hand the task back to the shared queue: retry the same
                # submit id on the same account first.
                transient_failures += 1
                delay = query_retry_delay(transient_failures)
                remaining = deadline - asyncio.get_running_loop().time()
                # A raw CLI error can contain signed URLs, credentials or a
                # private path. Persist only a locally defined diagnosis.
                if isinstance(exc, JimengCliSpawnError):
                    detail = "即梦 CLI 进程暂时无法启动"
                elif isinstance(exc, CliCommunicationError):
                    detail = "即梦 CLI 查询超时或响应中断"
                elif isinstance(exc, JimengCliConcurrencyLimited):
                    detail = "即梦 CLI 当前并发已满"
                else:
                    detail = "即梦 CLI 查询遇到未知错误"
                if transient_failures >= QUERY_RETRY_ATTEMPTS or remaining <= delay:
                    raise JimengCliTaskPending(
                        submit_id,
                        status,
                        latest_update.queue_info if latest_update else None,
                        detail=detail,
                    ) from None
                logger.warning(
                    "query_result failed (%s/%s); retrying in %.0fs: %s",
                    transient_failures,
                    QUERY_RETRY_ATTEMPTS,
                    delay,
                    detail,
                )
                await asyncio.sleep(delay)
                remaining = deadline - asyncio.get_running_loop().time()
            finally:
                if not files:
                    shutil.rmtree(download_dir, ignore_errors=True)
        queried_result = True

    if status in failed_statuses:
        raise JimengCliGenerationFailed(
            submit_id=submit_id,
            reason=find_generation_failure_reason(result) or "",
            result=result,
        )
    if not primary_url:
        media_label = "图片" if media_kind == "image" else "视频"
        raise JimengCliError(f"即梦 CLI 已结束，但结果中没有{media_label}地址或本地下载文件")

    return JimengCliResult(
        video_url=primary_url,
        files=files,
        submit_id=submit_id,
        media_type=media_kind,
        media_urls=media_urls,
    )


async def resume_dreamina_video(
    *,
    submit_id: str,
    output_dir: Path,
    public_root: Optional[Path],
    public_url_prefix: str = "/api/outputs",
    timeout_seconds: int = 1800,
    command_override: Iterable[str] = (),
    env_overrides: Optional[dict[str, str]] = None,
    on_update: Optional[Callable[[JimengCliTaskUpdate], Any]] = None,
    media_kind: str = "video",
) -> JimengCliResult:
    command = list(command_override) or resolve_dreamina_command()
    if not command:
        raise JimengCliTaskPending(submit_id, "cli_unavailable")
    # The official CLI treats a directory it creates itself as temporary and
    # may remove the downloaded media when the process exits. Keep the target
    # directory persistent by creating it before invoking query_result.
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise JimengCliTaskPending(submit_id, detail="暂时无法创建下载目录，继续核对原任务") from exc
    return await wait_for_dreamina_result(
        command=command,
        initial_result={"submit_id": submit_id, "gen_status": "querying"},
        output_dir=output_dir,
        public_root=public_root,
        public_url_prefix=public_url_prefix,
        timeout_seconds=timeout_seconds,
        env_overrides=env_overrides,
        on_update=on_update,
        media_kind=media_kind,
    )


def resolve_effective_backend(
    *,
    task_type: str,
    cli_backend: str = "auto",
    command_override: Iterable[str] = (),
    env_overrides: Optional[dict[str, str]] = None,
) -> str:
    """Choose the CLI backend that can actually execute this task.

    Selection is credential-aware: the official ``dreamina`` backend is used
    only when the account HOME holds a completed OAuth login, and the legacy
    npm CLI is only a fallback for the task types it supports. Tasks that
    require the official CLI fail fast with an accurate reason (binary
    missing, OAuth pending, or OAuth never completed) instead of a generic
    error.
    """
    selected_backend = (cli_backend or "auto").strip().lower()
    if selected_backend not in {"auto", "dreamina", "legacy"}:
        raise JimengCliError(f"Unsupported Dreamina CLI backend: {selected_backend}")
    if selected_backend == "dreamina":
        return "dreamina"

    configured_command = list(command_override)
    if selected_backend == "auto" and configured_command:
        # An explicit command override (DREAMINA_CLI env or per-account
        # command config) is operator-managed and authoritative.
        return "dreamina"
    official_command_available = bool(resolve_dreamina_command())
    home_dir = home_directory_from_env(env_overrides)
    login_state = official_login_state(home_dir)
    legacy_supported = task_type in LEGACY_COMPATIBLE_TASK_TYPES

    if not legacy_supported:
        # The official CLI is mandatory for this task type; a legacy backend
        # preference never downgrades it, it only changes the failure detail.
        if not official_command_available:
            raise JimengCliError(
                "服务器未安装官方 dreamina CLI（dreamina 命令缺失），"
                "无法执行该任务类型，请管理员安装官方 CLI 后重试"
            )
        if login_state == "authorizing":
            raise JimengCliOfficialLoginRequired(
                "该账号的官方 dreamina CLI 授权尚未完成，"
                "请管理员在后台【即梦账号】页完成本次授权后重试"
            )
        if login_state != "logged_in":
            raise JimengCliOfficialLoginRequired(
                "该任务类型需要官方 dreamina CLI。当前账号尚未完成官方 CLI 授权登录"
                "（仅完成旧版扫码登录），请管理员在后台【即梦账号】页"
                "对该账号执行“官方 CLI 授权”后重试"
            )
        return "dreamina"

    if selected_backend == "legacy":
        # Legacy-preference accounts still run on the official CLI once their
        # official OAuth login is ready; otherwise they stay on the npm CLI.
        if resolve_dreamina_command() and login_state == "logged_in":
            return "dreamina"
        return "legacy"

    # auto + legacy-compatible task type
    if resolve_dreamina_command() and login_state == "logged_in":
        return "dreamina"
    if legacy_credentials_ready(env_overrides) and resolve_legacy_cli_command():
        return "legacy"
    if resolve_dreamina_command():
        return "dreamina"
    return "legacy"


async def generate_media(
    *,
    task_type: str,
    prompt: str,
    model: str = "",
    ratio: str = "",
    resolution: str = "",
    duration: Optional[int] = None,
    generate_num: int = 1,
    width: Optional[int] = None,
    height: Optional[int] = None,
    image_paths: Iterable[Path] = (),
    video_paths: Iterable[Path] = (),
    audio_paths: Iterable[Path] = (),
    transition_prompts: Iterable[str] = (),
    transition_durations: Iterable[float] = (),
    region: str = "cn",
    output_dir: Path,
    public_root: Optional[Path] = None,
    public_url_prefix: str = "/api/outputs",
    timeout_seconds: int = 1800,
    cli_backend: str = "auto",
    command_override: Iterable[str] = (),
    env_overrides: Optional[dict[str, str]] = None,
    before_submit: Optional[Callable[[], Awaitable[None]]] = None,
    on_submit: Optional[Callable[[str], Any]] = None,
    on_update: Optional[Callable[[JimengCliTaskUpdate], Any]] = None,
) -> JimengCliResult:
    """Generate any official Dreamina media task (image or video).

    All eight official generator commands are supported. Accounts that only
    have the legacy CLI configured can still run text2video /
    multimodal2video through the legacy path; every other task type requires
    the official ``dreamina`` CLI.
    """
    image_paths = tuple(image_paths)
    video_paths = tuple(video_paths)
    audio_paths = tuple(audio_paths)
    normalized_model = (
        normalize_model_version(model)
        if task_type in {"text2video", "image2video", "frames2video", "multimodal2video"}
        and model
        else (model or "").strip()
    )
    if not resolution and task_media_kind(task_type) == "video":
        resolution = "720p"
    request = GenerationRequest(
        task_type=task_type,
        prompt=prompt,
        model=normalized_model,
        ratio=ratio,
        resolution=resolution,
        duration=duration,
        generate_num=generate_num,
        width=width,
        height=height,
        image_count=len(image_paths),
        video_count=len(video_paths),
        audio_count=len(audio_paths),
        transition_prompts=tuple(transition_prompts),
        transition_durations=tuple(float(value) for value in transition_durations),
    )

    selected_backend = (cli_backend or "auto").strip().lower()
    configured_command = list(command_override)
    effective_backend = resolve_effective_backend(
        task_type=task_type,
        cli_backend=selected_backend,
        command_override=configured_command,
        env_overrides=env_overrides,
    )
    if effective_backend == "dreamina":
        # An account configured for the legacy backend carries a legacy CLI
        # command; that command must never be handed to the official path.
        official_override = configured_command if selected_backend != "legacy" else []
        return await generate_media_with_dreamina(
            request=request,
            output_dir=output_dir,
            image_paths=image_paths,
            video_paths=video_paths,
            audio_paths=audio_paths,
            public_root=public_root,
            public_url_prefix=public_url_prefix,
            timeout_seconds=timeout_seconds,
            command_override=official_override,
            env_overrides=env_overrides,
            before_submit=before_submit,
            on_submit=on_submit,
            on_update=on_update,
        )

    return await _generate_video_legacy(
        prompt=prompt,
        duration=int(duration or 5),
        ratio=ratio or "16:9",
        model=model,
        region=region,
        output_dir=output_dir,
        reference_paths=image_paths,
        public_root=public_root,
        public_url_prefix=public_url_prefix,
        timeout_seconds=timeout_seconds,
        command_override=configured_command,
        env_overrides=env_overrides,
        before_submit=before_submit,
        on_submit=on_submit,
    )


async def generate_video(
    *,
    prompt: str,
    duration: int,
    ratio: str,
    model: str,
    region: str,
    output_dir: Path,
    reference_paths: Iterable[Path] = (),
    public_root: Optional[Path] = None,
    public_url_prefix: str = "/api/outputs",
    timeout_seconds: int = 1800,
    cli_backend: str = "auto",
    command_override: Iterable[str] = (),
    env_overrides: Optional[dict[str, str]] = None,
    on_submit: Optional[Callable[[str], Any]] = None,
    on_update: Optional[Callable[[JimengCliTaskUpdate], Any]] = None,
) -> JimengCliResult:
    reference_paths = tuple(reference_paths)
    validate_generation_request(model, bool(reference_paths))
    selected_backend = (cli_backend or "auto").strip().lower()
    configured_command = list(command_override)
    effective_backend = resolve_effective_backend(
        task_type="multimodal2video" if reference_paths else "text2video",
        cli_backend=selected_backend,
        command_override=configured_command,
        env_overrides=env_overrides,
    )
    if effective_backend == "dreamina":
        return await generate_video_with_dreamina(
            prompt=prompt,
            duration=duration,
            ratio=ratio,
            model=model,
            output_dir=output_dir,
            reference_paths=reference_paths,
            public_root=public_root,
            public_url_prefix=public_url_prefix,
            timeout_seconds=timeout_seconds,
            command_override=configured_command if selected_backend != "legacy" else [],
            env_overrides=env_overrides,
            on_submit=on_submit,
            on_update=on_update,
        )

    return await _generate_video_legacy(
        prompt=prompt,
        duration=duration,
        ratio=ratio,
        model=model,
        region=region,
        output_dir=output_dir,
        reference_paths=reference_paths,
        public_root=public_root,
        public_url_prefix=public_url_prefix,
        timeout_seconds=timeout_seconds,
        command_override=configured_command,
        env_overrides=env_overrides,
        on_submit=on_submit,
    )


async def _generate_video_legacy(
    *,
    prompt: str,
    duration: int,
    ratio: str,
    model: str,
    region: str,
    output_dir: Path,
    reference_paths: Iterable[Path] = (),
    public_root: Optional[Path] = None,
    public_url_prefix: str = "/api/outputs",
    timeout_seconds: int = 1800,
    command_override: Iterable[str] = (),
    env_overrides: Optional[dict[str, str]] = None,
    before_submit: Optional[Callable[[], Awaitable[None]]] = None,
    on_submit: Optional[Callable[[str], Any]] = None,
) -> JimengCliResult:
    configured_command = list(command_override)
    command = configured_command or resolve_legacy_cli_command()
    if not command:
        raise JimengCliError("未找到内置即梦 CLI，请先安装项目依赖")

    references = [Path(path).resolve() for path in reference_paths]
    missing_references = [str(path) for path in references if not path.is_file()]
    if missing_references:
        raise JimengCliError("参考图片文件不存在，无法提交即梦任务")

    validate_generation_request(model, bool(references))
    mode = "omni_reference" if references else "text_to_video"
    output_dir.mkdir(parents=True, exist_ok=True)
    cache_root = reference_image_cache_root()
    with tempfile.TemporaryDirectory(prefix="submission-", dir=cache_root) as cache_name:
        if references:
            references = await prepare_reference_images(references, Path(cache_name))

        arguments = [
            *command,
            "video",
            "generate",
            "--mode",
            mode,
            "--model",
            legacy_cli_model_id(model),
            "--region",
            region,
            "--prompt",
            prompt,
            "--ratio",
            ratio,
            "--resolution",
            "720p",
            "--duration",
            str(max(4, min(duration, 15))),
            "--wait",
            "--json",
            "--output-dir",
            str(output_dir.resolve()),
        ]
        for reference in references:
            arguments.extend(["--image-file", str(reference)])

        creation_flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        refreshed_model_cache = False
        if before_submit:
            await before_submit()
        while True:
            process = await asyncio.create_subprocess_exec(
                *arguments,
                cwd=str(cli_working_directory()),
                env=build_process_env(env_overrides),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                creationflags=creation_flags,
            )

            try:
                stdout, stderr = await communicate_cli_process(process, timeout_seconds, capture_receipt=True)
            except (CliCommunicationError, CliProcessCancelled) as exc:
                await _interrupted_submission(exc, on_submit)

            stdout_text = stdout.decode("utf-8", errors="replace")
            stderr_text = stderr.decode("utf-8", errors="replace")
            if process.returncode == 0:
                break

            await _preserve_failed_command_receipt(stdout_text, on_submit, stderr=stderr_text)
            detail = cli_error_detail(stdout_text, stderr_text)
            if is_compliance_confirmation_required(detail):
                raise JimengCliComplianceConfirmationRequired(detail)
            if is_concurrency_limit_message(detail):
                raise JimengCliConcurrencyLimited(detail)
            if not refreshed_model_cache and is_model_capability_cache_miss(detail):
                refreshed_model_cache = True
                try:
                    await run_cli_json(
                        [*command, "models", "refresh", "--json"],
                        timeout_seconds=min(max(timeout_seconds, 30), 90),
                        env_overrides=env_overrides,
                    )
                except JimengCliError as exc:
                    raise JimengCliError(
                        f"即梦账号模型能力刷新失败，请稍后重试：{str(exc)[:300]}"
                    ) from exc
                continue
            if _submission_response_lost(detail):
                raise JimengCliSubmissionUncertain("即梦提交响应不确定，已停止自动重试", detail=detail)
            friendly_detail = friendly_generation_failure_detail(detail)
            raise JimengCliError(
                f"即梦 CLI 生成失败：{friendly_detail}",
                detail="\n".join(part for part in (stdout_text, stderr_text) if part.strip()),
            )

        try:
            result = _generation_reply(stdout_text, stderr_text)
            if not isinstance(result, dict):
                raise JimengCliError("即梦 CLI 未返回 JSON object")
        except JimengCliError as exc:
            await _preserve_failed_command_receipt(exc.detail or "", on_submit)
            raise JimengCliSubmissionUncertain("即梦提交响应无法解析，已停止自动重试", detail=str(exc)) from exc
        submit_id = find_submit_id(result, submission=True)
        if submit_id and on_submit:
            callback_result = on_submit(submit_id)
            if inspect.isawaitable(callback_result):
                await callback_result
        concurrency_detail = find_concurrency_limit_detail(result)
        if concurrency_detail:
            if submit_id:
                raise JimengCliTaskPending(submit_id, detail="并发受限但已取得任务编号，将继续查询原任务")
            raise JimengCliConcurrencyLimited(concurrency_detail)
        status = find_generation_status(result)
        if result.get("ret") not in (None, 0, "0") and submit_id:
            raise JimengCliTaskPending(submit_id, detail="接口返回错误，将继续查询原任务")
        if status in {"fail", "failed", "error"} or result.get("ret") not in (None, 0, "0"):
            raise JimengCliGenerationFailed(
                submit_id=submit_id, reason=find_generation_failure_reason(result) or "", result=result,
            )
        if status not in {None, "success", "done", "completed"}:
            if submit_id:
                raise JimengCliTaskPending(submit_id, status=status)
            raise JimengCliSubmissionUncertain("即梦未返回任务编号或明确结果，已停止自动重试")
        files = await run_blocking(
            "generation_media_check", _verified_downloads, result, output_dir.resolve(), "video", submit_id,
        )
        video_url = next(iter(find_media_urls(result, "video")), None)
        if not video_url and public_root:
            for file_name in files:
                video_url = file_to_public_url(Path(file_name), public_root, public_url_prefix)
                if video_url:
                    break

        if not video_url:
            if submit_id:
                raise JimengCliTaskPending(submit_id, detail="即梦尚未返回成片，将继续查询原任务")
            raise JimengCliSubmissionUncertain("即梦未返回任务编号或成片，已停止自动重试")
        return JimengCliResult(
            video_url=video_url,
            files=files,
            submit_id=submit_id,
            media_urls=[video_url],
        )
