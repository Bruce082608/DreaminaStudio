import asyncio
import bisect
import collections
import inspect
import json
import logging
import math
import os
import random
import threading
import time
from dataclasses import dataclass, field, replace
from typing import Any, Awaitable, Callable, Iterable, Optional


logger = logging.getLogger("dreamina_scheduler")


class QueueCapacityError(RuntimeError):
    pass


@dataclass(frozen=True)
class GenerationAccount:
    id: str
    backend: str = "auto"
    max_concurrency: int = 1
    command: tuple[str, ...] = ()
    env: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class GenerationTask:
    run_id: str
    scene_id: str
    owner_id: Optional[str] = None
    attempt: int = 1
    enqueued_at: float = field(default_factory=time.time)
    # True when the task type can only run on the official dreamina CLI, so
    # accounts that merely hold a legacy npm-CLI login must not pick it up.
    requires_official: bool = False
    bypass_queue: bool = False
    # True for administrator submissions on external/provider lanes so they
    # execute concurrently without waiting behind fixed provider worker slots.
    bypass_concurrency: bool = False
    # "jimeng" for the CLI account pool; external providers ("ark",
    # "comfyui") run on their own FIFO queues served by virtual accounts.
    provider: str = "jimeng"


JIMENG_ACCOUNT_BACKENDS = frozenset({"auto", "dreamina", "legacy"})
# Initial per-task duration estimates for external provider lanes.
DEFAULT_PROVIDER_TASK_SECONDS = {"ark": 180.0, "minimax": 240.0, "comfyui": 330.0, "novel": 180.0, "zexi": 180.0}


def account_provider(account: GenerationAccount) -> str:
    """Provider served by an account: Jimeng CLI backends or a virtual lane."""
    backend = (account.backend or "auto").strip().lower()
    return "jimeng" if backend in JIMENG_ACCOUNT_BACKENDS else backend


# (provider, parallel): one dispatch lane per provider and mode.
LaneKey = tuple


@dataclass
class _ScheduledTask:
    task: GenerationTask
    settled: bool = False
    cancelling: bool = False
    state: str = "queued"
    queue_order: int = 0
    started_at: Optional[float] = None
    # Capacity group on the parallel lane ("video" / "image"): the upstream
    # quota is counted separately per media kind.
    group: str = ""


