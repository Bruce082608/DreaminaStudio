"""Only the user's current, explicit choice may replace a delivered shot."""

import unittest
from unittest.mock import patch
from uuid import uuid4

from backend import main, studio_actions
from backend import test_director_paid_intent as intent
from backend import test_studio_actions as fixture
from backend.routes import studio_agent_routes


class DirectorTakeSelectionTest(fixture.StudioActionTestBase, unittest.TestCase):
    setUp = fixture.ActionApiTest.setUp
    tearDown = fixture.ActionApiTest.tearDown
    auth = staticmethod(fixture.ActionApiTest.auth)
    post_chat = fixture.ActionApiTest.post_chat
    conversation = "conv-take-selection"
    turn = 0
    send = intent.DirectorPaidIntentTest.send
    action = intent.DirectorPaidIntentTest.action
    assert_charges = intent.DirectorPaidIntentTest.assert_charges

    def prepare(self, shots=1):
        draft, = self.send("给我一版咖啡广告分镜", intent.plan(shots), mode="confirm")
        self.aid = draft["actionId"]
        self.path = f"/studio-agent/actions/{self.aid}"
        self.headers = self.auth(self.alice)
        self.first = self.trial(0)
        self.second = self.trial(0)
        self.assert_charges(2)

    def trial(self, index):
        path = f"{self.path}/shots/{index}/takes"
        quote = self.client.get(path + "/quote?kind=video", headers=self.headers).json()
        response = self.client.post(path, headers=self.headers, json={
            "kind": "video", "expectedCredits": quote["credits"], "nonce": uuid4().hex,
            "expectedUpdatedAt": quote["updatedAt"],
        })
        self.assertEqual(response.status_code, 200, response.text)
        rid = self.scheduler.tasks[-1].run_id
        self.finish_run(rid)
        return rid

    def tool(self, rid, number=1):
        return "select_shot_take", {"action_id": self.aid, "shot_number": number, "run_id": rid}

    def manual(self, rid):
        response = self.client.post(f"{self.path}/shots/0/takes/select", headers=self.headers,
                                    json={"runId": rid, "expectedUpdatedAt": self.action(self.aid)["updatedAt"]})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["shots"][0]["preferredRunId"], rid)

    def test_thanks_status_and_past_tense_do_not_change_an_already_delivered_version(self):
        self.prepare()
        for text in ("谢谢，我知道了。", "进度如何？", "第一镜昨天采用了第一版。", "我还没决定采用第二版。",
                     "先别采用第一镜第二版。", "采用第一镜第二版之前等我确认。"):
            with self.subTest(text=text):
                self.manual(self.first)
                before = self.action(self.aid)
                self.send(text, self.tool(self.second))
                self.assertEqual(self.action(self.aid), before)
        self.assert_charges(2)

    def test_explicit_selection_must_match_requested_shot_and_candidate(self):
        self.prepare(shots=2)
        self.trial(1)
        for text in ("请采用第二镜第一版", "请采用第一镜第二版", f"请采用第一镜视频 {self.second}",
                     "请采用第一镜第三版", "请采用第一镜第一版或第二版"):
            with self.subTest(text=text):
                self.manual(self.second)
                before = self.action(self.aid)
                self.send(text, self.tool(self.first))
                self.assertEqual(self.action(self.aid), before)
        self.assert_charges(3)

    def test_explicit_take_order_uses_the_numbering_on_the_card_and_does_not_replay_over_a_manual_choice(self):
        self.prepare()
        text, mid = "请采用第一镜第二版", str(uuid4())
        result, = self.send(text, self.tool(self.second), message_id=mid)
        self.assertEqual(result.get("selectedRunId"), self.second, result)
        self.manual(self.first)
        self.send(text, self.tool(self.second), message_id=mid)
        self.assertEqual(self.action(self.aid)["payload"]["shots"][0]["preferredRunId"], self.first)
        self.assert_charges(2)

    def test_exact_video_id_remains_selectable_in_this_conversation(self):
        self.prepare()
        result, = self.send(f"请采用第一镜视频 {self.second}", self.tool(self.second))
        self.assertEqual(result.get("selectedRunId"), self.second, result)
        self.assertEqual(self.action(self.aid)["status"], "completed")
        self.assert_charges(2)

    def test_selection_must_name_the_correct_plan_when_multiple_are_selectable(self):
        self.prepare()
        self.manual(self.first)
        fresh, = self.send("先给我一版公园分镜", intent.plan(), mode="confirm")
        original = self.action(self.aid)
        for text in ("请采用第一镜第二版", f"请采用方案 {fresh['actionId']} 第一镜第二版"):
            blocked, = self.send(text, self.tool(self.second))
            self.assertIn("error", blocked)
            self.assertEqual(self.action(self.aid), original)
        result, = self.send(f"请采用方案 {self.aid} 第一镜视频 {self.second}", self.tool(self.second))
        self.assertEqual(result.get("selectedRunId"), self.second, result)

    def test_another_browser_selection_during_model_preparation_wins(self):
        self.prepare()
        load = studio_agent_routes.load_history
        def manual(*args):
            self.manual(self.first)
            return load(*args)

        with patch.object(studio_agent_routes, "load_history", manual):
            result, = self.send("请采用第一镜第二版", self.tool(self.second))
        self.assertIn("error", result)
        self.assertEqual(self.action(self.aid)["payload"]["shots"][0]["preferredRunId"], self.first)
        self.assert_charges(2)

    def test_an_old_dismissed_proposal_does_not_block_the_only_current_plan(self):
        old, = self.send("先给我一版公园分镜", intent.plan(), mode="confirm")
        dismissed = self.client.post(f"/studio-agent/actions/{old['actionId']}/dismiss", headers=self.auth(self.alice))
        self.assertEqual(dismissed.status_code, 200)
        self.prepare()
        result, = self.send("请采用第一镜视频 2", self.tool(self.second))
        self.assertEqual(result.get("selectedRunId"), self.second, result)

    def test_a_revoked_login_cannot_change_the_selection_while_waiting_for_the_plan_lock(self):
        self.prepare()
        self.manual(self.first)
        old = self.action(self.aid)
        original = studio_actions.select_take
        async def revoke(*args, **kwargs):
            main.get_state_store().update_user_metadata(self.alice.id, increments=["tokenVersion"])
            return await original(*args, **kwargs)

        with patch.object(studio_actions, "select_take", side_effect=revoke) as late:
            self.send("请采用第一镜第二版", self.tool(self.second))
        late.assert_awaited_once()
        self.assertEqual(self.action(self.aid), old)

    def test_selection_cannot_repopulate_a_closed_conversation(self):
        self.prepare()
        original = studio_actions.select_take
        async def close(*args, **kwargs):
            main.get_state_store().delete_studio_conversation(conversation_id=self.conversation, user_id=self.alice.id)
            return await original(*args, **kwargs)

        with patch.object(studio_actions, "select_take", side_effect=close) as late:
            self.send("请采用第一镜第二版", self.tool(self.second))
        late.assert_awaited_once()
        payload = self.action(self.aid)["payload"]
        self.assertTrue(payload["historyScrubbed"])
        self.assertNotIn("preferredRunId", payload["shots"][0])

    def test_unique_current_plan_still_supports_edit_and_trial_after_a_superseded_draft(self):
        previous, = self.send("先给我一版街景分镜", intent.plan(), mode="confirm")
        current, = self.send("换一版咖啡馆分镜", intent.plan(), mode="confirm")
        self.assertEqual(self.action(previous["actionId"])["status"], "superseded")
        aid = current["actionId"]
        edit, = self.send("请调整第一镜", ("revise_plan_shot", {
            "action_id": aid, "shot_number": 1, "edit": {"prompt": "改为街角咖啡馆"},
        }), mode="confirm")
        self.assertEqual(edit.get("actionId"), aid, edit)
        trial, = self.send("请试拍第一镜", ("generate_shot_take", {
            "action_id": aid, "shot_number": 1, "kind": "video",
        }))
        self.assertTrue(trial.get("autoExecuted"), trial)
        self.assert_charges(1)

    def test_wrong_or_obsolete_plan_cannot_steal_a_selection(self):
        self.prepare()
        new, = self.send("先给我一版公园分镜", intent.plan(), mode="confirm")
        old = self.action(self.aid)
        result, = self.send(f"请采用方案 {new['actionId']} 第一镜第二版", self.tool(self.second))
        self.assertIn("error", result)
        self.assertEqual(self.action(self.aid), old)

    def test_current_take_cannot_be_selected_if_its_record_was_removed(self):
        self.prepare()
        self.manual(self.first)
        original = studio_actions.select_take
        async def delete_take(*args, **kwargs):
            self.assertTrue(main.get_state_store().delete_agent_run(self.second))
            return await original(*args, **kwargs)

        with patch.object(studio_actions, "select_take", side_effect=delete_take) as late:
            self.send("请采用第一镜第二版", self.tool(self.second))
        late.assert_awaited_once()
        self.assertEqual(self.action(self.aid)["payload"]["shots"][0]["preferredRunId"], self.first)
