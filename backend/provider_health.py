"""Locks on generation channels that cannot be used right now.

A channel is locked when its provider answers with an account problem (no
balance, overdue, invalid key, model not opened, missing membership) or when
its login is gone. While it is locked nobody can select the models behind it
or submit them. Regular users only ever read ``MAINTENANCE_MESSAGE``; the real
reason is for administrators (console, workspace tooltip, notification).

Locks are stored, so a restart does not reopen a channel without money. They
end when the administrator clears them or saves a new key, when the account's
balance rises, or when a task that was already queued is accepted again.

Keys: ``ark``, ``minimax``, ``zexi:<key group>``, ``novel:<account>``,
``jimeng:<account>`` and ``model:<site model>`` for problems of a single model.
"""
import logging
import time
from typing import Any, Dict, Iterable, List, Optional, Tuple

try:
    from .app_config import get_state_store
    from .dreamina_capabilities import (
        ARK_PROVIDER, JIMENG_PROVIDER, MINIMAX_PROVIDER, NOVEL_PROVIDER, ZEXI_PROVIDER,
        provider_for_model,
    )
    from .generation_errors import MAINTENANCE_MESSAGE, failure_kind
    from .zexi_catalog import ZEXI_MODELS
except ImportError:  # pragma: no cover - flat layout fallback
    from app_config import get_state_store
    from dreamina_capabilities import (
        ARK_PROVIDER, JIMENG_PROVIDER, MINIMAX_PROVIDER, NOVEL_PROVIDER, ZEXI_PROVIDER,
        provider_for_model,
    )
    from generation_errors import MAINTENANCE_MESSAGE, failure_kind
    from zexi_catalog import ZEXI_MODELS

logger = logging.getLogger("dreamina_backend")

LOCKS_KEY = "provider-locks-v1"
LANE_LABELS = {
    ARK_PROVIDER: "火山方舟",
    MINIMAX_PROVIDER: "MiniMax",
    ZEXI_PROVIDER: "泽西",
    NOVEL_PROVIDER: "即梦新版（短剧 CLI）",
    JIMENG_PROVIDER: "即梦（dreamina CLI）",
}
RECOVERY_HINT = "处理后在后台「积分与充值 → 模型定价」点「恢复使用」。"


def _load(connection=None) -> Dict[str, Dict[str, Any]]:
    stored = get_state_store().get_metadata(LOCKS_KEY, connection=connection) or {}
    locks = stored.get("locks")
    return {key: dict(value) for key, value in locks.items() if isinstance(value, dict)} if isinstance(locks, dict) else {}


def _change(update) -> Any:
    store = get_state_store()
    with store.transaction() as connection:
        locks = _load(connection)
        before = {key: dict(value) for key, value in locks.items()}
        result = update(locks)
        if locks != before:
            store.set_metadata(LOCKS_KEY, {"locks": locks}, connection=connection)
    return result


def lock(key: str, reason: str, code: str = "") -> bool:
    """Lock one channel, account or model; True when it was open before."""
    def update(locks):
        created = key not in locks
        entry = locks.setdefault(key, {"since": time.time(), "balance": None})
        entry.update(reason=(reason or "未提供具体原因")[:300], code=str(code or "")[:80])
        return created
    created = _change(update)
    if created:
        logger.error("Generation channel %s locked: %s %s", key, code, reason)
    return created


def unlock(key: str) -> bool:
    if key not in _load():
        return False
    removed = _change(lambda locks: locks.pop(key, None)) is not None
    if removed:
        logger.info("Generation channel %s unlocked", key)
    return removed


def submission_accepted(provider: str, account_id: str, model: str) -> None:
    """A provider accepted a new task: whatever blocked it is over."""
    locks = _load()
    if locks:
        for key in (_model_lane(model) if provider == ZEXI_PROVIDER else _lane_key(provider, account_id), f"model:{model}"):
            if key in locks:
                unlock(key)


def _pool_id(account_id: str) -> str:
    return (account_id or "").removeprefix("novel:")


def _lane_key(provider: str, account_id: str) -> str:
    return f"{provider}:{_pool_id(account_id)}" if provider in {NOVEL_PROVIDER, JIMENG_PROVIDER} else provider


