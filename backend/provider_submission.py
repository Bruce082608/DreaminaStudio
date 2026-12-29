"""Shared receipt and credential handling for paid HTTP requests."""
import hashlib
from typing import Any, Awaitable, Callable, Optional

import httpx

try:
    from .jimeng_cli import JimengCliSubmissionUncertain
    from .provider_errors import ExternalProviderError, ExternalTaskPending
except ImportError:  # pragma: no cover - flat container layout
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


def task_receipt(label: str, status: int, value: Any) -> str:
    """Keep a valid receipt even when a gateway reports an ambiguous error."""
    if type(value) in (str, int) and value and str(value).strip():
        return str(value).strip()
    raise JimengCliSubmissionUncertain(f"{label}提交响应不确定（HTTP {status}），未取得任务编号，已停止自动重试")


def check_poll_receipt(label: str, task_id: str, status: int, *values: Any) -> None:
    """Reject conflicting ids before processing success *or* failure envelopes."""
    ids = [str(value).strip() for value in values if value is not None]
    if (
        status < 200 or 300 <= status < 400
        or (status < 300 and not ids)
        or any(receipt != task_id for receipt in ids)
    ):
        raise ExternalTaskPending(task_id, f"{label}查询回执异常，将继续查询原任务")
