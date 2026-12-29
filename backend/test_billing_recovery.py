"""Inject SQLite faults during debit, receipt persistence and refunds."""
import asyncio
import os
import sqlite3
import threading
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import HTTPException

from backend import agent_service, app_config, main, run_retries, runtime_state, video_service
from backend.jimeng_cli import JimengCliGenerationFailed, JimengCliQueueInfo, JimengCliResult, JimengCliTaskPending, JimengCliTaskUpdate
from backend.test_account_pool_resilience import AccountPoolTestCase
from backend.test_video_container import MP4_BYTES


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

    async def test_lost_receipt_survives_account_outage_and_removed_inputs(self):
        self.scheduler.availability_predicate = lambda _: False
        key = "already-accepted"
        run_id = (await self.post(key)).json()["id"]
        with patch.object(video_service, "assert_provider_account_ready",
                          side_effect=HTTPException(503, "offline")) as ready:
            for cached in (True, False):
                with self.subTest(cached=cached):
                    if not cached:
                        main.agent_run_idempotency.clear()
                        main.agent_runs.pop(run_id, None)
                    replay = await self.post(key)
                    self.assertEqual(replay.status_code, 200, replay.text)
                    self.assertEqual(replay.json()["id"], run_id)
                    forgotten = await self.post(key, folderKey="folder:removed", imageIds=["removed"])
                    self.assertEqual(forgotten.status_code, 200, forgotten.text)
                    self.assertEqual(forgotten.json()["id"], run_id)
            self.assertEqual((await self.post("new-outage")).status_code, 503)
            self.assertEqual((await self.post("new-missing", imageIds=["removed"])).status_code, 400)
            self.assertEqual(ready.call_count, 1)
        self.assertEqual(self.balance(), 930)
        self.assertEqual(self.scheduler.snapshot()["pending"], 1)
        self.assertEqual(len(self.store.list_credit_transactions()), 1)

    async def test_concurrent_replays_share_preflight_but_a_new_order_is_rechecked(self):
        self.scheduler.availability_predicate = lambda _: False
        with patch.object(video_service, "calculate_generation_credit_cost",
                          wraps=video_service.calculate_generation_credit_cost) as price:
            responses = await asyncio.gather(*(self.post("burst-key") for _ in range(8)))
            self.assertEqual([r.status_code for r in responses], [200] * 8)
            self.assertEqual(len({r.json()["id"] for r in responses}), 1)
            self.assertEqual((await self.post("fresh-price", maxCreditCost=1)).status_code, 409)
            self.assertEqual(price.call_count, 2)
        self.assertEqual(self.balance(), 930)
        self.assertEqual(self.scheduler.snapshot()["pending"], 1)

    async def evict_cancelled_order(self, key):
        self.scheduler.availability_predicate = lambda _: False
        order = (await self.post(key)).json()
        run_id = order["id"]
        cancelled = await self.client.post(f"/agent/runs/{run_id}/cancel")
        self.assertEqual(cancelled.status_code, 200, cancelled.text)
        main.agent_runs.pop(run_id, None)
        main.agent_run_idempotency.pop((self.user.id, key), None)
        main.shots_db.pop(order["scenes"][0]["id"], None)
        return run_id

    async def test_delayed_receipt_lookup_cannot_restore_a_deleted_order(self):
        key = "delete-during-replay"
        run_id = await self.evict_cancelled_order(key)
        ledger = self.store.list_credit_transactions()
        find = self.store.find_agent_run_by_idempotency

        def delete_after_lookup(*args, **kwargs):
            row = find(*args, **kwargs)
            if row:
                video_service.delete_run(run_id, self.user)
            return row

        with patch.object(self.store, "find_agent_run_by_idempotency", delete_after_lookup):
            replay = await self.post(key)
        detail = await self.client.get(f"/agent/runs/{run_id}")
        self.assertEqual(detail.status_code, 404, detail.text)
        for result in (replay, await self.post(key)):
            self.assertEqual(result.status_code, 409, result.text)
            self.assertEqual(result.headers.get("X-Dreamina-Retired-Key"), "1")
        self.assertNotIn((self.user.id, key), main.agent_run_idempotency)
        self.assertNotIn(run_id, main.agent_runs)
        self.assertEqual(self.store.list_credit_transactions(), ledger)

    async def test_interrupted_replay_does_not_cache_a_run_without_its_shots(self):
        key = "interrupted-restore"
        run_id = await self.evict_cancelled_order(key)
        ledger = self.store.list_credit_transactions()
        with patch.object(self.store, "list_shots", side_effect=sqlite3.OperationalError("read interrupted")):
            failed = await self.post(key)
        self.assertGreaterEqual(failed.status_code, 500)
        self.assertNotIn(run_id, main.agent_runs)
        self.assertNotIn((self.user.id, key), main.agent_run_idempotency)
        recovered = await self.post(key)
        self.assertEqual(recovered.status_code, 200, recovered.text)
        self.assertEqual(recovered.json()["id"], run_id)
        self.assertIn(recovered.json()["scenes"][0]["id"], main.shots_db)
        self.assertEqual(self.store.list_credit_transactions(), ledger)

    async def test_replaying_old_orders_obeys_the_terminal_cache_budget(self):
        keys = [f"cancelled-{i}" for i in range(5)]
        ids = [await self.evict_cancelled_order(key) for key in keys]
        with patch.object(runtime_state, "MAX_CACHED_TERMINAL_RUNS", 2):
            for key, expected in zip(keys, ids):
                replay = await self.post(key)
                self.assertEqual(replay.status_code, 200, replay.text)
                self.assertEqual(replay.json()["id"], expected)
                self.assertEqual(replay.json()["status"], "cancelled")
            for cache in (main.agent_runs, main.shots_db, main.agent_run_idempotency):
                self.assertLessEqual(len(cache), 2)
            self.assertEqual(self.balance(), 1000)
            self.assertEqual(len(self.store.list_agent_runs()), 5)

    async def test_revocation_during_queue_cancellation_rolls_back_without_refunding(self):
        self.scheduler.availability_predicate = lambda _: False
        run_id = (await self.post("cancel-revoked")).json()["id"]
        original = agent_service.cancel_queued_generation_run

        def revoke(*args, **kwargs):
            self.store.update_user_metadata(self.user.id, increments=["tokenVersion"])
            return original(*args, **kwargs)

        with patch.object(agent_service, "cancel_queued_generation_run", revoke):
            result = await self.client.post(f"/agent/runs/{run_id}/cancel")
        self.assertEqual(result.status_code, 401, result.text)
        self.assertEqual(self.store.get_agent_run(run_id)["status"], "queued")
        self.assertEqual(self.balance(), 930)
        self.assertIn(run_id, self.scheduler.scheduled_run_ids())
        self.client.headers["Authorization"] = f"Bearer {main.create_auth_token(self.user.email, 1)}"
        self.assertEqual((await self.client.post(f"/agent/runs/{run_id}/cancel")).status_code, 200)
        self.assertEqual(self.balance(), 1000)

    async def test_late_replays_after_single_or_batch_deletion_never_recharge(self):
        self.scheduler.availability_predicate = lambda _: False
        self.client.headers["Origin"] = "http://localhost:5173"
        for batch, key in ((False, "lost-ack"), (True, "custom:key/%2F:+")):
            with self.subTest(batch=batch):
                run_id = (await self.post(key)).json()["id"]
                self.assertEqual((await self.client.post(f"/agent/runs/{run_id}/cancel")).status_code, 200)
                if batch:
                    removed = await self.client.post(
                        "/agent/history/delete", json={"groupKey": "folder:unfiled", "runIds": [run_id]},
                    )
                else:
                    removed = await self.client.delete(f"/agent/runs/{run_id}")
                self.assertIn(removed.status_code, (200, 204), removed.text)
                agent_service.restore_persistent_state()
                ledger = self.store.list_credit_transactions()
                responses = await asyncio.gather(*(self.post(key) for _ in range(4)))
                self.assertEqual([r.status_code for r in responses], [409] * 4)
                self.assertTrue(all(r.headers.get("X-Dreamina-Retired-Key") == "1" for r in responses))
                self.assertIn("x-dreamina-retired-key", responses[0].headers.get("Access-Control-Expose-Headers", "").lower())
                self.assertIn("已删除", responses[0].json()["detail"])
                # A lost response can arrive after the quote or balance changed.
                # The client needs the explicit retired-key signal, never an
                # ordinary price conflict asking for new spending authority.
                requote = await self.post(key, maxCreditCost=1)
                self.assertEqual(requote.status_code, 409)
                self.assertEqual(requote.headers.get("X-Dreamina-Retired-Key"), "1")
                # A second process can both accept and delete the original
                # after this process read a cache/SQLite miss.
                with patch.object(video_service, "existing_submission", AsyncMock(return_value=None)):
                    raced = await self.post(key)
                self.assertEqual(raced.status_code, 409)
                self.assertEqual(raced.headers.get("X-Dreamina-Retired-Key"), "1")
                self.assertEqual(self.balance(), 1000)
                self.assertEqual(self.scheduler.snapshot()["pending"], 0)
                self.assertEqual(self.store.list_credit_transactions(), ledger)
                self.assertFalse(self.store.list_agent_runs())

        self.assertEqual((await self.post("new-attempt")).status_code, 200)
        self.assertEqual(self.balance(), 930)
        changed_price = await self.post("another-attempt", maxCreditCost=1)
        self.assertEqual(changed_price.status_code, 409)
        self.assertNotIn("X-Dreamina-Retired-Key", changed_price.headers)

    async def test_same_source_keys_and_delimiter_collisions_are_isolated_per_user(self):
        self.scheduler.availability_predicate = lambda _: False
        other = self.user.model_copy(update={"id": self.user.id + ":extra", "email": "other@example.test"})
        main.save_users({other.email: other})
        run_id = (await self.post("extra:same")).json()["id"]
        # These two pairs previously shared the in-memory key "pool-user:extra:same".
        self.client.headers["Authorization"] = f"Bearer {main.create_auth_token(other.email)}"
        other_id = (await self.post("same")).json()["id"]
        self.assertNotEqual(other_id, run_id)
        self.assertEqual(self.store.get_agent_run(other_id)["userId"], other.id)
        self.assertEqual((await self.client.post(f"/agent/runs/{other_id}/cancel")).status_code, 200)
        self.assertIn((await self.client.delete(f"/agent/runs/{other_id}")).status_code, (200, 204))
        self.client.headers["Authorization"] = f"Bearer {main.create_auth_token(self.user.email)}"
        self.assertEqual((await self.post("extra:same")).json()["id"], run_id)
        self.assertEqual((await self.post("same")).status_code, 200)
        self.assertEqual(self.balance(), 860)
        self.client.headers["Authorization"] = f"Bearer {main.create_auth_token(other.email)}"
        self.assertEqual((await self.post("same")).status_code, 409)
        self.assertEqual(self.store.get_user(user_id=other.id)["creditBalance"], 1000)

    async def failed_workspace_order(self, *, refunded=True):
        self.scheduler.availability_predicate = lambda _: False
        _, shot, run = await self.vip_task()
        shot.status = run.status = run.stage = "failed"
        shot.error = run.error = "生成失败"
        agent_service.persist_runtime_state(run)
        if refunded:
            agent_service.maybe_refund_failed_run(run)
        return run

    async def cancel_after_read(self, owner, operation, request):
        loop = asyncio.get_running_loop()
        entered = asyncio.Event()
        resume = threading.Event()
        read = getattr(owner, operation)

        def slow_read(*args, **kwargs):
            result = read(*args, **kwargs)
            loop.call_soon_threadsafe(entered.set)
            if not resume.wait(5):
                raise AssertionError("stop request never resumed")
            return result

        with patch.object(owner, operation, side_effect=slow_read):
            pending = asyncio.create_task(request)
            try:
                await asyncio.wait_for(entered.wait(), 5)
                pending.cancel()
                await asyncio.sleep(0)
                pending.cancel()
            finally:
                resume.set()
            with self.assertRaises(asyncio.CancelledError):
                await pending

    async def test_disconnect_during_retry_lookup_cannot_lose_a_stop_or_authorize_an_enable(self):
        run = await self.failed_workspace_order()
        path = f"/agent/runs/{run.id}/auto-retry"
        await self.cancel_after_read(video_service, "get_run", self.client.patch(path, json={"enabled": True}))
        self.assertIsNone(self.store.get_agent_run_retry(run.id))
        self.assertEqual((await self.client.patch(path, json={"enabled": True})).status_code, 200)
        await self.cancel_after_read(video_service, "get_run", self.client.patch(path, json={"enabled": False}))
        await run_retries.dispatch_ready_retries()
        self.assertEqual((self.balance(), len(self.store.list_agent_runs())), (1000, 1))
        self.assertFalse(self.store.get_agent_run_retry(run.id)["enabled"])

    async def test_disconnect_while_reading_chat_context_cannot_lose_a_named_stop(self):
        run = await self.failed_workspace_order()
        path = f"/agent/runs/{run.id}/auto-retry"
        self.assertEqual((await self.client.patch(path, json={"enabled": True})).status_code, 200)
        body = {
            "trigger": "submit-message", "id": "conv-stop-after-read",
            "messages": [{"id": "m1", "role": "user", "parts": [
                {"type": "text", "text": f"请停止任务 {run.id} 的自动重试"},
            ]}],
        }
        await self.cancel_after_read(self.store, "get_studio_conversation_metadata",
                                     self.client.post("/studio-agent/chat", json=body))
        await run_retries.dispatch_ready_retries()
        self.assertEqual((self.balance(), len(self.store.list_agent_runs())), (1000, 1))
        self.assertFalse(self.store.get_agent_run_retry(run.id)["enabled"])

    async def test_workspace_registration_rejects_a_refund_marker_without_ledger(self):
        run = await self.failed_workspace_order(refunded=False)
        run.creditRefundedAt, run.creditRefund = run.updatedAt, run.creditCost
        agent_service.persist_runtime_state(run)
        agent_service.restore_persistent_state()
        path = f"/agent/runs/{run.id}"
        result = await self.client.patch(path + "/auto-retry", json={"enabled": True})
        self.assertEqual(result.status_code, 409, result.text)
        info = (await self.client.get(path, params={"follow_retry": True})).json()
        self.assertFalse((info.get("autoRetry") or {}).get("canStart"))
        self.assertIsNone(self.store.get_agent_run_retry(run.id))
        self.assertEqual(self.balance(), 930)

    async def test_workspace_retry_registration_rechecks_authority_at_the_write(self):
        run = await self.failed_workspace_order()
        original = run_retries.set_enabled

        def revoke(*args, **kwargs):
            self.store.update_user_metadata(self.user.id, increments=["tokenVersion"])
            return original(*args, **kwargs)

        with patch.object(run_retries, "set_enabled", revoke):
            response = await self.client.patch(f"/agent/runs/{run.id}/auto-retry", json={"enabled": True})
        self.assertEqual(response.status_code, 401, response.text)
        self.assertIsNone(self.store.get_agent_run_retry(run.id))
        await run_retries.dispatch_ready_retries()
        self.assertEqual(self.balance(), 1000)
        self.assertEqual(self.scheduler.snapshot()["pending"], 0)

    async def test_replayed_workspace_enable_cannot_charge_again_after_a_stop_and_restart(self):
        run = await self.failed_workspace_order()
        path = f"/agent/runs/{run.id}"
        toggle = path + "/auto-retry"
        detail = (await self.client.get(path + "?follow_retry=true")).json()["autoRetry"]
        self.assertEqual(detail["revision"], 0)
        old = {"enabled": True, "expectedRevision": detail["revision"]}
        started = await self.client.patch(toggle, json=old)
        self.assertEqual(started.status_code, 200, started.text)
        stopped = await self.client.patch(toggle, json={"enabled": False})
        self.assertEqual(stopped.status_code, 200, stopped.text)
        self.assertFalse(stopped.json()["autoRetry"]["enabled"])
        agent_service.restore_persistent_state()
        replay = await self.client.patch(toggle, json=old)
        legacy = await self.client.patch(toggle, json={"enabled": True})
        await run_retries.dispatch_ready_retries()
        self.assertEqual(
            (replay.status_code, legacy.status_code, self.balance(), len(self.store.list_agent_runs())),
            (409, 409, 1000, 1),
        )
        current = (await self.client.get(path + "?follow_retry=true")).json()["autoRetry"]
        self.assertGreater(current["revision"], detail["revision"])
        self.assertTrue(current["canStart"])
        fresh = {"enabled": True, "expectedRevision": current["revision"]}
        accepted = await asyncio.gather(*(self.client.patch(toggle, json=fresh) for _ in range(3)))
        self.assertEqual([response.status_code for response in accepted], [200, 200, 200])
        await asyncio.gather(*(run_retries.dispatch_ready_retries() for _ in range(2)))
        self.assertEqual((self.balance(), len(self.store.list_agent_runs())), (930, 2))
        # A stop follows the chain to the queued child. The original tab's
        # enable must never retarget to a newer attempt, even with a valid number.
        child = (await self.client.get(path + "?follow_retry=true")).json()
        self.assertNotEqual(child["id"], run.id)
        self.assertTrue(child["autoRetry"]["enabled"])
        with patch.object(runtime_state.event_bus, "publish", wraps=runtime_state.event_bus.publish) as published:
            stopped = await self.client.patch(toggle, json={"enabled": False})
        self.assertEqual(stopped.json()["id"], child["id"])
        self.assertFalse(stopped.json()["autoRetry"]["enabled"])
        update, = [call.args[1]["run"] for call in published.call_args_list if call.args[1]["type"] == "agent_run"]
        self.assertEqual(update["id"], child["id"])
        self.assertEqual(update.get("autoRetry"), stopped.json()["autoRetry"])
        self.assertNotIn("autoRetry", agent_service.agent_run_storage_payload(main.agent_runs[child["id"]]))
        stale = await self.client.patch(toggle, json=fresh)
        self.assertEqual(stale.status_code, 409, stale.text)
        self.assertIn("已有新的重试任务", stale.json()["detail"])
        self.assertFalse(self.store.get_agent_run_retry(run.id)["enabled"])
        self.assertEqual((self.balance(), len(self.store.list_agent_runs())), (930, 2))

    async def test_resuming_a_cheaper_workspace_attempt_cannot_charge_the_original_higher_price(self):
        failures = [
            JimengCliGenerationFailed(submit_id=receipt, reason="测试生成失败", result={})
            for receipt in ("initial", "discounted")
        ]
        with patch.object(agent_service, "generate_media", AsyncMock(side_effect=failures)) as generate:
            response = await self.post("workspace-price-change")
            self.assertEqual(response.status_code, 200, response.text)
            await self.scheduler.wait_idle(timeout=5)
            root = main.agent_runs[response.json()["id"]]
            self.assertEqual((root.creditCost, self.balance()), (70, 1000))
            original_path = f"/agent/runs/{root.id}"
            first = await self.client.patch(original_path + "/auto-retry", json={"enabled": True})
            self.assertEqual(first.status_code, 200, first.text)
            with patch.object(video_service, "calculate_generation_credit_cost", return_value=10):
                await run_retries.dispatch_ready_retries()
                await self.scheduler.wait_idle(timeout=5)
            self.assertEqual(generate.await_count, 2)
        child = main.agent_runs[self.store.get_agent_run_retry(root.id)["run_id"]]
        self.assertEqual((child.creditCost, child.creditRefund, self.balance()), (10, 10, 1000))
        self.scheduler.availability_predicate = lambda _: False
        # Another device stops. The Android confirmation uses the current attempt's cost.
        self.assertEqual((await self.client.patch(original_path + "/auto-retry", json={"enabled": False})).status_code, 200)
        latest = (await self.client.get(original_path + "?follow_retry=true")).json()
        self.assertEqual((latest["id"], latest["creditCost"], self.balance()), (child.id, 10, 1000))
        enable = {"enabled": True, "expectedRevision": latest["autoRetry"]["revision"]}
        resumed = await self.client.patch(f"/agent/runs/{child.id}/auto-retry", json=enable)
        self.assertEqual(resumed.status_code, 200, resumed.text)
        await asyncio.to_thread(agent_service.restore_persistent_state)
        with patch.object(video_service, "calculate_generation_credit_cost", return_value=40):
            await run_retries.dispatch_ready_retries()
        self.assertEqual((len(self.store.list_agent_runs()), self.balance()), (2, 1000))
        state = self.store.get_agent_run_retry(root.id)
        self.assertFalse(state["enabled"])
        self.assertIn("上涨", state["error"])
        self.assertEqual(state["max_credit_cost"], 10)

    async def test_zero_price_retries_cannot_turn_into_paid_submissions_after_a_restart(self):
        with patch.object(video_service, "calculate_generation_credit_cost", return_value=0):
            run = await self.failed_workspace_order()
        self.assertEqual((run.creditCost, self.balance()), (0, 1000))
        response = await self.client.patch(f"/agent/runs/{run.id}/auto-retry", json={"enabled": True})
        self.assertEqual(response.status_code, 200, response.text)
        await asyncio.to_thread(agent_service.restore_persistent_state)
        await run_retries.dispatch_ready_retries()
        self.assertEqual((len(self.store.list_agent_runs()), self.balance()), (1, 1000))
        self.assertFalse(self.store.get_agent_run_retry(run.id)["enabled"])

    async def test_legacy_missing_or_high_limits_cannot_override_the_most_recent_price(self):
        for cap in (None, 70):
            with self.subTest(stored=cap):
                with patch.object(video_service, "calculate_generation_credit_cost", return_value=10):
                    run = await self.failed_workspace_order()
                run_retries.set_enabled(run.id, self.user, True)
                with self.store.transaction() as connection:
                    connection.execute("UPDATE agent_run_auto_retries SET max_credit_cost=? WHERE run_id=?", (cap, run.id))
                with patch.object(video_service, "calculate_generation_credit_cost", return_value=40):
                    await run_retries.dispatch_ready_retries()
                self.assertEqual(self.balance(), 1000)
                self.assertFalse(self.store.get_agent_run_retry(run.id)["enabled"])
                self.assertEqual(self.scheduler.snapshot()["pending"], 0)

    async def test_workspace_admission_rechecks_the_persisted_price_and_wait_period_before_debit(self):
        for change in ("cap", "defer"):
            with self.subTest(change=change):
                run = await self.failed_workspace_order()
                run_retries.set_enabled(run.id, self.user, True)
                original = video_service.run_blocking
                entered = []

                async def change_before_commit(name, *args, **kwargs):
                    if name == "generation_commit":
                        entered.append(run.id)
                        if change == "cap":
                            with self.store.transaction() as connection:
                                connection.execute("UPDATE agent_run_auto_retries SET max_credit_cost=10 WHERE run_id=?", (run.id,))
                        else:
                            self.store.defer_agent_run_retry(run.id, 4_102_444_800)
                    return await original(name, *args, **kwargs)

                with patch.object(video_service, "run_blocking", change_before_commit):
                    await run_retries.dispatch_ready_retries()
                await run_retries.dispatch_ready_retries()
                self.assertEqual(entered, [run.id])
                self.assertEqual(self.balance(), 1000)
                self.assertEqual(self.scheduler.snapshot()["pending"], 0)
                self.assertEqual(bool(self.store.get_agent_run_retry(run.id)["enabled"]), change == "defer")

    async def test_previous_dispatch_cannot_debit_or_disable_a_reopened_switch(self):
        for outcome in ("charge", "error", "busy"):
            with self.subTest(outcome=outcome):
                run = await self.failed_workspace_order()
                initial = run_retries.set_enabled(run.id, self.user, True)
                before = self.balance()
                original = video_service.run_blocking
                reopened = []

                async def switch_after_preflight(name, *args, **kwargs):
                    if name == "generation_commit":
                        stopped = run_retries.set_enabled(run.id, self.user, False)
                        active = run_retries.set_enabled(
                            run.id, self.user, True, expected_revision=stopped.autoRetry.revision,
                        )
                        reopened.append(active.autoRetry.revision)
                        if outcome == "error":
                            raise HTTPException(409, "旧回复")
                        if outcome == "busy":
                            raise HTTPException(503, "等待", headers={"Retry-After": "3600"})
                    return await original(name, *args, **kwargs)

                with (
                    patch.object(video_service, "run_blocking", switch_after_preflight),
                    patch.object(run_retries.account_service, "notify_retries_stopped") as notice,
                ):
                    await run_retries.dispatch_ready_retries()
                self.assertEqual(reopened, [initial.autoRetry.revision + 2])
                state = self.store.get_agent_run_retry(run.id)
                self.assertEqual((state["enabled"], state["retry_after"], state["attempts"], self.balance()),
                                 (1, 0, 0, before))
                notice.assert_not_called()
                await run_retries.dispatch_ready_retries()
                self.assertEqual((self.store.get_agent_run_retry(run.id)["attempts"], self.balance()), (1, before - 70))

    async def test_unreadable_switch_rows_pause_individually_and_do_not_block_another_creators_retry(self):
        defective = []
        for payload in ('"not-an-object"', '{"idea":"private-input","progress":"not-a-number"}', '{}'):
            run = await self.failed_workspace_order()
            run_retries.set_enabled(run.id, self.user, True)
            with self.store.transaction() as connection:
                connection.execute("UPDATE agent_runs SET payload=? WHERE id=?", (payload, run.id))
            defective.append(run.id)
        other = self.user.model_copy(update={"id": "healthy", "email": "healthy@example.test"})
        main.save_users({self.user.email: self.user, other.email: other})
        with patch.object(self, "user", other):
            healthy = await self.failed_workspace_order()
            run_retries.set_enabled(healthy.id, other, True)
        with self.assertLogs("dreamina_backend", level="WARNING") as output:
            await run_retries.dispatch_ready_retries()
        await run_retries.dispatch_ready_retries()
        self.assertNotIn("private-input", str(output.output))
        self.assertEqual(self.balance(), 1000)
        for run_id in defective:
            state = self.store.get_agent_run_retry(run_id)
            self.assertFalse(state["enabled"])
            self.assertIn("记录", state["error"])
            self.assertIn(run_id, str(output.output))
        self.assertEqual(self.store.get_agent_run_retry(healthy.id)["attempts"], 1)
        self.assertEqual(self.store.get_user(user_id=other.id)["creditBalance"], 930)
        self.assertEqual(self.scheduler.snapshot()["pending"], 1)

    async def test_duplicate_workspace_enable_must_not_remove_a_busy_gateway_backoff(self):
        run = await self.failed_workspace_order()
        path = f"/agent/runs/{run.id}/auto-retry"
        first = await self.client.patch(path, json={"enabled": True})
        self.assertEqual(first.status_code, 200, first.text)
        self.store.defer_agent_run_retry(run.id, 4_102_444_800)
        replay = await self.client.patch(path, json={"enabled": True})
        self.assertEqual(replay.status_code, 200, replay.text)
        await run_retries.dispatch_ready_retries()
        self.assertEqual((self.balance(), len(self.store.list_agent_runs())), (1000, 1))
        self.assertEqual(self.store.get_agent_run_retry(run.id)["retry_after"], 4_102_444_800)

    async def test_workspace_retry_rechecks_refund_and_manual_settlement_when_charging(self):
        for problem in ("manual_refunded", "manual_reconciliation", "missing_refund", "changed_amount"):
            with self.subTest(problem=problem):
                run = await self.failed_workspace_order()
                enabled = await self.client.patch(f"/agent/runs/{run.id}/auto-retry", json={"enabled": True})
                self.assertEqual(enabled.status_code, 200, enabled.text)
                original = video_service.run_blocking
                entered = []

                async def flip_after_preflight(name, *args, **kwargs):
                    if name == "generation_commit":
                        entered.append(run.id)
                        if problem.startswith("manual_"):
                            self.store.upsert_agent_run({**self.store.get_agent_run(run.id), "stage": problem})
                        else:
                            with self.store.transaction() as connection:
                                change = "run_id = NULL" if problem == "missing_refund" else "amount = amount - 1"
                                connection.execute(
                                    f"UPDATE credit_transactions SET {change} WHERE type = 'refund' AND run_id = ?",
                                    (run.id,),
                                )
                    return await original(name, *args, **kwargs)

                before = self.balance()
                with patch.object(video_service, "run_blocking", flip_after_preflight):
                    await run_retries.dispatch_ready_retries()
                await run_retries.dispatch_ready_retries()
                self.assertEqual(entered, [run.id])
                self.assertEqual(self.balance(), before)
                self.assertEqual(self.scheduler.snapshot()["pending"], 0)
                self.assertFalse(self.store.get_agent_run_retry(run.id)["enabled"])

    async def test_refund_recovery_rejects_debit_owner_amount_and_missing_receipt(self):
        other = self.user.model_copy(update={"id": "other", "email": "other@example.test"})
        main.save_users({other.email: other})
        for mismatch in ("amount", "owner", "missing"):
            _, _, run = await self.vip_task()
            saved = self.store.get_agent_run(run.id)
            saved.update(status="failed", stage="failed")
            if mismatch == "amount":
                saved["creditCost"] = 90
            elif mismatch == "owner":
                with self.store.transaction() as connection:
                    connection.execute("UPDATE credit_transactions SET user_id = ? WHERE run_id = ?", (other.id, run.id))
            else:
                with self.store.transaction() as connection:
                    connection.execute("UPDATE credit_transactions SET run_id = NULL WHERE run_id = ?", (run.id,))
            self.store.upsert_agent_run(saved)
        charged_balance = self.balance()
        agent_service.restore_persistent_state()
        await agent_service.resume_persistent_tasks()
        await agent_service.reconcile_late_official_results()
        self.assertEqual(self.balance(), charged_balance)
        self.assertEqual(self.store.get_user(user_id=other.id)["creditBalance"], 1000)
        self.assertFalse(self.store.list_credit_transactions(transaction_type="refund"))
        self.assertTrue(all(not run.creditRefundedAt for run in main.agent_runs.values()))

    async def test_cancel_rejects_an_inflated_cost_until_repaired(self):
        self.scheduler.availability_predicate = lambda _: False
        run_id = (await self.post("incorrect-total")).json()["id"]
        saved = self.store.get_agent_run(run_id)
        self.store.upsert_agent_run({**saved, "creditCost": 90})
        rejected = await self.client.post(f"/agent/runs/{run_id}/cancel")
        self.assertEqual(rejected.status_code, 409, rejected.text)
        self.assertEqual(self.balance(), 930)
        self.assertEqual(self.scheduler.snapshot()["pending"], 1)
        self.store.upsert_agent_run(saved)
        accepted = await self.client.post(f"/agent/runs/{run_id}/cancel")
        self.assertEqual(accepted.status_code, 200, accepted.text)
        self.assertEqual(self.balance(), 1000)

    async def test_expiry_does_not_report_refund_before_the_ledger_matches(self):
        _, shot, run = await self.vip_task()
        run.creditCost = 90
        self.mark_submitted(shot, run)
        agent_service.expire_generation_run(run)
        self.assertEqual(self.balance(), 930)
        self.assertFalse(run.creditRefundedAt)
        self.assertNotIn("已自动退回", run.error)
        self.assertEqual(agent_service.late_reconciliation_candidates(), [])

    async def interrupted_submission_with_lease(self):
        _, shot, run = await self.vip_task()
        shot.externalSubmissionUncertain = True
        self.mark_submitted(shot, run, submit_id=None)
        self.assertIsNotNone(self.store.acquire_jimeng_account_lease(
            lease_id="interrupted", account_id=self.acct_a.id, run_id=run.id, scene_id=shot.id,
            max_concurrency=1, ttl_seconds=180, bypass_queue=True,
        ))
        return shot, run

    async def test_restart_releases_only_the_terminal_manual_hold_not_another_accepted_order(self):
        _, interrupted = await self.interrupted_submission_with_lease()
        _, active_shot, active_run = await self.vip_task()
        self.mark_submitted(active_shot, active_run)
        self.assertIsNotNone(self.store.acquire_jimeng_account_lease(
            lease_id="still-active", account_id=self.acct_a.id, run_id=active_run.id, scene_id=active_shot.id,
            max_concurrency=1, ttl_seconds=180, bypass_queue=True,
        ))
        self.scheduler.availability_predicate = lambda _: False
        agent_service.restore_persistent_state()
        self.assertEqual(agent_service.release_stale_generation_leases(), 0)
        await agent_service.resume_persistent_tasks()
        self.assertEqual([row["id"] for row in self.store.list_jimeng_account_leases()], ["still-active"])
        await agent_service.resume_persistent_tasks()
        self.assertEqual(self.store.get_agent_run(interrupted.id)["stage"], "manual_reconciliation")
        self.assertEqual(self.scheduler.scheduled_run_ids(), {active_run.id})
        self.assertEqual([row["id"] for row in self.store.list_jimeng_account_leases()], ["still-active"])
        self.assertEqual(len(self.store.list_credit_transactions()), 2)
        self.assertEqual(self.balance(), 860)

    async def test_release_failure_rolls_back_the_manual_hold_and_preserves_the_charge(self):
        shot, run = await self.interrupted_submission_with_lease()
        release = self.store.release_jimeng_account_leases_for_run

        def fail_release(run_id, *, connection):
            self.assertEqual(release(run_id, connection=connection), 1)
            raise sqlite3.OperationalError("simulated rollback")

        with patch.object(self.store, "release_jimeng_account_leases_for_run", side_effect=fail_release):
            with self.assertRaises(sqlite3.OperationalError):
                await agent_service.hold_uncertain_submission(run, shot, "pending")
        self.assertEqual(self.store.get_agent_run(run.id)["status"], "generating")
        self.assertTrue(self.store.has_jimeng_scene_lease(run.id, shot.id))
        agent_service.restore_persistent_state()
        await agent_service.resume_persistent_tasks()
        self.assertEqual(self.store.get_agent_run(run.id)["stage"], "manual_reconciliation")
        self.assertFalse(self.store.has_jimeng_scene_lease(run.id, shot.id))
        self.assertEqual(self.balance(), 930)
        self.assertEqual(len(self.store.list_credit_transactions(run_id=run.id)), 1)

    async def test_recovery_keeps_charged_orders_above_reduced_capacity(self):
        orders = [await self.vip_task() for _ in range(3)]
        self.mark_submitted(orders[0][1], orders[0][2])
        self.scheduler.availability_predicate = lambda _: False
        self.scheduler.max_pending = 1
        agent_service.restore_persistent_state()
        await agent_service.resume_persistent_tasks()
        self.assertEqual(self.scheduler.snapshot()["pending"], 3)
        self.assertEqual(self.scheduler.snapshot()["availableCapacity"], 0)
        self.assertEqual(self.store.get_agent_run(orders[0][2].id)["status"], "generating")
        refused = await self.post("new-intent")
        self.assertEqual(refused.status_code, 503, refused.text)
        self.assertEqual(self.balance(), 790)
        self.assertEqual(len(self.store.list_credit_transactions()), 3)
        for task, _, _ in orders:
            self.assertEqual(self.scheduler.queue_details(task.run_id)["runQueued"], 1)

    async def test_repeated_resume_does_not_duplicate_scheduled_tasks(self):
        self.scheduler.availability_predicate = lambda _: False
        task, _, _ = await self.vip_task()
        agent_service.restore_persistent_state()
        for _ in range(2):
            await agent_service.resume_persistent_tasks()
        self.assertEqual(self.scheduler.snapshot()["pending"], 1)
        self.assertEqual(self.scheduler.queue_details(task.run_id)["runQueued"], 1)

    async def test_simultaneous_replays_survive_repricing_then_cancel_once(self):
        self.scheduler.availability_predicate = lambda _: False
        replies = await asyncio.gather(*(self.post("one-intent", maxCreditCost=70) for _ in range(8)))
        self.assertEqual([r.status_code for r in replies], [200] * 8)
        self.assertEqual(len({r.json()["id"] for r in replies}), 1)
        run_id = replies[0].json()["id"]
        self.assertEqual(self.scheduler.snapshot()["pending"], 1)
        self.assertEqual(self.balance(), 930)
        with patch.object(video_service, "calculate_generation_credit_cost", return_value=90):
            replay = await self.post("one-intent", maxCreditCost=70)
            self.assertEqual((replay.status_code, replay.json()["id"]), (200, run_id))
            changed = await self.post("different", maxCreditCost=70)
            self.assertEqual((changed.status_code, changed.headers["X-Required-Credits"]), (409, "90"))
        cancels = await asyncio.gather(*(self.client.post(f"/agent/runs/{run_id}/cancel") for _ in range(8)))
        self.assertEqual([r.status_code for r in cancels], [200] * 8)
        self.assertEqual({r.json()["status"] for r in cancels}, {"cancelled"})
        self.assertEqual(self.balance(), 1000)
        self.assertEqual(self.scheduler.snapshot()["pending"], 0)
        self.assertCountEqual([t["type"] for t in self.store.list_credit_transactions()], ["debit", "refund"])

    async def test_concurrent_distinct_requests_cannot_overdraw_the_account(self):
        self.scheduler.availability_predicate = lambda _: False
        main.save_users({self.user.email: self.user.model_copy(update={"creditBalance": 140})})
        replies = await asyncio.gather(*(self.post(f"intent-{n}") for n in range(8)))
        self.assertCountEqual([r.status_code for r in replies], [200] * 2 + [402] * 6)
        self.assertEqual(self.balance(), 0)
        self.assertEqual(self.scheduler.snapshot()["pending"], 2)
        self.assertCountEqual([t["balanceAfter"] for t in self.store.list_credit_transactions()], [70, 0])

    async def test_cancellation_keeps_the_private_provider_binding(self):
        self.scheduler.availability_predicate = lambda _: False
        run_id = (await self.post("stopped")).json()["id"]
        shot = main.shots_db[main.agent_runs[run_id].scenes[0].id]
        shot.providerCredentialId = "opaque-storage-only"
        agent_service.persist_runtime_state(main.agent_runs[run_id])
        response = await self.client.post(f"/agent/runs/{run_id}/cancel")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn("opaque-storage-only", response.text)
        self.assertEqual(self.store.get_shot(shot.id).get("providerCredentialId"), "opaque-storage-only")

    async def test_failed_cancel_rolls_back_queue_and_money_then_can_retry(self):
        self.scheduler.availability_predicate = lambda _: False
        accepted = await self.post("cancel-fault")
        run_id = accepted.json()["id"]
        path = f"/agent/runs/{run_id}/cancel"
        for method in ("append_credit_transaction", "upsert_shot", "upsert_agent_run"):
            with self.subTest(method=method):
                with patch.object(self.store, method, side_effect=sqlite3.OperationalError("locked")):
                    failed = await self.client.post(path)
                self.assertGreaterEqual(failed.status_code, 500)
                self.assertEqual(self.balance(), 930)
                self.assertEqual(self.store.get_agent_run(run_id)["status"], "queued")
                self.assertEqual(self.scheduler.snapshot()["pending"], 1)
                self.assertEqual(main.agent_runs[run_id].status, "queued")
                self.assertEqual(len(self.store.list_credit_transactions(run_id=run_id)), 1)
                self.assertEqual(self.store.list_shots(run_id=run_id)[0]["status"], "waiting")
        retry = await self.client.post(path)
        self.assertEqual(retry.status_code, 200, retry.text)
        self.assertEqual(self.balance(), 1000)
        self.assertEqual(self.store.get_agent_run(run_id)["status"], "cancelled")
        self.assertEqual(self.scheduler.snapshot()["pending"], 0)
        self.assertEqual(len(self.store.list_credit_transactions(run_id=run_id)), 2)

    async def test_cancel_during_dispatch_check_is_never_executed(self):
        task, _, run = await self.vip_task()
        launches = []

        async def execute(item, account):
            launches.append(item.run_id)

        def check(item, account):
            self.scheduler.cancel_run(run.id)
            return True

        self.scheduler.executor = execute
        self.scheduler.task_availability_predicate = check
        await self.scheduler.submit_many([task])
        await self.scheduler.wait_idle(timeout=2)
        await asyncio.sleep(0)
        self.assertEqual(launches, [])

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

    async def deliver(self, key, result, *, interrupt=None, receipt="accepted-once"):
        async def submit(**kwargs):
            await kwargs["before_submit"]()
            await kwargs["on_submit"](receipt)
            if interrupt:
                await interrupt(**kwargs)
            return result

        with patch.object(agent_service, "generate_media", AsyncMock(side_effect=submit)) as create:
            response = await self.post(key)
            self.assertEqual(response.status_code, 200, response.text)
            await self.scheduler.wait_idle(timeout=5)
        self.assertEqual(create.await_count, 1)
        return response.json()["id"]

    def assert_delivery(self, rid, delivery):
        saved = self.store.get_agent_run(rid)
        shot, = self.store.list_shots(run_id=rid)
        self.assertEqual((saved["status"], shot["status"]), ("completed", "completed"))
        self.assertEqual(saved["finalVideoUrl"], delivery.video_url)
        self.assertEqual(shot["videoUrl"], delivery.video_url)
        self.assertEqual(shot["externalTaskId"], delivery.submit_id)
        self.assertEqual(self.balance(), 1000 - saved["creditCost"])
        self.assertEqual([tx["type"] for tx in self.store.list_credit_transactions(run_id=rid)], ["debit"])

    async def test_delivery_survives_a_rolled_back_shot_write_without_reposting_or_refunding(self):
        original = self.store.upsert_shot
        interrupted = []

        def fail_once(shot, **kwargs):
            if shot.get("status") == "completed" and not interrupted:
                interrupted.append(shot["externalTaskId"])
                raise sqlite3.OperationalError("rollback before media commit")
            return original(shot, **kwargs)

        delivery = JimengCliResult("https://media.example/complete.mp4", [], "accepted-once")
        with (patch.object(self.store, "upsert_shot", fail_once),
              patch.object(agent_service, "resume_dreamina_video", AsyncMock()) as poll):
            rid = await self.deliver("write-complete-once", delivery)
        self.assertEqual(interrupted, ["accepted-once"])
        poll.assert_not_awaited()
        self.assert_delivery(rid, delivery)

    async def test_persistent_media_write_outage_resumes_only_the_write_after_database_recovery(self):
        original = self.store.upsert_shot
        attempts = []

        def offline(shot, **kwargs):
            if shot.get("status") == "completed":
                attempts.append(shot["externalTaskId"])
                raise sqlite3.OperationalError("storage temporarily offline")
            return original(shot, **kwargs)

        delivery = JimengCliResult("https://media.example/after-outage.mp4", [], "accepted-once")
        with patch.object(agent_service, "resume_dreamina_video", AsyncMock()) as poll:
            with patch.object(self.store, "upsert_shot", offline):
                rid = await self.deliver("write-offline", delivery)
                self.assertEqual(self.store.get_agent_run(rid)["status"], "generating")
                self.assertEqual(main.agent_runs[rid].stage, "result_ready")
                self.assertEqual(len(self.store.list_credit_transactions(run_id=rid)), 1)
                self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
                self.assertEqual(main.agent_runs[rid].status, "generating")
                self.assertLessEqual(len(attempts), 6)
            self.assertEqual(await agent_service.reconcile_late_official_results(), 1)
            self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
        poll.assert_not_awaited()
        self.assert_delivery(rid, delivery)

    async def test_failed_terminal_commit_is_finalized_after_restart_without_reissuing_work(self):
        original = self.store.upsert_agent_run

        def fail_terminal(run, **kwargs):
            if run["status"] == "completed":
                raise sqlite3.OperationalError("terminal write failed")
            return original(run, **kwargs)

        delivery = JimengCliResult("https://media.example/restart.mp4", [], "accepted-once")
        with patch.object(self.store, "upsert_agent_run", fail_terminal):
            rid = await self.deliver("write-final-state", delivery)
            self.assertEqual(main.agent_runs[rid].status, "generating")
            self.assertEqual(self.store.get_agent_run(rid)["stage"], "result_ready")
        with patch.object(self.scheduler, "submit_many", AsyncMock()) as submit:
            agent_service.restore_persistent_state()
            await agent_service.resume_persistent_tasks()
        submit.assert_not_awaited()
        self.assert_delivery(rid, delivery)

    def interrupt_completion(self):
        original = self.store.upsert_agent_run

        def fail_terminal(run, **kwargs):
            if run["status"] == "completed":
                raise sqlite3.OperationalError("final commit interrupted")
            return original(run, **kwargs)

        return patch.object(self.store, "upsert_agent_run", fail_terminal)

    async def unavailable_checkpoint(self, *, key="lost-checkpoint", direct=False, receipt="accepted-once"):
        result = JimengCliResult("", [], None if direct else receipt)

        async def write_file(**kwargs):
            folder = kwargs["output_dir"]
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / "clip.mp4"
            path.write_bytes(b"received")
            result.video_url, result.files = str(path), [str(path)]

        async def synchronous(**kwargs):
            await kwargs["before_submit"]()
            await write_file(**kwargs)
            return result

        with self.interrupt_completion():
            if direct:
                with patch.object(agent_service, "generate_media", AsyncMock(side_effect=synchronous)):
                    rid = (await self.post(key)).json()["id"]
                    await self.scheduler.wait_idle(timeout=5)
            else:
                rid = await self.deliver(key, result, interrupt=write_file, receipt=receipt)
        self.assertEqual(self.store.get_agent_run(rid)["stage"], "result_ready")
        path = agent_service.output_url_to_local_path(self.store.list_shots(run_id=rid)[0]["videoUrl"])
        path.rename(path.with_suffix(".unavailable"))
        return rid

    async def require_original_file(self, rid, entries):
        shot, = self.store.list_shots(run_id=rid)
        path = app_config.OUTPUTS_DIR / rid / shot["id"] / shot["videoUrl"].rsplit("/", 1)[-1]
        with (
            patch.object(self.scheduler, "submit_many", AsyncMock()) as submit,
            patch.object(agent_service, "resume_dreamina_video", AsyncMock()) as poll,
            patch.object(agent_service.jimeng_account_pool, "runtime_accounts", return_value=[self.acct_a, self.acct_b]),
        ):
            agent_service.restore_persistent_state()
            agent_service.recover_late_downloaded_runs()
            await agent_service.resume_persistent_tasks()
            self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
            blocked = self.store.get_agent_run(rid)
            self.assertEqual(blocked["stage"], "result_ready")
            self.assertIn("本地文件缺失", blocked["error"])
            self.assertFalse(blocked.get("finalVideoUrl"))
            path.with_suffix(".unavailable").rename(path)
            self.assertEqual(await agent_service.reconcile_late_official_results(), 1)
            submit.assert_not_awaited()
            poll.assert_not_awaited()
        self.assertEqual(self.store.get_agent_run(rid)["finalVideoUrl"], shot["videoUrl"])
        self.assertCountEqual([tx["type"] for tx in self.store.list_credit_transactions(run_id=rid)], entries)

    async def test_synchronous_download_without_task_id_waits_for_the_original_file(self):
        rid = await self.unavailable_checkpoint(direct=True)
        self.assertIsNone(self.store.list_shots(run_id=rid)[0].get("externalTaskId"))
        await self.require_original_file(rid, ["debit"])

    async def test_same_size_restored_file_is_verified_against_the_saved_download(self):
        rid = await self.unavailable_checkpoint(direct=True)
        shot, = self.store.list_shots(run_id=rid)
        path = app_config.OUTPUTS_DIR / rid / shot["id"] / "clip.mp4"
        original = path.with_suffix(".unavailable")
        stamp = original.stat()
        original.rename(path)
        path.write_bytes(b"replaced")
        os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        self.assertEqual(path.stat().st_size, stamp.st_size)
        agent_service.restore_persistent_state()
        with patch.object(agent_service, "resume_dreamina_video", AsyncMock()) as poll:
            await agent_service.resume_persistent_tasks()
            self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
            self.assertEqual(self.store.get_agent_run(rid)["stage"], "result_ready")
            stored = self.store.get_shot(shot["id"])
            self.assertEqual(len(stored["receivedMediaDigests"]), 1)
            self.assertNotIn("receivedMediaDigests", main.shots_db[shot["id"]].model_dump())
            self.assertNotIn(stored["receivedMediaDigests"][0], (await self.client.get(f"/agent/runs/{rid}")).text)
            path.write_bytes(b"received")
            self.assertEqual(await agent_service.reconcile_late_official_results(), 1)
            poll.assert_not_awaited()
        self.assertEqual(self.store.get_agent_run(rid)["status"], "completed")
        self.assertEqual(len(self.store.list_credit_transactions(run_id=rid)), 1)

    async def test_local_media_lost_between_checkpoint_and_delivery_needs_no_restart_to_block(self):
        delivery = JimengCliResult("", [], "accepted-once")
        upsert = self.store.upsert_agent_run

        async def receive(**kwargs):
            clip = kwargs["output_dir"] / "result.mp4"
            clip.parent.mkdir(parents=True, exist_ok=True)
            clip.write_bytes(b"received")
            delivery.video_url, delivery.files = str(clip), [str(clip)]

        def interrupt_mount(record, **kwargs):
            saved = upsert(record, **kwargs)
            if record["stage"] == "result_ready":
                clip = agent_service.output_url_to_local_path(record["scenes"][0]["videoUrl"])
                if clip and clip.is_file():
                    clip.rename(clip.with_suffix(".unavailable"))
            return saved

        with patch.object(self.store, "upsert_agent_run", interrupt_mount):
            rid = await self.deliver("missing-immediately", delivery, interrupt=receive)
        self.assertEqual(self.store.get_agent_run(rid)["stage"], "result_ready")
        self.assertIn("本地文件缺失", self.store.get_agent_run(rid)["error"])
        self.assertEqual(len(self.store.list_credit_transactions(run_id=rid)), 1)

    async def test_late_refunded_download_cannot_complete_while_storage_is_unavailable(self):
        _, shot, run = await self.vip_task()
        self.mark_submitted(shot, run, submit_id="late-receipt")
        agent_service.expire_generation_run(run)
        path = app_config.OUTPUTS_DIR / run.id / shot.id / "late.mp4"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"recovered")
        receipt = JimengCliResult(str(path), [str(path)], "late-receipt")
        with (
            self.interrupt_completion(),
            patch.object(agent_service.jimeng_account_pool, "runtime_accounts", return_value=[self.acct_a]),
            patch.object(agent_service, "resume_dreamina_video", AsyncMock(return_value=receipt)),
        ):
            self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
        path.rename(path.with_suffix(".unavailable"))
        await self.require_original_file(run.id, ["debit", "refund"])
        self.assertEqual(self.balance(), 1000)

    async def test_remote_download_cannot_hide_a_conflicting_scene_receipt(self):
        with self.interrupt_completion():
            rid = await self.deliver("remote-conflict", JimengCliResult("https://media.example/a.mp4", [], "accepted-once"))
        saved = self.store.get_agent_run(rid)
        saved["scenes"][0]["officialQueue"]["submitId"] = "another-order"
        self.store.upsert_agent_run(saved)
        with patch.object(agent_service, "resume_dreamina_video", AsyncMock()) as poll:
            agent_service.restore_persistent_state()
            await agent_service.resume_persistent_tasks()
            self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
            poll.assert_not_awaited()
        blocked = self.store.get_agent_run(rid)
        self.assertEqual(blocked["stage"], "result_ready")
        self.assertIn("回执不一致", blocked["error"])
        self.assertEqual(blocked["scenes"][0]["officialQueue"]["submitId"], "another-order")
        self.assertEqual(self.store.list_shots(run_id=rid)[0]["externalTaskId"], "accepted-once")

    async def test_first_fingerprint_read_failure_cannot_publish_a_replacement_after_restart(self):
        from backend import upload_service

        original = MP4_BYTES + b"\x00\x00\x00\x0bfreeAAA"
        changed = MP4_BYTES + b"\x00\x00\x00\x0bfreeBBB"
        result = JimengCliResult("", [], "accepted-once")
        touched = []
        fingerprint = upload_service.fingerprint_video

        async def receive(**kwargs):
            path = kwargs["output_dir"] / "clip.mp4"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(original)
            result.files = [str(path)]
            result.video_url = str(path)

        def fail_once(path, *args, **kwargs):
            if not touched:
                touched.append(path)
                path.write_bytes(changed)
                raise OSError("mount changed before the first digest was available")
            return fingerprint(path, *args, **kwargs)

        with patch.object(upload_service, "fingerprint_video", fail_once):
            rid = await self.deliver("untrusted-fresh", result, interrupt=receive)
        self.assertEqual(len(touched), 1)
        self.assertEqual(touched[0].read_bytes(), changed)
        public = (await self.client.get(f"/agent/runs/{rid}")).json()
        self.assertEqual(public["stage"], "result_ready")
        self.assertFalse(public.get("finalVideoUrl"))
        self.assertNotIn("clip.mp4", str(public))
        shot, = self.store.list_shots(run_id=rid)
        self.assertEqual(shot["externalTaskId"], "accepted-once")

        downloads = []

        async def restore(**kwargs):
            self.assertEqual(kwargs["submit_id"], "accepted-once")
            if not downloads:
                folder = kwargs["output_dir"]
                self.assertNotEqual(folder, touched[0].parent)
                folder.mkdir(parents=True, exist_ok=True)
                downloads.append(folder / "partial.part")
                downloads[-1].write_bytes(b"incomplete")
                return result  # Successful query only echoes the preexisting file.
            path = kwargs["output_dir"] / "clip.mp4"
            self.assertNotEqual(path, touched[0])
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(original)
            downloads.append(path)
            return JimengCliResult(str(path), [str(path)], "accepted-once")

        with (
            patch.object(agent_service, "generate_media", AsyncMock()) as submit,
            patch.object(agent_service.jimeng_account_pool, "runtime_accounts", return_value=[self.acct_b, self.acct_a]),
            patch.object(agent_service, "resume_dreamina_video", AsyncMock(side_effect=restore)) as poll,
        ):
            agent_service.restore_persistent_state()
            await agent_service.resume_persistent_tasks()
            self.assertEqual(self.store.get_agent_run(rid)["stage"], "result_ready")
            self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
            self.assertEqual(await agent_service.reconcile_late_official_results(), 1)
            self.assertEqual(poll.await_count, 2)
            submit.assert_not_awaited()
        self.assertFalse(downloads[0].parent.exists(), "discard the rejected recovery directory")
        self.assertEqual(touched[0].read_bytes(), changed)
        self.assertEqual(downloads[1].read_bytes(), original)
        verified = (await self.client.get(f"/agent/runs/{rid}")).json()
        download = await self.client.get(verified["finalVideoUrl"].removeprefix("/api"))
        self.assertEqual((download.status_code, download.content), (200, original))
        stored = self.store.get_shot(shot["id"])
        self.assertEqual(len(stored["receivedMediaDigests"]), 1)
        self.assertEqual(agent_service.output_url_to_local_path(stored["videoUrl"]), downloads[1])
        self.assert_delivery(rid, JimengCliResult(stored["videoUrl"], [], "accepted-once"))

    async def test_unverified_synchronous_result_stays_private_without_a_receipt(self):
        with patch.object(agent_service, "_local_media_digests", return_value=None):
            rid = await self.unavailable_checkpoint(direct=True)
        shot, = self.store.list_shots(run_id=rid)
        self.assertTrue(shot["receivedMediaUnverified"])
        path = app_config.OUTPUTS_DIR / rid / shot["id"] / "clip.mp4"
        path.write_bytes(MP4_BYTES)
        with (
            patch.object(agent_service, "generate_media", AsyncMock()) as submit,
            patch.object(agent_service, "resume_dreamina_video", AsyncMock()) as poll,
        ):
            agent_service.restore_persistent_state()
            await agent_service.resume_persistent_tasks()
            self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
            self.assertEqual(self.store.get_agent_run(rid)["stage"], "result_ready")
            detail = (await self.client.get(f"/agent/runs/{rid}")).json()
            self.assertFalse(detail.get("finalVideoUrl"))
            self.assertNotIn("receivedMediaUnverified", str(detail))
            self.assertEqual([t["type"] for t in self.store.list_credit_transactions(run_id=rid)], ["debit"])
            poll.assert_not_awaited()
            submit.assert_not_awaited()

    async def test_successful_requery_cannot_relabel_cached_bytes_from_another_order(self):
        result = JimengCliResult("", [], "accepted-once")
        original, changed = [MP4_BYTES + b"\x00\x00\x00\x0bfree" + marker for marker in (b"one", b"two")]
        paths = []

        async def receive(**kwargs):
            path = kwargs["output_dir"] / "clip.mp4"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(original)
            paths.append(path)
            result.files = [str(path)]
            result.video_url = str(path)

        with self.interrupt_completion():
            rid = await self.deliver("changed-with-receipt", result, interrupt=receive)
        shot, = self.store.list_shots(run_id=rid)
        accepted = shot["receivedMediaDigests"]
        paths[0].write_bytes(changed)
        with (
            patch.object(agent_service, "generate_media", AsyncMock()) as submit,
            patch.object(agent_service.jimeng_account_pool, "runtime_accounts", return_value=[self.acct_a, self.acct_b]),
            patch.object(agent_service, "resume_dreamina_video", AsyncMock(return_value=result)) as poll,
        ):
            agent_service.restore_persistent_state()
            await agent_service.resume_persistent_tasks()
            self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
            self.assertEqual(self.store.get_agent_run(rid)["stage"], "result_ready")
            self.assertEqual(self.store.get_shot(shot["id"])["receivedMediaDigests"], accepted)
            paths[0].write_bytes(original)
            self.assertEqual(await agent_service.reconcile_late_official_results(), 1)
            poll.assert_awaited_once()
            submit.assert_not_awaited()
        self.assert_delivery(rid, JimengCliResult(shot["videoUrl"], [], "accepted-once"))

    async def test_legacy_checkpoint_without_media_digest_never_delivers_a_truncated_mp4(self):
        rid = await self.unavailable_checkpoint()
        shot, = self.store.list_shots(run_id=rid)
        del shot["receivedMediaDigests"]
        self.store.upsert_shot(shot)
        path = app_config.OUTPUTS_DIR / rid / shot["id"] / "clip.mp4"
        path.write_bytes(MP4_BYTES[:-1])
        with (
            patch.object(agent_service, "generate_media", AsyncMock()) as submit,
            patch.object(agent_service, "resume_dreamina_video", AsyncMock()) as poll,
        ):
            agent_service.restore_persistent_state()
            await agent_service.resume_persistent_tasks()
            state = (await self.client.get(f"/agent/runs/{rid}")).json()
            self.assertEqual(state["stage"], "result_ready")
            self.assertFalse(state.get("finalVideoUrl"))
            self.assertEqual(self.store.get_shot(shot["id"])["externalTaskId"], "accepted-once")
            path.write_bytes(MP4_BYTES)
            self.assertEqual(await agent_service.reconcile_late_official_results(), 1)
            submit.assert_not_awaited()
            poll.assert_not_awaited()
        self.assert_delivery(rid, JimengCliResult(shot["videoUrl"], [], "accepted-once"))

    async def test_intact_cli_checkpoint_completes_without_any_provider_call(self):
        rid = await self.unavailable_checkpoint()
        shot = self.store.list_shots(run_id=rid)[0]
        path = app_config.OUTPUTS_DIR / rid / shot["id"] / "clip.mp4"
        path.with_suffix(".unavailable").rename(path)
        with (
            patch.object(agent_service, "generate_media", AsyncMock()) as submit,
            patch.object(agent_service, "resume_dreamina_video", AsyncMock()) as poll,
        ):
            agent_service.restore_persistent_state()
            await agent_service.resume_persistent_tasks()
            self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
            submit.assert_not_awaited()
            poll.assert_not_awaited()
        self.assert_delivery(rid, JimengCliResult(shot["videoUrl"], [], "accepted-once"))

    async def test_uncommitted_media_stays_private_in_detail_history_replay_and_events(self):
        with patch.object(agent_service.event_bus, "publish") as publish:
            rid = await self.unavailable_checkpoint()
        private = self.store.list_shots(run_id=rid)[0]["videoUrl"]
        checkpoint_events = [
            call.args[1]["run"] for call in publish.call_args_list
            if len(call.args) == 2 and call.args[1].get("type") == "agent_run"
            and call.args[1]["run"].get("stage") == "result_ready"
        ]
        self.assertTrue(checkpoint_events)
        for event in checkpoint_events:
            with self.subTest(read="events"):
                self.assertNotIn(private, str(event))
        for url in (f"/agent/runs/{rid}", "/agent/runs", "/agent/history"):
            response = await self.client.get(url)
            with self.subTest(read=url):
                self.assertEqual(response.status_code, 200)
                self.assertIn(rid, response.text)
                self.assertNotIn(private, response.text)
                self.assertNotIn("signature=", response.text)
        replay = await self.post("lost-checkpoint")
        self.assertEqual(replay.json()["id"], rid)
        self.assertNotIn(private, replay.text)
        self.assertEqual(self.store.list_shots(run_id=rid)[0]["videoUrl"], private)
        path = app_config.OUTPUTS_DIR / rid / self.store.list_shots(run_id=rid)[0]["id"] / "clip.mp4"
        path.with_suffix(".unavailable").rename(path)
        self.assertEqual(await agent_service.reconcile_late_official_results(), 1)
        visible = (await self.client.get(f"/agent/runs/{rid}")).json()
        self.assertEqual(visible["status"], "completed")
        self.assertTrue(visible["finalVideoUrl"].startswith(private + "?"))
        self.assertIn("signature=", visible["scenes"][0]["videoUrl"])
        self.assertEqual(len(self.store.list_credit_transactions(run_id=rid)), 1)

    async def test_missing_checkpoint_queries_only_the_accepted_task_on_the_original_account(self):
        rid = await self.unavailable_checkpoint()
        owner = self.store.list_shots(run_id=rid)[0]["accountId"]
        original, other = (self.acct_a, self.acct_b) if owner == self.acct_a.id else (self.acct_b, self.acct_a)
        delivery = JimengCliResult("https://media.example/restored.mp4", [], "accepted-once")
        replies = [
            JimengCliGenerationFailed(submit_id="accepted-once", reason="post-tns check did not pass", result={}),
            JimengCliResult("https://media.example/wrong.mp4", [], "other"),
            delivery,
        ]
        with (
            patch.object(agent_service, "generate_media", AsyncMock()) as submit,
            patch.object(agent_service.jimeng_account_pool, "runtime_accounts", return_value=[other]) as accounts,
            patch.object(agent_service, "resume_dreamina_video", AsyncMock(side_effect=replies)) as poll,
        ):
            agent_service.restore_persistent_state()
            agent_service.recover_late_downloaded_runs()
            await agent_service.resume_persistent_tasks()
            self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
            self.assertEqual(self.store.get_agent_run(rid)["stage"], "result_ready")
            poll.assert_not_awaited()
            accounts.return_value = [other, original]
            for _ in replies[:-1]:
                self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
                self.assertEqual(self.store.get_agent_run(rid)["status"], "generating")
                self.assertEqual(self.store.list_shots(run_id=rid)[0]["externalTaskId"], "accepted-once")
                self.assertEqual(len(self.store.list_credit_transactions(run_id=rid)), 1)
            self.assertEqual(await agent_service.reconcile_late_official_results(), 1)
            self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
        submit.assert_not_awaited()
        self.assertEqual([call.kwargs["submit_id"] for call in poll.await_args_list], ["accepted-once"] * 3)
        self.assert_delivery(rid, delivery)
        self.assertEqual(self.store.get_agent_run(rid)["scenes"][0]["videoUrl"], delivery.video_url)

    async def test_admin_cannot_delete_the_owner_of_an_undelivered_download(self):
        rid = await self.unavailable_checkpoint()
        shot, = self.store.list_shots(run_id=rid)
        owner = shot["accountId"]
        admin = self.user.model_copy(update={"id": "review-admin", "email": "admin@example.test", "role": "super_admin"})
        main.save_users({admin.email: admin})
        headers = {"Authorization": f"Bearer {main.create_auth_token(admin.email)}"}
        route = f"/admin/jimeng/accounts/{owner}"
        pool = agent_service.jimeng_account_pool
        with (
            patch.object(pool, "delete_account") as remove,
            patch.object(pool, "runtime_accounts", return_value=[self.acct_a, self.acct_b]),
            patch.object(agent_service, "resume_dreamina_video", AsyncMock()) as poll,
        ):
            disabled = await self.client.put(route + "/enabled", headers=headers, json={"enabled": False})
            self.assertEqual(disabled.status_code, 200, disabled.text)
            agent_service.restore_persistent_state()
            await agent_service.resume_persistent_tasks()
            blocked = await self.client.delete(route, headers=headers)
            self.assertEqual(blocked.status_code, 409, blocked.text)
            remove.assert_not_called()
            self.assertEqual(self.store.get_agent_run(rid)["stage"], "result_ready")
            self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
            poll.assert_not_awaited()
            path = app_config.OUTPUTS_DIR / rid / shot["id"] / "clip.mp4"
            path.with_suffix(".unavailable").rename(path)
            self.assertEqual(await agent_service.reconcile_late_official_results(), 1)
            self.assertEqual(self.store.get_agent_run(rid)["status"], "completed")
            allowed = await self.client.delete(route, headers=headers)
            self.assertEqual(allowed.status_code, 200, allowed.text)
            remove.assert_called_once()
            self.assertEqual(remove.call_args.args, (owner,))
            self.assertEqual(remove.call_args.kwargs["actor"], admin.email)
            self.assertTrue(callable(remove.call_args.kwargs["authorize"]))
        self.assertEqual(len(self.store.list_credit_transactions(run_id=rid)), 1)

    async def test_missing_checkpoint_waits_for_enabled_owner_and_stops_polling_after_retention(self):
        rid = await self.unavailable_checkpoint()
        run = main.agent_runs[rid]
        shot = main.shots_db[run.scenes[0].id]
        self.store.update_jimeng_account(shot.accountId, {"enabled": False})
        with (
            patch.object(agent_service.jimeng_account_pool, "runtime_accounts", return_value=[self.acct_a, self.acct_b]),
            patch.object(agent_service, "resume_dreamina_video", AsyncMock(side_effect=JimengCliTaskPending("accepted-once"))) as poll,
        ):
            self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
            self.store.update_jimeng_account(shot.accountId, {"enabled": True})
            run.generationStartedAt = 1
            self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
            poll.assert_not_awaited()
        self.assertEqual(self.store.get_agent_run(rid)["stage"], "result_ready")
        self.assertIn("本地文件缺失", self.store.get_agent_run(rid)["error"])
        self.assertEqual(shot.externalTaskId, "accepted-once")
        self.assertEqual(len(self.store.list_credit_transactions(run_id=rid)), 1)

    async def test_restart_preserves_disagreement_between_checkpoint_and_shot_owner(self):
        rid = await self.unavailable_checkpoint()
        saved = self.store.get_agent_run(rid)
        scene = saved["scenes"][0]
        conflict = self.acct_b.id if scene["accountId"] == self.acct_a.id else self.acct_a.id
        scene["accountId"] = conflict
        self.store.upsert_agent_run(saved)
        with (
            patch.object(agent_service.jimeng_account_pool, "runtime_accounts", return_value=[self.acct_a, self.acct_b]),
            patch.object(agent_service, "resume_dreamina_video", AsyncMock(side_effect=JimengCliTaskPending("accepted-once"))) as poll,
        ):
            agent_service.restore_persistent_state()
            await agent_service.resume_persistent_tasks()
            self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
            poll.assert_not_awaited()
        self.assertEqual(self.store.get_agent_run(rid)["scenes"][0]["accountId"], conflict)
        self.assertNotEqual(self.store.list_shots(run_id=rid)[0]["accountId"], conflict)

    async def test_reappearing_file_cannot_override_a_conflicting_checkpoint_receipt(self):
        rid = await self.unavailable_checkpoint()
        saved = self.store.get_agent_run(rid)
        scene = saved["scenes"][0]
        scene["officialQueue"]["submitId"] = "another-order"
        self.store.upsert_agent_run(saved)
        path = app_config.OUTPUTS_DIR / rid / scene["id"] / "clip.mp4"
        path.with_suffix(".unavailable").rename(path)
        with (
            patch.object(agent_service, "resume_dreamina_video", AsyncMock()) as poll,
            patch.object(self.scheduler, "submit_many", AsyncMock()) as submit,
        ):
            agent_service.restore_persistent_state()
            await agent_service.resume_persistent_tasks()
            self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
            poll.assert_not_awaited()
            submit.assert_not_awaited()
        state = self.store.get_agent_run(rid)
        self.assertEqual(state["stage"], "result_ready")
        self.assertIn("回执", state["error"])
        self.assertEqual(state["scenes"][0]["officialQueue"]["submitId"], "another-order")
        self.assertEqual(self.store.list_shots(run_id=rid)[0]["externalTaskId"], "accepted-once")
        self.assertEqual(len(self.store.list_credit_transactions(run_id=rid)), 1)

    async def test_checkpoint_diagnostic_write_fault_never_breaks_startup_or_loses_the_receipt(self):
        rid = await self.unavailable_checkpoint()
        agent_service.restore_persistent_state()
        with patch.object(self.store, "upsert_agent_run", side_effect=sqlite3.OperationalError("disk unavailable")):
            await agent_service.resume_persistent_tasks()
        with patch.object(agent_service.jimeng_account_pool, "runtime_accounts", return_value=[]):
            self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
        self.assertIn("本地文件缺失", self.store.get_agent_run(rid)["error"])
        self.assertEqual(self.store.list_shots(run_id=rid)[0]["externalTaskId"], "accepted-once")
        self.assertEqual(len(self.store.list_credit_transactions(run_id=rid)), 1)

    async def test_retrieval_never_reissues_completed_refunded_or_unbound_orders(self):
        rid = await self.unavailable_checkpoint()
        run = main.agent_runs[rid]
        shot = main.shots_db[run.scenes[0].id]
        for values, receipt in (
            (dict(status="completed", stage="completed", finalVideoUrl=shot.videoUrl), "accepted-once"),
            (dict(creditRefund=run.creditCost, creditRefundedAt=main.time.time()), "accepted-once"),
            ({}, None),
        ):
            with (
                self.subTest(values=values, receipt=receipt),
                patch.object(agent_service, "generate_media", AsyncMock()) as submit,
                patch.object(agent_service, "resume_dreamina_video", AsyncMock()) as poll,
                patch.object(agent_service.jimeng_account_pool, "runtime_accounts", return_value=[self.acct_a, self.acct_b]),
            ):
                main.agent_runs[rid] = run.model_copy(deep=True, update=values)
                main.shots_db[shot.id] = shot.model_copy(deep=True, update={"externalTaskId": receipt})
                await agent_service.reconcile_late_official_results()
                submit.assert_not_awaited()
                poll.assert_not_awaited()

    async def test_failure_publishing_an_already_committed_result_cannot_trigger_a_refund(self):
        publish = agent_service.publish_run_event
        failures = []

        def fail_once(payload):
            if payload["status"] == "completed" and not failures:
                failures.append(payload["id"])
                raise RuntimeError("client disconnected after commit")
            return publish(payload)

        delivery = JimengCliResult("https://media.example/durable.mp4", [], "accepted-once")
        with patch.object(agent_service, "publish_run_event", fail_once):
            rid = await self.deliver("publish-terminal", delivery)
        self.assertEqual(failures, [rid])
        self.assert_delivery(rid, delivery)

    async def test_empty_success_receipt_is_polled_instead_of_stalling_in_result_ready(self):
        delivery = JimengCliResult("https://media.example/recovered.mp4", [], "accepted-once")
        with patch.object(agent_service, "resume_dreamina_video", AsyncMock(return_value=delivery)) as poll:
            rid = await self.deliver("empty-success", JimengCliResult("", [], "accepted-once"))
        self.assertEqual(poll.await_count, 1)
        self.assertEqual(poll.await_args.kwargs["submit_id"], "accepted-once")
        self.assert_delivery(rid, delivery)

    async def test_another_scene_file_never_becomes_the_current_paid_result(self):
        other = app_config.OUTPUTS_DIR / "other-run" / "other-scene" / "private.mp4"
        other.parent.mkdir(parents=True)
        other.write_bytes(b"other scene")
        invalid = JimengCliResult(agent_service.local_path_to_output_url(other), [str(other)], "accepted-once")
        delivery = JimengCliResult("https://media.example/own.mp4", [], "accepted-once")
        with patch.object(agent_service, "resume_dreamina_video", AsyncMock(return_value=delivery)) as poll:
            rid = await self.deliver("foreign-result", invalid)
        self.assertEqual(poll.await_count, 1)
        self.assertEqual(other.read_bytes(), b"other scene")
        self.assert_delivery(rid, delivery)

    async def test_invalid_local_paths_are_never_promoted_to_remote_media(self):
        root = app_config.OUTPUTS_DIR / "order" / "scene"
        root.mkdir(parents=True)
        empty, missing = root / "empty.mp4", root / "missing.mp4"
        empty.touch()
        (root / "wrong-kind.png").write_bytes(b"image data")
        for path in (empty, missing, root / "wrong-kind.png"):
            with self.subTest(path=path.name):
                shot = main.Shot(id="scene", prompt="test", status="generating", externalTaskId="original")
                result = JimengCliResult(str(path), [str(path)], "original")
                with self.assertRaises(agent_service.JimengCliTaskPending):
                    agent_service.apply_dreamina_result_to_shot(shot, result, root)
                self.assertEqual(shot.status, "generating")
                self.assertIsNone(shot.videoUrl)
                self.assertEqual(shot.externalTaskId, "original")

    async def test_current_scene_file_uses_canonical_playback_url_even_if_adapter_sends_a_path(self):
        root = app_config.OUTPUTS_DIR / "order" / "scene"
        root.mkdir(parents=True)
        clip = root / "clip one.mp4"
        clip.write_bytes(b"received clip")
        shot = main.Shot(id="scene", prompt="test", status="generating", externalTaskId="original")
        result = JimengCliResult(str(clip), [str(clip)], "original")
        agent_service.apply_dreamina_result_to_shot(shot, result, root)
        self.assertEqual(shot.videoUrl, "/api/outputs/order/scene/clip%20one.mp4")
        self.assertEqual(shot.mediaUrls, [shot.videoUrl])

    async def test_an_accepted_task_requires_its_id_even_on_success(self):
        invalid = JimengCliResult("https://media.example/wrong.mp4", [])
        delivery = JimengCliResult("https://media.example/own?token=signed", [], "accepted-once")
        with patch.object(agent_service, "resume_dreamina_video", AsyncMock(return_value=delivery)) as poll:
            rid = await self.deliver("missing-success", invalid)
        self.assertEqual(poll.await_count, 1)
        self.assertEqual(poll.await_args.kwargs["submit_id"], "accepted-once")
        self.assert_delivery(rid, delivery)

    async def test_remote_media_rejects_wrong_kind_and_preserves_signed_synchronous_delivery(self):
        root = app_config.OUTPUTS_DIR / "order" / "scene"
        for kind, invalid in (("video", "cover%2EJPG?sig=x"), ("image", "other.mp4?sig=y")):
            with self.subTest(kind=kind):
                shot = main.Shot(id="scene", prompt="test", status="generating")
                bad = JimengCliResult(f"https://media.example/{invalid}", [], media_type=kind)
                with self.assertRaises(agent_service.JimengCliSubmissionUncertain):
                    agent_service.apply_dreamina_result_to_shot(shot, bad, root, kind)
                good = JimengCliResult("https://media.example/file?sig=.jpg", [], media_type=kind)
                agent_service.apply_dreamina_result_to_shot(shot, good, root, kind)
                self.assertEqual(shot.videoUrl, good.video_url)
                self.assertIsNone(shot.externalTaskId)

    async def test_unrelated_rejection_cannot_trigger_a_second_paid_command(self):
        async def interrupt(**kwargs):
            raise JimengCliGenerationFailed(submit_id="other", reason="post-tns check did not pass", result={})
        await self.check_wrong_callback(interrupt)

    async def test_unidentified_cli_failure_cannot_refund_an_accepted_task(self):
        async def interrupt(**kwargs):
            raise JimengCliGenerationFailed(submit_id=None, reason="failed", result={})
        await self.check_wrong_callback(interrupt)

    async def test_unrelated_provider_failure_cannot_refund_an_accepted_task(self):
        async def interrupt(**kwargs):
            raise agent_service.ExternalProviderError("failed", submit_id="other")
        await self.check_wrong_callback(interrupt)

    async def test_late_unrelated_failure_must_not_close_or_replace_our_receipt(self):
        _, shot, run = await self.vip_task()
        self.mark_submitted(shot, run, submit_id="accepted-once")
        agent_service.expire_generation_run(run)
        valid = JimengCliResult("https://media.example/own.mp4", [], "accepted-once")
        replies = [
            JimengCliGenerationFailed(submit_id="other", reason="failed", result={}),
            agent_service.ExternalProviderError("failed", submit_id="other"),
            JimengCliResult("https://media.example/wrong.mp4", []),
            valid,
        ]
        with (
            patch.object(agent_service.jimeng_account_pool, "runtime_accounts", return_value=[self.acct_a]),
            patch.object(agent_service, "resume_dreamina_video", AsyncMock(side_effect=replies)) as poll,
        ):
            for _ in replies[:-1]:
                self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
                self.assertEqual(self.store.get_agent_run(run.id)["status"], "reconciling")
                self.assertEqual(self.store.get_shot(shot.id)["externalTaskId"], "accepted-once")
                self.assertIsNone(shot.videoUrl)
            self.assertEqual(await agent_service.reconcile_late_official_results(), 1)
        self.assertEqual([call.kwargs["submit_id"] for call in poll.await_args_list], ["accepted-once"] * len(replies))
        self.assertEqual(shot.videoUrl, valid.video_url)
        self.assertEqual(self.balance(), 1000)
        self.assertCountEqual([tx["type"] for tx in self.store.list_credit_transactions(run_id=run.id)], ["debit", "refund"])

    async def test_a_success_for_an_unrelated_receipt_cannot_replace_the_accepted_task(self):
        foreign = JimengCliResult("https://media.example/not-ours.mp4", [], "another-task")
        delivery = JimengCliResult("https://media.example/own.mp4", [], "accepted-once")
        with patch.object(agent_service, "resume_dreamina_video", AsyncMock(return_value=delivery)) as poll:
            rid = await self.deliver("different-receipt", foreign)
        self.assertEqual(poll.await_count, 1)
        self.assertEqual(poll.await_args.kwargs["submit_id"], delivery.submit_id)
        self.assert_delivery(rid, delivery)

    async def test_batch_requires_all_recorded_images_in_their_own_directory_and_order(self):
        root = app_config.OUTPUTS_DIR / "order" / "scene"
        batch = root.with_name("scene-image-batch")
        parts = []
        files = []
        for number in (1, 2):
            path = batch / str(number) / "image.png"
            path.parent.mkdir(parents=True)
            path.write_bytes(b"test image")
            files.append(str(path))
            parts.append({"file": f"{number}/image.png", "submitId": f"batch-{number}"})
        shot = main.Shot(id="scene", prompt="test", status="generating", novelImageParts=parts)
        for invalid in (files[:1], files[::-1], [files[0], files[0]]):
            result = JimengCliResult(invalid[0], invalid, "batch-2", "image")
            with self.assertRaises(agent_service.JimengCliTaskPending):
                agent_service.apply_dreamina_result_to_shot(shot, result, root, "image")
            self.assertEqual(shot.status, "generating")
        valid = JimengCliResult(files[0], files, "batch-2", "image")
        agent_service.apply_dreamina_result_to_shot(shot, valid, root, "image")
        self.assertEqual(shot.mediaUrls, [f"/api/outputs/order/scene-image-batch/{i}/image.png" for i in (1, 2)])

    async def test_remote_fallback_cannot_replace_recorded_local_batch_images(self):
        root = app_config.OUTPUTS_DIR / "order" / "scene"
        batch = root.with_name("scene-image-batch")
        parts = [{"file": f"{i}/image.png", "submitId": f"batch-{i}"} for i in (1, 2)]
        shot = main.Shot(id="scene", prompt="test", status="generating", novelImageParts=parts)
        result = JimengCliResult(
            "", [str(batch / p["file"]) for p in parts], "batch-2", "image",
            ["https://other.example/1.png", "https://other.example/2.png"],
        )
        with self.assertRaises(JimengCliTaskPending):
            agent_service.apply_dreamina_result_to_shot(shot, result, root, "image")
        self.assertEqual(shot.status, "generating")

    async def check_wrong_callback(self, interrupt):
        foreign = JimengCliResult("https://other.example/clip.mp4", [], "another-task")
        delivery = JimengCliResult("https://own.example/clip.mp4", [], "accepted-once")
        with patch.object(agent_service, "resume_dreamina_video", AsyncMock(return_value=delivery)) as poll:
            rid = await self.deliver("foreign-event", foreign, interrupt=interrupt)
        self.assertEqual(poll.await_count, 1)
        self.assertEqual(poll.await_args.kwargs["submit_id"], "accepted-once")
        self.assert_delivery(rid, delivery)

    async def test_progress_must_not_overwrite_the_original_receipt(self):
        async def interrupt(**kwargs):
            await kwargs["on_update"](JimengCliTaskUpdate("another-task", "running"))
        await self.check_wrong_callback(interrupt)

    async def test_duplicate_submit_callback_must_not_overwrite_the_original_receipt(self):
        async def interrupt(**kwargs):
            await kwargs["on_submit"]("another-task")
        await self.check_wrong_callback(interrupt)

    async def test_pending_exception_must_not_overwrite_the_original_receipt(self):
        async def interrupt(**kwargs):
            raise JimengCliTaskPending("another-task")
        await self.check_wrong_callback(interrupt)

    async def test_late_progress_cannot_switch_a_refunded_task_to_another_receipt(self):
        _, shot, run = await self.vip_task()
        self.mark_submitted(shot, run, submit_id="accepted-once")
        agent_service.expire_generation_run(run)

        async def wrong_progress(**kwargs):
            await kwargs["on_update"](JimengCliTaskUpdate("another-task", "running"))
            return JimengCliResult("https://other.example/clip.mp4", [], "another-task")

        with (
            patch.object(agent_service.jimeng_account_pool, "runtime_accounts", return_value=[self.acct_a]),
            patch.object(agent_service, "resume_dreamina_video", AsyncMock(side_effect=wrong_progress)),
        ):
            self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
        self.assertEqual(self.store.list_shots(run_id=run.id)[0]["externalTaskId"], "accepted-once")
        self.assertIsNone(shot.videoUrl)
        self.assertEqual(self.balance(), 1000)
        self.assertEqual(len(self.store.list_credit_transactions(run_id=run.id)), 2)

    async def test_refunded_receipts_survive_restart_beyond_terminal_cache(self):
        pending = set()
        for n in range(3):
            task, shot, run = await self.vip_task()
            self.mark_submitted(shot, run, submit_id=f"receipt-{n}")
            agent_service.expire_generation_run(run)
            # Simulate an interruption between refund and late recovery.
            run.status = run.stage = "failed"
            agent_service.persist_runtime_state(run)
            pending.add(task.run_id)
        with patch.object(runtime_state, "MAX_CACHED_TERMINAL_RUNS", 1):
            agent_service.restore_persistent_state()
            await agent_service.resume_persistent_tasks()
            candidates = agent_service.late_reconciliation_candidates()
            self.assertEqual({run.id for run, _ in candidates}, pending)
            self.assertEqual(self.balance(), 1000)
            self.assertEqual(self.scheduler.snapshot()["pending"], 0)

    async def test_unchanged_late_cli_queries_do_not_overwrite_real_progress_or_repeat_transactions(self):
        _, shot, run = await self.vip_task()
        self.mark_submitted(shot, run, submit_id="pending-queue")
        agent_service.expire_generation_run(run)
        replies = [3, 3, None, 1]

        async def query(*, on_update, submit_id, **kwargs):
            # resume_dreamina_video starts with a synthetic querying envelope.
            await on_update(JimengCliTaskUpdate(submit_id, "querying"))
            position = replies.pop(0)
            if position is not None:
                progress = JimengCliTaskUpdate(submit_id, "queued", JimengCliQueueInfo(position=position))
                await on_update(progress)
                await on_update(progress)
            raise JimengCliTaskPending(submit_id)

        with (
            patch.object(agent_service.jimeng_account_pool, "runtime_accounts", return_value=[self.acct_a]),
            patch.object(agent_service, "resume_dreamina_video", side_effect=query),
            patch.object(self.store, "upsert_agent_run", wraps=self.store.upsert_agent_run) as persist,
        ):
            observed = []
            for _ in range(4):
                self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
                saved = self.store.get_shot(shot.id)
                observed.append((saved["externalStatus"], saved["externalQueuePosition"], persist.call_count))
        self.assertEqual(observed, [("queued", 3, 1), ("queued", 3, 1), ("queued", 3, 1), ("queued", 1, 2)])
        self.assertEqual(len(self.store.list_credit_transactions(run_id=run.id)), 2)

    async def test_slow_accepted_receipts_cannot_starve_later_orders_across_poll_batches(self):
        calls = []
        orders = []
        with patch.object(app_config, "MAX_ACTIVE_RUNS_PER_USER", 10):
            for n in range(5):
                _, shot, run = await self.vip_task()
                self.mark_submitted(shot, run, submit_id=f"pending-{n}")
                agent_service.expire_generation_run(run)
                orders.append(run.id)

        async def waiting(**kwargs):
            calls.append(kwargs["submit_id"])
            raise JimengCliTaskPending(calls[-1])

        with (
            patch.object(agent_service.jimeng_account_pool, "runtime_accounts", return_value=[self.acct_a]),
            patch.object(app_config, "LATE_RECONCILIATION_BATCH_SIZE", 2),
            patch.object(agent_service, "resume_dreamina_video", side_effect=waiting),
        ):
            for cycle in range(5):
                self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
                self.assertEqual(len(calls), 2 * (cycle + 1))
            self.assertCountEqual(calls[:5], [f"pending-{n}" for n in range(5)])
            self.assertCountEqual(calls[5:], calls[:5])
        self.assertEqual(self.balance(), 1000)
        for rid in orders:
            self.assertEqual(len(self.store.list_credit_transactions(run_id=rid)), 2)

    async def test_missing_downloads_share_the_poll_budget_without_delaying_local_delivery(self):
        polls = []

        async def waiting(**kwargs):
            polls.append(kwargs["submit_id"])
            raise JimengCliTaskPending(polls[-1])

        with patch.object(app_config, "MAX_ACTIVE_RUNS_PER_USER", 10):
            for n in range(2):
                _, shot, run = await self.vip_task()
                self.mark_submitted(shot, run, submit_id=f"pending-{n}")
                agent_service.expire_generation_run(run)
            for n in range(2):
                await self.unavailable_checkpoint(key=f"missing-{n}", receipt=f"received-{n}")
            local = await self.unavailable_checkpoint(key="local", receipt="restored")
        scene = self.store.list_shots(run_id=local)[0]
        clip = app_config.OUTPUTS_DIR / local / scene["id"] / "clip.mp4"
        clip.with_suffix(".unavailable").rename(clip)
        with (
            patch.object(agent_service.jimeng_account_pool, "runtime_accounts", return_value=[self.acct_a, self.acct_b]),
            patch.object(app_config, "LATE_RECONCILIATION_BATCH_SIZE", 2),
            patch.object(agent_service, "resume_dreamina_video", side_effect=waiting),
        ):
            self.assertEqual(await agent_service.reconcile_late_official_results(), 1)
            self.assertEqual(self.store.get_agent_run(local)["status"], "completed")
            self.assertEqual(len(polls), 2)
            self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
        self.assertCountEqual(polls, ["pending-0", "pending-1", "received-0", "received-1"])
        self.assertEqual(self.scheduler.snapshot()["pending"], 0)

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
