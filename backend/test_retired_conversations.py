"""A stale tab must never restore or pay for an intentionally deleted chat."""
import asyncio
import sqlite3
import unittest
from unittest.mock import patch
from uuid import uuid4

from backend import app_config, main, studio_actions, studio_conversations
from backend import test_director_paid_intent as paid
from backend import test_studio_actions as fixture
from backend.test_studio_agent import ScriptedModel, chat_body, user_message
from backend.test_studio_followup import FollowUpTestBase, ScriptedFunctionModel


class RetiredConversationsTest(fixture.StudioActionTestBase, unittest.TestCase):
    setUp = fixture.ActionApiTest.setUp
    tearDown = fixture.ActionApiTest.tearDown
    auth = staticmethod(fixture.ActionApiTest.auth)
    post_chat = fixture.ActionApiTest.post_chat
    send = paid.DirectorPaidIntentTest.send
    assert_charges = paid.DirectorPaidIntentTest.assert_charges
    conversation = "conv-retired"
    turn = 0
    text = "请生成一条咖啡广告视频"

    def post(self, message_id, step, *, owner=None):
        script = ScriptedModel([step, "已处理。"])
        body = chat_body(self.conversation, [user_message(self.text, message_id)])
        response = self.post_chat(owner or self.alice, {**body, "executionMode": "auto"}, script)
        return response, len(script.seen_messages)

    def assert_retired(self, message_id, step, *, charges=1):
        response, calls = self.post(message_id, step)
        self.assertEqual(self.balance(self.alice), 500 - charges * 10)
        self.assert_charges(charges)
        self.assertEqual(response.status_code, 409)
        self.assertIn("新建对话", response.json()["detail"])
        self.assertEqual(calls, 0)
        self.assertIsNone(main.get_state_store().get_studio_conversation(self.conversation))

    def complete(self, message_id, step):
        result, = self.send(self.text, step, message_id=message_id)
        run_id = self.scheduler.tasks[0].run_id
        self.finish_run(run_id)
        asyncio.run(studio_actions.dispatch_running_plans())
        asyncio.run(FollowUpTestBase.run_director(self, ScriptedFunctionModel(["视频交付完成。"])))
        action = main.get_state_store().get_studio_action(result["actionId"])
        self.assertEqual(action["status"], "completed")
        return run_id

    def delete(self, url):
        response = self.client.delete(url, headers=self.auth(self.alice))
        self.assertIn(response.status_code, [200, 204], response.text)

    def test_deleting_chat_then_its_last_run_cannot_reopen_a_paid_plan_after_restart(self):
        message = str(uuid4())
        run_id = self.complete(message, paid.plan())
        self.delete(f"/studio-agent/conversations/{self.conversation}")
        self.delete(f"/agent/runs/{run_id}")
        with patch.object(app_config, "_state_store_cache", None):
            self.assert_retired(message, paid.plan())
            self.assert_retired(str(uuid4()), paid.plan())
            with main.get_state_store().connection() as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM studio_director_receipts").fetchone()[0], 0)
                row, = db.execute("SELECT * FROM retired_studio_conversations").fetchall()
                self.assertEqual(row.keys(), ["digest"])
                self.assertEqual(len(row["digest"]), 32)

    def test_run_first_and_single_shot_cannot_resurrect_history_or_reinvoke_the_model(self):
        message = str(uuid4())
        run_id = self.complete(message, paid.single())
        self.delete(f"/agent/runs/{run_id}")
        self.delete(f"/studio-agent/conversations/{self.conversation}")
        self.assert_retired(message, paid.single())

    def test_pruning_an_old_conversation_only_retires_the_owners_identifier(self):
        store = main.get_state_store()
        for cid in (self.conversation, "conv-keep"):
            store.create_studio_conversation(conversation_id=cid, user_id=self.alice.id, title="标题")
        with store.transaction() as db:
            db.execute("UPDATE studio_agent_conversations SET updated_at=1 WHERE id=?", (self.conversation,))
        self.assertEqual(asyncio.run(studio_conversations.prune_conversations(self.alice, keep=1)), 1)
        self.assert_retired(str(uuid4()), paid.single(), charges=0)
        response, calls = self.post(str(uuid4()), paid.single(), owner=self.bob)
        self.assertEqual(response.status_code, 200)
        self.assertGreater(calls, 0)
        self.assertEqual(self.balance(self.bob), 490)
        self.assertEqual(self.balance(self.alice), 500)
        self.conversation = "conv-fresh"
        self.send(self.text, paid.single())
        self.assertEqual(self.balance(self.alice), 490)

    def test_deletion_between_options_lookup_and_save_stops_before_inference(self):
        store = main.get_state_store()
        store.create_studio_conversation(conversation_id=self.conversation, user_id=self.alice.id, title="旧对话")
        original = store.set_studio_conversation_options

        def delete_before_save(**kwargs):
            self.assertTrue(store.delete_studio_conversation(conversation_id=self.conversation, user_id=self.alice.id))
            return original(**kwargs)

        with patch.object(store, "set_studio_conversation_options", delete_before_save):
            self.assert_retired(str(uuid4()), paid.plan(), charges=0)

    def test_stale_empty_lookup_cannot_bypass_the_transaction_check(self):
        store = main.get_state_store()
        store.create_studio_conversation(conversation_id=self.conversation, user_id=self.alice.id, title="旧对话")
        self.delete(f"/studio-agent/conversations/{self.conversation}")
        with patch.object(store, "get_studio_conversation", return_value=None):
            self.assert_retired(str(uuid4()), paid.single(), charges=0)
        self.assertIsNone(store.get_studio_conversation(self.conversation))

    def test_upgrade_only_retires_scrubbed_conversations_that_no_longer_exist(self):
        store = main.get_state_store()
        store.create_studio_conversation(conversation_id="conv-live", user_id=self.alice.id, title="保留")
        for cid in (self.conversation, "conv-live", "conv-unknown"):
            store.create_studio_action(
                action_id=f"action-{cid}", user_id=self.alice.id, conversation_id=cid,
                kind="plan", status="completed", payload={"historyScrubbed": cid != "conv-unknown"},
            )
        with store.transaction() as db:
            db.execute("ALTER TABLE retired_studio_conversations RENAME TO unused_before_migration")
        with patch.object(app_config, "_state_store_cache", None):
            self.assert_retired(str(uuid4()), paid.single(), charges=0)
            upgraded = main.get_state_store()
            with upgraded.connection() as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM retired_studio_conversations").fetchone()[0], 1)
            self.assertEqual(upgraded.get_studio_conversation("conv-live")["title"], "保留")
            self.conversation = "conv-unknown"
            self.send(self.text, paid.single())
            self.assert_charges(1)

    def test_failed_retirement_rolls_back_deletion_and_preserves_replay(self):
        message = str(uuid4())
        self.complete(message, paid.plan())
        store = main.get_state_store()
        with store.transaction() as db:
            db.execute("""CREATE TRIGGER interrupt_retirement BEFORE INSERT ON retired_studio_conversations
                          BEGIN SELECT RAISE(ABORT, 'injected storage fault'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            store.delete_studio_conversation(conversation_id=self.conversation, user_id=self.alice.id)
        self.assertIsNotNone(store.get_studio_conversation(self.conversation))
        response, calls = self.post(message, paid.plan())
        self.assertEqual((response.status_code, calls), (200, 0))
        self.assert_charges(1)
