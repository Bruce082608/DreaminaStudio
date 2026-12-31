"""Relay between the web page and agents on a user's own computer (「我的 agent」).

A small bridge program (``public/downloads/dreamina-agent-bridge.mjs``) runs on
the user's computer and connects out to the site. The browser sends a command,
the relay hands it to that user's bridge, and the bridge posts back a reply and
live updates.

The relay is deliberately ignorant:

- Commands are opaque strings signed by the browser with a key that only the
  browser and the bridge hold (it travels inside the connection code, which the
  user pastes on the computer). The bridge refuses anything else, so neither a
  stolen site session nor this server can operate a user's computer.
- Conversations are forwarded, never stored. Agents keep their own history on
  the user's computer. Only the pairing (a token hash and a device name) is in
  the database.

Everything live is in memory because the site runs one Uvicorn worker.
"""
import asyncio
import hashlib
import secrets
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional, Set

from fastapi import HTTPException

try:
    from . import app_config
    from .app_config import get_state_store
    from .performance import finish_before_cancel, run_blocking
    from .runtime_state import event_bus
    from .roles import is_admin_role
    from .schemas import UserRecord
    from .state_store import RecordNotFoundError
except ImportError:  # pragma: no cover - flat layout fallback
    import app_config
    from app_config import get_state_store
    from performance import finish_before_cancel, run_blocking
    from runtime_state import event_bus
    from roles import is_admin_role
    from schemas import UserRecord
    from state_store import RecordNotFoundError

PAIRING_SECONDS = 600
MAX_BRIDGES_PER_USER = 5
MAX_PENDING_COMMANDS = 32
POLL_SECONDS = 25.0
# While a poll waits, look this often whether the bridge is still there.
POLL_CHECK_SECONDS = 5.0
# A bridge polls again at once; allow for a slow round trip or a short outage.
ONLINE_SECONDS = 12.0
CALL_TIMEOUT_SECONDS = 90.0
# Unambiguous letters and digits: the code may be read from another screen.
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


@dataclass
class Pairing:
    id: str
    user_id: str
    token_version: int
    role: str
    expires_at: float
    bridge_id: Optional[str] = None
    redeeming: bool = False


@dataclass
class PendingCall:
    future: "asyncio.Future[Dict[str, Any]]"
    token_version: int
    role: str
    expires_at: Optional[float]
    disconnected: Optional[Callable[[], Awaitable[bool]]]

    def authorized(self, user: UserRecord) -> bool:
        return (self.token_version == user.tokenVersion and self.role == user.role
                and (self.expires_at is None or time.time() < self.expires_at))


@dataclass
class Connection:
    bridge_id: str
    user_id: str
    instance: str = ""
    instance_on_send: bool = False
    # Bridge processes that a newer one on the same computer has replaced.
    retired: Set[str] = field(default_factory=set)
    seen_at: float = 0.0
    generation: int = 0
    polling: bool = False
    version: str = ""
    quick_start: bool = False
    agents: List[Dict[str, Any]] = field(default_factory=list)
    commands: List[Dict[str, str]] = field(default_factory=list)
    wake: asyncio.Event = field(default_factory=asyncio.Event)
    calls: Dict[str, PendingCall] = field(default_factory=dict)

    @property
    def online(self) -> bool:
        return self.instance not in self.retired and (
            self.polling or time.monotonic() - self.seen_at < ONLINE_SECONDS
        )


_pairings: Dict[str, Pairing] = {}
_connections: Dict[str, Connection] = {}


def reset() -> None:
    """Forget all live state (tests)."""
    _pairings.clear()
    _connections.clear()


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def topic(user_id: str) -> str:
    return f"local-agent:{user_id}"


def ensure_enabled(user: UserRecord) -> None:
    if not app_config.LOCAL_AGENT_ENABLED:
        raise HTTPException(status_code=503, detail="接入本机 agent 的功能暂未开放")
    if app_config.LOCAL_AGENT_ADMIN_ONLY and not is_admin_role(user.role):
        raise HTTPException(status_code=403, detail="接入本机 agent 的功能暂未向你的账号开放")


# ---------------------------------------------------------------------------
# Pairing
# ---------------------------------------------------------------------------

def create_pairing(user: UserRecord, *, session_expires_at: Optional[float] = None) -> Dict[str, Any]:
    now = time.time()
    for key, pairing in list(_pairings.items()):
        if pairing.user_id == user.id and pairing.redeeming:
            raise HTTPException(409, "电脑正在连接，请稍后查看结果")
        # One open code per user: a new one replaces the last.
        if pairing.expires_at <= now or (pairing.user_id == user.id and not pairing.bridge_id):
            del _pairings[key]
    code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(12))
    expires_at = min(now + PAIRING_SECONDS, session_expires_at) if session_expires_at is not None else now + PAIRING_SECONDS
    pairing = Pairing(id=secrets.token_urlsafe(12), user_id=user.id, token_version=user.tokenVersion,
                      role=user.role, expires_at=expires_at)
    _pairings[_hash(code)] = pairing
    return {"id": pairing.id, "code": code, "expiresIn": max(0, round(expires_at - now))}


