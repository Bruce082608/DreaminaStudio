import asyncio
import inspect
import json
import logging
import math
import os
import random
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
DEFAULT_PROVIDER_TASK_SECONDS = {"ark": 180.0, "minimax": 240.0, "comfyui": 330.0, "novel": 180.0}


def account_provider(account: GenerationAccount) -> str:
    """Provider served by an account: Jimeng CLI backends or a virtual lane."""
    backend = (account.backend or "auto").strip().lower()
    return "jimeng" if backend in JIMENG_ACCOUNT_BACKENDS else backend


@dataclass
class _ScheduledTask:
    task: GenerationTask
    settled: bool = False
    state: str = "queued"
    queue_order: int = 0
    started_at: Optional[float] = None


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

        # Admission is bounded by logical pending work, not queue storage:
        # cancelled entries can remain in a queue until a worker skips them.
        self._queue: asyncio.Queue[_ScheduledTask] = asyncio.Queue()
        self._parallel_queue: asyncio.Queue[_ScheduledTask] = asyncio.Queue()
        self._provider_queues: dict[str, asyncio.Queue[_ScheduledTask]] = {}
        self._provider_parallel_queues: dict[str, asyncio.Queue[_ScheduledTask]] = {}
        self._provider_task_seconds: dict[str, float] = dict(DEFAULT_PROVIDER_TASK_SECONDS)
        self._submit_lock = asyncio.Lock()
        self._idle = asyncio.Event()
        self._idle.set()
        self._workers: list[asyncio.Task] = []
        self._execution_tasks: set[asyncio.Task] = set()
        self._retry_tasks: set[asyncio.Task] = set()
        self._started = False
        # The loop the workers run on; set by start(). Registering an account
        # from a sync route (a thread-pool thread) schedules its workers here.
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._pending = 0
        self._active = 0
        self._completed = 0
        self._failed = 0
        self._retried = 0
        self._queue_order = 0
        self._scheduled_tasks: dict[int, _ScheduledTask] = {}
        self._account_state = {
            account.id: {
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
            for account in self.accounts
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

    def _provider_queue(self, provider: str) -> asyncio.Queue:
        queue = self._provider_queues.get(provider)
        if queue is None:
            queue = asyncio.Queue()
            self._provider_queues[provider] = queue
        return queue

    def _provider_parallel_queue(self, provider: str) -> asyncio.Queue:
        queue = self._provider_parallel_queues.get(provider)
        if queue is None:
            queue = asyncio.Queue()
            self._provider_parallel_queues[provider] = queue
        return queue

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

    def _spawn_account_workers(self, account: GenerationAccount) -> None:
        provider = account_provider(account)
        if provider != "jimeng":
            # Virtual provider accounts: N serial workers on the provider's
            # own FIFO queue, plus one direct-dispatch parallel worker for
            # administrator tasks that bypass concurrency queueing.
            for index in range(max(1, int(account.max_concurrency or 1))):
                worker = asyncio.create_task(
                    self._worker(account, queue=self._provider_queue(provider), provider_lane=True),
                    name=f"dreamina-{account.id}-{index + 1}",
                )
                self._workers.append(worker)
            parallel_worker = asyncio.create_task(
                self._worker(
                    account,
                    parallel=True,
                    queue=self._provider_parallel_queue(provider),
                    provider_lane=True,
                ),
                name=f"dreamina-{account.id}-parallel",
            )
            self._workers.append(parallel_worker)
            return
        for parallel in (False, True):
            worker = asyncio.create_task(
                self._worker(account, parallel=parallel),
                name=f"dreamina-{account.id}-{'parallel' if parallel else 'serial'}",
            )
            self._workers.append(worker)

    def register_account(self, account: GenerationAccount) -> bool:
        if any(existing.id == account.id for existing in self.accounts):
            return False
        self.accounts.append(account)
        self._account_state[account.id] = {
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
        if self._started:
            self._spawn_workers_on_loop(account)
        logger.info(
            "Generation account %s registered with %s slot(s).",
            account.id,
            max(1, int(account.max_concurrency or 1)) if account_provider(account) != "jimeng" else 1,
        )
        return True

    def _spawn_workers_on_loop(self, account: GenerationAccount) -> None:
        """Start ``account``'s workers on the scheduler loop from any thread.

        Admin routes such as "add Jimeng account" are sync and run in a
        thread-pool thread with no event loop; creating the tasks there
        failed and left the account registered with no workers, so tasks
        routed to it stayed queued until the next restart.
        """
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is not None and (self._loop is None or running is self._loop):
            self._spawn_account_workers(account)
        elif self._loop is not None and not self._loop.is_closed():
            self._loop.call_soon_threadsafe(self._spawn_account_workers, account)
        else:
            raise RuntimeError("generation scheduler loop is not running")

    async def start(self) -> None:
        if self._started:
            return
        self._loop = asyncio.get_running_loop()
        self._started = True
        for account in self.accounts:
            self._spawn_account_workers(account)
        logger.info(
            "Generation scheduler started with %s account(s), %s slot(s), max pending %s.",
            len(self.accounts),
            self.total_concurrency,
            self.max_pending,
        )

    async def stop(self) -> None:
        self._started = False
        for task in list(self._retry_tasks):
            task.cancel()
        for worker in self._workers:
            worker.cancel()
        for task in list(self._execution_tasks):
            task.cancel()
        await asyncio.gather(
            *self._retry_tasks, *self._workers, *self._execution_tasks,
            return_exceptions=True,
        )
        self._retry_tasks.clear()
        self._workers.clear()
        self._execution_tasks.clear()
        for queue in (
            self._queue,
            self._parallel_queue,
            *self._provider_queues.values(),
            *self._provider_parallel_queues.values(),
        ):
            while True:
                try:
                    scheduled_task = queue.get_nowait()
                except asyncio.QueueEmpty:
                    break
                self._settle(scheduled_task, succeeded=False)
                queue.task_done()
        # A parallel execution may have been cancelled before its coroutine
        # entered; it has no finally block to settle that claimed task.
        for scheduled_task in list(self._scheduled_tasks.values()):
            self._settle(scheduled_task, succeeded=False)

    async def submit_many(
        self,
        tasks: Iterable[GenerationTask],
        before_enqueue: Optional[Callable[[], Any]] = None,
    ) -> int:
        pending_tasks = list(tasks)
        if not pending_tasks:
            return self._pending
        await self.start()
        async with self._submit_lock:
            if self._pending + len(pending_tasks) > self.max_pending:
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
                scheduled_task = _ScheduledTask(task=task)
                self._scheduled_tasks[id(scheduled_task)] = scheduled_task
                self._mark_queued(scheduled_task)
                self._task_queue(task).put_nowait(scheduled_task)
            return self._pending

    async def wait_idle(self, timeout: Optional[float] = None) -> None:
        if timeout is None:
            await self._idle.wait()
            return
        await asyncio.wait_for(self._idle.wait(), timeout=timeout)

    def cancel_run(self, run_id: str) -> bool:
        """Cancel queued work for one run without disturbing other queue items.

        Queue entries remain in ``asyncio.Queue`` until a worker consumes them;
        settled entries are skipped there. This preserves FIFO ordering for the
        remaining tasks while avoiding unsafe direct mutation of the queue.
        """
        cancelled = False
        for scheduled_task in list(self._scheduled_tasks.values()):
            if scheduled_task.settled or scheduled_task.task.run_id != run_id:
                continue
            if scheduled_task.state not in {"queued", "retrying"}:
                continue
            scheduled_task.settled = True
            scheduled_task.state = "cancelled"
            self._scheduled_tasks.pop(id(scheduled_task), None)
            self._pending = max(self._pending - 1, 0)
            cancelled = True
            for retry_task in list(self._retry_tasks):
                if getattr(retry_task, "scheduled_task_id", None) == id(scheduled_task):
                    retry_task.cancel()
        if self._pending == 0:
            self._idle.set()
        return cancelled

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
            # Count logical queue entries rather than raw asyncio.Queue size;
            # cancelled entries stay in the queue until a worker consumes and
            # skips them.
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
                }
                for account in self.accounts
            ],
        }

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

    def _task_queue(self, task: GenerationTask) -> asyncio.Queue:
        provider = task.provider or "jimeng"
        if provider != "jimeng":
            return (
                self._provider_parallel_queue(provider)
                if task.bypass_concurrency
                else self._provider_queue(provider)
            )
        return self._parallel_queue if task.bypass_queue else self._queue

    async def _worker(
        self,
        account: GenerationAccount,
        *,
        parallel: bool = False,
        queue: Optional[asyncio.Queue] = None,
        provider_lane: bool = False,
    ) -> None:
        state = self._account_state[account.id]
        if queue is None:
            queue = self._parallel_queue if parallel else self._queue
        # Provider-lane tasks are marked bypass_queue, so their failures and
        # retry delays are tracked under the parallel cooldown key.
        cooldown_key = "parallelCooldownUntil" if (parallel or provider_lane) else "cooldownUntil"
        while True:
            try:
                if not self._is_account_available(account):
                    await asyncio.sleep(0.5)
                    continue
                cooldown = max(state[cooldown_key] - time.time(), 0)
                if cooldown:
                    await asyncio.sleep(cooldown)
                scheduled_task = await queue.get()
                if scheduled_task.settled:
                    queue.task_done()
                    continue
                if not self._is_account_available(account) or not self._can_account_run_task(
                    scheduled_task.task, account
                ):
                    # Preserve FIFO position while another compatible account
                    # or a refreshed login becomes available.
                    queue.put_nowait(scheduled_task)
                    queue.task_done()
                    await asyncio.sleep(0.5)
                    continue
                scheduled_task.state = "active"
                if parallel:
                    execution = asyncio.create_task(
                        self._execute_scheduled(scheduled_task, account, queue),
                        name=f"dreamina-parallel-{scheduled_task.task.scene_id}",
                    )
                    self._execution_tasks.add(execution)
                    execution.add_done_callback(self._execution_tasks.discard)
                    # Let other accounts claim work and observe failures or
                    # shutdown before dispatching another parallel task.
                    await asyncio.sleep(0)
                else:
                    await self._execute_scheduled(scheduled_task, account, queue)
            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("Generation scheduler worker %s failed unexpectedly.", account.id)
                await asyncio.sleep(0.2)

    async def _execute_scheduled(
        self, scheduled_task: _ScheduledTask, account: GenerationAccount, queue: asyncio.Queue
    ) -> None:
        task = scheduled_task.task
        state = self._account_state[account.id]
        failure_key = "parallelConsecutiveFailures" if task.bypass_queue else "consecutiveFailures"
        cooldown_key = "parallelCooldownUntil" if task.bypass_queue else "cooldownUntil"
        scheduled_task.started_at = time.monotonic()
        self._active += 1
        state["active"] += 1
        state["parallelActive" if task.bypass_queue else "serialActive"] += 1
        try:
            try:
                await self.executor(task, account)
            except Exception as exc:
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
                if will_retry and retry_delay_seconds:
                    state[cooldown_key] = max(
                        state[cooldown_key],
                        time.time() + retry_delay_seconds,
                    )
                if state[failure_key] >= self.circuit_breaker_failures:
                    state[cooldown_key] = max(
                        state[cooldown_key],
                        time.time() + self.circuit_breaker_cooldown_seconds,
                    )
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
                        self._mark_queued(scheduled_task)
                        self._task_queue(task).put_nowait(scheduled_task)
                    else:
                        retry_task = asyncio.create_task(
                            self._retry_later(scheduled_task),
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
            self._active -= 1
            state["active"] -= 1
            state["parallelActive" if task.bypass_queue else "serialActive"] -= 1
            queue.task_done()

    async def _retry_later(self, scheduled_task: _ScheduledTask) -> None:
        task = scheduled_task.task
        delay = self.retry_base_seconds * (2 ** max(task.attempt - 2, 0))
        delay += random.uniform(0, delay * 0.2)
        try:
            await asyncio.sleep(delay)
            if self._started:
                self._mark_queued(scheduled_task)
                await self._task_queue(task).put(scheduled_task)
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
        if succeeded:
            self._completed += 1
            if account:
                self._account_state[account.id]["completed"] += 1
        else:
            self._failed += 1
            if account:
                self._account_state[account.id]["failed"] += 1
        self._pending -= 1
        if self._pending == 0:
            self._idle.set()
        return True
