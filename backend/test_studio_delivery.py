"""Final director notices must refer to the same ordered takes as the plan card."""

import asyncio
import unittest
from unittest.mock import patch

import httpx
from fastapi import HTTPException

from backend import agent_service, app_config, history_service, main, studio_actions, studio_agent, studio_media_review
from backend.test_studio_actions import shot
from backend.test_studio_followup import FollowUpTestBase, ScriptedFunctionModel


class StudioDeliveryTest(FollowUpTestBase, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.start_followup()
        self.store = main.get_state_store()

    async def asyncTearDown(self):
        self.stop_followup()

    async def test_delivery_and_plan_summary_use_the_selected_takes_in_playback_order(self):
        plan = studio_actions.propose_plan(
            self.alice, self.conversation_id, "沿海公路", "日落海边", [
                shot(title="海边的猫"), shot(title="沿岸的车"),
            ],
        )
        action_id = plan["actionId"]
        payload = self.action(action_id)["payload"]
        payload["videoOrder"] = [1, 0]
        self.store.update_studio_action(action_id, payload=payload)
        accepted = await studio_actions.approve(action_id, self.alice, expected_credits=plan["totalCredits"])
        car, original_cat = [item["run"]["id"] for item in accepted["shots"]]
        self.finish_run(car)
        self.finish_run(original_cat)
        quote = studio_actions.quote_take(action_id, 0, "video", self.alice)
        await studio_actions.generate_take(
            action_id, 0, "video", quote["credits"], "trial-cat", self.alice, expected_updated_at=quote["updatedAt"],
        )
        chosen = self.action(action_id)["payload"]["shots"][0]["takes"][0]["runId"]
        self.finish_run(chosen)
        await studio_actions.dispatch_plan(action_id)
        selected = await studio_actions.select_take(action_id, 0, chosen, self.alice)
        self.assertEqual([item["preferredRunId"] for item in selected["shots"]], [car, chosen])
        self.assertEqual(selected["shots"][1]["run"]["id"], original_cat)
        main.agent_runs.clear()
        history = history_service.get_group(self.alice, "conversation:" + self.conversation_id)
        playback = sorted(history["plans"][0]["shots"], key=lambda item: item["videoPosition"])
        self.assertEqual([item["preferredRunId"] for item in playback], [car, chosen])
        self.assertEqual(playback[1]["preferredTake"]["id"], chosen)
        self.assertCountEqual([run["id"] for run in history["runs"]], [car, original_cat])
        self.assertFalse(main.agent_runs, "Reading a selected trial must not repopulate the live queue")
        delivery = ScriptedFunctionModel(["已按分镜顺序交付两个片段。"])
        self.assertEqual(await self.run_director(delivery), 1)
        notice = delivery.seen[0][-1].parts[0].content
        visible, details = notice.split(studio_actions.NOTICE_DETAILS_MARKER)
        self.assertNotIn(chosen, visible)
        self.assertIn("沿岸的车", details)
        self.assertIn("海边的猫", details)
        self.assertLess(details.index("沿岸的车"), details.index("海边的猫"))
        self.assertLess(details.index(car), details.index(chosen))
        self.assertNotIn(original_cat, details)
        summary = studio_actions.conversation_plans(self.alice, self.conversation_id)[0]
        self.assertEqual([item["runId"] for item in summary["shots"]], [car, chosen])
        self.assertEqual(self.action(action_id)["status"], "completed")
        self.assertEqual(await self.run_director(delivery), 0)
        self.assertEqual(len(self.scheduler.tasks), 3)

    async def _queue_selected_alternate(self):
        plan = self.plan(count=1)
        action_id = plan["actionId"]
        accepted = await studio_actions.approve(action_id, self.alice, expected_credits=plan["totalCredits"])
        original = accepted["shots"][0]["run"]["id"]
        self.finish_run(original)
        quote = studio_actions.quote_take(action_id, 0, "video", self.alice)
        await studio_actions.generate_take(action_id, 0, "video", quote["credits"], "trial-cat", self.alice)
        selected = self.action(action_id)["payload"]["shots"][0]["takes"][0]["runId"]
        self.finish_run(selected)
        await studio_actions.dispatch_plan(action_id)
        await studio_actions.select_take(action_id, 0, selected, self.alice)
        return action_id, original, selected

    def set_video(self, run_id, url):
        run = main.agent_runs[run_id]
        run.finalVideoUrl = url
        scene = main.shots_db[run.scenes[0].id]
        scene.status = "completed"
        scene.videoUrl = url
        scene.mediaUrls = [url] if url else []
        agent_service.sync_run_from_shots(run)

    async def test_selected_local_video_missing_after_restart_needs_reselection_without_a_charge(self):
        action_id, original, selected = await self._queue_selected_alternate()
        self.set_video(selected, f"/api/outputs/{selected}/missing.mp4")
        before = self.balance(self.alice)
        main.agent_runs.clear()
        main.shots_db.clear()
        await studio_actions.dispatch_running_plans()
        self.assertEqual(await self.run_director(ScriptedFunctionModel(["交付完成。"])), 0)
        view = studio_actions.action_view(self.action(action_id), self.alice)
        self.assertEqual((view["status"], view["delivered"], view["remainingCredits"]), ("partial", False, 0))
        self.assertTrue(view["shots"][0]["reselectTake"])
        self.assertFalse(self.stored_messages())
        with self.assertRaises(HTTPException) as refused:
            await studio_actions.select_take(action_id, 0, selected, self.alice)
        self.assertEqual(refused.exception.status_code, 404)
        with self.assertRaises(HTTPException) as blocked:
            await studio_actions.approve(action_id, self.alice)
        self.assertEqual(blocked.exception.status_code, 409)
        restored = await studio_actions.select_take(action_id, 0, original, self.alice)
        self.assertEqual(restored["shots"][0]["preferredRunId"], original)
        self.assertEqual((len(self.scheduler.tasks), self.balance(self.alice)), (2, before))

    async def test_take_disappearing_during_director_reply_cannot_be_acknowledged(self):
        action_id, _, selected = await self._queue_selected_alternate()
        path = app_config.OUTPUTS_DIR / selected / "试拍 01.mp4"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"test video")
        self.set_video(selected, agent_service.local_path_to_output_url(path))
        respond = studio_agent.studio_agent.run

        async def lose_media(*args, **kwargs):
            path.rename(path.with_suffix(".offline"))
            return await respond(*args, **kwargs)

        with patch.object(studio_agent.studio_agent, "run", side_effect=lose_media):
            await self.run_director(ScriptedFunctionModel(["交付完成。"]))
        self.assertFalse(self.stored_messages())
        self.assertFalse(self.action(action_id)["payload"].get("delivered"))
        self.assertFalse(studio_actions.plans_waiting_for_director())
        self.assertEqual(len(self.scheduler.tasks), 2)

    async def test_selected_video_rejects_other_run_directory_or_empty_result(self):
        action_id, original, selected = await self._queue_selected_alternate()
        path = app_config.OUTPUTS_DIR / original / "ok.mp4"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"test video")
        wrong_type = app_config.OUTPUTS_DIR / selected / "preview.png"
        wrong_type.parent.mkdir(parents=True, exist_ok=True)
        wrong_type.write_bytes(b"still image")
        empty = wrong_type.with_suffix(".mp4")
        empty.write_bytes(b"")
        for url in (agent_service.local_path_to_output_url(path), None,
                    agent_service.local_path_to_output_url(empty), agent_service.local_path_to_output_url(wrong_type)):
            with self.subTest(url=url):
                self.set_video(selected, url)
                await studio_actions.dispatch_running_plans()
                self.assertEqual(self.action(action_id)["status"], "partial")
                with self.assertRaises(HTTPException):
                    await studio_actions.select_take(action_id, 0, selected, self.alice)
        self.assertEqual(len(self.scheduler.tasks), 2)

    async def test_restoring_selected_local_file_resumes_delivery_once(self):
        action_id, _, selected = await self._queue_selected_alternate()
        self.set_video(selected, f"/outputs/{selected}/clip.mp4")
        await studio_actions.dispatch_running_plans()
        self.assertEqual(self.action(action_id)["status"], "partial")
        path = app_config.OUTPUTS_DIR / selected / "clip.mp4"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"test video")
        await studio_actions.dispatch_running_plans()
        model = ScriptedFunctionModel(["交付完成。"])
        self.assertEqual(await self.run_director(model), 1)
        self.assertEqual(await self.run_director(model), 0)
        view = studio_actions.action_view(self.action(action_id), self.alice)
        self.assertEqual((view["status"], view["delivered"]), ("completed", True))
        self.assertEqual(view["shots"][0]["preferredRunId"], selected)
        self.assertEqual(len(self.scheduler.tasks), 2)

    async def test_signed_local_and_hosted_urls_remain_deliverable(self):
        action_id, original, selected = await self._queue_selected_alternate()
        path = app_config.OUTPUTS_DIR / selected / "试拍 01.mp4"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"test video")
        self.set_video(selected, studio_actions.sign_output_url(agent_service.local_path_to_output_url(path)))
        self.set_video(original, "https://media.test.invalid/clip.mp4?version=1")
        main.agent_runs.clear()
        main.shots_db.clear()
        await studio_actions.dispatch_running_plans()
        auth = {"Authorization": "Bearer " + main.create_auth_token(self.alice.email)}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://testserver") as client:
            with patch.object(app_config, "STUDIO_AGENT_ENABLED", True):
                card = await client.get(f"/studio-agent/actions/{action_id}", headers=auth)
            self.assertEqual(card.status_code, 200, card.text)
            urls = {take["id"]: take["url"] for take in card.json()["shots"][0]["takes"]}
            self.assertTrue(urls[selected].startswith(f"/api/outputs/{selected}/"))
            self.assertEqual(urls[original], "https://media.test.invalid/clip.mp4?version=1")
            media = await client.get(urls[selected].removeprefix("/api"))
            self.assertEqual((media.status_code, media.content), (200, b"test video"))
        self.assertEqual(await self.run_director(ScriptedFunctionModel(["交付完成。"])), 1)
        self.assertTrue(self.action(action_id)["payload"]["delivered"])
        self.assertEqual(len(self.scheduler.tasks), 2)

    async def test_removing_the_unselected_original_keeps_the_selected_video_deliverable(self):
        action_id, original, selected = await self._queue_selected_alternate()
        self.store.delete_agent_run(original)
        main.agent_runs.clear()
        await studio_actions.dispatch_running_plans()
        self.assertEqual(await self.run_director(ScriptedFunctionModel(["交付完成。"])), 1)
        view = studio_actions.action_view(self.action(action_id), self.alice)
        self.assertEqual((view["status"], view["remainingCredits"]), ("completed", 0))
        self.assertEqual(view["shots"][0]["preferredRunId"], selected)
        self.assertEqual(len(self.scheduler.tasks), 2)

    async def test_selected_video_removed_during_delivery_blocks_stale_notice_and_recharge(self):
        action_id, original, selected = await self._queue_selected_alternate()
        respond = studio_agent.studio_agent.run

        async def delete_before_reply(*args, **kwargs):
            self.store.delete_agent_run(selected)
            main.agent_runs.pop(selected, None)
            return await respond(*args, **kwargs)

        with patch.object(studio_agent.studio_agent, "run", side_effect=delete_before_reply):
            await self.run_director(ScriptedFunctionModel(["交付完成。"]))
        view = studio_actions.action_view(self.action(action_id), self.alice)
        self.assertEqual(view["status"], "partial")
        self.assertFalse(view["delivered"])
        self.assertFalse(view["shots"][0].get("preferredRunId"))
        self.assertIn("版本", view["pauseReason"])
        self.assertFalse(self.stored_messages())
        self.assertFalse(studio_actions.plans_waiting_for_director())
        with self.assertRaises(HTTPException) as raised:
            await studio_actions.approve(action_id, self.alice)
        self.assertEqual(raised.exception.status_code, 409)
        restored = await studio_actions.select_take(action_id, 0, original, self.alice)
        self.assertEqual(restored["shots"][0]["preferredRunId"], original)
        self.assertEqual(len(self.scheduler.tasks), 2)

    async def test_late_success_that_passes_video_review_reaches_delivery_once(self):
        plan = self.plan(count=1)
        action_id = plan["actionId"]
        accepted = await studio_actions.approve(
            action_id, self.alice, expected_credits=plan["totalCredits"], review_retries=0,
        )
        original = accepted["shots"][0]["run"]["id"]
        payload = self.action(action_id)["payload"]
        payload["shots"][0]["autoRetries"] = studio_actions.MAX_AUTO_RETRIES
        self.store.update_studio_action(action_id, payload=payload)
        self.fail_run(original)
        agent_service.maybe_refund_failed_run(main.agent_runs[original])
        await studio_actions.dispatch_plan(action_id)
        self.assertEqual(self.action(action_id)["status"], "partial")
        self.finish_run(original)
        reviews = []

        async def review(run, prompt):
            reviews.append(asyncio.current_task())
            return studio_media_review.Verdict(status="passed")

        with patch.object(studio_media_review, "inspect_run", side_effect=review):
            await studio_actions.dispatch_plan(action_id)
            await asyncio.sleep(0)
            self.assertEqual(len(reviews), 1)
            await asyncio.wait_for(reviews[0], timeout=5)
        await studio_actions.dispatch_running_plans()
        events = self.action(action_id)["payload"]["events"]
        self.assertEqual([event["type"] for event in events], ["all_succeeded"])
        delivery = ScriptedFunctionModel(["审阅通过，已交付。"])
        self.assertEqual(await self.run_director(delivery), 1)
        self.assertEqual(self.action(action_id)["status"], "completed")
        self.assertEqual(len(self.scheduler.tasks), 1)
        self.assertEqual(await self.run_director(delivery), 0)