def _positive_int(value: Any, default: int, maximum: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return max(1, min(parsed, maximum))


def load_generation_accounts(environment: Optional[dict[str, str]] = None) -> list[GenerationAccount]:
    env = environment if environment is not None else os.environ
    raw_config = (env.get("DREAMINA_ACCOUNTS_JSON") or "").strip()
    if not raw_config:
        return [
            GenerationAccount(
                id="primary",
                backend="auto",
                max_concurrency=_positive_int(
                    env.get("DREAMINA_ACCOUNT_CONCURRENCY", "1"),
                    default=1,
                    maximum=10,
                ),
            )
        ]

    try:
        parsed = json.loads(raw_config)
    except json.JSONDecodeError as exc:
        raise ValueError("DREAMINA_ACCOUNTS_JSON must be valid JSON") from exc
    if not isinstance(parsed, list) or not parsed:
        raise ValueError("DREAMINA_ACCOUNTS_JSON must be a non-empty JSON array")

    accounts: list[GenerationAccount] = []
    seen_ids: set[str] = set()
    for index, item in enumerate(parsed):
        if not isinstance(item, dict):
            raise ValueError(f"Dreamina account entry {index + 1} must be an object")
        account_id = str(item.get("id") or "").strip()
        if not account_id or account_id in seen_ids:
            raise ValueError("Every Dreamina account must have a unique non-empty id")
        backend = str(item.get("backend") or "auto").strip().lower()
        if backend not in {"auto", "dreamina", "legacy"}:
            raise ValueError(f"Unsupported CLI backend for account {account_id}: {backend}")
        command_value = item.get("command") or []
        if isinstance(command_value, str):
            command = (command_value,)
        elif isinstance(command_value, list) and all(isinstance(part, str) for part in command_value):
            command = tuple(part for part in command_value if part)
        else:
            raise ValueError(f"Account {account_id} command must be a string or string array")
        env_value = item.get("env") or {}
        if not isinstance(env_value, dict):
            raise ValueError(f"Account {account_id} env must be an object")
        account_env = {str(key): str(value) for key, value in env_value.items()}
        accounts.append(
            GenerationAccount(
                id=account_id,
                backend=backend,
                max_concurrency=_positive_int(item.get("maxConcurrency", 1), default=1, maximum=10),
                command=command,
                env=account_env,
            )
        )
        seen_ids.add(account_id)
    return accounts


async def _call_maybe_async(callback: Optional[Callable[..., Any]], *args: Any) -> None:
    if not callback:
        return
    result = callback(*args)
    if inspect.isawaitable(result):
        await result


class GenerationScheduler:
    """Dispatches generation tasks to accounts, one lane per provider and mode.

    A single dispatcher keeps every lane's pending tasks in queue order and
    hands each one to the account with the most free upstream capacity:

    * Jimeng ordinary lane: one task per account.
    * Jimeng parallel lane (VIP video / images): at most
      ``parallel_account_limit`` unfinished upstream tasks per account and
      capacity group, tightened automatically when the upstream answers 1310
      and relaxed again after a quiet period.
    * Provider lanes: ``max_concurrency`` per virtual account; administrator
      tasks on a provider's parallel lane are not limited.

    A task that already holds an upstream slot (``task_slot_holder``: it was
    submitted on that account) only ever runs on that account, needs no new
    slot, and is not delayed by submission cooldowns. Tasks that no account
    can take yet are skipped without blocking the tasks behind them.
    """

    def __init__(
        self,
        *,
        accounts: Iterable[GenerationAccount],
        executor: Callable[[GenerationTask, GenerationAccount], Awaitable[None]],
        failure_handler: Optional[
            Callable[[GenerationTask, GenerationAccount, Exception, bool], Any]
        ] = None,
        retry_predicate: Optional[Callable[[Exception], bool]] = None,
        max_pending: int = 1000,
        max_attempts: int = 3,
        retry_base_seconds: float = 2.0,
        circuit_breaker_failures: int = 3,
        circuit_breaker_cooldown_seconds: float = 30.0,
        estimated_task_seconds: float = 60.0,
        availability_predicate: Optional[Callable[[GenerationAccount], bool]] = None,
        task_availability_predicate: Optional[
            Callable[[GenerationTask, GenerationAccount], bool]
        ] = None,
        parallel_account_limit: Optional[int] = None,
        capacity_probe_seconds: float = 120.0,
        task_slot_holder: Optional[Callable[[GenerationTask], Optional[str]]] = None,
        capacity_group: Optional[Callable[[GenerationTask], str]] = None,
        task_compat_key: Optional[Callable[[GenerationTask], Any]] = None,
        dispatch_interval_seconds: float = 0.5,
    ) -> None:
        self.accounts = list(accounts)
        if not self.accounts:
            raise ValueError("At least one generation account is required")
        self.executor = executor
        self.failure_handler = failure_handler
        self.retry_predicate = retry_predicate or (lambda _: False)
        self.max_pending = max(1, max_pending)
        self.max_attempts = max(1, max_attempts)
        self.retry_base_seconds = max(0.01, retry_base_seconds)
        self.circuit_breaker_failures = max(1, circuit_breaker_failures)
        self.circuit_breaker_cooldown_seconds = max(0.1, circuit_breaker_cooldown_seconds)
        self._estimated_task_seconds = max(1.0, float(estimated_task_seconds))
        self.availability_predicate = availability_predicate or (lambda _: True)
        self.task_availability_predicate = task_availability_predicate or (lambda _task, _account: True)
        self.parallel_account_limit = (
            None if parallel_account_limit is None else max(1, int(parallel_account_limit))
        )
        self.capacity_probe_seconds = max(0.0, float(capacity_probe_seconds))
        self.task_slot_holder = task_slot_holder or (lambda _task: None)
        self.capacity_group = capacity_group or (lambda _task: "")
        # Tasks with the same non-None key are compatible with the same
        # accounts, so one dispatch pass checks each key once per account.
        self.task_compat_key = task_compat_key or (lambda _task: None)
        self.dispatch_interval_seconds = max(0.05, float(dispatch_interval_seconds))

        # Pending work per lane in queue order. Admission is bounded by logical
        # pending work; cancelled entries are pruned by the dispatcher.
        self._lanes: dict[LaneKey, list[_ScheduledTask]] = {}
        # Executing tasks per (account id, lane, capacity group).
        self._lane_active: dict[tuple[str, LaneKey, str], int] = {}
        self._running_launches: set[tuple[int, int]] = set()
        self._launch_counter = 0
        # Parallel-lane limits learned from upstream 1310 rejections.
        self._parallel_limits: dict[tuple[str, str], int] = {}
        self._limit_hit_at: dict[tuple[str, str], float] = {}
        self._limit_raised_at: dict[tuple[str, str], float] = {}
        self._last_dispatch: dict[str, float] = {}
        self._provider_task_seconds: dict[str, float] = dict(DEFAULT_PROVIDER_TASK_SECONDS)
        self._submit_lock = asyncio.Lock()
        self._idle = asyncio.Event()
        self._idle.set()
        # Dispatcher wake-up: a flag plus the future it currently awaits.
        self._wake_pending = False
        self._waiter: Optional[asyncio.Future] = None
        self._workers: list[asyncio.Task] = []
        self._execution_tasks: set[asyncio.Task] = set()
        self._retry_tasks: set[asyncio.Task] = set()
        self._started = False
        # The loop the dispatcher runs on; set by start(). Registering an
        # account from a sync route (a thread-pool thread) wakes it there.
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._claim_lock = threading.Lock()
        self._pending = 0
        self._active = 0
        self._completed = 0
        self._failed = 0
        self._retried = 0
        self._queue_order = 0
        self._scheduled_tasks: dict[int, _ScheduledTask] = {}
        self._account_state = {account.id: self._new_account_state() for account in self.accounts}

    @staticmethod
    def _new_account_state() -> dict[str, Any]:
        return {
            "active": 0,
            "serialActive": 0,
            "parallelActive": 0,
            "completed": 0,
            "failed": 0,
            "consecutiveFailures": 0,
            "parallelConsecutiveFailures": 0,
            "parallelCooldownUntil": 0.0,
            "cooldownUntil": 0.0,
        }

    @property
    def jimeng_accounts(self) -> list[GenerationAccount]:
        return [account for account in self.accounts if account_provider(account) == "jimeng"]

    def provider_accounts(self, provider: str) -> list[GenerationAccount]:
        return [account for account in self.accounts if account_provider(account) == provider]

    @property
    def total_concurrency(self) -> int:
        return len(self.jimeng_accounts)

    @property
    def available_concurrency(self) -> int:
        return sum(
            1
            for account in self.jimeng_accounts
            if self._is_account_available(account)
        )

    def provider_concurrency(self, provider: str) -> int:
        return sum(
            max(1, int(account.max_concurrency or 1))
            for account in self.provider_accounts(provider)
            if self._is_account_available(account)
        )

    def _is_account_available(self, account: GenerationAccount) -> bool:
        try:
            return bool(self.availability_predicate(account))
        except Exception:
            logger.exception("Generation account availability check failed for %s.", account.id)
            return False

    def _can_account_run_task(self, task: GenerationTask, account: GenerationAccount) -> bool:
        try:
            return bool(self.task_availability_predicate(task, account))
        except Exception:
            logger.exception(
                "Generation task compatibility check failed for account %s / scene %s.",
                account.id,
                task.scene_id,
            )
            return False

    def _slot_holder(self, task: GenerationTask) -> Optional[str]:
        try:
            holder = self.task_slot_holder(task)
        except Exception:
            logger.exception("Generation slot-holder lookup failed for scene %s.", task.scene_id)
            return None
        return str(holder) if holder else None

    def _task_group(self, task: GenerationTask) -> str:
        try:
            return str(self.capacity_group(task) or "")
        except Exception:
            logger.exception("Generation capacity-group lookup failed for scene %s.", task.scene_id)
            return ""

    def configure_startup_accounts(self, accounts: Iterable[GenerationAccount]) -> None:
        """Replace configuration placeholders with resolved profiles before dispatch."""
        if self._started or self._pending or self._workers:
            raise RuntimeError("Cannot change startup accounts on a live scheduler")
        resolved = list(accounts)
        if not resolved or len({a.id for a in resolved}) != len(resolved):
            raise ValueError("Startup requires unique account IDs across all generation providers")
        self._account_state = {a.id: self._new_account_state() for a in resolved}
        self.accounts = resolved
        self._parallel_limits.clear()
        self._limit_hit_at.clear()
        self._limit_raised_at.clear()
        self._last_dispatch.clear()

    def register_account(self, account: GenerationAccount) -> bool:
        if any(existing.id == account.id for existing in self.accounts):
            return False
        # State first: the dispatcher may pick the account as soon as it is listed.
        self._account_state[account.id] = self._new_account_state()
        self.accounts.append(account)
        self._wake_dispatcher()
        logger.info(
            "Generation account %s registered with %s slot(s).",
            account.id,
            max(1, int(account.max_concurrency or 1)) if account_provider(account) != "jimeng" else 1,
        )
        return True

    def unregister_account(self, account_id: str) -> bool:
        """Forget an idle account (an administrator deleted it).

        Call on the scheduler's loop. Raises RuntimeError while the account
        still executes work.
        """
        state = self._account_state.get(account_id)
        if state is None:
            return False
        if state["active"]:
            raise RuntimeError(f"Generation account {account_id} still has running tasks")
        self.accounts = [account for account in self.accounts if account.id != account_id]
        self._account_state.pop(account_id, None)
        for learned in (self._parallel_limits, self._limit_hit_at, self._limit_raised_at):
            for key in [key for key in learned if key[0] == account_id]:
                learned.pop(key, None)
        self._last_dispatch.pop(account_id, None)
        self._wake_dispatcher()
        logger.info("Generation account %s unregistered.", account_id)
        return True

    def _signal_wake(self) -> None:
        """Loop thread only: request a dispatch pass."""
        self._wake_pending = True
        waiter = self._waiter
        if waiter is not None and not waiter.done():
            waiter.set_result(None)

    def _wake_dispatcher(self) -> None:
        """Ask the dispatcher for a pass; safe to call from any thread."""
        loop = self._loop
        if loop is not None and not loop.is_closed():
            try:
                running = asyncio.get_running_loop()
            except RuntimeError:
                running = None
            if running is not loop:
                loop.call_soon_threadsafe(self._signal_wake)
                return
        self._signal_wake()

    def _schedule_wake(self, delay: float) -> None:
        if self._loop is not None and not self._loop.is_closed() and delay > 0:
            self._loop.call_later(delay + 0.01, self._signal_wake)

    async def start(self) -> None:
        if self._started:
            return
        self._loop = asyncio.get_running_loop()
        self._started = True
        self._wake_pending = True
        self._workers.append(asyncio.create_task(self._dispatch_loop(), name="dreamina-dispatcher"))
        logger.info(
            "Generation scheduler started with %s account(s), %s slot(s), max pending %s, "
            "parallel limit %s per account.",
            len(self.accounts),
            self.total_concurrency,
            self.max_pending,
            self.parallel_account_limit or "unlimited",
        )

    async def stop(self) -> None:
        self._started = False
        tasks = [*self._retry_tasks, *self._workers, *self._execution_tasks]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._retry_tasks.clear()
        self._workers.clear()
        self._execution_tasks.clear()
        for pending in self._lanes.values():
            for scheduled_task in pending:
                self._settle(scheduled_task, succeeded=False)
        self._lanes.clear()
        # An execution may have been cancelled before its coroutine entered;
        # it has no finally block to settle that claimed task.
        for scheduled_task in list(self._scheduled_tasks.values()):
            self._settle(scheduled_task, succeeded=False)

    async def submit_many(
        self,
        tasks: Iterable[GenerationTask],
        before_enqueue: Optional[Callable[[], Any]] = None,
        *,
        restoring: bool = False,
    ) -> int:
        if restoring and before_enqueue is not None:
            raise ValueError("Recovered tasks have already passed admission")
        pending_tasks = list(tasks)
        if not pending_tasks:
            return self._pending
        await self.start()
        async with self._submit_lock:
            if restoring:
                # A lowered queue limit must not prevent startup. Count all
                # previously admitted orders against capacity for new work.
                known = self.scheduled_run_ids()
                pending_tasks = [task for task in pending_tasks if task.run_id not in known]
                if not pending_tasks:
                    return self._pending
            elif self._pending + len(pending_tasks) > self.max_pending:
                raise QueueCapacityError(
                    f"Generation queue has {self._pending} pending item(s); "
                    f"cannot accept {len(pending_tasks)} more"
                )
            if before_enqueue:
                result = before_enqueue()
                if inspect.isawaitable(result):
                    await result
            self._pending += len(pending_tasks)
            self._idle.clear()
            for task in pending_tasks:
                scheduled_task = _ScheduledTask(task=task, group=self._task_group(task))
                self._scheduled_tasks[id(scheduled_task)] = scheduled_task
                self._enqueue(scheduled_task, keep_order=False)
            return self._pending

    async def wait_idle(self, timeout: Optional[float] = None) -> None:
        if timeout is None:
            await self._idle.wait()
            return
        await asyncio.wait_for(self._idle.wait(), timeout=timeout)

    def cancel_run(self, run_id: str, *, before_cancel: Optional[Callable[[], None]] = None) -> bool:
        """Reserve waiting work against dispatch while the caller commits a refund."""
        with self._claim_lock:
            reserved = [
                item for item in list(self._scheduled_tasks.values())
                if item.task.run_id == run_id and not item.settled and not item.cancelling
                and item.state in {"queued", "retrying"}
            ]
            if not reserved:
                return False
            for item in reserved:
                item.cancelling = True
        try:
            if before_cancel:
                before_cancel()
        except Exception:
            with self._claim_lock:
                for item in reserved:
                    item.cancelling = False
            self._wake_dispatcher()
            raise

        # FastAPI cancellation handlers can run on a worker thread. Tasks,
        # timers, counters and the idle event belong to the dispatch loop.
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if self._loop and running is not self._loop and self._loop.is_running():
            self._loop.call_soon_threadsafe(self._finish_cancel, reserved)
        else:
            self._finish_cancel(reserved)
        return True

    def _finish_cancel(self, reserved: list[_ScheduledTask]) -> None:
        for scheduled_task in reserved:
            if scheduled_task.settled:
                continue
            scheduled_task.settled = True
            scheduled_task.state = "cancelled"
            self._scheduled_tasks.pop(id(scheduled_task), None)
            self._pending = max(self._pending - 1, 0)
            for retry_task in list(self._retry_tasks):
                if getattr(retry_task, "scheduled_task_id", None) == id(scheduled_task):
                    retry_task.cancel()
        if self._pending == 0:
            self._idle.set()
        self._wake_dispatcher()

    def snapshot(self) -> dict[str, Any]:
        now = time.time()
        return {
            "started": self._started,
            "accountCount": len(self.accounts),
            "totalConcurrency": self.total_concurrency,
            "availableAccountCount": len([
                account for account in self.accounts if self._is_account_available(account)
            ]),
            "availableConcurrency": self.available_concurrency,
            "maxPending": self.max_pending,
            "pending": self._pending,
            # Count logical queue entries; cancelled entries stay in a lane
            # until the dispatcher prunes them.
            "queued": sum(
                1
                for scheduled_task in self._scheduled_tasks.values()
                if not scheduled_task.settled and scheduled_task.state == "queued"
            ),
            "active": self._active,
            "serialActive": sum(state["serialActive"] for state in self._account_state.values()),
            "parallelActive": sum(state["parallelActive"] for state in self._account_state.values()),
            "retrying": len(self._retry_tasks),
            "availableCapacity": max(self.max_pending - self._pending, 0),
            "completed": self._completed,
            "failed": self._failed,
            "retried": self._retried,
            "estimatedTaskSeconds": round(self._estimated_task_seconds),
            "providerLanes": {
                provider: {
                    "concurrency": self.provider_concurrency(provider),
                    "queued": sum(
                        1
                        for scheduled_task in self._scheduled_tasks.values()
                        if not scheduled_task.settled
                        and scheduled_task.state == "queued"
                        and scheduled_task.task.provider == provider
                    ),
                    "active": sum(
                        1
                        for scheduled_task in self._scheduled_tasks.values()
                        if not scheduled_task.settled
                        and scheduled_task.state == "active"
                        and scheduled_task.task.provider == provider
                    ),
                    "estimatedTaskSeconds": round(self._provider_task_seconds.get(provider, 180.0)),
                }
                for provider in sorted({account_provider(account) for account in self.accounts} - {"jimeng"})
            },
            "accounts": [
                {
                    "id": account.id,
                    "backend": account.backend,
                    "maxConcurrency": (
                        max(1, int(account.max_concurrency or 1))
                        if account_provider(account) != "jimeng"
                        else 1
                    ),
                    "available": self._is_account_available(account),
                    "active": self._account_state[account.id]["active"],
                    "serialActive": self._account_state[account.id]["serialActive"],
                    "parallelActive": self._account_state[account.id]["parallelActive"],
                    "completed": self._account_state[account.id]["completed"],
                    "failed": self._account_state[account.id]["failed"],
                    "consecutiveFailures": self._account_state[account.id]["consecutiveFailures"],
                    "cooldownSeconds": round(
                        max(self._account_state[account.id]["cooldownUntil"] - now, 0),
                        1,
                    ),
                    # Parallel lane: configured limit per capacity group and
                    # any lower limit learned from upstream 1310 answers.
                    "parallelLimit": (
                        self.parallel_account_limit if account_provider(account) == "jimeng" else None
                    ),
                    "parallelLimits": {
                        group: limit
                        for (account_id, group), limit in self._parallel_limits.items()
                        if account_id == account.id
                    },
                }
                for account in self.accounts
            ],
        }

    def scheduled_run_ids(self) -> set[str]:
        """Queued, retrying and active runs, including reserved cancellations."""
        return {item.task.run_id for item in list(self._scheduled_tasks.values()) if not item.settled}

    def active_run_ids(self, *, serial_only: bool = False) -> list[str]:
        """Return active run ids in scheduler order without exposing owners."""
        active_tasks = sorted(
            (
                scheduled_task
                for scheduled_task in self._scheduled_tasks.values()
                if not scheduled_task.settled and scheduled_task.state == "active"
                and (not serial_only or not scheduled_task.task.bypass_queue)
            ),
            key=lambda scheduled_task: scheduled_task.queue_order,
        )
        return list(dict.fromkeys(
            scheduled_task.task.run_id
            for scheduled_task in active_tasks
        ))

    def queue_details(self, run_id: str) -> Optional[dict[str, Any]]:
        tasks = [
            scheduled_task
            for scheduled_task in self._scheduled_tasks.values()
            if not scheduled_task.settled and scheduled_task.task.run_id == run_id
        ]
        if not tasks:
            return None
        provider = tasks[0].task.provider or "jimeng"
        provider_lane = provider != "jimeng"
        parallel = tasks[0].task.bypass_concurrency if provider_lane else tasks[0].task.bypass_queue
        lane_tasks = [
            task for task in self._scheduled_tasks.values()
            if not task.settled
            and (task.task.provider or "jimeng") == provider
            and (
                task.task.bypass_concurrency == parallel
                if provider_lane
                else task.task.bypass_queue == parallel
            )
        ]

        queued_tasks = sorted(
            (
                scheduled_task
                for scheduled_task in lane_tasks
                if not scheduled_task.settled and scheduled_task.state == "queued"
            ),
            key=lambda scheduled_task: scheduled_task.queue_order,
        )
        positions = {
            id(scheduled_task): index
            for index, scheduled_task in enumerate(queued_tasks, start=1)
        }
        run_queued = [task for task in tasks if task.state == "queued"]
        run_active = sum(task.state == "active" for task in tasks)
        run_retrying = sum(task.state == "retrying" for task in tasks)
        first_position = min(
            (positions[id(task)] for task in run_queued),
            default=None,
        )
        target_owners = {
            task.task.owner_id or task.task.run_id
            for task in tasks
        }
        active_owners = {
            task.task.owner_id or task.task.run_id
            for task in lane_tasks
            if not task.settled and task.state == "active"
        }
        users_ahead = None
        if first_position is not None:
            waiting_owners_ahead = {
                task.task.owner_id or task.task.run_id
                for task in queued_tasks[: first_position - 1]
            }
            users_ahead = len((active_owners | waiting_owners_ahead) - target_owners)
        users_total = len(
            {
                task.task.owner_id or task.task.run_id
                for task in lane_tasks
                if not task.settled and task.state in {"active", "queued", "retrying"}
            }
        )

        estimated_wait_seconds = 0
        if first_position is not None and not parallel and provider_lane:
            lane_concurrency = self.provider_concurrency(provider)
            lane_active = sum(1 for task in lane_tasks if task.state == "active")
            immediately_available = max(lane_concurrency - lane_active, 0)
            waiting_position = max(first_position - immediately_available, 0)
            if lane_concurrency > 0:
                waves = math.ceil(waiting_position / lane_concurrency)
                estimated_wait_seconds = math.ceil(waves * self._provider_task_seconds.get(provider, 180.0))
            else:
                estimated_wait_seconds = None
        elif first_position is not None and not parallel:
            effective_concurrency = self.available_concurrency
            serial_active = sum(state["serialActive"] for state in self._account_state.values())
            immediately_available = max(effective_concurrency - serial_active, 0)
            waiting_position = max(first_position - immediately_available, 0)
            if effective_concurrency > 0:
                waves = math.ceil(waiting_position / effective_concurrency)
                estimated_wait_seconds = math.ceil(waves * self._estimated_task_seconds)
            else:
                estimated_wait_seconds = None

        return {
            "position": None if parallel else first_position,
            "total": None if parallel else len(queued_tasks),
            "tasksAhead": 0 if parallel else max((first_position or 1) - 1, 0),
            "usersAhead": 0 if parallel else users_ahead,
            "usersTotal": users_total,
            "runQueued": len(run_queued),
            "runActive": run_active,
            "runRetrying": run_retrying,
            "concurrency": (
                None
                if parallel
                else self.provider_concurrency(provider)
                if provider_lane
                else self.available_concurrency
            ),
            "estimatedWaitSeconds": estimated_wait_seconds,
            "estimatedTaskSeconds": round(
                self._provider_task_seconds.get(provider, 180.0)
                if provider_lane
                else self._estimated_task_seconds
            ),
            "provider": provider,
            "updatedAt": time.time(),
        }

    def _mark_queued(self, scheduled_task: _ScheduledTask) -> None:
        self._queue_order += 1
        scheduled_task.state = "queued"
        scheduled_task.queue_order = self._queue_order
        scheduled_task.started_at = None

    def _record_task_duration(self, scheduled_task: _ScheduledTask) -> None:
        if scheduled_task.started_at is None:
            return
        provider = scheduled_task.task.provider or "jimeng"
        if provider != "jimeng":
            elapsed = max(time.monotonic() - scheduled_task.started_at, 1.0)
            previous = self._provider_task_seconds.get(provider, 180.0)
            self._provider_task_seconds[provider] = previous * 0.8 + elapsed * 0.2
            scheduled_task.started_at = None
            return
        if scheduled_task.task.bypass_queue:
            scheduled_task.started_at = None
            return
        elapsed = max(time.monotonic() - scheduled_task.started_at, 1.0)
        self._estimated_task_seconds = (
            self._estimated_task_seconds * 0.8
            + elapsed * 0.2
        )
        scheduled_task.started_at = None

    @staticmethod
    def _lane_key(task: GenerationTask) -> LaneKey:
        provider = task.provider or "jimeng"
        if provider != "jimeng":
            return (provider, bool(task.bypass_concurrency))
        return ("jimeng", bool(task.bypass_queue))

    def _enqueue(self, scheduled_task: _ScheduledTask, *, keep_order: bool) -> None:
        """Put a task in its lane; ``keep_order`` keeps its original position."""
        if keep_order:
            scheduled_task.state = "queued"
            scheduled_task.started_at = None
        else:
            self._mark_queued(scheduled_task)
        pending = self._lanes.setdefault(self._lane_key(scheduled_task.task), [])
        bisect.insort(pending, scheduled_task, key=lambda item: item.queue_order)
        self._wake_dispatcher()

    def _capacity(self, account: GenerationAccount, lane: LaneKey, group: str) -> float:
        provider, parallel = lane
        if provider != "jimeng":
            return math.inf if parallel else max(1, int(account.max_concurrency or 1))
        if not parallel:
            return 1
        learned = self._parallel_limits.get((account.id, group))
        if learned is not None:
            return learned
        return math.inf if self.parallel_account_limit is None else self.parallel_account_limit

    def _upstream_occupancy(self, account_id: str, lane: LaneKey, group: str) -> int:
        """Executing tasks plus waiting tasks that already hold an upstream slot."""
        executing = self._lane_active.get((account_id, lane, group), 0)
        waiting = sum(
            1
            for item in self._lanes.get(lane, ())
            if not item.settled and item.group == group and self._slot_holder(item.task) == account_id
        )
        return executing + waiting

    def account_capacity(self, account_id: str, group: str = "") -> Optional[int]:
        """Current parallel-lane limit of one Jimeng account (None = unlimited)."""
        learned = self._parallel_limits.get((account_id, group))
        return learned if learned is not None else self.parallel_account_limit

    def _shrink_parallel_limit(self, account_id: str, lane: LaneKey, group: str) -> None:
        # The rejected task is still counted as executing; everything else the
        # account holds right now was accepted.
        key = (account_id, group)
        accepted = max(1, self._upstream_occupancy(account_id, lane, group) - 1)
        current = self.account_capacity(account_id, group)
        self._limit_hit_at[key] = time.time()
        if current is None or accepted < current:
            self._parallel_limits[key] = accepted
            logger.info(
                "Jimeng account %s accepted %s unfinished %s task(s) before 1310; capping it there.",
                account_id,
                accepted,
                group or "parallel",
            )

    def _maybe_raise_parallel_limit(self, account_id: str, group: str) -> None:
        key = (account_id, group)
        limit = self._parallel_limits.get(key)
        if limit is None:
            return
        now = time.time()
        if now - self._limit_hit_at.get(key, 0.0) < self.capacity_probe_seconds:
            return
        if now - self._limit_raised_at.get(key, 0.0) < self.capacity_probe_seconds:
            return
        self._limit_raised_at[key] = now
        if self.parallel_account_limit is not None and limit + 1 >= self.parallel_account_limit:
            self._parallel_limits.pop(key, None)
        else:
            self._parallel_limits[key] = limit + 1

    async def _dispatch_loop(self) -> None:
        loop = asyncio.get_running_loop()
        while True:
            try:
                if not self._wake_pending:
                    # Await a plain future rather than asyncio.wait_for on an
                    # Event: on Python 3.10/3.11 wait_for can swallow a
                    # cancellation that races with the wake-up, and stop()
                    # would then wait forever. The timer adds a periodic pass
                    # for logins, enable toggles and provider availability.
                    waiter = loop.create_future()
                    self._waiter = waiter
                    timer = loop.call_later(self.dispatch_interval_seconds, self._signal_wake)
                    try:
                        await waiter
                    finally:
                        timer.cancel()
                        self._waiter = None
                self._wake_pending = False
                if self._started:
                    self._dispatch_pass()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Generation dispatcher pass failed unexpectedly.")
                await asyncio.sleep(0.2)

    def _dispatch_pass(self) -> None:
        now = time.time()
        availability: dict[str, bool] = {}
        compat_memo: dict[tuple[str, Any], bool] = {}

        def available(account: GenerationAccount) -> bool:
            if account.id not in availability:
                availability[account.id] = self._is_account_available(account)
            return availability[account.id]

        def compatible(task: GenerationTask, account: GenerationAccount) -> bool:
            try:
                key = self.task_compat_key(task)
            except Exception:
                key = None
            if key is None:
                return self._can_account_run_task(task, account)
            memo_key = (account.id, key)
            if memo_key not in compat_memo:
                compat_memo[memo_key] = self._can_account_run_task(task, account)
            return compat_memo[memo_key]

        for lane, pending in list(self._lanes.items()):
            pending[:] = [item for item in pending if not item.settled]
            if not pending:
                continue
            provider, parallel = lane
            accounts = [account for account in self.accounts if account_provider(account) == provider]
            if not accounts:
                continue
            accounts_by_id = {account.id: account for account in accounts}
            cooldown_key = "parallelCooldownUntil" if (parallel or provider != "jimeng") else "cooldownUntil"
            holders: dict[int, str] = {}
            waiting_holders = collections.Counter()
            first_group = pending[0].group
            single_group = True
            for entry in pending:
                if entry.group != first_group:
                    single_group = False
                if account_holder := self._slot_holder(entry.task):
                    holders[id(entry)] = account_holder
                    waiting_holders[(account_holder, entry.group)] += 1
            free: dict[tuple[str, str], float] = {}

            def remaining(account: GenerationAccount, group: str) -> float:
                key = (account.id, group)
                if key not in free:
                    free[key] = (
                        self._capacity(account, lane, group)
                        - self._lane_active.get((account.id, lane, group), 0)
                        - waiting_holders.get(key, 0)
                    )
                return free[key]

            dispatched: set[int] = set()
            for index, item in enumerate(pending):
                holder = holders.get(id(item))
                holder_account = accounts_by_id.get(holder) if holder else None
                target = None
                if holder_account is not None and available(holder_account):
                    # Resuming a submitted task needs no new upstream slot and
                    # is not delayed by submission cooldowns.
                    if compatible(item.task, holder_account):
                        # Waiting becomes executing: the account's free
                        # capacity does not change.
                        target = holder_account
                        waiting_holders[(holder, item.group)] -= 1
                elif holder_account is None or not available(holder_account):
                    candidates = [
                        account
                        for account in accounts
                        if available(account)
                        and self._account_state[account.id][cooldown_key] <= now
                        and remaining(account, item.group) > 0
                    ]
                    # Availability and the clock are fixed for this pass.
                    # With one quota group and no resumes, free slots can
                    # only decrease. Incompatibility alone must not stop FIFO.
                    if not candidates and single_group and not holders:
                        break
                    candidates.sort(key=lambda account: (
                        -remaining(account, item.group),
                        self._account_state[account.id]["active"],
                        self._last_dispatch.get(account.id, 0.0),
                    ))
                    for account in candidates:
                        if compatible(item.task, account):
                            target = account
                            break
                if target is None:
                    continue
                with self._claim_lock:
                    if item.settled or item.cancelling:
                        continue
                    item.state = "active"
                if target is not holder_account:
                    free[(target.id, item.group)] = remaining(target, item.group) - 1
                dispatched.add(index)
                self._launch(item, target, lane)
            if dispatched:
                # The usual FIFO case only consumes a prefix of the lane.
                if len(dispatched) == max(dispatched) + 1:
                    del pending[:len(dispatched)]
                else:
                    pending[:] = [item for i, item in enumerate(pending) if i not in dispatched]

    def _launch(self, scheduled_task: _ScheduledTask, account: GenerationAccount, lane: LaneKey) -> None:
        self._launch_counter += 1
        launch = (id(scheduled_task), self._launch_counter)
        self._running_launches.add(launch)
        state = self._account_state[account.id]
        scheduled_task.started_at = time.monotonic()
        self._active += 1
        state["active"] += 1
        state["parallelActive" if scheduled_task.task.bypass_queue else "serialActive"] += 1
        key = (account.id, lane, scheduled_task.group)
        self._lane_active[key] = self._lane_active.get(key, 0) + 1
        self._last_dispatch[account.id] = time.monotonic()
        execution = asyncio.create_task(
            self._execute_scheduled(scheduled_task, account, lane, launch),
            name=f"dreamina-{account.id}-{scheduled_task.task.scene_id}",
        )
        self._execution_tasks.add(execution)
        execution.add_done_callback(self._execution_tasks.discard)
        # Covers an execution cancelled before its coroutine started.
        execution.add_done_callback(
            lambda _done: self._release(scheduled_task, account.id, lane, launch)
        )

    def _release(
        self,
        scheduled_task: _ScheduledTask,
        account_id: str,
        lane: LaneKey,
        launch: tuple[int, int],
    ) -> None:
        if launch not in self._running_launches:
            return
        self._running_launches.discard(launch)
        self._active -= 1
        state = self._account_state.get(account_id)
        if state is not None:
            state["active"] -= 1
            state["parallelActive" if scheduled_task.task.bypass_queue else "serialActive"] -= 1
        key = (account_id, lane, scheduled_task.group)
        left = self._lane_active.get(key, 0) - 1
        if left > 0:
            self._lane_active[key] = left
        else:
            self._lane_active.pop(key, None)
        self._wake_dispatcher()

    async def _execute_scheduled(
        self,
        scheduled_task: _ScheduledTask,
        account: GenerationAccount,
        lane: LaneKey,
        launch: tuple[int, int],
    ) -> None:
        task = scheduled_task.task
        state = self._account_state[account.id]
        failure_key = "parallelConsecutiveFailures" if task.bypass_queue else "consecutiveFailures"
        cooldown_key = "parallelCooldownUntil" if task.bypass_queue else "cooldownUntil"
        try:
            try:
                await self.executor(task, account)
            except Exception as exc:
                # Exceptions may opt out of account-level consequences:
                # back-pressure (1310) and lease waits are not account faults.
                counts_as_failure = bool(getattr(exc, "counts_as_account_failure", True))
                cooldown_account = bool(getattr(exc, "cooldown_account", True))
                preserve_position = bool(getattr(exc, "preserve_queue_position", False))
                if getattr(exc, "shrinks_account_capacity", False) and lane == ("jimeng", True):
                    self._shrink_parallel_limit(account.id, lane, scheduled_task.group)
                if counts_as_failure:
                    state[failure_key] += 1
                retryable = self.retry_predicate(exc)
                retry_without_attempt_limit = bool(
                    getattr(exc, "retry_without_attempt_limit", False)
                )
                requeue_immediately = bool(
                    getattr(exc, "requeue_immediately", False)
                )
                try:
                    retry_delay_seconds = max(
                        float(getattr(exc, "retry_delay_seconds", 0.0)),
                        0.0,
                    )
                except (TypeError, ValueError):
                    retry_delay_seconds = 0.0
                will_retry = retryable and (
                    retry_without_attempt_limit or task.attempt < self.max_attempts
                )
                # A new attempt may be created by the director after this
                # failure is refunded. It must still observe provider backoff.
                if (will_retry or getattr(exc, "requires_director_retry", False)) and retry_delay_seconds and cooldown_account:
                    state[cooldown_key] = max(
                        state[cooldown_key],
                        time.time() + retry_delay_seconds,
                    )
                if counts_as_failure and state[failure_key] >= self.circuit_breaker_failures:
                    state[cooldown_key] = max(
                        state[cooldown_key],
                        time.time() + self.circuit_breaker_cooldown_seconds,
                    )
                self._schedule_wake(state[cooldown_key] - time.time())
                try:
                    await _call_maybe_async(
                        self.failure_handler,
                        task,
                        account,
                        exc,
                        will_retry,
                    )
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.exception(
                        "Generation failure handler failed for scene %s.",
                        task.scene_id,
                    )
                if will_retry:
                    self._record_task_duration(scheduled_task)
                    scheduled_task.state = "retrying"
                    next_task = replace(
                        task,
                        attempt=(
                            task.attempt
                            if retry_without_attempt_limit
                            else task.attempt + 1
                        ),
                    )
                    scheduled_task.task = next_task
                    if requeue_immediately:
                        # preserve_position keeps the original queue order, so
                        # the task stays ahead of everything submitted after it.
                        self._enqueue(scheduled_task, keep_order=preserve_position)
                    else:
                        retry_task = asyncio.create_task(
                            self._retry_later(
                                scheduled_task,
                                # Without an account cooldown the delay is the
                                # task's own wait before it is queued again.
                                delay=None if cooldown_account else (retry_delay_seconds or None),
                                keep_order=preserve_position,
                            ),
                            name=f"dreamina-retry-{task.scene_id}-{next_task.attempt}",
                        )
                        retry_task.scheduled_task_id = id(scheduled_task)
                        self._retry_tasks.add(retry_task)
                        retry_task.add_done_callback(self._retry_tasks.discard)
                    self._retried += 1
                else:
                    self._settle(scheduled_task, succeeded=False, account=account)
            else:
                state[failure_key] = 0
                state[cooldown_key] = 0.0
                if lane == ("jimeng", True):
                    self._maybe_raise_parallel_limit(account.id, scheduled_task.group)
                self._settle(scheduled_task, succeeded=True, account=account)
        except asyncio.CancelledError:
            self._settle(scheduled_task, succeeded=False, account=account)
            raise
        except Exception:
            logger.exception(
                "Generation scheduler could not process scene %s.",
                task.scene_id,
            )
            self._settle(scheduled_task, succeeded=False, account=account)
        finally:
            self._release(scheduled_task, account.id, lane, launch)

    async def _retry_later(
        self,
        scheduled_task: _ScheduledTask,
        delay: Optional[float] = None,
        keep_order: bool = False,
    ) -> None:
        task = scheduled_task.task
        if delay is None:
            delay = self.retry_base_seconds * (2 ** max(task.attempt - 2, 0))
        delay += random.uniform(0, delay * 0.2)
        try:
            await asyncio.sleep(delay)
            if self._started:
                self._enqueue(scheduled_task, keep_order=keep_order)
            else:
                self._settle(scheduled_task, succeeded=False)
        except asyncio.CancelledError:
            self._settle(scheduled_task, succeeded=False)
            raise
        except Exception:
            logger.exception("Generation retry scheduling failed for scene %s.", task.scene_id)
            self._settle(scheduled_task, succeeded=False)

    def _settle(
        self,
        scheduled_task: _ScheduledTask,
        *,
        succeeded: bool,
        account: Optional[GenerationAccount] = None,
    ) -> bool:
        if scheduled_task.settled:
            return False
        self._record_task_duration(scheduled_task)
        scheduled_task.settled = True
        scheduled_task.state = "settled"
        self._scheduled_tasks.pop(id(scheduled_task), None)
        account_state = self._account_state.get(account.id) if account else None
        if succeeded:
            self._completed += 1
            if account_state is not None:
                account_state["completed"] += 1
        else:
            self._failed += 1
            if account_state is not None:
                account_state["failed"] += 1
        self._pending -= 1
        if self._pending == 0:
            self._idle.set()
        return True
