"""Final director notices must refer to the same ordered takes as the plan card."""

import asyncio
import unittest
from unittest.mock import patch

from backend import agent_service, main, studio_actions, studio_media_review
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
