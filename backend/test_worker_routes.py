"""Home-PC ComfyUI lane: worker API, job lifecycle, admin-only gating and lane isolation."""
import asyncio
import time
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend import agent_service, app_config, comfy_provider, main, video_service
from backend.generation_scheduler import GenerationAccount, GenerationScheduler, GenerationTask
from backend.provider_errors import ExternalProviderError
from backend.schemas import AgentRun, AgentRunScene, Shot
from backend.test_studio_actions import AcceptingScheduler
from backend.test_studio_agent import IsolatedDataMixin

TOKEN = "worker-token-for-tests-0123456789"
FTYP = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2"
# Synthetic container for the worker transport. It is not a decodable movie.
MP4_BYTES = FTYP + b"\x00\x00\x00\x10moov\x00\x00\x00\x08mvhd\x00\x00\x00\x0cmdatdata"
PNG_BYTES = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x03@\x00\x00\x01\xe0\x08\x02\x00\x00\x00"


def reset_worker_state():
    comfy_provider._worker_state.update(
        {"workerId": None, "lastSeenAt": 0.0, "accepting": False, "version": None, "comfy": {}}
    )
    comfy_provider._job_events.clear()
    comfy_provider._job_waiters.clear()


class WorkerRoutesTest(IsolatedDataMixin, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.start_isolated_data()
        reset_worker_state()
        self.add_user("admin-1", "a@example.com", role="admin", balance=500)
        self.run_number = 0
        self.token_patch = patch.object(app_config, "COMFY_WORKER_TOKEN", TOKEN)
        self.token_patch.start()
        self.client = TestClient(main.app)
        self.headers = {"Authorization": f"Bearer {TOKEN}"}

    async def asyncTearDown(self):
        self.client.close()
        self.token_patch.stop()
        reset_worker_state()
        self.stop_isolated_data()

    def make_run(self, task_type="text2video", ratio="9:16"):
        self.run_number += 1
        run = AgentRun(
            id=f"agent-local-{self.run_number}", userId="admin-1", userEmail="a@example.com", taskType=task_type,
            idea="夜色中的霓虹街道", duration=5, style="", ratio=ratio, jimengModel="local_wan2.2",
            resolution="480p", createdAt=1.0, updatedAt=1.0, status="generating",
        )
        scene = AgentRunScene(id=f"{run.id}-scene-1", number="01", time="00:00", title="t", prompt=run.idea, duration=5)
        run.scenes = [scene]
        shot = Shot(id=scene.id, prompt=scene.prompt, duration=5, status="generating")
        store = main.get_state_store()
        store.upsert_agent_run(agent_service.agent_run_storage_payload(run))
        store.upsert_shot(agent_service.shot_storage_payload(shot), default_run_id=run.id)
        return run, scene, shot

    def reference(self):
        path = app_config.UPLOADS_DIR / "admin-1" / "frame.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(PNG_BYTES)
        return path

    def test_worker_endpoints_require_the_shared_token(self):
        self.assertEqual(self.client.post("/worker/heartbeat", json={}).status_code, 401)
        self.assertEqual(
            self.client.post("/worker/heartbeat", json={}, headers={"Authorization": "Bearer wrong"}).status_code, 401
        )
        with patch.object(app_config, "COMFY_WORKER_TOKEN", ""):
            self.assertEqual(self.client.post("/worker/heartbeat", json={}, headers=self.headers).status_code, 503)
        self.assertFalse(comfy_provider.worker_online())
        response = self.client.post("/worker/heartbeat", json={"workerId": "pc", "accepting": True}, headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(comfy_provider.worker_online())
        self.client.post("/worker/heartbeat", json={"workerId": "pc", "accepting": False}, headers=self.headers)
        self.assertFalse(comfy_provider.worker_online())

    def test_job_specs_follow_ratio_and_image_orientation(self):
        run, scene, _ = self.make_run(ratio="16:9")
        job = comfy_provider.create_local_job(run=run, scene=scene, task_type="text2video", image_paths=[])
        self.assertEqual(job["template"], "wan22_t2v")
        self.assertEqual((job["params"]["width"], job["params"]["height"], job["params"]["length"]), (832, 480, 81))
        spec = comfy_provider.wan22_job_spec("image2video", "", [self.reference()])
        self.assertEqual((spec["template"], spec["width"], spec["height"]), ("wan22_i2v", 832, 480))

    async def test_full_job_lifecycle_through_the_worker_api(self):
        self.client.post("/worker/heartbeat", json={"workerId": "pc", "accepting": True}, headers=self.headers)
        run, scene, shot = self.make_run("image2video", ratio="")
        image = self.reference()
        submitted, updates = [], []

        async def on_submit(job_id):
            submitted.append(job_id)

        async def on_update(update):
            updates.append(update.status)

        generation = asyncio.create_task(comfy_provider.generate_local_media(
            run=run, scene=scene, shot=shot, task_type="image2video", image_paths=[image],
            output_dir=app_config.OUTPUTS_DIR / run.id / scene.id,
            on_submit=on_submit, on_update=on_update, timeout_seconds=30,
        ))
        for _ in range(100):
            if submitted:
                break
            await asyncio.sleep(0.01)
        job_id = submitted[0]

        claimed = await asyncio.to_thread(self.client.post, "/worker/jobs/claim", json={"workerId": "pc"}, headers=self.headers)
        self.assertEqual(claimed.status_code, 200, claimed.text)
        job = claimed.json()
        self.assertEqual(job["id"], job_id)
        self.assertEqual(job["template"], "wan22_i2v")
        self.assertNotIn("path", job["inputs"][0])
        other = self.client.get(f"{job['inputs'][0]['url']}?worker_id=intruder", headers=self.headers)
        self.assertEqual(other.status_code, 409)
        downloaded = self.client.get(f"{job['inputs'][0]['url']}?worker_id=pc", headers=self.headers)
        self.assertEqual(downloaded.content, PNG_BYTES)

        progress = self.client.post(f"/worker/jobs/{job_id}/progress", json={"workerId": "pc", "percent": 50}, headers=self.headers)
        self.assertEqual(progress.status_code, 200)
        bad = self.client.post(
            f"/worker/jobs/{job_id}/result?worker_id=pc", headers=self.headers,
            files={"video": ("out.mp4", b"not a video", "video/mp4")},
        )
        self.assertEqual(bad.status_code, 400)
        uploaded = await asyncio.to_thread(
            self.client.post, f"/worker/jobs/{job_id}/result?worker_id=pc", headers=self.headers,
            files={"video": ("out.mp4", MP4_BYTES, "video/mp4")},
        )
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        result = await asyncio.wait_for(generation, timeout=10)
        with open(result.files[0], "rb") as handle:
            self.assertEqual(handle.read(), MP4_BYTES)
        # Intermediate states depend on poll timing; the ends are deterministic.
        self.assertEqual(updates[0], "pending")
        self.assertEqual(updates[-1], "succeeded")
        late = self.client.post(f"/worker/jobs/{job_id}/fail", json={"workerId": "pc", "reason": "x"}, headers=self.headers)
        self.assertEqual(late.status_code, 409)

    async def test_worker_failure_and_stalled_jobs_fail_with_refundable_errors(self):
        self.client.post("/worker/heartbeat", json={"workerId": "pc", "accepting": True}, headers=self.headers)
        run, scene, shot = self.make_run()
        job = comfy_provider.create_local_job(run=run, scene=scene, task_type="text2video", image_paths=[])
        shot.externalTaskId = job["id"]
        self.client.post("/worker/jobs/claim", json={"workerId": "pc"}, headers=self.headers)
        self.client.post(
            f"/worker/jobs/{job['id']}/fail", json={"workerId": "pc", "reason": "torch.OutOfMemoryError: CUDA out of memory"},
            headers=self.headers,
        )
        with self.assertRaises(ExternalProviderError) as raised:
            await comfy_provider.generate_local_media(
                run=run, scene=scene, shot=shot, task_type="text2video",
                output_dir=app_config.OUTPUTS_DIR / run.id / scene.id, timeout_seconds=5,
            )
        self.assertIn("显存不足", str(raised.exception))
        self.assertFalse(agent_service.is_retryable_generation_error(raised.exception))

        run, scene, shot = self.make_run()
        stalled = comfy_provider.create_local_job(run=run, scene=scene, task_type="text2video", image_paths=[])
        self.client.post("/worker/jobs/claim", json={"workerId": "pc"}, headers=self.headers)
        shot.externalTaskId = stalled["id"]
        with patch.object(app_config, "COMFY_JOB_STALL_SECONDS", -1):
            with self.assertRaises(ExternalProviderError) as stalled_error:
                await comfy_provider.generate_local_media(
                    run=run, scene=scene, shot=shot, task_type="text2video",
                    output_dir=app_config.OUTPUTS_DIR / run.id / scene.id, timeout_seconds=5,
                )
        self.assertEqual(stalled_error.exception.code, "LocalJobStalled")
        self.assertEqual(app_config.get_state_store().get_worker_job(stalled["id"])["status"], "failed")

    async def test_claim_long_poll_returns_no_content_when_idle(self):
        with patch("backend.routes.worker_routes.CLAIM_LONG_POLL_SECONDS", 0.05):
            response = self.client.post("/worker/jobs/claim", json={"workerId": "pc"}, headers=self.headers)
        self.assertEqual(response.status_code, 204)


class LocalSubmissionGatingTest(IsolatedDataMixin, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.start_isolated_data()
        reset_worker_state()
        main.agent_run_idempotency.clear()
        main.shots_db.clear()
        self.scheduler = AcceptingScheduler()
        self.provider_patches = [
            patch.object(agent_service, "generation_scheduler", self.scheduler),
            patch.object(app_config, "COMFY_WORKER_TOKEN", TOKEN),
        ]
        for active in self.provider_patches:
            active.start()
        self.user = self.add_user("local-user", "user@example.com", balance=5000)
        self.admin = self.add_user("local-admin", "admin@example.com", role="admin", balance=5000)

    async def asyncTearDown(self):
        for active in reversed(self.provider_patches):
            active.stop()
        reset_worker_state()
        main.agent_run_idempotency.clear()
        main.shots_db.clear()
        self.stop_isolated_data()

    def payload(self, idea="雨夜霓虹街道", **values):
        data = dict(taskType="text2video", idea=idea, duration=5, ratio="9:16", jimengModel="local_wan2.2", resolution="480p")
        data.update(values)
        return main.AgentCreatePayload(**data)

    async def test_regular_users_cannot_submit_the_local_model(self):
        with self.assertRaises(HTTPException) as raised:
            await video_service.create_run(self.payload(), self.user)
        self.assertEqual(raised.exception.status_code, 403)

    async def test_offline_worker_is_refused_before_charge(self):
        with self.assertRaises(HTTPException) as offline:
            await video_service.create_run(self.payload(), self.admin)
        self.assertEqual(offline.exception.status_code, 409)
        store = main.get_state_store()
        self.assertEqual(store.get_user(user_id=self.admin.id)["creditBalance"], 5000)

    async def test_admin_submission_is_charged_flat_price_and_queued_on_local_lane(self):
        comfy_provider.record_heartbeat({"workerId": "pc", "accepting": True})
        run = await video_service.create_run(self.payload(), self.admin)
        self.assertEqual(run.creditCost, 10)
        self.assertEqual(run.stage, "local_waiting_worker")
        self.assertEqual(self.scheduler.tasks[-1].provider, "comfyui")
        self.assertFalse(self.scheduler.tasks[-1].requires_official)
        self.assertEqual(main.shots_db[run.scenes[0].id].engine, "comfyui")

    async def test_ark_requires_configured_key_before_charge(self):
        payload = self.payload(jimengModel="ark_seedance2.0_mini", ratio="16:9", resolution="480p", duration=4)
        with patch.object(app_config, "ARK_API_KEY", ""):
            with self.assertRaises(HTTPException) as raised:
                await video_service.create_run(payload, self.user)
        self.assertEqual(raised.exception.status_code, 503)
        with patch.object(app_config, "ARK_API_KEY", "ark-test-key-0123456789"):
            run = await video_service.create_run(payload, self.user)
        self.assertEqual(run.creditCost, 20)
        self.assertEqual(run.stage, "ark_queued")


class ProviderLaneIsolationTest(unittest.IsolatedAsyncioTestCase):
    async def test_jimeng_accounts_never_execute_provider_tasks(self):
        executed = []

        async def executor(task, account):
            executed.append((task.scene_id, account.id))
            await asyncio.sleep(0.01)

        scheduler = GenerationScheduler(
            accounts=[GenerationAccount(id="jimeng-1")],
            executor=executor,
            task_availability_predicate=lambda task, account: (
                (task.provider == "jimeng") == (account.backend not in {"ark", "comfyui"})
            ),
        )
        scheduler.register_account(GenerationAccount(id="ark", backend="ark", max_concurrency=2))
        try:
            await scheduler.submit_many([
                GenerationTask(run_id="r1", scene_id="ark-1", provider="ark", bypass_queue=True),
                GenerationTask(run_id="r2", scene_id="jimeng-1"),
                GenerationTask(run_id="r3", scene_id="ark-2", provider="ark", bypass_queue=True),
            ])
            await scheduler.wait_idle(timeout=5)
        finally:
            await scheduler.stop()
        placement = dict(executed)
        self.assertEqual(placement["ark-1"], "ark")
        self.assertEqual(placement["ark-2"], "ark")
        self.assertEqual(placement["jimeng-1"], "jimeng-1")
        snapshot_accounts = {account.id for account in scheduler.jimeng_accounts}
        self.assertEqual(snapshot_accounts, {"jimeng-1"})
        self.assertEqual(scheduler.total_concurrency, 1)

    async def test_provider_queue_details_report_lane_position(self):
        gate = asyncio.Event()

        async def executor(task, account):
            await gate.wait()

        scheduler = GenerationScheduler(accounts=[GenerationAccount(id="jimeng-1")], executor=executor)
        scheduler.register_account(GenerationAccount(id="comfy-local", backend="comfyui", max_concurrency=1))
        try:
            await scheduler.submit_many([
                GenerationTask(run_id="first", scene_id="a", provider="comfyui", bypass_queue=True),
                GenerationTask(run_id="second", scene_id="b", provider="comfyui", bypass_queue=True),
            ])
            for _ in range(100):
                if scheduler.snapshot()["providerLanes"]["comfyui"]["active"] == 1:
                    break
                await asyncio.sleep(0.01)
            details = scheduler.queue_details("second")
            self.assertEqual(details["provider"], "comfyui")
            self.assertEqual(details["position"], 1)
            self.assertEqual(details["concurrency"], 1)
            self.assertGreater(details["estimatedWaitSeconds"], 0)
        finally:
            gate.set()
            await scheduler.stop()


if __name__ == "__main__":
    unittest.main()


class UnconfiguredProviderVisibilityTest(IsolatedDataMixin, unittest.TestCase):
    def setUp(self):
        self.start_isolated_data()
        self.client = TestClient(main.app)

    def tearDown(self):
        self.client.close()
        self.stop_isolated_data()

    def test_models_appear_once_their_provider_has_a_key(self):
        from backend import minimax_provider
        with patch.object(app_config, "ARK_API_KEY", ""), patch.object(app_config, "MINIMAX_API_KEY", ""):
            enabled = self.client.get("/models/availability").json()["enabled"]
            self.assertFalse(enabled["ark_seedance2.0"])
            self.assertFalse(enabled["minimax_h3"])
            self.assertTrue(enabled["seedance2.0fast"])
            minimax_provider.save_minimax_settings("minimax-admin-key-0123456789")
            enabled = self.client.get("/models/availability").json()["enabled"]
            self.assertTrue(enabled["minimax_h3"])
            self.assertFalse(enabled["ark_seedance2.0"])
        with patch.object(app_config, "ARK_API_KEY", "ark-env-key-0123456789"):
            self.assertTrue(self.client.get("/models/availability").json()["enabled"]["ark_seedance2.0"])
