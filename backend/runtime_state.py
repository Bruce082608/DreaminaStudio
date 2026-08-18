"""Process-local mutable state shared across the application.

Everything here is an in-memory cache or coordination primitive; the SQLite
StateStore remains the source of truth for durable data.
"""
import asyncio
import threading
from typing import Dict, List

try:
    from .schemas import AgentRun, Cookie, Shot, UploadedReference
    from .event_bus import EventBus
except ImportError:  # pragma: no cover - flat layout fallback
    from schemas import AgentRun, Cookie, Shot, UploadedReference
    from event_bus import EventBus

# ==========================================
# In-Memory Database / State
# ==========================================

cookie_pool: Dict[str, Cookie] = {
    "cookie-1": Cookie(
        id="cookie-1",
        alias="主账号_VIP (即梦)",
        value="sessionid_ss=vip_cookie_hash_01_a9f3b...",
        status="active",
        activeTasks=0,
        failCount=0
    ),
    "cookie-2": Cookie(
        id="cookie-2",
        alias="备用号_01 (即梦)",
        value="sessionid_ss=free_cookie_hash_02_bc482...",
        status="active",
        activeTasks=0,
        failCount=0
    )
}

shots_db: Dict[str, Shot] = {}
task_queue: asyncio.Queue = asyncio.Queue()
active_workers = []
agent_runs: Dict[str, AgentRun] = {}
agent_run_idempotency: Dict[str, str] = {}
agent_submission_lock = asyncio.Lock()
uploaded_references: Dict[str, UploadedReference] = {}
_data_lock = threading.RLock()

# Realtime fan-out: SSE streams subscribe per-user instead of polling the DB.
event_bus = EventBus()
