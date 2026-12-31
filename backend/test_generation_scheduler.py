"""Model-aware scheduling: ordinary FIFO work and independent parallel submissions."""
import asyncio
import time
import unittest

from backend.dreamina_capabilities import (
    IMAGE_TASK_TYPES, PARALLEL_VIDEO_MODELS, VIDEO_TASK_TYPES, generation_allows_parallel,
)
from backend.generation_scheduler import (
    GenerationAccount, GenerationScheduler, GenerationTask, QueueCapacityError,
)
from backend.jimeng_cli import JimengAccountLeaseBusy, JimengCliConcurrencyLimited


class GenerationConcurrencyPolicyTest(unittest.TestCase):
    def test_only_explicitly_supported_models_bypass_serial_lane(self):
        for task_type in IMAGE_TASK_TYPES:
            self.assertTrue(generation_allows_parallel(task_type, "5.0Pro"))
        for task_type in VIDEO_TASK_TYPES:
            for model in PARALLEL_VIDEO_MODELS:
                self.assertEqual(
                    generation_allows_parallel(task_type, model),
                    task_type != "multiframe2video",
                )
            for model in ("seedance2.0", "seedance2.0fast", "", "unknown"):
                self.assertFalse(generation_allows_parallel(task_type, model))
        self.assertFalse(generation_allows_parallel("unknown", "seedance2.5"))


class GenerationSchedulerConcurrencyTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.scheduler = None

    async def asyncTearDown(self):
        if self.scheduler:
            await self.scheduler.stop()

    def make_scheduler(self, executor, **kwargs):
        self.scheduler = GenerationScheduler(
            accounts=[GenerationAccount(id="account", max_concurrency=10)],
            executor=executor,
            **kwargs,
        )
        return self.scheduler

    def task(self, name, *, parallel=False, owner="user"):
        return GenerationTask(
            run_id=name, scene_id=name, owner_id=owner, bypass_queue=parallel,
        )

    async def test_upload_changes_do_not_cap_parallel_generation(self):
        release = asyncio.Event()
        all_started = asyncio.Event()
        started = 0
        async def executor(task, account):
            nonlocal started
            started += 1
            if started == 100:
                all_started.set()
            await release.wait()
        scheduler = self.make_scheduler(executor)
        await scheduler.submit_many([self.task(f'parallel-{index}', parallel=True) for index in range(100)])
        await asyncio.wait_for(all_started.wait(), timeout=3)
        self.assertEqual(scheduler.snapshot()['parallelActive'], 100)
        release.set()
        await scheduler.wait_idle(timeout=3)

    async def test_mixed_tasks_overlap_but_ordinary_models_stay_serial_and_fifo(self):
        names = ["ordinary-1", "ordinary-2", "ordinary-3", "vip", "fast-vip", "mini", "2.5", "image"]
        started = {name: asyncio.Event() for name in names}
        release = {name: asyncio.Event() for name in names}

        async def executor(task, account):
            started[task.run_id].set()
            await release[task.run_id].wait()

        scheduler = self.make_scheduler(executor, estimated_task_seconds=20)
        await scheduler.submit_many([
            self.task(name, parallel=index >= 3, owner=name)
            for index, name in enumerate(names)
        ])
        await asyncio.wait_for(asyncio.gather(
            *(started[name].wait() for name in [names[0], *names[3:]])
        ), timeout=2)
        self.assertFalse(started["ordinary-2"].is_set())
        self.assertFalse(started["ordinary-3"].is_set())
        snapshot = scheduler.snapshot()
        self.assertEqual((snapshot["serialActive"], snapshot["parallelActive"]), (1, 5))
        self.assertEqual(snapshot["active"], 6)
        self.assertEqual(snapshot["totalConcurrency"], 1)
        self.assertEqual(scheduler.active_run_ids(serial_only=True), ["ordinary-1"])
        waiting = scheduler.queue_details("ordinary-2")
        self.assertEqual((waiting["position"], waiting["total"], waiting["usersAhead"]), (1, 2, 1))
        self.assertEqual(waiting["estimatedWaitSeconds"], 20)
        direct = scheduler.queue_details("vip")
        self.assertIsNone(direct["position"])
        self.assertIsNone(direct["concurrency"])
        self.assertEqual(direct["estimatedWaitSeconds"], 0)

        release["ordinary-1"].set()
        await asyncio.wait_for(started["ordinary-2"].wait(), timeout=2)
        self.assertFalse(started["ordinary-3"].is_set())
        # The five parallel tasks are all still running.
        self.assertEqual(scheduler.snapshot()["parallelActive"], 5)
        release["ordinary-2"].set()
        await asyncio.wait_for(started["ordinary-3"].wait(), timeout=2)
        for event in release.values():
            event.set()
        await scheduler.wait_idle(timeout=2)
        self.assertEqual(scheduler.snapshot()["completed"], len(names))

    async def test_normal_work_starts_while_only_parallel_work_is_active(self):
        parallel_started = asyncio.Event()
        normal_started = asyncio.Event()
        release = asyncio.Event()

        async def executor(task, account):
            (parallel_started if task.bypass_queue else normal_started).set()
            await release.wait()

        scheduler = self.make_scheduler(executor)
        await scheduler.submit_many([self.task("vip", parallel=True)])
        await asyncio.wait_for(parallel_started.wait(), timeout=2)
        await scheduler.submit_many([self.task("ordinary")])
        await asyncio.wait_for(normal_started.wait(), timeout=2)
        release.set()
        await scheduler.wait_idle(timeout=2)

    async def test_retry_stays_in_its_lane_and_does_not_block_ordinary_work(self):
        class RetryableError(RuntimeError):
            pass

        normal_started = asyncio.Event()
        release = asyncio.Event()
        attempts = []

        async def executor(task, account):
            attempts.append((task.run_id, task.attempt, task.bypass_queue))
            if task.run_id == "vip" and task.attempt == 1:
                raise RetryableError()
            if not task.bypass_queue:
                normal_started.set()
            await release.wait()

        scheduler = self.make_scheduler(
            executor, retry_predicate=lambda exc: isinstance(exc, RetryableError),
            retry_base_seconds=0.01,
        )
        await scheduler.submit_many([self.task("vip", parallel=True), self.task("ordinary")])
        await asyncio.wait_for(normal_started.wait(), timeout=2)
        release.set()
        await scheduler.wait_idle(timeout=2)
        self.assertIn(("vip", 2, True), attempts)
        self.assertEqual(scheduler.snapshot()["completed"], 2)
        self.assertEqual(scheduler.snapshot()["retried"], 1)

    async def test_queued_cancellation_frees_capacity_in_both_lanes(self):
        executed = []
        available = False

        async def executor(task, account):
            executed.append(task.run_id)

        scheduler = self.make_scheduler(
            executor, max_pending=2, availability_predicate=lambda account: available,
        )
        await scheduler.submit_many([self.task("normal-old"), self.task("vip-old", parallel=True)])
        with self.assertRaises(QueueCapacityError):
            await scheduler.submit_many([self.task("full", parallel=True)])
        self.assertTrue(scheduler.cancel_run("normal-old"))
        self.assertTrue(scheduler.cancel_run("vip-old"))
        await scheduler.submit_many([self.task("normal-new"), self.task("vip-new", parallel=True)])
        available = True
        await scheduler.wait_idle(timeout=2)
        self.assertCountEqual(executed, ["normal-new", "vip-new"])
        self.assertEqual(scheduler.snapshot()["pending"], 0)

    async def test_stop_cleans_up_parallel_executions_and_queued_work(self):
        started = asyncio.Event()
        release = asyncio.Event()

        async def executor(task, account):
            started.set()
            await release.wait()

        scheduler = self.make_scheduler(executor)
        await scheduler.submit_many([self.task("vip", parallel=True), self.task("ordinary")])
        await asyncio.wait_for(started.wait(), timeout=2)
        await scheduler.stop()
        self.assertEqual(scheduler.snapshot()["pending"], 0)
        self.assertEqual(scheduler.snapshot()["active"], 0)
        self.assertEqual(scheduler.snapshot()["parallelActive"], 0)
        self.assertEqual(scheduler.active_run_ids(), [])

    async def test_ordinary_cooldown_does_not_delay_parallel_dispatch(self):
        parallel_started = asyncio.Event()

        async def executor(task, account):
            parallel_started.set()

        scheduler = self.make_scheduler(executor)
        scheduler._account_state["account"]["cooldownUntil"] = time.time() + 30
        await scheduler.submit_many([self.task("vip", parallel=True)])
        await asyncio.wait_for(parallel_started.wait(), timeout=2)
        await scheduler.wait_idle(timeout=2)

    async def test_parallel_tasks_still_require_a_compatible_authorized_account(self):
        executed = []
        official_ready = False

        async def executor(task, account):
            executed.append(task.run_id)

        scheduler = self.make_scheduler(
            executor, task_availability_predicate=lambda task, account: (
                not task.requires_official or official_ready
            ),
        )
        await scheduler.submit_many([GenerationTask(
            run_id="image", scene_id="image", requires_official=True, bypass_queue=True,
        )])
        await asyncio.sleep(0.01)
        self.assertEqual(executed, [])
        official_ready = True
        await scheduler.wait_idle(timeout=2)
        self.assertEqual(executed, ["image"])

    async def test_provider_lane_bypass_concurrency_runs_immediately_while_normal_slots_are_full(self):
        started = {}
        release = {}
        all_names = ["user-1", "user-2", "user-3", "admin-1", "admin-2", "admin-3", "admin-4"]
        for name in all_names:
            started[name] = asyncio.Event()
            release[name] = asyncio.Event()

        async def executor(task, account):
            started[task.run_id].set()
            await release[task.run_id].wait()

        self.scheduler = GenerationScheduler(
            accounts=[
                GenerationAccount(id="primary", backend="auto", max_concurrency=1),
                GenerationAccount(id="novel:primary", backend="novel", max_concurrency=2),
            ],
            executor=executor,
        )
        await self.scheduler.submit_many([
            GenerationTask(run_id="user-1", scene_id="user-1", owner_id="u1", bypass_queue=True, provider="novel"),
            GenerationTask(run_id="user-2", scene_id="user-2", owner_id="u2", bypass_queue=True, provider="novel"),
            GenerationTask(run_id="user-3", scene_id="user-3", owner_id="u3", bypass_queue=True, provider="novel"),
        ])
        await asyncio.wait_for(asyncio.gather(started["user-1"].wait(), started["user-2"].wait()), timeout=2)
        self.assertFalse(started["user-3"].is_set())
        user3_queue = self.scheduler.queue_details("user-3")
        self.assertEqual(user3_queue["position"], 1)

        # Admin tasks with bypass_concurrency=True must start immediately even though
        # both novel worker slots are occupied and user-3 is waiting in the queue.
        await self.scheduler.submit_many([
            GenerationTask(
                run_id=f"admin-{idx}",
                scene_id=f"admin-{idx}",
                owner_id="admin",
                bypass_queue=True,
                bypass_concurrency=True,
                provider="novel",
            )
            for idx in range(1, 5)
        ])
        await asyncio.wait_for(
            asyncio.gather(*(started[f"admin-{idx}"].wait() for idx in range(1, 5))),
            timeout=2,
        )
        self.assertFalse(started["user-3"].is_set())
        admin_queue = self.scheduler.queue_details("admin-1")
        self.assertIsNone(admin_queue["position"])
        self.assertIsNone(admin_queue["concurrency"])
        self.assertEqual(admin_queue["estimatedWaitSeconds"], 0)

        for event in release.values():
            event.set()
        await self.scheduler.wait_idle(timeout=2)
        self.assertEqual(self.scheduler.snapshot()["completed"], len(all_names))


