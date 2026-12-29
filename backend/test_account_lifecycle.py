"""Admin account lifecycle through ASGI with disposable accounts and a second SQLite writer."""
import asyncio
import secrets
import sqlite3
import threading
from unittest.mock import AsyncMock, patch

from httpx import ASGITransport, AsyncClient

from backend import agent_service, main
from backend.generation_scheduler import GenerationAccount
from backend.jimeng_account_pool import JimengAccountPoolError, JimengAccountPoolService
from backend.jimeng_cli import JimengCliResult
from backend.state_store import StateStore
from backend.test_account_pool_resilience import AccountPoolTestCase


class AccountLifecycleTest(AccountPoolTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.admin = self.user.model_copy(update={
            "id": "lifecycle-admin", "email": "lifecycle@example.test", "role": "super_admin",
        })
        main.save_users({self.admin.email: self.admin})
        self.client = AsyncClient(
            transport=ASGITransport(app=main.app, raise_app_exceptions=False), base_url="http://testserver",
            headers={"Authorization": f"Bearer {main.create_auth_token(self.admin.email)}"},
        )
        self.addAsyncCleanup(self.client.aclose)
        self.pool = agent_service.jimeng_account_pool
        self.route = "/admin/jimeng/accounts/acct-a"
        self.writer = StateStore(self.store.database_path, busy_timeout_ms=500)
        self.home = self.data_dir / self.acct_a.id
        self.home.mkdir()
        self.marker = self.home / "fake-account.txt"
        self.marker.write_text("test", encoding="utf-8")
        directory = patch.object(self.pool, "accounts_dir", self.data_dir.resolve())
        directory.start()
        self.addCleanup(directory.stop)

    async def test_create_disable_and_remove_updates_the_scheduler_and_the_audit_log(self):
        with patch.dict(self.pool._runtime_accounts):
            created = await self.client.post("/admin/jimeng/accounts", json={"displayName": "new slot"})
            self.assertEqual(created.status_code, 201, created.text)
            row, = [x for x in self.store.list_jimeng_accounts() if x["displayName"] == "new slot"]
            account = row["id"]
            route = "/admin/jimeng/accounts/" + account
            self.assertIn(account, self.pool._runtime_accounts)
            self.assertEqual({s.id for s in self.scheduler.accounts} - {"acct-a", "acct-b"}, {account, "novel:" + account})
            self.assertEqual((await self.client.delete(route)).status_code, 409)
            disabled = await self.client.put(route + "/enabled", json={"enabled": False})
            self.assertEqual(disabled.status_code, 200, disabled.text)
            events = self.store.list_jimeng_account_events(account_id=account)
            self.assertCountEqual([event["eventType"] for event in events], ["created", "disabled"])
            self.assertEqual({event["actor"] for event in events}, {self.admin.email})
            deleted = await self.client.delete(route)
            self.assertEqual(deleted.status_code, 200, deleted.text)
            self.assertNotIn(account, self.pool._runtime_accounts)
            self.assertEqual({s.id for s in self.scheduler.accounts}, {"acct-a", "acct-b"})
            self.assertFalse((self.data_dir / account).exists())
            self.assertEqual((await self.client.delete(route)).status_code, 404)

    async def race_delete(self, intervene, status):
        self.store.update_jimeng_account(self.acct_a.id, {"enabled": False})
        remove = self.store.delete_jimeng_account
        before = []

        def interleave(*args, **kwargs):
            intervene()
            before.append(True)
            return remove(*args, **kwargs)

        with patch.object(self.store, "delete_jimeng_account", interleave):
            response = await self.client.delete(self.route)
        self.assertEqual(before, [True])
        self.assertEqual(response.status_code, status, response.text)
        self.assertTrue(self.marker.is_file())
        self.assertEqual(self.store.get_jimeng_account(self.acct_a.id)["id"], self.acct_a.id)
        self.assertIn(self.acct_a.id, [a.id for a in self.scheduler.accounts])

    async def test_a_new_lease_before_deletion_keeps_credentials_and_execution_rights(self):
        def acquire():
            self.assertIsNotNone(self.writer.acquire_jimeng_account_lease(
                account_id=self.acct_a.id, lease_id="concurrent", run_id="run-1",
                scene_id="scene-1", max_concurrency=1, ttl_seconds=60,
            ))

        await self.race_delete(acquire, 409)
        self.assertEqual([x["id"] for x in self.store.list_jimeng_account_leases()], ["concurrent"])

    async def test_another_admin_reenabled_the_slot_before_deletion(self):
        await self.race_delete(lambda: self.writer.update_jimeng_account(self.acct_a.id, {"enabled": True}), 409)
        self.assertTrue(self.store.get_jimeng_account(self.acct_a.id)["enabled"])

    async def test_logout_during_deletion_is_rechecked_in_the_final_write(self):
        await self.race_delete(lambda: self.writer.update_user_metadata(self.admin.id, increments=["tokenVersion"]), 401)

    async def test_logout_during_disablement_keeps_enabled_and_creates_no_event(self):
        toggle = self.pool.set_enabled

        def revoke(*args, **kwargs):
            self.writer.update_user_metadata(self.admin.id, increments=["tokenVersion"])
            return toggle(*args, **kwargs)

        with patch.object(self.pool, "set_enabled", revoke):
            response = await self.client.put(self.route + "/enabled", json={"enabled": False})
        self.assertEqual(response.status_code, 401, response.text)
        self.assertTrue(self.store.get_jimeng_account(self.acct_a.id)["enabled"])
        self.assertEqual(self.store.list_jimeng_account_events(account_id=self.acct_a.id), [])

    async def test_account_and_audit_event_commit_together(self):
        with patch.object(self.store, "append_jimeng_account_event", side_effect=sqlite3.OperationalError("test")):
            response = await self.client.put(self.route + "/enabled", json={"enabled": False})
        self.assertEqual(response.status_code, 503, response.text)
        self.assertTrue(self.store.get_jimeng_account(self.acct_a.id)["enabled"])
        self.assertEqual(self.store.list_jimeng_account_events(account_id=self.acct_a.id), [])

    async def test_a_revoked_admin_cannot_add_an_account_or_a_directory(self):
        create = self.pool.create_account

        def revoke(*args, **kwargs):
            self.writer.update_user_metadata(self.admin.id, increments=["tokenVersion"])
            return create(*args, **kwargs)

        with (
            patch.object(self.pool, "create_account", revoke),
            patch.dict(self.pool._runtime_accounts),
        ):
            response = await self.client.post("/admin/jimeng/accounts", json={"displayName": "blocked"})
        self.assertEqual(response.status_code, 401, response.text)
        self.assertEqual(len(self.store.list_jimeng_accounts()), 2)
        self.assertEqual(list(self.data_dir.glob("jimeng-*")), [])

    async def test_failed_account_creation_event_cannot_leave_a_dispatchable_slot(self):
        with (
            patch.object(self.store, "append_jimeng_account_event", side_effect=sqlite3.OperationalError("test")),
            patch.dict(self.pool._runtime_accounts),
        ):
            response = await self.client.post("/admin/jimeng/accounts", json={"displayName": "aborted"})
            self.assertEqual(response.status_code, 503, response.text)
            self.assertEqual(len(self.store.list_jimeng_accounts()), 2)
            self.assertNotIn("aborted", [x["displayName"] for x in self.store.list_jimeng_accounts()])
            self.assertEqual(list(self.data_dir.glob("jimeng-*")), [])
        self.assertEqual(len(self.scheduler.accounts), 2)

    async def test_an_initial_authorization_before_a_login_task_exists_blocks_deletion(self):
        self.store.update_jimeng_account(self.acct_a.id, {"enabled": False})
        latch = asyncio.Lock()
        with patch.dict(self.pool._account_locks, {self.acct_a.id: latch}):
            async with latch:
                response = await asyncio.wait_for(self.client.delete(self.route), timeout=2)
        self.assertEqual(response.status_code, 409, response.text)
        self.assertTrue(self.marker.is_file())

    async def test_cancelled_delete_request_finishes_both_lane_removals_after_commit(self):
        self.scheduler.register_account(agent_service.novel_lane_account(self.acct_a.id))
        self.store.update_jimeng_account(self.acct_a.id, {"enabled": False})
        committed = threading.Event()
        release = threading.Event()
        remove = self.store.delete_jimeng_account

        def hold_after_commit(*args, **kwargs):
            result = remove(*args, **kwargs)
            committed.set()
            if not release.wait(5):
                raise TimeoutError("test did not release the deletion")
            return result

        with patch.object(self.store, "delete_jimeng_account", hold_after_commit):
            request = asyncio.create_task(self.client.delete(self.route))
            try:
                self.assertTrue(await asyncio.to_thread(committed.wait, 3))
                request.cancel()
            finally:
                release.set()
            with self.assertRaises(asyncio.CancelledError):
                await request
        self.assertEqual([x["id"] for x in self.store.list_jimeng_accounts()], [self.acct_b.id])
        self.assertEqual([x.id for x in self.scheduler.accounts], [self.acct_b.id])
        self.assertFalse(self.pool.is_available(self.acct_a.id))

    async def test_initial_login_handshake_cannot_take_new_or_refunded_orders(self):
        task, shot, run = await self.vip_task()
        self.mark_submitted(shot, run)
        self.assertTrue(agent_service.expire_generation_run(run))
        latch = asyncio.Lock()
        with (
            patch.dict(self.pool._account_locks, {self.acct_a.id: latch}),
            patch.object(self.pool, "runtime_accounts", return_value=[self.acct_a]),
            patch.object(agent_service, "resume_dreamina_video", AsyncMock()) as poll,
        ):
            async with latch:
                self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
                poll.assert_not_awaited()
                self.assertFalse(self.pool.is_available(self.acct_a.id))
                self.assertFalse(agent_service.can_account_run_generation_task(task, self.acct_a))
            self.assertTrue(self.pool.is_available(self.acct_a.id))

    async def test_uncertain_debit_still_needs_the_owner_when_evicted(self):
        _, shot, run = await self.vip_task()
        shot.accountId = self.acct_a.id
        await agent_service.hold_uncertain_submission(run, shot, "synthetic timeout")
        ledger = self.store.list_credit_transactions(run_id=run.id)
        main.agent_runs.clear()
        main.shots_db.clear()
        self.store.update_jimeng_account(self.acct_a.id, {"enabled": False})
        response = await self.client.delete(self.route)
        self.assertEqual(response.status_code, 409, response.text)
        self.assertTrue(self.marker.is_file())
        self.assertEqual(self.store.list_credit_transactions(run_id=run.id), ledger)

    async def test_existing_directory_cannot_be_reused_as_a_fresh_login(self):
        stale = self.data_dir / "jimeng-1234abcd"
        stale.mkdir()
        marker = stale / "previous-slot.txt"
        marker.write_text("old", encoding="utf-8")
        random_hex = secrets.token_hex
        with (
            patch("backend.jimeng_account_pool.secrets.token_hex", lambda n: "1234abcd" if n == 4 else random_hex(n)),
            patch.dict(self.pool._runtime_accounts),
        ):
            response = await self.client.post("/admin/jimeng/accounts", json={"displayName": "new slot"})
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(len(self.store.list_jimeng_accounts()), 2)
        self.assertEqual(marker.read_text(encoding="utf-8"), "old")
        self.assertFalse((stale / ".jimeng").exists())

    async def test_unrelated_saved_home_inside_the_pool_must_not_be_removed(self):
        other = self.data_dir / self.acct_b.id
        other.mkdir()
        self.store.update_jimeng_account(self.acct_a.id, {"enabled": False, "homeDir": str(other)})
        with patch("backend.jimeng_account_pool.shutil.rmtree") as removal:
            response = await self.client.delete(self.route)
        self.assertEqual(response.status_code, 409, response.text)
        removal.assert_not_called()
        self.assertTrue(self.marker.is_file())
        self.assertEqual(len(self.store.list_jimeng_accounts()), 2)

    async def test_deletion_preserves_another_slot_using_files_below_the_same_directory(self):
        self.store.update_jimeng_account(self.acct_a.id, {"enabled": False})
        self.store.update_jimeng_account(self.acct_b.id, {"tokenPoolFile": str(self.home / "shared-pool.json")})
        with patch("backend.jimeng_account_pool.shutil.rmtree") as removal:
            response = await self.client.delete(self.route)
        self.assertEqual(response.status_code, 409, response.text)
        removal.assert_not_called()
        self.assertEqual(len(self.store.list_jimeng_accounts()), 2)

    async def test_moving_a_slot_with_an_existing_paid_receipt_preserves_the_original_home(self):
        _, shot, run = await self.vip_task()
        self.mark_submitted(shot, run)
        before = self.store.get_jimeng_account(self.acct_a.id)
        replacement = self.data_dir / "other-home"
        configured = GenerationAccount(id=self.acct_a.id, env={"HOME": str(replacement)})
        pool = JimengAccountPoolService(
            store_factory=lambda: self.store, accounts_dir=self.data_dir, configured_accounts=[configured],
        )
        with patch.object(pool, "refresh_account", AsyncMock()) as refresh:
            with self.assertRaises(JimengAccountPoolError):
                await pool.initialize()
            refresh.assert_not_awaited()
        self.assertFalse(replacement.exists())
        self.assertEqual(self.store.get_jimeng_account(self.acct_a.id), before)
        self.assertEqual(self.store.get_shot(shot.id)["externalTaskId"], shot.externalTaskId)

    async def test_temporary_owner_read_error_does_not_stall_another_recovery(self):
        orders = []
        for owner in (self.acct_a, self.acct_b):
            _, shot, run = await self.vip_task()
            self.mark_submitted(shot, run, account_id=owner.id, submit_id="receipt-" + owner.id)
            self.assertTrue(agent_service.expire_generation_run(run))
            orders.append(run.id)
        read = self.store.get_jimeng_account

        def read_owner(owner, **kwargs):
            if owner == self.acct_a.id:
                raise sqlite3.OperationalError("temporary test failure")
            return read(owner, **kwargs)

        async def poll(**kwargs):
            return JimengCliResult("https://media.example/late.mp4", [], kwargs["submit_id"])

        with (
            patch.object(self.pool, "runtime_accounts", return_value=[self.acct_a, self.acct_b]),
            patch.object(agent_service, "resume_dreamina_video", AsyncMock(side_effect=poll)) as resumed,
        ):
            with patch.object(self.store, "get_jimeng_account", read_owner):
                self.assertEqual(await agent_service.reconcile_late_official_results(), 1)
                self.assertEqual(resumed.await_args.kwargs["submit_id"], "receipt-acct-b")
                self.assertEqual([self.store.get_agent_run(i)["status"] for i in orders], ["reconciling", "completed"])
            self.assertEqual(await agent_service.reconcile_late_official_results(), 1)
            self.assertEqual(resumed.await_args.kwargs["submit_id"], "receipt-acct-a")
        self.assertEqual(self.store.get_user(user_id=self.user.id)["creditBalance"], 1000)
