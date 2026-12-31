"""Account-pool resilience: restarts, pinned submissions and expired logins."""
import asyncio
import inspect
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from httpx import ASGITransport, AsyncClient

from backend import agent_service, app_config, jimeng_cli, main
from backend.generation_scheduler import GenerationAccount, GenerationScheduler
from backend.jimeng_account_pool import JimengAccountInUse, JimengAccountPoolError
from backend.jimeng_cli import (
    JimengAccountLeaseBusy,
    JimengAccountUnavailable,
    JimengCliConcurrencyLimited,
    JimengCliOfficialLoginRequired,
    JimengCliResult,
    JimengCliSpawnError,
    JimengCliTaskPending,
)


class AccountPoolTestCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.temp_dir.name)
        self.patches = [
            patch.object(app_config, "DATA_DIR", self.data_dir),
            patch.object(app_config, "USERS_FILE", self.data_dir / "users.json"),
            patch.object(app_config, "SETTINGS_FILE", self.data_dir / "agent_settings.json"),
            patch.object(app_config, "TRANSACTIONS_FILE", self.data_dir / "credit_transactions.json"),
            patch.object(app_config, "UPLOADS_DIR", self.data_dir / "uploads"),
            patch.object(app_config, "OUTPUTS_DIR", self.data_dir / "outputs"),
            patch.object(agent_service, "assert_account_pool_supports_task_type", lambda task_type: None),
        ]
        for item in self.patches:
            item.start()
        app_config._state_store_cache = None
        app_config._migrated_store_paths.clear()
        main.agent_runs.clear()
        main.agent_run_idempotency.clear()
        main.shots_db.clear()
        main.uploaded_references.clear()
        self.scheduler = GenerationScheduler(
            accounts=[GenerationAccount(id="acct-a"), GenerationAccount(id="acct-b")],
            executor=main.execute_generation_task,
            failure_handler=main.handle_generation_failure,
            retry_predicate=main.is_retryable_generation_error,
        )
        self.scheduler_patch = patch.object(agent_service, "generation_scheduler", self.scheduler)
        self.scheduler_patch.start()
        self.store = main.get_state_store()
        for account_id in ("acct-a", "acct-b"):
            self.store.create_jimeng_account({
                "id": account_id, "displayName": account_id,
                "tokenPoolFile": str(self.data_dir / f"{account_id}.json"),
                "homeDir": str(self.data_dir / account_id),
            })
            self.store.update_jimeng_account(
                account_id, {"officialLoginState": "logged_in", "healthState": "healthy"},
            )
        self.acct_a = GenerationAccount(id="acct-a")
        self.acct_b = GenerationAccount(id="acct-b")
        self.user = main.UserRecord(
            id="pool-user", name="账号池用户", email="pool@example.com",
            passwordHash="not-used", creditBalance=1000, createdAt=main.time.time(),
        )
        main.save_users({self.user.email: self.user})

    async def asyncTearDown(self):
        await self.scheduler.stop()
        self.scheduler_patch.stop()
        for item in reversed(self.patches):
            item.stop()
        app_config._state_store_cache = None
        app_config._migrated_store_paths.clear()
        self.temp_dir.cleanup()

    async def vip_task(self):
        queued = []

        async def accept(tasks, before_enqueue=None):
            if before_enqueue:
                result = before_enqueue()
                if inspect.isawaitable(result):
                    await result
            queued.extend(tasks)
            return len(queued)

        payload = main.AgentCreatePayload(
            creationMode="single", idea="白猫在窗台上眨眼。", duration=5,
            style="电影感", ratio="16:9", jimengModel="seedance2.0_vip",
        )
        with patch.object(self.scheduler, "submit_many", accept):
            await main.create_agent_run(payload, self.user, f"vip-{len(main.agent_runs)}")
        task = queued[0]
        return task, main.shots_db[task.scene_id], main.agent_runs[task.run_id]

    def mark_submitted(self, shot, run, account_id="acct-a", submit_id="official-submit-1"):
        shot.externalTaskId = submit_id
        shot.externalStatus = "querying"
        shot.accountId = account_id
        shot.status = "generating"
        run.status = "generating"
        run.generationStartedAt = main.time.time()
        agent_service.persist_runtime_state(run)


