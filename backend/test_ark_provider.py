"""Volcengine Ark provider: request building, polling, download and error mapping."""
import base64
import hashlib
import json
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

import httpx
from fastapi.testclient import TestClient

from backend import app_config, ark_provider, main
from backend.generation_errors import failure_kind
from backend.provider_errors import ExternalProviderBusy, ExternalProviderError, ExternalTaskPending
from backend.schemas import AgentRun, AgentRunScene, Shot
from backend.test_studio_agent import IsolatedDataMixin

MP4_BYTES = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2" + b"\x00" * 64
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
TASKS_PATH = "/api/v3/contents/generations/tasks"


class FakeArk:
    """In-memory Ark API used through httpx.MockTransport."""

    def __init__(self):
        self.created = []
        self.statuses = {}
        self.final = {}
        self.create_response = None
        self.get_override = None

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "cdn.ark.test":
            return httpx.Response(200, content=MP4_BYTES if request.url.path.endswith(".mp4") else PNG_BYTES)
        if request.method == "POST" and request.url.path == TASKS_PATH:
            body = json.loads(request.content)
            self.created.append({"body": body, "headers": dict(request.headers)})
            if self.create_response is not None:
                return self.create_response
            task_id = f"cgt-test-{len(self.created)}"
            self.statuses[task_id] = ["queued", "running", "succeeded"]
            return httpx.Response(200, json={"id": task_id})
        if request.method == "GET" and request.url.path.startswith(TASKS_PATH + "/"):
            if self.get_override is not None:
                return self.get_override
            task_id = request.url.path.rsplit("/", 1)[-1]
            queue = self.statuses.get(task_id)
            if queue is None:
                return httpx.Response(404, json={"error": {"code": "NotFound", "message": "task not found"}})
            status = queue.pop(0) if len(queue) > 1 else queue[0]
            payload = {"id": task_id, "status": status}
            if status == "succeeded":
                payload["content"] = {
                    "video_url": f"https://cdn.ark.test/{task_id}.mp4",
                    "last_frame_url": f"https://cdn.ark.test/{task_id}.png",
                }
                payload["usage"] = {"completion_tokens": 108000, "total_tokens": 108000}
            payload.update(self.final.get(task_id, {}))
            return httpx.Response(200, json=payload)
        return httpx.Response(404, json={"error": {"code": "NotFound", "message": request.url.path}})


