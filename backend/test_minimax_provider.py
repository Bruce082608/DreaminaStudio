"""MiniMax H3 lane: official per-video pricing, request building, polling and error mapping."""
import base64
import json
import unittest
from unittest.mock import patch

import httpx

from backend import app_config, billing, minimax_provider
from backend.dreamina_capabilities import (
    CapabilityError,
    FRAMES2VIDEO_MODELS,
    GenerationRequest,
    MULTIMODAL2VIDEO_MODELS,
    provider_for_model,
    validate_generation_request_params,
)
from backend.generation_errors import failure_kind
from backend.provider_errors import ExternalProviderBusy, ExternalProviderError, ExternalTaskPending
from backend.schemas import AgentRun, AgentRunScene, Shot
from backend.test_studio_agent import IsolatedDataMixin

MP4_BYTES = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2" + b"\x00" * 64
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


class MinimaxPricingTest(unittest.TestCase):
    def assertCost(self, expected_yuan, *args):
        self.assertEqual(billing.minimax_estimated_cost_fen(*args), round(expected_yuan * 100))

    def test_official_per_second_prices(self):
        self.assertCost(2.50, "minimax_h3", "768p", 5)
        self.assertCost(4.00, "minimax_h3", "2k", 5)
        self.assertCost(2.00, "minimax_h3_highspeed", "768p", 5)
        self.assertCost(1.30, "minimax_h3_highspeed", "480p", 5)
        self.assertCost(1.30, "minimax_h3_lite", "768p", 5)
        self.assertCost(0.80, "minimax_h3_lite", "480p", 5)
        self.assertCost(2.50, "minimax_h3_max", "768p", 5)
        self.assertCost(1.65, "minimax_h3_max", "480p", 5)

    def test_input_video_seconds_and_images_beyond_free_quota(self):
        # 5 s output + ceil(6.2) = 7 s input video + 2 images beyond the free 5.
        self.assertCost(2.5 + 3.5 + 0.4, "minimax_h3", "768p", 5, 6.2, 7)
        # H3-Max: 0.97 / s input video at 768P and only 2 free images.
        self.assertCost(2.5 + 0.97 * 4 + 0.5, "minimax_h3_max", "768p", 5, 4.0, 3)
        self.assertCost(2.5, "minimax_h3", "768p", 5, 0, 5)

    def test_credit_quotes(self):
        self.assertEqual(billing.calculate_minimax_credit_cost("minimax_h3", "768p", 5), 53)
        self.assertEqual(billing.calculate_minimax_credit_cost("minimax_h3", "2k", 5), 84)
        self.assertEqual(billing.calculate_minimax_credit_cost("minimax_h3_lite", "480p", 5), 17)
        self.assertEqual(
            billing.calculate_minimax_credit_cost("minimax_h3_lite", "480p", 4, credits_per_yuan=1, minimum_credits=10), 10,
        )
        usage = {"output_seconds": 5, "input_seconds": 7, "input_image_count": 7}
        self.assertAlmostEqual(billing.minimax_cost_yuan_from_usage("minimax_h3", "768p", usage), 6.4)

    def test_capabilities(self):
        self.assertEqual(provider_for_model("minimax_h3_max"), "minimax")
        self.assertIn("minimax_h3", FRAMES2VIDEO_MODELS)
        self.assertIn("minimax_h3_lite", MULTIMODAL2VIDEO_MODELS)
        base = dict(task_type="text2video", prompt="海边", model="minimax_h3", ratio="16:9")
        validate_generation_request_params(GenerationRequest(**base, resolution="2k", duration=15))
        with self.assertRaises(CapabilityError):
            validate_generation_request_params(GenerationRequest(**base, resolution="480p", duration=5))
        with self.assertRaises(CapabilityError):
            validate_generation_request_params(GenerationRequest(**{**base, "model": "minimax_h3_max"}, resolution="768p", duration=4))
        with self.assertRaisesRegex(CapabilityError, "MiniMax通道"):
            validate_generation_request_params(GenerationRequest(
                task_type="multimodal2video", model="minimax_h3", resolution="768p", duration=5,
                video_count=1, reference_video_durations=(),
            ))