class AccountPoolResilienceTest(AccountPoolTestCase):
    # --- restarts ---------------------------------------------------------

    async def test_late_reconciliation_rejects_mixed_cli_receipts_and_urls(self):
        _, shot, run = await self.vip_task()
        self.mark_submitted(shot, run, submit_id="receipt-A")
        agent_service.expire_generation_run(run)
        foreign = {"submit_id": "receipt-B", "gen_status": "success", "video_url": "https://media.example/other.mp4"}
        original = {"submit_id": "receipt-A"}
        account = GenerationAccount(id=self.acct_a.id, command=("fake-dreamina",))
        for reply in (
            {**original, "data": foreign},
            {"results": [{**original, "gen_status": "success"}, foreign]},
            {**foreign, **original, "task_id": "receipt-B"},
            {**original, "data": {"submitId": "receipt-B", "gen_status": "fail", "fail_reason": "other"}},
            {**original, "ret": 403, "message": "denied"},
        ):
            with (
                self.subTest(reply=reply),
                patch.object(agent_service.jimeng_account_pool, "runtime_accounts", return_value=[account]),
                patch.object(jimeng_cli, "run_cli_json", AsyncMock(return_value=reply)),
                patch.object(jimeng_cli.asyncio, "sleep", AsyncMock()),
            ):
                self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
                saved = self.store.get_shot(shot.id)
                self.assertEqual(saved["externalTaskId"], "receipt-A")
                self.assertFalse(saved["mediaUrls"])
                self.assertEqual(self.store.get_agent_run(run.id)["status"], "reconciling")

    async def test_wrong_task_download_is_not_delivered_after_later_poll_or_restart(self):
        _, shot, run = await self.vip_task()
        self.mark_submitted(shot, run)
        agent_service.expire_generation_run(run)
        output = app_config.OUTPUTS_DIR / run.id / shot.id
        output.mkdir(parents=True, exist_ok=True)
        # A legacy process may already have written an unverified result.
        stale = output / "old.mp4"
        stale.write_bytes(b"partial")
        wrong = []

        async def query(command, **kwargs):
            self.assertIn("--submit_id=official-submit-1", command)
            if not wrong:
                path = Path(command[command.index("--download_dir") + 1]) / "foreign.mp4"
                path.write_bytes(b"another account")
                wrong.append(path)
                return {"submit_id": "unrelated", "gen_status": "success", "downloaded_files": [str(path)]}
            return {
                "submit_id": "official-submit-1", "gen_status": "success",
                "downloaded_files": [str(stale), str(wrong[0])], "video_url": "https://media.example/correct.mp4",
            }

        account = GenerationAccount(id=self.acct_a.id, command=("fake-dreamina",))
        with (
            patch.object(agent_service.jimeng_account_pool, "runtime_accounts", return_value=[account]),
            patch.object(jimeng_cli, "run_cli_json", query),
            patch.object(jimeng_cli.asyncio, "sleep", AsyncMock()),
        ):
            self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
            agent_service.restore_persistent_state()
            self.assertEqual(agent_service.recover_late_downloaded_runs(), 0)
            await agent_service.resume_persistent_tasks()
            self.assertEqual(main.agent_runs[run.id].status, "reconciling")
            self.assertEqual(await agent_service.reconcile_late_official_results(), 1)
        self.assertFalse(wrong[0].exists())
        self.assertTrue(stale.exists())
        self.assertEqual(self.store.get_shot(shot.id)["mediaUrls"], ["https://media.example/correct.mp4"])
        self.assertEqual(self.store.get_user(user_id=self.user.id)["creditBalance"], 1000)

    async def test_stop_reconciliation_while_query_completes_cannot_reopen_or_deliver(self):
        _, shot, run = await self.vip_task()
        self.mark_submitted(shot, run)
        agent_service.expire_generation_run(run)

        async def query(**kwargs):
            agent_service.stop_reconciling_run(run.id)
            await kwargs["on_update"](jimeng_cli.JimengCliTaskUpdate(shot.externalTaskId, "success"))
            return JimengCliResult(video_url="https://media.example/late.mp4", files=[], submit_id=shot.externalTaskId)

        with (
            patch.object(agent_service.jimeng_account_pool, "runtime_accounts", return_value=[self.acct_a]),
            patch.object(agent_service, "resume_dreamina_video", query),
        ):
            self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
        self.assertEqual(self.store.get_agent_run(run.id)["status"], "failed")
        self.assertEqual(self.store.get_shot(shot.id)["externalReconciliationState"], "expired")
        self.assertIsNone(self.store.get_agent_run(run.id)["finalVideoUrl"])

    async def test_restart_preserves_paid_task_deadline_and_rejects_queue_cancel(self):
        task, shot, run = await self.vip_task()
        self.mark_submitted(shot, run)
        # Older processes rewrote accepted tasks as queued on restart.
        run.status = "queued"
        shot.status = "waiting"
        agent_service.persist_runtime_state(run)
        self.scheduler.availability_predicate = lambda _: False
        agent_service.restore_persistent_state()
        await agent_service.resume_persistent_tasks()
        async with AsyncClient(
            transport=ASGITransport(app=main.app), base_url="http://testserver",
            headers={"Authorization": f"Bearer {main.create_auth_token(self.user.email)}"},
        ) as client:
            response = await client.post(f"/agent/runs/{run.id}/cancel")
            self.assertEqual(response.status_code, 409)
        restored = main.agent_runs[run.id]
        self.assertEqual(restored.status, "generating")
        self.assertEqual(restored.generationStartedAt, run.generationStartedAt)
        self.assertEqual(self.store.get_shot(task.scene_id)["externalTaskId"], shot.externalTaskId)
        self.assertEqual(len(self.store.list_credit_transactions(run_id=run.id)), 1)

    async def test_no_available_accounts_refunds_expired_poll_then_delivers_late_result_once(self):
        task, shot, run = await self.vip_task()
        self.mark_submitted(shot, run)
        self.scheduler.availability_predicate = lambda _: False
        await self.scheduler.submit_many([task])
        run.generationStartedAt -= app_config.GENERATION_RUN_TIMEOUT_SECONDS + 1
        late = AsyncMock(side_effect=[
            JimengCliTaskPending(shot.externalTaskId),
            JimengCliResult(video_url="https://media.example/recovered.mp4", files=[], submit_id=shot.externalTaskId),
        ])
        with (
            patch.object(agent_service, "resume_dreamina_video", late),
            patch.object(agent_service.jimeng_account_pool, "runtime_accounts", return_value=[self.acct_b, self.acct_a]),
            patch.object(agent_service, "generate_media", AsyncMock()) as submit,
        ):
            await agent_service.reconcile_late_official_results()
            self.assertEqual(run.status, "reconciling")
            self.assertIsNotNone(run.creditRefundedAt)
            self.assertEqual(self.scheduler.snapshot()["pending"], 0)
            agent_service.restore_persistent_state()
            await agent_service.resume_persistent_tasks()
            await agent_service.reconcile_late_official_results()
            await agent_service.reconcile_late_official_results()
            submit.assert_not_awaited()
        self.assertEqual([call.kwargs["submit_id"] for call in late.await_args_list], [shot.externalTaskId] * 2)
        self.assertEqual(self.store.get_agent_run(run.id)["status"], "completed")
        self.assertEqual(self.store.get_user(user_id=self.user.id)["creditBalance"], 1000)
        self.assertCountEqual([tx["type"] for tx in self.store.list_credit_transactions(run_id=run.id)], ["debit", "refund"])

    async def test_refunded_order_waits_for_the_enabled_original_official_login(self):
        _, shot, run = await self.vip_task()
        self.mark_submitted(shot, run)
        self.assertTrue(agent_service.expire_generation_run(run))
        ledger = self.store.list_credit_transactions(run_id=run.id)
        self.assertCountEqual([tx["type"] for tx in ledger], ["debit", "refund"])
        pool = agent_service.jimeng_account_pool
        owner = GenerationAccount(id=self.acct_a.id, backend="dreamina", command=("synthetic-owner",))
        receipt = shot.externalTaskId
        with (
            patch.object(pool, "runtime_accounts", return_value=[self.acct_b, owner]),
            patch.object(agent_service, "resume_dreamina_video", AsyncMock(side_effect=JimengCliTaskPending(receipt))) as poll,
            patch.object(agent_service, "generate_media", AsyncMock()) as submit,
        ):
            for enabled, login, authorizing, legacy in (
                (False, "logged_in", False, False), (True, "expired", False, False),
                (True, "logged_in", True, False), (True, "logged_in", False, True),
            ):
                self.store.update_jimeng_account(owner.id, {"enabled": enabled, "officialLoginState": login})
                with (
                    self.subTest(enabled=enabled, login=login, authorizing=authorizing, legacy=legacy),
                    patch.object(pool, "official_login_running", return_value=authorizing),
                    patch.object(pool, "login_running", return_value=legacy),
                ):
                    poll.reset_mock()
                    self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
                    self.assertEqual(self.store.get_agent_run(run.id)["status"], "reconciling")
                    self.assertEqual(self.store.get_shot(shot.id)["externalTaskId"], receipt)
                    poll.assert_not_awaited()
            agent_service.restore_persistent_state()
            await agent_service.resume_persistent_tasks()
            poll.reset_mock()
            poll.side_effect = None
            poll.return_value = JimengCliResult("https://media.example/late.mp4", [], receipt)
            self.assertEqual(await agent_service.reconcile_late_official_results(), 1)
            self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
            poll.assert_awaited_once()
            self.assertEqual(poll.await_args.kwargs["command_override"], owner.command)
            self.assertEqual(poll.await_args.kwargs["submit_id"], receipt)
            submit.assert_not_awaited()
        self.assertEqual(self.store.list_credit_transactions(run_id=run.id), ledger)

    async def test_missing_account_id_does_not_use_an_unrelated_new_account(self):
        task, shot, run = await self.vip_task()
        self.mark_submitted(shot, run, account_id=None)
        with patch.object(agent_service.jimeng_account_pool, "runtime_accounts", return_value=[self.acct_b]):
            self.assertIsNone(agent_service.late_reconciliation_account(shot))
        self.assertFalse(agent_service.can_account_run_generation_task(task, self.acct_b))

    async def test_executor_does_not_poll_submitted_task_on_different_account(self):
        task, shot, run = await self.vip_task()
        self.mark_submitted(shot, run)
        wrong = AsyncMock(return_value=JimengCliResult(video_url="https://media.example/wrong.mp4", files=[]))
        with patch.object(agent_service, "resume_dreamina_video", wrong), self.assertRaises(JimengCliTaskPending):
            await main.execute_generation_task(task, self.acct_b)
        wrong.assert_not_awaited()
        self.assertEqual(shot.accountId, self.acct_a.id)

    async def test_crash_while_official_submit_is_accepted_never_resubmits(self):
        task, shot, run = await self.vip_task()
        account = GenerationAccount(id="acct-a", backend="dreamina", command=("fake-dreamina",))
        accepted = []

        async def submit(command, **kwargs):
            accepted.append(command)
            # Simulate a process stop after the provider accepted the task,
            # before it returned the submit id to the client.
            raise asyncio.CancelledError

        with patch.object(jimeng_cli, "run_cli_json", submit), self.assertRaises(asyncio.CancelledError):
            await main.execute_generation_task(task, account)
        self.assertEqual(len(accepted), 1)
        self.assertIn("text2video", accepted[0])
        agent_service.restore_persistent_state()
        with patch.object(self.scheduler, "submit_many", AsyncMock()) as dispatch:
            await agent_service.resume_persistent_tasks()
            dispatch.assert_not_awaited()
        restored = self.store.get_agent_run(run.id)
        self.assertEqual((restored["status"], restored["stage"]), ("failed", "manual_reconciliation"))
        self.assertTrue(self.store.get_shot(shot.id)["externalSubmissionUncertain"])
        self.assertEqual(self.store.get_shot(shot.id)["accountId"], account.id)
        self.assertEqual(self.store.get_user(user_id=self.user.id)["creditBalance"], 1000 - run.creditCost)
        self.assertEqual(len(self.store.list_credit_transactions(user_id=self.user.id)), 1)

    async def test_cli_lost_response_never_retries_but_unstarted_command_can_retry(self):
        for error in (
            jimeng_cli.JimengCliError("即梦 CLI 命令失败：connection reset by peer"),
            jimeng_cli.JimengCliError("即梦 CLI 未返回可解析的 JSON 结果"),
            jimeng_cli.JimengCliError("即梦 CLI 命令超时"),
            jimeng_cli.JimengCliSpawnError("启动失败"),
            JimengCliConcurrencyLimited("ret=1310"),
        ):
            with self.subTest(error=error):
                task, shot, run = await self.vip_task()
                account = GenerationAccount(id="acct-a", backend="dreamina", command=("fake-dreamina",))
                safe = isinstance(error, (JimengCliSpawnError, JimengCliConcurrencyLimited))
                expected = type(error) if safe else jimeng_cli.JimengCliSubmissionUncertain
                with patch.object(jimeng_cli, "run_cli_json", AsyncMock(side_effect=error)), self.assertRaises(expected) as caught:
                    await main.execute_generation_task(task, account)
                self.assertEqual(main.is_retryable_generation_error(caught.exception), safe)
                await main.handle_generation_failure(task, account, caught.exception, safe)
                self.assertEqual(self.store.get_shot(shot.id)["externalSubmissionUncertain"], not safe)
                self.assertEqual(self.store.get_agent_run(run.id)["stage"] == "manual_reconciliation", not safe)

    async def test_stale_lease_after_restart_waits_and_keeps_the_submit_id(self):
        task, shot, run = await self.vip_task()
        self.mark_submitted(shot, run)
        # The process polling this task was killed and left its lease behind.
        self.assertIsNotNone(self.store.acquire_jimeng_account_lease(
            lease_id="lease-from-dead-process", account_id="acct-a", run_id=run.id,
            scene_id=shot.id, max_concurrency=1, ttl_seconds=180, bypass_queue=True,
        ))
        self.assertEqual(self.store.release_stale_jimeng_account_leases(), [])

        with self.assertRaises(JimengAccountLeaseBusy) as caught:
            await main.execute_generation_task(task, self.acct_a)
        self.assertTrue(main.is_retryable_generation_error(caught.exception))
        await main.handle_generation_failure(task, self.acct_a, caught.exception, True)
        self.assertEqual(shot.externalTaskId, "official-submit-1")
        self.assertEqual(shot.accountId, "acct-a")

        # Once the abandoned lease is gone the same submit id is resumed.
        self.store.release_jimeng_account_lease("lease-from-dead-process")
        resume = AsyncMock(return_value=JimengCliResult(
            video_url="https://media.example/clip.mp4", files=[], submit_id="official-submit-1",
        ))
        with patch.object(agent_service, "resume_dreamina_video", resume), \
                patch.object(agent_service, "generate_media", AsyncMock()) as submit:
            await main.execute_generation_task(task, self.acct_a)
        self.assertEqual(resume.await_args.kwargs["submit_id"], "official-submit-1")
        submit.assert_not_awaited()
        self.assertEqual(shot.status, "completed")
        self.assertEqual(self.store.list_jimeng_account_leases(), [])

    async def test_heartbeat_renews_the_lease_while_the_task_runs(self):
        task, shot, run = await self.vip_task()
        expiries = []

        async def slow_execution(_task, _account):
            for _ in range(2):
                expiries.append(self.store.list_jimeng_account_leases()[0]["expiresAt"])
                await asyncio.sleep(0.15)

        with patch.object(app_config, "GENERATION_LEASE_HEARTBEAT_SECONDS", 0.05), \
                patch.object(agent_service, "_execute_generation_task", slow_execution):
            await main.execute_generation_task(task, self.acct_a)

        self.assertGreater(expiries[1], expiries[0])
        self.assertEqual(self.store.list_jimeng_account_leases(), [])

    # --- pinning ----------------------------------------------------------

    async def test_submitted_task_only_runs_on_the_account_that_submitted_it(self):
        task, shot, run = await self.vip_task()
        self.assertTrue(agent_service.can_account_run_generation_task(task, self.acct_b))

        self.mark_submitted(shot, run, account_id="acct-a")
        self.assertFalse(agent_service.can_account_run_generation_task(task, self.acct_b))
        self.assertTrue(agent_service.can_account_run_generation_task(task, self.acct_a))

    async def test_overdue_pinned_task_expires_on_any_account_without_querying(self):
        task, shot, run = await self.vip_task()
        self.mark_submitted(shot, run, account_id="acct-a")
        # acct-a never comes back (its login expired and nobody re-authorized).
        run.generationStartedAt = main.time.time() - app_config.GENERATION_RUN_TIMEOUT_SECONDS - 10
        self.assertTrue(agent_service.can_account_run_generation_task(task, self.acct_b))

        with patch.object(agent_service, "resume_dreamina_video", AsyncMock()) as resume, \
                patch.object(agent_service, "generate_media", AsyncMock()) as submit:
            await main.execute_generation_task(task, self.acct_b)

        resume.assert_not_awaited()
        submit.assert_not_awaited()
        self.assertEqual(run.status, "reconciling")
        self.assertIsNotNone(run.creditRefundedAt)
        # Late reconciliation later queries the same submit id on acct-a.
        self.assertEqual((shot.externalTaskId, shot.accountId), ("official-submit-1", "acct-a"))
        self.assertEqual(shot.externalReconciliationState, "pending")

    async def test_failures_never_move_or_clear_a_submitted_task(self):
        task, shot, run = await self.vip_task()
        self.mark_submitted(shot, run, account_id="acct-a")

        await main.handle_generation_failure(task, self.acct_a, JimengCliConcurrencyLimited("ret=1310"), True)
        self.assertEqual((shot.externalTaskId, shot.accountId), ("official-submit-1", "acct-a"))
        self.assertEqual(run.status, "generating")

        await main.handle_generation_failure(task, self.acct_b, JimengCliTaskPending("official-submit-1"), True)
        self.assertEqual(shot.accountId, "acct-a")

    # --- expired official logins ------------------------------------------

    async def test_expired_login_before_submission_moves_the_task_to_another_account(self):
        task, shot, run = await self.vip_task()
        expired = JimengCliOfficialLoginRequired("官方 dreamina CLI 登录已失效", detail="未检测到有效登录态")
        notify = Mock()
        with patch.object(agent_service, "generate_media", AsyncMock(side_effect=expired)), \
                patch.object(agent_service, "notify_jimeng_login_expired", notify):
            with self.assertRaises(JimengAccountUnavailable) as caught:
                await main.execute_generation_task(task, self.acct_a)

        record = self.store.get_jimeng_account("acct-a")
        self.assertEqual((record["officialLoginState"], record["healthState"]), ("expired", "unhealthy"))
        notify.assert_called_once_with("acct-a")
        self.assertFalse(agent_service.jimeng_account_pool.is_available("acct-a"))
        self.assertTrue(agent_service.jimeng_account_pool.is_available("acct-b"))
        self.assertTrue(main.is_retryable_generation_error(caught.exception))

        await main.handle_generation_failure(task, self.acct_a, caught.exception, True)
        self.assertEqual((shot.status, shot.externalTaskId, run.status), ("waiting", None, "queued"))

    async def test_expired_login_with_no_other_account_fails_the_task(self):
        task, shot, run = await self.vip_task()
        self.store.update_jimeng_account("acct-b", {"enabled": False})
        expired = JimengCliOfficialLoginRequired("官方 dreamina CLI 登录已失效")
        with patch.object(agent_service, "generate_media", AsyncMock(side_effect=expired)), \
                patch.object(agent_service, "notify_jimeng_login_expired", Mock()):
            with self.assertRaises(JimengCliOfficialLoginRequired) as caught:
                await main.execute_generation_task(task, self.acct_a)

        self.assertFalse(main.is_retryable_generation_error(caught.exception))

    async def test_query_compliance_warning_without_terminal_failure_preserves_the_debit(self):
        task, shot, run = await self.vip_task()
        self.mark_submitted(shot, run, account_id="acct-a")
        account = GenerationAccount(id=self.acct_a.id, command=("fake",))
        for detail in (
            "AigcComplianceConfirmationRequired private-debug-output",
            '{"status":"error","submit_id":"official-submit-1","reason":"AigcComplianceConfirmationRequired"}',
            '{"submit_id":"official-submit-1","status":"error","data":{"gen_status":"processing"}}',
        ):
            refusal = jimeng_cli.JimengCliComplianceConfirmationRequired(detail)
            with (
                self.subTest(detail=detail),
                patch.object(jimeng_cli, "run_cli_json", AsyncMock(side_effect=refusal)),
                patch.object(jimeng_cli.asyncio, "sleep", AsyncMock()),
            ):
                with self.assertRaises(JimengCliTaskPending) as caught:
                    await main.execute_generation_task(task, account)
                self.assertIn("合规", str(caught.exception))
                await main.handle_generation_failure(task, account, caught.exception, True)
        self.assertEqual((shot.externalTaskId, shot.accountId), ("official-submit-1", "acct-a"))
        self.assertNotIn("private-debug-output", str(self.store.get_shot(shot.id)))
        self.assertEqual([t["type"] for t in self.store.list_credit_transactions(run_id=run.id)], ["debit"])
        result = JimengCliResult("https://media.example/owned.mp4", [], "official-submit-1")
        with patch.object(agent_service, "resume_dreamina_video", AsyncMock(return_value=result)) as resumed:
            await main.execute_generation_task(task, account)
        self.assertEqual(resumed.await_args.kwargs["submit_id"], "official-submit-1")
        self.assertEqual(self.store.get_agent_run(run.id)["status"], "completed")

    async def test_confirmed_compliance_failure_on_the_same_receipt_refunds_once(self):
        task, shot, run = await self.vip_task()
        self.mark_submitted(shot, run, account_id="acct-a")
        account = GenerationAccount(id=self.acct_a.id, command=("fake",))
        refusal = jimeng_cli.JimengCliComplianceConfirmationRequired(
            '{"submit_id":"official-submit-1","gen_status":"failed","reason":"AigcComplianceConfirmationRequired"}'
        )
        with (
            patch.object(jimeng_cli, "run_cli_json", AsyncMock(side_effect=refusal)),
            patch.object(jimeng_cli.asyncio, "sleep", AsyncMock()),
        ):
            with self.assertRaises(jimeng_cli.JimengCliGenerationFailed) as caught:
                await main.execute_generation_task(task, account)
        self.assertEqual(caught.exception.submit_id, "official-submit-1")
        self.assertFalse(agent_service.is_retryable_generation_error(caught.exception))
        await main.handle_generation_failure(task, account, caught.exception, False)
        self.assertEqual(self.store.get_user(user_id=self.user.id)["creditBalance"], 1000)
        self.assertCountEqual([t["type"] for t in self.store.list_credit_transactions(run_id=run.id)], ["debit", "refund"])

    async def test_expired_login_while_polling_keeps_the_task_on_its_account(self):
        task, shot, run = await self.vip_task()
        self.mark_submitted(shot, run, account_id="acct-a")
        expired = JimengCliOfficialLoginRequired("官方 dreamina CLI 登录已失效")
        with patch.object(agent_service, "resume_dreamina_video", AsyncMock(side_effect=expired)), \
                patch.object(agent_service, "notify_jimeng_login_expired", Mock()):
            with self.assertRaises(JimengCliTaskPending) as caught:
                await main.execute_generation_task(task, self.acct_a)

        self.assertEqual(caught.exception.submit_id, "official-submit-1")
        self.assertEqual(self.store.get_jimeng_account("acct-a")["officialLoginState"], "expired")
        await main.handle_generation_failure(task, self.acct_a, caught.exception, True)
        self.assertEqual((shot.externalTaskId, shot.accountId), ("official-submit-1", "acct-a"))

    async def test_periodic_check_alerts_once_per_newly_expired_account(self):
        async def refresh(account_id, **kwargs):
            self.assertTrue(kwargs["fetch_credit"])
            state = "expired" if account_id == "acct-a" else "logged_in"
            return {"id": account_id, "officialLoginState": state}

        notify = Mock()
        with patch.object(agent_service.jimeng_account_pool, "refresh_account", AsyncMock(side_effect=refresh)) as refresh_mock, \
                patch.object(agent_service, "notify_jimeng_login_expired", notify):
            expired = await agent_service.check_jimeng_account_logins()

        self.assertEqual(expired, 1)
        self.assertEqual(refresh_mock.await_count, 2)
        notify.assert_called_once_with("acct-a")

    async def test_cli_spawn_failure_is_retryable(self):
        self.assertTrue(main.is_retryable_generation_error(JimengCliSpawnError("即梦 CLI 进程暂时无法启动")))

    # --- deleting a pool account -------------------------------------------

    async def test_deleting_an_account_requires_it_disabled_and_idle(self):
        pool = agent_service.jimeng_account_pool
        with self.assertRaises(JimengAccountInUse):
            await agent_service.delete_jimeng_account("acct-b", actor="admin@example.com")

        # A submitted task can only be queried on acct-b: deletion must wait.
        task, shot, run = await self.vip_task()
        self.mark_submitted(shot, run, account_id="acct-b")
        self.store.update_jimeng_account("acct-b", {"enabled": False})
        with self.assertRaises(JimengAccountInUse) as caught:
            await agent_service.delete_jimeng_account("acct-b", actor="admin@example.com")
        self.assertIn("1 个已提交的任务", str(caught.exception))

        # So must an expired run whose result is still being recovered.
        shot.status = "reconciling"
        shot.externalReconciliationState = "pending"
        with self.assertRaises(JimengAccountInUse):
            await agent_service.delete_jimeng_account("acct-b", actor="admin@example.com")
        self.assertEqual(pool.store.get_jimeng_account("acct-b")["id"], "acct-b")

    async def test_deleting_an_idle_account_removes_it_and_its_saved_logins(self):
        home = self.data_dir / "acct-b"
        (home / ".dreamina").mkdir(parents=True)
        (home / ".dreamina" / "token.json").write_text("{}", encoding="utf-8")
        self.store.update_jimeng_account("acct-b", {"enabled": False, "homeDir": str(home)})
        self.scheduler.register_account(agent_service.novel_lane_account("acct-b"))

        with patch.object(agent_service.jimeng_account_pool, "accounts_dir", self.data_dir.resolve()):
            await agent_service.delete_jimeng_account("acct-b", actor="admin@example.com")

        with self.assertRaises(main.RecordNotFoundError):
            self.store.get_jimeng_account("acct-b")
        self.assertFalse(home.exists())
        self.assertEqual([account.id for account in self.scheduler.accounts], ["acct-a"])
        self.assertEqual(self.store.list_jimeng_account_events(account_id="acct-b"), [])

    async def test_server_configured_accounts_cannot_be_deleted(self):
        self.store.update_jimeng_account("acct-b", {"enabled": False})
        pool = agent_service.jimeng_account_pool
        with patch.dict(pool.configured_accounts, {"acct-b": GenerationAccount(id="acct-b")}):
            with self.assertRaises(JimengAccountPoolError) as caught:
                await agent_service.delete_jimeng_account("acct-b", actor="admin@example.com")
        self.assertNotIsInstance(caught.exception, JimengAccountInUse)
        self.assertEqual(self.store.get_jimeng_account("acct-b")["id"], "acct-b")


if __name__ == "__main__":
    unittest.main()
