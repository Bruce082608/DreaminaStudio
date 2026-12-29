"""Real chat streams, isolated SQLite, a scripted model and no generation provider."""

import asyncio
import unittest
from unittest.mock import patch

from backend import agent_service, follow_up_service, main, run_retries, studio_actions
from backend import test_studio_actions as fixture
from backend import test_studio_director_autonomy as autonomy
from backend.test_studio_agent import ScriptedModel, chat_body, stream_events, user_message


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
        self.send("请开启这条视频的自动重试", enable)
        asyncio.run(run_retries.dispatch_ready_retries())
        self.assert_charges(2)
