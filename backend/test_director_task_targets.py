"""An assistant may not replace the requested task with a convenient one."""
import asyncio
import unittest
from unittest.mock import patch

from backend import agent_service, main, run_retries, studio_actions, studio_agent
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

    def stop_while_busy(self, text, user=None, status=200):
        body = paid.chat_body(self.conversation, [paid.user_message(text, "named-stop")])
        studio_agent.active_conversations.add(self.conversation)
        try:
            with patch.object(studio_agent, "build_model", side_effect=AssertionError("no model for an exact stop")):
                response = self.client.post("/studio-agent/chat", json=body, headers=self.auth(user or self.alice))
        finally:
            studio_agent.active_conversations.discard(self.conversation)
        self.assertEqual(response.status_code, status, response.text)
        return response.text

    def test_named_workspace_stop_bypasses_busy_director_and_preserves_siblings(self):
        first, second = self.failed_video("咖啡"), self.failed_video("抹茶")
        for rid in (first, second):
            run_retries.set_enabled(rid, self.alice, True)
        self.stop_while_busy(f"请停止任务 {first} 的自动重试。", self.bob, 404)
        self.assertTrue(main.get_state_store().get_agent_run_retry(first)["enabled"])
        self.assertIn("已停止", self.stop_while_busy(f"请停止任务 {first} 的自动重试。"))
        self.assertFalse(main.get_state_store().get_agent_run_retry(first)["enabled"])
        self.assertTrue(main.get_state_store().get_agent_run_retry(second)["enabled"])
        asyncio.run(run_retries.dispatch_ready_retries())
        self.assert_charges(3)
        self.assertEqual(main.agent_runs[self.scheduler.tasks[-1].run_id].idea, "抹茶")

    def test_named_stop_cannot_be_redirected_to_a_different_task_or_an_entire_conversation(self):
        requested, wrong = self.failed_video("咖啡"), self.failed_video("抹茶")
        for rid in (requested, wrong):
            run_retries.set_enabled(rid, self.alice, True)
        plan, = self.send("新任务，请拍一条海边的广告视频", paid.single())
        message = f"只针对任务 {requested}，请停止自动重试，其他照常。"
        self.send(message, ("set_run_auto_retry", {"run_id": wrong, "enabled": False}))
        self.assertTrue(main.get_state_store().get_agent_run_retry(wrong)["enabled"])
        self.send(message, ("set_plan_autopilot", {"stop_all_in_conversation": True, "enabled": False}))
        self.assertTrue(studio_actions.autopilot_enabled(self.action(plan["actionId"])["payload"]))
        self.send(message, ("set_run_auto_retry", {"run_id": requested, "enabled": False}))
        self.assertFalse(main.get_state_store().get_agent_run_retry(requested)["enabled"])

    def test_a_request_not_to_stop_does_not_authorize_stopping_or_starting_a_retry(self):
        rid = self.failed_video("咖啡")
        run_retries.set_enabled(rid, self.alice, True)
        tool = "set_run_auto_retry", {"run_id": rid, "enabled": False}
        self.send(f"任务 {rid}，请不要停止自动重试。", tool)
        self.assertTrue(main.get_state_store().get_agent_run_retry(rid)["enabled"])
        self.send(f"任务 {rid}，请不要自动重试。", tool)
        self.assertFalse(main.get_state_store().get_agent_run_retry(rid)["enabled"])
        self.send(f"任务 {rid}，请不要停止自动重试。", ("set_run_auto_retry", {"run_id": rid, "enabled": True}))
        self.assertFalse(main.get_state_store().get_agent_run_retry(rid)["enabled"])

    def test_named_plan_stop_checks_owner_and_conversation_and_ignores_questions(self):
        first, = self.send("请拍一条咖啡广告视频", paid.single())
        second, = self.send("新任务，请拍一条抹茶广告视频", paid.single(prompt="抹茶广告"))
        aid = first["actionId"]
        self.send(f"请停止方案 {aid} 的自动跟进？", ("set_plan_autopilot", {"action_id": aid, "enabled": False}))
        self.stop_while_busy(f"请停止方案 {aid} 的自动跟进", self.bob, 404)
        other = studio_actions.propose_plan(self.alice, "conv-other-scope", "另一个会话", "", [fixture.shot()])
        self.stop_while_busy(f"请关闭方案 {other['actionId']} 的自动重试", status=404)
        self.assertTrue(studio_actions.autopilot_enabled(self.action(aid)["payload"]))
        self.assertIn("已停止", self.stop_while_busy(f"方案 {aid}，请关闭自动跟进"))
        self.assertFalse(studio_actions.autopilot_enabled(self.action(aid)["payload"]))
        self.assertTrue(studio_actions.autopilot_enabled(self.action(second["actionId"])["payload"]))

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