class FakeMinimax:
    def __init__(self):
        self.created = []
        self.statuses = {}
        self.final = {}
        self.create_response = None
        self.get_override = None

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "cdn.minimax.test":
            return httpx.Response(200, content=MP4_BYTES)
        if request.method == "POST" and request.url.path == "/v2/video_generation":
            self.created.append({"body": json.loads(request.content), "headers": dict(request.headers)})
            if self.create_response is not None:
                return self.create_response
            task_id = f"42401098573862{len(self.created)}"
            self.statuses[task_id] = ["queued", "running", "succeeded"]
            return httpx.Response(200, json={"task_id": task_id})
        if request.method == "GET" and request.url.path.startswith("/v2/query/video_generation/"):
            if self.get_override is not None:
                return self.get_override
            task_id = request.url.path.rsplit("/", 1)[-1]
            queue = self.statuses.get(task_id)
            if queue is None:
                return httpx.Response(400, json={"type": "error", "error": {
                    "type": "bad_request_error", "message": "invalid task_id (2013)", "http_code": "400",
                }})
            status = queue.pop(0) if len(queue) > 1 else queue[0]
            task = {"id": task_id, "model": "MiniMax-H3", "status": status}
            if status == "succeeded":
                task["content"] = {"url": f"https://cdn.minimax.test/{task_id}.mp4"}
                task["usage"] = {"total_seconds": 5, "input_seconds": 0, "output_seconds": 5,
                                 "input_image_count": 0, "total_tokens": 273890}
            task.update(self.final.get(task_id, {}))
            return httpx.Response(200, json={"task": task})
        return httpx.Response(404, json={})


