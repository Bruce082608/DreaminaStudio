"""jimeng-novel (即梦短剧 CLI) provider.

The official ``dreamina`` CLI is no longer iterated; new Jimeng models and
features (Seedream 5.5, Seedance 2.5 Flash / sample mode, video upscale) only
ship in ``jimeng-novel``. This module drives that CLI on the same Jimeng
account pool: every pool account keeps its own ``jimeng-novel`` login inside
its isolated HOME and owns one canvas ("project") that holds the generation
nodes.

Flow for one shot (verified against jimeng-novel 1.0.6 on 2026-11-14):

1. ``node create --key ds/<run>/<scene>-a<attempt>`` saves the configuration
   (uploads local references) without charging anything. The node reference is
   persisted on the shot *before* anything is submitted.
2. Consume the saved node's one-time permission, then submit with
   ``node run --key ...``. After a crash or uncertain submission, continue
   querying the same node even if a stale result reports it as ready.
3. ``node result --key ... --wait N --out <dir>/`` polls, settles the credits
   and downloads the media.

All commands print one JSON envelope ``{status, data, error, context}`` on
stdout (``-j``); ``status`` is ``success`` / ``running`` / ``error`` and the
exit code is non-zero only for ``error``.
"""
import asyncio
import json
import logging
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

try:
    from . import app_config
    from .app_config import get_state_store
    from .cli_json import generation_objects
    from .dreamina_capabilities import (
        NOVEL_DRAFT_FINAL_MODELS,
        NOVEL_PROVIDER,
        novel_model_key,
        task_media_kind,
    )
    from .generation_errors import failure_kind
    from .jimeng_cli import (
        CliCommunicationError,
        CliProcessCancelled,
        JimengCliResult,
        JimengCliSubmissionUncertain,
        JimengCliTaskUpdate,
        build_process_env,
        communicate_cli_process,
        media_extensions,
    )
    from .provider_errors import ExternalProviderBusy, ExternalProviderError, ExternalTaskPending
    from .media_probe import is_mp4
    from .performance import run_blocking
    from .schemas import NovelImagePart, NovelNodeReceipt
    from .state_store import RecordNotFoundError, StateStore
except ImportError:  # pragma: no cover - flat layout fallback
    import app_config
    from app_config import get_state_store
    from cli_json import generation_objects
    from dreamina_capabilities import (
        NOVEL_DRAFT_FINAL_MODELS,
        NOVEL_PROVIDER,
        novel_model_key,
        task_media_kind,
    )
    from generation_errors import failure_kind
    from jimeng_cli import (
        CliCommunicationError,
        CliProcessCancelled,
        JimengCliResult,
        JimengCliSubmissionUncertain,
        JimengCliTaskUpdate,
        build_process_env,
        communicate_cli_process,
        media_extensions,
    )
    from provider_errors import ExternalProviderBusy, ExternalProviderError, ExternalTaskPending
    from media_probe import is_mp4
    from performance import run_blocking
    from schemas import NovelImagePart, NovelNodeReceipt
    from state_store import RecordNotFoundError, StateStore

logger = logging.getLogger("dreamina_backend")

LANE_ACCOUNT_PREFIX = "novel:"
TASK_REF_PREFIX = "novel:"
UPSCALE_REF_PREFIX = "novel-upscale:"
ACCOUNT_PAUSE_SECONDS = 600
WINDOWS_OWNER_KEY = "windows_novel_login_owner"
WINDOWS_LOGIN_MESSAGE = (
    "Windows 短剧 CLI 使用系统共享登录。请核对登录归属，将 DREAMINA_NOVEL_WINDOWS_ACCOUNT_ID "
    "设为唯一对应的账号 ID 后重启服务。"
)
# ``--wait`` per polling command. The CLI answers ``running`` (exit 0) when the
# wait expires, so a short wait keeps the shot's status fresh for the UI.
POLL_WAIT_SECONDS = 45
COMMAND_GRACE_SECONDS = 90
NODE_CREATE_TIMEOUT_SECONDS = 900
SHORT_COMMAND_TIMEOUT_SECONDS = 120

NOT_SUBMITTED_STATUSES = {"idle", "ready", "not_submitted"}
RUNNING_STATUSES = {"submitted", "submitting", "running", "queued", "queueing", "pending", "processing"}
SUCCESS_STATUSES = {"succeeded", "success", "completed", "done"}
FAILED_STATUSES = {"failed", "fail", "error", "cancelled", "canceled", "rejected", "expired"}

LOGIN_EXPIRED_MARKERS = ("登录态已失效", "请执行 login", "未登录", "not logged in", "invalid_credentials")
CREDIT_MARKERS = ("积分不足", "余额不足", "积分余额", "insufficient", "not enough credit", "purchase_credit")
MEMBERSHIP_MARKERS = ("会员", "权益", "无权限", "没有权限", "permission", "not available for")
CONTENT_MARKERS = (
    "审核", "敏感", "违规", "不合规", "不符合", "安全", "版权", "肖像", "真人",
    "sensitive", "moderation", "policy", "risk", "tns", "ipblock", "violat",
)
BUSY_MARKERS = ("并发", "排队", "繁忙", "稍后重试", "稍后再试", "限流", "concurren", "too many", "rate limit", "busy")
CANVAS_PIPE_CLOSED = "canvas runtime pipe closed"
UNKNOWN_COMMAND_OUTCOME_MARKERS = (CANVAS_PIPE_CLOSED, "outcome may be unknown", "do not resubmit generation")

_account_pauses: Dict[str, float] = {}
_lane_state: Dict[str, Any] = {"lastError": None, "lastErrorAt": None}
_project_locks: Dict[str, asyncio.Lock] = {}


# ---------------------------------------------------------------------------
# CLI discovery and account mapping
# ---------------------------------------------------------------------------

def resolve_novel_command() -> Optional[List[str]]:
    """Executable of the official jimeng-novel CLI, or None when not installed."""
    configured = os.getenv("JIMENG_NOVEL_CLI", "").strip()
    if configured:
        candidate = Path(configured).expanduser()
        return [str(candidate)] if candidate.is_file() else None
    located = shutil.which("jimeng-novel")
    return [located] if located else None


def novel_cli_available() -> bool:
    return resolve_novel_command() is not None


def lane_account_id(account_id: str) -> str:
    """Scheduler account id of one pool account on the jimeng-novel lane."""
    return f"{LANE_ACCOUNT_PREFIX}{account_id}"


def pool_account_id(lane_or_pool_id: Optional[str]) -> str:
    value = (lane_or_pool_id or "").strip()
    return value[len(LANE_ACCOUNT_PREFIX):] if value.startswith(LANE_ACCOUNT_PREFIX) else value


