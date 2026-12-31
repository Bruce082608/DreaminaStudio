import json
import unittest
from unittest.mock import patch

import httpx2
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic_ai.models.function import FunctionModel

from backend import app_config, billing_service, main, recharge_codes, studio_agent, studio_gateway
from backend.test_studio_agent import IsolatedDataMixin, ScriptedModel, chat_body, stream_events, user_message


def gateway_response(model, *, tool=None, text="测试回复"):
    item = (
        {"id": "fc_test", "type": "function_call", "call_id": "call_test", "name": tool, "arguments": "{}"}
        if tool else {
            "id": "msg_test", "type": "message", "role": "assistant",
            "content": [{"type": "output_text", "text": text, "annotations": []}],
        }
    )
    started_item = {**item, "status": "in_progress"}
    started_item.update({"arguments": ""} if tool else {"content": []})
    final_item = {**item, "status": "completed"}
    response = {
        "id": "resp_test", "object": "response", "created_at": 1, "model": model, "store": False,
        "status": "in_progress", "output": [], "parallel_tool_calls": True, "tool_choice": "auto", "tools": [],
    }
    events = [
        {"type": "response.created", "response": response},
        {"type": "response.output_item.added", "output_index": 0, "item": started_item},
    ]
    if tool:
        events.append({
            "type": "response.function_call_arguments.delta", "output_index": 0,
            "item_id": item["id"], "delta": "{}",
        })
    else:
        events.extend([
            {
                "type": "response.content_part.added", "output_index": 0, "content_index": 0,
                "item_id": item["id"], "part": {"type": "output_text", "text": "", "annotations": []},
            },
            {
                "type": "response.output_text.delta", "output_index": 0, "content_index": 0,
                "item_id": item["id"], "delta": text, "logprobs": [],
            },
        ])
    events.extend([
        {"type": "response.output_item.done", "output_index": 0, "item": final_item},
        {
            "type": "response.completed",
            "response": {
                **response, "status": "completed", "output": [final_item],
                "usage": {
                    "input_tokens": 100, "input_tokens_details": {"cached_tokens": 0},
                    "output_tokens": 5, "output_tokens_details": {"reasoning_tokens": 0}, "total_tokens": 105,
                },
            },
        },
    ])
    body = "".join(
        f"data: {json.dumps(dict(event, sequence_number=index), ensure_ascii=False)}\n\n"
        for index, event in enumerate(events)
    ) + "data: [DONE]\n\n"
    return httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=body)


def chat_completion_response(model, *, tool=None, text="测试回复"):
    delta = {"role": "assistant"}
    if tool:
        delta["tool_calls"] = [{
            "index": 0, "id": "call_test", "type": "function",
            "function": {"name": tool, "arguments": "{}"},
        }]
    else:
        delta["content"] = text
    chunk = {"object": "chat.completion.chunk", "created": 1, "model": model, "id": "cmpl_test"}
    events = [
        {**chunk, "choices": [{"index": 0, "delta": delta, "finish_reason": None}]},
        {**chunk, "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls" if tool else "stop"}]},
    ]
    body = "".join(f"data: {json.dumps(event, ensure_ascii=False)}\n\n" for event in events) + "data: [DONE]\n\n"
    return httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=body)


