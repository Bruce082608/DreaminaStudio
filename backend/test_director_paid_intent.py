"""Real chat streams, isolated SQLite, a scripted model and no generation provider."""

import asyncio
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from pydantic_ai.models.function import DeltaToolCall

from backend import agent_service, app_config, follow_up_service, main, run_retries, studio_actions, video_service
from backend import ark_provider, minimax_provider, novel_provider, studio_media_review
from backend import test_studio_actions as fixture
from backend import test_studio_director_autonomy as autonomy
from backend.test_studio_agent import ScriptedModel, chat_body, stream_events, user_message
from backend.test_studio_followup import FollowUpTestBase, ScriptedFunctionModel
from backend.studio_intent import DirectorReplay, DirectorTurn


def single(**overrides):
    return "create_single_run", {
        "task_type": "text2video", "prompt": "咖啡冒着热气，镜头缓慢推进",
        "model": "seedance2.0fast", "duration": 5, **overrides,
    }


def plan(count=1, **overrides):
    return "propose_production_plan", {
        "title": "咖啡广告", "summary": "咖啡馆的早晨",
        "shots": [fixture.shot(title=f"第{i + 1}镜", **overrides).model_dump() for i in range(count)],
    }


class Dropped(ScriptedModel):
    async def stream(self, messages, info):
        if self.seen_messages:
            raise RuntimeError("simulated disconnect after dispatch")
        async for item in super().stream(messages, info):
            yield item


