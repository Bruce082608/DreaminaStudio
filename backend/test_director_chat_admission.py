"""Model selection and history loading must not let an old tab override another chat."""
import asyncio
import unittest
from unittest.mock import patch
from uuid import uuid4

from backend import main, studio_actions, studio_agent
from backend import test_director_paid_intent as paid
from backend import test_studio_actions as fixture
from backend.test_studio_agent import ScriptedModel, chat_body, stream_events, user_message


class DirectorChatAdmissionTest(fixture.StudioActionTestBase, unittest.TestCase):
    setUp = fixture.ActionApiTest.setUp
    tearDown = fixture.ActionApiTest.tearDown
    auth = staticmethod(fixture.ActionApiTest.auth)
    post_chat = fixture.ActionApiTest.post_chat
    before_commit = paid.DirectorPaidIntentTest.before_commit
    assert_charges = paid.DirectorPaidIntentTest.assert_charges
    send = paid.DirectorPaidIntentTest.send
    submit = paid.DirectorPaidIntentTest.submit
    settled_plan_for_retry = paid.DirectorPaidIntentTest.settled_plan_for_retry
    change_to_confirm = paid.DirectorPaidIntentTest.change_to_confirm
    turn = 0
    conversation = "conv-chat-admission"

    def post(self, text, script, **options):
        body = chat_body(self.conversation, [user_message(text, str(uuid4()))])
        return self.post_chat(self.alice, {**body, **options}, script)

    def prime_auto(self):
        response = self.post("你好", ScriptedModel(["收到。"]), executionMode="auto")
        self.assertEqual(response.status_code, 200)
        store = main.get_state_store()
        self.assertEqual(store.get_studio_conversation(self.conversation)["executionMode"], "auto")
        return store

    def request_video(self, **options):
        script = ScriptedModel([paid.single(), "收到。"])
        response = self.post("请拍一条咖啡广告视频", script, **options)
        self.assertEqual(self.balance(self.alice), 500)
        self.assert_charges(0)
        return response, script

    def assert_stale(self):
        response, script = self.request_video(executionMode="auto")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(len(script.seen_messages), 0)
        self.assertNotIn(self.conversation, studio_agent.active_conversations)

    def test_omitted_mode_cannot_inherit_auto_from_a_different_client(self):
        store = self.prime_auto()
        response, script = self.request_video()
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(studio_agent.AUTO_EXECUTION_INSTRUCTIONS, script.seen_instructions[0])
        self.assertEqual(store.get_studio_conversation(self.conversation)["executionMode"], "confirm")

    def test_switch_to_confirm_during_loading_cannot_be_overwritten_by_a_late_request(self):
        store = self.prime_auto()
        original = store.set_studio_conversation_options

        def switch(**kwargs):
            original(user_id=self.alice.id, conversation_id=self.conversation,
                     reasoning_effort="high", execution_mode="confirm")
            return original(**kwargs)

        with patch.object(store, "set_studio_conversation_options", switch):
            self.assert_stale()
        self.assertEqual(store.get_studio_conversation(self.conversation)["executionMode"], "confirm")
        # A fresh, explicit switch is still allowed.
        response = self.post("请拍一条咖啡广告视频", ScriptedModel([paid.single(), "收到。"]), executionMode="auto")
        self.assertEqual(response.status_code, 200)
        self.assert_charges(1)

    def append_correction(self):
        main.get_state_store().append_studio_conversation_messages(
            conversation_id=self.conversation, user_id=self.alice.id,
            messages=[{"kind": "request", "parts": [{"part_kind": "user-prompt", "content": "先别生成。"}]}],
        )

    def test_newer_history_during_loading_stops_before_model_inference(self):
        store = self.prime_auto()
        original = store.set_studio_conversation_options

        def update(**kwargs):
            self.append_correction()
            return original(**kwargs)

        with patch.object(store, "set_studio_conversation_options", update):
            self.assert_stale()
        self.assertIn("先别生成", store.get_studio_conversation(self.conversation)["messages"])

    def test_newer_history_during_generation_admission_keeps_the_order(self):
        # A later message no longer revokes a request that is being submitted.
        store = self.prime_auto()
        with self.before_commit(self.append_correction):
            response = self.post("请拍一条咖啡广告视频", ScriptedModel([paid.single(), "收到。"]), executionMode="auto")
        self.assertEqual(response.status_code, 200)
        self.assertIn("先别生成", store.get_studio_conversation(self.conversation)["messages"])
        self.assertEqual(len(store.list_studio_actions(user_id=self.alice.id)), 1)
        self.assertEqual(self.balance(self.alice), 490)
        self.assert_charges(1)

    def test_racing_first_message_cannot_overwrite_another_tabs_confirmation_mode(self):
        store = main.get_state_store()
        original = store.create_studio_conversation

        def create(**kwargs):
            original(**kwargs)
            store.set_studio_conversation_options(user_id=self.alice.id, conversation_id=self.conversation,
                                                  reasoning_effort="high", execution_mode="confirm")
            return original(**kwargs)

        with patch.object(store, "create_studio_conversation", create):
            self.assert_stale()
        self.assertEqual(store.get_studio_conversation(self.conversation)["executionMode"], "confirm")

    def replay_second_retry(self, message_id):
        script = ScriptedModel(["不应再次推理。"])
        result = self.submit("请重试第二镜", message_id, script)
        self.assertEqual(len(script.seen_messages), 0)
        reply = "".join(e["delta"] for e in stream_events(result) if e["type"] == "text-delta")
        self.assertNotIn(self.scheduler.tasks[0].run_id, reply)
        self.assertNotIn(self.scheduler.tasks[1].run_id, reply)
        return reply

    def test_waiting_retry_resend_follows_the_actual_second_shot(self):
        _, second = self.settled_plan_for_retry(both_failed=True)
        original = str(uuid4())
        with patch.object(studio_actions, "dispatch_plan", return_value=None):
            staged, = self.send("请重试第二镜", second, message_id=original)
        self.assertFalse(staged["submitted"])
        for _ in range(2):
            reply = self.replay_second_retry(original)
            self.assertIn("第 2 镜", reply)
            self.assertIn("等待提交", reply)
        self.assert_charges(2)
        asyncio.run(studio_actions.dispatch_running_plans())
        self.assert_charges(3)
        for _ in range(2):
            self.assertIn(self.scheduler.tasks[2].run_id, self.replay_second_retry(original))
        self.assert_charges(3)

    def test_failed_admission_is_not_a_success_receipt_or_a_permanent_block_on_new_consent(self):
        _, second = self.settled_plan_for_retry(both_failed=True)
        original = str(uuid4())
        with self.before_commit(self.change_to_confirm):
            denied, = self.send("请重试第二镜", second, message_id=original)
        self.assertFalse(denied["submitted"])
        reply = self.replay_second_retry(original)
        self.assertIn("未提交", reply)
        self.assertNotIn("已受理", reply)
        self.assert_charges(2)
        accepted, = self.send("请重试第二镜", second, message_id=str(uuid4()))
        self.assertTrue(accepted.get("submitted"), accepted)
        self.assert_charges(3)
        self.assertIn("未提交", self.replay_second_retry(original))
        self.assert_charges(3)