class GenerationSchedulerAccountRegistrationTest(unittest.IsolatedAsyncioTestCase):
    """Accounts added while running (admin "add Jimeng account") get workers."""

    async def test_startup_profiles_replace_placeholders_once_and_never_replace_a_running_slot(self):
        seen = []

        async def executor(_task, account):
            seen.append(account)

        placeholder = GenerationAccount(id="configured")
        managed = GenerationAccount(id="configured", env={"HOME": "isolated"}, command=("fake",))
        collision = GenerationAccount(id="configured", backend="ark")
        scheduler = GenerationScheduler(accounts=[placeholder], executor=executor)
        for invalid in ([], [managed, collision]):
            with self.assertRaises(ValueError):
                scheduler.configure_startup_accounts(invalid)
            self.assertEqual(scheduler.accounts, [placeholder])
        scheduler.configure_startup_accounts([managed])
        await scheduler.start()
        try:
            with self.assertRaises(RuntimeError):
                scheduler.configure_startup_accounts([placeholder])
            self.assertFalse(scheduler.register_account(placeholder))
            await scheduler.submit_many([GenerationTask(run_id="order", scene_id="scene")])
            await scheduler.wait_idle(timeout=2)
            self.assertEqual(seen, [managed])
        finally:
            await scheduler.stop()

    async def test_account_registered_from_worker_thread_gets_workers(self):
        ran = []
        done = asyncio.Event()

        async def executor(task, account):
            ran.append(account.id)
            done.set()

        # The only startup account is a provider lane, so plain Jimeng work
        # can only run once the account added from the thread has workers.
        scheduler = GenerationScheduler(
            accounts=[GenerationAccount(id="novel:seed", backend="novel", max_concurrency=1)],
            executor=executor,
        )
        await scheduler.start()
        try:
            # Sync FastAPI routes run in a thread-pool thread with no event loop.
            added = await asyncio.to_thread(
                scheduler.register_account, GenerationAccount(id="added", max_concurrency=1),
            )
            self.assertTrue(added)
            self.assertIn("added", {account.id for account in scheduler.accounts})

            await scheduler.submit_many([GenerationTask(run_id="run", scene_id="scene", owner_id="user")])
            await asyncio.wait_for(done.wait(), timeout=2)
            self.assertEqual(ran, ["added"])
        finally:
            await scheduler.stop()