def _model_lane(model: str) -> str:
    """Zexi bills every key group on its own, so each group is a lane."""
    provider = provider_for_model(model)
    return f"{ZEXI_PROVIDER}:{ZEXI_MODELS[model]['group']}" if provider == ZEXI_PROVIDER else provider


def alert(key: str, title: str, message: str) -> None:
    try:
        from .notification_service import notify_admins_provider_alert
    except ImportError:  # pragma: no cover
        from notification_service import notify_admins_provider_alert
    notify_admins_provider_alert(f"provider:lock:{key}:{int(time.time())}", title, message)


# Upstream answers about a single model rather than about the whole account.
_MODEL_CODES = ("modelnotopen",)


def record_failure(provider: str, account_id: str, model: str, detail: str, code: str = "") -> None:
    """Lock what a finally failed task proves unusable.

    Ark, MiniMax, Zexi and jimeng-novel lock their own lane where they classify the
    account error; this covers single models and the dreamina accounts.
    """
    kind = failure_kind(detail)
    if any(marker in (code or "").lower() for marker in _MODEL_CODES) or kind in {"membership", "compliance"}:
        key, subject = f"model:{model}", f"模型 {model}"
        if not model:
            return
    elif provider == JIMENG_PROVIDER and kind == "official_credit":
        key, subject = f"{JIMENG_PROVIDER}:{account_id}", f"即梦账号 {account_id}"
    else:
        return
    # Line 1 is the site's wording, line 2 the upstream reason, then raw JSON.
    lines = [line.strip() for line in (detail or "").splitlines() if line.strip() and not line.lstrip().startswith(("{", "["))]
    summary = (lines[1] if len(lines) > 1 else lines[0] if lines else kind)[:200]
    if lock(key, summary, code or kind):
        alert(key, f"{subject} 已锁定", f"{subject} 返回：{summary}。相关模型已对用户锁定。{RECOVERY_HINT}")


def observe_balance(provider: str, account_id: str, balance: Optional[int]) -> None:
    """Compare a freshly read account balance with the lock of that account."""
    if balance is None:
        return
    key = _lane_key(provider, account_id)
    entry = _load().get(key)
    if entry is None:
        if provider == NOVEL_PROVIDER and balance <= 0 and lock(key, "账号积分余额为 0", "ZeroBalance"):
            _change(lambda locks: locks[key].update(balance=balance) if key in locks else None)
            alert(key, "即梦短剧 CLI 账号积分用完", f"账号 {_pool_id(account_id)} 的积分余额为 0，相关模型已对用户锁定。充值后会自动恢复。")
        return
    known = entry.get("balance")
    if known is not None and balance > known:
        unlock(key)
        alert(
            key, "生成通道已恢复",
            f"账号 {_pool_id(account_id)} 的积分从 {known} 增加到 {balance}，相关模型已自动对用户开放。",
        )
        return
    if known != balance:
        _change(lambda locks: locks[key].update(balance=balance) if key in locks else None)


def accounts_to_recheck() -> List[str]:
    """Pool accounts whose balance should be read again soon."""
    return sorted({
        key.split(":", 1)[1] for key in _load()
        if key.startswith((f"{NOVEL_PROVIDER}:", f"{JIMENG_PROVIDER}:"))
    })


def _zexi_settings():
    try:
        from . import zexi_settings
    except ImportError:  # pragma: no cover
        import zexi_settings
    return zexi_settings


def _novel_reason(locks: Dict[str, Dict[str, Any]], records: List[Dict[str, Any]]) -> Optional[str]:
    try:
        from . import novel_provider
    except ImportError:  # pragma: no cover
        import novel_provider
    ready = [record["id"] for record in records if novel_provider.account_ready(record)]
    if ready:
        reasons = [locks.get(f"{NOVEL_PROVIDER}:{account_id}") for account_id in ready]
        return f"账号 {ready[0]}：{reasons[0]['reason']}" if all(reasons) else None
    if any(record.get("enabled", True) and record.get("novelLoginState") == "expired" for record in records):
        return "即梦短剧 CLI 登录已失效，请在「即梦账号」页重新授权"
    return None


