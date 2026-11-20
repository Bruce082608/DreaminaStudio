"""Exceptions raised by the external generation providers (Ark, local ComfyUI).

They subclass the Jimeng CLI exceptions so the scheduler, failure handler,
refund path and AI director treat them exactly like Jimeng failures, while
their user-facing messages name the right provider.
"""
from typing import Any, Optional

try:
    from .jimeng_cli import JimengCliConcurrencyLimited, JimengCliError, JimengCliTaskPending
except ImportError:  # pragma: no cover - flat layout fallback
    from jimeng_cli import JimengCliConcurrencyLimited, JimengCliError, JimengCliTaskPending


class ExternalProviderError(JimengCliError):
    """A provider failure; ``retryable`` alone decides whether to retry."""

    def __init__(
        self,
        message: str,
        *,
        reason: str = "",
        code: str = "",
        submit_id: Optional[str] = None,
        result: Any = None,
        retryable: bool = False,
        retry_delay_seconds: float = 0.0,
    ) -> None:
        # Lead with the Chinese message (plus upstream code) as ``fail_reason``
        # so the shared error catalog classifies it; keep the raw upstream
        # payload for the admin task view.
        fail_reason = f"{message}（{code}）" if code else message
        super().__init__(message, detail=reason or None, result={"fail_reason": fail_reason, "upstream": result})
        self.reason = reason
        self.code = code
        self.submit_id = submit_id
        self.retryable = retryable
        if retry_delay_seconds:
            self.retry_delay_seconds = float(retry_delay_seconds)


class ExternalProviderBusy(JimengCliConcurrencyLimited):
    """Rate limited before a task was created: requeue without using an attempt."""

    def __init__(self, message: str, detail: str = "", retry_delay_seconds: float = 20.0) -> None:
        super().__init__(detail or message, retry_delay_seconds)
        self.args = (message,)


class ExternalTaskPending(JimengCliTaskPending):
    """The upstream task still runs (or status polling failed): query it again."""

    def __init__(
        self,
        submit_id: str,
        message: str,
        status: Optional[str] = None,
        detail: Optional[str] = None,
    ) -> None:
        super().__init__(submit_id, status=status, detail=detail)
        self.args = (message,)
