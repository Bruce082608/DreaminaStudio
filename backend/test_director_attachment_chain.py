"""Exercise ordered attachments through the upload, chat and approval APIs."""

import unittest
from uuid import uuid4

from backend import agent_service, main
from backend import test_director_paid_intent as intent
from backend import test_director_take_intent as takes
from backend import test_studio_actions as fixture
from backend import test_studio_director_autonomy as autonomy
from backend.test_studio_agent import ScriptedModel, chat_body, user_message


def video(ids):
    return intent.single(task_type="multimodal2video", image_ids=ids)


def split(ids):
    tool, args = intent.plan(len(ids), task_type="image2video")
    for shot, ref in zip(args["shots"], ids):
        shot["image_ids"] = [ref]
    return tool, args


class DirectorAttachmentChainTest(fixture.StudioActionTestBase, unittest.TestCase):
    setUp = fixture.ActionApiTest.setUp
    tearDown = fixture.ActionApiTest.tearDown
    auth = staticmethod(fixture.ActionApiTest.auth)
    post_chat = fixture.ActionApiTest.post_chat
    conversation = "conv-director-attachments"
    turn = 0
    send = intent.DirectorPaidIntentTest.send
    action = intent.DirectorPaidIntentTest.action
    restart = intent.DirectorPaidIntentTest.restart
    assert_charges = intent.DirectorPaidIntentTest.assert_charges
    trial = takes.DirectorTakeSelectionTest.trial
    manual = takes.DirectorTakeSelectionTest.manual

    def photo(self, data):
        response = self.client.post("/agent/uploads", headers=self.auth(self.alice),
                                    files={"image": ("coffee.png", data, "image/png")})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["id"]

    def upload(self):
        ids = [self.photo(autonomy.TINY_PNG), self.photo(autonomy.BLUE_PNG)]
        self.assertNotEqual(*ids)
        return ids

    def clarify(self, ids, text="请用附图制作广告"):
        self.send(text, ("ask_clarification", {
            "question": "选哪种？", "options": [{"label": "海报"}, {"label": "视频"}],
        }), mode="confirm", refs=ids, message_id=str(uuid4()))
        self.assert_charges(0)

    def assert_inputs(self, ids):
        self.assert_charges(len(ids))
        self.assertEqual([main.agent_runs[t.run_id].imageIds for t in self.scheduler.tasks], ids)

    def test_shot_specific_inputs_cannot_be_interchanged_before_charging(self):
        ids = self.upload()
        text = "请生成两镜咖啡广告，第一镜只用图1，第二镜只用图2"
        bad, good = self.send(text, split(ids[::-1]), split(ids), refs=ids)
        self.assert_inputs([[ids[0]], [ids[1]]])
        self.assertIn("error", bad)
        self.assertTrue(good["autoExecuted"])

    def test_clarification_keeps_per_shot_image_assignments(self):
        ids = self.upload()
        self.clarify(ids, "请生成两镜咖啡广告，第一镜只用第一张图，第二镜只用第二张图")
        bad, good = self.send("视频", split(ids[::-1]), split(ids))
        self.assert_inputs([[ids[0]], [ids[1]]])
        self.assertIn("error", bad)
        self.assertTrue(good["autoExecuted"])

    def test_direct_first_and_last_frames_do_not_get_the_generated_frame_exception(self):
        ids = self.upload()
        message = {**user_message("按附件顺序生成一条咖啡视频"), "metadata": {"referenceIds": ids}}
        body = {**chat_body(self.conversation, [message]), "executionMode": "auto", "videoMode": "frames2video"}
        tools = [intent.plan(task_type="frames2video", model="seedance2.0_vip", ratio="", image_ids=keys)
                 for keys in (ids[::-1], ids)]
        response = self.post_chat(self.alice, body, ScriptedModel([*tools, "已核对。"]))
        self.assertEqual(response.status_code, 200, response.text)
        self.assert_inputs([ids])

    def test_shot_specific_inputs_cannot_be_pooled_or_collapsed_into_one_job(self):
        ids = self.upload()
        text = "请生成两镜咖啡广告，第一镜只用图2，第二镜只用图1"
        pooled = intent.plan(2, task_type="multimodal2video", image_ids=ids)
        one, both, good = self.send(text, video(ids), pooled, split(ids[::-1]), refs=ids)
        self.assert_inputs([[ids[1]], [ids[0]]])
        self.assertIn("error", one)
        self.assertIn("error", both)
        self.assertTrue(good["autoExecuted"])

    def test_nonexistent_image_numbers_never_authorize_defaulting_to_both(self):
        ids = self.upload()
        for text in ("请只用第三张图做一条咖啡广告", "请生成两镜视频，第一镜用图1，第二镜用图3"):
            with self.subTest(text=text):
                self.send(text, video(ids), split(ids), refs=ids)
                self.assert_charges(0)

    def test_clarification_swap_uses_the_new_order_on_the_actual_job(self):
        ids = self.upload()
        self.clarify(ids)
        bad, good = self.send("把图1和图2交换顺序，直接生成视频", video(ids), video(ids[::-1]))
        self.assert_inputs([ids[::-1]])
        self.assertIn("error", bad)
        self.assertTrue(good["autoExecuted"])
        paths, _, _ = agent_service.get_run_reference_media(main.agent_runs[self.scheduler.tasks[0].run_id])
        self.assertEqual([p.read_bytes() for p in paths], [autonomy.BLUE_PNG, autonomy.TINY_PNG])

    def test_clarification_removing_a_reference_cannot_send_it_to_the_provider(self):
        ids = self.upload()
        self.clarify(ids)
        bad, good = self.send("去掉第一张图，直接生成视频", video(ids), video(ids[1:]))
        self.assert_inputs([ids[1:]])
        self.assertIn("error", bad)
        self.assertTrue(good["autoExecuted"])

    def test_reattaching_the_remaining_image_cannot_reintroduce_the_removed_one(self):
        ids = self.upload()
        self.clarify(ids)
        self.send("去掉第一张图，直接生成视频", video(ids), video(ids[1:]), refs=ids[1:])
        self.assert_inputs([ids[1:]])

    def test_second_clarification_cannot_undo_a_text_only_change(self):
        ids = self.upload()
        self.clarify(ids)
        self.clarify([], "去掉第一张图")
        self.send("视频", video(ids), video(ids[1:]))
        self.assert_inputs([ids[1:]])

    def test_an_intermediate_reply_with_updated_attachments_applies_the_change_exactly_once(self):
        ids = self.upload()
        self.clarify(ids)
        self.clarify(ids[1:], "去掉第一张图")
        self.send("视频", video(ids), video(ids[1:]))
        self.assert_inputs([ids[1:]])

    def test_later_swap_and_removal_refer_to_the_order_after_the_first_change(self):
        ids = self.upload()
        self.clarify(ids)
        self.clarify([], "把图1和图2交换顺序")
        self.send("去掉第一张图，直接生成视频", video(ids[1:]), video(ids[:1]))
        self.assert_inputs([ids[:1]])

    def test_compound_remove_uses_positions_after_swapping(self):
        ids = self.upload()
        self.clarify(ids)
        self.send("把图1和图2交换顺序，去掉第一张图，直接生成视频",
                  video(ids[::-1]), video(ids[1:]), video(ids[:1]))
        self.assert_inputs([ids[:1]])

    def test_compound_selection_survives_clarification_with_final_attachment_metadata(self):
        ids = self.upload()
        self.clarify(ids)
        self.clarify(ids[:1], "把图1和图2交换顺序，只用第二张图")
        self.send("视频", video(ids[::-1]), video(ids[1:]), video(ids[:1]))
        self.assert_inputs([ids[:1]])

    def test_compound_selection_never_charges_for_just_the_first_instruction(self):
        ids = self.upload()
        self.clarify(ids)
        self.send("把图1和图2交换顺序，只用第二张图，直接生成视频",
                  video(ids[::-1]), video(ids[1:]), video(ids[:1]))
        self.assert_inputs([ids[:1]])

    def test_after_swap_is_still_an_explicit_order(self):
        ids = self.upload()
        self.clarify(ids)
        self.send("请将第一张图和第二张图交换顺序后，直接生成视频", video(ids), video(ids[::-1]))
        self.assert_inputs([ids[::-1]])

    def test_ambiguous_removals_request_confirmation_before_any_purchase(self):
        ids = self.upload()
        self.clarify(ids)
        replies = self.send("去掉第一张图，去掉第二张图，直接生成视频",
                            video(ids[1:]), video(ids[:1]), intent.single())
        self.assert_charges(0)
        self.assertTrue(all("核对" in reply.get("error", "") for reply in replies))

    def test_unresolved_extra_instruction_never_falls_back_to_an_incomplete_order(self):
        ids = self.upload()
        self.clarify(ids)
        self.send("把图1和图2交换顺序后去掉第一张图，直接生成视频", video(ids), video(ids[::-1]))
        self.assert_charges(0)

    def test_conflicting_removal_and_selection_do_not_authorize_any_order(self):
        ids = self.upload()
        self.clarify(ids)
        self.send("去掉第一张图，只用第一张图，直接生成视频", video(ids[1:]), video(ids[:1]))
        self.assert_charges(0)

    def test_sequential_deletions_never_fall_back_to_the_original_list(self):
        ids = self.upload()
        self.clarify(ids)
        self.send("去掉第一张图后，再去掉第二张图，直接生成视频", video(ids), video(ids[1:]))
        self.assert_charges(0)

    def test_removing_an_object_behind_the_subject_is_not_an_attachment_change(self):
        ids = self.upload()
        self.clarify(ids)
        self.send("去掉第一张图后面的杂物，直接生成视频", video(ids[1:]), video(ids))
        self.assert_inputs([ids])

    def test_disagreeing_exclusive_choices_require_confirmation(self):
        ids = self.upload()
        self.clarify(ids)
        self.send("只用第一张图，只用第二张图，直接生成视频", video(ids), video(ids[1:]))
        self.assert_charges(0)

    def test_consistent_exclusion_and_selection_refer_to_the_same_original_list(self):
        ids = self.upload()
        self.clarify(ids)
        self.send("不要用第一张图，请只用第二张图生成视频", video(ids), video(ids[1:]))
        self.assert_inputs([ids[1:]])

    def test_explicit_swap_is_not_applied_twice_to_fresh_ordered_metadata(self):
        ids = self.upload()
        self.clarify(ids)
        self.send("把图1和图2交换顺序，直接生成视频", video(ids), video(ids[::-1]), refs=ids[::-1])
        self.assert_inputs([ids[::-1]])

    def test_replacing_first_with_a_new_upload_keeps_the_second_in_position(self):
        a, b = self.upload()
        self.clarify([a, b])
        new = self.photo(autonomy.TINY_PNG + b"x")
        self.send("把第一张图换成新图，直接生成视频", video([a, new, b]), video([new, b]), refs=[new, b])
        self.assert_inputs([[new, b]])

    def test_uploading_only_the_replacement_does_not_drop_an_unchanged_reference(self):
        a, b = self.upload()
        self.clarify([a, b])
        new = self.photo(autonomy.TINY_PNG + b"x")
        self.send("把第一张图换成这张新图，直接生成视频", video([new]), video([new, b]), refs=[new])
        self.assert_inputs([[new, b]])

    def test_ordering_is_enforced_for_an_existing_draft_even_if_the_tool_omits_image_ids(self):
        ids = self.upload()
        draft, = self.send("给我一版咖啡广告分镜",
                           intent.plan(task_type="multimodal2video", image_ids=ids, image_roles=["壶", "杯"]),
                           refs=ids, mode="confirm")
        before = self.action(draft["actionId"])
        tool = "revise_plan_shot", {
            "shot_number": 1, "action_id": draft["actionId"], "edit": {"prompt": "继续拍摄"},
        }
        self.send("请调整第一镜，交换图1和图2的顺序，直接生成视频", tool)
        self.assert_charges(0)
        self.assertEqual(self.action(draft["actionId"]), before)

    def test_a_swap_request_cannot_buy_a_trial_using_the_previous_order(self):
        ids = self.upload()
        draft, = self.send("给我一版咖啡广告分镜",
                           intent.plan(task_type="multimodal2video", image_ids=ids, image_roles=["壶", "杯"]),
                           refs=ids, mode="confirm")
        tool = "generate_shot_take", {"shot_number": 1, "action_id": draft["actionId"], "kind": "video"}
        self.send("把图1和图2交换顺序，试拍第一镜", tool)
        self.assert_charges(0)
        self.send("请试拍第一镜", tool)
        self.assert_inputs([ids])

    def test_replacing_a_reference_is_not_permission_to_append_the_old_one(self):
        a, b = self.upload()
        self.clarify([a])
        bad, good = self.send("把原图换成这张新图，直接生成视频", video([a, b]), video([b]), refs=[b])
        self.assert_inputs([[b]])
        self.assertIn("error", bad)
        self.assertTrue(good["autoExecuted"])

    def test_explicit_selection_needs_no_comma_before_the_create_verb(self):
        ids = self.upload()
        bad, good = self.send("请只用第二张图做一条咖啡广告", video(ids), video(ids[1:]), refs=ids)
        self.assert_inputs([ids[1:]])
        self.assertIn("error", bad)
        self.assertTrue(good["autoExecuted"])

    def propose_after_swap(self):
        ids = self.upload()
        self.clarify(ids)
        text, mid = "把图1和图2交换顺序，给我一版分镜", str(uuid4())
        draft, = self.send(text, intent.plan(task_type="multimodal2video", image_ids=ids[::-1],
                                             image_roles=["咖啡", "杯子"]),
                           mode="confirm", message_id=mid)
        self.assertIn("actionId", draft)
        self.aid = draft["actionId"]
        self.path = f"/studio-agent/actions/{self.aid}"
        self.headers = self.auth(self.alice)
        self.assertEqual([r["id"] for r in draft["shots"][0]["references"]], ids[::-1])
        self.assert_charges(0)
        return ids[::-1], draft, text, mid

    def approve(self, card):
        return self.client.post(self.path + "/approve", headers=self.headers, json={
            "expectedCredits": card["totalCredits"], "expectedUpdatedAt": card["updatedAt"],
        })

    def test_late_receipt_and_same_price_approval_use_the_current_snapshot(self):
        ids, stale, text, mid = self.propose_after_swap()
        edit = self.client.post(self.path + "/shots/0/edit", headers=self.headers,
                                json={"prompt": "山间午后", "expectedUpdatedAt": stale["updatedAt"]})
        self.assertEqual(edit.status_code, 200, edit.text)
        self.restart()
        recovered, = self.send(text, mode="confirm", message_id=mid)
        self.assertEqual(recovered["updatedAt"], edit.json()["updatedAt"])
        self.assertEqual(stale["totalCredits"], recovered["totalCredits"])
        self.assertEqual(self.approve(stale).status_code, 409)
        self.assert_charges(0)
        self.assertEqual(self.approve(recovered).status_code, 200)
        self.assertEqual(self.approve(recovered).status_code, 409)
        self.assert_inputs([ids])
        run = main.agent_runs[self.scheduler.tasks[0].run_id]
        self.assertEqual(run.idea, "山间午后")
        self.assertEqual(self.balance(self.alice), 500 - run.creditCost)

    def test_manual_choice_survives_stale_selection_and_deleted_conversation_replay(self):
        ids, _, text, mid = self.propose_after_swap()
        first, second = self.trial(0), self.trial(0)
        self.assert_inputs([ids, ids])
        old = self.action(self.aid)["updatedAt"]
        self.manual(second)
        rejected = self.client.post(self.path + "/shots/0/takes/select", headers=self.headers,
                                    json={"runId": first, "expectedUpdatedAt": old})
        self.assertEqual(rejected.status_code, 409)
        self.assertEqual(self.action(self.aid)["payload"]["shots"][0]["preferredRunId"], second)
        deleted = self.client.delete(f"/studio-agent/conversations/{self.conversation}", headers=self.headers)
        self.assertEqual(deleted.status_code, 200, deleted.text)
        self.restart()
        body = {**chat_body(self.conversation, [user_message(text, mid)]), "messageId": mid, "executionMode": "auto"}
        model = ScriptedModel([video(ids), "不应发起任务"])
        replay = self.post_chat(self.alice, body, model)
        self.assertEqual(replay.status_code, 409, replay.text[:200])
        self.assertFalse(model.seen_messages)
        self.assertFalse(self.scheduler.tasks)
        debits = main.get_state_store().list_credit_transactions(user_id=self.alice.id, transaction_type="debit")
        self.assertCountEqual([tx["runId"] for tx in debits], [first, second])
