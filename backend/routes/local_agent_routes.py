"""HTTP endpoints of 「我的 agent」 (/local-agent/*): see ``local_agent``."""
import asyncio
import json
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

try:
    from .. import local_agent
    from ..auth import request_client_ip
    from ..deps import get_current_user, session_events
    from ..runtime_state import event_bus
    from ..performance import run_blocking
    from ..schemas import UserRecord
    from ..security_utils import BoundedFailureLimiter
except ImportError:  # pragma: no cover - flat layout fallback
    import local_agent
    from auth import request_client_ip
    from deps import get_current_user, session_events
    from runtime_state import event_bus
    from performance import run_blocking
    from schemas import UserRecord
    from security_utils import BoundedFailureLimiter

router = APIRouter(prefix="/local-agent", tags=["local-agent"])

MAX_COMMAND_CHARS = 8_000_000  # up to four downscaled images
MAX_BATCH = 100
HEARTBEAT_SECONDS = 15
pairing_limiter = BoundedFailureLimiter(window_seconds=3600, max_attempts=30)
code_failure_limiter = BoundedFailureLimiter(window_seconds=900, max_attempts=10)


def agent_user(current_user: UserRecord = Depends(get_current_user)) -> UserRecord:
    local_agent.ensure_enabled(current_user)
    return current_user


def bridge_token(authorization: Optional[str] = Header(default=None)) -> str:
    scheme, _, value = (authorization or "").partition(" ")
    return value.strip() if scheme.lower() == "bearer" else ""



# --- web page -------------------------------------------------------------

@router.get("/bridges")
def list_bridges(user: UserRecord = Depends(agent_user)) -> Dict[str, Any]:
    return {"bridges": local_agent.list_bridges(user.id)}


@router.post("/pairings")
async def create_pairing(request: Request, user: UserRecord = Depends(agent_user)) -> Dict[str, Any]:
    allowed, retry_after = pairing_limiter.is_allowed(user.id)
    if not allowed:
        raise HTTPException(status_code=429, detail="操作太频繁，请稍后再试", headers={"Retry-After": str(retry_after)})
    pairing_limiter.record_failure(user.id)
    return local_agent.create_pairing(user, session_expires_at=request.state.session_expires_at)


@router.get("/pairings/{pairing_id}")
async def get_pairing(pairing_id: str, user: UserRecord = Depends(agent_user)) -> Dict[str, Any]:
    return local_agent.pairing_status(user, pairing_id)


@router.delete("/bridges/{bridge_id}")
async def remove_bridge(bridge_id: str, user: UserRecord = Depends(agent_user)) -> Dict[str, bool]:
    await run_blocking("local_agent_remove", local_agent.remove_bridge, user, bridge_id)
    local_agent.drop_connection(bridge_id)
    return {"removed": True}


@router.post("/bridges/{bridge_id}/disconnect")
async def disconnect_bridge(bridge_id: str, user: UserRecord = Depends(agent_user)) -> Dict[str, bool]:
    await local_agent.disconnect_bridge(user, bridge_id)
    return {"disconnected": True}


class Command(BaseModel):
    payload: str = Field(min_length=2, max_length=MAX_COMMAND_CHARS)
    signature: str = Field(min_length=20, max_length=100)


@router.post("/bridges/{bridge_id}/call")
async def call_bridge(request: Request, bridge_id: str, command: Command, user: UserRecord = Depends(agent_user)) -> Dict[str, Any]:
    result = await local_agent.call(
        user, bridge_id, payload=command.payload, signature=command.signature,
        session_expires_at=request.state.session_expires_at, disconnected=request.is_disconnected,
    )
    return {"result": result}


@router.get("/events")
async def events(request: Request, user: UserRecord = Depends(agent_user)) -> StreamingResponse:
    topic = local_agent.topic(user.id)

    async def stream():
        queue = event_bus.subscribe(topic, reconnect_on_overflow=True)
        shown = None
        try:
            yield "retry: 2000\n\n"
            while not await request.is_disconnected():
                # Also after a quiet spell: a computer that goes offline sends nothing.
                bridges = await run_blocking("local_agent_list", local_agent.list_bridges, user.id)
                if bridges != shown:
                    shown = bridges
                    yield f"data: {json.dumps({'type': 'bridges', 'bridges': bridges}, ensure_ascii=False)}\n\n"
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=HEARTBEAT_SECONDS)
                    while event is not None and event["type"] != "bridges":
                        yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                        event = await asyncio.wait_for(queue.get(), timeout=HEARTBEAT_SECONDS)
                    if event is None:
                        return
                except asyncio.TimeoutError:
                    yield ": heartbeat\n\n"
        finally:
            event_bus.unsubscribe(topic, queue)

    return StreamingResponse(
        session_events(request, user, stream(), authorize=local_agent.ensure_enabled),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )


# --- bridge program ---------------------------------------------------------

class PairRequest(BaseModel):
    code: str = Field(min_length=6, max_length=40)
    activeBridgeId: Optional[str] = Field(default=None, min_length=1, max_length=64)
    name: str = Field(default="我的电脑", max_length=60)
    platform: str = Field(default="", max_length=20)
    version: str = Field(default="", max_length=20)


@router.post("/bridge/pair")
async def pair(payload: PairRequest, request: Request, token: str = Depends(bridge_token)) -> Dict[str, Any]:
    ip = request_client_ip(request)
    allowed, retry_after = code_failure_limiter.is_allowed(ip)
    if not allowed:
        raise HTTPException(status_code=429, detail="尝试次数过多，请稍后再试", headers={"Retry-After": str(retry_after)})
    try:
        return await local_agent.pair_bridge(
            payload.code, name=payload.name.strip() or "我的电脑", platform=payload.platform, token=token,
            active_bridge_id=payload.activeBridgeId,
        )
    except HTTPException as exc:
        if exc.status_code == 400:
            code_failure_limiter.record_failure(ip)
        raise


class AgentInfo(BaseModel):
    id: str = Field(max_length=40)
    name: str = Field(max_length=60)
    problem: str = Field(default="", max_length=400)
    images: bool = False
    history: bool = True


class PollRequest(BaseModel):
    instance: str = Field(min_length=8, max_length=64)
    instanceOnSend: bool = False
    quickStart: bool = False
    version: str = Field(default="", max_length=20)
    agents: List[AgentInfo] = Field(default_factory=list, max_length=20)


@router.post("/bridge/poll")
async def poll(payload: PollRequest, request: Request, token: str = Depends(bridge_token)) -> Dict[str, Any]:
    bridge = await run_blocking("local_agent_auth", local_agent.authenticate_bridge, token)
    commands = await local_agent.poll(
        bridge, instance=payload.instance, version=payload.version,
        agents=[agent.model_dump() for agent in payload.agents], disconnected=request.is_disconnected,
        instance_on_send=payload.instanceOnSend, quick_start=payload.quickStart,
    )
    return {"commands": commands}


class SendRequest(BaseModel):
    instance: Optional[str] = Field(default=None, min_length=8, max_length=64)
    replies: List[Dict[str, Any]] = Field(default_factory=list, max_length=MAX_BATCH)
    events: List[Dict[str, Any]] = Field(default_factory=list, max_length=MAX_BATCH)


@router.post("/bridge/send")
async def send(payload: SendRequest, token: str = Depends(bridge_token)) -> Dict[str, bool]:
    bridge = await run_blocking("local_agent_auth", local_agent.authenticate_bridge, token)
    local_agent.receive(bridge, replies=payload.replies, events=payload.events, instance=payload.instance)
    return {"ok": True}