class GenerationSchedulerBackPressureTest(unittest.IsolatedAsyncioTestCase):
    """Upstream 1310 and lease waits are back-pressure, not account faults."""

    async def asyncSetUp(self):
        self.scheduler = None

    async def asyncTearDown(self):
        if self.scheduler:
            await self.scheduler.stop()

    def task(self, name, *, parallel=False):
        return GenerationTask(run_id=name, scene_id=name, owner_id="user", bypass_queue=parallel)

    async def test_upstream_rejection_keeps_queue_position_and_skips_circuit_breaker(self):
        order, queue_orders, observed = [], [], []
        remaining_rejections = {"first": 3}

        async def executor(task, account):
            order.append(task.run_id)
            queue_orders.append(next(
                item.queue_order for item in self.scheduler._scheduled_tasks.values()
                if item.task.run_id == task.run_id
            ))
            if remaining_rejections.get(task.run_id):
                remaining_rejections[task.run_id] -= 1
                raise JimengCliConcurrencyLimited("ret=1310 ExceedConcurrencyLimit", retry_delay_seconds=0.01)

        def on_failure(task, account, exc, will_retry):
            state = self.scheduler._account_state[account.id]
            observed.append((state["consecutiveFailures"], state["cooldownUntil"] > time.time(), will_retry))

        # A breaker after two failures would park the account for 30 s and
        # time out wait_idle if back-pressure still counted as a failure.
        self.scheduler = GenerationScheduler(
            accounts=[GenerationAccount(id="account")],
            executor=executor,
            failure_handler=on_failure,
            retry_predicate=lambda exc: isinstance(exc, JimengCliConcurrencyLimited),
            circuit_breaker_failures=2,
            circuit_breaker_cooldown_seconds=30,
        )
        await self.scheduler.submit_many([self.task("first"), self.task("second"), self.task("third")])
        await self.scheduler.wait_idle(timeout=5)

        self.assertEqual(order, ["first"] * 4 + ["second", "third"])
        self.assertEqual(queue_orders[:4], [queue_orders[0]] * 4)
        # Each rejection cools the account down but never counts as a failure.
        self.assertEqual(observed, [(0, True, True)] * 3)

    async def test_account_cooled_down_while_waiting_hands_task_to_another_account(self):
        ran_on = []

        async def executor(task, account):
            ran_on.append(account.id)

        self.scheduler = GenerationScheduler(
            accounts=[GenerationAccount(id="cooling"), GenerationAccount(id="ready")],
            executor=executor,
        )
        await self.scheduler.start()
        await asyncio.sleep(0.05)  # both parallel workers now wait on queue.get()
        # The cooldown lands after "cooling" is already waiting, as when one
        # of its own submissions is rejected with 1310.
        self.scheduler._account_state["cooling"]["parallelCooldownUntil"] = time.time() + 30
        await self.scheduler.submit_many([self.task(f"vip-{index}", parallel=True) for index in range(4)])
        await self.scheduler.wait_idle(timeout=5)

        self.assertEqual(ran_on, ["ready"] * 4)

    async def test_lease_wait_retries_the_task_without_cooling_the_account(self):
        calls, observed = [], []

        async def executor(task, account):
            calls.append(task.run_id)
            if task.run_id == "leased" and calls.count("leased") == 1:
                raise JimengAccountLeaseBusy("leased/leased", retry_delay_seconds=0.05)

        def on_failure(task, account, exc, will_retry):
            state = self.scheduler._account_state[account.id]
            observed.append((state["parallelConsecutiveFailures"], state["parallelCooldownUntil"], will_retry))

        self.scheduler = GenerationScheduler(
            accounts=[GenerationAccount(id="account")],
            executor=executor,
            failure_handler=on_failure,
            retry_predicate=lambda exc: isinstance(exc, JimengAccountLeaseBusy),
            circuit_breaker_failures=1,
            circuit_breaker_cooldown_seconds=30,
        )
        await self.scheduler.submit_many([self.task("leased", parallel=True)])
        await self.scheduler.wait_idle(timeout=5)

        self.assertEqual(calls, ["leased", "leased"])
        self.assertEqual(observed, [(0, 0.0, True)])


