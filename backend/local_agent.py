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
    from .runtime_state import event_bus
    from .roles import is_admin_role
    from .schemas import UserRecord
    from .state_store import RecordNotFoundError
except ImportError:  # pragma: no cover - flat layout fallback
    import app_config
    from app_config import get_state_store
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
    expires_at: float
    bridge_id: Optional[str] = None


@dataclass
class Connection:
    bridge_id: str
    user_id: str
    instance: str = ""
    # Bridge processes that a newer one on the same computer has replaced.
    retired: Set[str] = field(default_factory=set)
    seen_at: float = 0.0
    generation: int = 0
    polling: bool = False
    version: str = ""
    agents: List[Dict[str, Any]] = field(default_factory=list)
    commands: List[Dict[str, str]] = field(default_factory=list)
    wake: asyncio.Event = field(default_factory=asyncio.Event)
    calls: Dict[str, "asyncio.Future[Dict[str, Any]]"] = field(default_factory=dict)

    @property
    def online(self) -> bool:
        return self.polling or time.monotonic() - self.seen_at < ONLINE_SECONDS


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

def create_pairing(user: UserRecord) -> Dict[str, Any]:
    now = time.time()
    for key, pairing in list(_pairings.items()):
        # One open code per user: a new one replaces the last.
        if pairing.expires_at <= now or (pairing.user_id == user.id and not pairing.bridge_id):
            del _pairings[key]
    code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(12))
    pairing = Pairing(id=secrets.token_urlsafe(12), user_id=user.id, expires_at=now + PAIRING_SECONDS)
    _pairings[_hash(code)] = pairing
    return {"id": pairing.id, "code": code, "expiresIn": PAIRING_SECONDS}


def pairing_status(user: UserRecord, pairing_id: str) -> Dict[str, Any]:
    for pairing in _pairings.values():
        if pairing.id == pairing_id and pairing.user_id == user.id and pairing.expires_at > time.time():
            return {"status": "paired" if pairing.bridge_id else "waiting", "bridgeId": pairing.bridge_id}
    return {"status": "expired", "bridgeId": None}


def _active_user(user_id: str) -> Optional[UserRecord]:
    try:
        user = UserRecord(**get_state_store().get_user(user_id=user_id))
    except RecordNotFoundError:
        return None
    return user if user.status == "active" else None


def pair_bridge(code: str, *, name: str, platform: str, token: str = "") -> Dict[str, Any]:
    """Redeem a code. A bridge that is already paired keeps its identity."""
    pairing = _pairings.get(_hash(code.strip().upper()))
    if not pairing or pairing.bridge_id or pairing.expires_at <= time.time():
        raise HTTPException(status_code=400, detail="连接码无效或已过期，请在网页重新获取")
    user = _active_user(pairing.user_id)
    if not user:
        raise HTTPException(status_code=403, detail="账号不可用")
    ensure_enabled(user)
    store = get_state_store()
    known = store.get_local_agent_bridge(token_hash=_hash(token)) if token else None
    if token and not known:
        raise HTTPException(status_code=401, detail="连接已被移除")
    if known and known["userId"] == user.id:
        pairing.bridge_id = known["id"]
        return {"bridgeId": known["id"], "account": user.email}
    if len(store.list_local_agent_bridges(user.id)) >= MAX_BRIDGES_PER_USER:
        raise HTTPException(status_code=409, detail=f"最多连接 {MAX_BRIDGES_PER_USER} 台电脑，请先在网页移除不用的")
    bridge_id, new_token = secrets.token_urlsafe(12), f"dab_{secrets.token_urlsafe(32)}"
    store.create_local_agent_bridge(
        bridge_id=bridge_id, user_id=user.id, token_hash=_hash(new_token), name=name, platform=platform, now=time.time(),
    )
    pairing.bridge_id = bridge_id
    return {"bridgeId": bridge_id, "token": new_token, "account": user.email}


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
        })
    return result


def remove_bridge(user_id: str, bridge_id: str) -> None:
    if not get_state_store().delete_local_agent_bridge(bridge_id, user_id=user_id):
        raise HTTPException(status_code=404, detail="电脑不存在或已移除")


def drop_connection(bridge_id: str) -> None:
    """End a removed bridge's waiting poll and calls (event loop only)."""
    connection = _connections.pop(bridge_id, None)
    if not connection:
        return
    for call in connection.calls.values():
        if not call.done():
            call.set_exception(HTTPException(status_code=409, detail="这台电脑的连接已被移除"))
    connection.wake.set()


async def poll(
    bridge: Dict[str, Any], *, instance: str, version: str, agents: List[Dict[str, Any]],
    disconnected: Callable[[], Awaitable[bool]],
) -> List[Dict[str, str]]:
    """Wait for commands. Only the newest poll of the newest bridge process gets them."""
    connection = _connections.get(bridge["id"])
    if connection is None:
        connection = _connections[bridge["id"]] = Connection(bridge["id"], bridge["userId"], instance=instance)
    if instance in connection.retired:
        raise HTTPException(status_code=409, detail="另一个桥接已接管这台电脑的连接")
    if connection.instance != instance:
        connection.retired.add(connection.instance)
        connection.instance = instance
        connection.commands.clear()
    announce = not connection.online or (connection.version, connection.agents) != (version, agents)
    connection.version, connection.agents = version, agents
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
                    break
        if _connections.get(bridge["id"]) is not connection:
            raise HTTPException(status_code=401, detail="连接已被移除")
        if connection.instance != instance:
            raise HTTPException(status_code=409, detail="另一个桥接已接管这台电脑的连接")
        if connection.generation != generation or await disconnected():
            return []
        commands, connection.commands = connection.commands, []
        return commands
    finally:
        if connection.generation == generation:
            connection.polling = False
            connection.seen_at = time.monotonic()


def receive(bridge: Dict[str, Any], *, replies: List[Dict[str, Any]], events: List[Dict[str, Any]]) -> None:
    connection = _connections.get(bridge["id"])
    if connection is None:
        return
    connection.seen_at = time.monotonic()
    for reply in replies:
        call = connection.calls.get(str(reply.get("id") or ""))
        if call and not call.done():
            call.set_result(reply)
    for event in events:
        event_bus.publish(topic(connection.user_id), {"type": "update", "bridgeId": bridge["id"], "event": event})


async def call(user: UserRecord, bridge_id: str, *, payload: str, signature: str) -> Any:
    """Forward one signed command and wait for the bridge's answer."""
    connection = _connections.get(bridge_id)
    if not connection or connection.user_id != user.id or not connection.online:
        raise HTTPException(status_code=409, detail="电脑离线，请确认桥接程序正在运行")
    if len(connection.calls) >= MAX_PENDING_COMMANDS:
        raise HTTPException(status_code=429, detail="等待处理的指令太多，请稍后再试")
    command_id = secrets.token_urlsafe(12)
    waiting: "asyncio.Future[Dict[str, Any]]" = asyncio.get_running_loop().create_future()
    connection.calls[command_id] = waiting
    connection.commands.append({"id": command_id, "payload": payload, "signature": signature})
    connection.wake.set()
    try:
        reply = await asyncio.wait_for(waiting, timeout=CALL_TIMEOUT_SECONDS)
    except asyncio.TimeoutError as exc:
        connection.commands = [item for item in connection.commands if item["id"] != command_id]
        raise HTTPException(status_code=504, detail="本机 agent 没有及时响应，请查看电脑上桥接窗口的提示") from exc
    finally:
        connection.calls.pop(command_id, None)
    if reply.get("error"):
        raise HTTPException(status_code=422, detail=str(reply["error"])[:1000])
    return reply.get("result")