def pairing_status(user: UserRecord, pairing_id: str) -> Dict[str, Any]:
    for pairing in _pairings.values():
        if (pairing.id == pairing_id and pairing.user_id == user.id and pairing.expires_at > time.time()
                and pairing.token_version == user.tokenVersion and pairing.role == user.role):
            return {"status": "paired" if pairing.bridge_id else "waiting", "bridgeId": pairing.bridge_id}
    return {"status": "expired", "bridgeId": None}


def _active_user(user_id: str, *, connection=None) -> Optional[UserRecord]:
    try:
        user = UserRecord(**get_state_store().get_user(user_id=user_id, connection=connection))
    except RecordNotFoundError:
        return None
    return user if user.status == "active" else None


async def pair_bridge(
    code: str, *, name: str, platform: str, token: str = "", active_bridge_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Redeem a code. A bridge that is already paired keeps its identity."""
    pairing = _pairings.get(_hash(code.strip().upper()))
    if not pairing or pairing.bridge_id or pairing.redeeming or pairing.expires_at <= time.time():
        raise HTTPException(status_code=400, detail="连接码无效或已过期，请在网页重新获取")

    async def redeem():
        result = await run_blocking(
            "local_agent_pair", _commit_pairing, pairing, name, platform, token, active_bridge_id,
        )
        pairing.bridge_id = result["bridgeId"]
        return result

    # Reserve on the event loop before yielding. SQLite contention must not
    # stall polls or permit a second redemption during the write.
    pairing.redeeming = True
    try:
        return await finish_before_cancel(redeem())
    finally:
        pairing.redeeming = False


def _commit_pairing(
    pairing: Pairing, name: str, platform: str, token: str, active_bridge_id: Optional[str],
) -> Dict[str, Any]:
    store = get_state_store()
    with store.transaction() as db:
        user = _active_user(pairing.user_id, connection=db)
        if not user:
            raise HTTPException(status_code=403, detail="账号不可用")
        if pairing.token_version != user.tokenVersion or pairing.role != user.role or pairing.expires_at <= time.time():
            raise HTTPException(status_code=400, detail="连接码无效或已过期，请在网页重新获取")
        ensure_enabled(user)
        known = store.get_local_agent_bridge(token_hash=_hash(token), connection=db) if token else None
        if token and not known:
            raise HTTPException(status_code=401, detail="连接已被移除")
        # The token identifies the device. The optional process hint can
        # only restrict pairing, including after a relay restart. Older
        # bridges omit it, so also check the device's current poll.
        same_owner = known is not None and known["userId"] == user.id
        live = _connections.get(known["id"]) if known else None
        if ((active_bridge_id and (not same_owner or known["id"] != active_bridge_id))
                or (not same_owner and live and live.online)):
            raise HTTPException(409, "请先在原窗口停止桥接，等待电脑离线后再切换账号")
        if same_owner:
            result = {"bridgeId": known["id"], "account": user.email}
        else:
            if len(store.list_local_agent_bridges(user.id, connection=db)) >= MAX_BRIDGES_PER_USER:
                raise HTTPException(status_code=409, detail=f"最多连接 {MAX_BRIDGES_PER_USER} 台电脑，请先在网页移除不用的")
            bridge_id, new_token = secrets.token_urlsafe(12), f"dab_{secrets.token_urlsafe(32)}"
            store.create_local_agent_bridge(
                bridge_id=bridge_id, user_id=user.id, token_hash=_hash(new_token), name=name, platform=platform,
                now=time.time(), connection=db,
            )
            result = {"bridgeId": bridge_id, "token": new_token, "account": user.email}
    return result


def authenticate_bridge(token: str) -> Dict[str, Any]:
    bridge = get_state_store().get_local_agent_bridge(token_hash=_hash(token)) if token else None
    user = _active_user(bridge["userId"]) if bridge else None
    if not bridge or not user:
        raise HTTPException(status_code=401, detail="连接已被移除")
    ensure_enabled(user)
    return bridge


# ---------------------------------------------------------------------------
# Bridges
# ---------------------------------------------------------------------------

def list_bridges(user_id: str) -> List[Dict[str, Any]]:
    result = []
    for bridge in get_state_store().list_local_agent_bridges(user_id):
        live = _connections.get(bridge["id"])
        online = bool(live and live.online)
        result.append({
            "id": bridge["id"], "name": bridge["name"], "platform": bridge["platform"],
            "createdAt": bridge["createdAt"], "online": online,
            "version": live.version if online else "", "agents": live.agents if online else [],
            "quickStart": live.quick_start if live else None,
        })
    return result


def remove_bridge(user: UserRecord, bridge_id: str) -> None:
    store = get_state_store()
    with store.transaction() as db:
        current = _active_user(user.id, connection=db)
        if not current or current.tokenVersion != user.tokenVersion or current.role != user.role:
            raise HTTPException(status_code=401, detail="授权已变更，请重新登录")
        ensure_enabled(current)
        if not store.delete_local_agent_bridge(bridge_id, user_id=user.id, connection=db):
            raise HTTPException(status_code=404, detail="电脑不存在或已移除")


def _reject_pending(connection: Connection, reason: str) -> None:
    connection.commands.clear()
    for call in connection.calls.values():
        if not call.future.done():
            call.future.set_exception(HTTPException(status_code=409, detail=reason))
    connection.wake.set()


def drop_connection(bridge_id: str) -> None:
    """End a removed bridge's waiting poll and calls (event loop only)."""
    connection = _connections.pop(bridge_id, None)
    if not connection:
        return
    _reject_pending(connection, "这台电脑的连接已被移除")


async def disconnect_bridge(user: UserRecord, bridge_id: str) -> None:
    """Retire just the running process. Even older bridges exit on poll 409.

    Like removal this only revokes access. It never issues an agent command,
    deletes the pairing, or gives the account a way to start a local process.
    """
    connection = _connections.get(bridge_id)
    if not connection or connection.user_id != user.id:
        raise HTTPException(404, "电脑已离线或已移除")
    instance = connection.instance
    owner = await _current_owner(connection)
    if (owner.tokenVersion, owner.role) != (user.tokenVersion, user.role):
        raise HTTPException(401, "授权已变更，请重新登录")
    if instance != connection.instance:
        raise HTTPException(409, "电脑已重新连接，请确认后再断开")
    connection.retired.add(instance)
    _reject_pending(connection, "这台电脑已断开，正在处理的操作请核对结果")
    event_bus.publish(topic(user.id), {"type": "bridges"})


async def _current_owner(connection: Connection) -> UserRecord:
    """Recheck both ends only when a command or answer is about to cross."""
    store = get_state_store()
    for _ in range(2):
        revision = store.session_revision(connection.user_id)
        row = await run_blocking("local_agent_owner", store.local_agent_owner, connection.bridge_id)
        if (not row or row["id"] != connection.user_id
                or _connections.get(connection.bridge_id) is not connection):
            raise HTTPException(status_code=401, detail="连接已被移除")
        if revision is store.session_revision(connection.user_id):
            user = UserRecord(**row)
            ensure_enabled(user)
            return user
    # A 409 tells the bridge that it was superseded and must exit. A busy
    # permission check is transient, so let the bridge reconnect instead.
    raise HTTPException(status_code=503, detail="账号状态正在变更，请稍后再试")


async def poll(
    bridge: Dict[str, Any], *, instance: str, version: str, agents: List[Dict[str, Any]],
    disconnected: Callable[[], Awaitable[bool]], instance_on_send: bool = False, quick_start: bool = False,
) -> List[Dict[str, str]]:
    """Wait for commands. Only the newest poll of the newest bridge process gets them."""
    connection = _connections.get(bridge["id"])
    if connection is None:
        connection = _connections[bridge["id"]] = Connection(bridge["id"], bridge["userId"], instance=instance)
    if instance == connection.instance and instance in connection.retired:
        raise HTTPException(status_code=409, detail="已从网页断开连接")
    if instance in connection.retired:
        raise HTTPException(status_code=409, detail="另一个桥接已接管这台电脑的连接")
    replaced = connection.instance != instance
    if replaced:
        connection.retired.add(connection.instance)
        connection.instance = instance
        _reject_pending(connection, "另一个桥接已接管连接，请重新核对指令结果")
    connection.instance_on_send = instance_on_send
    announce = (replaced or not connection.online or connection.version != version
                or connection.agents != agents or connection.quick_start != quick_start)
    connection.version, connection.agents, connection.quick_start = version, agents, quick_start
    # Send an earlier poll home: its network connection may be gone.
    connection.wake.set()
    wake = connection.wake = asyncio.Event()
    connection.generation += 1
    generation = connection.generation
    connection.polling = True
    if announce:
        event_bus.publish(topic(connection.user_id), {"type": "bridges"})
    try:
        deadline = time.monotonic() + POLL_SECONDS
        while not connection.commands and not wake.is_set() and time.monotonic() < deadline:
            try:
                await asyncio.wait_for(wake.wait(), timeout=min(POLL_CHECK_SECONDS, POLL_SECONDS))
            except asyncio.TimeoutError:
                if await disconnected():
                    return []
        closed = await disconnected()
        if not _current_poll(connection, instance, generation) or closed or not connection.commands:
            return []
        # A disconnect, takeover, or newer poll can happen during any await.
        # Only release the commands checked by this poll, never later arrivals.
        batch = list(connection.commands)
        for command in batch:
            pending = connection.calls.get(command["id"])
            if pending and pending.disconnected and await pending.disconnected() and not pending.future.done():
                pending.future.set_exception(HTTPException(409, "浏览器已断开，指令未发送"))
        try:
            owner = await _current_owner(connection)
        except HTTPException:
            if _current_poll(connection, instance, generation):
                _reject_pending(connection, "授权或连接已变更，指令未发送")
            raise
        if not _current_poll(connection, instance, generation):
            return []
        checked = {item["id"] for item in batch}
        connection.commands = [item for item in connection.commands if item["id"] not in checked]
        ready = []
        for command in batch:
            pending = connection.calls.get(command["id"])
            if pending and not pending.future.done():
                if pending.authorized(owner):
                    ready.append(command)
                else:
                    pending.future.set_exception(HTTPException(401, "登录已失效，指令未发送"))
        return ready
    finally:
        if connection.generation == generation:
            connection.polling = False
            connection.seen_at = time.monotonic()


def _current_poll(connection: Connection, instance: str, generation: int) -> bool:
    if _connections.get(connection.bridge_id) is not connection:
        raise HTTPException(status_code=401, detail="连接已被移除")
    if connection.instance != instance:
        raise HTTPException(status_code=409, detail="另一个桥接已接管这台电脑的连接")
    if instance in connection.retired:
        raise HTTPException(status_code=409, detail="已从网页断开连接")
    return connection.generation == generation


def receive(
    bridge: Dict[str, Any], *, replies: List[Dict[str, Any]], events: List[Dict[str, Any]],
    instance: Optional[str] = None,
) -> None:
    connection = _connections.get(bridge["id"])
    if connection is None:
        return
    if connection.instance in connection.retired:
        # A fresh process probes /send with an empty body before its first poll.
        if replies or events:
            raise HTTPException(409, "这台电脑已断开")
        return
    if ((replies or events) and (instance is not None or connection.instance_on_send)
            and instance != connection.instance):
        raise HTTPException(status_code=409, detail="另一个桥接已接管这台电脑的连接")
    connection.seen_at = time.monotonic()
    for reply in replies:
        call = connection.calls.get(str(reply.get("id") or ""))
        if call and not call.future.done():
            call.future.set_result(reply)
    for event in events:
        event_bus.publish(topic(connection.user_id), {"type": "update", "bridgeId": bridge["id"], "event": event})


async def call(
    user: UserRecord, bridge_id: str, *, payload: str, signature: str,
    session_expires_at: Optional[float] = None, disconnected: Optional[Callable[[], Awaitable[bool]]] = None,
) -> Any:
    """Forward one signed command and wait for the bridge's answer."""
    connection = _connections.get(bridge_id)
    if not connection or connection.user_id != user.id or not connection.online:
        raise HTTPException(status_code=409, detail="电脑离线，请确认桥接程序正在运行")
    if len(connection.calls) >= MAX_PENDING_COMMANDS:
        raise HTTPException(status_code=429, detail="等待处理的指令太多，请稍后再试")
    command_id = secrets.token_urlsafe(12)
    waiting: "asyncio.Future[Dict[str, Any]]" = asyncio.get_running_loop().create_future()
    instance = connection.instance
    pending = PendingCall(waiting, user.tokenVersion, user.role, session_expires_at, disconnected)
    connection.calls[command_id] = pending
    connection.commands.append({"id": command_id, "payload": payload, "signature": signature})
    connection.wake.set()
    try:
        reply = await asyncio.wait_for(waiting, timeout=CALL_TIMEOUT_SECONDS)
    except asyncio.TimeoutError as exc:
        raise HTTPException(status_code=504, detail="本机 Agent 没有及时响应。请检查本机网络和登录状态，或断开后重新连接。") from exc
    finally:
        connection.calls.pop(command_id, None)
        connection.commands = [item for item in connection.commands if item["id"] != command_id]
    if not pending.authorized(await _current_owner(connection)):
        raise HTTPException(status_code=401, detail="授权已变更，请重新登录")
    if instance != connection.instance or instance in connection.retired:
        raise HTTPException(status_code=409, detail="电脑连接已变更，请核对指令结果")
    if reply.get("error"):
        raise HTTPException(status_code=422, detail=str(reply["error"])[:1000])
    return reply.get("result")
