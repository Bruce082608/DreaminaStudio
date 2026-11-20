"""Process-local mutable state shared across the application.

Everything here is an in-memory cache or coordination primitive; the SQLite
StateStore remains the source of truth for durable data.
"""
import asyncio
import threading
from typing import Dict

try:
    from .schemas import AgentRun, Shot, UploadedReference
    from .event_bus import EventBus
except ImportError:  # pragma: no cover - flat layout fallback
    from schemas import AgentRun, Shot, UploadedReference
    from event_bus import EventBus

# ==========================================
# In-Memory Database / State
# ==========================================

shots_db: Dict[str, Shot] = {}
active_workers = []
agent_runs: Dict[str, AgentRun] = {}
agent_run_idempotency: Dict[str, str] = {}
agent_submission_lock = asyncio.Lock()
uploaded_references: Dict[str, UploadedReference] = {}
_data_lock = threading.RLock()

# Bounded striped locks coordinate short persistence/deletion operations across
# the event-loop writer threads and synchronous HTTP handlers.
_run_state_locks = [threading.RLock() for _ in range(64)]


def run_state_lock(run_id: str):
    return _run_state_locks[hash(run_id) % len(_run_state_locks)]

# Realtime fan-out: SSE streams subscribe per-user instead of polling the DB.
event_bus = EventBus()
