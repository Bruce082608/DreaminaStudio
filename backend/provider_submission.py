"""Shared receipt and credential handling for paid HTTP requests."""
import hashlib
from typing import Any, Awaitable, Callable, Optional

import httpx

try:
    from .cli_json import decode_task_json
    from .jimeng_cli import JimengCliSubmissionUncertain
    from .provider_errors import ExternalProviderError, ExternalTaskPending
except ImportError:  # pragma: no cover - flat container layout
    from cli_json import decode_task_json
    from jimeng_cli import JimengCliSubmissionUncertain
    from provider_errors import ExternalProviderError, ExternalTaskPending


class ProviderCredentialsChanged(ExternalTaskPending):
    """A paid order can only be polled with its original provider credential."""

    cooldown_account = False
    counts_as_account_failure = False
    retry_delay_seconds = 60.0

    def __init__(self, task_id: str):
        super().__init__(
            task_id, "生成通道凭证已更换或移除，查询已暂停。请管理员恢复提交时的原凭证，系统将自动续查。",
            status="credentials_changed",
        )


def _credential_id(lane: str, headers: dict) -> str:
    return hashlib.sha256(f"{lane}\0{headers['Authorization']}".encode()).hexdigest()


def submission_headers(shot: Any, lane: str, headers: dict) -> dict:
    if shot is not None:
        shot.providerCredentialId = _credential_id(lane, headers)
    return headers


def poll_headers(shot: Any, lane: str, task_id: str, get_headers: Callable[[], dict]) -> dict:
    """Check the exact request snapshot. Pre-upgrade orders have no binding."""
    binding = getattr(shot, "providerCredentialId", None)
    try:
        headers = get_headers()
    except ExternalProviderError as exc:
        if binding and exc.code == "ApiKeyMissing":
            raise ProviderCredentialsChanged(task_id) from None
        raise
    if binding and binding != _credential_id(lane, headers):
        raise ProviderCredentialsChanged(task_id)
    return headers


async def post_paid_task(
    client: httpx.AsyncClient, path: str, *, label: str, body: dict, headers: dict,
    before_submit: Optional[Callable[[], Awaitable[Any]]],
) -> httpx.Response:
    """A failed connection can retry. A lost response may have been charged."""
    if before_submit:
        await before_submit()
    try:
        return await client.post(path, json=body, headers=headers)
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as exc:
        raise ExternalProviderError(
            f"无法连接{label}服务，稍后自动重试", code="NetworkError",
            retryable=True, retry_delay_seconds=15.0,
        ) from exc
    except httpx.HTTPError as exc:
        raise JimengCliSubmissionUncertain(f"{label}提交响应不确定，已停止自动重试") from exc


def task_payload(response: httpx.Response, *, submission: bool = False) -> dict:
    """Never use a duplicate key or torn envelope to approve a retry or refund."""
    body = response.content
    try:
        payload = decode_task_json(body)
    except (ValueError, RecursionError):
        # Empty and plain-text gateway errors have provider-specific handling,
        # including relay receipts in headers. A damaged JSON body could hide
        # a conflicting receipt even on a 429.
        raw = body.lstrip()
        if not raw or not (
            raw.startswith((b"{", b"[", b"\xef\xbb\xbf")) or "json" in response.headers.get("content-type", "").lower()
        ):
            return {}
    else:
        if isinstance(payload, dict):
            return payload
    if submission:
        raise JimengCliSubmissionUncertain("生成服务提交回执不完整或存在冲突，已停止自动重试")
    # Existing polling guards retain the original receipt on an empty reply.
    return {}


def task_receipt(label: str, status: int, *values: Any) -> str:
    """Keep a single unambiguous receipt, even during a gateway error."""
    receipts = set()
    for value in values:
        if value is None or value == "":
            continue
        if type(value) not in (str, int) or not value or not str(value).strip():
            raise JimengCliSubmissionUncertain(f"{label}任务编号无效，已停止自动重试")
        receipts.add(str(value).strip())
    if len(receipts) != 1:
        raise JimengCliSubmissionUncertain(f"{label}提交响应不确定（HTTP {status}），任务编号缺失或冲突，已停止自动重试")
    return receipts.pop()


def check_poll_receipt(label: str, task_id: str, status: int, *values: Any) -> None:
    """Reject conflicting ids before processing success *or* failure envelopes."""
    ids = [str(value).strip() for value in values if value is not None]
    if (
        not 200 <= status < 300 or not ids
        or any(receipt != task_id for receipt in ids)
    ):
        raise ExternalTaskPending(task_id, f"{label}查询回执异常，将继续查询原任务")
