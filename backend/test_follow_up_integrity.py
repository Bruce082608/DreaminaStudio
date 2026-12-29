"""Real HTTP admission and deletion with synthetic clips and an isolated SQLite store."""
import asyncio
import unittest
from unittest.mock import patch

import httpx

from backend import agent_service, app_config, follow_up_service, main, novel_provider, video_service
from backend.test_novel_provider import FollowUpFixture


class FollowUpIntegrityTest(FollowUpFixture, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.store = app_config.get_state_store()
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app), base_url="http://testserver",
            headers={"Authorization": f"Bearer {main.create_auth_token(self.user.email)}"},
        )
        self.addAsyncCleanup(self.client.aclose)

    async def submit(self, source, kind="finalize", key="source-attempt"):
        options = {"resolution": "1080p", "mode": "fast"} if kind == "upscale" else {}
        return await self.client.post(
            f"/agent/runs/{source.id}/follow-ups", headers={"Idempotency-Key": key},
            json={"kind": kind, "maxCreditCost": 500, **options},
        )

    async def delete(self, *runs, batch=False):
        if batch:
            return await self.client.post(
                "/agent/history/delete",
                json={"groupKey": "folder:unfiled", "runIds": [run.id for run in runs]},
            )
        return await self.client.delete(f"/agent/runs/{runs[0].id}")

    async def test_queued_upscale_keeps_its_source_video_until_the_job_settles(self):
        source, shot = self.finished_run("agent-src", model="seedance2.0fast", resolution="720p")
        video = agent_service.output_url_to_local_path(shot.videoUrl)
        accepted = await self.submit(source, "upscale")
        self.assertEqual(accepted.status_code, 200, accepted.text)
        child = accepted.json()
        self.assertEqual(self.balance(self.user), 5000 - child["creditCost"])
        response = await self.delete(source)
        self.assertEqual(response.status_code, 409, response.text)
        self.assertIn("后续处理", response.json()["detail"])
        self.assertTrue(video.is_file())
        self.assertEqual(self.store.get_agent_run(source.id)["userId"], self.user.id)
        self.assertEqual(self.store.get_agent_run(child["id"])["status"], "queued")
        self.assertEqual(len(self.store.list_credit_transactions()), 1)
        self.assertEqual((await self.submit(source, "upscale")).json()["id"], child["id"])

    async def test_parallel_upscale_uses_one_charge_per_source_target_and_mode(self):
        source, _ = self.finished_run()
        with patch.object(follow_up_service, "agent_submission_lock", asyncio.Lock()):
            results = await asyncio.gather(*(self.submit(source, "upscale", str(i)) for i in range(4)))
        self.assertCountEqual([response.status_code for response in results], [200, 409, 409, 409])
        self.assertEqual(len(self.scheduler.tasks), 1)
        self.assertEqual(self.balance(self.user), 4990)
        task = self.scheduler.tasks[0]
        await agent_service.execute_generation_task(task, self.lane_account)
        self.assertEqual(self.store.get_agent_run(task.run_id)["status"], "completed")
        self.assertEqual(self.store.get_shot(task.scene_id)["externalTaskId"], "novel-upscale:ut1:ur1")

        # A second browser can arrive only after the same upstream receipt was delivered.
        repeated = await self.submit(source, "upscale", "after-acceptance")
        self.assertEqual(repeated.status_code, 409, repeated.text)
        self.assertIn("超分", repeated.json()["detail"])
        self.assertEqual(self.balance(self.user), 4990)
        self.assertEqual(len(self.store.list_credit_transactions()), 1)
        for target, mode in (("2k", "fast"), ("1080p", "standard")):
            distinct = await self.client.post(
                f"/agent/runs/{source.id}/follow-ups", headers={"Idempotency-Key": target + mode},
                json={"kind": "upscale", "resolution": target, "mode": mode, "maxCreditCost": 500},
            )
            self.assertEqual(distinct.status_code, 200, distinct.text)
        self.assertEqual(len(self.scheduler.tasks), 3)
        self.assertEqual(len(self.store.list_credit_transactions()), 3)

    async def test_deleted_session_cannot_remove_a_video_after_dependency_resolution(self):
        source, shot = self.finished_run()
        original = video_service.delete_run

        def revoke(*args, **kwargs):
            self.store.update_user_metadata(self.user.id, increments=["tokenVersion"])
            return original(*args, **kwargs)

        with patch.object(video_service, "delete_run", revoke):
            response = await self.delete(source)
        self.assertEqual(response.status_code, 401, response.text)
        self.assertTrue(agent_service.output_url_to_local_path(shot.videoUrl).is_file())

    async def test_batch_removal_rechecks_the_session_inside_the_write(self):
        source, _ = self.finished_run()
        original = video_service.delete_history_runs

        def revoke(*args, **kwargs):
            self.store.update_user_metadata(self.user.id, increments=["tokenVersion"])
            return original(*args, **kwargs)

        with patch.object(video_service, "delete_history_runs", revoke):
            response = await self.delete(source, batch=True)
        self.assertEqual(response.status_code, 401, response.text)
        self.assertEqual(self.store.get_agent_run(source.id)["userId"], self.user.id)

    async def test_stale_completed_cache_cannot_remove_a_pending_settlement(self):
        for batch in (False, True):
            with self.subTest(batch=batch):
                source, _ = self.finished_run(f"agent-uncertain-{batch}")
                self.store.upsert_agent_run({
                    **self.store.get_agent_run(source.id), "status": "failed",
                    "stage": "manual_reconciliation", "creditChargedAt": source.createdAt, "creditCost": 200,
                })
                result = await self.delete(source, batch=batch)
                self.assertEqual(result.status_code, 409, result.text)
                self.assertEqual(self.store.get_agent_run(source.id)["stage"], "manual_reconciliation")
                self.assertTrue((app_config.OUTPUTS_DIR / source.id).is_dir())

    async def test_batch_delete_is_atomic_when_a_final_run_needs_its_source(self):
        source, _ = self.finished_run()
        other, _ = self.finished_run("agent-unrelated")
        child = await self.submit(source)
        self.assertEqual(child.status_code, 200, child.text)
        response = await self.delete(other, source, batch=True)
        self.assertEqual(response.status_code, 409, response.text)
        for record in (other, source):
            self.assertIn(record.id, main.agent_runs)
            self.assertTrue((app_config.OUTPUTS_DIR / record.id).is_dir())
            self.assertEqual(self.store.get_agent_run(record.id)["status"], "completed")
        # No in-memory copy of the child is required to enforce this constraint.
        main.agent_runs.pop(child.json()["id"], None)
        self.assertEqual((await self.delete(source)).status_code, 409)
        self.assertEqual(self.balance(self.user), 4580)

    async def test_source_deleted_after_quote_aborts_debit_and_queue_admission(self):
        source, _ = self.finished_run()
        execute = video_service.run_blocking

        async def intercept(name, *args, **kwargs):
            if name == "generation_commit":
                self.assertEqual((await self.delete(source)).status_code, 204)
            return await execute(name, *args, **kwargs)

        with patch.object(video_service, "run_blocking", intercept):
            response = await self.submit(source)
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(self.balance(self.user), 5000)
        self.assertEqual(self.store.list_agent_runs(), [])
        self.assertEqual(self.store.list_credit_transactions(), [])
        self.assertEqual(self.scheduler.tasks, [])

    async def test_canvas_owner_changes_between_quote_and_debit(self):
        source, shot = self.finished_run()
        execute = video_service.run_blocking

        async def intercept(name, *args, **kwargs):
            if name == "generation_commit":
                saved = self.store.get_shot(shot.id)
                self.store.upsert_shot({**saved, "accountId": "novel:other-lane"})
            return await execute(name, *args, **kwargs)

        with patch.object(video_service, "run_blocking", intercept):
            response = await self.submit(source)
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(self.balance(self.user), 5000)
        self.assertEqual(self.scheduler.tasks, [])

    async def test_malformed_or_missing_sample_account_is_rejected_before_charging(self):
        for index, account in enumerate(("official-1", "novel:", "novel:missing")):
            with self.subTest(account=account):
                source, shot = self.finished_run(f"agent-bad-{index}")
                shot.accountId = account
                agent_service.persist_runtime_state(source)
                response = await self.submit(source, key=f"invalid-{index}")
                self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(self.balance(self.user), 5000)
        self.assertEqual(self.scheduler.tasks, [])

    async def test_upscale_cannot_bill_for_an_empty_or_wrong_source_file(self):
        _, other_shot = self.finished_run("agent-other", owner=self.other)
        source, shot = self.finished_run()
        agent_service.output_url_to_local_path(shot.videoUrl).write_bytes(b"")
        empty = await self.submit(source, "upscale")
        self.assertEqual(empty.status_code, 409, empty.text)
        shot.videoUrl = other_shot.videoUrl
        agent_service.persist_runtime_state(source)
        wrong = await self.submit(source, "upscale", "mismatched")
        self.assertEqual(wrong.status_code, 409, wrong.text)
        self.assertEqual(self.balance(self.user), 5000)
        self.assertEqual(self.balance(self.other), 5000)
        self.assertEqual(self.scheduler.tasks, [])

    async def test_unsettled_failed_final_cannot_be_billed_again_on_a_different_key(self):
        source, _ = self.finished_run()
        first = (await self.submit(source)).json()
        saved = self.store.get_agent_run(first["id"])
        self.store.upsert_agent_run({**saved, "status": "failed", "stage": "manual_reconciliation"})
        second = await self.submit(source, key="different")
        self.assertEqual(second.status_code, 409, second.text)
        self.assertEqual(self.balance(self.user), 4580)
        self.assertEqual(len(self.store.list_credit_transactions()), 1)

    async def test_deleted_paid_final_cannot_resell_the_same_upstream_node(self):
        source, _ = self.finished_run()
        first = (await self.submit(source)).json()
        child = main.agent_runs[first["id"]]
        child.status = child.stage = "completed"
        agent_service.persist_runtime_state(child)
        self.assertEqual((await self.delete(child)).status_code, 204)
        second = await self.submit(source, key="different")
        self.assertEqual(second.status_code, 409, second.text)
        self.assertIn("已删除", second.json()["detail"])
        self.assertEqual(self.balance(self.user), 4580)
        self.assertEqual(len(self.store.list_credit_transactions()), 1)
        self.assertEqual((await self.delete(source)).status_code, 204)

    async def test_unlinked_shot_cannot_be_used_to_start_a_paid_conversion(self):
        source, shot = self.finished_run()
        self.store.upsert_shot({**self.store.get_shot(shot.id), "runId": None})
        response = await self.submit(source)
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(self.balance(self.user), 5000)
        self.assertEqual(self.scheduler.tasks, [])

    async def test_an_actual_refund_allows_a_new_user_requested_final(self):
        source, _ = self.finished_run()
        first = (await self.submit(source)).json()
        child = main.agent_runs[first["id"]]
        shot = main.shots_db[child.scenes[0].id]
        shot.status = child.status = child.stage = "failed"
        shot.error = child.error = "上游已确认失败"
        agent_service.persist_runtime_state(child)
        agent_service.maybe_refund_failed_run(child)
        self.assertEqual(self.balance(self.user), 5000)
        self.assertEqual((await self.submit(source, key="new-attempt")).status_code, 200)
        self.assertEqual(self.balance(self.user), 4580)
        self.assertEqual(len(self.store.list_credit_transactions()), 3)

    async def test_replay_recovers_the_paid_child_even_after_removal_of_its_source(self):
        source, _ = self.finished_run()
        child = main.agent_runs[(await self.submit(source)).json()["id"]]
        child.status = child.stage = "completed"
        agent_service.persist_runtime_state(child)
        self.assertEqual((await self.delete(source)).status_code, 204)
        replay = await self.submit(source)
        self.assertEqual(replay.status_code, 200, replay.text)
        self.assertEqual(replay.json()["id"], child.id)
        self.assertEqual(self.balance(self.user), 4580)
        self.assertEqual(len(self.scheduler.tasks), 1)

    async def test_replay_cannot_silently_return_an_unrelated_child(self):
        source, _ = self.finished_run()
        other, _ = self.finished_run("agent-other")
        self.assertEqual((await self.submit(source)).status_code, 200)
        for record, kind in ((other, "finalize"), (source, "upscale")):
            with self.subTest(source=record.id, kind=kind):
                response = await self.submit(record, kind)
                self.assertEqual(response.status_code, 409, response.text)
                self.assertNotIn("X-Dreamina-Retired-Key", response.headers)
        self.assertEqual(self.balance(self.user), 4580)
        self.assertEqual(len(self.scheduler.tasks), 1)

    async def test_queued_conversion_is_pinned_to_the_sample_node_accepted_at_checkout(self):
        source, sample = self.finished_run()
        child = main.agent_runs[(await self.submit(source)).json()["id"]]
        task = self.scheduler.tasks[0]
        sample.externalTaskId = novel_provider.encode_task_ref("900001", "ds/other-video")
        agent_service.persist_runtime_state(source)
        with patch.object(novel_provider, "finalize_novel_draft", side_effect=AssertionError("wrong sample")) as cli:
            with self.assertRaises(agent_service.ExternalProviderError):
                await agent_service.execute_generation_task(task, self.lane_account)
        cli.assert_not_called()
        self.assertNotIn("sourceTaskRef", main.shots_db[child.scenes[0].id].model_dump())
