"""Inject SQLite faults during debit, receipt persistence and refunds."""
import asyncio
import sqlite3
from unittest.mock import AsyncMock, patch

import httpx

from backend import agent_service, main, runtime_state, video_service
from backend.jimeng_cli import JimengCliResult
from backend.test_account_pool_resilience import AccountPoolTestCase


class BillingRecoveryTest(AccountPoolTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app, raise_app_exceptions=False),
            base_url="http://testserver", headers={"Authorization": f"Bearer {main.create_auth_token(self.user.email)}"},
        )
        self.addAsyncCleanup(self.client.aclose)
        self.scheduler.retry_base_seconds = 0.01
        self.scheduler.task_availability_predicate = agent_service.can_account_run_generation_task
        self.scheduler.task_slot_holder = agent_service.generation_task_slot_holder
        # A simultaneous batch needs an admission lock local to this event loop.
        self.lock = patch.object(video_service, "agent_submission_lock", asyncio.Lock())
        self.lock.start()
        self.addCleanup(self.lock.stop)

    async def post(self, key, **extras):
        return await self.client.post(
            "/agent/runs", headers={"Idempotency-Key": key},
            json={"taskType": "text2video", "idea": "雨后街道", "duration": 5, "ratio": "16:9",
                  "jimengModel": "seedance2.0_vip", "resolution": "720p", **extras},
        )

    def balance(self):
        return self.store.get_user(user_id=self.user.id)["creditBalance"]

    async def test_receipt_write_failure_retries_query_without_refund_or_second_post(self):
        original = agent_service._write_runtime_snapshot
        interrupted = []

        def fail_once(run, shots):
            if not interrupted and shots and shots[0].get("externalTaskId"):
                interrupted.append((shots[0]["accountId"], shots[0]["externalTaskId"]))
                raise sqlite3.OperationalError("database is locked")
            return original(run, shots)

        async def submit(**kwargs):
            await kwargs["before_submit"]()
            await kwargs["on_submit"]("accepted-once")
            self.fail("Expected the receipt write to be interrupted")

        delivery = JimengCliResult(video_url="https://media.example/recovered.mp4", files=[], submit_id="accepted-once")
        with (
            patch.object(agent_service, "_write_runtime_snapshot", fail_once),
            patch.object(agent_service, "generate_media", AsyncMock(side_effect=submit)) as create,
            patch.object(agent_service, "resume_dreamina_video", AsyncMock(return_value=delivery)) as query,
        ):
            response = await self.post("write-fault")
            self.assertEqual(response.status_code, 200, response.text)
            await self.scheduler.wait_idle(timeout=5)
        run_id = response.json()["id"]
        saved = self.store.get_agent_run(run_id)
        self.assertEqual(saved["status"], "completed")
        self.assertEqual(create.await_count, 1)
        self.assertEqual(query.await_count, 1)
        self.assertEqual(query.await_args.kwargs["submit_id"], "accepted-once")
        self.assertEqual(interrupted, [(self.store.list_shots(run_id=run_id)[0]["accountId"], "accepted-once")])
        self.assertEqual(self.balance(), 1000 - saved["creditCost"])
        self.assertEqual(len(self.store.list_credit_transactions(run_id=run_id)), 1)

    async def test_failed_refunds_recover_even_if_older_than_terminal_cache(self):
        failed = []
        for _ in range(3):
            task, shot, run = await self.vip_task()
            run.status = run.stage = shot.status = "failed"
            agent_service.persist_runtime_state(run)
            failed.append(task.run_id)
        with patch.object(runtime_state, "MAX_CACHED_TERMINAL_RUNS", 1):
            agent_service.restore_persistent_state()
            await agent_service.resume_persistent_tasks()
            agent_service.restore_persistent_state()
            await agent_service.resume_persistent_tasks()
        self.assertEqual(self.balance(), 1000)
        for run_id in failed:
            self.assertTrue(self.store.get_agent_run(run_id)["creditRefundedAt"])
            self.assertEqual(len(self.store.list_credit_transactions(run_id=run_id)), 2)

    async def test_refund_write_failure_recovered_by_background_pass_without_restart(self):
        _, shot, run = await self.vip_task()
        run.status = run.stage = shot.status = "failed"
        agent_service.persist_runtime_state(run)
        with patch.object(self.store, "append_credit_transaction", side_effect=sqlite3.OperationalError("locked")):
            with self.assertRaises(sqlite3.OperationalError):
                agent_service.maybe_refund_failed_run(run)
        self.assertEqual(self.balance(), 1000 - run.creditCost)
        self.assertFalse(self.store.get_agent_run(run.id)["creditRefundedAt"])
        await agent_service.reconcile_late_official_results()
        await agent_service.reconcile_late_official_results()
        self.assertEqual(self.balance(), 1000)
        self.assertEqual(len(self.store.list_credit_transactions(run_id=run.id)), 2)

    async def test_duplicate_settlement_cannot_overwrite_late_delivery(self):
        _, shot, run = await self.vip_task()
        self.mark_submitted(shot, run)
        agent_service.expire_generation_run(run)
        stale = run.model_copy(deep=True, update={
            "status": "failed", "stage": "failed", "creditRefundedAt": None, "creditRefund": 0,
        })
        late = JimengCliResult(video_url="https://media.example/late.mp4", files=[], submit_id=shot.externalTaskId)
        with (
            patch.object(agent_service.jimeng_account_pool, "runtime_accounts", return_value=[self.acct_a]),
            patch.object(agent_service, "resume_dreamina_video", AsyncMock(return_value=late)),
        ):
            self.assertEqual(await agent_service.reconcile_late_official_results(), 1)
        agent_service.maybe_refund_failed_run(stale)
        self.assertEqual(self.store.get_agent_run(run.id)["status"], "completed")
        self.assertEqual(main.agent_runs[run.id].status, "completed")
        self.assertEqual(self.balance(), 1000)
        self.assertEqual(len(self.store.list_credit_transactions(run_id=run.id)), 2)
