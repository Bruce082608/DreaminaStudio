"""AI 导演 follow-up: context limits, retries of failed shots, delivery."""

import asyncio
import json
import sqlite3
import threading
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch
from fastapi import HTTPException

from fastapi.testclient import TestClient
from pydantic_ai.messages import (
    ModelMessagesTypeAdapter,
    ModelRequest,
    ModelResponse,
    TextPart,
    ThinkingPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models.function import FunctionModel
from pydantic_ai.usage import RequestUsage

from backend import agent_service, app_config, main, studio_actions, studio_agent, studio_context, studio_director
from backend.routes import studio_agent_routes
from backend.test_studio_actions import StudioActionTestBase, shot

CAT = "一只圆胖的橘色虎斑公猫，黄昏的老宅屋顶，暖橙色逆光"


class ScriptedFunctionModel:
    """Non-streaming scripted model; records each request and the tools it offered."""

    def __init__(self, steps):
        self.steps = list(steps)
        self.seen = []
        self.tool_names = []
        self.settings = []

    def respond(self, messages, info):
        self.seen.append(list(messages))
        self.settings.append(info.model_settings)
        self.tool_names.append([tool.name for tool in info.function_tools])
        step = self.steps.pop(0)
        if isinstance(step, str):
            return ModelResponse(parts=[TextPart(step)])
        name, args = step
        return ModelResponse(parts=[ToolCallPart(name, args, tool_call_id=f"call-{len(self.seen)}")])

    def model(self):
        return FunctionModel(function=self.respond, model_name="scripted-deepseek")


def user_turn(text):
    return ModelRequest(parts=[UserPromptPart(content=text)])


def tool_turn(name, args, result, thinking="想了很久" * 50):
    call = ToolCallPart(name, args, tool_call_id=f"call-{name}-{id(args)}")
    return [
        ModelResponse(parts=[ThinkingPart(content=thinking), call]),
        ModelRequest(parts=[ToolReturnPart(name, result, tool_call_id=call.tool_call_id)]),
        ModelResponse(parts=[TextPart("好的")]),
    ]


def with_reported_usage(response, *, estimated, reported, estimator=None):
    """A saved response carrying our request estimate and DeepSeek's reported input tokens."""
    return replace(
        response,
        usage=RequestUsage(input_tokens=reported),
        metadata={studio_agent.CONTEXT_ESTIMATE_KEY: {
            "estimatedInputTokens": estimated,
            "estimator": estimator or studio_context.estimator_id(),
        }},
    )


def long_history(turns=30):
    messages = [user_turn("最初的需求：做一个橘猫广告"), ModelResponse(parts=[TextPart("好的")])]
    for index in range(turns):
        messages.append(user_turn(f"修改 {index}：" + "很长的说明" * 1000))
        messages.append(ModelResponse(parts=[TextPart("收到" * 500)]))
    return messages


class ContextCalibrationTest(unittest.TestCase):
    def setUp(self):
        studio_agent.context_usage.cache_clear()
        self.addCleanup(studio_agent.context_usage.cache_clear)
        image_patch = patch.object(app_config, "STUDIO_AGENT_IMAGE_INPUT", False)
        image_patch.start()
        self.addCleanup(image_patch.stop)

    @staticmethod
    def usage_of(messages):
        return studio_agent.context_usage(ModelMessagesTypeAdapter.dump_json(messages).decode("utf-8"))

    def test_reported_usage_calibrates_both_the_meter_and_trimming(self):
        messages = long_history()
        next_turn = [user_turn("")]
        local = studio_agent.plan_history(messages + next_turn).used_tokens
        with patch.object(studio_agent, "MAX_CONTEXT_TOKENS", int(local * 0.6)):
            uncalibrated = studio_agent.plan_history(messages + next_turn)
            self.assertEqual(uncalibrated.calibration.samples, 0)
            self.assertGreater(uncalibrated.omitted_turns, 0, "the raw estimate does not fit")

            # DeepSeek counted half of what the local estimate said for the latest request.
            messages[-1] = with_reported_usage(messages[-1], estimated=20_000, reported=10_000)
            calibrated = studio_agent.plan_history(messages + next_turn)
            self.assertEqual(calibrated.calibration.samples, 1)
            self.assertAlmostEqual(calibrated.calibration.scale, 0.5 * studio_context.CALIBRATION_MARGIN)
            self.assertEqual(calibrated.omitted_turns, 0, "nothing is dropped once the real size is known")
            self.assertEqual(len(calibrated.messages), len(messages) + 1)
            self.assertAlmostEqual(calibrated.used_tokens, local * calibrated.calibration.scale, delta=1)

            usage = self.usage_of(messages)
            self.assertTrue(usage["calibrated"])
            self.assertEqual(usage["calibrationSamples"], 1)
            self.assertEqual(usage["usedTokens"], calibrated.used_tokens)
            self.assertEqual(usage["maxTokens"], int(local * 0.6))
            self.assertEqual(usage["omittedTurns"], 0)

    def test_only_recent_paired_samples_count_and_the_scale_is_bounded(self):
        def reply(estimated, reported, estimator=None):
            return with_reported_usage(
                ModelResponse(parts=[TextPart("好的")]), estimated=estimated, reported=reported, estimator=estimator,
            )

        calibration = studio_agent.context_calibration
        unpaired = ModelResponse(parts=[TextPart("好的")], usage=RequestUsage(input_tokens=500))
        self.assertEqual(calibration([unpaired]).samples, 0, "no local estimate to compare with")
        self.assertEqual(calibration([reply(1000, 500, estimator="other")]).samples, 0, "another estimator")
        self.assertEqual(calibration([reply(1000, 0)]).samples, 0, "DeepSeek reported no usage")
        self.assertEqual(calibration([]).scale, 1.0)

        self.assertEqual(calibration([reply(1000, 10)]).scale, studio_context.MIN_CALIBRATION_SCALE)
        self.assertEqual(calibration([reply(1000, 10_000)]).scale, studio_context.MAX_CALIBRATION_SCALE)

        # Two old 1:1 samples are ignored once six newer 1:2 samples exist.
        history = [reply(1000, 1000), reply(1000, 1000)] + [reply(1000, 500) for _ in range(6)]
        result = calibration(history)
        self.assertEqual(result.samples, studio_context.CALIBRATION_SAMPLES)
        self.assertAlmostEqual(result.scale, 0.5 * studio_context.CALIBRATION_MARGIN)

    def test_the_meter_reports_omitted_turns_and_stays_within_the_budget(self):
        messages = long_history()
        with patch.object(studio_agent, "MAX_CONTEXT_TOKENS", 60_000):
            usage = self.usage_of(messages)
            plan = studio_agent.plan_history(messages + [user_turn("")])
        turns = sum(1 for message in messages + [user_turn("")] if studio_agent._is_turn_start(message))
        # The kept list also holds the omission note, which is itself a user prompt.
        kept = sum(1 for message in plan.messages if studio_agent._is_turn_start(message)) - 1
        self.assertGreater(usage["omittedTurns"], 0)
        self.assertEqual(usage["omittedTurns"], turns - kept)
        self.assertEqual(usage["maxTokens"], 60_000)
        self.assertLessEqual(usage["usedTokens"], 60_000)
        self.assertGreater(usage["usedTokens"], 60_000 * 0.8, "trimming keeps the history close to the budget")
        self.assertFalse(usage["calibrated"])

    def test_estimates_are_only_paired_when_every_response_has_one(self):
        responses = [ModelResponse(parts=[TextPart("一")]), ModelResponse(parts=[TextPart("二")])]
        with self.assertLogs("dreamina_backend", level="WARNING"):
            studio_agent.record_request_estimates(responses, SimpleNamespace(request_estimates=[100]))
        self.assertTrue(all(response.metadata is None for response in responses))

        studio_agent.record_request_estimates(
            [user_turn("问"), *responses], SimpleNamespace(request_estimates=[100, 200]),
        )
        records = [response.metadata[studio_agent.CONTEXT_ESTIMATE_KEY] for response in responses]
        self.assertEqual([record["estimatedInputTokens"] for record in records], [100, 200])
        self.assertEqual({record["estimator"] for record in records}, {studio_context.estimator_id()})


class ContextCompactionTest(unittest.TestCase):
    def test_older_turns_are_slimmed_and_the_recent_ones_kept(self):
        big = {"rows": ["x" * 50] * 40}
        messages = []
        for index in range(5):
            messages.append(user_turn(f"第 {index} 个问题"))
            messages.extend(tool_turn("list_my_runs", {"limit": 10}, big))
        messages.append(user_turn("现在的问题"))
        original = ModelMessagesTypeAdapter.dump_json(messages)

        compacted = studio_agent.compact_history(messages)
        self.assertEqual(ModelMessagesTypeAdapter.dump_json(messages), original, "the stored list is untouched")

        thinking = [part.content for message in compacted if isinstance(message, ModelResponse)
                    for part in message.parts if isinstance(part, ThinkingPart)]
        self.assertTrue(thinking)
        self.assertTrue(all(text == studio_agent.OMITTED_THINKING for text in thinking))

        results = [part.content for message in compacted if isinstance(message, ModelRequest)
                   for part in message.parts if isinstance(part, ToolReturnPart)]
        # Five tool results: the three oldest turns are distant, the last two are recent.
        self.assertEqual(sum(1 for content in results if "省略" in json.dumps(content, ensure_ascii=False)), 3)
        self.assertEqual(results[-1], big)

    def test_context_beyond_the_old_character_cap_is_retained(self):
        messages = [user_turn("最初需求")]
        for index in range(40):
            messages.extend([user_turn(f"修改{index}" + "人物服装与场景细节" * 500), ModelResponse(parts=[TextPart("收到")])])
        compacted = studio_agent.compact_history(messages)
        self.assertEqual(len(compacted), len(messages))
        self.assertGreater(sum(len(part.content) for message in messages for part in message.parts), 120_000)

    def test_oversized_current_turn_is_not_silently_sent(self):
        from fastapi import HTTPException
        with patch.object(studio_agent, "MAX_CONTEXT_TOKENS", 100), patch.object(app_config, "STUDIO_AGENT_IMAGE_INPUT", False):
            with self.assertRaises(HTTPException):
                studio_agent.compact_history([user_turn("内容" * 1000)])

    def test_the_current_turn_keeps_its_thinking(self):
        messages = [user_turn("问题"), *tool_turn("get_my_balance", {}, {"creditBalance": 5}, thinking="正在想")]
        compacted = studio_agent.compact_history(messages)
        self.assertEqual(compacted[1].parts[0].content, "正在想")

    def test_past_the_budget_old_turns_are_dropped_but_the_brief_stays(self):
        messages = [user_turn("最初的需求：做一个橘猫广告")]
        messages.append(ModelResponse(parts=[TextPart("好的")]))
        for index in range(30):
            messages.append(user_turn(f"修改 {index}：" + "很长的说明" * 1000))
            messages.append(ModelResponse(parts=[TextPart("收到" * 500)]))
        messages.append(user_turn("最后一个问题"))

        with patch.object(studio_agent, "MAX_CONTEXT_TOKENS", 60_000):
            compacted = studio_agent.compact_history(messages)
        size = sum(studio_agent._message_tokens(message) for message in compacted)
        self.assertLessEqual(size, 60_000)
        self.assertEqual(compacted[0].parts[0].content, "最初的需求：做一个橘猫广告")
        self.assertEqual(compacted[1].parts[0].content, studio_agent.EARLIER_TURNS_OMITTED)
        self.assertTrue(studio_agent._is_turn_start(compacted[2]), "cut at a user message")
        self.assertEqual(compacted[-1].parts[0].content, "最后一个问题")


class LastStepTest(StudioActionTestBase, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.start_actions()
        self.alice = self.add_user("steps-alice", "steps-alice@example.com", balance=50)

    async def asyncTearDown(self):
        self.stop_actions()

    async def test_a_long_reply_ends_with_text_instead_of_a_limit_error(self):
        limit = studio_agent.MAX_STEPS_PER_REPLY
        scripted = ScriptedFunctionModel(
            [("get_my_balance", {})] * (limit - 1) + ["目前查到余额 50 积分，回复「继续」我接着做。"]
        )
        result = await studio_agent.studio_agent.run(
            "帮我反复查余额",
            model=studio_agent.prepare_model(scripted.model(), self.alice),
            deps=studio_agent.StudioAgentDeps(user=self.alice),
            usage_limits=studio_agent.usage_limits_for("off"),
        )
        self.assertIn("继续", result.output)
        self.assertEqual(len(scripted.seen), limit)
        self.assertIn("get_my_balance", scripted.tool_names[0])
        self.assertEqual(scripted.tool_names[-1], [], "the last step offers no tools")
        last_request = scripted.seen[-1][-1]
        self.assertEqual(last_request.parts[0].content, studio_agent.LAST_STEP_NOTE)


class DeepSeekRequestShapeTest(StudioActionTestBase, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.start_actions()
        self.alice = self.add_user("shape-alice", "shape-alice@example.com", balance=50)

    async def asyncTearDown(self):
        self.stop_actions()

    async def test_thinking_requests_keep_reasoning_fields_and_the_last_step_sends_no_tools(self):
        import httpx2
        from openai import AsyncOpenAI

        captured = []
        limit = studio_agent.MAX_STEPS_PER_REPLY

        def handler(request):
            body = json.loads(request.content)
            captured.append(body)
            if "tools" in body:
                message = {
                    "role": "assistant",
                    "content": "",
                    "reasoning_content": "查一下余额" * 40,
                    "tool_calls": [{
                        "id": f"call-{len(captured)}",
                        "type": "function",
                        "function": {"name": "get_my_balance", "arguments": "{}"},
                    }],
                }
            else:
                message = {"role": "assistant", "content": "先到这里，回复「继续」。", "reasoning_content": "收尾"}
            return httpx2.Response(200, json={
                "id": f"chat-{len(captured)}",
                "object": "chat.completion",
                "created": 0,
                "model": "deepseek-v4-flash",
                "choices": [{
                    "index": 0,
                    "finish_reason": "tool_calls" if message.get("tool_calls") else "stop",
                    "message": message,
                }],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            })

        def mocked_client(**kwargs):
            return AsyncOpenAI(**kwargs, http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)))

        main.get_state_store().set_metadata("studio-agent-settings-v1", {"reasoningEffort": "high"})
        with patch.object(app_config, "DEEPSEEK_API_KEY", "sk-test-key"), \
                patch.object(app_config, "DEEPSEEK_MODEL", "deepseek-v4-flash"), \
                patch.object(app_config, "DEEPSEEK_BASE_URL", "https://api.deepseek.com"), \
                patch.object(studio_agent, "AsyncOpenAI", mocked_client):
            model = studio_agent.prepare_model(studio_agent.build_model(), self.alice)
            deps = studio_agent.StudioAgentDeps(user=self.alice)
            first = await studio_agent.studio_agent.run(
                "一直查余额", model=model, deps=deps, usage_limits=studio_agent.usage_limits_for("high")
            )
            self.assertIn("继续", first.output)
            self.assertEqual(len(captured), limit)
            self.assertNotIn("tools", captured[-1])
            self.assertIn("tools", captured[-2])

            await studio_agent.studio_agent.run(
                "继续", model=model, deps=deps, message_history=first.all_messages(),
                usage_limits=studio_agent.usage_limits_for("high"),
            )

        # The next message: earlier tool-call turns still carry a (shortened) reasoning field.
        earlier = [
            message for message in captured[limit]["messages"]
            if message["role"] == "assistant" and message.get("tool_calls")
        ]
        self.assertTrue(earlier)
        for message in earlier:
            self.assertEqual(message.get("reasoning_content"), studio_agent.OMITTED_THINKING)


class FollowUpTestBase(StudioActionTestBase):
    def start_followup(self):
        self.start_actions()
        self.followup_patches = [
            patch.object(app_config, "STUDIO_AGENT_ENABLED", True),
            patch.object(app_config, "DEEPSEEK_API_KEY", "sk-test"),
        ]
        for active_patch in self.followup_patches:
            active_patch.start()
        studio_agent.active_conversations.clear()
        studio_actions.director_busy.clear()
        studio_director.director_tasks.clear()
        self.alice = self.add_user("follow-alice", "follow-alice@example.com", balance=500)
        self.conversation_id = "conv-follow-1"
        main.get_state_store().create_studio_conversation(
            conversation_id=self.conversation_id, user_id=self.alice.id, title="橘猫广告"
        )

    def stop_followup(self):
        for active_patch in reversed(self.followup_patches):
            active_patch.stop()
        studio_agent.active_conversations.clear()
        studio_actions.director_busy.clear()
        self.stop_actions()

    def plan(self, count=2, autopilot=True):
        return studio_actions.propose_plan(
            self.alice,
            self.conversation_id,
            "橘猫广告",
            "",
            [shot(title=f"镜头{index + 1}", prompt=f"{CAT}，第 {index + 1} 个动作") for index in range(count)],
            autopilot=autopilot,
        )

    def action(self, action_id):
        return main.get_state_store().get_studio_action(action_id)

    def fail_run(self, run_id, error="post-tns check did not pass"):
        main.agent_runs[run_id].error = error
        self.finish_run(run_id, "failed")

    async def run_director(self, scripted):
        with patch.object(studio_agent, "build_model", lambda: scripted.model()):
            started = await studio_director.schedule_director_runs()
            for task in list(studio_director.director_tasks.values()):
                await task
        return started

    def stored_messages(self):
        conversation = main.get_state_store().get_studio_conversation(self.conversation_id)
        return studio_agent.load_history(conversation)


class FollowUpFlowTest(FollowUpTestBase, unittest.IsolatedAsyncioTestCase):
    def fail_run(self, run_id, error="post-tns check did not pass"):
        # These legacy dispatch tests start at the settled failure event.
        # The worker publishes it only once the original debit has been refunded.
        super().fail_run(run_id, error)
        agent_service.maybe_refund_failed_run(main.agent_runs[run_id])

    async def asyncSetUp(self):
        self.start_followup()

    async def asyncTearDown(self):
        self.stop_followup()

    async def test_conversation_stop_batches_dormant_revisions_without_touching_other_work(self):
        store = main.get_state_store()
        history = []
        for number in range(12):
            # Each plan has left the proposal stage before the next is created.
            action_id = self.plan(count=1, autopilot=number % 3 == 0)["actionId"]
            store.update_studio_action(action_id, status="partial")
            history.append(self.action(action_id))
        unrelated = studio_actions.propose_plan(self.alice, "conv-other-1", "别的", "", [shot()])
        store.update_studio_action(unrelated["actionId"], status="partial")
        other = self.action(unrelated["actionId"])
        loop_thread = threading.get_ident()
        threads, writes = [], []
        connect = store._connect

        def observe():
            threads.append(threading.get_ident())
            connection = connect()
            connection.set_trace_callback(lambda sql: writes.append(threading.get_ident())
                                          if sql.startswith("UPDATE") else None)
            return connection

        with patch.object(store, "_connect", side_effect=observe):
            count = await studio_actions.stop_conversation_retries(self.conversation_id, self.alice)
        self.assertEqual(count, 4)
        self.assertEqual(self.action(other["id"]), other)
        for before in history:
            after = self.action(before["id"])
            self.assertGreater(after["updatedAt"], before["updatedAt"])
            self.assertFalse(studio_actions.autopilot_enabled(after["payload"]))
            self.assertEqual(after["payload"]["shots"], before["payload"]["shots"])
        self.assertLessEqual(len(threads), 3)
        self.assertTrue(writes)
        self.assertNotIn(loop_thread, writes)
        self.assertEqual(self.scheduler.tasks, [])

    async def test_corrupt_old_payload_cannot_prevent_stopping_a_live_plan(self):
        store = main.get_state_store()
        broken = self.plan(count=1, autopilot=False)["actionId"]
        store.update_studio_action(broken, status="partial")
        incomplete = self.plan(count=1, autopilot=False)["actionId"]
        store.update_studio_action(incomplete, status="partial", payload={"autopilot": {"enabled": True}})
        healthy = self.plan(count=1)["actionId"]
        await studio_actions.approve(healthy, self.alice)
        with store.transaction() as connection:
            connection.execute("UPDATE studio_agent_actions SET payload='{' WHERE id=?", (broken,))
        with self.assertLogs("dreamina_backend", level="WARNING") as logs:
            with self.assertRaises(HTTPException) as failed:
                await studio_actions.stop_conversation_retries(self.conversation_id, self.alice)
        self.assertEqual(failed.exception.status_code, 409)
        self.assertIn("读取", failed.exception.detail)
        self.assertIn("2 个方案", failed.exception.detail)
        self.assertTrue(any(broken in log for log in logs.output))
        self.assertTrue(any(incomplete in log for log in logs.output))
        self.assertFalse(studio_actions.autopilot_enabled(self.action(healthy)["payload"]))
        self.assertNotIn(broken, studio_actions._stopping_plans)
        self.assertNotIn(healthy, studio_actions._stopping_plans)

    async def test_disconnect_during_stop_keeps_the_guard_until_the_last_live_plan_is_disabled(self):
        store = main.get_state_store()
        history = self.plan(count=1, autopilot=False)["actionId"]
        store.update_studio_action(history, status="partial")
        healthy = self.plan(count=1)["actionId"]
        await studio_actions.approve(healthy, self.alice)
        before = self.action(healthy)
        entered, resume = threading.Event(), threading.Event()
        batch = studio_actions._stop_idle_batch

        def hold(*args):
            entered.set()
            if not resume.wait(5):
                raise TimeoutError("test failed to release stop")
            return batch(*args)

        with patch.object(studio_actions, "_stop_idle_batch", side_effect=hold):
            stopping = asyncio.create_task(studio_actions.stop_conversation_retries(self.conversation_id, self.alice))
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait, 3))
                for _ in range(2):
                    stopping.cancel()
                    await asyncio.sleep(0)
                    self.assertFalse(stopping.done())
                self.assertIn(healthy, studio_actions._stopping_plans)
                self.assertTrue(studio_actions.plan_is_busy(history))
                self.assertTrue(studio_actions.plan_is_busy(healthy))
            finally:
                resume.set()
                with self.assertRaises(asyncio.CancelledError):
                    await stopping
        self.assertNotIn(healthy, studio_actions._stopping_plans)
        self.assertFalse(studio_actions.plan_is_busy(healthy))
        self.assertFalse(studio_actions.autopilot_enabled(self.action(healthy)["payload"]))
        with self.assertRaises(HTTPException) as late:
            await studio_actions.set_autopilot(healthy, self.alice, True, expected_updated_at=before["updatedAt"])
        self.assertEqual(late.exception.status_code, 409)
        self.fail_run(before["payload"]["shots"][0]["runId"])
        await studio_actions.dispatch_plan(healthy, per_shot=True)
        self.assertEqual((len(self.scheduler.tasks), self.balance(self.alice)), (1, 500))

    async def test_moderation_failure_retries_the_exact_approved_request_and_delivers(self):
        main.get_state_store().set_studio_conversation_options(
            conversation_id=self.conversation_id, user_id=self.alice.id, reasoning_effort="max",
        )
        plan = self.plan()
        approved = await studio_actions.approve(plan["actionId"], self.alice)
        self.assertTrue(approved["autoFollow"])
        self.assertEqual(approved["maxAutoRetries"], 30)
        first_run, second_run = (item["run"]["id"] for item in approved["shots"])
        original_request = approved["shots"][0]["draft"]

        self.fail_run(first_run)
        self.finish_run(second_run)
        await studio_actions.dispatch_running_plans()
        action = self.action(plan["actionId"])
        self.assertEqual(action["status"], "running", "waits for the assistant")
        self.assertEqual([event["type"] for event in action["payload"]["events"]], ["shot_failed"])

        new_prompt = f"{CAT}，橘猫轻轻跳上屋檐，尾巴摇摆"
        scripted = ScriptedFunctionModel([
            ("retry_shot", {
                "action_id": plan["actionId"],
                "shot_number": 1,
                "prompt": new_prompt,
                "reason": "调整了提示词",
                "model": "seedance2.0",
                "duration": 10,
                "resolution": "1080p",
            }),
            "镜头 1 没通过内容审核，系统按原提示词重新提交。",
        ])
        self.assertEqual(await self.run_director(scripted), 1)
        self.assertEqual(scripted.settings[0]["extra_body"]["reasoning_effort"], "max")
        # Background follow-ups also save each request's estimate for calibration.
        director_replies = [message for message in self.stored_messages() if isinstance(message, ModelResponse)]
        self.assertEqual(len(director_replies), 2)
        for reply in director_replies:
            self.assertGreater(reply.metadata[studio_agent.CONTEXT_ESTIMATE_KEY]["estimatedInputTokens"], 0)

        notice = scripted.seen[0][-1].parts[0].content
        self.assertTrue(notice.startswith(studio_actions.NOTICE_MARKER))
        self.assertIn("内容安全审核未通过", notice)
        self.assertIn(f"还可以自动重试 {studio_actions.MAX_AUTO_RETRIES} 次", notice)
        self.assertIn(f"{CAT}，第 1 个动作", notice, "the current prompt is included")

        action = self.action(plan["actionId"])
        retried = action["payload"]["shots"][0]
        self.assertEqual(action["payload"]["events"], [])
        self.assertEqual(retried["attempt"], 1)
        self.assertEqual(retried["autoRetries"], 1)
        self.assertEqual(retried["request"], original_request)
        self.assertEqual(main.agent_runs[retried["runId"]].idea, main.agent_runs[first_run].idea)
        self.assertEqual(retried["retryReason"], "按原提示词重试")
        self.assertEqual(retried["history"][0]["runId"], first_run)
        self.assertNotIn(retried["runId"], {first_run, second_run}, "a retry is a new run")
        self.assertEqual(len(self.scheduler.tasks), 3)
        stored = self.stored_messages()
        self.assertTrue(stored[0].parts[0].content.startswith(studio_actions.NOTICE_MARKER))
        self.assertIn("重新提交", stored[-1].parts[0].content)

        self.finish_run(retried["runId"])
        await studio_actions.dispatch_running_plans()
        action = self.action(plan["actionId"])
        self.assertEqual(action["status"], "running", "waits for the delivery message")
        self.assertEqual([event["type"] for event in action["payload"]["events"]], ["all_succeeded"])

        delivery = ScriptedFunctionModel(["两个镜头都生成好了：1. 橘猫跳上屋檐；2. ……结果在左侧历史记录里。"])
        await self.run_director(delivery)
        self.assertIn("全部 2 个镜头都已生成成功", delivery.seen[0][-1].parts[0].content)
        final = self.action(plan["actionId"])
        self.assertEqual(final["status"], "completed")
        self.assertTrue(final["payload"]["delivered"])
        view = studio_actions.action_view(final, self.alice)
        self.assertEqual(view["shots"][0]["attempt"], 2)
        self.assertEqual(view["shots"][0]["history"][0]["outcome"], "failed")

        # Nothing left to do: later ticks neither wake the assistant nor change the plan.
        self.assertEqual(await self.run_director(ScriptedFunctionModel([])), 0)

    async def test_followup_cannot_create_an_unrequested_rewritten_plan(self):
        plan = self.plan(count=1)
        approved = await studio_actions.approve(plan["actionId"], self.alice)
        self.fail_run(approved["shots"][0]["run"]["id"])
        await studio_actions.dispatch_running_plans()
        await self.run_director(ScriptedFunctionModel([
            ("propose_production_plan", {
                "title": "后台改写",
                "summary": "",
                "shots": [shot(prompt="换一种提示词").model_dump()],
            }),
            "系统会按原提示词继续重试。",
        ]))
        actions = main.get_state_store().list_studio_actions(conversation_id=self.conversation_id)
        self.assertEqual([action["id"] for action in actions], [plan["actionId"]])
        self.assertEqual(actions[0]["payload"]["shots"][0]["request"], approved["shots"][0]["draft"])
        self.assertEqual(len(self.scheduler.tasks), 2)

    async def test_retry_rules(self):
        self.set_balance(self.alice, 10_000)
        plan = self.plan(count=2)
        approved = await studio_actions.approve(plan["actionId"], self.alice)
        first_run, second_run = (item["run"]["id"] for item in approved["shots"])
        self.finish_run(second_run)

        async def retry(number=1, prompt=f"{CAT}，换一个动作", conversation=None, **extra):
            return await studio_actions.retry_shot(
                self.alice, conversation or self.conversation_id, plan["actionId"], number,
                prompt=prompt, reason="测试", **extra,
            )

        self.assertIn("正在生成", (await retry())["error"])
        self.fail_run(first_run, "生成超时")
        await studio_actions.dispatch_running_plans()

        self.assertIn("已经生成成功", (await retry(2))["error"])
        self.assertIn("不属于当前对话", (await retry(conversation="conv-other"))["error"])

        for attempt in range(studio_actions.MAX_AUTO_RETRIES):
            result = await retry(prompt="与上一镜头相同的屋顶，橘猫跳下", duration=15)
            self.assertTrue(result.get("ok"), result)
            self.assertEqual(result["autoRetriesLeft"], studio_actions.MAX_AUTO_RETRIES - attempt - 1)
            self.assertEqual(self.action(plan["actionId"])["payload"]["shots"][0]["request"], approved["shots"][0]["draft"])
            self.fail_run(self.action(plan["actionId"])["payload"]["shots"][0]["runId"], "生成超时")
            await studio_actions.dispatch_running_plans()
        self.assertIn(f"已经自动重试了 {studio_actions.MAX_AUTO_RETRIES} 次", (await retry())["error"])
        shot_state = self.action(plan["actionId"])["payload"]["shots"][0]
        run_ids = [item["runId"] for item in shot_state["history"]] + [shot_state["runId"]]
        self.assertEqual(len(set(run_ids)), studio_actions.MAX_AUTO_RETRIES + 1, "each attempt is its own run")

        # The card keeps every attempt; the model only sees the latest ones.
        card = studio_actions.action_view(self.action(plan["actionId"]), self.alice)["shots"][0]
        self.assertEqual(len(card["history"]), studio_actions.MAX_AUTO_RETRIES)
        self.assertNotIn("earlierAttemptsOmitted", card)
        ctx = SimpleNamespace(deps=studio_agent.StudioAgentDeps(user=self.alice, conversation_id=self.conversation_id))
        status = (await studio_agent.get_action_status(ctx, plan["actionId"]))["shots"]
        kept = studio_agent.TOOL_SHOT_HISTORY
        self.assertEqual(status[0]["history"], card["history"][-kept:])
        self.assertEqual(status[0]["earlierAttemptsOmitted"], studio_actions.MAX_AUTO_RETRIES - kept)
        self.assertEqual(status[1]["history"], [], "a shot with few attempts is unchanged")
        self.assertNotIn("earlierAttemptsOmitted", status[1])

    async def test_without_follow_up_a_failure_pauses_and_continue_resubmits(self):
        plan = self.plan(count=1, autopilot=False)
        approved = await studio_actions.approve(plan["actionId"], self.alice)
        self.fail_run(approved["shots"][0]["run"]["id"])
        await studio_actions.dispatch_running_plans()

        paused = self.action(plan["actionId"])
        self.assertEqual(paused["status"], "partial")
        self.assertIn("镜头 1 没有生成成功", paused["payload"]["pauseReason"])
        self.assertEqual(paused["payload"]["events"], [])
        view = studio_actions.action_view(paused, self.alice)
        self.assertEqual(view["remainingCredits"], plan["totalCredits"])
        self.assertIn("error", await studio_actions.retry_shot(
            self.alice, self.conversation_id, plan["actionId"], 1, prompt=f"{CAT}，跳", reason="x"
        ))

        resumed = await studio_actions.approve(plan["actionId"], self.alice)
        self.assertEqual(resumed["status"], "running")
        self.assertEqual(resumed["shots"][0]["attempt"], 2)
        self.assertEqual(resumed["shots"][0]["retryReason"], "用户点击「继续生成」")
        self.assertEqual(len(self.scheduler.tasks), 2)

    async def test_switching_follow_up_off_drops_pending_events(self):
        plan = self.plan(count=1)
        approved = await studio_actions.approve(plan["actionId"], self.alice)
        self.fail_run(approved["shots"][0]["run"]["id"])
        await studio_actions.dispatch_running_plans()
        self.assertTrue(self.action(plan["actionId"])["payload"]["events"])

        view = await studio_actions.set_autopilot(plan["actionId"], self.alice, False)
        self.assertFalse(view["autoFollow"])
        self.assertEqual(view["status"], "partial")
        self.assertEqual(await self.run_director(ScriptedFunctionModel([])), 0)

    async def test_stop_withdraws_staged_retries_even_during_admission(self):
        plan = self.plan()
        action_id = plan["actionId"]
        approved = await studio_actions.approve(action_id, self.alice)
        originals = [shot["run"]["id"] for shot in approved["shots"]]
        for run_id in originals:
            self.fail_run(run_id)
        await studio_actions.dispatch_plan(action_id)
        self.assertTrue(await studio_actions.prepare_original_retries(action_id))
        reached_validation = asyncio.Event()
        continue_validation = asyncio.Event()
        run_blocking = studio_actions.video_service.run_blocking

        async def pause_validation(name, function, *args, **kwargs):
            if name == "generation_validate":
                reached_validation.set()
                await continue_validation.wait()
            return await run_blocking(name, function, *args, **kwargs)

        async def wait_for_stop_request():
            while action_id not in studio_actions._stopping_plans:
                await asyncio.sleep(0)

        with patch.object(studio_actions.video_service, "run_blocking", pause_validation):
            dispatch = asyncio.create_task(studio_actions.dispatch_plan(action_id))
            await asyncio.wait_for(reached_validation.wait(), 5)
            disable = asyncio.create_task(studio_actions.set_autopilot(action_id, self.alice, False))
            try:
                await asyncio.wait_for(wait_for_stop_request(), 5)
            finally:
                continue_validation.set()
            view, _ = await asyncio.gather(disable, dispatch)

        self.assertEqual(view["status"], "partial")
        self.assertEqual([shot["run"]["id"] for shot in view["shots"]], originals)
        self.assertEqual([shot["attempt"] for shot in view["shots"]], [1, 1])
        self.assertTrue(all(not shot["retryPrepared"] for shot in view["shots"]))
        self.assertEqual(len(self.scheduler.tasks), 2)
        self.assertEqual(await self.run_director(ScriptedFunctionModel([])), 0)

        manual = await studio_actions.approve(action_id, self.alice)
        self.assertFalse(manual["autoFollow"])
        self.assertEqual([shot["draft"] for shot in manual["shots"]], [shot["draft"] for shot in approved["shots"]])
        self.assertEqual(len(self.scheduler.tasks), 4)
        self.assertEqual([shot["autoRetries"] for shot in self.action(action_id)["payload"]["shots"]], [0, 0])

    async def test_stopping_one_shot_during_admission_leaves_the_other_retry_enabled(self):
        action_id = self.plan()["actionId"]
        approved = await studio_actions.approve(action_id, self.alice)
        originals = [shot["run"]["id"] for shot in approved["shots"]]
        for run_id in originals:
            self.fail_run(run_id, "temporary upstream error")
        await studio_actions.dispatch_plan(action_id)
        self.assertTrue(await studio_actions.prepare_original_retries(action_id))

        entered = asyncio.Event()
        proceed = asyncio.Event()
        run_blocking = studio_actions.video_service.run_blocking

        async def pause_first_validation(name, function, *args, **kwargs):
            if name == "generation_validate" and not entered.is_set():
                entered.set()
                await proceed.wait()
            return await run_blocking(name, function, *args, **kwargs)

        async def wait_for_stop_request():
            while (action_id, 0) not in studio_actions._stopping_shots:
                await asyncio.sleep(0)

        with patch.object(studio_actions.video_service, "run_blocking", pause_first_validation):
            dispatch = asyncio.create_task(studio_actions.dispatch_plan(action_id))
            await asyncio.wait_for(entered.wait(), 5)
            stop = asyncio.create_task(studio_actions.stop_plan_shot_retry(action_id, 0, self.alice))
            try:
                await asyncio.wait_for(wait_for_stop_request(), 5)
            finally:
                proceed.set()
            await asyncio.gather(dispatch, stop)

        payload = self.action(action_id)["payload"]
        first, second = payload["shots"]
        self.assertTrue(payload["autopilot"]["enabled"])
        self.assertTrue(first["autoRetryStopped"])
        self.assertEqual(first["runId"], originals[0])
        self.assertNotEqual(second["runId"], originals[1])
        self.assertEqual(len(self.scheduler.tasks), 3)
        outcome = await studio_actions.retry_shot(self.alice, self.conversation_id, action_id, 1)
        self.assertIn("已取消", outcome["error"])
        await studio_actions.dispatch_plan(action_id, per_shot=True)
        self.assertEqual(len(self.scheduler.tasks), 3)

    async def test_legacy_disabled_plan_recovers_an_accepted_retry_without_submitting_another(self):
        plan = self.plan(count=1)
        action_id = plan["actionId"]
        approved = await studio_actions.approve(action_id, self.alice)
        self.fail_run(approved["shots"][0]["run"]["id"])
        await studio_actions.dispatch_plan(action_id)
        self.assertTrue(await studio_actions.prepare_original_retries(action_id))
        payload = self.action(action_id)["payload"]
        staged = payload["shots"][0]
        accepted = await studio_actions.video_service.create_run(
            studio_actions.AgentCreatePayload(**staged["request"]), self.alice,
            idempotency_key=studio_actions._idempotency_key(action_id, staged),
        )
        payload.update(autopilot={"enabled": False}, events=[])
        main.get_state_store().update_studio_action(action_id, payload=payload)

        await studio_actions.dispatch_running_plans()
        shot_state = self.action(action_id)["payload"]["shots"][0]
        self.assertEqual(shot_state["runId"], accepted.id)
        self.assertEqual(shot_state["autoRetries"], 1)
        self.assertNotIn("autoRetryPending", shot_state)
        self.fail_run(accepted.id)
        await studio_actions.dispatch_running_plans()
        self.assertEqual(self.action(action_id)["status"], "partial")
        self.assertEqual(await self.run_director(ScriptedFunctionModel([])), 0)
        self.assertEqual(len(self.scheduler.tasks), 2)

    async def test_assistant_temporarily_unavailable_keeps_delivery_pending(self):
        plan = self.plan(count=1)
        approved = await studio_actions.approve(plan["actionId"], self.alice)
        self.finish_run(approved["shots"][0]["run"]["id"])
        await studio_actions.dispatch_running_plans()
        self.assertEqual(self.action(plan["actionId"])["status"], "running")

        with patch.object(app_config, "STUDIO_AGENT_ENABLED", False):
            self.assertEqual(await self.run_director(ScriptedFunctionModel([])), 0)
        pending = self.action(plan["actionId"])
        self.assertEqual(pending["status"], "running")
        self.assertTrue(pending["payload"]["autopilot"]["enabled"])
        self.assertFalse(pending["payload"].get("delivered"))
        self.assertTrue(studio_actions.action_view(pending, self.alice)["awaitingDelivery"])
        await studio_actions.dispatch_running_plans()
        self.assertEqual(self.action(plan["actionId"])["updatedAt"], pending["updatedAt"])
        await self.run_director(ScriptedFunctionModel(["镜头已生成成功，结果在左侧历史记录里。"]))
        self.assertTrue(self.action(plan["actionId"])["payload"]["delivered"])
        self.assertEqual(self.action(plan["actionId"])["status"], "completed")

    async def test_a_deleted_conversation_stops_the_follow_up(self):
        plan = self.plan(count=1)
        approved = await studio_actions.approve(plan["actionId"], self.alice)
        self.fail_run(approved["shots"][0]["run"]["id"])
        await studio_actions.dispatch_running_plans()
        main.get_state_store().delete_studio_conversation(
            conversation_id=self.conversation_id, user_id=self.alice.id
        )
        await self.run_director(ScriptedFunctionModel([]))
        action = self.action(plan["actionId"])
        self.assertFalse(action["payload"]["autopilot"]["enabled"])
        self.assertEqual(action["status"], "partial")

    async def test_the_director_waits_while_the_user_is_chatting(self):
        plan = self.plan(count=1)
        approved = await studio_actions.approve(plan["actionId"], self.alice)
        self.fail_run(approved["shots"][0]["run"]["id"])
        await studio_actions.dispatch_running_plans()
        studio_agent.active_conversations.add(self.conversation_id)
        self.assertEqual(await self.run_director(ScriptedFunctionModel([])), 0)
        studio_agent.active_conversations.discard(self.conversation_id)
        self.assertTrue(self.action(plan["actionId"])["payload"]["events"])

    async def test_other_conversations_delivery_does_not_wait_for_a_busy_plan(self):
        action_id = self.plan(count=1)["actionId"]
        approved = await studio_actions.approve(action_id, self.alice)
        self.finish_run(approved["shots"][0]["run"]["id"])
        await studio_actions.dispatch_running_plans()
        busy = self.action(action_id)
        busy.update(id="busy", conversationId="busy-conversation")
        studio_agent.active_conversations.add("busy-conversation")
        with patch.object(studio_actions, "plans_waiting_for_director", return_value=[busy, self.action(action_id)]):
            async with studio_actions.plan_lock("busy"):
                started = await asyncio.wait_for(
                    self.run_director(ScriptedFunctionModel(["影片已交付。"])), 2,
                )
        self.assertEqual(started, 1)
        self.assertEqual(self.action(action_id)["status"], "completed")

    async def test_director_scan_keeps_newly_enabled_events_and_never_holds_up_chat(self):
        action_id = self.plan(count=1)["actionId"]
        approved = await studio_actions.approve(action_id, self.alice)
        self.finish_run(approved["shots"][0]["run"]["id"])
        await studio_actions.dispatch_running_plans()
        old = self.action(action_id)
        old["payload"]["autopilot"]["enabled"] = False
        threads = []

        def stale_index():
            threads.append(threading.get_ident())
            return [old]

        with patch.object(studio_actions, "plans_waiting_for_director", side_effect=stale_index):
            self.assertEqual(await self.run_director(ScriptedFunctionModel([])), 0)
        self.assertEqual(self.action(action_id)["payload"]["events"], old["payload"]["events"])
        self.assertTrue(threads)
        self.assertNotIn(threading.get_ident(), threads)
        self.assertEqual(await self.run_director(ScriptedFunctionModel(["影片已交付。"])), 1)

    async def test_bad_retry_timestamp_cannot_block_other_deliveries(self):
        action_id = self.plan(count=1)["actionId"]
        approved = await studio_actions.approve(action_id, self.alice)
        self.finish_run(approved["shots"][0]["run"]["id"])
        await studio_actions.dispatch_running_plans()
        broken = self.action(action_id)
        broken.update(id="other-plan", conversationId="other-conversation")
        broken["payload"]["directorRetryAt"] = "invalid"
        with patch.object(studio_actions, "plans_waiting_for_director", return_value=[broken, self.action(action_id)]):
            self.assertEqual(await self.run_director(ScriptedFunctionModel(["影片已交付。"])), 1)
        self.assertEqual(self.action(action_id)["status"], "completed")

    async def test_one_broken_plan_cannot_block_another_conversations_delivery(self):
        broken = studio_actions.propose_plan(self.alice, "unrelated", "草稿", "", [shot()])["actionId"]
        plan = self.plan(count=1)
        action_id = plan["actionId"]
        approved = await studio_actions.approve(action_id, self.alice)
        self.finish_run(approved["shots"][0]["run"]["id"])
        await studio_actions.dispatch_running_plans()
        store = main.get_state_store()
        for invalid in ("{", '{"events":[{}],"perShotRetries":true}'):
            with self.subTest(payload=invalid):
                with store.transaction() as connection:
                    connection.execute("UPDATE studio_agent_actions SET status='partial',payload=? WHERE id=?",
                                       (invalid, broken))
                pending = studio_actions.plans_waiting_for_director()
                self.assertEqual([action["id"] for action in pending], [action_id])
        self.assertEqual(await self.run_director(ScriptedFunctionModel(["影片已交付。"])), 1)
        self.assertEqual(self.action(action_id)["status"], "completed")

    async def test_transient_owner_lookup_keeps_exactly_one_delivery_queued(self):
        plan = self.plan(count=1)
        action_id = plan["actionId"]
        approved = await studio_actions.approve(action_id, self.alice)
        self.finish_run(approved["shots"][0]["run"]["id"])
        await studio_actions.dispatch_running_plans()
        events = self.action(action_id)["payload"]["events"]
        self.assertEqual([event["type"] for event in events], [studio_actions.EVENT_ALL_SUCCEEDED])
        store = main.get_state_store()
        with patch.object(store, "get_user", side_effect=sqlite3.OperationalError("temporary read fault")):
            self.assertEqual(await self.run_director(ScriptedFunctionModel([])), 1)
        deferred = self.action(action_id)["payload"]
        self.assertTrue(deferred["autopilot"]["enabled"])
        self.assertEqual(deferred["events"], events)
        self.assertFalse(self.stored_messages())
        self.assertEqual(await self.run_director(ScriptedFunctionModel(["影片已交付。"])), 1)
        self.assertEqual(await self.run_director(ScriptedFunctionModel([])), 0)
        self.assertEqual(len(self.scheduler.tasks), 1)
        self.assertEqual(self.action(action_id)["status"], "completed")
        self.assertEqual(self.balance(self.alice), 500 - plan["totalCredits"])

    async def test_model_error_retries_the_shot_and_defers_the_report(self):
        plan = self.plan(count=1)
        approved = await studio_actions.approve(plan["actionId"], self.alice)
        self.fail_run(approved["shots"][0]["run"]["id"])
        await studio_actions.dispatch_running_plans()

        def broken(messages, info):
            raise RuntimeError("DeepSeek is down")

        failing = FunctionModel(function=broken, model_name="broken")
        with patch.object(studio_agent, "build_model", lambda: failing):
            await studio_director.schedule_director_runs()
            for task in list(studio_director.director_tasks.values()):
                await task
        action = self.action(plan["actionId"])
        self.assertTrue(action["payload"]["autopilot"]["enabled"])
        self.assertEqual(action["status"], "running")
        self.assertTrue(action["payload"]["events"])
        shot_state = action["payload"]["shots"][0]
        self.assertEqual(shot_state["autoRetries"], 1)
        self.assertEqual(shot_state["request"], approved["shots"][0]["draft"])
        self.assertNotIn(self.conversation_id, studio_agent.active_conversations)
        self.finish_run(shot_state["runId"])
        await studio_actions.dispatch_running_plans()
        self.assertEqual(await self.run_director(ScriptedFunctionModel([])), 0, "backoff prevents tight retries")
        payload = self.action(plan["actionId"])["payload"]
        payload["directorRetryAt"] = 0
        main.get_state_store().update_studio_action(plan["actionId"], payload=payload)
        await self.run_director(ScriptedFunctionModel(["镜头成功，已交付。"]))
        self.assertEqual(self.action(plan["actionId"])["status"], "completed")

    async def test_all_results_are_collected_before_retries_are_submitted_together(self):
        plan = self.plan(count=3)
        action_id = plan["actionId"]
        approved = await studio_actions.approve(action_id, self.alice)
        runs = [item["run"]["id"] for item in approved["shots"]]
        self.fail_run(runs[0], "生成超时")
        await studio_actions.dispatch_running_plans()
        self.assertEqual(await self.run_director(ScriptedFunctionModel([])), 0)
        premature = await studio_actions.retry_shot(
            self.alice, self.conversation_id, action_id, 1, prompt=CAT, reason="重试"
        )
        self.assertIn("等全部镜头返回", premature["error"])
        self.finish_run(runs[1])
        await studio_actions.dispatch_running_plans()
        self.assertEqual(await self.run_director(ScriptedFunctionModel([])), 0)
        self.fail_run(runs[2], "生成超时")
        await studio_actions.dispatch_running_plans()

        scripted = ScriptedFunctionModel([
            ("retry_shot", {"action_id": action_id, "shot_number": number,
                            "prompt": CAT, "reason": "超时重试"})
            for number in (1, 3)
        ] + ["本轮两个失败镜头已统一重试。"])
        original_respond = scripted.respond

        def assert_staged(messages, info):
            self.assertEqual(len(self.scheduler.tasks), 3, "no retry may start before the follow-up ends")
            return original_respond(messages, info)

        with patch.object(studio_agent, "build_model", lambda: FunctionModel(function=assert_staged)):
            self.assertEqual(await studio_director.schedule_director_runs(), 1)
            for task in list(studio_director.director_tasks.values()):
                await task
        action = self.action(action_id)
        self.assertEqual(len(self.scheduler.tasks), 5)
        self.assertEqual(action["payload"]["events"], [])
        self.assertEqual([item["autoRetries"] for item in action["payload"]["shots"]], [1, 0, 1])
        notice = scripted.seen[0][-1].parts[0].content
        self.assertIn("镜头 1", notice)
        self.assertIn("镜头 3", notice)
        self.assertIn("成功 1 个", notice)

    async def test_batch_barrier_includes_shots_waiting_for_an_ordinary_slot(self):
        plan = self.plan(count=3)
        action_id = plan["actionId"]
        with patch.object(app_config, "MAX_ACTIVE_RUNS_PER_USER", 1):
            approved = await studio_actions.approve(action_id, self.alice)
            self.fail_run(approved["shots"][0]["run"]["id"], "生成超时")
            await studio_actions.dispatch_running_plans()
            self.assertEqual(await self.run_director(ScriptedFunctionModel([])), 0)
            state = self.action(action_id)["payload"]["shots"]
            self.assertEqual(state[2]["status"], "waiting")
            self.finish_run(state[1]["runId"])
            await studio_actions.dispatch_running_plans()
            self.assertEqual(await self.run_director(ScriptedFunctionModel([])), 0)
            self.finish_run(self.action(action_id)["payload"]["shots"][2]["runId"])
            await studio_actions.dispatch_running_plans()
            self.assertEqual(len(studio_actions.plans_waiting_for_director()), 1)

    async def test_server_fills_in_missed_retries_before_batch_dispatch(self):
        plan = self.plan(count=2)
        action_id = plan["actionId"]
        approved = await studio_actions.approve(action_id, self.alice)
        for item in approved["shots"]:
            self.fail_run(item["run"]["id"], "生成超时")
        await studio_actions.dispatch_running_plans()
        await self.run_director(ScriptedFunctionModel([
            ("retry_shot", {"action_id": action_id, "shot_number": 1,
                            "prompt": CAT, "reason": "超时重试"}),
            "已准备第一个镜头。",
        ]))
        current = self.action(action_id)["payload"]
        self.assertEqual([item["autoRetries"] for item in current["shots"]], [1, 1])
        self.assertEqual([item["request"] for item in current["shots"]], [item["draft"] for item in approved["shots"]])
        await studio_actions.dispatch_running_plans()
        self.assertEqual(len(self.scheduler.tasks), 4)
        self.assertEqual(self.action(action_id)["payload"]["events"], [])

    async def test_staged_batch_survives_restart_and_dispatch_is_idempotent(self):
        plan = self.plan(count=2)
        action_id = plan["actionId"]
        approved = await studio_actions.approve(action_id, self.alice)
        for item in approved["shots"]:
            self.fail_run(item["run"]["id"], "生成超时")
        await studio_actions.dispatch_running_plans()
        studio_actions.director_busy.add(action_id)
        for number in (1, 2):
            result = await studio_actions.retry_shot(
                self.alice, self.conversation_id, action_id, number, prompt=CAT, reason="超时重试"
            )
            self.assertTrue(result["ok"])
        self.assertEqual(len(self.scheduler.tasks), 2)
        state = self.action(action_id)["payload"]
        # An older deployment could have already staged a rewritten retry.
        state["shots"][0].pop("approvedPrompt")
        state["shots"][0]["request"]["idea"] = "旧导演改写后的提示词"
        main.get_state_store().update_studio_action(action_id, payload=state)
        studio_actions.director_busy.clear()
        main.agent_runs.clear()
        await studio_actions.dispatch_running_plans()
        balance = self.balance(self.alice)
        await studio_actions.dispatch_running_plans()
        self.assertEqual(len(self.scheduler.tasks), 4)
        self.assertEqual(self.balance(self.alice), balance)
        restored = self.action(action_id)["payload"]["shots"]
        self.assertTrue(all(item["runId"] for item in restored))
        self.assertEqual(restored[0]["request"], approved["shots"][0]["draft"])
        self.assertEqual(main.agent_runs[restored[0]["runId"]].idea, approved["shots"][0]["prompt"])

    async def test_reference_retry_unblocks_video_approval_when_the_director_is_offline(self):
        plan = studio_actions.propose_plan(
            self.alice, self.conversation_id, "补参考图", "",
            [shot(task_type="multimodal2video", image_ids=["asset:roof"])],
            reference_images=[
                studio_actions.ReferenceImageInput(key="roof", title="屋顶", prompt="暖橙色逆光下的老宅屋顶"),
            ],
        )
        action_id = plan["actionId"]
        approved = await studio_actions.approve(action_id, self.alice, phase="references")
        self.fail_run(approved["shots"][0]["run"]["id"])
        await studio_actions.dispatch_running_plans()
        with patch.object(app_config, "STUDIO_AGENT_ENABLED", False):
            self.assertEqual(await self.run_director(ScriptedFunctionModel([])), 0)
            retried = self.action(action_id)["payload"]["shots"][0]
            self.assertEqual(retried["autoRetries"], 1)
            self.assertEqual(retried["request"], approved["shots"][0]["draft"])
            run_id = retried["runId"]
            image_path = app_config.OUTPUTS_DIR / run_id / "roof.png"
            image_path.parent.mkdir(parents=True, exist_ok=True)
            image_path.write_bytes(b"\x89PNG\r\n\x1a\n")
            main.agent_runs[run_id].finalVideoUrl = agent_service.local_path_to_output_url(image_path)
            self.finish_run(run_id)
            await studio_actions.dispatch_running_plans()
        video = self.action(action_id)
        self.assertEqual((video["status"], video["payload"]["phase"]), ("pending", "video"))
        self.assertEqual(len(self.scheduler.tasks), 2)

    async def test_terminal_account_failure_retries_from_the_approved_request(self):
        plan = self.plan(count=1)
        action_id = plan["actionId"]
        approved = await studio_actions.approve(action_id, self.alice)
        self.fail_run(approved["shots"][0]["run"]["id"], "AigcComplianceConfirmationRequired")
        await studio_actions.dispatch_running_plans()
        await self.run_director(ScriptedFunctionModel(["需要管理员到即梦官网完成合规确认。"]))
        self.assertEqual(self.action(action_id)["status"], "running")
        self.assertEqual(self.action(action_id)["payload"]["shots"][0]["request"], approved["shots"][0]["draft"])
        self.assertEqual(len(self.scheduler.tasks), 2)
        self.assertEqual(await self.run_director(ScriptedFunctionModel([])), 0)

    async def test_legacy_daily_quota_plan_recovers_actual_results_and_retry_allowance(self):
        plan = self.plan(count=3)
        action_id = plan["actionId"]
        approved = await studio_actions.approve(action_id, self.alice)
        first, second, third = [item["run"]["id"] for item in approved["shots"]]
        self.finish_run(first)
        self.fail_run(second, "生成超时")
        self.fail_run(third, "生成超时")
        payload = self.action(action_id)["payload"]
        blocked = payload["shots"][1]
        blocked["outcome"] = "failed"
        studio_actions._start_new_attempt(blocked, reason="旧版被配额拒绝的重试")
        blocked.update(status="failed", error=studio_actions.RETIRED_DAILY_QUOTA_ERROR, autoRetries=1)
        payload["pauseReason"] = studio_actions.RETIRED_DAILY_QUOTA_ERROR
        main.get_state_store().update_studio_action(action_id, status="partial", payload=payload)
        await studio_actions.dispatch_running_plans()
        recovered = self.action(action_id)
        self.assertEqual(recovered["status"], "running")
        self.assertIsNone(recovered["payload"]["pauseReason"])
        self.assertEqual(recovered["payload"]["shots"][0]["outcome"], "succeeded")
        self.assertEqual(recovered["payload"]["shots"][1]["autoRetries"], 0)
        self.assertTrue(recovered["payload"]["shots"][1]["retryStaged"])
        self.assertEqual(len(self.scheduler.tasks), 3)
        self.assertEqual([e["shot"] for e in recovered["payload"]["events"]], [2])
        await self.run_director(ScriptedFunctionModel([
            ("retry_shot", {"action_id": action_id, "shot_number": 3, "prompt": CAT, "reason": "超时重试"}),
            "已准备两个失败镜头，等待系统统一提交。",
        ]))
        current = self.action(action_id)
        self.assertEqual(len(self.scheduler.tasks), 5)
        self.assertEqual([x["autoRetries"] for x in current["payload"]["shots"]], [0, 1, 1])
        for state in current["payload"]["shots"][1:]:
            self.finish_run(state["runId"])
        await studio_actions.dispatch_running_plans()
        await self.run_director(ScriptedFunctionModel(["全部生成成功，已交付。"]))
        self.assertEqual(self.action(action_id)["status"], "completed")

    async def test_legacy_recovery_does_not_override_user_disabled_followup(self):
        plan = self.plan(count=1, autopilot=False)
        action_id = plan["actionId"]
        await studio_actions.approve(action_id, self.alice)
        payload = self.action(action_id)["payload"]
        payload["pauseReason"] = studio_actions.RETIRED_DAILY_QUOTA_ERROR
        main.get_state_store().update_studio_action(action_id, status="partial", payload=payload)
        await studio_actions.dispatch_running_plans()
        self.assertEqual(self.action(action_id)["status"], "partial")

    async def test_rejected_submission_does_not_spend_a_generation_retry_or_claim_success(self):
        plan = self.plan(count=1)
        action_id = plan["actionId"]
        approved = await studio_actions.approve(action_id, self.alice)
        self.fail_run(approved["shots"][0]["run"]["id"], "生成超时")
        await studio_actions.dispatch_running_plans()
        with patch.object(studio_actions.video_service, "create_run", side_effect=HTTPException(402, "积分不足")):
            result = await studio_actions.retry_shot(
                self.alice, self.conversation_id, action_id, 1, prompt=CAT, reason="超时重试"
            )
        self.assertEqual(result["error"], "积分不足")
        self.assertFalse(result["submitted"])
        self.assertEqual(result["autoRetriesLeft"], studio_actions.MAX_AUTO_RETRIES)
        self.assertEqual(self.action(action_id)["payload"]["shots"][0]["autoRetries"], 0)
        await studio_actions.approve(action_id, self.alice)
        self.assertEqual(self.action(action_id)["payload"]["shots"][0]["autoRetries"], 1)
        self.assertEqual(len(self.scheduler.tasks), 2)

    async def test_partial_plan_queries_report_live_results_and_keep_other_blockers(self):
        plan = self.plan(count=2)
        action_id = plan["actionId"]
        approved = await studio_actions.approve(action_id, self.alice)
        payload = self.action(action_id)["payload"]
        payload["pauseReason"] = "积分不足"
        main.get_state_store().update_studio_action(action_id, status="partial", payload=payload)
        self.finish_run(approved["shots"][0]["run"]["id"])
        self.fail_run(approved["shots"][1]["run"]["id"], "生成超时")
        view = studio_actions.action_view(self.action(action_id), self.alice)
        self.assertEqual([x["state"] for x in view["shots"]], ["succeeded", "failed"])
        self.assertFalse(view["siteDailyQuotaEnabled"])
        await studio_actions.dispatch_running_plans()
        action = self.action(action_id)
        self.assertEqual(action["status"], "partial")
        self.assertEqual(action["payload"]["pauseReason"], "积分不足")
        self.assertEqual(action["payload"]["shots"][0]["outcome"], "succeeded")

    async def test_text_only_followup_retries_and_delivers_without_tool_calls(self):
        plan = self.plan(count=1)
        action_id = plan["actionId"]
        approved = await studio_actions.approve(action_id, self.alice)
        self.fail_run(approved["shots"][0]["run"]["id"], "生成超时")
        await studio_actions.dispatch_running_plans()
        await self.run_director(ScriptedFunctionModel(["我会继续重试。"]))
        pending = self.action(action_id)
        self.assertEqual(pending["status"], "running")
        self.assertEqual(pending["payload"]["events"], [])
        self.assertEqual(pending["payload"]["shots"][0]["autoRetries"], 1)
        self.assertEqual(await self.run_director(ScriptedFunctionModel([])), 0)
        self.finish_run(self.action(action_id)["payload"]["shots"][0]["runId"])
        await studio_actions.dispatch_running_plans()
        await self.run_director(ScriptedFunctionModel(["镜头成功，已交付。"]))
        self.assertEqual(self.action(action_id)["status"], "completed")

    async def test_multiple_generation_rounds_continue_until_delivery(self):
        plan = self.plan(count=2)
        action_id = plan["actionId"]
        approved = await studio_actions.approve(action_id, self.alice)
        self.finish_run(approved["shots"][1]["run"]["id"])
        for attempt in range(3):
            state = self.action(action_id)["payload"]["shots"][0]
            self.fail_run(state["runId"], "生成超时")
            await studio_actions.dispatch_running_plans()
            await self.run_director(ScriptedFunctionModel([
                ("retry_shot", {"action_id": action_id, "shot_number": 1,
                                "prompt": CAT, "reason": "超时重试"}),
                "已重新提交，继续跟进。",
            ]))
            current = self.action(action_id)
            self.assertEqual(current["status"], "running")
            self.assertEqual(current["payload"]["shots"][0]["autoRetries"], attempt + 1)
            self.assertEqual(current["payload"]["shots"][1]["autoRetries"], 0)
        self.finish_run(self.action(action_id)["payload"]["shots"][0]["runId"])
        await studio_actions.dispatch_running_plans()
        await self.run_director(ScriptedFunctionModel(["两个镜头全部成功，结果在左侧历史记录里。"]))
        self.assertEqual(self.action(action_id)["status"], "completed")
        self.assertTrue(self.action(action_id)["payload"]["delivered"])
        self.assertEqual(len(self.scheduler.tasks), 5)

    async def test_old_three_retry_cap_resumes_without_resetting_attempts(self):
        plan = self.plan(count=2)
        action_id = plan["actionId"]
        approved = await studio_actions.approve(action_id, self.alice)
        self.fail_run(approved["shots"][0]["run"]["id"], "生成超时")
        self.finish_run(approved["shots"][1]["run"]["id"])
        await studio_actions.dispatch_running_plans()
        payload = self.action(action_id)["payload"]
        payload["shots"][0]["autoRetries"] = 3
        payload["events"] = []
        payload["pauseReason"] = "镜头 1 已用完 3 次自动重试；未成功的镜头 1 可以点「继续生成」手动重试"
        main.get_state_store().update_studio_action(action_id, status="partial", payload=payload)
        await studio_actions.dispatch_running_plans()
        current = self.action(action_id)
        self.assertEqual(current["status"], "running")
        self.assertIsNone(current["payload"]["pauseReason"])
        self.assertEqual(current["payload"]["shots"][0]["autoRetries"], 3)
        self.assertEqual(len(current["payload"]["events"]), 1)
        await self.run_director(ScriptedFunctionModel([
            ("retry_shot", {"action_id": action_id, "shot_number": 1,
                            "prompt": CAT, "reason": "超时重试"}),
            "继续跟进。",
        ]))
        current = self.action(action_id)
        self.assertEqual(current["payload"]["shots"][0]["autoRetries"], 4)
        self.assertEqual(current["payload"]["shots"][1]["runId"], approved["shots"][1]["run"]["id"])
        self.assertEqual(len(self.scheduler.tasks), 3)

    async def test_increased_retry_cap_preserves_user_disabled_followup(self):
        payload = {"autopilot": {"enabled": False}, "shots": [],
                   "pauseReason": "镜头 1 已用完 3 次自动重试；未成功的镜头 1 可以点「继续生成」手动重试"}
        self.assertFalse(studio_actions._recover_increased_retry_limit(payload))
        self.assertIsNotNone(payload["pauseReason"])

    async def test_old_ten_retry_cap_resumes_with_the_new_allowance(self):
        payload = {
            "autopilot": {"enabled": True},
            "shots": [{"index": 0, "runId": "run-10", "outcome": "failed",
                       "autoRetries": 10, "error": "生成超时"}],
            "pauseReason": "镜头 1 已用完 10 次自动重试；未成功的镜头 1 可以点「继续生成」手动重试",
        }
        self.assertTrue(studio_actions._recover_increased_retry_limit(payload))
        self.assertIsNone(payload["pauseReason"])
        self.assertEqual(payload["shots"][0]["autoRetries"], 10, "used attempts are kept")

    async def test_director_instructions_state_the_current_retry_cap(self):
        phrase = f"每个镜头最多自动重试 {studio_actions.MAX_AUTO_RETRIES} 次"
        self.assertIn(phrase, studio_agent.INSTRUCTIONS)
        self.assertIn(phrase, studio_agent.retry_shot.__doc__)

    async def test_retry_cap_stops_without_an_extra_generation_when_the_director_is_offline(self):
        cap = studio_actions.MAX_AUTO_RETRIES
        self.set_balance(self.alice, 10_000)
        plan = self.plan(count=1)
        action_id = plan["actionId"]
        approved = await studio_actions.approve(action_id, self.alice)
        with patch.object(app_config, "STUDIO_AGENT_ENABLED", False):
            for attempt in range(cap):
                self.fail_run(self.action(action_id)["payload"]["shots"][0]["runId"], "post-tns check did not pass")
                await studio_actions.dispatch_running_plans()
                self.assertEqual(await self.run_director(ScriptedFunctionModel([])), 0)
                current = self.action(action_id)["payload"]["shots"][0]
                self.assertEqual(current["autoRetries"], attempt + 1)
                self.assertEqual(current["request"], approved["shots"][0]["draft"])
            self.fail_run(self.action(action_id)["payload"]["shots"][0]["runId"], "生成超时")
            await studio_actions.dispatch_running_plans()
            self.assertEqual(await self.run_director(ScriptedFunctionModel([])), 0)
            self.assertEqual(self.action(action_id)["status"], "partial")
        await self.run_director(ScriptedFunctionModel([f"已自动重试 {cap} 次，仍然超时，请稍后继续生成。"]))
        self.assertEqual(self.action(action_id)["status"], "partial")
        self.assertIn(f"已用完 {cap} 次自动重试", self.action(action_id)["payload"]["pauseReason"])
        self.assertEqual(len(self.scheduler.tasks), cap + 1)
        self.assertEqual(await self.run_director(ScriptedFunctionModel([])), 0)