class StudioGatewayTest(IsolatedDataMixin, unittest.TestCase):
    PATH = "/admin/studio-agent/gateway"
    API_KEY = "sk-mock-gateway-key"
    MODEL = studio_gateway.DEFAULT_MODEL

    def setUp(self):
        self.start_isolated_data()
        self.addCleanup(self.stop_isolated_data)
        enabled = patch.object(app_config, "STUDIO_AGENT_ENABLED", True)
        enabled.start()
        self.addCleanup(enabled.stop)
        self.super_admin = self.add_user("gateway-super-admin", "gateway-super-admin@example.com", role="super_admin")
        self.admin = self.add_user("gateway-admin", "gateway-admin@example.com", role="admin")
        self.member = self.add_user("gateway-member", "gateway-member@example.com")
        self.client = TestClient(main.app)
        self.addCleanup(self.client.close)
        self.calls = []
        self.provider_error = False
        self.responses_unavailable = False
        self.responses_incomplete = False
        self.chat_unavailable = False
        self.catalog = {"data": [{"id": self.MODEL}], "object": "list"}
        transport = httpx2.MockTransport(self.mock_gateway)
        gateway_patch = patch.object(studio_gateway, "AsyncClient", lambda **kwargs: httpx2.AsyncClient(transport=transport, **kwargs))
        gateway_patch.start()
        self.addCleanup(gateway_patch.stop)

    def mock_gateway(self, request):
        self.assertEqual(request.headers["Authorization"], f"Bearer {self.API_KEY}")
        if str(request.url) == studio_gateway.BASE_URL + "/models":
            return httpx2.Response(200, json=self.catalog)
        self.assertIn(str(request.url), {
            studio_gateway.BASE_URL + "/responses", studio_gateway.BASE_URL + "/chat/completions",
        })
        body = json.loads(request.content)
        self.assertEqual(body["model"], self.MODEL)
        self.assertTrue(body["stream"])
        self.calls.append(body)
        if self.provider_error:
            return httpx2.Response(400, json={"error": {"message": self.API_KEY}})
        if request.url.path.endswith("/chat/completions"):
            if self.chat_unavailable:
                return httpx2.Response(404, json={"error": {"message": "Not found"}})
            tool_names = {tool["function"]["name"] for tool in body["tools"]}
            if tool_names == {"check_connection"}:
                self.assertEqual(body["thinking"], {"type": "disabled"})
                return chat_completion_response(self.MODEL, tool="check_connection")
            self.assertEqual(body["thinking"], {"type": "enabled"})
            self.assertEqual(body["reasoning_effort"], "high")
            if not any(item["role"] == "tool" for item in body["messages"]):
                self.assertIn("get_my_balance", tool_names)
                return chat_completion_response(self.MODEL, tool="get_my_balance")
            return chat_completion_response(self.MODEL)
        self.assertIs(body["store"], False)
        if self.responses_unavailable:
            return httpx2.Response(404, json={"error": {"message": "Not found"}})
        if self.responses_incomplete:
            return httpx2.Response(200, headers={"content-type": "text/event-stream"}, text="data: [DONE]\n\n")
        if [tool["name"] for tool in body["tools"]] == ["check_connection"]:
            return gateway_response(self.MODEL, tool="check_connection")
        self.assertEqual(body["reasoning"]["effort"], "high")
        self.assertEqual(body["max_output_tokens"], 32768)
        self.assertNotIn("previous_response_id", body)
        if not any(item.get("type") == "function_call_output" for item in body["input"]):
            self.assertIn("get_my_balance", [tool["name"] for tool in body["tools"]])
            return gateway_response(self.MODEL, tool="get_my_balance")
        return gateway_response(self.MODEL)

    def request(self, method, path, *, user=None, body=None):
        headers = {"Authorization": f"Bearer {main.create_auth_token(user.email)}"} if user else {}
        return self.client.request(method, path, headers=headers, json=body)

    def enable(self):
        return self.request("PUT", self.PATH, user=self.super_admin, body={
            "enabled": True, "model": self.MODEL, "apiKey": self.API_KEY,
        })

    def chat(self, *, user=None, conversation="gateway-conversation", **options):
        return self.request("POST", "/studio-agent/chat", user=user or self.member, body={
            **chat_body(conversation, [user_message("你好")]), **options,
        })

    def test_admin_access_verification_and_write_only_key(self):
        for method, path in [("GET", self.PATH), ("PUT", self.PATH), ("POST", self.PATH + "/test"), ("POST", self.PATH + "/models")]:
            self.assertEqual(self.request(method, path, user=self.member).status_code, 403)
            self.assertEqual(self.request(method, path, user=self.admin).status_code, 403)
        self.provider_error = True
        rejected = self.enable()
        self.assertEqual(rejected.status_code, 400, rejected.text)
        self.assertNotIn(self.API_KEY, rejected.text)
        self.assertFalse(studio_gateway.load_settings().enabled)
        self.provider_error = False
        saved = self.enable()
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertTrue(saved.json()["apiKeySet"])
        self.assertNotIn(self.API_KEY, saved.text)
        read = self.request("GET", self.PATH, user=self.super_admin)
        self.assertNotIn(self.API_KEY, read.text)
        cleared = self.request("PUT", self.PATH, user=self.super_admin, body={"model": self.MODEL, "clearApiKey": True})
        self.assertFalse(cleared.json()["apiKeySet"])
        self.assertFalse(cleared.json()["enabled"])

    def redeem_package(self, member, package_id):
        """Buy a package the 链动小铺 way: a super admin issues a code and the member redeems it."""
        package = billing_service.get_recharge_package(package_id)
        batch = recharge_codes.create_recharge_code_batch(
            recharge_codes.RechargeCodeBatchInput(
                packageId=package.id, quantity=1, credits=package.credits, priceCny=package.priceCny,
            ),
            self.super_admin,
        )
        recharge_codes.redeem_recharge_code(recharge_codes.RechargeCodeInput(code=batch["codes"][0]), member)

    def test_gateway_admin_cannot_issue_a_code_to_unlock_member_access(self):
        package = billing_service.get_recharge_package("creator_500")
        with self.assertRaises(HTTPException) as denied:
            recharge_codes.create_recharge_code_batch(
                recharge_codes.RechargeCodeBatchInput(
                    packageId=package.id, quantity=1, credits=package.credits, priceCny=package.priceCny,
                ),
                self.admin,
            )
        self.assertEqual(denied.exception.status_code, 403)

    def test_only_completed_qualifying_purchases_unlock_gateway(self):
        self.assertEqual(self.enable().status_code, 200)
        self.redeem_package(self.member, "starter_100")
        access = self.request("GET", "/studio-agent/models", user=self.member)
        self.assertEqual(access.json(), {"uncensoredEnabled": True, "uncensoredEligible": False})
        refused = self.chat(modelChoice="uncensored")
        self.assertEqual(refused.status_code, 403)
        self.assertEqual(refused.json()["detail"], "由于成本原因，无审查模型的使用仅开放给plus充值档位及以上用户。")
        self.assertEqual(len(self.calls), 1)

        self.redeem_package(self.member, "creator_500")
        access = self.request("GET", "/studio-agent/models", user=self.member)
        self.assertEqual(access.json(), {"uncensoredEnabled": True, "uncensoredEligible": True})
        sent = self.chat(modelChoice="uncensored")
        self.assertEqual(sent.status_code, 200, sent.text)
        self.assertIn("测试回复", sent.text)
        self.assertEqual(len(self.calls), 3)
        conversation = self.request("GET", "/studio-agent/conversations/gateway-conversation?limit=50", user=self.member)
        self.assertEqual(conversation.json()["modelChoice"], "uncensored")
        self.assertEqual(conversation.json()["contextUsage"]["windowTokens"], 131072)

        self.request("PUT", self.PATH, user=self.super_admin, body={"model": self.MODEL, "enabled": False})
        self.assertEqual(self.chat().status_code, 503)
        with patch.object(studio_agent, "build_model", return_value=ScriptedModel(["正常回复"]).model()):
            normal = self.chat(modelChoice="normal")
        self.assertIn("正常回复", normal.text)
        self.assertEqual(len(self.calls), 3)

    def test_admin_can_use_configured_gateway_before_it_is_opened_to_members(self):
        super_admin = self.super_admin
        initial = self.request("GET", "/studio-agent/models", user=self.admin)
        self.assertTrue(initial.json()["uncensoredSetupRequired"])
        self.assertEqual(self.chat(user=self.admin, modelChoice="uncensored").status_code, 503)

        self.responses_unavailable = True
        saved = self.request("PUT", self.PATH, user=super_admin, body={
            "enabled": False, "model": self.MODEL, "apiKey": self.API_KEY,
        })
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertFalse(saved.json()["enabled"])
        self.assertEqual(saved.json()["protocol"], "Chat Completions")

        self.redeem_package(self.member, "creator_500")
        member_access = self.request("GET", "/studio-agent/models", user=self.member)
        self.assertEqual(member_access.json(), {"uncensoredEnabled": False, "uncensoredEligible": False})
        self.assertEqual(self.chat(modelChoice="uncensored").status_code, 503)
        for admin in (self.admin, super_admin):
            with self.subTest(role=admin.role):
                self.assertFalse(billing_service.user_has_paid_director_tier(admin.id))
                access = self.request("GET", "/studio-agent/models", user=admin)
                self.assertEqual(access.json(), {"uncensoredEnabled": True, "uncensoredEligible": True})
                sent = self.chat(user=admin, conversation=f"conversation-{admin.id}", modelChoice="uncensored")
                self.assertEqual(sent.status_code, 200, sent.text)
                self.assertIn("测试回复", sent.text)

    def test_responses_404_falls_back_and_uses_the_verified_chat_protocol(self):
        self.responses_unavailable = True
        params = {"model": self.MODEL, "apiKey": self.API_KEY}
        preview = self.request("POST", self.PATH + "/test", user=self.super_admin, body=params)
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertEqual(preview.json()["protocol"], "Chat Completions")
        self.assertFalse(studio_gateway.load_settings().apiKey)

        saved = self.enable()
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(saved.json()["protocol"], "Chat Completions")
        self.assertEqual(studio_gateway.load_settings().protocol, "chat_completions")
        self.redeem_package(self.member, "creator_500")
        sent = self.chat(modelChoice="uncensored")
        self.assertIn("测试回复", sent.text)
        self.assertEqual(len(self.calls), 6)
        self.assertTrue(all("messages" in call for call in self.calls[-2:]))

    def test_incomplete_responses_stream_also_falls_back(self):
        self.responses_incomplete = True
        result = self.enable()
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()["protocol"], "Chat Completions")
        self.assertEqual(len(self.calls), 2)

    def test_catalog_can_distinguish_a_listed_model_with_unavailable_routes(self):
        self.responses_unavailable = True
        self.chat_unavailable = True
        response = self.enable()
        self.assertEqual(response.status_code, 400, response.text)
        self.assertIn("模型存在于网关列表", response.json()["detail"])
        self.assertFalse(studio_gateway.load_settings().enabled)

    def test_context_budget_uses_the_verified_model_and_protocol_only(self):
        store = main.get_state_store()
        model = "deepseek-v4.1-flash-1017-cyber"
        with patch.object(app_config, "STUDIO_AGENT_IMAGE_INPUT", True):
            for candidate, protocol, expected in (
                (model, "responses", 1_020_000),
                (model, "chat_completions", 131_072),
                (model + "-fast", "responses", 131_072),
            ):
                with self.subTest(candidate=candidate, protocol=protocol):
                    store.set_metadata(studio_gateway.METADATA_KEY, {"model": candidate, "protocol": protocol})
                    usage = studio_agent.context_usage("[]", "uncensored")
                    self.assertEqual(usage["windowTokens"], expected)
                    self.assertEqual(usage["maxTokens"], expected - 90_112)
                    self.assertEqual(studio_agent.history_budget("uncensored"), usage["maxTokens"])

    def test_admin_can_read_the_current_key_catalog_without_saving_it(self):
        self.catalog = {
            "data": [{"id": "deepseek/Pro-Alternate"}, {"id": self.API_KEY}, {"id": "invalid id!"}],
            "models": [{"slug": "deepseek/Pro-Alternate"}, {"slug": "deepseek-v4-flash"}],
        }
        endpoint = self.PATH + "/models"
        self.assertEqual(self.request("POST", endpoint, user=self.super_admin, body={}).status_code, 400)
        result = self.request("POST", endpoint, user=self.super_admin, body={"apiKey": self.API_KEY})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(set(result.json()["models"]), {"deepseek/Pro-Alternate", "deepseek-v4-flash"})
        self.assertFalse(studio_gateway.load_settings().apiKey)
        self.assertEqual(self.calls, [])

    def test_missing_model_points_to_the_admin_catalog(self):
        self.catalog = {"data": [{"id": "deepseek/Pro-Alternate"}]}
        self.responses_unavailable = True
        self.chat_unavailable = True
        response = self.enable()
        self.assertEqual(response.status_code, 400, response.text)
        self.assertIn("读取可用模型", response.json()["detail"])
        self.assertFalse(studio_gateway.load_settings().enabled)

    def test_redeemed_pro_and_max_packages_unlock_by_package_id(self):
        for package_id in ("studio_1000", "team_3000"):
            with self.subTest(package_id=package_id):
                member = self.add_user(package_id, f"{package_id}@example.com")
                package = billing_service.get_recharge_package(package_id)
                batch = recharge_codes.create_recharge_code_batch(
                    recharge_codes.RechargeCodeBatchInput(
                        packageId=package.id, quantity=1, credits=package.credits, priceCny=package.priceCny,
                    ),
                    self.super_admin,
                )
                self.assertFalse(billing_service.user_has_paid_director_tier(member.id))
                recharge_codes.redeem_recharge_code(recharge_codes.RechargeCodeInput(code=batch["codes"][0]), member)
                self.assertTrue(billing_service.user_has_paid_director_tier(member.id))

    def test_public_chat_masks_model_names_across_deltas_and_in_restored_messages(self):
        async def reply(_history, _info):
            for piece in ("我是 ", "Deep", "Seek-V4-", "Pro", "（", "DeepSeek V4", " Pro", "）。"):
                yield piece

        with patch.object(studio_agent, "build_model", return_value=FunctionModel(stream_function=reply)):
            response = self.chat(modelChoice="normal")
        text = "".join(event["delta"] for event in stream_events(response.text) if event["type"] == "text-delta")
        self.assertEqual(text, "我是 AI 导演（AI 导演）。")
        self.assertNotIn("deepseek", response.text.lower())

        path = "/studio-agent/conversations/gateway-conversation"
        for query in ("", "?limit=50", "?limit=50"):
            result = self.request("GET", path + query, user=self.member)
            self.assertEqual(result.status_code, 200, result.text)
            self.assertNotIn("deepseek", result.text.lower())
            self.assertIn("我是 AI 导演（AI 导演）。", result.text)
