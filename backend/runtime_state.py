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

# Realtime fan-out: SSE streams subscribe per-user instead of polling the DB.
event_bus = EventBus()
