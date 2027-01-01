"""Offline tests for the Zexi V1 request, receipt and authenticated MP4 flow."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx

from backend.test_video_container import MP4_BYTES as MP4
from backend import provider_media, zexi_provider as zexi
from backend.jimeng_cli import JimengCliSubmissionUncertain
from backend.provider_errors import ExternalProviderError, ExternalTaskPending
from backend.schemas import Shot


KEY = "mock-zexi-only"
PRIVATE = "/v1/videos/task_1/content?part=1&token=secret%2Fvalue%3D"
MODELS = (
    "seedance-select-2.0", "seedance-select-2.5", "seedance-select-fast", "seedance-select-flash",
    "seedance-select-mini", "doubao-seedance-2-0-fast-260128", "doubao-seedance-2-0-mini-260615",
    "doubao-seedance-2-5-flash-261115", "doubao-seedance-2.0", "doubao-seedance-2.5", "magi-2",
    "minimax-h3", "minimax-h3-high-768p", "minimax-h3-high-economy-1440p", "sd2.5-速抛",
    "doubao-seedance-2.0-mini", "minimax-h3-fast-480p", "minimax-h3-fast-608p",
    "minimax-h3-quick-768p", "minimax-h3-quick-economy-1088p",
    "wan3.0-video", "wan3.0-video-prime", "happywan", "happywan-prime",
)


class ZexiProviderTest(unittest.IsolatedAsyncioTestCase):
    def enter(self, context):
        """``enterContext`` needs Python 3.11; production and CI run 3.10."""
        value = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        return value

    def setUp(self):
        self.root = Path(self.enter(tempfile.TemporaryDirectory()))
        self.job = SimpleNamespace(jimengModel="zexi_seedance-select-2.5", resolution="720p", ratio="9:16", videoIds=[])
        self.scene = SimpleNamespace(prompt="跟随 @image_file_1 的主体", duration=5)
        self.shot = Shot(id="s", prompt=self.scene.prompt, duration=5)
        self.submit = AsyncMock()
        self.update = AsyncMock()
        self.calls = []
        self.replies = []
        client = httpx.AsyncClient

        def handler(request):
            self.calls.append(request)
            self.assertEqual(request.url.host, "zexitongxue.com")
            self.assertEqual(request.url.scheme, "https")
            self.assertEqual(request.headers.get("Authorization"), f"Bearer {KEY}")
            self.assertNotIn(KEY, str(request.url))
            self.assertNotIn(KEY.encode(), request.content)
            reply = self.replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return httpx.Response(200, json=reply) if isinstance(reply, dict) else reply

        def factory(**kwargs):
            return client(transport=httpx.MockTransport(handler), **kwargs)

        self.enter(patch.object(httpx, "AsyncClient", factory))
        self.enter(patch.object(zexi, "POLL_INTERVAL_SECONDS", 0))
        self.key = self.enter(patch.object(zexi.zexi_settings, "zexi_api_key", return_value=KEY))
        self.pause = self.enter(patch.object(zexi.zexi_settings, "pause_zexi_lane"))
        self.enter(patch.object(provider_media.app_config, "UPLOADS_DIR", self.root))
        self.enter(patch.object(provider_media.app_config, "PUBLIC_BASE_URL", "https://media.example"))
        self.enter(patch.object(provider_media, "provider_media_signing_key", return_value="test-key"))
        self.images = [self.root / "one.png", self.root / "two.jpg"]
        self.video = self.root / "clip.mp4"
        self.audio = self.root / "sound.wav"

    async def generate(self, task_type="text2video", **kwargs):
        return await zexi.generate_zexi_media(
            run=self.job, scene=self.scene, shot=self.shot, task_type=task_type, output_dir=self.root / "out",
            on_submit=self.submit, on_update=self.update, **kwargs,
        )

    def build(self, raw, task_type="multimodal2video", **kwargs):
        return zexi.build_zexi_request_body(
            model="zexi_" + raw, task_type=task_type, prompt=self.scene.prompt, resolution="720p", ratio="9:16",
            duration=5, **kwargs,
        )

    async def test_all_ids_and_group_credentials(self):
        for raw in MODELS:
            with self.subTest(raw=raw):
                self.job.jimengModel = "zexi_" + raw
                self.job.resolution = {
                    "magi-2": "1080p", "minimax-h3-high-economy-1440p": "2k",
                    "minimax-h3-fast-480p": "480p", "minimax-h3-fast-608p": "608p",
                    "minimax-h3-quick-economy-1088p": "1080p",
                }.get(raw, "720p")
                self.shot.externalTaskId = None
                self.key.reset_mock()
                self.replies.extend([{"id": "task_1"}, {"status": "completed"}, httpx.Response(200, content=MP4)])
                result = await self.generate()
                post, query, media = self.calls[-3:]
                self.assertEqual((post.method, str(post.url)), ("POST", "https://zexitongxue.com/v1/videos"))
                body = json.loads(post.content)
                self.assertEqual(body["model"], raw)
                self.assertEqual(body["duration"], 5)
                self.assertEqual(body["ratio"], "9:16")
                self.assertFalse({"draft", "draft_task_id", "omni_reference_task_type", "content"} & body.keys())
                if raw.startswith("minimax") or raw == "magi-2":
                    self.assertNotIn("generate_audio", body)
                self.assertTrue(all(call.args == (self.job.jimengModel,) for call in self.key.call_args_list))
                self.assertEqual(query.url.path, "/v1/videos/task_1")
                self.assertEqual(media.url.path, query.url.path + "/content")
                self.assertEqual(result.submit_id, "task_1")
                self.assertEqual(Path(result.video_url).read_bytes(), MP4)
                self.assertIsNone(self.shot.providerTokens)
                self.assertIsNone(self.shot.providerUsage)
                self.assertEqual(self.shot.providerCostYuan is not None, raw.startswith("minimax-h3"))

    def test_signed_urls_and_reference_roles(self):
        for raw in ("happywan-prime", "seedance-select-2.0", "doubao-seedance-2.5", "sd2.5-速抛", "magi-2"):
            with self.subTest(raw=raw):
                body = self.build(raw, image_paths=self.images, video_paths=[self.video], audio_paths=[self.audio],
                                  image_labels=["主体", "背景"])
                self.assertNotIn("@image_file_", body["prompt"])
                self.assertIn("主体=图片1", body["prompt"])
                self.assertEqual([r["role"] for r in body["content"]],
                                 ["reference_image", "reference_image", "reference_video", "reference_audio"])
                for ref, path in zip(body["content"], [*self.images, self.video, self.audio]):
                    url = ref[ref["type"]]["url"]
                    self.assertTrue(url.startswith(f"https://media.example/api/provider-media/{path.name}?expires="))
                    self.assertIn("&signature=", url)
        for raw in ("wan3.0-video", "wan3.0-video-prime"):
            body = self.build(raw, image_paths=self.images[:1], video_paths=[self.video])
            self.assertNotIn("content", body)
            media = body["metadata"]["input"]["media"]
            self.assertEqual([item["type"] for item in media], ["reference_image", "reference_video"])
            self.assertIn("clip.mp4?expires=", media[1]["url"])

    def test_frames_and_official_mini_fast_compatibility(self):
        for raw in zexi.OFFICIAL_MINI_FAST:
            body = self.build(raw, image_paths=self.images, audio_paths=[self.audio])
            self.assertEqual(len(body["images"]), 2)
            self.assertIn("sound.wav", body["reference_audios"][0])
            self.assertIs(body["generate_audio"], True)
            self.assertNotIn("content", body)
            frames = self.build(raw, "frames2video", image_paths=self.images)
            self.assertIn("one.png", frames["first_frame"])
            self.assertIn("two.jpg", frames["last_frame"])
            self.assertNotIn("images", frames)
            with self.assertRaises(ExternalProviderError):
                self.build(raw, video_paths=[self.video])
        for raw, ratio in (("seedance-select-2.5", "9:16"), ("doubao-seedance-2.5", "adaptive")):
            frames = self.build(raw, "frames2video", image_paths=self.images)
            self.assertEqual(frames["ratio"], ratio)
            self.assertEqual([item["role"] for item in frames["content"]], ["first_frame", "last_frame"])
        with self.assertRaises(ExternalProviderError):
            self.build("happywan", "image2video", image_paths=self.images)

    async def test_polling_receipt_private_url_and_real_tokens(self):
        self.job.jimengModel = "zexi_doubao-seedance-2.0"
        self.replies = [httpx.Response(202, json={"task_id": "task_1"}), {"status": "queued"}, {"status": "queued"},
                        {"data": {"status": "in_progress"}}, {"status": "completed", "video_url": PRIVATE,
                         "usage": {"completion_tokens": 12345, "total_tokens": 13000, "debug": KEY}},
                        httpx.Response(200, content=MP4)]
        with self.assertLogs("httpx", level="INFO") as logs:
            result = await self.generate("multimodal2video", image_paths=self.images)
        self.assertNotIn("secret", str(logs.output))
        self.submit.assert_awaited_once_with("task_1")
        self.assertEqual(self.shot.externalTaskId, "task_1")
        self.assertEqual([c.args[0].status for c in self.update.await_args_list], ["queued", "in_progress", "completed"])
        self.assertEqual(self.calls[-1].url.raw_path.decode(), PRIVATE)
        self.assertEqual(self.shot.providerTokens, 12345)
        self.assertAlmostEqual(self.shot.providerCostYuan, 12345 * 32.87018 / 1_000_000, places=6)
        self.assertNotIn("secret", str(result))
        self.assertNotIn(KEY, str(self.shot))

    async def test_recover_id_from_failed_post_and_transient_queries(self):
        self.replies = [httpx.Response(502, headers={"X-Relay-Request-Id": "task_existing"})]
        for failure in (httpx.ReadTimeout(KEY), httpx.Response(502), httpx.Response(429), httpx.Response(200, text=KEY),
                        {"status": "unknown"}, {"status": "queued"}):
            self.replies.append(failure)
            with self.assertRaises(ExternalTaskPending) as caught:
                await self.generate(timeout_seconds=0)
            self.assertEqual(caught.exception.submit_id, "task_existing")
            self.assertNotIn(KEY, str(caught.exception))
        self.replies.extend([{"status": "completed", "usage": {"completion_tokens": 0}}, httpx.Response(200, content=MP4)])
        await self.generate()
        self.assertEqual(self.shot.providerTokens, 0)
        self.assertEqual([c.method for c in self.calls].count("POST"), 1)
        self.submit.assert_awaited_once_with("task_existing")
        self.pause.assert_not_called()

    async def test_group_credential_rotation_does_not_send_old_receipt_to_new_account(self):
        self.replies = [{"task_id": "task_existing"}, {"status": "queued"}]
        with self.assertRaises(ExternalTaskPending):
            await self.generate(timeout_seconds=0)
        self.key.return_value = "other-synthetic-group-key"
        with self.assertRaises(ExternalTaskPending):
            await self.generate(timeout_seconds=0)
        self.assertEqual([c.method for c in self.calls], ["POST", "GET"])
        self.key.return_value = KEY
        self.replies.extend([{"status": "completed"}, httpx.Response(200, content=MP4)])
        await self.generate()
        self.assertEqual([c.method for c in self.calls], ["POST", "GET", "GET", "GET"])

    async def test_duplicate_keys_cannot_replace_zexi_submission_or_poll_ids(self):
        self.replies = [httpx.Response(200, content=b'{"id":"task_1","id":"task_2"}')]
        with self.assertRaises(JimengCliSubmissionUncertain):
            await zexi._create_task(self.job.jimengModel, {}, {"Authorization": f"Bearer {KEY}"})
        self.submit.assert_not_awaited()
        self.replies = [
            {"id": "task_1"},
            httpx.Response(200, content=b'{"data":{"id":"task_2"},"data":{"id":"task_1","status":"failed"}}'),
        ]
        with self.assertRaises(ExternalTaskPending) as caught:
            await self.generate()
        self.assertEqual(caught.exception.submit_id, "task_1")
        self.submit.assert_awaited_once_with("task_1")

    async def test_ambiguous_submission_requires_manual_reconciliation(self):
        for reply in (httpx.ReadTimeout(KEY), httpx.Response(503), httpx.Response(200, text=KEY),
                      httpx.Response(307, headers={"Location": "https://elsewhere.example/"}), {"id": "../invalid"}):
            self.replies = [reply]
            self.calls.clear()
            with self.assertRaises(JimengCliSubmissionUncertain) as caught:
                await self.generate()
            self.assertNotIn(KEY, str(caught.exception))
            self.assertEqual([c.method for c in self.calls], ["POST"])
            self.submit.assert_not_called()

    async def test_permanent_failures_and_group_pause_are_sanitized(self):
        for status, reason, code in ((400, "invalid_task_request", "InvalidParameter"), (402, "", "AccountError"),
                                     (401, "", "AccountError"), (400, "insufficient_quota", "AccountError"),
                                     (429, "", "RateLimited"), (403, "content_policy_violation", "ContentRejected")):
            self.pause.reset_mock()
            self.replies = [httpx.Response(status, json={"error": {"code": reason, "message": KEY + PRIVATE}})]
            with self.assertRaises(ExternalProviderError) as caught:
                await self.generate()
            error = caught.exception
            self.assertEqual(error.code, code)
            self.assertFalse(error.retryable)
            self.assertEqual(self.pause.called, code == "AccountError")
            if self.pause.called:
                self.assertEqual(self.pause.call_args.args[0], self.job.jimengModel)
            for private in (KEY, "secret"):
                self.assertNotIn(private, repr((vars(error), self.pause.call_args)))

    async def test_terminal_errors_keep_task_id(self):
        self.shot.externalTaskId = "task_1"
        for reply, code in (({"status": "cancelled"}, "TaskCancelled"), ({"status": "expired"}, "TaskExpired"),
                            ({"status": "failed", "error": KEY}, "GenerationFailed")):
            self.replies = [reply]
            with self.assertRaises(ExternalProviderError) as caught:
                await self.generate()
            self.assertEqual(caught.exception.code, code)
            self.assertEqual(caught.exception.submit_id, "task_1")
            self.assertFalse(caught.exception.retryable)
        self.assertTrue(all(call.method == "GET" for call in self.calls))

    async def test_http_poll_error_or_mixed_ids_never_finalize_a_paid_task(self):
        self.shot.externalTaskId = "task_1"
        for reply in (
            httpx.Response(404), httpx.Response(403, json={"error": {"code": "AccessDenied"}}),
            {"task_id": "task_1", "id": "task_2", "status": "failed"},
            {"task_id": "task_1", "data": {"task_id": "task_2", "status": "failed"}},
            {"status": "completed", "video_url": "/v1/videos/task_2/content"},
        ):
            self.replies = [reply, httpx.Response(200, content=MP4)]
            with self.subTest(reply=reply):
                with self.assertRaises(ExternalTaskPending) as pending:
                    await self.generate()
                self.assertEqual(pending.exception.submit_id, "task_1")
        self.assertEqual([r.url.path for r in self.calls], ["/v1/videos/task_1"] * 5)

    async def test_conflicting_submit_receipts_require_review(self):
        self.replies = [{"task_id": "task_1", "id": "task_2"}, {"status": "failed"}]
        with self.assertRaises(JimengCliSubmissionUncertain):
            await self.generate()
        self.submit.assert_not_called()

    async def test_no_foreign_authorization_or_redirect_and_clean_recovery(self):
        self.shot.externalTaskId = "task_1"
        for url in ("//example.org/a", "https://zexitongxue.com.example.org/a", "https://zexitongxue.com:444/a",
                    "https://user@zexitongxue.com/a", "http://zexitongxue.com/a"):
            self.replies = [{"status": "completed", "video_url": url}]
            with self.assertRaises(ExternalProviderError) as caught:
                await self.generate()
            self.assertEqual(caught.exception.code, "InvalidMediaUrl")
        for reply in (httpx.Response(302, headers={"Location": "https://other.example/"}), httpx.Response(404),
                      httpx.ConnectError(KEY), httpx.Response(200, content=b"html")):
            self.replies = [{"status": "completed", "video_url": zexi.ORIGIN + PRIVATE}, reply]
            with self.assertRaises(ExternalTaskPending) as caught:
                await self.generate()
            self.assertEqual(caught.exception.submit_id, "task_1")
            self.assertEqual(list((self.root / "out").iterdir()), [])
        self.submit.assert_not_called()

    async def test_actual_seconds_and_served_model_win(self):
        self.shot.externalTaskId = "task_1"
        self.job.jimengModel = "zexi_wan3.0-video-prime"
        receipt = {"served_model": "wan3.0-video", "input_video_duration": 3, "output_video_duration": 5, "duration": 8}
        self.replies = [{"status": "completed", "usage": receipt}, httpx.Response(200, content=MP4)]
        await self.generate()
        self.assertEqual(self.shot.providerCostYuan, 1.92)
        self.assertIsNone(self.shot.providerTokens)
        self.assertEqual(self.shot.providerUsage, receipt)
        self.shot = Shot(id="s2", prompt=self.scene.prompt, duration=5, externalTaskId="task_2")
        self.job.jimengModel = "zexi_happywan"
        self.replies = [{"status": "completed", "usage": {"billing_seconds": 9}}, httpx.Response(200, content=MP4)]
        await self.generate()
        self.assertEqual(self.shot.providerCostYuan, 2.7)
        self.assertEqual(self.shot.providerUsage, {"billing_seconds": 9})

    async def test_insufficient_receipt_never_becomes_estimated_cost(self):
        self.job.videoIds = ["video"]
        for raw, usage in (("happywan", {"output_video_duration": 3}),
                           ("seedance-select-mini", {"total_tokens": 1200}),
                           ("doubao-seedance-2.5", {"completion_tokens": True, "duration": 8})):
            self.shot = Shot(id="s", prompt=self.scene.prompt, duration=5, externalTaskId="task_1")
            self.job.jimengModel = "zexi_" + raw
            self.replies = [{"status": "succeeded", "content": {"video_url": PRIVATE}, "usage": usage},
                            httpx.Response(200, content=MP4)]
            await self.generate()
            self.assertIsNone(self.shot.providerCostYuan)
            self.assertEqual(self.calls[-1].url.raw_path.decode(), PRIVATE)
        self.assertEqual(self.shot.providerUsage, {"duration": 8})
        self.assertIsNone(self.shot.providerTokens)

    async def test_download_retry_preserves_actual_usage_and_rejects_mismatched_task(self):
        self.job.jimengModel = "zexi_doubao-seedance-2.0"
        self.replies = [
            {"id": "task_1"}, {"id": "task_other", "status": "completed", "usage": {"completion_tokens": 5}},
            {"id": "task_1", "status": "completed", "usage": {"completion_tokens": 12000}}, httpx.Response(502),
            {"status": "completed"}, httpx.Response(200, content=MP4),
        ]
        with self.assertRaises(ExternalTaskPending):
            await self.generate()
        self.assertIsNone(self.shot.providerUsage)
        with self.assertRaises(ExternalTaskPending):
            await self.generate()
        cost = self.shot.providerCostYuan
        self.assertIsNotNone(cost)
        await self.generate()
        self.assertEqual(self.shot.providerCostYuan, cost)
        self.assertEqual(self.shot.providerUsage, {"completion_tokens": 12000})
        self.submit.assert_awaited_once_with("task_1")
