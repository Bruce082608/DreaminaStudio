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
            await asyncio.sleep(0)
            names = {worker.get_name() for worker in scheduler._workers}
            self.assertIn("dreamina-added-serial", names)
            self.assertIn("dreamina-added-parallel", names)

            await scheduler.submit_many([GenerationTask(run_id="run", scene_id="scene", owner_id="user")])
            await asyncio.wait_for(done.wait(), timeout=2)
            self.assertEqual(ran, ["added"])
        finally:
            await scheduler.stop()


if __name__ == "__main__":
    unittest.main()
