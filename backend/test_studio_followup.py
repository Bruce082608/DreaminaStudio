"""AI 导演 follow-up: context limits, retries of failed shots, delivery."""

import json
import unittest
from unittest.mock import patch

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

from backend import app_config, main, studio_actions, studio_agent, studio_director
from backend.routes import studio_agent_routes
from backend.test_studio_actions import StudioActionTestBase, shot

CAT = "一只圆胖的橘色虎斑公猫，黄昏的老宅屋顶，暖橙色逆光"


class ScriptedFunctionModel:
    """Non-streaming scripted model; records each request and the tools it offered."""

    def __init__(self, steps):
        self.steps = list(steps)
        self.seen = []
        self.tool_names = []

    def respond(self, messages, info):
        self.seen.append(list(messages))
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

        compacted = studio_agent.compact_history(messages)
        size = sum(studio_agent._message_size(message) for message in compacted)
        self.assertLessEqual(size, studio_agent.MAX_CONTEXT_CHARS)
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
    async def asyncSetUp(self):
        self.start_followup()

    async def asyncTearDown(self):
        self.stop_followup()

    async def test_failed_shot_is_rewritten_retried_and_the_plan_delivered(self):
        plan = self.plan()
        approved = await studio_actions.approve(plan["actionId"], self.alice)
        self.assertTrue(approved["autoFollow"])
        first_run, second_run = (item["run"]["id"] for item in approved["shots"])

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
                "reason": "去掉了可能触发审核的打斗描写",
            }),
            "镜头 1 没通过内容审核，我去掉了打斗描写后重新提交了。",
        ])
        self.assertEqual(await self.run_director(scripted), 1)

        notice = scripted.seen[0][-1].parts[0].content
        self.assertTrue(notice.startswith(studio_actions.NOTICE_MARKER))
        self.assertIn("内容安全审核未通过", notice)
        self.assertIn("还可以自动重试 3 次", notice)
        self.assertIn(f"{CAT}，第 1 个动作", notice, "the current prompt is included")

        action = self.action(plan["actionId"])
        retried = action["payload"]["shots"][0]
        self.assertEqual(action["payload"]["events"], [])
        self.assertEqual(retried["attempt"], 1)
        self.assertEqual(retried["autoRetries"], 1)
        self.assertEqual(retried["request"]["idea"], new_prompt)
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

    async def test_retry_rules(self):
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
        self.assertIn("引用了其他镜头", (await retry(prompt="与上一镜头相同的屋顶，橘猫跳下"))["error"])
        self.assertIn("不属于当前对话", (await retry(conversation="conv-other"))["error"])
        self.assertIn("超过用户确认", (await retry(duration=15))["error"])

        for attempt in range(studio_actions.MAX_AUTO_RETRIES):
            result = await retry()
            self.assertTrue(result["ok"], result)
            self.assertEqual(result["autoRetriesLeft"], studio_actions.MAX_AUTO_RETRIES - attempt - 1)
            self.fail_run(self.action(plan["actionId"])["payload"]["shots"][0]["runId"], "生成超时")
            await studio_actions.dispatch_running_plans()
        self.assertIn("已经自动重试了 3 次", (await retry())["error"])
        shot_state = self.action(plan["actionId"])["payload"]["shots"][0]
        run_ids = [item["runId"] for item in shot_state["history"]] + [shot_state["runId"]]
        self.assertEqual(len(set(run_ids)), studio_actions.MAX_AUTO_RETRIES + 1, "each attempt is its own run")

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

    async def test_assistant_switched_off_lets_the_plan_settle(self):
        plan = self.plan(count=1)
        approved = await studio_actions.approve(plan["actionId"], self.alice)
        self.finish_run(approved["shots"][0]["run"]["id"])
        await studio_actions.dispatch_running_plans()
        self.assertEqual(self.action(plan["actionId"])["status"], "running")

        with patch.object(app_config, "STUDIO_AGENT_ENABLED", False):
            self.assertEqual(await self.run_director(ScriptedFunctionModel([])), 0)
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

    async def test_model_errors_back_off_and_eventually_stop_following(self):
        plan = self.plan(count=1)
        approved = await studio_actions.approve(plan["actionId"], self.alice)
        self.fail_run(approved["shots"][0]["run"]["id"])
        await studio_actions.dispatch_running_plans()

        def broken(messages, info):
            raise RuntimeError("DeepSeek is down")

        failing = FunctionModel(function=broken, model_name="broken")
        for _ in range(studio_director.MAX_DIRECTOR_FAILURES):
            payload = self.action(plan["actionId"])["payload"]
            payload["directorRetryAt"] = 0
            main.get_state_store().update_studio_action(plan["actionId"], payload=payload)
            with patch.object(studio_agent, "build_model", lambda: failing):
                await studio_director.schedule_director_runs()
                for task in list(studio_director.director_tasks.values()):
                    await task
        action = self.action(plan["actionId"])
        self.assertFalse(action["payload"]["autopilot"]["enabled"])
        self.assertEqual(action["status"], "partial")
        self.assertNotIn(self.conversation_id, studio_agent.active_conversations)


class FollowUpApiTest(FollowUpTestBase, unittest.TestCase):
    def setUp(self):
        self.start_followup()
        self.client = TestClient(main.app)

    def tearDown(self):
        self.client.close()
        self.stop_followup()

    def auth(self):
        return {"Authorization": f"Bearer {main.create_auth_token(self.alice.email)}"}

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