class DirectorPaidIntentTest(fixture.StudioActionTestBase, unittest.TestCase):
    setUp = fixture.ActionApiTest.setUp
    tearDown = fixture.ActionApiTest.tearDown
    auth = staticmethod(fixture.ActionApiTest.auth)
    post_chat = fixture.ActionApiTest.post_chat
    conversation = "conv-paid-intent"
    turn = 0

    def send(self, text, *steps, mode="auto", refs=(), message_id=None):
        self.turn += 1
        message = user_message(text, message_id or f"turn-{self.turn}")
        if refs:
            message["metadata"] = {"referenceIds": list(refs)}
        body = {**chat_body(self.conversation, [message]), "executionMode": mode}
        response = self.post_chat(self.alice, body, ScriptedModel([*steps, "已核对。"]))
        self.assertEqual(response.status_code, 200, response.text)
        events = stream_events(response.text)
        self.assertFalse([e for e in events if e["type"] in {"error", "tool-output-error"}])
        return [e["output"] for e in events if e["type"] == "tool-output-available"]

    def action(self, action_id):
        return main.get_state_store().get_studio_action(action_id)

    def assert_charges(self, count):
        debits = main.get_state_store().list_credit_transactions(user_id=self.alice.id, transaction_type="debit")
        self.assertEqual(len(debits), count)
        self.assertCountEqual([tx["runId"] for tx in debits], [task.run_id for task in self.scheduler.tasks])

    def change_to_confirm(self):
        self.assertTrue(main.get_state_store().set_studio_conversation_options(
            conversation_id=self.conversation, user_id=self.alice.id,
            reasoning_effort="high", execution_mode="confirm",
        ))

    @contextmanager
    def before_commit(self, change, *, module=video_service, operation="generation_commit"):
        original = module.run_blocking
        calls = []

        async def intercept(name, *args, **kwargs):
            if name == operation:
                change()
                calls.append(name)
            return await original(name, *args, **kwargs)

        with patch.object(module, "run_blocking", side_effect=intercept):
            yield
        self.assertEqual(calls, [operation])

    def test_switching_to_confirm_during_single_admission_rolls_back_the_whole_order(self):
        with self.before_commit(self.change_to_confirm):
            self.send("拍一条咖啡广告", single())
        self.assert_charges(0)
        self.assertEqual(self.balance(self.alice), 500)
        self.assertEqual(main.get_state_store().list_studio_actions(user_id=self.alice.id), [])
        self.send("拍一条咖啡广告", single())
        self.assert_charges(1)

    def test_reusing_the_conversation_id_during_admission_cannot_restore_old_authority_or_history(self):
        store = main.get_state_store()
        def recreate():
            # Simulate a restored conversation with the same public ID and mode.
            with store.transaction() as db:
                db.execute("UPDATE studio_agent_conversations SET created_at=created_at+1 WHERE id=?",
                           (self.conversation,))

        with self.before_commit(recreate):
            self.send("拍一条咖啡广告", single())
        self.assert_charges(0)
        self.assertEqual(store.get_studio_conversation(self.conversation)["messageCount"], 0)

    def test_trial_does_not_charge_after_mode_change_but_manual_approval_is_available(self):
        draft, = self.send("给我一版咖啡广告分镜", plan(), mode="confirm")
        aid = draft["actionId"]
        before = self.action(aid)
        with self.before_commit(self.change_to_confirm):
            self.send("请试拍第一镜", ("generate_shot_take", {"action_id": aid, "shot_number": 1, "kind": "video"}))
        self.assertEqual(self.action(aid), before)
        self.assert_charges(0)
        result = self.client.post(f"/studio-agent/actions/{aid}/approve", headers=self.auth(self.alice),
                                  json={"expectedUpdatedAt": draft["updatedAt"], "expectedCredits": draft["totalCredits"]})
        self.assertEqual(result.status_code, 200, result.text)
        self.assert_charges(1)

    def test_paid_upscale_does_not_survive_a_revoked_or_deleted_conversation(self):
        video = autonomy.DirectorAutonomyWorkflowTest._create_stored_video_run(self, "agent-qa-video", self.alice)
        tool = "create_run_follow_up", {"run_id": video.id, "kind": "upscale", "resolution": "1080p", "mode": "fast"}
        def remove():
            main.get_state_store().delete_studio_conversation(conversation_id=self.conversation, user_id=self.alice.id)

        with patch.object(follow_up_service, "assert_model_available"), patch.object(follow_up_service, "assert_provider_ready"):
            for change in (self.change_to_confirm, remove):
                with self.subTest(change=change.__name__), self.before_commit(change):
                    self.send("请把 agent-qa-video 超分到1080p，快速模式", tool)
                    self.assert_charges(0)

    def test_stale_automatic_edit_cannot_change_the_shot_after_mode_switch(self):
        draft, = self.send("给我一个咖啡馆分镜方案", plan(), mode="confirm")
        aid = draft["actionId"]
        before = self.action(aid)
        original = studio_actions.edit_plan_shot
        async def late(*args, **kwargs):
            self.change_to_confirm()
            return await original(*args, **kwargs)

        with patch.object(studio_actions, "edit_plan_shot", side_effect=late) as edited:
            self.send("调整第一镜，直接生成视频", ("revise_plan_shot", {
                "action_id": aid, "shot_number": 1, "edit": {"prompt": "晚到的改稿"},
            }))
        edited.assert_awaited_once()
        self.assertEqual(self.action(aid), before)
        self.assert_charges(0)

    def settled_plan_for_retry(self, *, both_failed=False):
        result, = self.send("请生成两镜咖啡短片", plan(2), mode="confirm")
        aid = result["actionId"]
        # A legacy confirmation omits expectedCredits. That path waits for
        # the director instead of immediately resubmitting every failed shot.
        approved = self.client.post(f"/studio-agent/actions/{aid}/approve", headers=self.auth(self.alice))
        self.assertEqual(approved.status_code, 200, approved.text)
        for index, task in enumerate(list(self.scheduler.tasks)):
            run = main.agent_runs[task.run_id]
            if index == 1 and not both_failed:
                self.finish_run(run.id)
                continue
            run.error = "post-tns check did not pass"
            self.finish_run(run.id, "failed")
            agent_service.maybe_refund_failed_run(run)
        asyncio.run(studio_actions.dispatch_running_plans())
        self.assertEqual(self.balance(self.alice), 500 if both_failed else 490)
        self.assert_charges(2)
        return [("retry_shot", {"action_id": aid, "shot_number": n}) for n in (1, 2)]

    def test_chat_retry_cannot_purchase_a_different_shot(self):
        first, _ = self.settled_plan_for_retry()
        result, = self.send("请只重试第二镜", first)
        self.assertIn("error", result)
        self.assert_charges(2)

    def test_chat_retry_cannot_exceed_the_budget(self):
        first, _ = self.settled_plan_for_retry()
        denied, = self.send("重试第一镜，预算上限5积分", first)
        self.assertIn("error", denied)
        self.assert_charges(2)
        accepted, = self.send("请重试第一镜，预算最多10积分", first)
        self.assertTrue(accepted.get("submitted"), accepted)
        self.assert_charges(3)

    def assert_limited_chat_retry(self, text):
        first, _ = self.settled_plan_for_retry()
        aid = first[1]["action_id"]
        accepted, = self.send(text, first)
        self.assertTrue(accepted.get("submitted"), accepted)
        self.assert_charges(3)
        rid = self.scheduler.tasks[-1].run_id
        main.agent_runs[rid].error = "post-tns check did not pass"
        self.finish_run(rid, "failed")
        agent_service.maybe_refund_failed_run(main.agent_runs[rid])
        asyncio.run(studio_actions.dispatch_plan(aid, per_shot=True))
        asyncio.run(FollowUpTestBase.run_director(self, ScriptedFunctionModel([first, "已核对。"])))
        self.assert_charges(3)
        action = self.action(aid)
        self.assertEqual(action["status"], "partial")
        self.assertEqual(action["payload"]["shots"][0]["runId"], rid)
        self.assertFalse(action["payload"]["shots"][1].get("autoRetryStopped"))
        self.assertIn("预算", action["payload"]["pauseReason"])
        approved = self.client.post(f"/studio-agent/actions/{aid}/approve", headers=self.auth(self.alice),
                                    json={"expectedUpdatedAt": action["updatedAt"], "expectedCredits": 10})
        self.assertEqual(approved.status_code, 200, approved.text)
        self.assert_charges(4)

    def test_later_retry_budget_overrides_inherited_autopilot_for_this_shot(self):
        self.assert_limited_chat_retry("请重试第一镜，预算10积分")

    def test_later_single_retry_does_not_start_a_new_automatic_series(self):
        self.assert_limited_chat_retry("请只重试第一镜一次")

    def test_limited_retry_waiting_for_a_slot_reports_waiting_not_cancelled(self):
        first, _ = self.settled_plan_for_retry()
        with patch.object(studio_actions, "dispatch_plan", return_value=None):
            staged, = self.send("请只重试第一镜一次", first)
        self.assertTrue(staged.get("ok"), staged)
        self.assertFalse(staged["submitted"])
        self.assertIn("等待", staged["message"])
        self.assert_charges(2)
        asyncio.run(studio_actions.dispatch_running_plans())
        self.assert_charges(3)

    def test_chat_retry_needs_the_same_conversation_and_auto_mode(self):
        first, _ = self.settled_plan_for_retry()
        self.conversation = "conv-another-project"
        denied, = self.send("请重试第一镜", first)
        self.assertIn("对话", denied["error"])
        self.assert_charges(2)
        self.conversation = "conv-paid-intent"
        denied, = self.send("请重试第一镜", first, mode="confirm")
        self.assertIn("error", denied)
        self.assert_charges(2)

    def test_reporting_retry_history_cannot_trigger_another_charge(self):
        first, _ = self.settled_plan_for_retry()
        result, = self.send("第一镜已经重试过了。", first)
        self.assertIn("error", result)
        self.assert_charges(2)

    def test_repeated_retry_tools_cannot_reorder_another_shot_in_the_same_turn(self):
        first, second = self.settled_plan_for_retry(both_failed=True)
        mid = str(uuid4())
        accepted, declined = self.send("请重试一次", second, first, message_id=mid)
        self.assertTrue(accepted.get("submitted"), accepted)
        self.assertIn("error", declined)
        self.assert_charges(3)
        rid = self.scheduler.tasks[-1].run_id
        self.assertEqual(self.action(second[1]["action_id"])["payload"]["shots"][1]["runId"], rid)
        reply = self.submit("请重试一次", mid, ScriptedModel(["不应重新提交"]))
        text = "".join(e["delta"] for e in stream_events(reply) if e["type"] == "text-delta")
        self.assertIn(rid, text)
        self.assert_charges(3)

    def test_a_late_retry_tool_cannot_enqueue_in_confirm_mode(self):
        first, _ = self.settled_plan_for_retry()
        original = studio_actions.retry_shot
        async def late(*args, **kwargs):
            self.change_to_confirm()
            return await original(*args, **kwargs)

        with patch.object(studio_actions, "retry_shot", side_effect=late) as retry:
            self.send("请重试第一镜", first)
        retry.assert_awaited_once()
        self.assert_charges(2)

    def test_mode_switch_while_retry_waits_for_admission_aborts_the_charge(self):
        first, _ = self.settled_plan_for_retry()
        aid = first[1]["action_id"]
        with self.before_commit(self.change_to_confirm):
            self.send("请重试第一镜", first)
        self.assert_charges(2)
        asyncio.run(FollowUpTestBase.run_director(self, ScriptedFunctionModel([first, "查看原方案。"])))
        self.assert_charges(2)
        action = self.action(aid)
        self.assertEqual(action["status"], "partial")
        self.assertEqual(action["payload"]["shots"][0]["runId"], self.scheduler.tasks[0].run_id)
        self.assertFalse(action["payload"]["shots"][0].get("autoRetryPending"))
        approved = self.client.post(f"/studio-agent/actions/{aid}/approve", headers=self.auth(self.alice),
                                    json={"expectedUpdatedAt": action["updatedAt"], "expectedCredits": 10})
        self.assertEqual(approved.status_code, 200, approved.text)
        self.assert_charges(3)

    def test_revoked_login_while_retry_waits_for_admission_cannot_authorize_a_later_debit(self):
        first, _ = self.settled_plan_for_retry()
        def revoke():
            main.get_state_store().update_user_metadata(self.alice.id, increments=["tokenVersion"])

        with self.before_commit(revoke):
            self.send("请重试第一镜", first)
        self.assert_charges(2)
        self.restart()
        self.assertEqual(len(main.get_state_store().list_credit_transactions(user_id=self.alice.id,
                                                                            transaction_type="debit")), 2)
        self.assertFalse(self.scheduler.tasks)
        self.assertEqual(self.action(first[1]["action_id"])["status"], "partial")

    def test_login_revocation_after_staging_a_chat_retry_cannot_be_lost_on_restart(self):
        first, _ = self.settled_plan_for_retry()
        aid = first[1]["action_id"]
        with patch.object(studio_actions, "dispatch_plan", return_value=None):
            staged, = self.send("请重试第一镜", first)
        self.assertTrue(staged.get("ok"), staged)
        self.assert_charges(2)
        main.get_state_store().update_user_metadata(self.alice.id, increments=["tokenVersion"])
        self.restart()
        asyncio.run(FollowUpTestBase.run_director(self, ScriptedFunctionModel([first, "查看原方案。"])))
        self.assertEqual(len(main.get_state_store().list_credit_transactions(user_id=self.alice.id,
                                                                            transaction_type="debit")), 2)
        self.assertFalse(self.scheduler.tasks)
        self.assertEqual(self.action(aid)["status"], "partial")

    def test_conversation_removed_during_retry_admission_does_not_restore_the_old_prompts(self):
        first, _ = self.settled_plan_for_retry()
        aid = first[1]["action_id"]
        def clear():
            main.get_state_store().delete_studio_conversation(conversation_id=self.conversation, user_id=self.alice.id)
            self.assertTrue(self.action(aid)["payload"]["historyScrubbed"])

        with self.before_commit(clear):
            self.send("请重试第一镜", first)
        self.assert_charges(2)
        payload = self.action(aid)["payload"]
        self.assertTrue(payload.get("historyScrubbed"))
        self.assertNotIn("清晨的咖啡馆", json.dumps(payload, ensure_ascii=False))

    def test_late_action_update_keeps_accepted_run_without_restoring_scrubbed_history(self):
        result, = self.send("拍一条咖啡广告", single(prompt="私密咖啡广告正文"))
        aid, rid = result["actionId"], result["id"]
        store = main.get_state_store()
        late = self.action(aid)["payload"]
        store.delete_studio_conversation(conversation_id=self.conversation, user_id=self.alice.id)
        late["shots"][0]["history"] = [{"runId": rid, "prompt": "私密咖啡广告正文"}]
        late["summary"] = "私密咖啡广告正文"
        late["events"] = [{"type": "shot_failed", "shot": 0, "runId": rid, "error": "私密咖啡广告正文"}]
        self.assertTrue(store.update_studio_action(aid, status="running", payload=late))
        saved = self.action(aid)["payload"]
        self.assertEqual(saved["shots"][0]["runId"], rid)
        self.assertEqual(saved["events"][0]["runId"], rid)
        self.assertTrue(saved.get("historyScrubbed"))
        self.assertNotIn("私密咖啡广告正文", json.dumps(saved, ensure_ascii=False))
        view = self.client.get(f"/studio-agent/actions/{aid}", headers=self.auth(self.alice))
        self.assertEqual(view.status_code, 200, view.text)
        self.assertNotIn("私密咖啡广告正文", view.text)
        self.assert_charges(1)

    def test_progress_questions_and_stops_do_not_replace_a_running_text_only_task(self):
        original, = self.send("拍一条咖啡广告", single())
        for text in ("进度怎么样？", "上个任务进度怎么样？我只是询问，请不要提交新任务。",
                     "不行，先别生成了。", "停止生成，不要再扣我的积分。", "不用再提交了", "请继续跟进",
                     "新任务：只想知道生成视频的费用，不要生成。", "Don't generate another video."):
            with self.subTest(text=text):
                outputs = self.send(text, single(prompt="用户已确认生成"), plan())
                self.assertTrue(all(output.get("error") for output in outputs), outputs)
                self.assert_charges(1)
                self.assertEqual(self.balance(self.alice), 490)
        self.assertEqual(self.action(original["actionId"])["status"], "running")
        new, = self.send("新任务：再拍两镜咖啡广告", plan(2))
        self.assertTrue(new["autoExecuted"])
        self.assert_charges(3)

    def test_unresolved_intent_leaves_a_card_to_confirm_instead_of_auto_approval(self):
        draft, = self.send("咖啡", plan())
        self.assertEqual(draft["status"], "pending")
        self.assertFalse(self.action(draft["actionId"])["payload"].get("autoExecute"))
        polite, = self.send("能帮我拍一条咖啡广告吗？", plan())
        self.assertEqual(polite["status"], "pending")
        self.assert_charges(0)

    def test_mentioning_a_tool_or_an_action_in_a_question_never_authorizes_a_charge(self):
        for text in ("如何制作咖啡广告", "请不要帮我生成视频", "画面不太满意", "暂时不用开启自动重试",
                     "分析一下这张画", "我不是要生成广告", "只解释「请生成一条短片」的含义"):
            with self.subTest(text=text):
                self.send(text, single())
                self.assert_charges(0)

    def test_request_for_a_draft_without_generation_returns_an_unpaid_card(self):
        draft, = self.send("请先给我一版分镜方案，不要生成视频。", plan())
        self.assertEqual(draft["status"], "pending")
        self.assert_charges(0)

    def test_explicit_wait_allows_only_the_requested_draft_in_both_modes(self):
        for mode, text in (
            ("confirm", "请新建一条视频，不用之前的参考图。先给我浮标灯分镜，等我确认。"),
            ("auto", "请先给我一版分镜方案，等我同意后再生成视频"),
            ("auto", "先整理脚本，再等我确认"),
        ):
            with self.subTest(mode=mode, text=text):
                blocked, draft = self.send(text, single(), plan(), mode=mode)
                self.assertIn("error", blocked)
                self.assertEqual(draft.get("status"), "pending", draft)
                self.assertFalse(self.action(draft["actionId"])["payload"].get("autoExecute"))
                self.assert_charges(0)

    def test_wait_or_inquiry_without_an_explicit_draft_request_cannot_replace_the_draft(self):
        original, = self.send("请先给我一版分镜方案", plan(), mode="confirm")
        before = self.action(original["actionId"])
        for text in (
            "等我确认后再生成。", "先给我分镜要多少钱？等我确认。", "先给我看看之前的方案，等我确认",
            "不要先给我分镜，等我同意。", "等我确认，不要再做分镜方案。", "解释一下“先给我浮标灯分镜，等我确认”",
        ):
            with self.subTest(text=text):
                blocked, = self.send(text, plan())
                self.assertIn("error", blocked)
                self.assertEqual(self.action(original["actionId"]), before)
                self.assert_charges(0)

    def test_describing_or_retrieving_existing_work_never_places_a_new_order(self):
        for text in ("把上次做的视频发我一下", "刚才你生成的片子在哪儿", "任务做得不错",
                     "先整理脚本，再等我确认", "生成的作品挺好", "这条做完了"):
            with self.subTest(text=text):
                self.send(text, single())
                self.assert_charges(0)

    def test_no_unauthorized_rewrite_and_no_charge_when_only_adding_a_reference(self):
        ids = []
        for name, image in [("first", autonomy.TINY_PNG), ("second", autonomy.BLUE_PNG)]:
            upload = self.client.post("/agent/uploads", headers=self.auth(self.alice),
                                      files={"image": (name + ".png", image, "image/png")})
            self.assertEqual(upload.status_code, 200)
            ids.append(upload.json()["id"])
        draft, = self.send("用图一做一版广告分镜", plan(task_type="multimodal2video",
                            image_ids=ids[:1], image_roles=["角色"]), mode="confirm", refs=ids[:1])
        action_id = draft["actionId"]
        before = self.action(action_id)
        edit = "revise_plan_shot", {"action_id": action_id, "shot_number": 1,
                                   "edit": {"prompt": "镜头穿过雾气，咖啡杯特写。"}}
        self.send("不要改方案，不要生成，只看进度。", edit)
        self.assertEqual(self.action(action_id), before)
        edit[1]["edit"].update(image_ids=ids, image_roles=["角色", "场景"])
        update, = self.send("请只把图二加入分镜，不要生成", edit, refs=ids[1:])
        self.assertEqual(update["status"], "pending")
        self.assertEqual(self.action(action_id)["payload"]["shots"][0]["request"]["imageIds"], ids)
        self.assert_charges(0)

    def test_trial_requires_this_conversation_and_an_explicit_request(self):
        draft, = self.send("给我一版咖啡广告分镜", plan(), mode="confirm")
        take = "generate_shot_take", {"action_id": draft["actionId"], "shot_number": 1, "kind": "video"}
        self.send("试拍的已经收到了", take)
        self.assert_charges(0)
        quote, = self.send("试拍需要多少积分？只报价，不要实际试拍。", take)
        self.assertTrue(quote.get("requiresConfirmation"), quote)
        self.assert_charges(0)
        self.conversation = "conv-independent"
        rejected, = self.send("请试拍第一镜", take)
        self.assertIn("对话", rejected["error"])
        self.assert_charges(0)
        self.conversation = "conv-paid-intent"
        trial, = self.send("请试拍第一镜", take)
        self.assertTrue(trial["autoExecuted"])
        self.assert_charges(1)

    def test_quote_is_not_authorization_for_a_paid_upscale(self):
        video = autonomy.DirectorAutonomyWorkflowTest._create_stored_video_run(self, "agent-qa-video", self.alice)
        tool = "create_run_follow_up", {"run_id": video.id, "kind": "upscale", "resolution": "1080p", "mode": "fast"}
        with patch.object(follow_up_service, "assert_model_available"), patch.object(follow_up_service, "assert_provider_ready"):
            self.send("超分失败了", tool)
            self.assert_charges(0)
            quote, = self.send("视频超分需要多少积分？只报价，不要超分。", tool)
            self.assertTrue(quote.get("requiresConfirmation"), quote)
            self.assert_charges(0)
            upscale, = self.send("请直接超分到1080p。", tool)
            self.assertEqual(upscale["sourceRunId"], video.id)
            self.assert_charges(1)

    def test_confirm_and_auto_cannot_reenable_stopped_retries_during_a_status_check(self):
        original, = self.send("拍一条咖啡广告", single())
        aid, rid = original["actionId"], original["id"]
        self.send("停止自动重试", single())
        enable = "set_plan_autopilot", {"action_id": aid, "enabled": True}
        for mode in ("confirm", "auto"):
            self.send("上次我已停止重试，帮我确认自动重试已关闭，别再重试。", enable, mode=mode)
            self.send("不要开启自动重试", enable, mode=mode)
            self.assertFalse(studio_actions.autopilot_enabled(self.action(aid)["payload"]))
        self.conversation = "conv-independent"
        denied, = self.send("请恢复自动重试", enable)
        self.assertIn("对话", denied["error"])
        main.agent_runs[rid].error = "post-tns check did not pass"
        self.finish_run(rid, "failed")
        agent_service.maybe_refund_failed_run(main.agent_runs[rid])
        asyncio.run(studio_actions.dispatch_running_plans())
        self.assertEqual(self.balance(self.alice), 500)
        self.assert_charges(1)

    def test_explicitly_restarting_retries_in_the_same_conversation_remains_available(self):
        original, = self.send("拍一条咖啡广告", single())
        aid = original["actionId"]
        self.send("停止自动重试", single())
        self.send("请恢复自动重试", ("set_plan_autopilot", {"action_id": aid, "enabled": True}))
        self.assertTrue(studio_actions.autopilot_enabled(self.action(aid)["payload"]))
        self.assert_charges(1)

    def test_budgeted_plan_retry_switch_cannot_authorize_recurring_charges(self):
        original, = self.send("拍一条咖啡广告", single())
        aid, rid = original["actionId"], original["id"]
        self.send("停止自动重试", single())
        tool = "set_plan_autopilot", {"action_id": aid, "enabled": True}
        self.send("请开启自动重试，预算上限5积分", tool)
        main.agent_runs[rid].error = "post-tns check did not pass"
        self.finish_run(rid, "failed")
        agent_service.maybe_refund_failed_run(main.agent_runs[rid])
        asyncio.run(studio_actions.dispatch_running_plans())
        self.assertEqual(self.balance(self.alice), 500)
        self.assert_charges(1)

    def assert_first_batch_only(self, text, tool):
        result, = self.send(text, tool)
        self.assertTrue(result["autoExecuted"])
        aid = result["actionId"]
        self.assert_charges(1)
        rid = self.scheduler.tasks[0].run_id
        main.agent_runs[rid].error = "post-tns check did not pass"
        self.finish_run(rid, "failed")
        agent_service.maybe_refund_failed_run(main.agent_runs[rid])
        asyncio.run(studio_actions.dispatch_running_plans())
        self.assert_charges(1)
        self.assertEqual(self.balance(self.alice), 500)
        self.assertFalse(result["autoFollow"])
        self.assertIn("自动重试已关闭", result["retryNotice"])
        if tool[0] == "create_single_run":
            # The chat run card displays taskLabel instead of the plan notice.
            self.assertIn("自动重试已关闭", result["taskLabel"])
        self.restart()
        asyncio.run(FollowUpTestBase.run_director(self, ScriptedFunctionModel(['{"1":"motion"}'])))
        response = self.client.get(f"/studio-agent/actions/{aid}", headers=self.auth(self.alice))
        self.assertEqual(response.status_code, 200)
        view = response.json()
        self.assertEqual(view["status"], "partial")
        self.assertFalse(view["autoFollow"])
        self.assertFalse(view["awaitingRetryFollowup"])
        self.assertIn("预算", view["pauseReason"])
        self.assertFalse(self.scheduler.tasks)
        self.assertEqual(self.balance(self.alice), 500)
        approved = self.client.post(f"/studio-agent/actions/{aid}/approve", headers=self.auth(self.alice),
                                    json={"expectedUpdatedAt": view["updatedAt"], "expectedCredits": 10})
        self.assertEqual(approved.status_code, 200, approved.text)
        self.assertEqual(len(self.scheduler.tasks), 1)
        self.assertEqual(self.balance(self.alice), 490)

    def cli_failure(self, reason, *, task=None, attempt=1):
        if task is None:
            task, = self.scheduler.tasks
        task = replace(task, attempt=attempt)
        shot = main.shots_db[task.scene_id]
        shot.externalTaskId = "accepted"
        failure = agent_service.JimengCliGenerationFailed(submit_id="accepted", reason=reason, result={})
        with patch.object(agent_service, "_generate_scene", side_effect=failure):
            with self.assertRaises(agent_service.JimengCliGenerationFailed) as rejected:
                asyncio.run(agent_service._execute_generation_task(task, agent_service.GenerationAccount(id="cli")))
        return rejected.exception

    def test_one_director_attempt_cannot_repeat_an_accepted_cli_submission_after_restart(self):
        self.send("请生成一个5秒视频，最多一次", plan())
        self.restart()
        failure = self.cli_failure("post-tns check did not pass")
        self.assertFalse(agent_service.is_retryable_generation_error(failure))
        self.assertFalse(getattr(failure, "counts_as_account_failure", True))
        self.assert_charges(1)

    def test_director_single_may_verify_the_receipt_but_not_replace_it_after_verification(self):
        self.send("请生成一个5秒视频，总预算上限10积分", single())
        first = self.cli_failure("saveResourceRef failed")
        self.assertTrue(first.retry_with_same_submission)
        self.assertTrue(agent_service.is_retryable_generation_error(first))
        repeated = self.cli_failure("saveResourceRef failed", attempt=2)
        self.assertFalse(agent_service.is_retryable_generation_error(repeated))
        self.assert_charges(1)

    def test_trial_does_not_silently_repeat_a_failed_generation(self):
        draft, = self.send("给我一版咖啡广告分镜", plan(), mode="confirm")
        take = "generate_shot_take", {"action_id": draft["actionId"], "shot_number": 1, "kind": "video"}
        self.send("请试拍第一镜", take)
        self.assertFalse(agent_service.is_retryable_generation_error(self.cli_failure("post-tns check did not pass")))

    def test_accepted_external_failure_respects_director_limit_and_provider_backoff(self):
        self.send("请生成一个5秒视频，最多一次", plan())
        original, = self.scheduler.tasks
        shot = main.shots_db[original.scene_id]
        shot.externalTaskId = "accepted"
        failures = {
            "ark": ark_provider.classify_task_failure({
                "id": "accepted", "status": "failed", "error": {"code": "InternalServiceError"},
            }),
            "minimax": minimax_provider.classify_task_failure({
                "id": "accepted", "status": "failed", "error": {"code": "1000"},
            }),
            "novel": novel_provider.classify_rejection(
                "FAILED", "服务繁忙", task_ref="accepted", finished=True, account_id="novel:qa",
            ),
        }

        async def dispatch(lane, error):
            self.assertTrue(error.retryable and error.clear_external_task)
            observed = asyncio.get_running_loop().create_future()

            def on_failure(task, account, exc, will_retry):
                state = scheduler._account_state[account.id]
                observed.set_result((will_retry, state["parallelCooldownUntil"] > 0))

            scheduler = agent_service.GenerationScheduler(
                accounts=[agent_service.GenerationAccount(id=lane, backend=lane)],
                executor=agent_service._execute_generation_task, failure_handler=on_failure,
                retry_predicate=agent_service.is_retryable_generation_error,
            )
            with patch.object(agent_service, "_generate_scene", side_effect=error):
                try:
                    await scheduler.submit_many([replace(original, provider=lane, bypass_queue=True)])
                    self.assertEqual(await asyncio.wait_for(observed, timeout=3), (False, True))
                finally:
                    await scheduler.stop()

        for lane, failure in failures.items():
            with self.subTest(lane=lane):
                asyncio.run(dispatch(lane, failure))

    def test_unsubmitted_novel_node_can_still_be_recreated_before_the_first_generation(self):
        self.send("请生成一个5秒视频，最多一次", plan())
        task, = self.scheduler.tasks
        shot = main.shots_db[task.scene_id]
        shot.externalTaskId = "free-node"
        failure = agent_service.ExternalProviderError(
            "节点不存在", code="TARGET_NOT_FOUND", submit_id="free-node", retryable=True,
        )
        failure.clear_external_task = True
        with patch.object(agent_service, "_generate_scene", side_effect=failure):
            with self.assertRaises(agent_service.ExternalProviderError) as caught:
                asyncio.run(agent_service._execute_generation_task(
                    replace(task, provider="novel"), agent_service.novel_lane_account("qa"),
                ))
        self.assertTrue(agent_service.is_retryable_generation_error(caught.exception))

    def test_directed_retry_and_regular_creation_have_different_resubmission_limits(self):
        retry, _ = self.settled_plan_for_retry()
        self.send("请只重试第一镜一次", retry)
        rejection = self.cli_failure("post-tns check did not pass", task=self.scheduler.tasks[-1])
        self.assertFalse(agent_service.is_retryable_generation_error(rejection))
        request = main.AgentCreatePayload(taskType="text2video", idea="海浪", duration=5, ratio="16:9",
                                          jimengModel="seedance2.0fast", resolution="720p")
        asyncio.run(video_service.create_run(request, self.alice, "fresh-ordinary"))
        ordinary = self.cli_failure("post-tns check did not pass", task=self.scheduler.tasks[-1])
        self.assertTrue(agent_service.is_retryable_generation_error(ordinary))
        self.assertFalse(getattr(ordinary, "counts_as_account_failure", True))

    def test_budgeted_single_keeps_initial_charge_but_not_automatic_replacement_after_refund(self):
        self.assert_first_batch_only("请生成一个5秒视频，总预算上限10积分", single())

    def test_explicit_once_does_not_start_another_plan_round(self):
        with patch.object(studio_actions, "MAX_AUTO_RETRIES", 0):
            self.assert_first_batch_only("请生成一个5秒视频，最多一次", plan())

    def test_budgeted_multi_shot_plan_still_dispatches_and_delivers_all_original_shots(self):
        result, = self.send("请生成两镜咖啡短片，预算20积分", plan(2))
        self.assert_charges(2)
        for task in self.scheduler.tasks:
            self.finish_run(task.run_id)
        asyncio.run(studio_actions.dispatch_running_plans())
        director = ScriptedFunctionModel(["作品已交付。"])
        self.assertEqual(asyncio.run(FollowUpTestBase.run_director(self, director)), 1)
        self.assertNotIn("retry_shot", director.tool_names[0])
        finished = self.action(result["actionId"])
        self.assertEqual(finished["status"], "completed")
        self.assertTrue(finished["payload"]["delivered"])
        self.assertFalse(result["autoFollow"])
        self.assert_charges(2)

    def test_budgeted_quality_rejection_and_unrestricted_review_consent(self):
        async def reject(aid, original):
            self.finish_run(original)
            await studio_actions.dispatch_plan(aid)
            for _ in range(200):
                action = self.action(aid)
                if action["status"] == "partial" or action["payload"]["shots"][0]["runId"] not in {None, original}:
                    return
                await asyncio.sleep(.01)
            self.fail("quality decision remained pending")

        for text, expected in [("请生成一个5秒视频，总预算10积分", 1), ("请生成另一个5秒视频", 2)]:
            with self.subTest(text=text):
                before = len(self.scheduler.tasks)
                draft, = self.send(text, plan(), mode="confirm")
                aid = draft["actionId"]
                approved = self.client.post(f"/studio-agent/actions/{aid}/approve", headers=self.auth(self.alice),
                                            json={"expectedUpdatedAt": draft["updatedAt"], "expectedCredits": 10,
                                                  "reviewRetries": 1})
                self.assertEqual(approved.status_code, 200, approved.text)
                verdict = studio_media_review.Verdict(status="rejected", reason="明显构图问题")
                with patch.object(studio_media_review, "inspect_run", new=AsyncMock(return_value=verdict)) as review:
                    asyncio.run(reject(aid, approved.json()["shots"][0]["run"]["id"]))
                    review.assert_awaited_once()
                self.assert_charges(before + expected)
                if expected == 1:
                    self.assertEqual(self.action(aid)["status"], "partial")
                    self.assertEqual(self.balance(self.alice), 490)

    def test_a_single_shot_or_total_limit_does_not_enable_the_whole_plan(self):
        draft, = self.send("请生成两镜咖啡短片", plan(2))
        aid = draft["actionId"]
        self.send("停止自动重试", single())
        tool = "set_plan_autopilot", {"action_id": aid, "enabled": True}
        for text in ("请开启自动重试，总预算100积分", "请开启自动重试，最多2次", "请开启第一镜的自动重试"):
            with self.subTest(text=text):
                blocked, = self.send(text, tool)
                self.assertTrue(blocked.get("requiresConfirmation"), blocked)
                self.assertFalse(studio_actions.autopilot_enabled(self.action(aid)["payload"]))
        self.assert_charges(2)

    def test_budgeted_workspace_retry_switch_does_not_schedule_even_a_refunded_failure(self):
        body = studio_actions.build_shot_payload(fixture.shot()).model_dump(mode="json")
        created = self.client.post("/agent/runs", json=body, headers=self.auth(self.alice))
        rid = created.json()["id"]
        main.agent_runs[rid].error = "post-tns check did not pass"
        self.finish_run(rid, "failed")
        agent_service.maybe_refund_failed_run(main.agent_runs[rid])
        tool = "set_run_auto_retry", {"run_id": rid, "enabled": True}
        self.send("请开启这条视频的自动重试，预算上限5积分", tool)
        asyncio.run(run_retries.dispatch_ready_retries())
        self.assertEqual(self.balance(self.alice), 500)
        self.assert_charges(1)
        for text in ("请开启这条视频的自动重试，总预算100积分", "请开启这条视频的自动重试，最多两次"):
            blocked, = self.send(text, tool)
            self.assertTrue(blocked.get("requiresConfirmation"), blocked)
        asyncio.run(run_retries.dispatch_ready_retries())
        self.assert_charges(1)

    def test_switching_to_confirm_before_enabling_autopilot_keeps_the_stop_in_effect(self):
        original, = self.send("拍一条咖啡广告", single())
        aid = original["actionId"]
        self.send("停止自动重试", single())
        start = studio_actions.set_autopilot
        async def late(*args, **kwargs):
            self.change_to_confirm()
            return await start(*args, **kwargs)

        with patch.object(studio_actions, "set_autopilot", side_effect=late) as enabled:
            self.send("请恢复自动重试", ("set_plan_autopilot", {"action_id": aid, "enabled": True}))
        enabled.assert_awaited_once()
        self.assertFalse(studio_actions.autopilot_enabled(self.action(aid)["payload"]))

    def test_late_chat_enable_cannot_undo_a_workspace_stop_during_the_same_model_turn(self):
        body = studio_actions.build_shot_payload(fixture.shot()).model_dump(mode="json")
        created = self.client.post("/agent/runs", json=body, headers=self.auth(self.alice))
        self.assertEqual(created.status_code, 200, created.text)
        rid = created.json()["id"]
        main.agent_runs[rid].error = "post-tns check did not pass"
        self.finish_run(rid, "failed")
        agent_service.maybe_refund_failed_run(main.agent_runs[rid])
        enable = "set_run_auto_retry", {"run_id": rid, "enabled": True}
        run_retries.set_enabled(rid, self.alice, True)
        with self.before_commit(lambda: run_retries.set_enabled(rid, self.alice, False),
                                module=run_retries, operation="retry_run_update"):
            self.send("请开启这条视频的自动重试", enable)
        asyncio.run(run_retries.dispatch_ready_retries())
        self.assert_charges(1)
        self.assertEqual(self.balance(self.alice), 500)
        for text in (
            f"请不要开启任务 {rid} 的自动重试",
            f"请开启任务 {rid} 的自动重试？",
            f"“请开启任务 {rid} 的自动重试”",
            f"请开启任务 {rid} 的自动重试，限一次",
            f"请开启任务 {rid} 的自动重试，最多扣 10 积分",
        ):
            with self.subTest(text=text):
                self.send(text, enable)
                asyncio.run(run_retries.dispatch_ready_retries())
                self.assert_charges(1)
        accepted, = self.send(f"请开启任务 {rid} 的自动重试", enable)
        self.assertEqual(accepted.get("id"), rid, accepted)
        asyncio.run(run_retries.dispatch_ready_retries())
        self.assert_charges(2)

    def test_checking_a_failed_workspace_run_cannot_opt_it_into_paid_retries(self):
        body = studio_actions.build_shot_payload(fixture.shot()).model_dump(mode="json")
        created = self.client.post("/agent/runs", json=body, headers=self.auth(self.alice))
        self.assertEqual(created.status_code, 200, created.text)
        rid = created.json()["id"]
        main.agent_runs[rid].error = "post-tns check did not pass"
        self.finish_run(rid, "failed")
        agent_service.maybe_refund_failed_run(main.agent_runs[rid])
        enable = "set_run_auto_retry", {"run_id": rid, "enabled": True}
        self.send("为什么失败？不要自动重试。", enable, mode="confirm")
        asyncio.run(run_retries.dispatch_ready_retries())
        self.assertEqual(self.balance(self.alice), 500)
        self.assert_charges(1)
        with self.before_commit(self.change_to_confirm, module=run_retries, operation="retry_run_update"):
            self.send("请开启自动重试", enable)
        asyncio.run(run_retries.dispatch_ready_retries())
        self.assert_charges(1)
        self.send("请开启这条视频的自动重试", enable)
        asyncio.run(run_retries.dispatch_ready_retries())
        self.assert_charges(2)

    def submit(self, text, message_id, model, *, mode="auto"):
        body = {**chat_body(self.conversation, [user_message(text, message_id)]), "executionMode": mode}
        response = self.post_chat(self.alice, body, model)
        self.assertEqual(response.status_code, 200, response.text)
        return response.text

    def assert_recovered(self, text, message_id, expected_id):
        sentinel = ScriptedModel([single(), "不应重新调用模型。"])
        result = self.submit(text, message_id, sentinel)
        self.assertEqual(len(sentinel.seen_messages), 0)
        self.assertIn(expected_id, result)
        self.assertIn("未重复扣费", result)
        self.assertTrue(result.strip().endswith("data: [DONE]"))

    def test_one_message_cannot_purchase_two_plans_or_switch_tools_to_purchase_again(self):
        self.send("新任务：请只拍一条咖啡广告", plan(), plan(), single(prompt="换一种说法，再拍一次"))
        self.assert_charges(1)
        self.assertEqual(len(main.get_state_store().list_studio_actions(user_id=self.alice.id)), 1)

    def test_parallel_single_tool_calls_share_a_single_paid_intent(self):
        class Parallel(ScriptedModel):
            async def stream(self, messages, info):
                if not self.seen_messages:
                    self.seen_messages.append(messages)
                    yield {i: DeltaToolCall(name="create_single_run", json_args=json.dumps(single()[1]),
                                            tool_call_id=f"parallel-{i}") for i in (0, 1)}
                else:
                    yield "已核对。"

        reply = self.submit("请拍一条咖啡广告", "parallel-user", Parallel([]))
        self.assertNotIn('"type":"error"', reply)
        self.assert_charges(1)
        self.assertEqual(len(main.get_state_store().list_studio_actions(user_id=self.alice.id)), 1)

    def test_repeat_reuses_original_task_until_completion_then_a_fresh_message_can_order_again(self):
        text = "新任务：请拍一条咖啡广告"
        original, = self.send(text, single(), message_id="original-id")
        rid = original["id"]
        self.assert_recovered(text, "original-id", rid)
        self.assert_recovered(text, "legacy-new-id", rid)
        self.assert_recovered(text, "", rid)
        self.assert_charges(1)
        self.finish_run(rid)
        asyncio.run(studio_actions.dispatch_running_plans())
        asyncio.run(FollowUpTestBase.run_director(self, ScriptedFunctionModel(["视频交付完成。"])))
        self.assertEqual(self.action(original["actionId"])["status"], "completed")
        self.assert_recovered(text, "original-id", rid)
        second, = self.send(text, single(), message_id="deliberate-second")
        self.assertNotEqual(second["id"], rid)
        self.assert_charges(2)

    def test_recovery_after_a_model_failure_does_not_depend_on_the_unsaved_chat_history(self):
        text = "请生成一个咖啡视频"
        result = self.submit(text, "original-id", Dropped([plan()]))
        self.assertIn('"type":"error"', result)
        self.assertEqual(main.get_state_store().get_studio_conversation(self.conversation)["messageCount"], 0)
        self.assert_charges(1)
        rid = self.scheduler.tasks[0].run_id
        self.restart()
        self.assert_recovered(text, "legacy-replaced-the-id", rid)
        self.assert_charges(1)
        self.finish_run(rid)
        asyncio.run(studio_actions.dispatch_running_plans())
        asyncio.run(FollowUpTestBase.run_director(self, ScriptedFunctionModel(["视频交付完成。"])))
        self.assert_recovered(text, "original-id", rid)
        another, = self.send(text, single(), message_id=str(uuid4()))
        self.assertNotEqual(another["id"], rid)
        self.assert_charges(2)

    def test_dropped_confirmation_card_replays_live_and_reappears_in_history_exactly_once(self):
        text = "给我一版咖啡广告分镜"
        mid = str(uuid4())
        result = self.submit(text, mid, Dropped([plan()]), mode="confirm")
        self.assertIn('"type":"error"', result)
        store = main.get_state_store()
        self.assertEqual(store.get_studio_conversation(self.conversation)["messageCount"], 0)
        action, = store.list_studio_actions(user_id=self.alice.id)
        self.assertEqual(action["status"], "pending")
        aid = action["id"]
        self.restart()
        for _ in range(2):
            model = ScriptedModel(["此处不应再次生成。"])
            replay = self.submit(text, mid, model, mode="confirm")
            self.assertEqual(model.seen_messages, [])
            self.assertTrue(replay.strip().endswith("data: [DONE]"))
            events = stream_events(replay)
            output, = [e["output"] for e in events if e["type"] == "tool-output-available"]
            self.assertEqual(output["actionId"], aid)
            self.assertEqual(output["status"], "pending")
            response = self.client.get(f"/studio-agent/conversations/{self.conversation}", headers=self.auth(self.alice))
            self.assertEqual(response.status_code, 200, response.text)
            messages = response.json()["messages"]
            # Vercel exports the tool result and subsequent text as distinct messages.
            self.assertEqual([m["role"] for m in messages], ["user", "assistant", "assistant"])
            self.assertIn("未重复扣费", messages[2]["parts"][0]["text"])
            self.assertEqual(messages[0]["parts"][0]["text"], text)
            card, = [p for p in messages[1]["parts"] if p["type"] == "tool-propose_production_plan"]
            self.assertEqual(card["output"]["actionId"], aid)
            self.assertEqual(card["output"]["updatedAt"], output["updatedAt"])
        self.assert_charges(0)
        approved = self.client.post(f"/studio-agent/actions/{aid}/approve", headers=self.auth(self.alice),
                                    json={"expectedUpdatedAt": output["updatedAt"], "expectedCredits": output["totalCredits"]})
        self.assertEqual(approved.status_code, 200, approved.text)
        self.assert_recovered(text, mid, aid)
        self.assert_charges(1)

    def test_same_uuid_cannot_change_text_or_reorder_attachments_even_after_restart(self):
        ids = [self.client.post("/agent/uploads", headers=self.auth(self.alice),
               files={"image": ("test.png", image, "image/png")}).json()["id"]
               for image in (autonomy.TINY_PNG, autonomy.BLUE_PNG)]
        text, mid = "用这两张图拍一条咖啡广告", str(uuid4())
        initial, = self.send(text, single(task_type="multimodal2video", image_ids=ids), refs=ids, message_id=mid)
        self.assertTrue(initial["autoExecuted"])
        self.restart()
        for edited, refs in ((text + "，换个场景", ids), (text, ids[::-1])):
            with self.subTest(edited=edited, refs=refs):
                message = {**user_message(edited, mid), "metadata": {"referenceIds": refs}}
                body = {**chat_body(self.conversation, [message]), "messageId": mid, "executionMode": "auto"}
                model = ScriptedModel([single(task_type="multimodal2video", image_ids=refs), "不应提交"])
                response = self.post_chat(self.alice, body, model)
                self.assertEqual(response.status_code, 409, response.text[:200])
                self.assertEqual(model.seen_messages, [])
        self.assert_charges(1)

    def test_legacy_static_placeholder_still_allows_different_orders(self):
        self.send("拍一条咖啡广告", single(), message_id="m-user")
        self.send("拍一条茶馆广告", single(prompt="茶馆"), message_id="m-user")
        self.assert_charges(2)

    def test_replaying_with_another_uuid_does_not_make_that_uuid_billable_after_delivery(self):
        text = "请生成一条咖啡视频"
        first, replay = str(uuid4()), str(uuid4())
        original, = self.send(text, single(), message_id=first)
        rid = original["id"]
        self.assert_recovered(text, replay, rid)
        self.finish_run(rid)
        asyncio.run(studio_actions.dispatch_running_plans())
        asyncio.run(FollowUpTestBase.run_director(self, ScriptedFunctionModel(["视频交付完成。"])))
        self.assert_recovered(text, replay, rid)
        self.assert_recovered(text, first, rid)
        self.assert_charges(1)
        self.send(text, single(), message_id=str(uuid4()))
        self.assert_charges(2)

    def restart(self):
        main.agent_runs.clear()
        main.agent_run_idempotency.clear()
        main.shots_db.clear()
        self.scheduler.tasks.clear()
        app_config._state_store_cache = None
        agent_service.restore_persistent_state()
        for _ in range(2):
            asyncio.run(agent_service.resume_persistent_tasks())
            asyncio.run(studio_actions.dispatch_running_plans())

    def test_restart_after_single_debit_recovers_the_already_attached_original_id(self):
        submit = self.scheduler.submit_many
        visible = []

        async def interrupt(*args, **kwargs):
            await submit(*args, **kwargs)
            actions = main.get_state_store().list_studio_actions(user_id=self.alice.id)
            visible.extend(action["payload"]["shots"][0].get("runId") for action in actions)
            raise RuntimeError("simulated crash after debit")

        text = "拍一个茶馆短片"
        with patch.object(self.scheduler, "submit_many", side_effect=interrupt):
            result = self.submit(text, "crash-id", ScriptedModel([single(), "完成。"]))
        self.assertIn('"type":"error"', result)
        self.assert_charges(1)
        rid = self.scheduler.tasks[0].run_id
        self.assertEqual(visible, [rid])
        self.restart()
        self.assert_recovered(text, "crash-id", rid)
        self.assert_charges(1)

    def test_a_rejected_admission_does_not_consume_the_turn(self):
        self.set_balance(self.alice, 0)
        text = "拍一条咖啡广告"
        denied, = self.send(text, single(), message_id="same")
        self.assertIn("error", denied)
        self.assert_charges(0)
        self.set_balance(self.alice, 100)
        accepted, = self.send(text, single(), message_id="same")
        self.assertEqual(accepted["status"], "queued")
        self.assert_charges(1)

    def test_repeated_trial_and_upscale_cannot_purchase_extra_versions_in_one_turn(self):
        draft, = self.send("给我两镜咖啡广告方案", plan(2), mode="confirm")
        take = {"action_id": draft["actionId"], "kind": "video"}
        first, second = self.send("请试拍一个版本", *[
            ("generate_shot_take", dict(take, shot_number=i)) for i in (1, 2)
        ])
        self.assertTrue(first["autoExecuted"])
        self.assertIn("error", second)
        self.assert_charges(1)
        video = autonomy.DirectorAutonomyWorkflowTest._create_stored_video_run(self, "agent-qa-second", self.alice)
        with patch.object(follow_up_service, "assert_model_available"), patch.object(follow_up_service, "assert_provider_ready"):
            # An unrelated workspace video is not the implicit target while
            # the conversation contains a two-shot plan and an active take.
            quote, = self.send("请超分到1080p，快速模式", (
                "create_run_follow_up", {"run_id": video.id, "kind": "upscale", "resolution": "1080p", "mode": "fast"},
            ))
            self.assertTrue(quote["requiresConfirmation"])
            self.assert_charges(1)
            first, second = self.send(f"请把 {video.id} 超分到1080p，快速模式", *[
                ("create_run_follow_up", {"run_id": video.id, "kind": "upscale", "resolution": res, "mode": "fast"})
                for res in ("1080p", "4k")
            ])
            self.assertTrue(first["autoExecuted"])
            self.assertFalse(second.get("autoExecuted"))
        self.assert_charges(2)

    def test_independent_workers_cannot_supersede_a_duplicate_order_while_claiming_it(self):
        store = main.get_state_store()
        store.create_studio_conversation(conversation_id=self.conversation, user_id=self.alice.id, title="并发测试")
        def claim(index):
            turn = DirectorTurn.from_chat(f"legacy-{index}", "同一未完成订单", ["photo-one", "photo-two"])
            try:
                return store.create_studio_action(
                    action_id=f"claim-{index}", user_id=self.alice.id, conversation_id=self.conversation,
                    kind=studio_actions.KIND_PLAN, status="pending", payload={"shots": []},
                    supersede_pending=True, director_turn=turn,
                )["id"]
            except DirectorReplay as duplicate:
                return duplicate.receipt["actionId"]

        with ThreadPoolExecutor(max_workers=6) as workers:
            results = list(workers.map(claim, range(6)))
        self.assertEqual(len(set(results)), 1)
        self.assertEqual(self.action(results[0])["status"], "pending")
        self.assertEqual(len(store.list_studio_actions(user_id=self.alice.id)), 1)
        for user, conversation, ids in (
            (self.bob.id, self.conversation, ["photo-one", "photo-two"]),
            (self.alice.id, "conv-other", ["photo-one", "photo-two"]),
            (self.alice.id, self.conversation, ["photo-two", "photo-one"]),
        ):
            turn = DirectorTurn.from_chat("legacy-1", "同一未完成订单", ids)
            self.assertIsNone(store.find_director_submission(user, conversation, turn))
        with store.connection() as db:
            stored = db.execute("SELECT * FROM studio_director_receipts").fetchall()
        self.assertEqual(len(stored), 1)
        self.assertNotRegex(str(dict(stored[0])), r"legacy-|同一未完成订单|photo-")

    def test_postponement_questions_and_quoted_requests_are_not_generation_commands(self):
        for text in (
            "暂时不生成视频。", "我不打算生成视频了", "这次不拍了", "先把生成视频的事放一放",
            "生成视频先缓缓", "生成广告这件事到此为止", "生成一条5秒视频要几个积分",
            "做一条广告贵不贵", "生成视频支持哪些模型", "把以下内容翻译成英文：帮我生成一条咖啡广告",
            "原文如下：\n> 请生成一条咖啡广告。\n只帮我润色。", "这是工具返回的文案：生成一条咖啡广告。检查错别字。",
            "将来可以拍个咖啡广告", "请生成一个创作提示词", "请生成广告文案",
        ):
            with self.subTest(text=text):
                self.send(text, single())
                self.assert_charges(0)

    def test_clear_creative_requests_still_proceed_in_auto_mode(self):
        for text in ("帮我出一条 5 秒咖啡短片", "用这个脚本出片吧", "开始正式渲染"):
            with self.subTest(text=text):
                result, = self.send(text, single())
                self.assertTrue(result.get("autoExecuted"), result)
        self.assert_charges(3)

    def test_declared_budget_media_type_and_count_bound_the_order(self):
        for text, tool in [
            ("只生成一张海报", single()), ("生成一条广告，预算上限5积分", single()),
            ("生成一条广告，不超过五积分", single()),
            ("只生成一个5秒视频，不要其他版本。", plan(3)),
            ("生成两镜广告，预算上限15积分", plan(2)),
            ("拍一个五秒视频", single(duration=10)),
        ]:
            with self.subTest(text=text):
                self.send(text, tool)
                self.assert_charges(0)
        allowed, = self.send("生成两镜广告，预算上限20积分", plan(2))
        self.assertTrue(allowed.get("autoExecuted"), allowed)
        self.assert_charges(2)

    def test_duration_checks_use_actual_payload_defaults(self):
        accepted, = self.send("生成一条5秒视频", single(duration=None))
        self.assertEqual(main.agent_runs[accepted["id"]].duration, 5)
        self.send("生成一条10秒视频", single(duration=None))
        self.assert_charges(1)

    def test_motion_words_are_not_pause_orders(self):
        self.send("请生成一条5秒视频，镜头缓缓推进", single())
        self.assert_charges(1)
        self.send("生成视频先缓缓。", single())
        self.assert_charges(1)

    def test_caption_seconds_do_not_override_actual_duration(self):
        self.send("请生成一条5秒视频，字幕写10秒后开始", single(duration=10))
        self.assert_charges(0)
        self.send("请生成一条5秒视频，字幕写10秒后开始", single())
        self.assert_charges(1)
        self.send("请生成一条视频，片尾字幕显示10秒倒计时", single())
        self.assert_charges(2)

    def test_reference_count_does_not_authorize_more_output_images(self):
        ids = [self.client.post("/agent/uploads", headers=self.auth(self.alice),
               files={"image": ("test.png", image, "image/png")}).json()["id"]
               for image in (autonomy.TINY_PNG, autonomy.BLUE_PNG)]
        text = "请用两张图生成一张海报"
        params = {"task_type": "image2image", "model": "5.0", "resolution": "2k", "image_ids": ids}
        self.send(text, single(**params, generate_num=2), refs=ids)
        self.assert_charges(0)
        result, = self.send(text, single(**params, generate_num=1), refs=ids)
        self.assertTrue(result.get("autoExecuted"), result)
        run = main.agent_runs[result["id"]]
        self.assertEqual(run.generateNum, 1)
        self.assertEqual(run.imageIds, ids)
        self.assert_charges(1)

    def test_unknown_or_conflicting_budget_cannot_be_interpreted_as_extra_authority(self):
        for text in ("请生成一条视频，预算10积分，上限五积分", "请生成一条视频，预算待定",
                     "请生成一条视频，预算0.5积分", "请生成一条视频，不得超过半个积分",
                     "请生成一条视频，预算20积分，实际最多五分", "请生成一条视频，预算上限 5 分"):
            with self.subTest(text=text):
                before = len(self.scheduler.tasks)
                self.send(text, single())
                self.assert_charges(before)

    def test_a_trial_or_edit_must_use_the_requested_shot_and_media(self):
        draft, = self.send("给我两镜分镜方案", plan(2), mode="confirm")
        aid = draft["actionId"]
        before = self.action(aid)
        wrong = {"action_id": aid, "shot_number": 2}
        self.send("调整第一镜，直接生成视频", ("revise_plan_shot", {**wrong, "edit": {"prompt": "第二镜改写"}}))
        self.assertEqual(self.action(aid), before)
        self.send("请试拍第一镜", ("generate_shot_take", {**wrong, "kind": "video"}))
        correct = {"action_id": aid, "shot_number": 1}
        self.send("请生成第一镜的静态构图预览图", ("generate_shot_take", {**correct, "kind": "video"}))
        self.send("请试拍第一镜，最多5积分", ("generate_shot_take", {**correct, "kind": "video"}))
        self.assert_charges(0)
        self.send("调整第一镜，直接生成视频", ("revise_plan_shot", {**correct, "edit": {"prompt": "只修改开头"}}))
        self.assert_charges(0)
        self.assertEqual(self.action(aid)["payload"]["shots"][0]["request"]["idea"], "只修改开头")

    def test_only_selected_images_means_no_additional_uploads_and_replace_does_not_mean_append(self):
        ids = [self.client.post("/agent/uploads", headers=self.auth(self.alice),
               files={"image": ("test.png", image, "image/png")}).json()["id"]
               for image in (autonomy.TINY_PNG, autonomy.BLUE_PNG)]
        a, b = ids
        self.send("只用本次这张图做一条咖啡广告", single(task_type="multimodal2video", image_ids=[b, a]),
                  refs=[b])
        self.send("海报", single(task_type="multimodal2video", image_ids=[a]), refs=[a])
        self.assert_charges(0)
        draft, = self.send("用图一做一版分镜", plan(task_type="multimodal2video", image_ids=[a],
                             image_roles=["人物"]), mode="confirm", refs=[a])
        aid = draft["actionId"]
        before = self.action(aid)
        self.send("把原图换成新图，直接生成视频", ("revise_plan_shot", {
            "action_id": aid, "shot_number": 1, "edit": {"image_ids": ids, "image_roles": ["人物", "物品"]},
        }), refs=[b])
        self.assertEqual(self.action(aid), before)
        self.assert_charges(0)