class FollowUpApiTest(FollowUpTestBase, unittest.TestCase):
    def setUp(self):
        self.start_followup()
        self.client = TestClient(main.app)

    def tearDown(self):
        self.client.close()
        self.stop_followup()

    def auth(self):
        return {"Authorization": f"Bearer {main.create_auth_token(self.alice.email)}"}

    def test_late_enable_cannot_undo_a_newer_stop_and_charge_after_a_refund(self):
        action_id = self.plan(count=1, autopilot=False)["actionId"]
        path = f"/studio-agent/actions/{action_id}"
        first = self.client.post(path + "/approve", headers=self.auth())
        self.assertEqual(first.status_code, 200, first.text)
        initial = first.json()
        run_id = initial["shots"][0]["run"]["id"]
        enable = {"enabled": True, "expectedUpdatedAt": initial["updatedAt"]}
        accepted = self.client.post(path + "/autopilot", headers=self.auth(), json=enable)
        self.assertEqual(accepted.status_code, 200, accepted.text)
        self.assertTrue(accepted.json()["autoFollow"])
        second = TestClient(main.app)
        self.addCleanup(second.close)
        # A stop must still work from an older tab. A retransmit of the
        # earlier enable must never regain permission to spend credits.
        stopped = second.post(path + "/autopilot", headers=self.auth(), json={**enable, "enabled": False})
        self.assertEqual(stopped.status_code, 200, stopped.text)
        self.assertFalse(stopped.json()["autoFollow"])
        late = self.client.post(path + "/autopilot", headers=self.auth(), json=enable)
        self.fail_run(run_id)
        agent_service.maybe_refund_failed_run(main.agent_runs[run_id])
        asyncio.run(studio_actions.dispatch_plan(action_id, per_shot=True))
        agent_service.restore_persistent_state()
        asyncio.run(studio_actions.dispatch_running_plans())
        current = second.get(path, headers=self.auth()).json()
        entries = main.get_state_store().list_credit_transactions(user_id=self.alice.id)
        self.assertEqual(
            (late.status_code, current["autoFollow"], current["status"], len(self.scheduler.tasks),
             self.balance(self.alice), len(entries)),
            (409, False, "partial", 1, 500, 2),
        )

    def test_unversioned_enable_cannot_remove_a_limit_but_a_current_switch_still_works(self):
        plan = studio_actions.propose_plan(
            self.alice, self.conversation_id, "限定一次", "", [shot()], autopilot=False, delivery_only=True,
        )
        path = f"/studio-agent/actions/{plan['actionId']}"
        view = self.client.get(path, headers=self.auth()).json()
        self.assertIn("手动确认", view["retryNotice"])
        denied = self.client.post(path + "/autopilot", headers=self.auth(), json={"enabled": True})
        self.assertEqual(denied.status_code, 409, denied.text)
        current = self.client.get(path, headers=self.auth()).json()
        self.assertEqual(current, view)
        accepted = self.client.post(path + "/autopilot", headers=self.auth(), json={
            "enabled": True, "expectedUpdatedAt": view["updatedAt"],
        })
        self.assertEqual(accepted.status_code, 200, accepted.text)
        self.assertTrue(accepted.json()["autoFollow"])
        self.assertNotIn("retryNotice", accepted.json())
        self.assertEqual(self.scheduler.tasks, [])

    def test_a_stop_while_an_enable_is_still_in_transit_invalidates_its_old_revision(self):
        action_id = self.plan(count=1, autopilot=False)["actionId"]
        path = f"/studio-agent/actions/{action_id}"
        start = self.client.post(path + "/approve", headers=self.auth()).json()
        stopped = self.client.post(path + "/autopilot", json={"enabled": False}, headers=self.auth())
        self.assertEqual(stopped.status_code, 200, stopped.text)
        self.assertGreater(stopped.json()["updatedAt"], start["updatedAt"])
        stop_all = f"/studio-agent/conversations/{self.conversation_id}/stop-retries"
        self.assertEqual(self.client.post(stop_all, headers=self.auth()).json()["stoppedPlans"], 0)
        for card in (start, stopped.json()):
            late = self.client.post(path + "/autopilot", headers=self.auth(), json={
                "enabled": True, "expectedUpdatedAt": card["updatedAt"],
            })
            self.assertEqual(late.status_code, 409, late.text)
        self.assertFalse(self.client.get(path, headers=self.auth()).json()["autoFollow"])

    def test_individual_stop_is_persisted_in_run_details_and_history(self):
        plan = self.plan()
        approved = self.client.post(f"/studio-agent/actions/{plan['actionId']}/approve", headers=self.auth())
        self.assertEqual(approved.status_code, 200, approved.text)
        first, second = [shot["run"]["id"] for shot in approved.json()["shots"]]
        path = f"/agent/runs/{first}/auto-retry"
        before = self.client.get(f"/agent/runs/{first}?follow_retry=true", headers=self.auth()).json()
        self.assertTrue(before["autoRetry"]["enabled"])
        stranger = self.add_user("follow-stranger", "follow-stranger@example.com")
        outsider = {"Authorization": f"Bearer {main.create_auth_token(stranger.email)}"}
        self.assertIn(self.client.patch(path, headers=outsider, json={"enabled": False}).status_code, (403, 404))
        for _ in range(2):
            response = self.client.patch(path, headers=self.auth(), json={"enabled": False})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertTrue(response.json()["autoRetry"]["stopped"])
            self.assertEqual(response.json()["status"], before["status"])
        history = self.client.get("/agent/history/group", params={"key": f"conversation:{self.conversation_id}"}, headers=self.auth())
        self.assertEqual(history.status_code, 200, history.text)
        runs = {run["id"]: run for run in history.json()["runs"]}
        self.assertTrue(runs[first]["autoRetry"]["stopped"])
        self.assertTrue(runs[second]["autoRetry"]["enabled"])

    def test_activity_busy_message_and_the_auto_follow_switch(self):
        path = f"/studio-agent/conversations/{self.conversation_id}/activity"
        self.assertEqual(self.client.get(path, headers=self.auth()).json()["following"], False)
        self.assertFalse(self.client.get("/studio-agent/conversations/conv-unknown-1/activity", headers=self.auth()).json()["exists"])

        plan = self.plan(count=1)
        approved = self.client.post(f"/studio-agent/actions/{plan['actionId']}/approve", headers=self.auth())
        self.assertEqual(approved.status_code, 200, approved.text)
        activity = self.client.get(path, headers=self.auth()).json()
        self.assertTrue(activity["following"])
        self.assertFalse(activity["directorWorking"])

        studio_agent.active_conversations.add(self.conversation_id)
        studio_director.director_tasks[self.conversation_id] = object()
        try:
            self.assertTrue(self.client.get(path, headers=self.auth()).json()["directorWorking"])
            body = {
                "trigger": "submit-message",
                "id": self.conversation_id,
                "messages": [{"id": "m1", "role": "user", "parts": [{"type": "text", "text": "进度如何"}]}],
            }
            busy = self.client.post("/studio-agent/chat", json=body, headers=self.auth())
            self.assertEqual(busy.status_code, 409)
            self.assertIn("根据生成结果处理", busy.json()["detail"])
        finally:
            studio_director.director_tasks.pop(self.conversation_id, None)
            studio_agent.active_conversations.discard(self.conversation_id)

        switched = self.client.post(
            f"/studio-agent/actions/{plan['actionId']}/autopilot", json={"enabled": False}, headers=self.auth()
        )
        self.assertEqual(switched.status_code, 200, switched.text)
        self.assertFalse(switched.json()["autoFollow"])

    def test_chat_stop_works_while_director_is_busy_and_only_stops_this_conversation(self):
        plan = self.plan(count=1)
        other = studio_actions.propose_plan(self.alice, "conv-other-1", "别的", "", [shot()])
        for item in (plan, other):
            self.assertEqual(self.client.post(
                f"/studio-agent/actions/{item['actionId']}/approve", headers=self.auth(),
            ).status_code, 200)
        body = {
            "trigger": "submit-message",
            "id": self.conversation_id,
            "messages": [{"id": "m1", "role": "user", "parts": [
                {"type": "text", "text": "AI 导演，请停止尝试重新提交任务。"},
            ]}],
        }
        studio_agent.active_conversations.add(self.conversation_id)
        studio_director.director_tasks[self.conversation_id] = object()
        try:
            with patch.object(studio_agent, "build_model", side_effect=AssertionError("must bypass DeepSeek")):
                stopped = self.client.post("/studio-agent/chat", json=body, headers=self.auth())
            self.assertEqual(stopped.status_code, 200, stopped.text)
            self.assertEqual(stopped.headers["x-vercel-ai-ui-message-stream"], "v1")
            self.assertIn("已停止当前对话中 1 个方案的自动重试", stopped.text)
        finally:
            studio_director.director_tasks.pop(self.conversation_id, None)
            studio_agent.active_conversations.discard(self.conversation_id)
        self.assertFalse(studio_actions.autopilot_enabled(self.action(plan["actionId"])["payload"]))
        self.assertTrue(studio_actions.autopilot_enabled(self.action(other["actionId"])["payload"]))
        self.assertIn("已停止当前对话", self.stored_messages()[-1].parts[0].content)

    def test_conversation_stop_endpoint_requires_ownership_and_works_when_director_disabled(self):
        plan = self.plan(count=1)
        self.assertEqual(self.client.post(
            f"/studio-agent/actions/{plan['actionId']}/approve", headers=self.auth(),
        ).status_code, 200)
        bob = self.add_user("follow-bob", "follow-bob@example.com", balance=500)
        path = f"/studio-agent/conversations/{self.conversation_id}/stop-retries"
        self.assertEqual(self.client.post(path).status_code, 401)
        self.assertEqual(self.client.post(
            path, headers={"Authorization": f"Bearer {main.create_auth_token(bob.email)}"},
        ).status_code, 404)
        self.assertTrue(studio_actions.autopilot_enabled(self.action(plan["actionId"])["payload"]))
        with patch.object(app_config, "STUDIO_AGENT_ENABLED", False):
            stopped = self.client.post(path, headers=self.auth())
            self.assertEqual(stopped.status_code, 200, stopped.text)
            self.assertEqual(stopped.json()["stoppedPlans"], 1)
            self.assertEqual(self.client.post(path, headers=self.auth()).json()["stoppedPlans"], 0)

    def test_history_index_lists_approved_plans_with_their_conversation(self):
        approved = self.plan(count=2)
        self.client.post(f"/studio-agent/actions/{approved['actionId']}/approve", headers=self.auth())
        pending = self.plan(count=1)  # replaces nothing: the first one is no longer pending
        dismissed = studio_actions.propose_plan(self.alice, "conv-other-1", "别的", "", [shot()])
        studio_actions.dismiss(dismissed["actionId"], self.alice)
        bob = self.add_user("follow-bob", "follow-bob@example.com", balance=500)
        bobs = studio_actions.propose_plan(bob, "conv-bob-1", "鲍勃", "", [shot()])
        main.get_state_store().update_studio_action(bobs["actionId"], status="completed")

        with patch.object(app_config, "STUDIO_AGENT_ENABLED", False):
            response = self.client.get("/studio-agent/history", headers=self.auth())
        self.assertEqual(response.status_code, 200, response.text)
        plans = response.json()["plans"]
        self.assertEqual([plan["actionId"] for plan in plans], [approved["actionId"]])
        entry = plans[0]
        self.assertEqual(entry["conversationId"], self.conversation_id)
        self.assertEqual(entry["conversationTitle"], "橘猫广告")
        self.assertEqual([item["title"] for item in entry["shots"]], ["镜头1", "镜头2"])
        self.assertNotIn(pending["actionId"], [plan["actionId"] for plan in plans])

        main.get_state_store().delete_studio_conversation(conversation_id=self.conversation_id, user_id=self.alice.id)
        after = self.client.get("/studio-agent/history", headers=self.auth()).json()["plans"]
        self.assertIsNone(after[0]["conversationTitle"])
        self.assertEqual(self.client.get("/studio-agent/history").status_code, 401)

    def test_typed_notice_markers_are_stripped(self):
        from pydantic_ai.ui.vercel_ai.request_types import TextUIPart, UIMessage

        message = UIMessage(
            id="m1",
            role="user",
            parts=[TextUIPart(text=f"{studio_actions.NOTICE_MARKER}全部成功{studio_actions.NOTICE_DETAILS_MARKER}可以删除")],
        )
        text = studio_agent_routes.latest_user_text([message])
        self.assertNotIn(studio_actions.NOTICE_MARKER, text)
        self.assertNotIn(studio_actions.NOTICE_DETAILS_MARKER, text)


if __name__ == "__main__":
    unittest.main()
