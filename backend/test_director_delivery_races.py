"""Cross-stage director tests with real API routes, temp SQLite and fake media."""

import asyncio
import os
import threading
import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from fastapi import HTTPException

from backend import agent_service, app_config, main, studio_actions, studio_agent, studio_media_review, video_service
from backend import test_studio_delivery as delivery
from backend.test_studio_followup import FollowUpTestBase, ScriptedFunctionModel


def overwrite_preserving_metadata(path):
    state = path.stat()
    path.write_bytes(b"x" * state.st_size)
    os.utime(path, ns=(state.st_atime_ns, state.st_mtime_ns))


class DirectorDeliveryRaceTest(FollowUpTestBase, unittest.IsolatedAsyncioTestCase):
    queue_alternate = delivery.StudioDeliveryTest._queue_selected_alternate
    set_video = delivery.StudioDeliveryTest.set_video

    async def asyncSetUp(self):
        self.start_followup()
        self.store = main.get_state_store()
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://testserver",
                                        headers={"Authorization": "Bearer " + main.create_auth_token(self.alice.email)})

    async def asyncTearDown(self):
        await self.client.aclose()
        self.stop_followup()

    async def approve(self, *, review=None):
        plan = self.plan(count=1)
        aid = plan["actionId"]
        card = await self.client.post(f"/studio-agent/actions/{aid}/approve", json={
            "expectedCredits": plan["totalCredits"], "expectedUpdatedAt": plan["updatedAt"], "reviewRetries": review,
        })
        self.assertEqual(card.status_code, 200, card.text)
        return aid, card.json()["shots"][0]["run"]["id"]

    def media(self, rid, name="clip.mp4"):
        path = app_config.OUTPUTS_DIR / rid / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"first synthetic clip")
        return path

    async def card(self, aid):
        response = await self.client.get(f"/studio-agent/actions/{aid}")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def charged(self, *ids):
        rows = self.store.list_credit_transactions(user_id=self.alice.id, transaction_type="debit")
        self.assertCountEqual([row["runId"] for row in rows], ids)
        self.assertCountEqual([task.run_id for task in self.scheduler.tasks], ids)

    async def test_deleted_selection_does_not_fall_back_to_a_temporarily_offline_original(self):
        aid, original, selected = await self.queue_alternate()
        path = self.media(original)
        self.set_video(original, agent_service.local_path_to_output_url(path))
        offline = path.rename(path.with_suffix(".offline"))
        removed = await self.client.delete(f"/agent/runs/{selected}")
        self.assertEqual(removed.status_code, 204, removed.text)
        await studio_actions.dispatch_plan(aid)
        offline.rename(path)
        main.agent_runs.clear()
        main.shots_db.clear()
        for _ in range(2):
            await studio_actions.dispatch_running_plans()
        self.assertEqual(await self.run_director(ScriptedFunctionModel(["不应自动交付原版。"])), 0)
        current = await self.card(aid)
        self.assertTrue(current["shots"][0]["reselectTake"])
        self.assertFalse(current["delivered"])
        self.assertIsNone(current["shots"][0]["preferredRunId"])
        self.assertFalse(self.stored_messages())
        self.assertEqual(current["remainingCredits"], 0)
        choice = await self.client.post(f"/studio-agent/actions/{aid}/shots/0/takes/select",
                                        json={"runId": original, "expectedUpdatedAt": current["updatedAt"]})
        self.assertEqual(choice.status_code, 200, choice.text)
        self.assertEqual(choice.json()["shots"][0]["preferredRunId"], original)
        self.charged(original, selected)

    async def test_checkpoint_does_not_publish_a_playable_take_before_the_terminal_transaction(self):
        aid, rid = await self.approve()
        run = main.agent_runs[rid]
        path = self.media(rid)
        scene = main.shots_db[run.scenes[0].id]
        scene.videoUrl = agent_service.local_path_to_output_url(path)
        scene.status = "completed"
        agent_service.sync_run_from_shots(run)
        with patch.object(agent_service, "_write_completion", return_value=False):
            await agent_service.finalize_single_run(run)
        self.assertEqual(self.store.get_agent_run(rid)["stage"], "result_ready")
        await studio_actions.dispatch_plan(aid)
        card = await self.card(aid)
        self.assertEqual(card["shots"][0]["state"], "generating")
        self.assertIsNone(card["shots"][0]["takes"][0]["url"])
        self.assertFalse(card["delivered"])
        denied = await self.client.post(f"/studio-agent/actions/{aid}/shots/0/takes/select", json={"runId": rid})
        self.assertEqual(denied.status_code, 404)
        self.assertEqual(await self.run_director(ScriptedFunctionModel(["没有交付。"])), 0)
        await agent_service.finalize_single_run(run)
        await studio_actions.dispatch_plan(aid)
        self.assertEqual(await self.run_director(ScriptedFunctionModel(["交付。"])), 1)
        final = await self.card(aid)
        self.assertTrue(final["delivered"])
        self.assertTrue(final["shots"][0]["takes"][0]["url"])
        self.charged(rid)

    async def test_missing_final_media_cannot_be_replaced_by_an_older_scene_url(self):
        aid, original, selected = await self.queue_alternate()
        old = self.media(selected, "prior.mp4")
        self.set_video(selected, agent_service.local_path_to_output_url(old))
        current = self.media(selected, "final.mp4")
        run = main.agent_runs[selected]
        run.finalVideoUrl = agent_service.local_path_to_output_url(current)
        agent_service.sync_run_from_shots(run)
        offline = current.rename(current.with_suffix(".offline"))
        await studio_actions.dispatch_running_plans()
        self.assertEqual(await self.run_director(ScriptedFunctionModel(["过期版本"])), 0)
        card = await self.card(aid)
        self.assertTrue(card["shots"][0]["reselectTake"])
        offline.rename(current)
        await studio_actions.dispatch_running_plans()
        self.assertEqual(await self.run_director(ScriptedFunctionModel(["正确交付"])), 1)
        self.assertEqual((await self.card(aid))["shots"][0]["preferredRunId"], selected)
        self.charged(original, selected)

    async def reviewing(self):
        aid, rid = await self.approve(review=1)
        self.finish_run(rid)
        path = self.media(rid)
        self.set_video(rid, agent_service.local_path_to_output_url(path))
        return aid, rid, path

    async def drain_reviews(self, aid, reviews):
        # The worker now reads local media before invoking the reviewer.
        async def wait():
            while any(key[0] == aid for key in studio_actions._review_tasks):
                await asyncio.sleep(0.005)
            if reviews:
                await reviews[-1]
        await asyncio.wait_for(wait(), 5)

    async def review_with(self, aid, change):
        reviews = []
        failures = []

        async def inspect(run, prompt):
            reviews.append(asyncio.current_task())
            if len(reviews) == 1:
                try:
                    await change()
                except Exception as exc:
                    # The director converts review service errors to an
                    # unavailable verdict. Do not hide fixture failures.
                    failures.append(exc)
                    raise
                return studio_media_review.Verdict(status="rejected", reason="旧版画面不符")
            return studio_media_review.Verdict(status="passed")

        with patch.object(studio_media_review, "inspect_run", side_effect=inspect):
            for _ in range(3):
                await studio_actions.dispatch_plan(aid)
                await self.drain_reviews(aid, reviews)
        self.assertTrue(reviews)
        if failures:
            raise failures[0]
        return len(reviews)

    async def test_review_of_replaced_media_cannot_purchase_a_retake_for_the_new_file(self):
        aid, rid, path = await self.reviewing()

        async def restore_new_file():
            path.write_bytes(b"restored result with different frames")

        reviewed = await self.review_with(aid, restore_new_file)
        self.charged(rid)
        self.assertEqual(reviewed, 2)
        self.assertEqual((await self.card(aid))["shots"][0]["quality"]["status"], "passed")

    async def test_same_size_same_mtime_replacement_during_review_is_inspected_again(self):
        aid, rid, path = await self.reviewing()

        async def restore():
            overwrite_preserving_metadata(path)

        reviews = await self.review_with(aid, restore)
        self.charged(rid)
        self.assertEqual(reviews, 2)

    async def test_paid_review_never_reuses_cached_frames_from_an_older_file(self):
        _, rid, path = await self.reviewing()
        config = SimpleNamespace(enabled=True, api_key="test-only", base_url="https://example.invalid", model="fake")

        def frame(args, timeout):
            return b'{"format":{"duration":3}}' if args[0] == "ffprobe" else path.read_bytes()

        with (patch.object(studio_media_review, "_command", side_effect=frame),
              patch.object(studio_media_review, "effective_studio_agent_config", return_value=config),
              patch.object(app_config, "STUDIO_AGENT_IMAGE_INPUT", True),
              patch.object(studio_media_review.inspiration_deepseek, "complete",
                           return_value='{"status":"passed"}') as review):
            for _ in range(2):
                await studio_media_review.inspect_run(main.agent_runs[rid], "镜头")
                overwrite_preserving_metadata(path)
        self.assertEqual(review.await_count, 2)
        self.assertNotEqual(review.await_args_list[0].args[2], review.await_args_list[1].args[2])

    async def test_same_size_source_replaced_before_admission_cannot_charge(self):
        aid, rid, path = await self.reviewing()
        blocking = video_service.run_blocking
        changed = []

        async def before_commit(name, *args, **kwargs):
            if name == "generation_commit" and not changed:
                overwrite_preserving_metadata(path)
                changed.append(name)
            return await blocking(name, *args, **kwargs)

        with patch.object(video_service, "run_blocking", side_effect=before_commit):
            reviews = await self.review_with(aid, lambda: asyncio.sleep(0))
        self.assertEqual(changed, ["generation_commit"])
        self.charged(rid)
        self.assertEqual(reviews, 2)
        self.assertEqual((await self.card(aid))["shots"][0]["quality"]["status"], "passed")

    @contextmanager
    def count_content_reads(self):
        loop_thread = threading.get_ident()
        transaction = self.store.transaction
        reader = studio_actions.fingerprint_video
        local = threading.local()
        reads = []

        @contextmanager
        def tracked_transaction(*args, **kwargs):
            with transaction(*args, **kwargs) as connection:
                local.writing = True
                try:
                    yield connection
                finally:
                    local.writing = False

        def tracked_read(path):
            reads.append((threading.get_ident() == loop_thread, getattr(local, "writing", False)))
            return reader(path)

        with (patch.object(self.store, "transaction", tracked_transaction),
              patch.object(studio_actions, "fingerprint_video", tracked_read)):
            yield reads
        self.assertTrue(reads)
        self.assertEqual(set(reads), {(False, False)})

    async def test_full_video_reads_skip_a_full_queue_polling_and_idempotent_replay(self):
        aid, rid, _ = await self.reviewing()
        with self.count_content_reads() as reads:
            with patch.object(self.scheduler, "submit_many", side_effect=HTTPException(429, "同时处理中")):
                await self.review_with(aid, lambda: asyncio.sleep(0))
                self.assertEqual(len(reads), 2)
                for _ in range(3):
                    await studio_actions.dispatch_plan(aid)
                    await self.card(aid)
                pending = self.action(aid)["payload"]
                self.assertTrue(pending["shots"][0]["qualityRetryPending"])
                self.assertEqual(len(reads), 2)
            await studio_actions.dispatch_plan(aid)
            second = self.scheduler.tasks[-1].run_id
            self.charged(rid, second)
            self.assertEqual(len(reads), 3)
            # Recreate the persisted state before the worker linked the new run.
            self.store.update_studio_action(aid, payload=pending)
            await studio_actions.dispatch_plan(aid)
            self.charged(rid, second)
            self.assertEqual(len(reads), 3)

    async def test_review_and_delivery_only_read_content_at_three_worker_boundaries(self):
        aid, rid, _ = await self.reviewing()
        reviews = []

        async def passed(run, prompt):
            reviews.append(asyncio.current_task())
            return studio_media_review.Verdict(status="passed")

        with self.count_content_reads() as reads, patch.object(studio_media_review, "inspect_run", side_effect=passed):
            await studio_actions.dispatch_plan(aid)
            await self.drain_reviews(aid, reviews)
            self.assertEqual(len(reads), 2)
            for _ in range(3):
                await studio_actions.dispatch_plan(aid)
                await self.card(aid)
            self.assertEqual(len(reads), 2)
            self.assertEqual(await self.run_director(ScriptedFunctionModel(["已交付。"])), 1)
            self.assertEqual(len(reads), 3)
        self.charged(rid)

    async def test_stopped_retries_stay_stopped_when_the_rejection_arrives(self):
        aid, rid, _ = await self.reviewing()
        await self.review_with(aid, lambda: studio_actions.stop_plan_shot_retry(aid, 0, self.alice))
        self.charged(rid)
        self.assertEqual((await self.card(aid))["shots"][0]["state"], "review_rejected")

    async def test_file_changed_during_delivery_needs_fresh_review_before_acknowledgement(self):
        await self.replaced_during_delivery(lambda path: path.write_bytes(b"replacement during delivery"))

    async def test_same_size_replacement_before_delivery_needs_fresh_review(self):
        await self.replaced_during_delivery(overwrite_preserving_metadata)

    async def replaced_during_delivery(self, replace):
        aid, rid, path = await self.reviewing()
        reviews = []

        async def passed(run, prompt):
            reviews.append(asyncio.current_task())
            return studio_media_review.Verdict(status="passed")

        respond = studio_agent.studio_agent.run

        async def replace_media(*args, **kwargs):
            replace(path)
            return await respond(*args, **kwargs)

        with patch.object(studio_media_review, "inspect_run", side_effect=passed):
            await studio_actions.dispatch_plan(aid)
            await self.drain_reviews(aid, reviews)
            self.assertEqual(len(reviews), 1)
            with patch.object(studio_agent.studio_agent, "run", side_effect=replace_media):
                await self.run_director(ScriptedFunctionModel(["过期交付"]))
            self.assertFalse(self.stored_messages())
            await studio_actions.dispatch_running_plans()
            await self.drain_reviews(aid, reviews)
            self.assertEqual(len(reviews), 2)
        self.assertEqual(await self.run_director(ScriptedFunctionModel(["重新审片后交付"])), 1)
        self.assertTrue((await self.card(aid))["delivered"])
        self.charged(rid)

    async def deferred_retake(self):
        aid, rid, path = await self.reviewing()
        with patch.object(self.scheduler, "submit_many", side_effect=HTTPException(429, "同时处理中")):
            await self.review_with(aid, lambda: asyncio.sleep(0))
        self.assertTrue(self.action(aid)["payload"]["shots"][0]["qualityRetryPending"])
        self.charged(rid)
        main.agent_runs.clear()
        main.shots_db.clear()
        app_config._state_store_cache = None
        return aid, rid, path

    async def test_unchanged_clip_still_allows_one_authorized_retake_after_restart(self):
        aid, rid, _ = await self.deferred_retake()
        for _ in range(2):
            await studio_actions.dispatch_running_plans()
        shot = self.action(aid)["payload"]["shots"][0]
        self.assertNotEqual(shot["runId"], rid)
        self.assertEqual(shot["qualityRetakes"], 1)
        self.charged(rid, shot["runId"])

    async def test_prepared_retake_of_a_replaced_clip_is_withdrawn_after_restart(self):
        aid, rid, path = await self.deferred_retake()
        path.write_bytes(b"restored result after restart")
        await self.assert_fresh_review(aid, rid)

    async def test_paused_legacy_rejection_does_not_restart_on_upgrade_or_poll(self):
        aid, rid, _ = await self.reviewing()
        plan = self.action(aid)["payload"]
        plan["pauseReason"] = "有镜头未通过画面审阅，可查看原因、采用已有版本或重新生成"
        shot = plan["shots"][0]
        shot.update(
            settledRunId=rid, outcome="review_rejected", qualityRunId=rid,
            quality={"status": "rejected", "reason": "旧版审阅未通过"}, reviewPending=False,
        )
        for key in ("qualityRevision", "qualityDigest"):
            shot.pop(key, None)
        self.store.update_studio_action(aid, status="partial", payload=plan)
        main.agent_runs.clear()
        main.shots_db.clear()
        app_config._state_store_cache = None
        reviews = []

        async def unavailable(*args):
            reviews.append(asyncio.current_task())
            return studio_media_review.Verdict(status="unavailable")

        with patch.object(studio_media_review, "inspect_run", side_effect=unavailable):
            for _ in range(2):
                await studio_actions.dispatch_running_plans()
                await self.drain_reviews(aid, reviews)
                card = await self.card(aid)
        self.assertEqual(len(reviews), 0)
        current = self.action(aid)
        self.assertEqual(current["status"], "partial")
        self.assertEqual(current["payload"]["shots"][0]["outcome"], "review_rejected")
        self.assertFalse(studio_actions.plans_waiting_for_director())
        self.assertFalse(current["payload"].get("delivered"))
        self.assertFalse(studio_actions._review_current(current["payload"]["shots"][0], main.agent_runs[rid]))
        adopted = await self.client.post(
            f"/studio-agent/actions/{aid}/shots/0/takes/select",
            json={"runId": rid, "expectedUpdatedAt": card["updatedAt"]},
        )
        self.assertEqual(adopted.status_code, 200, adopted.text)
        self.assertEqual(adopted.json()["shots"][0]["preferredRunId"], rid)
        self.charged(rid)

    async def test_legacy_prepared_retake_without_digest_needs_review_before_charging(self):
        aid, rid, _ = await self.deferred_retake()
        payload = self.action(aid)["payload"]
        payload["shots"][0]["history"][-1].pop("qualityDigest")
        self.store.update_studio_action(aid, payload=payload)
        await self.assert_fresh_review(aid, rid)

    async def assert_fresh_review(self, aid, rid):
        calls = []

        async def passed(run, prompt):
            calls.append(asyncio.current_task())
            return studio_media_review.Verdict(status="passed")

        with patch.object(studio_media_review, "inspect_run", side_effect=passed):
            await studio_actions.dispatch_running_plans()
            await self.drain_reviews(aid, calls)
            self.charged(rid)
            self.assertEqual(len(calls), 1)
        self.assertEqual(await self.run_director(ScriptedFunctionModel(["交付新视频。"])), 1)
        self.charged(rid)

    async def test_adopting_an_alternate_after_media_loss_supersedes_the_outstanding_review(self):
        aid, rid, path = await self.reviewing()
        quote = studio_actions.quote_take(aid, 0, "video", self.alice)
        await studio_actions.generate_take(aid, 0, "video", quote["credits"], "trial-alternate", self.alice)
        alternate = self.scheduler.tasks[-1].run_id
        self.finish_run(alternate)

        async def switch():
            offline = path.rename(path.with_suffix(".offline"))
            await studio_actions.dispatch_plan(aid)
            card = await self.card(aid)
            choice = await self.client.post(f"/studio-agent/actions/{aid}/shots/0/takes/select",
                                            json={"runId": alternate, "expectedUpdatedAt": card["updatedAt"]})
            self.assertEqual(choice.status_code, 200, choice.text)
            offline.rename(path)

        await self.review_with(aid, switch)
        self.charged(rid, alternate)
        current = await self.card(aid)
        self.assertEqual(current["shots"][0]["preferredRunId"], alternate)
        self.assertIsNone(current["shots"][0]["quality"])

    async def test_losing_the_rejected_source_before_the_retake_debit_blocks_new_charges(self):
        aid, rid, path = await self.reviewing()
        blocking = video_service.run_blocking
        lost = []

        async def before_debit(name, *args, **kwargs):
            if name == "generation_commit" and not lost:
                lost.append(path.rename(path.with_suffix(".offline")))
            return await blocking(name, *args, **kwargs)

        with patch.object(video_service, "run_blocking", side_effect=before_debit):
            await self.review_with(aid, lambda: asyncio.sleep(0))
        self.assertEqual(len(lost), 1)
        self.charged(rid)
        card = await self.card(aid)
        self.assertTrue(card["shots"][0]["reselectTake"])
        self.assertEqual(card["remainingCredits"], 0)
