"""Final director notices must refer to the same ordered takes as the plan card."""

import asyncio
import unittest
from unittest.mock import patch

from fastapi import HTTPException

from backend import agent_service, main, studio_actions, studio_agent, studio_media_review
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