def novel_account_env(home_dir: Path, base_env: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """Environment that pins one account's jimeng-novel state to its own HOME.

    Without a desktop keyring (the backend container has none) the CLI keeps
    its login under ``$XDG_DATA_HOME/dreamina_novel_cli`` and its task records
    under ``$XDG_CONFIG_HOME``; both are set explicitly so accounts never share
    a login even when the container defines these variables globally.
    """
    home = Path(home_dir)
    env = dict(base_env or {})
    env.update(
        {
            "HOME": str(home),
            "USERPROFILE": str(home),
            "XDG_CONFIG_HOME": str(home / ".config"),
            "XDG_DATA_HOME": str(home / ".local" / "share"),
            "JIMENG_NOVEL_FORMAT": "json",
            "JIMENG_NOVEL_DISABLE_TELEMETRY": "1",
        }
    )
    return env


def novel_work_directory(home_dir: Path) -> Path:
    """Working directory for CLI calls; never bound to a canvas (no ``init``)."""
    directory = Path(home_dir) / "novel-work"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def _account_record(account_id: str) -> Optional[Dict[str, Any]]:
    try:
        return get_state_store().get_jimeng_account(pool_account_id(account_id))
    except RecordNotFoundError:
        return None


def bind_windows_login(
    store: StateStore, records: Sequence[Dict[str, Any]], connection: sqlite3.Connection,
) -> Optional[str]:
    """A Windows credential can be visible under every HOME. Never guess between slots."""
    if not app_config.NOVEL_NATIVE_WINDOWS:
        return None
    slots = {record["id"] for record in records}
    previous = store.get_metadata(WINDOWS_OWNER_KEY, connection=connection)
    owner = (previous or {}).get("accountId", "")
    selected = os.getenv("DREAMINA_NOVEL_WINDOWS_ACCOUNT_ID", "").strip()
    if selected:
        if selected not in slots:
            logger.warning("Unknown Windows novel login owner. The novel lane will remain closed.")
            return ""
        if owner and selected != owner:
            lane = lane_account_id(owner)
            if store.has_unsettled_account_orders(lane, connection=connection):
                logger.warning("Outstanding novel receipts prevent a Windows login change.")
                return ""
        owner = selected
    elif previous is None and len(slots) == 1:
        owner = next(iter(slots))
    # Retain even a removed or ambiguous binding. Deletion or a restart must
    # not make another slot the implicit owner of the same system credential.
    if previous != {"accountId": owner}:
        store.set_metadata(WINDOWS_OWNER_KEY, {"accountId": owner}, connection=connection)
    return owner


def login_allowed(account_id: str, *, store: Optional[StateStore] = None) -> bool:
    if not app_config.NOVEL_NATIVE_WINDOWS:
        return True
    store = store or get_state_store()
    owner = store.windows_novel_owner
    if owner is None:
        # Command-line tools can inspect the catalog without starting ASGI.
        selected = os.getenv("DREAMINA_NOVEL_WINDOWS_ACCOUNT_ID", "").strip()
        if selected and selected != account_id:
            return False
        previous = store.get_metadata(WINDOWS_OWNER_KEY)
        if previous is None:
            records = store.list_jimeng_accounts()
            return len(records) == 1 and records[0]["id"] == account_id
        owner = previous.get("accountId")
    return bool(owner and owner == account_id)


def account_ready(record: Optional[Dict[str, Any]], *, store: Optional[StateStore] = None) -> bool:
    return bool(
        record
        and record.get("enabled", True)
        and record.get("novelLoginState") == "logged_in"
        and login_allowed(record["id"], store=store)
    )


def record_available(record: Optional[Dict[str, Any]], *, store: Optional[StateStore] = None) -> bool:
    """Whether the account behind ``record`` can take new jimeng-novel work."""
    if not record or not novel_cli_available():
        return False
    if _account_pauses.get(str(record.get("id") or ""), 0.0) > time.time():
        return False
    return account_ready(record, store=store)


def is_lane_account_available(account_id: str) -> bool:
    """Whether one pool account can take new jimeng-novel work right now."""
    return record_available(_account_record(pool_account_id(account_id)))


_ready_cache: Dict[str, Any] = {"at": 0.0, "value": False}
READY_CACHE_SECONDS = 2.0


def has_ready_account() -> bool:
    """Whether any enabled account is signed in to jimeng-novel.

    Asked once per model when the model list is published, so the answer is
    kept for a couple of seconds instead of reading the accounts every time.
    """
    now = time.monotonic()
    if now - float(_ready_cache["at"]) < READY_CACHE_SECONDS:
        return bool(_ready_cache["value"])
    value = False
    if novel_cli_available():
        try:
            value = any(account_ready(record) for record in get_state_store().list_jimeng_accounts())
        except Exception:  # pragma: no cover - defensive: status must never raise
            logger.exception("Could not list Jimeng accounts for the jimeng-novel lane")
    _ready_cache.update(at=now, value=value)
    return value


def reset_ready_cache() -> None:
    _ready_cache.update(at=0.0, value=False)


def novel_lane_status() -> Dict[str, Any]:
    now = time.time()
    try:
        records = get_state_store().list_jimeng_accounts()
    except Exception:  # pragma: no cover - defensive
        records = []
    ready = [record["id"] for record in records if account_ready(record)]
    paused = {
        account_id: until
        for account_id, until in _account_pauses.items()
        if until > now
    }
    return {
        "cliAvailable": novel_cli_available(),
        "configured": bool(ready),
        "readyAccounts": len(ready),
        "totalAccounts": len(records),
        "pausedAccounts": sorted(paused),
        "pausedUntil": max(paused.values(), default=0.0),
        "paused": bool(ready) and all(account_id in paused for account_id in ready),
        "accountConcurrency": app_config.NOVEL_ACCOUNT_CONCURRENCY,
        "lastError": _lane_state.get("lastError"),
        "lastErrorAt": _lane_state.get("lastErrorAt"),
    }


def _record_lane_error(message: str) -> None:
    _lane_state["lastError"] = (message or "")[:500]
    _lane_state["lastErrorAt"] = time.time()


def _notify_admins(event_key: str, title: str, message: str) -> None:
    try:
        try:
            from .notification_service import notify_admins_provider_alert
        except ImportError:  # pragma: no cover
            from notification_service import notify_admins_provider_alert
        notify_admins_provider_alert(event_key, title, message)
    except Exception:  # pragma: no cover - alerts are best effort
        logger.exception("Could not send the jimeng-novel provider alert")


def _provider_health():
    try:
        from . import provider_health
    except ImportError:  # pragma: no cover
        import provider_health
    return provider_health


def pause_account(account_id: str, code: str, message: str) -> None:
    """Stop dispatching to one account after an account-level rejection."""
    pool_id = pool_account_id(account_id)
    already_paused = _account_pauses.get(pool_id, 0.0) > time.time()
    _account_pauses[pool_id] = time.time() + ACCOUNT_PAUSE_SECONDS
    _record_lane_error(f"{pool_id} {code}: {message}")
    logger.error("jimeng-novel account %s paused for %ss: %s %s", pool_id, ACCOUNT_PAUSE_SECONDS, code, message)
    health = _provider_health()
    newly_locked = health.lock(f"{NOVEL_PROVIDER}:{pool_id}", message or code, code)
    if already_paused or not newly_locked:
        return
    window = int(time.time() // ACCOUNT_PAUSE_SECONDS)
    _notify_admins(
        f"provider:novel:paused:{pool_id}:{window}",
        "即梦短剧 CLI 账号已锁定",
        f"账号 {pool_id} 返回账户类错误 {code}（{message[:120]}）。没有其他可用账号时，相关模型会对用户锁定。"
        f"请检查该即梦账号的积分余额；充值后会自动恢复，也可以{health.RECOVERY_HINT}",
    )


def resume_account(account_id: str) -> None:
    pool_id = pool_account_id(account_id)
    _account_pauses.pop(pool_id, None)
    _provider_health().unlock(f"{NOVEL_PROVIDER}:{pool_id}")


def mark_login_expired(account_id: str, detail: str) -> None:
    pool_id = pool_account_id(account_id)
    _record_lane_error(f"{pool_id} login expired: {detail}")
    try:
        get_state_store().update_jimeng_account(
            pool_id,
            {"novelLoginState": "expired", "novelLastError": "即梦短剧 CLI 登录已失效，请重新授权"},
        )
    except RecordNotFoundError:
        return
    logger.error("jimeng-novel login of account %s expired: %s", pool_id, detail[:200])
    _notify_admins(
        f"provider:novel:login-expired:{pool_id}:{int(time.time() // 3600)}",
        "即梦短剧 CLI 登录已失效",
        f"账号 {pool_id} 的即梦短剧 CLI 登录已失效，请在后台【即梦账号】页重新完成「短剧 CLI 授权」。",
    )


# ---------------------------------------------------------------------------
# Envelope
# ---------------------------------------------------------------------------

@dataclass
class NovelEnvelope:
    returncode: int
    payload: Optional[Dict[str, Any]]
    stdout: str
    stderr: str
    interrupted: bool = False
    cancelled: bool = False
    conflicting: bool = False

    @property
    def status(self) -> str:
        return str((self.payload or {}).get("status") or "").lower()

    @property
    def data(self) -> Dict[str, Any]:
        data = (self.payload or {}).get("data")
        return data if isinstance(data, dict) else {}

    @property
    def error(self) -> Dict[str, Any]:
        error = (self.payload or {}).get("error")
        return error if isinstance(error, dict) else {}

    @property
    def items(self) -> List[Dict[str, Any]]:
        items = self.data.get("items")
        return [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []

    def raw_detail(self) -> str:
        text = self.stdout.strip() or self.stderr.strip()
        return text[:2000]


def parse_envelope(stdout_text: str) -> Optional[Dict[str, Any]]:
    """The JSON envelope printed on stdout (tolerates leading/trailing noise)."""
    text = (stdout_text or "").strip()
    if not text:
        return None
    try:
        parsed = json.loads(text)
    except ValueError:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            return None
        try:
            parsed = json.loads(text[start:end + 1])
        except ValueError:
            return None
    return parsed if isinstance(parsed, dict) else None


async def run_novel(
    arguments: Sequence[str],
    *,
    env: Dict[str, str],
    cwd: Path,
    timeout_seconds: float = SHORT_COMMAND_TIMEOUT_SECONDS,
    json_output: bool = True,
) -> NovelEnvelope:
    command = resolve_novel_command()
    if not command:
        raise ExternalProviderError(
            "服务器未安装即梦短剧 CLI（jimeng-novel），请联系管理员",
            code="CliMissing",
        )
    full_command = [*command, *arguments]
    if json_output:
        full_command += ["-j", "--full"]
    creation_flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    process = await asyncio.create_subprocess_exec(
        *full_command,
        cwd=str(cwd),
        env=build_process_env(env),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        creationflags=creation_flags,
    )
    paid = tuple(arguments[:2]) == ("node", "run") or tuple(arguments[:1]) == ("upscale",)
    try:
        stdout, stderr = await communicate_cli_process(
            process, max(float(timeout_seconds), 1.0), capture_receipt=paid,
        )
    except (CliCommunicationError, CliProcessCancelled) as exc:
        if paid and (exc.stdout or exc.stderr):
            return _paid_envelope(-1, exc.stdout, exc.stderr, interrupted=True,
                                  cancelled=isinstance(exc, CliProcessCancelled))
        if isinstance(exc, CliProcessCancelled):
            raise
        command_name = " ".join(arguments[:2] if tuple(arguments[:1]) == ("node",) else arguments[:1])
        raise NovelCommandTimeout(f"jimeng-novel {command_name} 超时或响应中断") from exc
    stdout_text = stdout.decode("utf-8", errors="replace")
    stderr_text = stderr.decode("utf-8", errors="replace")
    if paid:
        return _paid_envelope(process.returncode or 0, stdout_text, stderr_text)
    if tuple(arguments[:2]) == ("node", "result"):
        # Applying json.loads here would silently replace a duplicate thread,
        # run or status field before checking the original paid receipt.
        reply = _paid_envelope(process.returncode or 0, stdout_text, stderr_text)
        if reply.interrupted or reply.conflicting:
            # Diagnostics alone cannot authorize a terminal state or identify
            # a reusable final node. Leave the original receipt unchanged.
            return NovelEnvelope(-1, None, "", "", conflicting=True)
        return reply
    return NovelEnvelope(process.returncode or 0, parse_envelope(stdout_text), stdout_text, stderr_text)


class NovelCommandTimeout(RuntimeError):
    """The local CLI process did not finish in time (nothing is known upstream)."""


class NovelVideoEditParametersRequired(ExternalProviderError):
    """A finished node rejected fixed dimensions and settled without a charge."""

    counts_as_account_failure = False
    cooldown_account = False


# ---------------------------------------------------------------------------
# Error mapping
# ---------------------------------------------------------------------------

def _contains(text: str, markers: Iterable[str]) -> bool:
    lowered = (text or "").lower()
    return any(marker.lower() in lowered for marker in markers)


def is_login_expired(code: str, message: str) -> bool:
    return code == "AUTH_FAILED" or _contains(message, LOGIN_EXPIRED_MARKERS)


def classify_rejection(
    code: str,
    message: str,
    *,
    account_id: str,
    task_ref: Optional[str] = None,
    result: Any = None,
    finished: bool = False,
) -> Exception:
    """Map a clear upstream refusal / failure onto the shared provider errors.

    ``finished`` marks a generation that ended as failed (as opposed to a
    submission that was refused before it was accepted).
    """
    reason = f"{code}: {message}".strip(": ")
    if _contains(message, CREDIT_MARKERS):
        pause_account(account_id, code or "InsufficientCredit", message)
        return ExternalProviderError(
            "即梦生成服务暂不可用（生成账号积分不足），请联系管理员",
            reason=reason, code=code, submit_id=task_ref, result=result,
        )
    if _contains(message, CONTENT_MARKERS):
        text = "生成结果未通过即梦内容审核，请调整提示词或参考素材" if finished else (
            "输入内容未通过即梦内容审核，请调整提示词或参考素材"
        )
        return ExternalProviderError(text, reason=reason, code=code, submit_id=task_ref, result=result)
    if _contains(message, MEMBERSHIP_MARKERS):
        # Concerns this model only: the failure handler locks the model, the
        # account keeps working for the others.
        _record_lane_error(reason)
        return ExternalProviderError(
            "即梦生成账号的会员权益不支持该模型，请联系管理员或更换模型",
            reason=reason, code=code, submit_id=task_ref, result=result,
        )
    if _contains(message, BUSY_MARKERS):
        _record_lane_error(reason)
        if finished:
            error = ExternalProviderError(
                "即梦服务繁忙，未能完成生成，请稍后重试",
                reason=reason, code=code, submit_id=task_ref, result=result,
                retryable=True, retry_delay_seconds=20.0,
            )
            error.clear_external_task = True
            return error
        return ExternalProviderBusy("即梦服务繁忙，任务已回到站内排队", detail=reason, retry_delay_seconds=20.0)
    if code == "INVALID_ARGUMENT":
        return ExternalProviderError(
            f"即梦参数校验未通过：{message or code}",
            reason=reason, code=code, submit_id=task_ref, result=result,
        )
    label = "即梦生成失败" if finished else "即梦拒绝了本次提交"
    return ExternalProviderError(
        f"{label}：{message or code or '未提供具体原因'}",
        reason=reason, code=code, submit_id=task_ref, result=result,
    )


def _raise_login_expired(account_id: str, detail: str, submitted_task_ref: Optional[str]) -> None:
    """The account's login is gone.

    A task that may already be generating must stay bound to its node (the
    account is taken out of rotation until an administrator signs in again,
    then the same node is queried); anything else simply returns to the queue
    for another account.
    """
    mark_login_expired(account_id, detail)
    if submitted_task_ref:
        raise ExternalTaskPending(
            submitted_task_ref, "即梦短剧 CLI 登录已失效，重新授权后将继续查询原任务", detail=detail[:300],
        )
    raise ExternalProviderBusy("即梦短剧 CLI 登录已失效，任务已回到站内排队", detail=detail, retry_delay_seconds=5.0)


def raise_for_error(
    envelope: NovelEnvelope,
    *,
    account_id: str,
    task_ref: Optional[str] = None,
    submitted: bool = False,
    creating_node: bool = False,
) -> None:
    """Raise the mapped exception for an ``error`` envelope; no-op otherwise.

    ``submitted`` tells whether a generation may already be running upstream:
    in that case transient / unknown errors must keep the task reference and
    query the same node again instead of creating a second paid generation.
    ``creating_node`` is only set for the non-billing node creation command.
    """
    if envelope.payload is None:
        detail = envelope.raw_detail() or f"exit code {envelope.returncode}"
        if is_login_expired("", detail):
            _raise_login_expired(account_id, detail, task_ref if submitted else None)
        if submitted and task_ref:
            raise ExternalTaskPending(task_ref, "即梦任务状态查询暂时异常，将继续查询原任务", detail=detail[:300])
        raise ExternalProviderError(
            "即梦短剧 CLI 返回了无法识别的结果，稍后自动重试",
            reason=detail, code="UnparseableOutput", submit_id=task_ref,
            retryable=True, retry_delay_seconds=15.0,
        )
    if envelope.status != "error" and not envelope.error:
        return
    error = envelope.error
    code = str(error.get("code") or "").strip()
    message = str(error.get("message") or "").strip()
    hint = str(error.get("hint") or "").strip()
    detail = f"{code}: {message}".strip(": ")
    if is_login_expired(code, f"{message} {hint}"):
        _raise_login_expired(account_id, detail, task_ref if submitted else None)
    uncertain_command = code == "COMMAND_FAILED" and _contains(message, UNKNOWN_COMMAND_OUTCOME_MARKERS)
    if code == "SUBMISSION_UNKNOWN" or error.get("submitted") is True or (task_ref and uncertain_command):
        if task_ref:
            raise ExternalTaskPending(task_ref, "即梦提交结果待确认，将继续查询原任务", detail=detail[:300])
        raise ExternalProviderError(
            "即梦提交结果不确定，稍后自动核对", reason=detail, code=code,
            retryable=True, retry_delay_seconds=15.0,
        )
    if creating_node and uncertain_command:
        # node create saves configuration only. Retrying here cannot resubmit a paid generation.
        public_message = "即梦画布运行暂时中断" if CANVAS_PIPE_CLOSED in message.lower() else "即梦画布节点创建超时"
        raise ExternalProviderError(
            public_message, reason=detail, code=code, result=envelope.payload,
            retryable=True, retry_delay_seconds=15.0,
        )
    if code in {"RESULT_READ_FAILED", "DOWNLOAD_FAILED", "SAVE_UNCONFIRMED", "REVISION_CONFLICT"} or error.get("retryable") is True:
        if task_ref and (submitted or code in {"RESULT_READ_FAILED", "DOWNLOAD_FAILED"}):
            raise ExternalTaskPending(task_ref, "即梦任务结果暂时读取失败，将继续查询原任务", detail=detail[:300])
        raise ExternalProviderError(
            "即梦服务暂时异常，稍后自动重试", reason=detail, code=code, submit_id=task_ref,
            result=envelope.payload, retryable=True, retry_delay_seconds=15.0,
        )
    if code in {"SUBMIT_REJECTED", "GENERATION_TOOL_FAILED", "INVALID_ARGUMENT"}:
        raise classify_rejection(
            code, message, account_id=account_id, task_ref=task_ref, result=envelope.payload,
            finished=code == "GENERATION_TOOL_FAILED",
        )
    if code == "TARGET_NOT_FOUND":
        raise ExternalProviderError(
            "即梦画布节点不存在或已被清理", reason=detail, code=code,
            submit_id=task_ref, result=envelope.payload,
        )
    if submitted and task_ref:
        raise ExternalTaskPending(task_ref, "即梦任务状态查询暂时异常，将继续查询原任务", detail=detail[:300])
    raise ExternalProviderError(
        f"即梦短剧 CLI 执行失败：{message or code or '未知错误'}",
        reason=detail, code=code, submit_id=task_ref, result=envelope.payload,
    )


# ---------------------------------------------------------------------------
# Task references and node arguments
# ---------------------------------------------------------------------------

def encode_task_ref(project_id: str, key: str) -> str:
    return f"{TASK_REF_PREFIX}{project_id}:{key}"


def decode_task_ref(value: Optional[str]) -> Optional[Tuple[str, str]]:
    text = (value or "").strip()
    if not text.startswith(TASK_REF_PREFIX) or text.startswith(UPSCALE_REF_PREFIX):
        return None
    project_id, separator, key = text[len(TASK_REF_PREFIX):].partition(":")
    if not separator or not project_id or not key:
        return None
    return project_id, key


def _safe_segment(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "-", str(value or "")).strip("-")[:80] or "x"


def node_key(run_id: str, scene_id: str, attempt: int, *, image_number: Optional[int] = None) -> str:
    """Deterministic node key: the same attempt always maps to the same node."""
    scene_segment = _safe_segment(scene_id)
    if image_number is not None:
        scene_segment += f"-image-{image_number}"
    return f"ds/{_safe_segment(run_id)}/{scene_segment}-a{max(int(attempt or 1), 1)}"


def image_part_number(task_ref: Optional[str]) -> Optional[int]:
    decoded = decode_task_ref(task_ref)
    match = re.search(r"-image-(\d+)-a\d+$", decoded[1]) if decoded else None
    return int(match.group(1)) if match else None


def novel_resolution(resolution: str, media_kind: str) -> str:
    """CLI spelling: videos ``720p`` / ``4k``, images ``1.5K`` / ``2K``."""
    value = (resolution or "").strip()
    return value.upper() if media_kind == "image" else value.lower()


def novel_prompt(prompt: str, alias_count: int, image_labels: Iterable[str] = ()) -> str:
    """Bind the site's ``@image_file_N`` slots to ``--ref 图片N=...`` aliases."""
    def replace(match: "re.Match[str]") -> str:
        index = int(match.group(1))
        return f"{{{{图片{index}}}}}" if 1 <= index <= alias_count else f"图片{index}"

    text = re.sub(r"@image_file_(\d+)", replace, prompt or "").strip()
    labels = [label for label in image_labels if label][:alias_count]
    if labels:
        mapping = "、".join(f"{label}={{{{图片{index}}}}}" for index, label in enumerate(labels, start=1))
        text = f"参考素材对应关系：{mapping}。{text}"
    elif alias_count:
        # Image-to-image nodes have no role labels. Give their --ref aliases
        # explicit bindings too, without duplicating existing inline markers.
        aliases = [f"{{{{图片{index}}}}}" for index in range(1, alias_count + 1)]
        missing = [alias for alias in aliases if alias not in text]
        if missing:
            text = f"参考图：{'、'.join(missing)}。{text}"
    return text


def _check_saved_references(envelope: NovelEnvelope, arguments: Sequence[str]) -> None:
    """Check the saved canvas configuration before the paid node run."""
    expected = [value.partition("=")[0] for flag, value in zip(arguments, arguments[1:]) if flag == "--ref"]
    if not expected:
        return
    config = envelope.data.get("config")
    generation = config.get("generation") if isinstance(config, dict) else None
    if not isinstance(generation, dict) and not any(name.startswith("图片") for name in expected):
        logger.info("Novel node did not echo a generation config for %d references.", len(expected))
        return
    # Never run a paid image-reference job when the saved node cannot be verified.
    saved = (generation.get("references") or []) if isinstance(generation, dict) else []
    actual = [item["name"] for item in saved
              if isinstance(item, dict) and isinstance(item.get("name"), str) and item.get("ref")]
    if len(actual) != len(expected) or set(actual) != set(expected):
        raise ExternalProviderError(
            f"即梦画布参考素材与任务不符（预期 {len(expected)} 个，已保存 {len(actual)} 个），未提交生成",
            code="ReferenceMismatch", retryable=True, retry_delay_seconds=10.0,
        )


def build_node_arguments(
    *,
    task_type: str,
    model: str,
    prompt: str,
    ratio: str = "",
    resolution: str = "",
    duration: Optional[int] = None,
    generate_num: int = 1,
    image_paths: Iterable[Path] = (),
    video_paths: Iterable[Path] = (),
    audio_paths: Iterable[Path] = (),
    image_labels: Iterable[str] = (),
    source_edit: bool = False,
) -> List[str]:
    """``node create`` arguments after ``--project-id`` / ``--key``."""
    images = [Path(path) for path in image_paths]
    videos = [Path(path) for path in video_paths]
    audios = [Path(path) for path in audio_paths]
    if source_edit and (task_type != "multimodal2video" or not videos):
        raise ExternalProviderError("视频编辑需要上传待编辑的视频", code="MissingReference")
    media_kind = task_media_kind(task_type)
    arguments = ["--type", media_kind, "--model", novel_model_key(model)]
    alias_count = 0
    references: List[str] = []
    if task_type == "image2video":
        if len(images) != 1:
            raise ExternalProviderError("图生视频需要 1 张首帧图片", code="InvalidReferences")
        references += ["--first-frame", f"file:{images[0]}"]
    elif task_type == "frames2video":
        if len(images) != 2:
            raise ExternalProviderError("首尾帧需要首帧与尾帧两张图片", code="InvalidReferences")
        references += ["--first-frame", f"file:{images[0]}", "--last-frame", f"file:{images[1]}"]
    elif task_type in {"multimodal2video", "image2image"}:
        if not images and (task_type == "image2image" or not (videos or audios)):
            raise ExternalProviderError("参考素材已失效，请重新上传后生成", code="MissingReference")
        alias_count = len(images)
        for index, path in enumerate(images, start=1):
            references += ["--ref", f"图片{index}=file:{path}"]
        for index, path in enumerate(videos, start=1):
            references += ["--ref", f"视频{index}=file:{path}"]
        for index, path in enumerate(audios, start=1):
            references += ["--ref", f"音频{index}=file:{path}"]
    elif images or videos or audios:
        raise ExternalProviderError("该任务类型不支持参考素材", code="InvalidReferences")
    arguments += ["--prompt", novel_prompt(prompt, alias_count, image_labels if task_type == "multimodal2video" else ())]
    arguments += references
    if source_edit:
        # Auto mode can reapply an output duration even if the node stores -1.
        # Explicit edit mode leaves both fields to the source video.
        arguments += ["--param", "taskType=edit"]
    else:
        if media_kind == "video":
            arguments += ["--param", f"duration={int(duration or 5)}"]
        if ratio:
            arguments += ["--param", f"ratio={ratio}"]
    # Sample models have a fixed 480p output and no resolution parameter.
    if resolution and model not in NOVEL_DRAFT_FINAL_MODELS:
        arguments += ["--param", f"resolution={novel_resolution(resolution, media_kind)}"]
    if media_kind == "image":
        arguments += ["--param", f"count={max(int(generate_num or 1), 1)}"]
    return arguments


# ---------------------------------------------------------------------------
# Account context
# ---------------------------------------------------------------------------

@dataclass
class NovelAccountContext:
    account_id: str          # pool account id
    env: Dict[str, str]
    cwd: Path


def account_context(account: Any) -> NovelAccountContext:
    """CLI context of a scheduler lane account (``novel:<pool id>``)."""
    pool_id = pool_account_id(getattr(account, "id", ""))
    record = _account_record(pool_id)
    if not record:
        raise ExternalProviderError("即梦生成账号不存在，请联系管理员", code="AccountMissing")
    if not login_allowed(pool_id):
        raise ExternalProviderError(WINDOWS_LOGIN_MESSAGE, code="LoginOwnerMismatch")
    home_dir = Path(record["homeDir"]).expanduser().resolve()
    home_dir.mkdir(parents=True, exist_ok=True)
    return NovelAccountContext(
        account_id=pool_id,
        env=novel_account_env(home_dir, getattr(account, "env", None)),
        cwd=novel_work_directory(home_dir),
    )


async def ensure_project(context: NovelAccountContext) -> str:
    """The account's canvas for the current month (created on first use)."""
    lock = _project_locks.setdefault(context.account_id, asyncio.Lock())
    async with lock:
        month = time.strftime("%Y-%m")
        record = _account_record(context.account_id) or {}
        project_id = str(record.get("novelProjectId") or "").strip()
        if project_id and record.get("novelProjectMonth") == month:
            return project_id
        envelope = await run_novel(
            ["canvas", "create", "--name", f"DreaminaStudio {month}"],
            env=context.env, cwd=context.cwd,
        )
        raise_for_error(envelope, account_id=context.account_id)
        project_id = str(envelope.data.get("projectId") or "").strip()
        if not project_id:
            raise ExternalProviderError(
                "即梦未返回画布编号，稍后自动重试", reason=envelope.raw_detail(),
                code="MissingProjectId", retryable=True, retry_delay_seconds=15.0,
            )
        get_state_store().update_jimeng_account(
            context.account_id,
            {"novelProjectId": project_id, "novelProjectMonth": month},
        )
        logger.info("jimeng-novel canvas %s created for account %s (%s).", project_id, context.account_id, month)
        return project_id


# ---------------------------------------------------------------------------
# Node generation
# ---------------------------------------------------------------------------

def _item_for_key(envelope: NovelEnvelope, key: str) -> Dict[str, Any]:
    return next((item for item in envelope.items if item.get("key") == key), {})


def _conflicting_node(envelope: NovelEnvelope, project_id: str, key: str) -> bool:
    items = envelope.items
    return (
        len(items) > 1
        or any(
            str(obj.get("projectId") or project_id) != project_id or obj.get("key", key) != key
            for obj in (envelope.data, *items)
        )
    )


def _node_receipt(envelope: NovelEnvelope, task_ref: str) -> Optional[NovelNodeReceipt]:
    """Read the per-generation IDs where present, including partial acknowledgments."""
    if envelope.conflicting:
        return NovelNodeReceipt(taskRef=task_ref, ambiguous=True)
    fields = {}
    parts = (envelope.payload or {}, envelope.data, *envelope.items)
    errors = [part["error"] for part in parts if isinstance(part.get("error"), dict)]
    for part in (*parts, *errors):
        for name in ("threadId", "runId"):
            raw = part.get(name)
            if raw is None or raw == "":
                continue
            if isinstance(raw, bool) or not isinstance(raw, (int, str)):
                return NovelNodeReceipt(taskRef=task_ref, ambiguous=True)
            value = str(raw).strip()
            if not value or fields.setdefault(name, value) != value:
                return NovelNodeReceipt(taskRef=task_ref, ambiguous=True)
    return NovelNodeReceipt(taskRef=task_ref, **fields) if fields else None


def _paid_envelope(
    returncode: int, stdout: str, stderr: str, *, interrupted: bool = False, cancelled: bool = False,
) -> NovelEnvelope:
    """Keep the paid receipt separate from diagnostics, even during cancellation."""
    reply = NovelEnvelope(returncode, None, "" if interrupted else stdout, "" if interrupted else stderr,
                          interrupted=interrupted, cancelled=cancelled)
    try:
        outputs = generation_objects(stdout)
        diagnostics = generation_objects(stderr)
    except ValueError:
        reply.conflicting = True
        return reply
    # Only stdout can authorize a terminal state. An isolated stderr receipt
    # can still identify a pending command, but never prove success or failure.
    for index, part in enumerate([*outputs, *diagnostics]):
        if not isinstance(part, dict):
            continue
        identity = _node_receipt(NovelEnvelope(returncode, part, "", ""), "")
        if not identity and (index >= len(outputs) or "status" not in part):
            continue
        if reply.payload is not None and reply.payload != part:
            reply.conflicting = True
            break
        if reply.payload is None and index >= len(outputs):
            reply.interrupted = True
        reply.payload = part
    return reply


async def _node_result(
    envelope: NovelEnvelope, task_ref: str, *, submitted: bool, shot: Any,
    on_update: Optional[Callable[[JimengCliTaskUpdate], Awaitable[Any]]], reconciling: bool = False,
) -> Dict[str, Any]:
    """Bind both errors and downloaded media to the single requested canvas node."""
    if reconciling and getattr(shot, "externalReconciliationState", None) in {"failed", "expired"}:
        # The administrator stopped recovery while the CLI was writing its
        # private download. Leave it there for TemporaryDirectory to remove.
        raise ExternalTaskPending(task_ref, "后台回收已停止，已丢弃迟到的结果")
    project_id, key = decode_task_ref(task_ref) or ("", "")
    item = _item_for_key(envelope, key)
    if _conflicting_node(envelope, project_id, key) or (envelope.items and not item):
        raise ExternalTaskPending(task_ref, "即梦查询返回了其他画布或节点，将继续查询原任务")
    # CLI 1.0.6 may omit both IDs when polling. Check every ID it does
    # return before trusting an error, promoting a file or updating progress.
    saved = getattr(shot, "novelNodeReceipt", None)
    observed = _node_receipt(envelope, task_ref)
    if (
        (saved and (saved.ambiguous or saved.taskRef != task_ref))
        or (observed and observed.ambiguous)
        or (saved and observed and (
            (saved.threadId and observed.threadId and saved.threadId != observed.threadId)
            or (saved.runId and observed.runId and saved.runId != observed.runId)
        ))
    ):
        raise ExternalTaskPending(task_ref, "即梦节点的生成编号与原回执不符，将继续查询原任务")
    code = envelope.error.get("code")
    if submitted and not reconciling and code in {"TARGET_NOT_FOUND", "INVALID_ARGUMENT", "SUBMIT_REJECTED"}:
        raise ExternalTaskPending(task_ref, "暂时无法查询原画布节点，将保留已有任务编号")
    # The envelope's "success" describes the CLI invocation. Only the
    # requested node can report whether its generation actually succeeded.
    if envelope.payload is not None and not envelope.error and envelope.status != "error" and (
        envelope.returncode or not item.get("status")
        or (envelope.status != "success" and str(item.get("status")).lower() in SUCCESS_STATUSES)
    ):
        raise ExternalTaskPending(task_ref, "即梦未返回原节点的生成状态，将继续查询原任务")
    # An interrupted submission might first expose its IDs during polling.
    # Never adopt a previous generation's terminal IDs on a reused .final node.
    if (
        observed and shot is not None and not envelope.error and not envelope.returncode
        and envelope.status != "error" and str(item.get("status") or "").lower() in RUNNING_STATUSES
    ):
        if saved:
            observed.threadId = observed.threadId or saved.threadId
            observed.runId = observed.runId or saved.runId
        if observed != saved:
            shot.novelPreparedNode = None
            shot.novelNodeReceipt = observed
            if on_update:
                await on_update(JimengCliTaskUpdate(submit_id=task_ref, status="querying"))
    return item


def _item_error(item: Dict[str, Any]) -> Tuple[str, str]:
    error = item.get("error") if isinstance(item.get("error"), dict) else {}
    code = str(error.get("code") or item.get("error_code") or item.get("errorCode") or "").strip()
    message = str(
        error.get("message") or item.get("error_message") or item.get("failReason") or item.get("fail_reason")
        or item.get("message") or item.get("reason") or ""
    ).strip()
    return code, message


def _deducted_credits(payload: Dict[str, Any]) -> Optional[int]:
    credits = payload.get("credits") if isinstance(payload.get("credits"), dict) else {}
    value = credits.get("deducted")
    return int(value) if isinstance(value, (int, float)) else None


async def _collect_media(item: Dict[str, Any], directory: Path, cwd: Path, media_kind: str) -> List[Path]:
    """Promote only files freshly written inside this query's private directory."""
    extensions = media_extensions(media_kind)
    found: List[Path] = []
    reported = item.get("localPaths") if isinstance(item.get("localPaths"), list) else []
    for value in [item.get("localPath"), item.get("path"), *reported]:
        if not isinstance(value, str) or not value.strip():
            continue
        candidate = Path(value.strip().replace("\\", os.sep))
        if not candidate.is_absolute():
            candidate = Path(cwd) / candidate
        if not candidate.resolve().is_relative_to(directory):
            return []
        if candidate not in found:
            found.append(candidate)
    if not found:
        found = sorted(path for path in directory.iterdir() if path.suffix.lower() in extensions)
    if any(
        not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(directory)
        or path.suffix.lower() not in extensions or not path.stat().st_size for path in found
    ):
        return []
    for path in found:
        if path.suffix.lower() == ".mp4" and not await run_blocking("generation_media_check", is_mp4, path):
            return []
    return [path.replace(directory.parent / f"{directory.name}-{index}{path.suffix}")
            for index, path in enumerate(found)]


async def _query_node(
    context: NovelAccountContext,
    project_id: str,
    key: str,
    *,
    wait_seconds: int = 0,
    output_dir: Optional[Path] = None,
) -> NovelEnvelope:
    arguments = ["node", "result", "--project-id", project_id, "--key", key]
    if wait_seconds > 0:
        arguments += ["--wait", str(int(wait_seconds))]
    if output_dir is not None:
        output_dir.mkdir(parents=True, exist_ok=True)
        # A trailing separator makes the CLI treat the path as a directory.
        arguments += ["--out", f"{output_dir}{os.sep}"]
    return await run_novel(
        arguments, env=context.env, cwd=context.cwd,
        timeout_seconds=wait_seconds + COMMAND_GRACE_SECONDS,
    )


async def wait_for_node(
    context: NovelAccountContext,
    task_ref: str,
    *,
    media_kind: str,
    output_dir: Path,
    shot: Any = None,
    on_update: Optional[Callable[[JimengCliTaskUpdate], Awaitable[Any]]] = None,
    timeout_seconds: float = 1800,
    never_submitted_is_failure: bool = True,
    reconciling: bool = False,
) -> JimengCliResult:
    """Poll one node until it finishes; download and return its media."""
    decoded = decode_task_ref(task_ref)
    if not decoded:
        raise ExternalProviderError("即梦任务编号无效", code="InvalidTaskRef", submit_id=task_ref)
    project_id, key = decoded
    deadline = time.monotonic() + max(float(timeout_seconds), 1.0)
    output_dir.mkdir(parents=True, exist_ok=True)
    last_status: Optional[str] = None
    while True:
        remaining = deadline - time.monotonic()
        wait_seconds = int(max(0, min(POLL_WAIT_SECONDS, remaining)))
        try:
            with tempfile.TemporaryDirectory(prefix="query-", dir=output_dir) as temporary:
                directory = Path(temporary).resolve()
                envelope = await _query_node(
                    context, project_id, key, wait_seconds=wait_seconds, output_dir=directory,
                )
                item = await _node_result(
                    envelope, task_ref, submitted=True, reconciling=reconciling, shot=shot, on_update=on_update,
                )
                raise_for_error(envelope, account_id=context.account_id, task_ref=task_ref, submitted=True)
                status = str(item.get("status") or "").lower()
                if status in SUCCESS_STATUSES:
                    files = await _collect_media(item, directory, context.cwd, media_kind)
        except NovelCommandTimeout as exc:
            raise ExternalTaskPending(task_ref, "即梦任务状态查询超时，将继续查询原任务", detail=str(exc)) from exc
        except OSError as exc:
            raise ExternalTaskPending(task_ref, "即梦任务结果下载中断，将继续查询原任务") from exc
        if status != last_status and on_update and status:
            await on_update(JimengCliTaskUpdate(submit_id=task_ref, status=status))
        last_status = status
        if status in SUCCESS_STATUSES:
            if not files:
                raise ExternalTaskPending(
                    task_ref, "即梦任务已完成但结果尚未下载，将重新下载", status="succeeded",
                    detail=envelope.raw_detail()[:300],
                )
            deducted = _deducted_credits(item)
            if shot is not None and deducted is not None:
                shot.providerCredits = deducted
            logger.info(
                "jimeng-novel node %s finished on account %s: %s Jimeng credit(s) deducted.",
                key, context.account_id, deducted if deducted is not None else "unknown",
            )
            resume_account(context.account_id)
            return JimengCliResult(
                video_url=str(files[0]), files=[str(path) for path in files],
                submit_id=task_ref, media_type=media_kind,
            )
        if status in FAILED_STATUSES:
            code, message = _item_error(item)
            credits = item.get("credits")
            if (
                media_kind == "video" and not reconciling
                and status in {"failed", "fail"} and item.get("completed") is True
                and isinstance(credits, dict)
                and all(type(value) in (int, float) and value == 0
                        for value in (credits.get("deducted"), credits.get("preDeducted")))
                and failure_kind(message) == "video_edit_parameters"
            ):
                raise NovelVideoEditParametersRequired(
                    "视频编辑的比例和时长须跟随原视频",
                    reason=message, code="VideoEditParametersRequired", submit_id=task_ref, result=envelope.payload,
                )
            raise classify_rejection(
                code, message, account_id=context.account_id, task_ref=task_ref,
                result=envelope.payload, finished=True,
            )
        if status in NOT_SUBMITTED_STATUSES:
            if reconciling:
                raise ExternalProviderError(
                    "即梦任务未被官方受理，无法后台回收", reason=envelope.raw_detail()[:300],
                    code="NotSubmitted", submit_id=task_ref, retryable=False,
                )
            if never_submitted_is_failure:
                raise ExternalTaskPending(task_ref, "即梦节点暂未显示受理结果，将继续查询原任务")
            return JimengCliResult(video_url="", files=[], submit_id=task_ref, media_type=media_kind)
        if deadline - time.monotonic() <= 0:
            raise ExternalTaskPending(task_ref, "即梦任务仍在生成中，将继续查询原任务", status=status or "running")
        if wait_seconds <= 0:
            await asyncio.sleep(1)


async def _estimate_node(context: NovelAccountContext, project_id: str, key: str) -> Optional[int]:
    """Official quote of one saved node (free); None when unavailable."""
    try:
        envelope = await run_novel(
            ["credit", "estimate", "--project-id", project_id, "--key", key],
            env=context.env, cwd=context.cwd,
        )
    except (NovelCommandTimeout, OSError):
        return None
    item = _item_for_key(envelope, key)
    value = item.get("estimatedCredits")
    return int(value) if isinstance(value, (int, float)) else None


async def _submit_node(
    context: NovelAccountContext, task_ref: str, *, shot: Any = None,
    on_update: Optional[Callable[[JimengCliTaskUpdate], Awaitable[Any]]] = None,
) -> None:
    """``node run`` for a saved node that has no generation yet."""
    project_id, key = decode_task_ref(task_ref) or ("", "")
    try:
        envelope = await run_novel(
            ["node", "run", "--project-id", project_id, "--key", key],
            env=context.env, cwd=context.cwd, timeout_seconds=SHORT_COMMAND_TIMEOUT_SECONDS,
        )
    except NovelCommandTimeout as exc:
        # The submission may or may not have reached the server; the node
        # itself knows, so query it instead of submitting again.
        raise ExternalTaskPending(task_ref, "即梦提交结果待确认，将继续查询原任务", detail=str(exc)) from exc
    item = _item_for_key(envelope, key)
    mismatch = _conflicting_node(envelope, project_id, key)
    receipt = NovelNodeReceipt(taskRef=task_ref, ambiguous=True) if mismatch else _node_receipt(envelope, task_ref)
    if receipt and shot is not None:
        shot.novelNodeReceipt = receipt
        if on_update:
            # Persist the paid command's IDs before the first result query.
            await on_update(JimengCliTaskUpdate(submit_id=task_ref, status="querying"))
    if envelope.cancelled:
        raise asyncio.CancelledError()
    if mismatch:
        raise ExternalTaskPending(task_ref, "即梦提交回执存在冲突，将继续查询原任务")
    if envelope.interrupted:
        raise ExternalTaskPending(task_ref, "即梦提交响应中断，将继续查询原任务")
    if receipt and (
        receipt.ambiguous or envelope.returncode or envelope.status == "error" or envelope.error or _item_error(item)[0]
        or str(item.get("status") or "").lower() in FAILED_STATUSES
    ):
        raise ExternalTaskPending(task_ref, "即梦提交回执存在冲突，将继续查询原任务")
    if (
        (envelope.error or envelope.returncode)
        and any(
            str(part.get("status") or "").lower() in {"submitted", "running", "queued", "processing"}
            for part in (envelope.data, item)
        )
    ):
        raise ExternalTaskPending(task_ref, "即梦提交回执存在冲突，将继续查询原任务")
    code = str((envelope.error or {}).get("code") or _item_error(item)[0] or "")
    if code in {"PRECONDITION_FAILED", "GUARD_REJECTED"}:
        # The node already has a generation (running or finished): query it.
        return
    if (
        code == "SUBMIT_REJECTED"
        and receipt is None
        and envelope.error.get("submitted") is False
        and failure_kind(envelope.error.get("message")) == "video_edit_parameters"
    ):
        raise NovelVideoEditParametersRequired(
            "视频编辑的比例和时长须跟随原视频",
            reason=envelope.error["message"], code="VideoEditParametersRequired",
            submit_id=task_ref, result=envelope.payload,
        )
    try:
        raise_for_error(envelope, account_id=context.account_id, task_ref=task_ref, submitted=False)
    except ExternalProviderBusy as exc:
        # A busy reply alone does not disprove acceptance. Only a direct
        # rejection with no receipt can authorize preparing a new node.
        if code == "SUBMIT_REJECTED" and envelope.error.get("submitted") is False:
            exc.clear_external_task = True
            raise
        raise ExternalTaskPending(task_ref, "即梦受理结果待确认，将继续查询原节点") from exc
    item_code, item_message = _item_error(item)
    if item_code or str(item.get("status") or "").lower() in FAILED_STATUSES:
        raise classify_rejection(
            item_code, item_message, account_id=context.account_id, task_ref=task_ref, result=envelope.payload,
        )


async def _run_and_wait(
    context: NovelAccountContext,
    task_ref: str,
    *,
    media_kind: str,
    output_dir: Path,
    shot: Any,
    on_update: Optional[Callable[[JimengCliTaskUpdate], Awaitable[Any]]],
    before_node_run: Optional[Callable[[str], Awaitable[Any]]],
    timeout_seconds: float,
    fresh: bool = False,
    resubmit_failed: bool = False,
    source_edit: bool = False,
) -> JimengCliResult:
    """Submit the node unless it already has a generation, then wait for it.

    ``fresh`` marks a node saved by this very call (nothing can be running
    yet). ``resubmit_failed`` lets a node whose previous generation failed be
    run again (used when a new site task reuses an existing final node).
    """
    project_id, key = decode_task_ref(task_ref) or ("", "")
    try:
        probe = await _query_node(context, project_id, key)
    except NovelCommandTimeout as exc:
        if fresh:
            raise ExternalProviderError(
                "即梦任务状态查询超时，稍后自动重试", reason=str(exc), code="ProbeTimeout",
                submit_id=task_ref, retryable=True, retry_delay_seconds=10.0,
            ) from exc
        raise ExternalTaskPending(task_ref, "即梦任务状态查询超时，将继续查询原任务", detail=str(exc)) from exc
    probe_code = str((probe.error or {}).get("code") or "")
    item = await _node_result(probe, task_ref, submitted=not fresh, shot=shot, on_update=on_update)
    if fresh and probe_code == "TARGET_NOT_FOUND":
        error = ExternalProviderError(
            "即梦画布节点不存在，稍后自动重新创建", reason=probe.raw_detail()[:300],
            code=probe_code, submit_id=task_ref, retryable=True, retry_delay_seconds=5.0,
        )
        error.clear_external_task = True
        raise error
    raise_for_error(probe, account_id=context.account_id, task_ref=task_ref, submitted=not fresh)
    status = str(item.get("status") or "").lower()
    prepared = getattr(shot, "novelPreparedNode", None) == task_ref
    if prepared and (status in NOT_SUBMITTED_STATUSES or (resubmit_failed and status in FAILED_STATUSES)):
        if source_edit:
            await _verify_saved_source_edit(context, task_ref, project_id, key)
        estimate = await _estimate_node(context, project_id, key)
        if estimate is not None:
            logger.info("jimeng-novel node %s official quote: %s credit(s).", key, estimate)
            if shot is not None:
                shot.providerEstimatedCredits = estimate
        if before_node_run:
            await before_node_run(task_ref)
        shot.novelPreparedNode = None
        await _submit_node(context, task_ref, shot=shot, on_update=on_update)
    elif prepared:
        # Never grant a later 'ready' reply authority over a node that has
        # already reported an active or finished generation.
        shot.novelPreparedNode = None
    return await wait_for_node(
        context, task_ref, media_kind=media_kind, output_dir=output_dir, shot=shot,
        on_update=on_update, timeout_seconds=timeout_seconds,
    )


async def _verify_saved_source_edit(
    context: NovelAccountContext, task_ref: str, project_id: str, key: str,
) -> None:
    """Read the actual canvas configuration before allowing a paid edit."""
    try:
        saved = await run_novel(
            ["node", "get", "--project-id", project_id, "--key", key],
            env=context.env, cwd=context.cwd,
        )
    except (NovelCommandTimeout, OSError) as exc:
        raise ExternalTaskPending(task_ref, "即梦编辑参数暂未核实，将继续查询原节点") from exc
    if saved.status != "success" or saved.data.get("key") != key or _conflicting_node(saved, project_id, key):
        raise ExternalTaskPending(task_ref, "即梦编辑参数暂未核实，将继续查询原节点")
    config = saved.data.get("config")
    generation = config.get("generation") if isinstance(config, dict) else None
    if (
        not isinstance(generation, dict)
        or generation.get("taskType") != "edit"
        or generation.get("duration") not in (None, -1)
        or generation.get("ratio") not in (None, "", "adaptive")
    ):
        raise NovelVideoEditParametersRequired(
            "即梦画布未正确保存随原视频编辑的参数", code="VideoEditParametersRequired", submit_id=task_ref,
        )


async def _generate_novel_node(
    context: NovelAccountContext,
    key: str,
    build_arguments: Callable[[], List[str]],
    *,
    shot: Any,
    media_kind: str,
    output_dir: Path,
    on_submit: Optional[Callable[[str], Awaitable[Any]]],
    before_node_run: Optional[Callable[[str], Awaitable[Any]]],
    on_update: Optional[Callable[[JimengCliTaskUpdate], Awaitable[Any]]],
    timeout_seconds: float,
    source_edit: bool = False,
) -> JimengCliResult:
    task_ref = (getattr(shot, "externalTaskId", None) or "").strip()
    fresh = False
    if task_ref and not decode_task_ref(task_ref):
        raise ExternalTaskPending(task_ref, "已保存的即梦节点编号不完整，已暂停重新提交")
    if not task_ref:
        project_id = await ensure_project(context)
        arguments = build_arguments()
        try:
            envelope = await run_novel(
                ["node", "create", "--project-id", project_id, "--key", key, *arguments],
                env=context.env, cwd=context.cwd, timeout_seconds=NODE_CREATE_TIMEOUT_SECONDS,
            )
        except NovelCommandTimeout as exc:
            raise ExternalProviderError(
                "即梦参考素材上传超时，稍后自动重试", reason=str(exc), code="NodeCreateTimeout",
                retryable=True, retry_delay_seconds=15.0,
            ) from exc
        # GUARD_REJECTED: this exact node already has a generation in flight
        # (a previous attempt crashed after submitting); just follow it.
        if str((envelope.error or {}).get("code") or "") != "GUARD_REJECTED":
            raise_for_error(envelope, account_id=context.account_id, creating_node=True)
            if _conflicting_node(envelope, project_id, key):
                raise ExternalProviderError("即梦返回了其他画布或节点，已停止生成", code="NodeMismatch")
            _check_saved_references(envelope, arguments)
            fresh = True
        task_ref = encode_task_ref(project_id, key)
        shot.novelNodeReceipt = None
        shot.novelPreparedNode = task_ref if fresh else None
        logger.info("jimeng-novel node %s saved on account %s.", key, context.account_id)
        if on_submit:
            await on_submit(task_ref)
    return await _run_and_wait(
        context, task_ref, media_kind=media_kind, output_dir=output_dir, shot=shot,
        on_update=on_update, before_node_run=before_node_run, timeout_seconds=timeout_seconds, fresh=fresh,
        source_edit=source_edit,
    )


def image_batch_directory(output_dir: Path) -> Path:
    # Startup recovery scans the scene directory for finished runs. Keep the
    # batch files separate so a partial batch cannot be mistaken for delivery.
    return output_dir.with_name(f"{output_dir.name}-image-batch")


def matches_completed_image_batch(run: Any, shot: Any) -> bool:
    """Check the persisted node keys independently of the persisted file list."""
    parts = shot.novelImageParts
    if not parts or len(parts) != run.generateNum or parts[-1].submitId != shot.externalTaskId:
        return False
    for index, part in enumerate(parts, start=1):
        decoded = decode_task_ref(part.submitId)
        # A retry can advance the attempt number for only part of the batch.
        key = node_key(run.id, shot.id, 1, image_number=index).rsplit("-a", 1)[0]
        if not decoded or not re.fullmatch(re.escape(key) + r"-a[1-9][0-9]*", decoded[1]):
            return False
        path = Path(part.file)
        if path.anchor or len(path.parts) < 2 or path.parts[0] != str(index) or ".." in path.parts:
            return False
    return True


def _record_image_part(shot: Any, result: JimengCliResult, batch_dir: Path) -> None:
    shot.novelImageParts.append(NovelImagePart(
        file=Path(result.files[0]).resolve().relative_to(batch_dir.resolve()).as_posix(),
        submitId=result.submit_id,
        estimatedCredits=shot.providerEstimatedCredits,
        deductedCredits=shot.providerCredits,
    ))


def _image_batch_result(shot: Any, batch_dir: Path) -> JimengCliResult:
    parts = shot.novelImageParts
    files = [str(batch_dir / part.file) for part in parts]
    estimates = [part.estimatedCredits for part in parts]
    deductions = [part.deductedCredits for part in parts]
    shot.providerEstimatedCredits = None if None in estimates else sum(estimates)
    shot.providerCredits = None if None in deductions else sum(deductions)
    return JimengCliResult(video_url=files[0], files=files, submit_id=parts[-1].submitId, media_type="image")


async def generate_novel_media(
    *,
    run: Any,
    scene: Any,
    shot: Any,
    task_type: str,
    account: Any,
    attempt: int = 1,
    image_paths: Iterable[Path] = (),
    video_paths: Iterable[Path] = (),
    audio_paths: Iterable[Path] = (),
    image_labels: Iterable[str] = (),
    output_dir: Path,
    on_submit: Optional[Callable[[str], Awaitable[Any]]] = None,
    before_node_run: Optional[Callable[[str], Awaitable[Any]]] = None,
    on_update: Optional[Callable[[JimengCliTaskUpdate], Awaitable[Any]]] = None,
    timeout_seconds: float = 1800,
) -> JimengCliResult:
    """Generate a shot, using one canvas node per image for new batches."""
    context = account_context(account)
    media_kind = task_media_kind(task_type)
    generate_num = int(getattr(run, "generateNum", 1) or 1)
    task_ref = getattr(shot, "externalTaskId", None)
    # Previously submitted batches have one node and must finish on that node.
    legacy_node = decode_task_ref(task_ref) and image_part_number(task_ref) is None
    split_images = media_kind == "image" and generate_num > 1 and not legacy_node
    image_paths = tuple(image_paths)
    video_paths = tuple(video_paths)
    # The provider classifies the prompt as reference generation or source
    # editing. Only its settled edit-parameter rejection switches modes.
    has_video_reference = task_type == "multimodal2video" and bool(video_paths)
    follow_source_video = has_video_reference and getattr(shot, "novelFollowSourceVideo", False)

    def build_arguments() -> List[str]:
        return build_node_arguments(
            task_type=task_type,
            model=run.jimengModel,
            prompt=scene.prompt,
            ratio=run.ratio or "",
            resolution=run.resolution or "",
            duration=int(scene.duration or run.duration or 5) if media_kind == "video" else None,
            generate_num=1 if split_images else generate_num,
            image_paths=image_paths,
            video_paths=video_paths,
            audio_paths=audio_paths,
            image_labels=image_labels,
            source_edit=follow_source_video,
        )

    if not split_images:
        try:
            return await _generate_novel_node(
                context, node_key(run.id, scene.id, attempt), build_arguments, shot=shot, media_kind=media_kind,
                output_dir=output_dir, on_submit=on_submit, before_node_run=before_node_run,
                on_update=on_update, timeout_seconds=timeout_seconds,
                source_edit=follow_source_video,
            )
        except NovelVideoEditParametersRequired as exc:
            exc.retryable = has_video_reference and not follow_source_video
            raise

    batch_dir = image_batch_directory(output_dir)
    deadline = time.monotonic() + timeout_seconds
    for number in range(len(shot.novelImageParts) + 1, generate_num + 1):
        if not shot.externalTaskId:
            shot.providerEstimatedCredits = None
            shot.providerCredits = None
        result = await _generate_novel_node(
            context, node_key(run.id, scene.id, attempt, image_number=number), build_arguments, shot=shot,
            media_kind="image", output_dir=batch_dir / str(number), on_submit=on_submit,
            before_node_run=before_node_run,
            on_update=on_update, timeout_seconds=max(1, deadline - time.monotonic()),
        )
        _record_image_part(shot, result, batch_dir)
        # Submission of the next part persists these results alongside its new
        # reference. Until then, a restart can safely query the previous node.
        shot.externalTaskId = None
    return _image_batch_result(shot, batch_dir)


async def resume_novel_task(
    *,
    account: Any,
    task_ref: str,
    media_kind: str,
    output_dir: Path,
    shot: Any = None,
    on_update: Optional[Callable[[JimengCliTaskUpdate], Awaitable[Any]]] = None,
    timeout_seconds: float = 60,
) -> JimengCliResult:
    """Late reconciliation: only query, never submit."""
    if task_ref.startswith(UPSCALE_REF_PREFIX):
        raise ExternalProviderError("视频超分任务无法在后台回收", code="UpscaleNotRecoverable", submit_id=task_ref)
    number = image_part_number(task_ref)
    batch_dir = image_batch_directory(output_dir) if number is not None else None
    result = await wait_for_node(
        account_context(account), task_ref, media_kind=media_kind,
        output_dir=batch_dir / str(number) if batch_dir is not None else output_dir,
        shot=shot, on_update=on_update, timeout_seconds=timeout_seconds,
        reconciling=True,
    )
    if batch_dir is not None:
        _record_image_part(shot, result, batch_dir)
        return _image_batch_result(shot, batch_dir)
    return result


# ---------------------------------------------------------------------------
# Sample -> final video, video upscale
# ---------------------------------------------------------------------------

async def finalize_novel_draft(
    *,
    shot: Any,
    account: Any,
    source_task_ref: str,
    output_dir: Path,
    on_submit: Optional[Callable[[str], Awaitable[Any]]] = None,
    before_node_run: Optional[Callable[[str], Awaitable[Any]]] = None,
    on_update: Optional[Callable[[JimengCliTaskUpdate], Awaitable[Any]]] = None,
    timeout_seconds: float = 1800,
) -> JimengCliResult:
    """Turn a finished 480p sample node into its 1080p final video.

    ``node finalize`` only creates the ``<key>.final`` node (free); the final
    video inherits prompt, references, duration and ratio from the sample and
    is then submitted like any other node. Samples expire after seven days.
    """
    context = account_context(account)
    task_ref = (getattr(shot, "externalTaskId", None) or "").strip()
    reused_final_node = False
    existing_failed = False
    if task_ref and not decode_task_ref(task_ref):
        raise ExternalTaskPending(task_ref, "已保存的正片节点编号不完整，已暂停重新提交")
    if not task_ref:
        decoded = decode_task_ref(source_task_ref)
        if not decoded:
            raise ExternalProviderError("找不到样片对应的即梦任务，无法转正片", code="InvalidDraftRef")
        project_id, draft_key = decoded
        final_key = f"{draft_key}.final"
        try:
            envelope = await run_novel(
                ["node", "finalize", "--project-id", project_id, "--key", draft_key],
                env=context.env, cwd=context.cwd,
            )
        except NovelCommandTimeout as exc:
            raise ExternalProviderError(
                "样片转正片请求超时，稍后自动重试", reason=str(exc), code="FinalizeTimeout",
                retryable=True, retry_delay_seconds=10.0,
            ) from exc
        code = str((envelope.error or {}).get("code") or "")
        if code in {"PRECONDITION_FAILED", "GUARD_REJECTED"}:
            # Either the sample cannot be converted (unfinished / older than
            # seven days) or its final node already exists from an earlier
            # request; only the latter can continue.
            existing = await _query_node(context, project_id, final_key)
            if (
                existing.status == "error" or _conflicting_node(existing, project_id, final_key)
                or not _item_for_key(existing, final_key)
            ):
                raise ExternalProviderError(
                    "该样片无法转为正片（样片未完成或已超过 7 天有效期）",
                    reason=envelope.raw_detail()[:300], code=code,
                )
            reused_final_node = True
            existing_failed = str(_item_for_key(existing, final_key).get("status") or "").lower() in FAILED_STATUSES
        else:
            raise_for_error(envelope, account_id=context.account_id)
            if _conflicting_node(envelope, project_id, final_key):
                raise ExternalProviderError("正片节点与原样片不匹配，已停止生成", code="NodeMismatch")
            item = _item_for_key(envelope, final_key)
            item_code, item_message = _item_error(item)
            if item_code:
                raise classify_rejection(
                    item_code, item_message, account_id=context.account_id, result=envelope.payload,
                )
        task_ref = encode_task_ref(project_id, final_key)
        shot.novelNodeReceipt = None
        shot.novelPreparedNode = task_ref if not reused_final_node or existing_failed else None
        if on_submit:
            await on_submit(task_ref)
    return await _run_and_wait(
        context, task_ref, media_kind="video", output_dir=output_dir, shot=shot,
        on_update=on_update, before_node_run=before_node_run, timeout_seconds=timeout_seconds,
        resubmit_failed=reused_final_node,
    )


def build_upscale_arguments(source: Path, destination: Path, *, target: str, mode: str, fps: Optional[int] = None) -> List[str]:
    arguments = ["upscale", str(source), "--to", target, "--mode", mode, "--out", str(destination)]
    if fps:
        arguments += ["--fps", str(int(fps))]
    return arguments


def _upscale_receipt(thread_id: Any, run_id: Any) -> Optional[str]:
    # A composite receipt must remain unambiguous across restarts.
    parts = []
    for value in (thread_id, run_id):
        if isinstance(value, bool) or not isinstance(value, (int, str)):
            return None
        value = str(value).strip()
        if not value or ":" in value:
            return None
        parts.append(value)
    return UPSCALE_REF_PREFIX + ":".join(parts)


async def upscale_novel_video(
    *,
    shot: Any,
    account: Any,
    source_path: Path,
    output_stem: Optional[str] = None,
    target: str,
    mode: str = "fast",
    fps: Optional[int] = None,
    output_dir: Path,
    on_submit: Optional[Callable[[str], Awaitable[Any]]] = None,
    before_submit: Optional[Callable[[], Awaitable[Any]]] = None,
    on_update: Optional[Callable[[JimengCliTaskUpdate], Awaitable[Any]]] = None,
    timeout_seconds: float = 1800,
) -> JimengCliResult:
    """Upscale one local video with ``jimeng-novel upscale``.

    The CLI keys an upscale by file content + target + mode in the account's
    local task records: repeating the same command on the same account only
    continues / re-downloads, it never submits or charges twice.
    """
    context = account_context(account)
    source = Path(source_path)
    if not source.is_file():
        raise ExternalProviderError("要超分的视频文件不存在或已被清理", code="SourceMissing")
    output_dir.mkdir(parents=True, exist_ok=True)
    task_ref = (getattr(shot, "externalTaskId", None) or "").strip()
    if task_ref:
        thread_id, _, run_id = task_ref.removeprefix(UPSCALE_REF_PREFIX).partition(":")
        if _upscale_receipt(thread_id, run_id) != task_ref:
            raise ExternalTaskPending(task_ref, "已保存的超分任务编号不完整，已暂停重新提交")
    with tempfile.TemporaryDirectory(prefix="upscale-", dir=output_dir) as temporary:
        stem = Path(output_stem).name if output_stem else source.stem
        destination = Path(temporary).resolve() / f"{stem}.{target}.mp4"
        arguments = build_upscale_arguments(source, destination, target=target, mode=mode, fps=fps)
        if not task_ref and before_submit:
            await before_submit()
        return await _wait_for_upscale(
            context, shot, task_ref, arguments, destination, on_submit, on_update, timeout_seconds,
        )


async def _wait_for_upscale(
    context: NovelAccountContext, shot: Any, task_ref: str, arguments: List[str], destination: Path,
    on_submit: Optional[Callable[[str], Awaitable[Any]]],
    on_update: Optional[Callable[[JimengCliTaskUpdate], Awaitable[Any]]], timeout_seconds: float,
) -> JimengCliResult:
    deadline = time.monotonic() + max(float(timeout_seconds), 1.0)
    last_status: Optional[str] = None
    while True:
        remaining = deadline - time.monotonic()
        wait_seconds = int(max(0, min(POLL_WAIT_SECONDS, remaining)))
        command = [*arguments, "--wait", str(wait_seconds)] if wait_seconds > 0 else list(arguments)
        try:
            envelope = await run_novel(
                command, env=context.env, cwd=context.cwd,
                timeout_seconds=wait_seconds + COMMAND_GRACE_SECONDS + 120,
            )
        except NovelCommandTimeout as exc:
            if task_ref:
                raise ExternalTaskPending(task_ref, "视频超分状态查询超时，将继续查询原任务", detail=str(exc)) from exc
            raise JimengCliSubmissionUncertain("视频超分提交超时，未收到任务编号，请人工核对") from exc
        data = envelope.data
        receipt = _upscale_receipt(data.get("threadId"), data.get("runId"))
        identity = _node_receipt(envelope, task_ref)
        if identity and (identity.ambiguous or not receipt):
            if envelope.cancelled:
                raise asyncio.CancelledError()
            if task_ref:
                raise ExternalTaskPending(task_ref, "视频超分回执不完整或存在冲突，将保留原任务")
            raise JimengCliSubmissionUncertain("视频超分回执不完整或存在冲突，请人工核对")
        if not task_ref and receipt:
            task_ref = receipt
            if on_submit:
                await on_submit(task_ref)
        if envelope.cancelled:
            raise asyncio.CancelledError()
        if envelope.interrupted:
            if task_ref:
                raise ExternalTaskPending(task_ref, "视频超分响应中断，将继续查询原任务")
            raise JimengCliSubmissionUncertain("视频超分响应中断，未收到任务编号，请人工核对")
        if not task_ref:
            if envelope.error.get("submitted") is False:
                raise_for_error(envelope, account_id=context.account_id)
            raise JimengCliSubmissionUncertain("视频超分未返回可核对的任务编号，请人工核对")
        if receipt != task_ref or envelope.error.get("code") in {
            "TARGET_NOT_FOUND", "INVALID_ARGUMENT", "SUBMIT_REJECTED",
        }:
            raise ExternalTaskPending(task_ref, "暂时无法确认视频超分任务编号，将保留原任务")
        raise_for_error(envelope, account_id=context.account_id, task_ref=task_ref, submitted=True)
        if envelope.returncode:
            raise ExternalTaskPending(task_ref, "视频超分命令异常退出，将保留原任务")
        status = envelope.status or "running"
        if status != last_status and on_update and task_ref:
            await on_update(JimengCliTaskUpdate(submit_id=task_ref, status="running" if status == "running" else status))
        last_status = status
        if status == "success":
            reported = str(data.get("path") or "").strip()
            reported_path = Path(reported) if reported else destination
            if not reported_path.is_absolute():
                reported_path = context.cwd / reported_path
            if (
                reported_path.resolve() != destination or not destination.is_file()
                or destination.is_symlink() or not destination.stat().st_size
                or not await run_blocking("generation_media_check", is_mp4, destination)
            ):
                raise ExternalTaskPending(
                    task_ref, "视频超分已完成但未取得有效文件，将重新下载", status="succeeded",
                )
            try:
                result_path = destination.replace(destination.parent.parent / destination.name)
            except OSError as exc:
                raise ExternalTaskPending(task_ref, "视频超分文件保存失败，将重新下载") from exc
            deducted = _deducted_credits(data)
            if deducted is not None:
                shot.providerCredits = deducted
            logger.info(
                "jimeng-novel upscale finished on account %s: %s Jimeng credit(s) deducted.",
                context.account_id, deducted if deducted is not None else "unknown",
            )
            resume_account(context.account_id)
            return JimengCliResult(
                video_url=str(result_path), files=[str(result_path)],
                submit_id=task_ref, media_type="video",
            )
        if deadline - time.monotonic() <= 0:
            raise ExternalTaskPending(
                task_ref, "视频超分仍在处理中，将继续查询原任务", status="running",
            )
        if wait_seconds <= 0:
            await asyncio.sleep(1)


# ---------------------------------------------------------------------------
# Account probes used by the account pool
# ---------------------------------------------------------------------------

async def probe_login(home_dir: Path, base_env: Optional[Dict[str, str]] = None) -> Tuple[str, Optional[float]]:
    """(login state, token expiry) from ``jimeng-novel status``.

    ``status`` prints ``{"logged_in": bool, "expires_at": RFC3339}``; the SDK
    refreshes the token when needed, so ``expires_at`` is informational.
    """
    envelope = await run_novel(
        ["status"], env=novel_account_env(home_dir, base_env), cwd=novel_work_directory(home_dir),
        timeout_seconds=60, json_output=False,
    )
    payload = envelope.payload or {}
    if payload.get("logged_in") is True:
        return "logged_in", _parse_expiry(str(payload.get("expires_at") or ""))
    return "not_logged_in", None


def _parse_expiry(value: str) -> Optional[float]:
    from datetime import datetime

    text = (value or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


async def fetch_credit_balance(home_dir: Path, base_env: Optional[Dict[str, str]] = None) -> Optional[int]:
    envelope = await run_novel(
        ["credit", "get"], env=novel_account_env(home_dir, base_env), cwd=novel_work_directory(home_dir),
        timeout_seconds=60,
    )
    if envelope.status != "success":
        error = envelope.error
        if is_login_expired(str(error.get("code") or ""), str(error.get("message") or "")):
            raise NovelLoginExpired(str(error.get("message") or "登录态已失效"))
        return None
    balance = envelope.data.get("balance")
    return int(balance) if isinstance(balance, (int, float)) else None


class NovelLoginExpired(RuntimeError):
    """``jimeng-novel`` rejected the stored login of an account."""


LOGIN_URL_PATTERN = re.compile(r"https://\S+")
LOGIN_CODE_PATTERN = re.compile(r"(?:用户验证码|user[_ ]code)\s*[:：]\s*(\S+)", re.IGNORECASE)


def parse_login_material(text: str) -> Dict[str, str]:
    """Authorization link and user code printed by ``jimeng-novel login``."""
    material: Dict[str, str] = {}
    url = LOGIN_URL_PATTERN.search(text or "")
    if url:
        material["verificationUri"] = url.group(0)
    code = LOGIN_CODE_PATTERN.search(text or "")
    if code:
        material["userCode"] = code.group(1)
    return material


__all__ = [
    "NOVEL_PROVIDER",
    "NovelLoginExpired",
    "account_context",
    "build_node_arguments",
    "build_upscale_arguments",
    "decode_task_ref",
    "encode_task_ref",
    "fetch_credit_balance",
    "finalize_novel_draft",
    "generate_novel_media",
    "has_ready_account",
    "is_lane_account_available",
    "lane_account_id",
    "node_key",
    "novel_account_env",
    "novel_cli_available",
    "novel_lane_status",
    "novel_work_directory",
    "parse_login_material",
    "pool_account_id",
    "probe_login",
    "resolve_novel_command",
    "resume_novel_task",
    "upscale_novel_video",
]
