import asyncio
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import agent_service, app_config, runtime_state, video_service, performance
from backend.generation_scheduler import GenerationAccount, GenerationScheduler
from backend.schemas import AgentCreatePayload, AgentRun, AgentRunScene, Shot, UserRecord
from backend.state_store import StateStore


class AsyncPerformanceTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = StateStore(Path(self.temp.name) / 'state.sqlite3')
        self.user = UserRecord(id='async-user', email='async@example.com', name='Async', passwordHash='unused', creditBalance=1000, createdAt=time.time())
        self.store.upsert_user(self.user.model_dump())
        runtime_state.agent_runs.clear()
        runtime_state.shots_db.clear()
        runtime_state.agent_run_idempotency.clear()
        for module in (agent_service, video_service, app_config):
            mocked = patch.object(module, 'get_state_store', return_value=self.store)
            mocked.start()
            self.addCleanup(mocked.stop)
        self.addCleanup(runtime_state.agent_runs.clear)
        self.addCleanup(runtime_state.shots_db.clear)
        self.addCleanup(runtime_state.agent_run_idempotency.clear)

    def add_run(self):
        scene = AgentRunScene(id='async-shot', number='01', time='', title='Test', prompt='test', duration=5)
        run = AgentRun(id='async-run', userId=self.user.id, userEmail=self.user.email, idea='test', duration=5,
                       style='电影感', ratio='16:9', createdAt=time.time(), updatedAt=time.time(), scenes=[scene])
        runtime_state.agent_runs[run.id] = run
        runtime_state.shots_db[scene.id] = Shot(id=scene.id, prompt='test', status='waiting')
        return run

    async def wait_for_worker(self, started, operation):
        # Cancelling to_thread() cannot interrupt an unbounded Event.wait().
        # A failed preflight would hang the executor shutdown and hide its error.
        if not await asyncio.to_thread(started.wait, 2):
            if operation.done():
                await operation
            self.fail("Worker did not reach the injected delay within two seconds")

    async def test_slow_persistence_does_not_stop_event_loop_and_uses_captured_snapshot(self):
        run = self.add_run()
        started = threading.Event()
        release = threading.Event()
        original = agent_service._persist_snapshot
        def slow(*args, **kwargs):
            started.set()
            release.wait(timeout=3)
            return original(*args, **kwargs)
        with patch.object(agent_service, '_persist_snapshot', side_effect=slow):
            operation = asyncio.create_task(agent_service.persist_runtime_state_async(run))
            await self.wait_for_worker(started, operation)
            runtime_state.shots_db['async-shot'].progress = 99
            ticks = 0
            for _ in range(5):
                await asyncio.sleep(.005)
                ticks += 1
            self.assertFalse(operation.done())
            release.set()
            await operation
        self.assertEqual(ticks, 5)
        self.assertEqual(self.store.get_shot('async-shot')['progress'], 0)

    async def test_run_and_shot_writes_rollback_together_before_event_publication(self):
        run = self.add_run()
        with patch.object(self.store, 'upsert_shot', side_effect=RuntimeError('write failed')), patch.object(agent_service, 'publish_run_event') as publish:
            with self.assertRaises(RuntimeError): await agent_service.persist_runtime_state_async(run)
        self.assertEqual(self.store.list_agent_runs(), [])
        publish.assert_not_called()

    async def test_cancellation_waits_for_write_without_blocking_loop(self):
        started = threading.Event()
        release = threading.Event()
        completed = threading.Event()
        def write():
            started.set()
            release.wait(timeout=3)
            completed.set()
        operation = asyncio.create_task(performance.run_blocking('test_write', write))
        await self.wait_for_worker(started, operation)
        operation.cancel()
        await asyncio.sleep(.01)
        self.assertFalse(operation.done())
        release.set()
        with self.assertRaises(asyncio.CancelledError): await operation
        self.assertTrue(completed.is_set())

    async def test_disconnected_submission_still_enqueues_exactly_once_after_debit(self):
        started = threading.Event()
        release = threading.Event()
        executed = asyncio.Event()
        async def execute(task, account): executed.set()
        scheduler = GenerationScheduler(accounts=[GenerationAccount(id='test')], executor=execute)
        original = self.store.apply_credit_change
        def slow_charge(*args, **kwargs):
            result = original(*args, **kwargs)
            started.set()
            release.wait(timeout=3)
            return result
        payload = AgentCreatePayload(taskType='text2image', idea='test', jimengModel='5.0', resolution='2k', ratio='1:1')
        try:
            with patch.object(agent_service, 'generation_scheduler', scheduler), patch.object(agent_service, 'assert_account_pool_supports_task_type'), patch.object(self.store, 'apply_credit_change', side_effect=slow_charge):
                request = asyncio.create_task(video_service.create_run(payload, self.user, 'disconnect-key'))
                await self.wait_for_worker(started, request)
                request.cancel()
                release.set()
                with self.assertRaises(asyncio.CancelledError): await request
                await asyncio.wait_for(executed.wait(), timeout=2)
                repeated = await video_service.create_run(payload, self.user, 'disconnect-key')
            self.assertEqual(len(self.store.list_agent_runs()), 1)
            self.assertEqual(len(self.store.list_credit_transactions(user_id=self.user.id)), 1)
            self.assertEqual(repeated.id, self.store.list_agent_runs()[0]['id'])
            self.assertEqual(self.store.get_user(user_id=self.user.id)['creditBalance'], 996)
        finally:
            await scheduler.stop()

    async def test_latency_metrics_are_available_without_user_labels(self):
        await performance.run_blocking('test_read', lambda: None)
        lines = '\n'.join(performance.metric_lines())
        self.assertIn('operation="test_read"', lines)
        self.assertIn('dreamina_event_loop_lag_seconds', lines)
        self.assertNotIn(self.user.email, lines)

    async def test_delayed_snapshot_cannot_recreate_deleted_run(self):
        run = self.add_run()
        run.status = 'completed'
        agent_service.persist_runtime_state(run)
        started = threading.Event()
        release = threading.Event()
        original = agent_service._persist_snapshot
        def delayed(*args, **kwargs):
            started.set()
            release.wait(timeout=3)
            return original(*args, **kwargs)
        with patch.object(agent_service, '_persist_snapshot', side_effect=delayed):
            pending = asyncio.create_task(agent_service.persist_runtime_state_async(run))
            await self.wait_for_worker(started, pending)
            await asyncio.to_thread(video_service.delete_run, run.id, self.user)
            release.set()
            await pending
        self.assertEqual(self.store.list_agent_runs(), [])
        self.assertNotIn(run.id, runtime_state.agent_runs)