class GenerationDispatcherCapacityTest(unittest.IsolatedAsyncioTestCase):
    """Per-account upstream limits, pinned resumes and non-blocking dispatch."""

    async def asyncSetUp(self):
        self.scheduler = None
        self.release = asyncio.Event()
        self.running = {}

    async def asyncTearDown(self):
        self.release.set()
        if self.scheduler:
            await self.scheduler.stop()

    async def blocking_executor(self, task, account):
        self.running.setdefault(account.id, []).append(task.run_id)
        await self.release.wait()

    def task(self, name, *, parallel=True):
        return GenerationTask(run_id=name, scene_id=name, owner_id="user", bypass_queue=parallel)

    async def settle(self):
        for _ in range(5):
            await asyncio.sleep(0.02)

    async def test_full_serial_lane_stops_testing_accounts_after_the_last_slot(self):
        checks = 0

        class CountedDeadline(float):
            def __le__(self, now):
                nonlocal checks
                checks += 1
                return super().__le__(now)

        accounts = [GenerationAccount(id=str(index)) for index in range(4)]
        self.scheduler = GenerationScheduler(accounts=accounts, executor=self.blocking_executor)
        for account in accounts:
            self.scheduler._account_state[account.id]["cooldownUntil"] = CountedDeadline(0)
        await self.scheduler.submit_many(self.task(str(i), parallel=False) for i in range(500))
        # Drive one pass before yielding to the dispatcher. Each account has
        # one slot, then a single empty candidate search suffices for the tail.
        self.scheduler._dispatch_pass()
        self.assertEqual(self.scheduler.active_run_ids(), ["0", "1", "2", "3"])
        self.assertLessEqual(checks, len(accounts) * (len(accounts) + 1))
        checks = 0
        self.scheduler._dispatch_pass()
        self.assertLessEqual(checks, len(accounts))

    async def test_saturated_lane_still_finds_late_holder_when_account_returns(self):
        online = asyncio.Event()
        resumed = asyncio.Event()

        async def execute(task, account):
            self.running.setdefault(account.id, []).append(task.run_id)
            resumed.set()
            await self.release.wait()

        self.scheduler = GenerationScheduler(
            accounts=[GenerationAccount(id="a")],
            executor=execute,
            availability_predicate=lambda account: online.is_set(),
            task_slot_holder=lambda task: "a" if task.run_id == "paid" else None,
            parallel_account_limit=1,
            dispatch_interval_seconds=0.05,
        )
        await self.scheduler.submit_many([self.task("fresh"), self.task("cancel"), self.task("paid")])
        self.scheduler._dispatch_pass()
        self.assertEqual(self.scheduler.active_run_ids(), [])
        self.assertTrue(self.scheduler.cancel_run("cancel"))
        online.set()
        await asyncio.wait_for(resumed.wait(), timeout=2)
        self.assertEqual(self.running, {"a": ["paid"]})
        self.assertEqual(self.scheduler.queue_details("fresh")["runQueued"], 1)
        self.release.set()
        await self.scheduler.wait_idle(timeout=2)
        self.assertEqual(self.running, {"a": ["paid", "fresh"]})
        self.assertEqual(self.scheduler.snapshot()["completed"], 2)

    async def test_parallel_lane_respects_the_account_limit_and_balances_accounts(self):
        self.scheduler = GenerationScheduler(
            accounts=[GenerationAccount(id="a"), GenerationAccount(id="b")],
            executor=self.blocking_executor,
            parallel_account_limit=2,
            dispatch_interval_seconds=0.05,
        )
        await self.scheduler.submit_many([self.task(f"vip-{index}") for index in range(6)])
        await self.settle()

        self.assertEqual({key: len(value) for key, value in self.running.items()}, {"a": 2, "b": 2})
        self.assertEqual(self.scheduler.queue_details("vip-4")["runQueued"], 1)
        # Dispatch kept queue order: the first four started, the last two wait.
        started = sorted(name for names in self.running.values() for name in names)
        self.assertEqual(started, ["vip-0", "vip-1", "vip-2", "vip-3"])

    async def test_upstream_1310_lowers_the_limit_and_a_quiet_period_raises_it(self):
        attempts = {}

        async def executor(task, account):
            attempts[task.run_id] = attempts.get(task.run_id, 0) + 1
            if task.run_id == "vip-3" and attempts[task.run_id] == 1:
                raise JimengCliConcurrencyLimited("ret=1310", retry_delay_seconds=0.01)
            await self.release.wait()

        self.scheduler = GenerationScheduler(
            accounts=[GenerationAccount(id="a")],
            executor=executor,
            retry_predicate=lambda exc: isinstance(exc, JimengCliConcurrencyLimited),
            parallel_account_limit=5,
            capacity_probe_seconds=0.2,
            dispatch_interval_seconds=0.05,
        )
        await self.scheduler.submit_many([self.task(f"vip-{index}") for index in range(4)])
        await self.settle()

        # Three tasks were accepted before the fourth was rejected.
        self.assertEqual(self.scheduler.account_capacity("a"), 3)
        self.assertEqual(attempts["vip-3"], 1)
        self.assertEqual(self.scheduler.snapshot()["accounts"][0]["parallelLimits"], {"": 3})

        await asyncio.sleep(0.25)  # quiet period after the rejection
        self.release.set()
        await self.scheduler.wait_idle(timeout=5)
        self.assertEqual(attempts["vip-3"], 2)
        self.assertEqual(self.scheduler.account_capacity("a"), 4)

    async def test_submitted_task_resumes_only_on_its_account_without_a_new_slot(self):
        available = {"a": False, "b": True}
        holder = lambda task: "a" if task.run_id == "resumed" else None  # noqa: E731
        self.scheduler = GenerationScheduler(
            accounts=[GenerationAccount(id="a"), GenerationAccount(id="b")],
            executor=self.blocking_executor,
            availability_predicate=lambda account: available[account.id],
            # As in production, compatibility pins a submitted task to its account.
            task_availability_predicate=lambda task, account: holder(task) in (None, account.id),
            task_slot_holder=holder,
            parallel_account_limit=1,
            dispatch_interval_seconds=0.05,
        )
        await self.scheduler.submit_many([self.task("resumed"), self.task("fresh")])
        await self.settle()
        self.assertEqual(self.running, {"b": ["fresh"]})

        available["a"] = True
        await self.settle()
        # "a" is at its limit only because of the resumed task itself.
        self.assertEqual(self.running, {"b": ["fresh"], "a": ["resumed"]})

    async def test_a_task_no_account_can_take_does_not_block_later_tasks(self):
        ran = []

        async def executor(task, account):
            ran.append(task.run_id)

        self.scheduler = GenerationScheduler(
            accounts=[GenerationAccount(id="a")],
            executor=executor,
            task_availability_predicate=lambda task, account: task.run_id != "needs-official",
            dispatch_interval_seconds=0.05,
        )
        await self.scheduler.submit_many([
            self.task("needs-official", parallel=False),
            self.task("next", parallel=False),
        ])
        await self.settle()

        self.assertEqual(ran, ["next"])
        self.assertEqual(self.scheduler.queue_details("needs-official")["position"], 1)
        self.assertTrue(self.scheduler.cancel_run("needs-official"))

    async def test_video_and_image_limits_are_counted_separately(self):
        self.scheduler = GenerationScheduler(
            accounts=[GenerationAccount(id="a")],
            executor=self.blocking_executor,
            capacity_group=lambda task: task.run_id.split("-")[0],
            parallel_account_limit=1,
            dispatch_interval_seconds=0.05,
        )
        await self.scheduler.submit_many([self.task("video-1"), self.task("video-2"), self.task("image-1")])
        await self.settle()

        self.assertEqual(sorted(self.running["a"]), ["image-1", "video-1"])

    async def test_only_idle_accounts_can_be_unregistered(self):
        self.scheduler = GenerationScheduler(
            accounts=[GenerationAccount(id="busy"), GenerationAccount(id="idle")],
            executor=self.blocking_executor,
            parallel_account_limit=1,
            dispatch_interval_seconds=0.05,
        )
        await self.scheduler.submit_many([self.task("vip")])
        await self.settle()
        busy = next(iter(self.running))
        idle = "idle" if busy == "busy" else "busy"

        with self.assertRaises(RuntimeError):
            self.scheduler.unregister_account(busy)
        self.assertTrue(self.scheduler.unregister_account(idle))
        self.assertEqual([account.id for account in self.scheduler.accounts], [busy])
        self.assertFalse(self.scheduler.unregister_account(idle))


if __name__ == "__main__":
    unittest.main()
