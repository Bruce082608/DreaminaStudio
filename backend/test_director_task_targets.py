"""An assistant may not replace the requested task with a convenient one."""
import asyncio
import unittest
from unittest.mock import patch

from backend import agent_service, main, run_retries, studio_actions
from backend import test_director_paid_intent as paid
from backend import test_studio_actions as fixture
from backend.routes import studio_agent_routes


class DirectorTaskTargetsTest(fixture.StudioActionTestBase, unittest.TestCase):
    setUp = fixture.ActionApiTest.setUp
    tearDown = fixture.ActionApiTest.tearDown
    auth = staticmethod(fixture.ActionApiTest.auth)
    post_chat = fixture.ActionApiTest.post_chat
    send = paid.DirectorPaidIntentTest.send
    action = paid.DirectorPaidIntentTest.action
    assert_charges = paid.DirectorPaidIntentTest.assert_charges
    conversation = "conv-task-targets"
    turn = 0

    def failed_video(self, prompt):
        body = studio_actions.build_shot_payload(fixture.shot(prompt=prompt)).model_dump(mode="json")
        response = self.client.post("/agent/runs", json=body, headers=self.auth(self.alice))
        self.assertEqual(response.status_code, 200, response.text)
        rid = response.json()["id"]
        main.agent_runs[rid].error = "post-tns check did not pass"
        self.finish_run(rid, "failed")
        agent_service.maybe_refund_failed_run(main.agent_runs[rid])
        return rid

    def enable(self, text, target):
        result, = self.send(text, ("set_run_auto_retry", {"run_id": target, "enabled": True}))
        asyncio.run(run_retries.dispatch_ready_retries())
        return result

    def assert_blocked(self, text, target):
        result = self.enable(text, target)
        self.assertEqual(self.balance(self.alice), 500)
        self.assertIn("error", result)
        self.assertIsNone(main.get_state_store().get_agent_run_retry(target))
        self.assert_charges(2)

    def test_named_video_must_match_the_requested_id(self):
        old, new = self.failed_video("咖啡"), self.failed_video("抹茶")
        self.assert_blocked(f"任务 {new}，请开启自动重试", old)
        self.assert_blocked(f"任务 {old} 和 {new}，请开启自动重试", old)
        self.assertEqual(self.enable(f"任务 {old}，请开启自动重试", old)["id"], old)
        self.assert_charges(3)
        self.assertEqual(main.agent_runs[self.scheduler.tasks[-1].run_id].idea, "咖啡")

    def test_an_ambiguous_video_needs_confirmation_and_latest_means_latest(self):
        old, new = self.failed_video("咖啡"), self.failed_video("抹茶")
        self.assert_blocked("请开启这条视频的自动重试", old)
        self.assert_blocked("请开启最新视频的自动重试", old)
        self.assertEqual(self.enable("请开启最新视频的自动重试", new)["id"], new)
        self.assert_charges(3)
        self.assertEqual(main.agent_runs[self.scheduler.tasks[-1].run_id].idea, "抹茶")

    def test_deleting_newest_during_history_loading_cannot_resolve_an_ambiguous_video(self):
        old, new = self.failed_video("咖啡"), self.failed_video("抹茶")
        load = studio_agent_routes.load_history

        def remove_newest(*args):
            response = self.client.delete(f"/agent/runs/{new}", headers=self.auth(self.alice))
            self.assertEqual(response.status_code, 204, response.text)
            return load(*args)

        with patch.object(studio_agent_routes, "load_history", remove_newest):
            self.assert_blocked("请开启这条视频的自动重试", old)

    def test_same_conversation_does_not_authorize_a_different_plan(self):
        old, = self.send("请拍一条咖啡广告视频", paid.single())
        self.send("停止自动重试", paid.single())
        new, = self.send("新任务：请拍一条抹茶广告视频", paid.single(prompt="抹茶广告"))
        self.send("停止自动重试", paid.single())
        tool = "set_plan_autopilot", {"action_id": old["actionId"], "enabled": True}
        for text in (f"方案 {new['actionId']}，请开启自动重试", "请恢复自动重试"):
            self.send(text, tool)
            self.assertFalse(studio_actions.autopilot_enabled(self.action(old["actionId"])["payload"]))
        self.send(f"方案 {old['actionId']}，请开启自动重试", tool)
        self.assertTrue(studio_actions.autopilot_enabled(self.action(old["actionId"])["payload"]))
        self.assertFalse(studio_actions.autopilot_enabled(self.action(new["actionId"])["payload"]))

    def test_an_edit_after_the_request_cannot_change_what_is_purchased_as_a_trial(self):
        draft, = self.send("请给我一版咖啡广告分镜", paid.plan(), mode="confirm")
        aid = draft["actionId"]
        load = studio_agent_routes.load_history

        def edit(*args):
            response = self.client.post(
                f"/studio-agent/actions/{aid}/shots/0/edit", headers=self.auth(self.alice),
                json={"prompt": "另一个页面的拍摄内容", "expectedUpdatedAt": self.action(aid)["updatedAt"]},
            )
            self.assertEqual(response.status_code, 200, response.text)
            return load(*args)

        tool = "generate_shot_take", {"action_id": aid, "shot_number": 1, "kind": "video"}
        with patch.object(studio_agent_routes, "load_history", edit):
            self.send("请试拍第一镜", tool)
        self.assertEqual(self.balance(self.alice), 500)
        self.assert_charges(0)
        self.assertEqual(self.action(aid)["payload"]["shots"][0]["request"]["idea"], "另一个页面的拍摄内容")
        self.send("请试拍第一镜", tool)
        self.assert_charges(1)