class ArkProviderTest(IsolatedDataMixin, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.start_isolated_data()
        self.fake = FakeArk()
        real_client = httpx.AsyncClient

        def client_factory(*args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(self.fake.handler)
            return real_client(*args, **kwargs)

        self.extra_patches = [
            patch.object(ark_provider.httpx, "AsyncClient", client_factory),
            patch.object(app_config, "ARK_API_KEY", "ark-test-key-0123456789"),
            patch.object(app_config, "PUBLIC_BASE_URL", "https://studio.example"),
            patch.object(ark_provider, "POLL_INTERVAL_SECONDS", 0.01),
            patch.object(ark_provider, "POLL_MAX_INTERVAL_SECONDS", 0.02),
        ]
        for active in self.extra_patches:
            active.start()
        ark_provider._lane_state.update({"pausedUntil": 0.0, "lastError": None, "lastErrorAt": None})
        self.updates = []
        self.submitted = []

    async def asyncTearDown(self):
        for active in reversed(self.extra_patches):
            active.stop()
        ark_provider._lane_state.update({"pausedUntil": 0.0, "lastError": None, "lastErrorAt": None})
        self.stop_isolated_data()

    def make_run(self, task_type="text2video", **values):
        run_values = dict(
            id="agent-ark-1", userId="user-1", userEmail="u@example.com", taskType=task_type,
            idea="海边日落", duration=5, style="", ratio="16:9", jimengModel="ark_seedance2.0",
            resolution="720p", createdAt=1.0, updatedAt=1.0,
        )
        run_values.update(values)
        run = AgentRun(**run_values)
        scene = AgentRunScene(id=f"{run.id}-scene-1", number="01", time="00:00", title="t", prompt=run.idea, duration=run.duration)
        run.scenes = [scene]
        return run, scene, Shot(id=scene.id, prompt=scene.prompt, duration=run.duration)

    async def on_submit(self, task_id):
        self.submitted.append(task_id)

    async def on_update(self, update):
        self.updates.append(update.status)

    async def generate(self, run, scene, shot, **kwargs):
        return await ark_provider.generate_ark_media(
            run=run, scene=scene, shot=shot, task_type=run.taskType,
            output_dir=app_config.OUTPUTS_DIR / run.id / scene.id,
            on_submit=self.on_submit, on_update=self.on_update, timeout_seconds=30, **kwargs,
        )

    def reference(self, name, content):
        path = app_config.UPLOADS_DIR / "user-1" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path

    async def test_text2video_creates_polls_downloads_and_records_usage(self):
        run, scene, shot = self.make_run()
        result = await self.generate(run, scene, shot)
        body = self.fake.created[0]["body"]
        self.assertEqual(body["model"], "doubao-seedance-2-0-260128")
        self.assertEqual(body["resolution"], "720p")
        self.assertEqual(body["ratio"], "16:9")
        self.assertEqual(body["duration"], 5)
        self.assertFalse(body["watermark"])
        self.assertTrue(body["return_last_frame"])
        self.assertEqual(body["content"], [{"type": "text", "text": "海边日落"}])
        self.assertEqual(body["safety_identifier"], hashlib.sha256(b"dreamina-studio-user:user-1").hexdigest())
        self.assertEqual(self.fake.created[0]["headers"]["authorization"], "Bearer ark-test-key-0123456789")
        self.assertEqual(self.submitted, ["cgt-test-1"])
        self.assertEqual(self.updates, ["queued", "running", "succeeded"])
        self.assertEqual(result.submit_id, "cgt-test-1")
        video = result.files[0]
        with open(video, "rb") as handle:
            self.assertEqual(handle.read(), MP4_BYTES)
        self.assertTrue((app_config.OUTPUTS_DIR / run.id / scene.id / "last_frame.png").is_file())
        self.assertEqual(shot.providerTokens, 108000)
        self.assertAlmostEqual(shot.providerCostYuan, 4.968, places=3)

    async def test_resume_queries_existing_task_without_resubmitting(self):
        run, scene, shot = self.make_run()
        shot.externalTaskId = "cgt-existing"
        self.fake.statuses["cgt-existing"] = ["running", "succeeded"]
        result = await self.generate(run, scene, shot)
        self.assertEqual(self.fake.created, [])
        self.assertEqual(self.submitted, [])
        self.assertEqual(result.submit_id, "cgt-existing")

    async def test_image_roles_inline_images_and_adaptive_ratio(self):
        first = self.reference("first.png", PNG_BYTES)
        last = self.reference("last.jpg", b"\xff\xd8\xff" + b"\x00" * 16)
        run, scene, shot = self.make_run("frames2video", ratio="")
        await self.generate(run, scene, shot, image_paths=[first, last])
        body = self.fake.created[0]["body"]
        self.assertEqual(body["ratio"], "adaptive")
        roles = [item.get("role") for item in body["content"] if item["type"] == "image_url"]
        self.assertEqual(roles, ["first_frame", "last_frame"])
        first_url = body["content"][1]["image_url"]["url"]
        self.assertEqual(first_url, "data:image/png;base64," + base64.b64encode(PNG_BYTES).decode())
        self.assertTrue(body["content"][2]["image_url"]["url"].startswith("data:image/jpeg;base64,"))

    async def test_multimodal_reference_video_uses_signed_public_url(self):
        image = self.reference("hero.png", PNG_BYTES)
        video = self.reference("motion.mp4", MP4_BYTES)
        run, scene, shot = self.make_run(
            "multimodal2video", imageIds=["ref-a"], videoIds=["ref-v"],
            idea="主角@image_file_1在雨中奔跑",
        )
        scene.prompt = run.idea
        await self.generate(run, scene, shot, image_paths=[image], video_paths=[video], image_labels=["主角"])
        content = self.fake.created[0]["body"]["content"]
        self.assertEqual(content[0]["text"], "参考素材对应关系：主角=图片1。主角（图片1）在雨中奔跑")
        self.assertEqual(content[1]["role"], "reference_image")
        self.assertEqual(content[2]["role"], "reference_video")
        video_url = content[2]["video_url"]["url"]
        self.assertTrue(video_url.startswith("https://studio.example/api/provider-media/user-1/motion.mp4?"))
        parsed = urlsplit(video_url)
        with TestClient(main.app) as client:
            fetched = client.get(parsed.path.removeprefix("/api") + "?" + parsed.query)
            self.assertEqual(fetched.status_code, 200)
            self.assertEqual(fetched.content, MP4_BYTES)
            tampered = client.get(parsed.path.removeprefix("/api") + "?" + parsed.query.replace("signature=", "signature=0"))
            self.assertEqual(tampered.status_code, 403)

    async def test_reference_video_requires_public_base_url(self):
        video = self.reference("motion.mp4", MP4_BYTES)
        run, scene, shot = self.make_run("multimodal2video", videoIds=["ref-v"])
        with patch.object(app_config, "PUBLIC_BASE_URL", ""):
            with self.assertRaises(ExternalProviderError) as raised:
                await self.generate(run, scene, shot, video_paths=[video])
        self.assertEqual(raised.exception.code, "PublicBaseUrlMissing")
        self.assertEqual(self.fake.created, [])

    async def test_real_person_failure_is_final_and_classified(self):
        run, scene, shot = self.make_run()
        self.fake.final["cgt-test-1"] = {
            "status": "failed",
            "error": {
                "code": "InputImageSensitiveContentDetected.PrivacyInformation",
                "message": "The request failed because the input image may contain real person.",
            },
        }
        with self.assertRaises(ExternalProviderError) as raised:
            await self.generate(run, scene, shot)
        error = raised.exception
        self.assertFalse(error.retryable)
        detail = main.agent_service.generation_error_detail(error)
        self.assertEqual(failure_kind(detail), "ark_real_person")
        self.assertFalse(main.agent_service.is_retryable_generation_error(error))

    async def test_rate_limit_on_create_requeues_without_attempt(self):
        run, scene, shot = self.make_run()
        self.fake.create_response = httpx.Response(
            429, json={"error": {"code": "RateLimitExceeded.EndpointRPMExceeded", "message": "rpm"}},
        )
        with self.assertRaises(ExternalProviderBusy) as raised:
            await self.generate(run, scene, shot)
        self.assertTrue(raised.exception.retry_without_attempt_limit)
        self.assertTrue(main.agent_service.is_retryable_generation_error(raised.exception))

    async def test_account_error_pauses_lane_and_alerts(self):
        run, scene, shot = self.make_run()
        self.fake.create_response = httpx.Response(
            403, json={"error": {"code": "AccountOverdueError", "message": "overdue balance"}},
        )
        with patch("backend.notification_service.notify_admins_provider_alert") as alert:
            with self.assertRaises(ExternalProviderError) as raised:
                await self.generate(run, scene, shot)
        self.assertFalse(raised.exception.retryable)
        self.assertFalse(ark_provider.is_ark_lane_available())
        alert.assert_called_once()
        ark_provider.save_ark_settings("ark-new-key-0123456789abcdef")
        self.assertTrue(ark_provider.is_ark_lane_available())

    async def test_transient_task_failure_retries_with_new_submission(self):
        run, scene, shot = self.make_run()
        self.fake.final["cgt-test-1"] = {
            "status": "failed", "error": {"code": "InternalServiceError", "message": "internal"},
        }
        with self.assertRaises(ExternalProviderError) as raised:
            await self.generate(run, scene, shot)
        self.assertTrue(raised.exception.retryable)
        self.assertTrue(raised.exception.clear_external_task)

    async def test_expired_task_is_refunded_not_retried(self):
        run, scene, shot = self.make_run()
        self.fake.final["cgt-test-1"] = {"status": "expired"}
        with self.assertRaises(ExternalProviderError) as raised:
            await self.generate(run, scene, shot)
        self.assertFalse(main.agent_service.is_retryable_generation_error(raised.exception))
        self.assertEqual(failure_kind(main.agent_service.generation_error_detail(raised.exception)), "ark_expired")

    async def test_status_query_errors_and_timeouts_keep_the_same_task(self):
        run, scene, shot = self.make_run()
        shot.externalTaskId = "cgt-existing"
        self.fake.get_override = httpx.Response(503, json={"error": {"code": "ServiceUnavailable", "message": "busy"}})
        with self.assertRaises(ExternalTaskPending) as raised:
            await self.generate(run, scene, shot)
        self.assertEqual(raised.exception.submit_id, "cgt-existing")
        self.fake.get_override = None
        self.fake.statuses["cgt-existing"] = ["running"]
        with self.assertRaises(ExternalTaskPending):
            await ark_provider.wait_for_ark_task(
                "cgt-existing", model="ark_seedance2.0", resolution="720p", has_input_video=False,
                output_dir=app_config.OUTPUTS_DIR / "x", shot=shot, timeout_seconds=0.05,
            )

    async def test_connection_check_distinguishes_rejected_keys(self):
        self.fake.get_override = httpx.Response(401, json={"error": {"code": "AuthenticationError", "message": "bad"}})
        self.assertFalse((await ark_provider.check_ark_connection())["ok"])
        self.fake.get_override = None
        self.assertTrue((await ark_provider.check_ark_connection())["ok"])


if __name__ == "__main__":
    unittest.main()
