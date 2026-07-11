import asyncio
import inspect
import json
import logging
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
    attempt: int = 1
    enqueued_at: float = field(default_factory=time.time)


@dataclass
class _ScheduledTask:
    task: GenerationTask
    settled: bool = False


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

        self._queue: asyncio.Queue[_ScheduledTask] = asyncio.Queue(maxsize=self.max_pending)
        self._submit_lock = asyncio.Lock()
        self._idle = asyncio.Event()
        self._idle.set()
        self._workers: list[asyncio.Task] = []
        self._retry_tasks: set[asyncio.Task] = set()
        self._started = False
        self._pending = 0
        self._active = 0
        self._completed = 0
        self._failed = 0
        self._retried = 0
        self._account_state = {
            account.id: {
                "active": 0,
                "completed": 0,
                "failed": 0,
                "consecutiveFailures": 0,
                "cooldownUntil": 0.0,
            }
            for account in self.accounts
        }

    @property
    def total_concurrency(self) -> int:
        return sum(account.max_concurrency for account in self.accounts)

    async def start(self) -> None:
        if self._started:
            return
        self._started = True
        for account in self.accounts:
            for slot in range(account.max_concurrency):
                worker = asyncio.create_task(
                    self._worker(account),
                    name=f"dreamina-{account.id}-{slot + 1}",
                )
                self._workers.append(worker)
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
        await asyncio.gather(*self._retry_tasks, *self._workers, return_exceptions=True)
        self._retry_tasks.clear()
        self._workers.clear()
        while True:
            try:
                scheduled_task = self._queue.get_nowait()
            except asyncio.QueueEmpty:
                break
            self._settle(scheduled_task, succeeded=False)
            self._queue.task_done()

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
                self._queue.put_nowait(_ScheduledTask(task=task))
            return self._pending

    async def wait_idle(self, timeout: Optional[float] = None) -> None:
        if timeout is None:
            await self._idle.wait()
            return
        await asyncio.wait_for(self._idle.wait(), timeout=timeout)

    def snapshot(self) -> dict[str, Any]:
        now = time.time()
        return {
            "started": self._started,
            "accountCount": len(self.accounts),
            "totalConcurrency": self.total_concurrency,
            "maxPending": self.max_pending,
            "pending": self._pending,
            "queued": self._queue.qsize(),
            "active": self._active,
            "retrying": len(self._retry_tasks),
            "availableCapacity": max(self.max_pending - self._pending, 0),
            "completed": self._completed,
            "failed": self._failed,
            "retried": self._retried,
            "accounts": [
                {
                    "id": account.id,
                    "backend": account.backend,
                    "maxConcurrency": account.max_concurrency,
                    "active": self._account_state[account.id]["active"],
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

    async def _worker(self, account: GenerationAccount) -> None:
        state = self._account_state[account.id]
        while True:
            try:
                cooldown = max(state["cooldownUntil"] - time.time(), 0)
                if cooldown:
                    await asyncio.sleep(cooldown)
                scheduled_task = await self._queue.get()
                task = scheduled_task.task
                self._active += 1
                state["active"] += 1
                try:
                    try:
                        await self.executor(task, account)
                    except Exception as exc:
                        state["consecutiveFailures"] += 1
                        retryable = self.retry_predicate(exc)
                        will_retry = retryable and task.attempt < self.max_attempts
                        if state["consecutiveFailures"] >= self.circuit_breaker_failures:
                            state["cooldownUntil"] = time.time() + self.circuit_breaker_cooldown_seconds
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
                            next_task = replace(task, attempt=task.attempt + 1)
                            scheduled_task.task = next_task
                            retry_task = asyncio.create_task(
                                self._retry_later(scheduled_task),
                                name=f"dreamina-retry-{task.scene_id}-{next_task.attempt}",
                            )
                            self._retry_tasks.add(retry_task)
                            retry_task.add_done_callback(self._retry_tasks.discard)
                            self._retried += 1
                        else:
                            self._settle(scheduled_task, succeeded=False, account=account)
                    else:
                        state["consecutiveFailures"] = 0
                        state["cooldownUntil"] = 0.0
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
                    self._queue.task_done()
            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("Generation scheduler worker %s failed unexpectedly.", account.id)
                await asyncio.sleep(0.2)

    async def _retry_later(self, scheduled_task: _ScheduledTask) -> None:
        task = scheduled_task.task
        delay = self.retry_base_seconds * (2 ** max(task.attempt - 2, 0))
        delay += random.uniform(0, delay * 0.2)
        try:
            await asyncio.sleep(delay)
            if self._started:
                await self._queue.put(scheduled_task)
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
        scheduled_task.settled = True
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
