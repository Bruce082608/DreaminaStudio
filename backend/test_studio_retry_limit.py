"""Production per-shot dispatch and director follow-up at the retry limit."""

import asyncio
import sqlite3
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from fastapi import HTTPException

from backend import agent_service, app_config, history_service, main, run_retries, studio_actions, studio_agent, studio_director
from backend.test_studio_actions import shot
from backend.test_studio_director_autonomy import TINY_PNG
from backend.test_studio_followup import FollowUpTestBase, ScriptedFunctionModel


class RetryLimitTest(FollowUpTestBase, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.start_followup()
        self.store = main.get_state_store()
        self.store.set_studio_conversation_options(
            conversation_id=self.conversation_id, user_id=self.alice.id, execution_mode="auto", reasoning_effort="high",
        )

    async def asyncTearDown(self):
        self.stop_followup()

    async def start_plan(self, count=1, *, auto=True, **options):
        result = studio_actions.propose_plan(
            self.alice, self.conversation_id, "茶馆", "午后开门", [shot() for _ in range(count)],
            auto_execute=auto, **options,
        )
        self.assertNotIn("error", result, result)
        await studio_actions.approve(result["actionId"], self.alice, expected_credits=result["totalCredits"],
                                     phase=result.get("phase"))
        return result["actionId"]

    def fail_refunded(self, action_id, number=0, error="post-tns check did not pass"):
        run_id = self.action(action_id)["payload"]["shots"][number]["runId"]
        self.fail_run(run_id, error)
        agent_service.maybe_refund_failed_run(main.agent_runs[run_id])
        return run_id

    def advance_to_limit(self, action_id, *indices):
        payload = self.action(action_id)["payload"]
        for index in indices or (0,):
            payload["shots"][index].update(attempt=studio_actions.MAX_AUTO_RETRIES, autoRetries=studio_actions.MAX_AUTO_RETRIES)
        self.store.update_studio_action(action_id, payload=payload)

    async def test_novel_input_failure_needs_a_user_edit_even_after_reloading_the_ledger(self):
        action_id = await self.start_plan()
        self.fail_refunded(action_id, error="输入内容未通过即梦内容审核，请调整提示词或参考素材")
        await studio_actions.dispatch_plan(action_id, per_shot=True)
        agent_service.restore_persistent_state()
        await studio_actions.dispatch_running_plans()
        self.assertEqual(len(self.scheduler.tasks), 1)
        action = self.action(action_id)
        self.assertEqual(action["status"], "partial")
        self.assertIn("修改", action["payload"]["pauseReason"])
        self.assertEqual(self.balance(self.alice), 500)

    async def test_cli_parameter_range_does_not_trigger_an_identical_paid_retry(self):
        action_id = await self.start_plan()
        self.fail_refunded(action_id, error="即梦 CLI 命令失败：duration must be between 4 and 30")
        await studio_actions.dispatch_plan(action_id, per_shot=True)
        self.assertEqual(len(self.scheduler.tasks), 1)
        self.assertEqual(self.action(action_id)["status"], "partial")
        self.assertEqual(self.balance(self.alice), 500)

    async def test_three_full_rounds_keep_charging_once_until_delivery_without_growing_the_prompt(self):
        roles = ["茶壶", "茶杯", "庭院"]
        ids = [self.add_reference(f"ref-round-{i}", self.alice, name=f"{role}.png").id
               for i, role in enumerate(roles)]
        plan = studio_actions.propose_plan(self.alice, self.conversation_id, "茶馆", "", [
            shot(task_type="multimodal2video", prompt="@庭院里，@茶壶向@茶杯倒茶。", image_ids=ids, image_roles=roles),
        ], auto_execute=True)
        action_id = plan["actionId"]
        await studio_actions.approve(action_id, self.alice, expected_credits=plan["totalCredits"])
        for _ in range(studio_actions.MAX_AUTO_RETRIES):
            self.fail_refunded(action_id)
            await studio_actions.dispatch_plan(action_id, per_shot=True)
            self.assertFalse(studio_actions.plans_waiting_for_director())
        final_id = self.fail_refunded(action_id)
        await studio_actions.dispatch_running_plans()
        self.assertEqual(self.action(action_id)["status"], "partial")
        main.agent_runs.clear()
        with patch.object(app_config, "STUDIO_AGENT_ENABLED", False):
            self.assertEqual(await self.run_director(ScriptedFunctionModel([])), 0)
        await studio_actions.dispatch_running_plans()
        original = self.action(action_id)["payload"]["shots"][0]["request"]
        director = ScriptedFunctionModel(['{"1":"motion"}'])
        self.assertEqual(await self.run_director(director), 1)
        self.assertIn("已用完 30 次自动重试", director.seen[0][-1].parts[0].content)
        self.assertNotIn("系统也会安排", director.seen[0][-1].parts[0].content)
        self.assertEqual(director.tool_names[0], [])
        self.assertIn("已安排第 2 轮生成", self.stored_messages()[-1].parts[0].content)
        self.assertEqual(len(self.scheduler.tasks), 32)
        await studio_actions.dispatch_running_plans()
        self.assertEqual(await self.run_director(ScriptedFunctionModel([])), 0)
        current = self.action(action_id)["payload"]
        tuned = current["shots"][0]
        self.assertNotEqual(tuned["runId"], final_id)
        self.assertEqual(tuned["autoRetries"], 31)
        self.assertEqual(tuned["history"][-1]["prompt"], original["idea"])
        self.assertEqual(tuned["request"], {**original, "idea": original["idea"] + "\n" + studio_actions.TUNING_NOTES["motion"]})
        self.assertEqual(main.agent_runs[tuned["runId"]].idea, tuned["request"]["idea"])
        self.assertFalse(current["events"])
        for round_number in (2, 3):
            prompt = tuned["request"]["idea"]
            for _ in range(studio_actions.MAX_AUTO_RETRIES):
                self.fail_refunded(action_id)
                await studio_actions.dispatch_running_plans()
                self.assertFalse(studio_actions.plans_waiting_for_director())
                current = self.action(action_id)["payload"]["shots"][0]
                self.assertEqual(current["request"]["idea"], prompt)
            self.fail_refunded(action_id)
            await studio_actions.dispatch_running_plans()
            main.agent_runs.clear()
            director = ScriptedFunctionModel(['{"1":"motion"}'])
            self.assertEqual(await self.run_director(director), 1)
            tuned = self.action(action_id)["payload"]["shots"][0]
            self.assertEqual(tuned["autoRetries"], 31 * round_number)
            self.assertEqual(tuned["attempt"], 31 * round_number)
            self.assertEqual(tuned["tuningRounds"], round_number)
            self.assertEqual(studio_actions._auto_retries_left(tuned), 30)
            self.assertNotEqual(tuned["request"]["idea"], prompt)
            self.assertEqual(tuned["request"]["idea"], original["idea"] + "\n" + studio_actions.TUNING_NOTES[tuned["limitTuning"]])
            self.assertEqual(self.balance(self.alice), 500 - tuned["credits"])
            self.assertLessEqual(len(tuned["history"]), studio_actions.MAX_SHOT_HISTORY)
        self.finish_run(tuned["runId"])
        await studio_actions.dispatch_running_plans()
        self.assertEqual(await self.run_director(ScriptedFunctionModel(["成片已交付。"])), 1)
        self.assertEqual(self.action(action_id)["status"], "completed")
        self.assertTrue(self.action(action_id)["payload"]["delivered"])
        self.assertFalse(await self.run_director(ScriptedFunctionModel([])))
        self.assertEqual(len(self.scheduler.tasks), 94)
        runs = self.store.list_agent_runs(user_id=self.alice.id)
        self.assertEqual(len({r["idempotencyKey"] for r in runs}), 94)
        allowed = {original["idea"], *(original["idea"] + "\n" + note for note in studio_actions.TUNING_NOTES.values())}
        for run in runs:
            self.assertEqual((run["imageIds"], run["imageRoles"]), (ids, roles))
            self.assertEqual(run["taskType"], "multimodal2video")
            self.assertIn(run["idea"], allowed)
            self.assertIn("庭院@image_file_3里，茶壶@image_file_1向茶杯@image_file_2", run["scenes"][0]["prompt"])
        self.assertEqual(self.balance(self.alice), 500 - tuned["credits"])

    async def test_dispatch_refuses_changed_slots_even_after_server_restart(self):
        ids = [self.add_reference(f"ref-guard-{i}", self.alice).id for i in range(2)]
        plan = studio_actions.propose_plan(self.alice, self.conversation_id, "茶馆", "", [
            shot(task_type="multimodal2video", image_ids=ids, image_roles=["茶杯", "庭院"]),
        ], auto_execute=True)
        action_id = plan["actionId"]
        await studio_actions.approve(action_id, self.alice, expected_credits=plan["totalCredits"])
        self.fail_refunded(action_id)
        state = self.action(action_id)["payload"]
        state["shots"][0]["request"]["imageIds"].reverse()
        self.store.update_studio_action(action_id, payload=state)
        main.agent_runs.clear()
        await studio_actions.dispatch_running_plans()
        current = self.action(action_id)
        self.assertEqual(current["status"], "partial")
        self.assertIn("与原方案不符", current["payload"]["pauseReason"])
        self.assertEqual(self.balance(self.alice), 500)
        self.assertEqual(len(self.scheduler.tasks), 1)

    async def test_four_exhausted_shots_are_reported_together_without_a_nudge(self):
        with patch.object(app_config, "MAX_ACTIVE_RUNS_PER_USER", 4):
            action_id = await self.start_plan(4)
        self.advance_to_limit(action_id, 0, 1, 2, 3)
        for index in range(4):
            self.fail_refunded(action_id, index)
        await asyncio.gather(studio_actions.dispatch_plan(action_id), studio_actions.dispatch_plan(action_id))
        self.assertEqual(len(self.action(action_id)["payload"]["events"]), 4)
        studio_agent.active_conversations.add(self.conversation_id)
        self.assertEqual(await self.run_director(ScriptedFunctionModel([])), 0)
        studio_agent.active_conversations.clear()
        director = ScriptedFunctionModel(['{"1":"detail","2":"space","3":"motion","4":"continuity"}'])
        with patch.object(app_config, "MAX_ACTIVE_RUNS_PER_USER", 4):
            self.assertEqual(await self.run_director(director), 1)
        self.assertEqual(len(self.stored_messages()), 2)
        self.assertEqual(len(self.scheduler.tasks), 8)
        self.assertFalse(self.action(action_id)["payload"]["events"])

    async def test_confirm_shots_are_reported_without_an_extra_charge(self):
        action_id = await self.start_plan(auto=False)
        self.advance_to_limit(action_id)
        self.fail_refunded(action_id)
        await studio_actions.dispatch_running_plans()
        self.assertEqual(await self.run_director(ScriptedFunctionModel(["达到上限，已暂停。"])), 1)
        self.assertEqual(len(self.scheduler.tasks), 1)
        self.assertEqual(self.balance(self.alice), 500)
        self.assertEqual(self.action(action_id)["status"], "partial")

    async def test_switch_to_confirm_does_not_start_another_auto_round(self):
        action_id = await self.start_plan()
        self.advance_to_limit(action_id)
        self.fail_refunded(action_id)
        await studio_actions.dispatch_running_plans()
        self.store.set_studio_conversation_options(
            conversation_id=self.conversation_id, user_id=self.alice.id, execution_mode="confirm", reasoning_effort="high",
        )
        await self.run_director(ScriptedFunctionModel(["已切换确认模式，等待用户决定。"]))
        self.assertEqual(len(self.scheduler.tasks), 1)
        self.assertEqual(self.balance(self.alice), 500)

    async def test_full_length_prompt_never_gets_truncated_and_still_begins_next_round(self):
        prompt = "茶" * 5000
        plan = studio_actions.propose_plan(self.alice, self.conversation_id, "海报", "", [shot(prompt=prompt)], auto_execute=True)
        action_id = plan["actionId"]
        await studio_actions.approve(action_id, self.alice, expected_credits=plan["totalCredits"])
        self.advance_to_limit(action_id)
        self.fail_refunded(action_id)
        await studio_actions.dispatch_running_plans()
        await self.run_director(ScriptedFunctionModel(["{}"]))
        current = self.action(action_id)["payload"]["shots"][0]
        self.assertEqual(current["request"]["idea"], prompt)
        self.assertEqual(current["tuningRounds"], 1)
        self.assertEqual(len(self.scheduler.tasks), 2)

    async def test_late_success_supersedes_exhaustion_and_delivers_without_another_charge(self):
        action_id = await self.start_plan()
        self.advance_to_limit(action_id)
        run_id = self.fail_refunded(action_id)
        await studio_actions.dispatch_running_plans()
        self.finish_run(run_id)
        await studio_actions.dispatch_running_plans()
        events = self.action(action_id)["payload"]["events"]
        self.assertEqual([event["type"] for event in events], ["all_succeeded"])
        await self.run_director(ScriptedFunctionModel(["已交付。"]))
        self.assertEqual(self.action(action_id)["status"], "completed")
        self.assertEqual(len(self.scheduler.tasks), 1)

    async def test_scene_input_error_is_not_hidden_by_a_generic_run_failure(self):
        action_id = await self.start_plan()
        original = self.fail_refunded(action_id, error="生成失败")
        run = main.agent_runs[original]
        run.scenes[0].error = "missing duration metadata"
        agent_service.persist_runtime_state(run)
        await studio_actions.dispatch_plan(action_id)
        current = self.action(action_id)
        self.assertEqual(len(self.scheduler.tasks), 1)
        self.assertIn("修改", current["payload"]["pauseReason"])
        self.assertEqual(current["payload"]["shots"][0]["runId"], original)

    async def test_prepared_parameter_retry_from_an_older_server_is_withdrawn_after_restart(self):
        action_id = await self.start_plan()
        original = self.fail_refunded(action_id, error="MiniMax 参数校验未通过")
        with (
            patch.object(studio_actions, "failure_allows_auto_retry", return_value=True),
            patch.object(studio_actions.video_service, "create_run", side_effect=HTTPException(503, "队列已满")),
        ):
            await studio_actions.dispatch_plan(action_id)
        self.assertTrue(self.action(action_id)["payload"]["shots"][0]["autoRetryPending"])
        main.agent_runs.clear()
        main.agent_run_idempotency.clear()
        for _ in range(2):
            await studio_actions.dispatch_plan(action_id)
        current = self.action(action_id)
        self.assertEqual(len(self.scheduler.tasks), 1)
        self.assertEqual(current["status"], "partial")
        self.assertIn("修改", current["payload"]["pauseReason"])
        self.assertEqual(current["payload"]["shots"][0]["runId"], original)
        self.assertEqual(self.balance(self.alice), 500)

    async def test_parameter_rejection_arriving_during_admission_rolls_back_an_automatic_retry(self):
        action_id = await self.start_plan()
        original = self.fail_refunded(action_id)
        submit = self.scheduler.submit_many

        async def latest_reason(*args, **kwargs):
            prior = self.store.get_agent_run(original)
            prior["error"] = "方舟参数校验未通过"
            self.store.upsert_agent_run(prior)
            return await submit(*args, **kwargs)

        with patch.object(self.scheduler, "submit_many", side_effect=latest_reason):
            await studio_actions.dispatch_plan(action_id)
        self.assertEqual(len(self.scheduler.tasks), 1)
        self.assertEqual(self.balance(self.alice), 500)
        current = self.action(action_id)
        self.assertIn("修改", current["payload"]["pauseReason"])
        self.assertEqual(current["payload"]["shots"][0]["runId"], original)
        self.assertEqual(len(self.store.list_credit_transactions(user_id=self.alice.id)), 2)

    async def test_late_success_with_a_prepared_retry_survives_restart_without_resubmission(self):
        action_id = await self.start_plan()
        original = self.fail_refunded(action_id)
        with patch.object(studio_actions.video_service, "create_run", side_effect=HTTPException(503, "队列已满")):
            await studio_actions.dispatch_plan(action_id)
        self.assertTrue(self.action(action_id)["payload"]["shots"][0]["autoRetryPending"])
        self.finish_run(original)
        main.agent_runs.clear()
        main.agent_run_idempotency.clear()
        await asyncio.gather(studio_actions.dispatch_plan(action_id), studio_actions.dispatch_plan(action_id))
        current = self.action(action_id)["payload"]["shots"][0]
        self.assertEqual(len(self.scheduler.tasks), 1)
        self.assertEqual((current["runId"], current["outcome"], current["autoRetries"]), (original, "succeeded", 0))
        self.assertFalse(current.get("history"))
        await self.run_director(ScriptedFunctionModel(["已交付。"]))
        self.assertEqual(self.action(action_id)["status"], "completed")

    async def test_late_success_while_waiting_for_the_retry_debit_withdraws_the_retry(self):
        action_id = await self.start_plan()
        original = self.fail_refunded(action_id)
        submit = self.scheduler.submit_many

        async def original_delivered(*args, **kwargs):
            self.finish_run(original)
            return await submit(*args, **kwargs)

        with patch.object(self.scheduler, "submit_many", side_effect=original_delivered):
            await studio_actions.dispatch_plan(action_id)
        self.assertEqual(len(self.scheduler.tasks), 1)
        current = self.action(action_id)["payload"]["shots"][0]
        self.assertEqual((current["runId"], current["outcome"], current["attempt"]), (original, "succeeded", 0))

    async def test_late_success_immediately_before_manual_continue_keeps_the_completed_run(self):
        action_id = await self.start_plan(autopilot=False)
        original = self.fail_refunded(action_id)
        await studio_actions.dispatch_plan(action_id)
        paused = self.action(action_id)
        self.assertEqual(paused["status"], "partial")
        self.finish_run(original)
        result = await studio_actions.approve(
            action_id, self.alice, expected_updated_at=paused["updatedAt"],
            expected_credits=paused["payload"]["totalCredits"],
        )
        self.assertEqual(len(self.scheduler.tasks), 1)
        self.assertEqual(result["shots"][0]["run"]["id"], original)
        self.assertEqual(result["status"], "completed")

    async def test_late_success_while_manual_continue_is_being_charged_keeps_the_completed_run(self):
        action_id = await self.start_plan(autopilot=False)
        original = self.fail_refunded(action_id)
        await studio_actions.dispatch_plan(action_id)
        paused = self.action(action_id)
        submit = self.scheduler.submit_many

        async def original_delivered(*args, **kwargs):
            self.finish_run(original)
            return await submit(*args, **kwargs)

        with patch.object(self.scheduler, "submit_many", side_effect=original_delivered):
            result = await studio_actions.approve(
                action_id, self.alice, expected_updated_at=paused["updatedAt"],
                expected_credits=paused["payload"]["totalCredits"],
            )
        self.assertEqual(len(self.scheduler.tasks), 1)
        self.assertEqual(result["shots"][0]["run"]["id"], original)
        self.assertEqual(result["status"], "completed")

    async def test_legacy_batch_waits_for_a_failed_refund_before_automatic_retry(self):
        plan = self.plan(count=1)
        action_id = plan["actionId"]
        approved = await studio_actions.approve(action_id, self.alice)
        original = approved["shots"][0]["run"]["id"]
        self.fail_run(original)
        run = main.agent_runs[original]
        before = self.balance(self.alice)
        with patch.object(self.store, "apply_credit_change", side_effect=sqlite3.OperationalError("database is locked")):
            with self.assertRaises(sqlite3.OperationalError):
                agent_service.maybe_refund_failed_run(run)
        self.assertFalse(self.store.get_agent_run(original).get("creditRefundedAt"))
        self.assertFalse(self.action(action_id)["payload"].get("perShotRetries"))
        await studio_actions.dispatch_running_plans()
        await self.run_director(ScriptedFunctionModel(["重试失败的分镜。"]))
        self.assertEqual((len(self.scheduler.tasks), self.balance(self.alice)), (1, before))
        current = studio_actions.action_view(self.action(action_id), self.alice)
        self.assertIn("退款", current["shots"][0]["error"])
        self.assertTrue(current["shots"][0]["refundPending"])
        self.assertTrue(studio_actions.conversation_plans(self.alice, self.conversation_id)[0]["shots"][0]["refundPending"])
        self.assertFalse(studio_actions.plans_waiting_for_director())
        agent_service.maybe_refund_failed_run(run)
        await studio_actions.dispatch_running_plans()
        await self.run_director(ScriptedFunctionModel(["已重新提交。"]))
        self.assertEqual((len(self.scheduler.tasks), self.balance(self.alice)), (2, before))

    async def test_legacy_manual_continue_waits_for_refund_after_restart(self):
        plan = self.plan(count=1, autopilot=False)
        action_id = plan["actionId"]
        approved = await studio_actions.approve(action_id, self.alice)
        original = approved["shots"][0]["run"]["id"]
        self.fail_run(original)
        before = self.balance(self.alice)
        main.agent_runs.clear()
        main.agent_run_idempotency.clear()
        await studio_actions.dispatch_running_plans()
        with self.assertRaises(HTTPException) as raised:
            await studio_actions.approve(action_id, self.alice)
        self.assertEqual(raised.exception.status_code, 409)
        self.assertIn("退款", raised.exception.detail)
        self.assertEqual((len(self.scheduler.tasks), self.balance(self.alice)), (1, before))
        agent_service.maybe_refund_failed_run(main.agent_runs[original])
        await studio_actions.dispatch_running_plans()
        await studio_actions.approve(action_id, self.alice)
        self.assertEqual((len(self.scheduler.tasks), self.balance(self.alice)), (2, before))

    async def test_stop_after_scheduler_admission_before_sqlite_commit_prevents_a_second_debit(self):
        action_id = await self.start_plan()
        original = self.fail_refunded(action_id)
        video = studio_actions.video_service
        run_blocking = video.run_blocking
        stops = []

        async def stop_at_commit(name, *args, **kwargs):
            if name == "generation_commit" and not stops:
                stops.append(asyncio.create_task(studio_actions.stop_plan_shot_retry(action_id, 0, self.alice)))
                await asyncio.sleep(0)
                self.assertIn((action_id, 0), studio_actions._stopping_shots)
            return await run_blocking(name, *args, **kwargs)

        with patch.object(video, "run_blocking", stop_at_commit):
            await studio_actions.dispatch_plan(action_id)
        self.assertEqual(len(stops), 1)
        await asyncio.gather(*stops)
        await studio_actions.dispatch_running_plans()
        self.assertEqual((len(self.scheduler.tasks), self.balance(self.alice)), (1, 500))
        current = self.action(action_id)["payload"]["shots"][0]
        self.assertEqual(current["runId"], original)
        self.assertTrue(current["autoRetryStopped"])
        self.assertCountEqual([row["type"] for row in self.store.list_credit_transactions()], ["debit", "refund"])

    async def test_restart_rejects_refund_markers_without_an_actual_ledger_refund(self):
        action_id = await self.start_plan()
        original = self.action(action_id)["payload"]["shots"][0]["runId"]
        self.fail_run(original)
        run = main.agent_runs[original]
        run.creditRefundedAt, run.creditRefund = run.updatedAt, run.creditCost
        self.store.upsert_agent_run(agent_service.agent_run_storage_payload(run))
        before = self.balance(self.alice)
        main.agent_runs.clear()
        main.agent_run_idempotency.clear()
        await studio_actions.dispatch_running_plans()
        await studio_actions.dispatch_running_plans()
        self.assertEqual((len(self.scheduler.tasks), self.balance(self.alice)), (1, before))
        self.assertTrue(self.action(action_id)["payload"]["shots"][0]["refundPending"])
        self.assertEqual([row["type"] for row in self.store.list_credit_transactions()], ["debit"])

    async def test_retry_commit_rechecks_the_original_ledger_amount_even_after_preflight(self):
        action_id = await self.start_plan()
        original = self.fail_refunded(action_id)
        list_ledger = self.store.list_credit_transactions

        def inconsistent_ledger(**options):
            rows = list_ledger(**options)
            if options.get("connection") is not None and options.get("run_id") == original:
                return [{**row, "amount": 1} if row["type"] == "refund" else row for row in rows]
            return rows

        with patch.object(self.store, "list_credit_transactions", side_effect=inconsistent_ledger):
            await studio_actions.dispatch_plan(action_id)
        self.assertEqual((len(self.scheduler.tasks), self.balance(self.alice)), (1, 500))
        self.assertEqual(self.action(action_id)["payload"]["shots"][0]["runId"], original)

    async def test_retry_debit_rechecks_refund_in_sqlite_even_when_cached_marker_is_present(self):
        action_id = await self.start_plan()
        original = self.action(action_id)["payload"]["shots"][0]["runId"]
        self.fail_run(original)
        run = main.agent_runs[original]
        before = self.balance(self.alice)
        # The persisted failure has not been refunded. Simulate a stale optimistic cache.
        run.creditRefundedAt = run.updatedAt
        run.creditRefund = run.creditCost
        self.assertFalse(self.store.get_agent_run(original).get("creditRefundedAt"))
        await studio_actions.dispatch_plan(action_id)
        await studio_actions.dispatch_plan(action_id)
        self.assertEqual((len(self.scheduler.tasks), self.balance(self.alice)), (1, before))
        current = studio_actions.action_view(self.action(action_id), self.alice)
        self.assertEqual(current["shots"][0]["run"]["id"], original)
        self.assertIn("退款", current["shots"][0]["error"])

    async def test_manual_reconciliation_blocks_continue_until_the_original_is_settled(self):
        action_id = await self.start_plan()
        run_id = self.action(action_id)["payload"]["shots"][0]["runId"]
        run = main.agent_runs[run_id]
        run.status, run.stage, run.error = "failed", "manual_reconciliation", "提交响应不确定"
        self.store.upsert_agent_run(agent_service.agent_run_storage_payload(run))
        await studio_actions.dispatch_plan(action_id)
        paused = self.action(action_id)
        balance = self.balance(self.alice)
        self.assertEqual(paused["status"], "partial")
        self.assertEqual(studio_actions.action_view(paused, self.alice)["shots"][0]["manualSettlement"], "manual_reconciliation")
        with self.assertRaises(HTTPException) as raised:
            await studio_actions.approve(action_id, self.alice, expected_credits=paused["payload"]["totalCredits"])
        self.assertEqual(raised.exception.status_code, 409)
        self.assertIn("原任务", raised.exception.detail)
        self.assertEqual(len(self.scheduler.tasks), 1)
        self.assertEqual(self.balance(self.alice), balance)
        self.finish_run(run_id)
        await studio_actions.dispatch_running_plans()
        self.assertEqual([e["type"] for e in self.action(action_id)["payload"]["events"]], ["all_succeeded"])
        await self.run_director(ScriptedFunctionModel(["已交付。"]))
        self.assertEqual(self.action(action_id)["status"], "completed")

    async def test_delivery_turn_cannot_delete_a_folder_with_the_conversations_auto_permissions(self):
        folder = history_service.create_folder(self.alice, "素材备份")["key"]
        action_id = await self.start_plan()
        self.finish_run(self.action(action_id)["payload"]["shots"][0]["runId"])
        await studio_actions.dispatch_running_plans()
        delivery = ScriptedFunctionModel([
            ("delete_output_folder", {"folder_key": folder}), "已交付。",
        ])
        await self.run_director(delivery)
        self.assertTrue(self.store.history_folder_exists(self.alice.id, folder))
        self.assertNotIn("delete_output_folder", delivery.tool_names[0])
        self.assertNotIn("create_run_follow_up", delivery.tool_names[0])
        self.assertNotIn("set_run_auto_retry", delivery.tool_names[0])
        self.assertEqual(self.action(action_id)["status"], "completed")

    async def test_manual_refund_requires_a_fresh_card_revision_even_with_an_identical_price(self):
        action_id = await self.start_plan()
        run_id = self.fail_refunded(action_id)
        run = main.agent_runs[run_id]
        run.stage = "manual_refunded"
        self.store.upsert_agent_run(agent_service.agent_run_storage_payload(run))
        await studio_actions.dispatch_plan(action_id)
        paused = self.action(action_id)
        auth = {"Authorization": "Bearer " + main.create_auth_token(self.alice.email)}
        url = f"/studio-agent/actions/{action_id}/approve"
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://testserver") as client:
            with patch.object(app_config, "STUDIO_AGENT_ENABLED", True):
                old = await client.post(url, headers=auth, json={"expectedCredits": run.creditCost})
                self.assertEqual(old.status_code, 409, old.text)
                self.assertIn("退款", old.json()["detail"])
                self.assertEqual((len(self.scheduler.tasks), self.balance(self.alice)), (1, 500))
                fresh = await client.post(url, headers=auth, json={
                    "expectedCredits": run.creditCost, "expectedUpdatedAt": paused["updatedAt"],
                })
                self.assertEqual(fresh.status_code, 200, fresh.text)
        self.assertEqual((len(self.scheduler.tasks), self.balance(self.alice)), (2, 500 - run.creditCost))

    async def test_manual_refund_never_starts_another_automatic_generation(self):
        action_id = await self.start_plan()
        run_id = self.fail_refunded(action_id, error="原任务未交付，管理员已退款")
        run = main.agent_runs[run_id]
        run.stage = "manual_refunded"
        self.store.upsert_agent_run(agent_service.agent_run_storage_payload(run))
        for _ in range(2):
            await studio_actions.dispatch_running_plans()
        current = self.action(action_id)
        self.assertEqual(len(self.scheduler.tasks), 1)
        self.assertEqual(current["status"], "partial")
        self.assertIn("退款", current["payload"]["pauseReason"])
        self.assertFalse(studio_actions.plan_run_auto_retry(run, current).enabled)
        retry = await studio_actions.retry_shot(self.alice, self.conversation_id, action_id, 1)
        self.assertIn("error", retry)
        self.assertEqual(self.balance(self.alice), 500)
        self.assertEqual(len(self.scheduler.tasks), 1)

    async def test_manual_refund_replaces_the_reconciliation_notice_and_waits_for_manual_confirmation(self):
        action_id = await self.start_plan()
        run_id = self.action(action_id)["payload"]["shots"][0]["runId"]
        run = main.agent_runs[run_id]
        run.status, run.stage, run.error = "failed", "manual_reconciliation", "提交响应不确定"
        self.store.upsert_agent_run(agent_service.agent_run_storage_payload(run))
        await studio_actions.dispatch_running_plans()
        self.fail_refunded(action_id, error="原任务未交付，管理员已退款")
        run.stage = "manual_refunded"
        self.store.upsert_agent_run(agent_service.agent_run_storage_payload(run))
        await studio_actions.dispatch_running_plans()
        paused = self.action(action_id)
        self.assertEqual(paused["status"], "partial")
        self.assertIn("退款", paused["payload"]["pauseReason"])
        self.assertEqual(len(self.scheduler.tasks), 1)
        await studio_actions.approve(
            action_id, self.alice, expected_updated_at=paused["updatedAt"],
            expected_credits=paused["payload"]["totalCredits"],
        )
        self.assertEqual(len(self.scheduler.tasks), 2)

    async def test_does_not_wait_for_an_active_sibling_or_recover_stopped_shots(self):
        action_id = await self.start_plan(2)
        self.advance_to_limit(action_id, 0, 1)
        self.fail_refunded(action_id)
        await studio_actions.dispatch_running_plans()
        self.assertEqual(self.action(action_id)["status"], "running")
        self.assertEqual(await self.run_director(ScriptedFunctionModel(["第二镜仍在生成。"])), 1)
        self.fail_refunded(action_id, 1)
        await studio_actions.dispatch_running_plans()
        await studio_actions.stop_plan_shot_retry(action_id, 1, self.alice)
        await studio_actions.dispatch_running_plans()
        self.assertEqual(await self.run_director(ScriptedFunctionModel([])), 0)
        self.assertFalse(self.action(action_id)["payload"]["events"])

    async def test_untrusted_output_cannot_rewrite_cast_script_role_ids_or_a_successful_sibling(self):
        hero = self.add_reference("ref-cast", self.alice, name="主角.png")
        scene = self.add_reference("ref-scene", self.alice, name="场景.png")
        prompt = "@主角穿着红色礼服，银色短发，手捧茶杯走进@庭院。对白：这杯茶留给你。"
        plan = studio_actions.propose_plan(self.alice, self.conversation_id, "茶馆", "", [
            shot(task_type="multimodal2video", prompt=prompt, image_ids=[hero.id, scene.id], image_roles=["主角", "庭院"]),
            shot(title="收尾"),
        ], auto_execute=True)
        action_id = plan["actionId"]
        await studio_actions.approve(action_id, self.alice, expected_credits=plan["totalCredits"])
        self.advance_to_limit(action_id)
        old = self.action(action_id)["payload"]["shots"]
        self.finish_run(old[1]["runId"])
        self.fail_refunded(action_id)
        await studio_actions.dispatch_running_plans()
        director = ScriptedFunctionModel(['{"1":{"prompt":"重写剧情","image_ids":[]},"2":"space"}'])
        await self.run_director(director)
        tuned, finished = self.action(action_id)["payload"]["shots"]
        self.assertEqual(tuned["request"], {**old[0]["request"], "idea": prompt + "\n" + studio_actions.TUNING_NOTES["continuity"]})
        run = main.agent_runs[tuned["runId"]]
        self.assertEqual((run.imageIds, run.imageRoles), ([hero.id, scene.id], ["主角", "庭院"]))
        self.assertEqual(finished["runId"], old[1]["runId"])
        self.assertEqual(len(self.scheduler.tasks), 3)
        self.assertNotIn("重写剧情", self.stored_messages()[-1].parts[0].content)

    async def test_tuned_reference_advances_to_video_with_the_original_binding(self):
        plan = studio_actions.propose_plan(
            self.alice, self.conversation_id, "茶馆", "", [
                shot(task_type="image2video", image_ids=["asset:tea"]),
            ], auto_execute=True, reference_images=[
                studio_actions.ReferenceImageInput(key="tea", title="茶杯", prompt="釉面碧绿的茶杯"),
            ],
        )
        action_id = plan["actionId"]
        await studio_actions.approve(action_id, self.alice, phase="references", expected_credits=plan["totalCredits"])
        self.advance_to_limit(action_id)
        self.fail_refunded(action_id)
        await studio_actions.dispatch_running_plans()
        await self.run_director(ScriptedFunctionModel(['{"1":"motion"}']))
        ref, video = self.action(action_id)["payload"]["shots"]
        self.assertEqual(ref["limitTuning"], "detail")
        self.assertIsNone(video["runId"])
        run = main.agent_runs[ref["runId"]]
        path = app_config.OUTPUTS_DIR / run.id / "tea.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(TINY_PNG)
        run.finalVideoUrl = agent_service.local_path_to_output_url(path)
        self.finish_run(run.id)
        await studio_actions.dispatch_running_plans()
        payload = self.action(action_id)["payload"]
        self.assertEqual(payload["phase"], "video")
        video_run = main.agent_runs[payload["shots"][1]["runId"]]
        self.assertEqual(video_run.imageIds, [ref["generatedReferenceId"]])
        self.assertEqual(video_run.idea, video["request"]["idea"])

    async def test_standalone_full_auto_video_retries_in_its_folder_and_stops_on_request(self):
        ctx = SimpleNamespace(deps=studio_agent.StudioAgentDeps(
            user=self.alice, conversation_id=self.conversation_id, execution_mode="auto"))
        folder = (await studio_agent.create_output_folder(ctx, "单条跟进"))["folder"]
        created = await studio_agent.create_single_run(
            ctx, "text2video", "杯身特写", model="seedance2.0fast", folder_key=folder["key"])
        action_id = created["actionId"]
        self.fail_refunded(action_id)
        await studio_actions.dispatch_running_plans()
        self.advance_to_limit(action_id)
        self.fail_refunded(action_id)
        await studio_actions.dispatch_running_plans()
        await self.run_director(ScriptedFunctionModel(['{"1":"space"}']))
        latest = self.action(action_id)["payload"]["shots"][0]["runId"]
        self.assertNotEqual(created["id"], latest)
        group = history_service.get_group(self.alice, folder["key"])
        self.assertEqual(group["total"], 1)
        self.assertEqual(group["runs"][0]["id"], latest)
        self.assertTrue(group["runs"][0]["autoRetry"]["enabled"])
        await run_retries.update_retry(latest, self.alice, False)
        self.fail_refunded(action_id)
        await studio_actions.dispatch_running_plans()
        self.assertEqual(len(self.scheduler.tasks), 3)
        self.assertFalse(studio_actions.plans_waiting_for_director())

    async def test_refund_price_balance_and_uncertain_submission_are_respected(self):
        action_id = await self.start_plan()
        self.advance_to_limit(action_id)
        run_id = self.action(action_id)["payload"]["shots"][0]["runId"]
        self.fail_run(run_id)
        await studio_actions.dispatch_running_plans()
        self.assertFalse(studio_actions.plans_waiting_for_director())
        agent_service.maybe_refund_failed_run(main.agent_runs[run_id])
        await studio_actions.dispatch_running_plans()
        with patch.object(studio_actions, "price_shot", return_value=999):
            await self.run_director(ScriptedFunctionModel(["{}"]))
        self.assertIn("报价高于", self.stored_messages()[-1].parts[0].content)
        action_id = await self.start_plan()
        self.advance_to_limit(action_id)
        self.fail_refunded(action_id)
        await studio_actions.dispatch_running_plans()
        self.set_balance(self.alice, 0)
        await self.run_director(ScriptedFunctionModel(["{}"]))
        self.assertIn("积分不足", self.stored_messages()[-1].parts[0].content)
        self.set_balance(self.alice, 500)
        action_id = await self.start_plan()
        self.advance_to_limit(action_id)
        self.fail_refunded(action_id, error="提交响应不确定，避免重复扣费")
        await studio_actions.dispatch_running_plans()
        await self.run_director(ScriptedFunctionModel(["先确认原提交。"]))
        self.assertEqual(self.action(action_id)["status"], "partial")
        self.assertEqual(len(self.scheduler.tasks), 3)

    async def test_queue_defers_the_same_tuning_without_a_second_model_call(self):
        action_id = await self.start_plan()
        self.advance_to_limit(action_id)
        self.fail_refunded(action_id)
        await studio_actions.dispatch_running_plans()
        with patch.object(studio_actions.video_service, "create_run", side_effect=HTTPException(503, "队列已满")):
            await self.run_director(ScriptedFunctionModel(['{"1":"motion"}']))
            await studio_actions.dispatch_running_plans()
        pending = self.action(action_id)["payload"]["shots"][0]
        self.assertEqual(pending["autoRetries"], 30)
        self.assertEqual(pending["tuningPending"], "motion")
        self.assertEqual(self.balance(self.alice), 500)
        self.assertEqual(await self.run_director(ScriptedFunctionModel([])), 0)
        main.agent_runs.clear()
        await asyncio.gather(studio_actions.dispatch_plan(action_id), studio_actions.dispatch_plan(action_id))
        accepted = self.action(action_id)["payload"]["shots"][0]
        self.assertEqual(accepted["tuningRounds"], 1)
        self.assertEqual(accepted["autoRetries"], 31)
        self.assertEqual(len(self.scheduler.tasks), 2)

    async def test_stopped_during_model_call_cannot_spend_or_post_stale_followup(self):
        action_id = await self.start_plan()
        self.advance_to_limit(action_id)
        self.fail_refunded(action_id)
        await studio_actions.dispatch_running_plans()
        original = studio_director.limit_director.run
        async def stop_before_result(*args, **kwargs):
            await studio_actions.stop_conversation_retries(self.conversation_id, self.alice)
            return await original(*args, **kwargs)
        with patch.object(studio_director.limit_director, "run", side_effect=stop_before_result):
            await self.run_director(ScriptedFunctionModel(['{"1":"detail"}']))
        self.assertEqual(self.balance(self.alice), 500)
        self.assertEqual(len(self.scheduler.tasks), 1)
        self.assertFalse(self.stored_messages())

    async def _assert_stale_tuning_blocked(self, change_access):
        action_id = await self.start_plan()
        self.advance_to_limit(action_id)
        self.fail_refunded(action_id)
        await studio_actions.dispatch_running_plans()
        original = studio_director.limit_director.run

        async def revoke_before_result(*args, **kwargs):
            change_access()
            return await original(*args, **kwargs)

        with patch.object(studio_director.limit_director, "run", side_effect=revoke_before_result):
            await self.run_director(ScriptedFunctionModel(['{"1":"detail"}']))
        self.assertEqual((len(self.scheduler.tasks), self.balance(self.alice)), (1, 500))
        self.assertFalse(self.stored_messages())
        self.assertFalse(self.action(action_id)["payload"]["shots"][0].get("tuningPending"))

    async def test_revoked_session_between_rounds_cannot_commit_a_stale_tuning_or_charge(self):
        await self._assert_stale_tuning_blocked(
            lambda: self.store.update_user_metadata(self.alice.id, increments=["tokenVersion"]),
        )

    async def test_role_downgrade_between_rounds_cannot_commit_a_stale_tuning_or_charge(self):
        self.alice = main.UserRecord(**self.store.update_user_role(self.alice.id, "admin"))
        await self._assert_stale_tuning_blocked(lambda: self.store.update_user_role(self.alice.id, "user"))

    async def test_failed_message_write_rolls_back_staged_attempt_and_retries_the_notice(self):
        action_id = await self.start_plan()
        self.advance_to_limit(action_id)
        self.fail_refunded(action_id)
        await studio_actions.dispatch_running_plans()
        with patch.object(self.store, "append_studio_conversation_messages", side_effect=RuntimeError("disk busy")):
            await self.run_director(ScriptedFunctionModel(["{}"]))
        payload = self.action(action_id)["payload"]
        self.assertEqual(len(payload["events"]), 1)
        self.assertEqual(len(self.scheduler.tasks), 1)
        self.assertFalse(self.stored_messages())
        self.assertGreater(payload["directorRetryAt"], 0)
        payload["directorRetryAt"] = 0
        self.store.update_studio_action(action_id, payload=payload)
        await self.run_director(ScriptedFunctionModel(["{}"]))
        self.assertEqual(len(self.scheduler.tasks), 2)
        self.assertEqual(len(self.stored_messages()), 2)

    async def test_stop_while_tuned_attempt_is_awaiting_admission_rolls_back_to_original(self):
        action_id = await self.start_plan()
        self.advance_to_limit(action_id)
        original = self.fail_refunded(action_id)
        await studio_actions.dispatch_running_plans()
        with patch.object(studio_actions.video_service, "create_run", side_effect=HTTPException(503, "队列已满")):
            await self.run_director(ScriptedFunctionModel(["{}"]))
        self.assertTrue(self.action(action_id)["payload"]["shots"][0].get("tuningPending"))
        await studio_actions.stop_plan_shot_retry(action_id, 0, self.alice)
        await studio_actions.dispatch_running_plans()
        latest = self.action(action_id)["payload"]["shots"][0]
        self.assertFalse(latest.get("tuningPending"))
        self.assertEqual(latest["runId"], original)
        self.assertEqual(len(self.scheduler.tasks), 1)
        self.assertFalse(studio_actions.plans_waiting_for_director())

    async def test_stop_or_a_manual_restart_cancels_the_old_notice(self):
        for stop in (True, False):
            action_id = await self.start_plan()
            self.advance_to_limit(action_id)
            self.fail_refunded(action_id)
            await studio_actions.dispatch_running_plans()
            self.assertTrue(studio_actions.plans_waiting_for_director())
            if stop:
                await studio_actions.set_autopilot(action_id, self.alice, False)
            else:
                await studio_actions.approve(action_id, self.alice)
            await studio_actions.dispatch_running_plans()
            self.assertFalse(studio_actions.plans_waiting_for_director())
            self.assertFalse(self.action(action_id)["payload"]["events"])
