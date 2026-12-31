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
# Keep the same two-column identity as SQLite, including imported IDs and
# client-supplied keys that can themselves contain separators.
agent_run_idempotency: Dict[tuple[str, str], str] = {}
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

ACTIVE_CACHE_RUN_STATUSES = frozenset({"queued", "generating", "reconciling"})
MAX_CACHED_TERMINAL_RUNS = 200
MAX_CACHED_IDEMPOTENCY_KEYS = 2000


def refund_pending(run: AgentRun) -> bool:
    return bool(
        run.status == "failed" and run.stage != "manual_reconciliation"
        and run.creditChargedAt and not run.creditRefundedAt and run.creditCost > 0
    )


def evict_terminal_run_cache(
    *,
    protected_run_ids=None,
    max_terminal_runs: int | None = None,
    max_idempotency_keys: int | None = None,
) -> int:
    """Bound in-memory terminal runs, shots, and idempotency keys (SQLite is source of truth)."""
    with _data_lock:
        limit_runs = MAX_CACHED_TERMINAL_RUNS if max_terminal_runs is None else max(0, int(max_terminal_runs))
        limit_keys = MAX_CACHED_IDEMPOTENCY_KEYS if max_idempotency_keys is None else max(0, int(max_idempotency_keys))
        protected = set(protected_run_ids or ())
        terminal = [
            (run_id, run)
            for run_id, run in agent_runs.items()
            if getattr(run, "status", None) not in ACTIVE_CACHE_RUN_STATUSES and run_id not in protected
            and not refund_pending(run)
        ]
        evicted = 0
        if len(terminal) > limit_runs:
            terminal.sort(key=lambda item: (float(getattr(item[1], "updatedAt", 0) or 0), item[0]))
            for run_id, run in terminal[: len(terminal) - limit_runs]:
                agent_runs.pop(run_id, None)
                for scene in getattr(run, "scenes", ()) or ():
                    shots_db.pop(scene.id, None)
                if getattr(run, "idempotencyKey", None):
                    agent_run_idempotency.pop((run.userId, run.idempotencyKey), None)
                evicted += 1
        if len(agent_run_idempotency) > limit_keys:
            for key, target_run_id in list(agent_run_idempotency.items()):
                if len(agent_run_idempotency) <= limit_keys:
                    break
                if target_run_id not in agent_runs:
                    agent_run_idempotency.pop(key, None)
        return evicted
