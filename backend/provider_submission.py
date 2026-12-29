"""Shared receipt handling for paid Ark and MiniMax requests."""
from typing import Any, Awaitable, Callable, Optional

import httpx

try:
    from .jimeng_cli import JimengCliSubmissionUncertain
    from .provider_errors import ExternalProviderError, ExternalTaskPending
except ImportError:  # pragma: no cover - flat container layout
    from jimeng_cli import JimengCliSubmissionUncertain
    from provider_errors import ExternalProviderError, ExternalTaskPending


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
