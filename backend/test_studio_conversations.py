"""AI 导演 conversation retention: only the newest conversations are kept."""
import asyncio
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import app_config, history_service, main, studio_actions, studio_agent, studio_conversations
from backend.routes import studio_agent_routes
from backend.test_studio_agent import IsolatedDataMixin, ScriptedModel, chat_body, user_message


class ConversationRetentionTest(IsolatedDataMixin, unittest.TestCase):
    def setUp(self):
        self.start_isolated_data()
        self.api_patches = [
            patch.object(app_config, "STUDIO_AGENT_ENABLED", True),
            patch.object(app_config, "DEEPSEEK_API_KEY", "sk-test"),
        ]
        for active_patch in self.api_patches:
            active_patch.start()
        studio_agent.active_conversations.clear()
        self.client = TestClient(main.app)
        self.alice = self.add_user("keep-alice", "keep-alice@example.com", balance=50)
        self.bob = self.add_user("keep-bob", "keep-bob@example.com", balance=50)
        self.store = main.get_state_store()

    def tearDown(self):
        self.client.close()
        studio_agent.active_conversations.clear()
        for active_patch in reversed(self.api_patches):
            active_patch.stop()
        self.stop_isolated_data()

    def auth(self, user):
        return {"Authorization": f"Bearer {main.create_auth_token(user.email)}"}

    def add_conversation(self, conversation_id, user, minutes_ago):
        self.store.create_studio_conversation(conversation_id=conversation_id, user_id=user.id, title=conversation_id)
        with self.store.transaction() as connection:
            connection.execute(
                "UPDATE studio_agent_conversations SET updated_at = ? WHERE id = ?",
                (time.time() - minutes_ago * 60, conversation_id),
            )

    def add_plan(self, action_id, user, conversation_id, status, *, autopilot=False):
        self.store.create_studio_action(
            action_id=action_id, user_id=user.id, conversation_id=conversation_id, kind=studio_actions.KIND_PLAN,
            status=status, payload={"title": action_id, "shots": [], "autopilot": {"enabled": autopilot}},
        )

    def conversation_ids(self, user):
        return [item["id"] for item in self.store.list_studio_conversations(user_id=user.id, limit=None)]

    def chat(self, user, conversation_id):
        with patch.object(studio_agent, "build_model", lambda: ScriptedModel(["好"]).model()):
            response = self.client.post(
                "/studio-agent/chat", json=chat_body(conversation_id, [user_message("拍个短片")]), headers=self.auth(user),
            )
        self.assertEqual(response.status_code, 200, response.text)

    def test_twenty_conversations_are_kept_by_default(self):
        self.assertEqual(app_config.STUDIO_AGENT_MAX_CONVERSATIONS, 20)
        for index in range(21):
            self.add_conversation(f"conv-{index:02d}", self.alice, minutes_ago=100 - index)

        self.chat(self.alice, "conv-new")

        kept = self.conversation_ids(self.alice)
        self.assertEqual(len(kept), 20)
        self.assertEqual(kept[0], "conv-new")
        self.assertNotIn("conv-00", kept)
        self.assertNotIn("conv-01", kept)

    def test_new_conversation_deletes_the_oldest_and_closes_their_plans(self):
        for index, minutes in enumerate([50, 40, 30, 20], start=1):
            self.add_conversation(f"conv-old-{index}", self.alice, minutes_ago=minutes)
        self.add_conversation("conv-bob", self.bob, minutes_ago=500)
        self.add_plan("act-waiting", self.alice, "conv-old-1", studio_actions.STATUS_PENDING)
        self.add_plan("act-paused", self.alice, "conv-old-2", studio_actions.STATUS_PARTIAL, autopilot=True)
        self.add_plan("act-done", self.alice, "conv-old-2", studio_actions.STATUS_COMPLETED)

        with patch.object(app_config, "STUDIO_AGENT_MAX_CONVERSATIONS", 3):
            self.chat(self.alice, "conv-old-3")  # continuing a conversation keeps everything
            self.assertEqual(len(self.conversation_ids(self.alice)), 4)
            self.chat(self.alice, "conv-new")

        self.assertEqual(self.conversation_ids(self.alice), ["conv-new", "conv-old-3", "conv-old-4"])
        self.assertEqual(self.conversation_ids(self.bob), ["conv-bob"])
        self.assertEqual(self.store.get_studio_action("act-waiting")["status"], studio_actions.STATUS_DISMISSED)
        paused = self.store.get_studio_action("act-paused")
        self.assertEqual(paused["status"], studio_actions.STATUS_PARTIAL)
        self.assertFalse(studio_actions.autopilot_enabled(paused["payload"]))
        # Finished plans stay, so the workspace history keeps grouping their runs.
        self.assertEqual(self.store.get_studio_action("act-done")["status"], studio_actions.STATUS_COMPLETED)

    def test_busy_conversations_wait_until_they_are_idle(self):
        self.add_conversation("conv-generating", self.alice, minutes_ago=30)
        self.add_conversation("conv-replying", self.alice, minutes_ago=20)
        self.add_conversation("conv-recent", self.alice, minutes_ago=10)
        self.add_plan("act-generating", self.alice, "conv-generating", studio_actions.STATUS_RUNNING)
        studio_agent.active_conversations.add("conv-replying")

        with patch.object(app_config, "STUDIO_AGENT_MAX_CONVERSATIONS", 2):
            self.chat(self.alice, "conv-new")
            self.assertEqual(len(self.conversation_ids(self.alice)), 4)

            studio_agent.active_conversations.discard("conv-replying")
            self.store.update_studio_action("act-generating", status=studio_actions.STATUS_COMPLETED)
            removed = asyncio.run(studio_conversations.prune_all_conversations())

        self.assertEqual(removed, 2)
        self.assertEqual(self.conversation_ids(self.alice), ["conv-new", "conv-recent"])

    def test_startup_sweep_trims_every_user(self):
        for user in (self.alice, self.bob):
            for index in range(4):
                self.add_conversation(f"conv-{user.id}-{index}", user, minutes_ago=10 - index)

        with patch.object(app_config, "STUDIO_AGENT_MAX_CONVERSATIONS", 2):
            asyncio.run(studio_conversations.startup_sweep())

        self.assertEqual(self.conversation_ids(self.alice), ["conv-keep-alice-3", "conv-keep-alice-2"])
        self.assertEqual(self.conversation_ids(self.bob), ["conv-keep-bob-3", "conv-keep-bob-2"])

    def test_deleting_a_conversation_dismisses_its_waiting_proposals(self):
        self.chat(self.alice, "conv-delete")
        self.add_plan("act-proposed", self.alice, "conv-delete", studio_actions.STATUS_PENDING)

        response = self.client.delete("/studio-agent/conversations/conv-delete", headers=self.auth(self.alice))

        self.assertEqual(response.status_code, 200, response.text)
        self.assertIsNone(self.store.get_studio_conversation("conv-delete"))
        self.assertEqual(self.store.get_studio_action("act-proposed")["status"], studio_actions.STATUS_DISMISSED)

    def test_conversation_name_and_pin_are_owned_and_survive_retention(self):
        self.add_conversation("conv-old", self.alice, minutes_ago=90)
        self.add_conversation("conv-newer", self.alice, minutes_ago=60)
        path = "/studio-agent/conversations/conv-old"
        self.assertEqual(self.client.patch(path, json={"pinned": True}, headers=self.auth(self.bob)).status_code, 404)
        self.assertEqual(self.client.patch(path, json={"title": "  "}, headers=self.auth(self.alice)).status_code, 422)

        response = self.client.patch(path, json={"title": " 新对话 ", "pinned": True}, headers=self.auth(self.alice))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["title"], "新对话")
        self.assertGreater(response.json()["pinnedAt"], 0)
        self.assertEqual(self.conversation_ids(self.alice), ["conv-old", "conv-newer"])

        with patch.object(app_config, "STUDIO_AGENT_MAX_CONVERSATIONS", 1):
            self.chat(self.alice, "conv-newest")
        self.assertEqual(self.conversation_ids(self.alice), ["conv-old", "conv-newest"])
        self.chat(self.alice, "conv-old")
        self.assertEqual(self.client.get(path + "?limit=50", headers=self.auth(self.alice)).json()["title"], "新对话")

        response = self.client.patch(path, json={"pinned": False}, headers=self.auth(self.alice))
        self.assertIsNone(response.json()["pinnedAt"])
        self.assertEqual(self.client.delete(path, headers=self.auth(self.alice)).status_code, 200)
        self.assertEqual(self.conversation_ids(self.alice), ["conv-newest"])

    def test_conversations_are_filed_in_the_users_own_folders(self):
        self.add_conversation("conv-film", self.alice, minutes_ago=5)
        path = "/studio-agent/conversations/conv-film"
        key = history_service.create_folder(self.alice, "短剧")["key"]
        foreign = history_service.create_folder(self.bob, "别人的")["key"]

        def listed():
            row = self.client.get("/studio-agent/conversations", headers=self.auth(self.alice)).json()[0]
            return row["folderKey"], row["folderName"]

        self.assertEqual(listed(), ("folder:unfiled", None))
        for missing in (foreign, "folder:none", "conversation:conv-film"):
            self.assertEqual(self.client.patch(path, json={"folderKey": missing}, headers=self.auth(self.alice)).status_code, 404)
        self.assertEqual(self.client.patch(path, json={"folderKey": key}, headers=self.auth(self.bob)).status_code, 404)
        response = self.client.patch(path, json={"folderKey": key}, headers=self.auth(self.alice))
        self.assertEqual((response.status_code, response.json()["folderName"]), (200, "短剧"))
        # Other changes and new messages leave it where it is.
        self.assertNotIn("folderKey", self.client.patch(path, json={"pinned": True}, headers=self.auth(self.alice)).json())
        self.chat(self.alice, "conv-film")
        self.assertEqual(listed(), (key, "短剧"))

        history_service.delete_folder(self.alice, key)
        self.assertEqual(listed(), ("folder:unfiled", None))
        again = history_service.create_folder(self.alice, "广告")["key"]
        self.client.patch(path, json={"folderKey": again}, headers=self.auth(self.alice))
        self.client.patch(path, json={"folderKey": "folder:unfiled"}, headers=self.auth(self.alice))
        self.assertEqual(listed(), ("folder:unfiled", None))


if __name__ == "__main__":
    unittest.main()