class MinimaxProviderTest(IsolatedDataMixin, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.start_isolated_data()
        self.fake = FakeMinimax()
        real_client = httpx.AsyncClient

        def client_factory(*args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(self.fake.handler)
            return real_client(*args, **kwargs)

        self.extra_patches = [
            patch.object(minimax_provider.httpx, "AsyncClient", client_factory),
            patch.object(app_config, "MINIMAX_API_KEY", "minimax-test-key-0123456789"),
            patch.object(app_config, "PUBLIC_BASE_URL", "https://studio.example"),
            patch.object(minimax_provider, "POLL_INTERVAL_SECONDS", 0.01),
            patch.object(minimax_provider, "POLL_MAX_INTERVAL_SECONDS", 0.02),
        ]
        for active in self.extra_patches:
            active.start()
        minimax_provider._lane_state.update({"pausedUntil": 0.0, "lastError": None, "lastErrorAt": None})
        self.updates, self.submitted = [], []

    async def asyncTearDown(self):
        for active in reversed(self.extra_patches):
            active.stop()
        minimax_provider._lane_state.update({"pausedUntil": 0.0, "lastError": None, "lastErrorAt": None})
        self.stop_isolated_data()

    def make_run(self, task_type="text2video", model="minimax_h3", **values):
        data = dict(
            id="agent-mm-1", userId="user-1", userEmail="u@example.com", taskType=task_type, idea="雨夜霓虹街道",
            duration=5, style="", ratio="9:16", jimengModel=model, resolution="768p", createdAt=1.0, updatedAt=1.0,
        )
        data.update(values)
        run = AgentRun(**data)
        scene = AgentRunScene(id=f"{run.id}-scene-1", number="01", time="00:00", title="t", prompt=run.idea, duration=run.duration)
        run.scenes = [scene]
        return run, scene, Shot(id=scene.id, prompt=scene.prompt, duration=run.duration)

    async def on_submit(self, task_id):
        self.submitted.append(task_id)

    async def on_update(self, update):
        self.updates.append(update.status)

    async def generate(self, run, scene, shot, **kwargs):
        return await minimax_provider.generate_minimax_media(
            run=run, scene=scene, shot=shot, task_type=run.taskType,
            output_dir=app_config.OUTPUTS_DIR / run.id / scene.id,
            on_submit=self.on_submit, on_update=self.on_update, timeout_seconds=30, **kwargs,
        )

    def reference(self, name, content):
        path = app_config.UPLOADS_DIR / "user-1" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path

    async def test_text_to_video_round_trip(self):
        run, scene, shot = self.make_run()
        result = await self.generate(run, scene, shot)
        body = self.fake.created[0]["body"]
        self.assertEqual(body["model"], "MiniMax-H3")
        self.assertEqual(body["resolution"], "768P")
        self.assertEqual(body["ratio"], "9:16")
        self.assertEqual(body["duration"], 5)
        self.assertFalse(body["aigc_watermark"])
        self.assertEqual(body["content"], [{"type": "text", "text": "雨夜霓虹街道"}])
        self.assertEqual(self.fake.created[0]["headers"]["authorization"], "Bearer minimax-test-key-0123456789")
        self.assertEqual(self.updates, ["queued", "running", "succeeded"])
        with open(result.files[0], "rb") as handle:
            self.assertEqual(handle.read(), MP4_BYTES)
        self.assertEqual(shot.providerTokens, 273890)
        self.assertAlmostEqual(shot.providerCostYuan, 2.5)

    async def test_image_roles_ratio_rules_and_default_prompt(self):
        first = self.reference("first.png", PNG_BYTES)
        last = self.reference("last.png", PNG_BYTES)
        run, scene, shot = self.make_run("frames2video", idea="", ratio="")
        scene.prompt = ""
        await self.generate(run, scene, shot, image_paths=[first, last])
        body = self.fake.created[0]["body"]
        self.assertNotIn("ratio", body)
        self.assertEqual(body["content"][0], {"type": "text", "text": minimax_provider.DEFAULT_PROMPT})
        self.assertEqual([item.get("role") for item in body["content"][1:]], ["first_frame", "last_frame"])
        self.assertEqual(body["content"][1]["image_url"]["url"], "data:image/png;base64," + base64.b64encode(PNG_BYTES).decode())

        video = self.reference("motion.mp4", MP4_BYTES)
        run, scene, shot = self.make_run("multimodal2video", model="minimax_h3_lite", ratio="", resolution="480p", videoIds=["v"])
        await self.generate(run, scene, shot, video_paths=[video])
        body = self.fake.created[1]["body"]
        self.assertEqual(body["model"], "MiniMax-H3-Lite")
        self.assertEqual(body["resolution"], "480P")
        self.assertEqual(body["ratio"], "16:9")
        self.assertTrue(body["content"][1]["video_url"]["url"].startswith("https://studio.example/api/provider-media/"))

    async def test_resume_does_not_resubmit(self):
        run, scene, shot = self.make_run()
        shot.externalTaskId = "424010985738629"
        self.fake.statuses["424010985738629"] = ["running", "succeeded"]
        await self.generate(run, scene, shot)
        self.assertEqual(self.fake.created, [])

    async def test_sensitive_input_is_final_and_classified(self):
        run, scene, shot = self.make_run()
        self.fake.create_response = httpx.Response(422, json={"type": "error", "error": {
            "type": "unprocessable_entity_error", "message": "video description contains sensitive content (1026)",
        }})
        with self.assertRaises(ExternalProviderError) as raised:
            await self.generate(run, scene, shot)
        self.assertFalse(raised.exception.retryable)
        self.assertEqual(raised.exception.code, "1026")
        detail = minimax_provider_detail(raised.exception)
        self.assertEqual(failure_kind(detail), "minimax_moderation")

    async def test_output_moderation_from_task_failure(self):
        run, scene, shot = self.make_run()
        self.fake.final["424010985738621"] = {"status": "failed", "error": {"code": "1027", "message": "output sensitive"}}
        with self.assertRaises(ExternalProviderError) as raised:
            await self.generate(run, scene, shot)
        self.assertEqual(failure_kind(minimax_provider_detail(raised.exception)), "minimax_output_moderation")

    async def test_balance_error_pauses_lane_and_rate_limit_requeues(self):
        run, scene, shot = self.make_run()
        self.fake.create_response = httpx.Response(402, json={"type": "error", "error": {
            "type": "insufficient_balance_error", "message": "insufficient balance (1008)",
        }})
        with patch("backend.notification_service.notify_admins_provider_alert") as alert:
            with self.assertRaises(ExternalProviderError):
                await self.generate(run, scene, shot)
        alert.assert_called_once()
        self.assertFalse(minimax_provider.is_minimax_lane_available())
        minimax_provider.save_minimax_settings("minimax-new-key-0123456789")
        self.assertTrue(minimax_provider.is_minimax_lane_available())
        self.fake.create_response = httpx.Response(429, json={"type": "error", "error": {
            "type": "rate_limit_error", "message": "rate limit (1002)",
        }})
        with self.assertRaises(ExternalProviderBusy):
            await self.generate(run, scene, shot)

    async def test_query_errors_keep_the_task_even_if_lookup_temporarily_fails(self):
        run, scene, shot = self.make_run()
        shot.externalTaskId = "424010985738629"
        self.fake.get_override = httpx.Response(500, json={"type": "error", "error": {"message": "internal (1000)"}})
        with self.assertRaises(ExternalTaskPending) as pending:
            await self.generate(run, scene, shot)
        self.assertEqual(pending.exception.submit_id, "424010985738629")
        self.fake.get_override = None
        shot.externalTaskId = "999"
        with self.assertRaises(ExternalTaskPending) as missing:
            await self.generate(run, scene, shot)
        self.assertEqual(missing.exception.submit_id, "999")

    async def test_connection_check(self):
        self.fake.get_override = httpx.Response(401, json={"type": "error", "error": {"message": "login fail (1004)"}})
        self.assertFalse((await minimax_provider.check_minimax_connection())["ok"])
        self.fake.get_override = None
        self.assertTrue((await minimax_provider.check_minimax_connection())["ok"])


def minimax_provider_detail(error):
    from backend.agent_service import generation_error_detail
    return generation_error_detail(error)


if __name__ == "__main__":
    unittest.main()