def _jimeng_reason(locks: Dict[str, Dict[str, Any]], records: List[Dict[str, Any]]) -> Optional[str]:
    try:
        from .settings_service import load_agent_settings
    except ImportError:  # pragma: no cover
        from settings_service import load_agent_settings
    enabled = [record for record in records if record.get("enabled", True)]
    if not enabled or load_agent_settings().jimengMode != "cli":
        return None
    usable = [
        record["id"] for record in enabled
        if record.get("officialLoginState") == "logged_in"
        or (record.get("loginState") == "logged_in" and record.get("healthState") in {"healthy", "checking"})
    ]
    if usable:
        reasons = [locks.get(f"{JIMENG_PROVIDER}:{account_id}") for account_id in usable]
        return f"账号 {usable[0]}：{reasons[0]['reason']}" if all(reasons) else None
    if any(record.get("officialLoginState") == "expired" for record in enabled):
        return "即梦官方 CLI 登录已失效，请在「即梦账号」页重新授权"
    return None


def _lane_reasons(locks: Dict[str, Dict[str, Any]]) -> Dict[str, str]:
    reasons = {
        key: entry["reason"] for key, entry in locks.items()
        if key in {ARK_PROVIDER, MINIMAX_PROVIDER} or key.startswith(f"{ZEXI_PROVIDER}:")
    }
    records = get_state_store().list_jimeng_accounts()
    for provider, reason in ((NOVEL_PROVIDER, _novel_reason(locks, records)), (JIMENG_PROVIDER, _jimeng_reason(locks, records))):
        if reason:
            reasons[provider] = reason
    return reasons


def locked_models(models: Iterable[str]) -> Dict[str, str]:
    """The real reason per locked model. Never send this to regular users."""
    locks = _load()
    lanes = _lane_reasons(locks)
    if not locks and not lanes:
        return {}
    result = {}
    for model in models:
        entry = locks.get(f"model:{model}")
        reason = entry["reason"] if entry else lanes.get(_model_lane(model))
        if reason:
            result[model] = reason
    return result


def public_locks(locked: Dict[str, str], *, is_admin: bool) -> Dict[str, str]:
    return dict(locked) if is_admin else dict.fromkeys(locked, MAINTENANCE_MESSAGE)


def describe_locks() -> List[Dict[str, Any]]:
    """Everything an administrator has to look at, newest first."""
    locks = _load()
    lanes = _lane_reasons(locks)
    items = []
    for key, entry in locks.items():
        scope, _, name = key.partition(":")
        label = f"模型 {name}" if scope == "model" else LANE_LABELS.get(scope, scope)
        if name and scope != "model":
            label += f" · 分组 {_zexi_settings().GROUPS.get(name, name)}" if scope == ZEXI_PROVIDER else f" · 账号 {name}"
        items.append({
            "key": key, "label": label, "model": name if scope == "model" else None,
            "reason": entry.get("reason") or "", "code": entry.get("code") or "",
            "since": entry.get("since"), "clearable": True,
            # One locked account of several does not lock the lane yet.
            "blocking": scope == "model" or scope in lanes or key in lanes,
        })
    for provider in (NOVEL_PROVIDER, JIMENG_PROVIDER):
        if provider in lanes and not any(key.startswith(f"{provider}:") for key in locks):
            items.append({
                "key": provider, "label": LANE_LABELS[provider], "model": None, "reason": lanes[provider],
                "code": "LoginExpired", "since": None, "clearable": False, "blocking": True,
            })
    return sorted(items, key=lambda item: -(item["since"] or 0))


def clear_lock(key: str) -> bool:
    """The administrator fixed the cause: open the channel and resume dispatch."""
    if key not in _load():
        return False
    scope, _, name = key.partition(":")
    if scope == ARK_PROVIDER:
        try:
            from . import ark_provider as provider_module
        except ImportError:  # pragma: no cover
            import ark_provider as provider_module
        provider_module.resume_ark_lane()
    elif scope == MINIMAX_PROVIDER:
        try:
            from . import minimax_provider as provider_module
        except ImportError:  # pragma: no cover
            import minimax_provider as provider_module
        provider_module.resume_minimax_lane()
    elif scope == ZEXI_PROVIDER and name:
        _zexi_settings().resume_group(name)
    elif scope == NOVEL_PROVIDER and name:
        try:
            from . import novel_provider as provider_module
        except ImportError:  # pragma: no cover
            import novel_provider as provider_module
        provider_module.resume_account(name)
    unlock(key)
    return True
