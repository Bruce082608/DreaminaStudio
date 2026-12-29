"""Exercise paid local jobs through real admission, dispatch, worker HTTP and recovery."""
import asyncio
import hashlib
import sqlite3
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from backend import agent_service, app_config, comfy_provider, main, video_service
from backend.generation_scheduler import GenerationAccount, GenerationScheduler
from backend.routes import worker_routes
from backend.test_studio_agent import IsolatedDataMixin
from backend.test_worker_routes import FTYP, MP4_BYTES, TOKEN, reset_worker_state


class WorkerSettlementTest(IsolatedDataMixin, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.start_isolated_data()
        self.addCleanup(self.stop_isolated_data)
        # Drain any DB reads cancelled at shutdown before removing the temporary Windows database.
        self.addAsyncCleanup(asyncio.get_running_loop().shutdown_default_executor)
        self.clear_runtime()
        self.addCleanup(self.clear_runtime)
        for active in (
            patch.object(app_config, "COMFY_WORKER_TOKEN", TOKEN),
            patch.object(comfy_provider, "JOB_POLL_SECONDS", 0.02),
            patch.object(worker_routes, "CLAIM_LONG_POLL_SECONDS", 0.1),
            patch.object(video_service, "agent_submission_lock", asyncio.Lock()),
        ):
            active.start()
            self.addCleanup(active.stop)
        self.user = self.add_user("local", "local@example.invalid", role="super_admin", balance=500)
        self.store = main.get_state_store()
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app), base_url="http://testserver",
            headers={"Authorization": f"Bearer {main.create_auth_token(self.user.email)}"},
        )
        self.addAsyncCleanup(self.client.aclose)
        self.headers = {"Authorization": f"Bearer {TOKEN}"}
        self.start_scheduler()
        await self.heartbeat()

    @staticmethod
    def clear_runtime():
        main.shots_db.clear()
        main.agent_run_idempotency.clear()
        reset_worker_state()

    def start_scheduler(self):
        self.scheduler = GenerationScheduler(
            accounts=[GenerationAccount(id="comfy-local", backend="comfyui", max_concurrency=1)],
            executor=agent_service.execute_generation_task, failure_handler=agent_service.handle_generation_failure,
            retry_predicate=agent_service.is_retryable_generation_error,
            availability_predicate=agent_service.is_generation_account_available,
            task_availability_predicate=agent_service.can_account_run_generation_task,
            task_slot_holder=agent_service.generation_task_slot_holder,
            capacity_group=agent_service.generation_task_capacity_group,
            task_compat_key=agent_service.generation_task_compat_key,
            dispatch_interval_seconds=0.03, retry_base_seconds=0.03,
        )
        active = patch.object(agent_service, "generation_scheduler", self.scheduler)
        active.start()
        self.addCleanup(active.stop)
        self.addAsyncCleanup(self.stop_scheduler, self.scheduler)

    async def stop_scheduler(self, scheduler=None):
        await asyncio.wait_for((scheduler or self.scheduler).stop(), timeout=3)

    async def heartbeat(self):
        response = await self.client.post("/worker/heartbeat", json={"workerId": "pc"}, headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)

    async def order(self, key="local-1"):
        response = await self.client.post(
            "/agent/runs", headers={"Idempotency-Key": key},
            json={"taskType": "text2video", "duration": 5, "idea": "城市风景", "ratio": "9:16",
                  "jimengModel": "local_wan2.2", "resolution": "480p", "maxCreditCost": 10},
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["id"]

    async def claim(self, worker="pc"):
        response = await self.client.post("/worker/jobs/claim", headers=self.headers, json={"workerId": worker})
        if response.status_code == 204:
            return None
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["id"]

    async def upload(self, job, data=MP4_BYTES):
        response = await self.client.post(
            f"/worker/jobs/{job}/result?worker_id=pc", headers=self.headers,
            files={"video": ("clip.mp4", data, "video/mp4")},
        )
        return response.status_code

    async def pending(self):
        run_id = await self.order()
        for _ in range(200):
            shot = self.store.list_shots(run_id=run_id)[0]
            if shot.get("externalTaskId"):
                return run_id, shot["externalTaskId"]
            await asyncio.sleep(0.01)
        self.fail("No persisted worker receipt")

    async def restart(self, online=True):
        await self.stop_scheduler()
        reset_worker_state()
        agent_service.restore_persistent_state()
        self.start_scheduler()
        if online:
            await self.heartbeat()
        await agent_service.resume_persistent_tasks()

    def assert_settlement(self, run_id, status, amounts):
        saved = self.store.get_agent_run(run_id)
        self.assertEqual(saved["status"], status)
        entries = self.store.list_credit_transactions(user_id=self.user.id)
        self.assertCountEqual([entry["amount"] for entry in entries if entry["runId"] == run_id], amounts)
        self.assertEqual(self.store.get_user(user_id=self.user.id)["creditBalance"], 500 + sum(amounts))
        if status == "completed":
            self.assertEqual(agent_service.output_url_to_local_path(saved["finalVideoUrl"]).read_bytes(), MP4_BYTES)
        else:
            self.assertFalse(saved.get("finalVideoUrl"))

    async def test_concurrent_claim_and_cancel_only_refund_the_queued_order(self):
        run_id, job = await self.pending()
        claims = await asyncio.gather(self.claim(), self.claim())
        self.assertCountEqual(claims, [job, None])
        self.assertEqual((await self.client.post(f"/agent/runs/{run_id}/cancel")).status_code, 409)
        other = await self.order("local-2")
        self.assertEqual((await self.client.post(f"/agent/runs/{other}/cancel")).status_code, 200)
        self.assertEqual(await self.upload(job), 200)
        await self.scheduler.wait_idle(timeout=3)
        self.assertEqual(await self.upload(job), 409)
        self.assertEqual(await self.order(), run_id)
        self.assertEqual(self.store.get_agent_run(other)["status"], "cancelled")
        self.assert_settlement(run_id, "completed", [-10])

    async def test_crash_after_claim_before_the_submission_callback(self):
        gap = asyncio.Event()
        generate = comfy_provider.generate_local_media

        async def interrupted(**options):
            async def block_callback(job_id):
                gap.set()
                await asyncio.Future()

            return await generate(**{**options, "on_submit": block_callback})

        with patch.object(comfy_provider, "generate_local_media", interrupted):
            run_id = await self.order()
            await asyncio.wait_for(gap.wait(), timeout=3)
            original = await self.claim()
            await self.stop_scheduler()
        await self.restart()
        self.assertIsNone(await self.claim("second-pc"))
        self.assertEqual(self.store.list_shots(run_id=run_id)[0]["externalTaskId"], original)
        self.assertEqual(await self.upload(original), 200)
        await self.scheduler.wait_idle(timeout=3)
        self.assert_settlement(run_id, "completed", [-10])

    async def test_upgrade_links_a_unique_unbound_legacy_claim(self):
        run_id, job = await self.pending()
        self.assertEqual(await self.claim(), job)
        await self.stop_scheduler()
        with self.store.transaction() as connection:
            connection.execute("UPDATE shots SET payload=json_remove(payload,'$.externalTaskId') WHERE run_id=?", (run_id,))
        await self.restart()
        self.assertIsNone(await self.claim("second-pc"))
        self.assertEqual(await self.upload(job), 200)
        await self.scheduler.wait_idle(timeout=3)
        self.assertEqual(len(self.store.list_worker_jobs(provider="comfyui")), 1)
        self.assert_settlement(run_id, "completed", [-10])

    async def test_delayed_duplicate_upload_cannot_remove_the_winning_file(self):
        run_id, job = await self.pending()
        await self.claim()
        load = worker_routes._load_job
        entered, release = threading.Event(), threading.Event()

        def delayed(*args):
            result = load(*args)
            if not entered.is_set():
                entered.set()
                release.wait(timeout=5)
            return result

        with patch.object(worker_routes, "_load_job", delayed):
            duplicate = asyncio.create_task(self.upload(job, MP4_BYTES[:-4] + b"late"))
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait, 3))
                self.assertEqual(await self.upload(job), 200)
                await self.scheduler.wait_idle(timeout=3)
            finally:
                release.set()
            self.assertEqual(await duplicate, 409)
        path = Path(self.store.get_worker_job(job)["resultPath"])
        self.assertTrue(path.is_file())
        self.assertEqual(list(path.parent.glob("*.mp4")), [path])
        self.assert_settlement(run_id, "completed", [-10])

    async def race_stall(self, *, progress):
        run_id, job = await self.pending()
        await self.claim()
        fail = comfy_provider.fail_local_job
        entered, release = threading.Event(), threading.Event()

        def delayed(*args, **kwargs):
            entered.set()
            release.wait(timeout=5)
            return fail(*args, **kwargs)

        with patch.object(comfy_provider, "fail_local_job", delayed):
            self.store.update_worker_job(job, progressAt=time.time() - app_config.COMFY_JOB_STALL_SECONDS - 1)
            comfy_provider.notify_job_changed(job)
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait, 3))
                if progress:
                    updated = await self.client.post(
                        f"/worker/jobs/{job}/progress", json={"workerId": "pc", "percent": 90}, headers=self.headers,
                    )
                    self.assertEqual(updated.status_code, 200)
                else:
                    self.assertEqual(await self.upload(job), 200)
            finally:
                release.set()
            if progress:
                await asyncio.sleep(0.1)
                self.assertEqual(await self.upload(job), 200)
        await self.scheduler.wait_idle(timeout=3)
        self.assertEqual(self.store.get_worker_job(job)["status"], "succeeded")
        self.assert_settlement(run_id, "completed", [-10])

    async def test_upload_wins_stall_race_without_a_refund(self):
        await self.race_stall(progress=False)

    async def test_fresh_progress_wins_stall_race(self):
        await self.race_stall(progress=True)

    async def test_offline_restart_delivers_committed_video_before_timeout(self):
        run_id, job = await self.pending()
        await self.claim()
        await self.stop_scheduler()
        self.assertEqual(await self.upload(job), 200)
        await self.restart(online=False)
        self.assert_settlement(run_id, "completed", [-10])

    async def test_incomplete_worker_upload_cannot_consume_the_receipt(self):
        run_id, job = await self.pending()
        self.assertEqual(await self.claim(), job)
        for clip in (
            FTYP[:12], FTYP + b"\x00" * 64, FTYP + b"\x00\x00\x00\x08free",
            MP4_BYTES.replace(b"isom", b"M4A "), MP4_BYTES[:-1],
            MP4_BYTES.replace(b"moov", b"free"), MP4_BYTES.replace(b"mdat", b"free"),
            MP4_BYTES.replace(b"vide", b"soun"), MP4_BYTES.replace(b"mdia", b"free"),
        ):
            with self.subTest(clip=clip):
                self.assertEqual(await self.upload(job, clip), 400)
                self.assertEqual(self.store.get_worker_job(job)["status"], "claimed")
                self.assertFalse(list(app_config.OUTPUTS_DIR.rglob("*.part")))
        self.assertEqual(await self.upload(job), 200)
        await self.scheduler.wait_idle(timeout=3)
        self.assert_settlement(run_id, "completed", [-10])

    async def check_unavailable_committed_worker_file(self, *, missing):
        run_id, job = await self.pending()
        self.assertEqual(await self.claim(), job)
        await self.stop_scheduler()
        self.assertEqual(await self.upload(job), 200)
        path = Path(self.store.get_worker_job(job)["resultPath"])
        if missing:
            path.rename(path.with_suffix(".offline"))
        else:
            path.write_bytes(MP4_BYTES[:-4] + b"swap")
        await self.restart(online=False)
        self.assert_settlement(run_id, "generating", [-10])
        self.assertEqual(await self.upload(job), 409)
        with patch.object(self.store, "bind_worker_job", side_effect=sqlite3.OperationalError("worker metadata offline")):
            self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
        self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
        self.assertTrue(agent_service.expire_generation_run(main.agent_runs[run_id]))
        self.assert_settlement(run_id, "generating", [-10])
        path.write_bytes(MP4_BYTES)
        self.assertEqual(await agent_service.reconcile_late_official_results(), 1)
        self.assert_settlement(run_id, "completed", [-10])
        self.assertEqual(len(self.store.list_worker_jobs(provider="comfyui")), 1)

    async def test_missing_worker_result_between_upload_and_first_read_never_refunds(self):
        await self.check_unavailable_committed_worker_file(missing=True)

    async def test_swapped_worker_result_between_upload_and_first_read_never_delivers(self):
        await self.check_unavailable_committed_worker_file(missing=False)

    async def test_worker_receipt_can_prove_a_failed_local_read_without_contacting_worker_again(self):
        run_id, job = await self.pending()
        self.assertEqual(await self.claim(), job)
        await self.stop_scheduler()
        self.assertEqual(await self.upload(job), 200)
        digest = self.store.get_worker_job(job)["resultDigest"]
        with self.store.transaction() as db:
            db.execute("UPDATE worker_jobs SET params=json_remove(params,'$._resultSha256') WHERE id=?", (job,))
        with patch.object(agent_service, "_local_media_digests", return_value=None):
            await self.restart(online=False)
        self.assert_settlement(run_id, "generating", [-10])
        self.assertEqual(self.store.get_agent_run(run_id)["stage"], "result_ready")
        self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
        with self.store.transaction() as db:
            db.execute("UPDATE worker_jobs SET params=json_set(params,'$._resultSha256',?) WHERE id=?", (digest, job))
        self.assertEqual(await agent_service.reconcile_late_official_results(), 1)
        self.assert_settlement(run_id, "completed", [-10])
        self.assertEqual(len(self.store.list_worker_jobs(provider="comfyui")), 1)

    async def test_private_worker_digest_is_server_owned_and_optional_for_legacy_jobs(self):
        run_id, job = await self.pending()
        digest = hashlib.sha256(MP4_BYTES).hexdigest()
        with self.store.transaction() as db:
            db.execute("UPDATE worker_jobs SET params=json_set(params,'$._resultSha256','forged') WHERE id=?", (job,))
        claim = await self.client.post("/worker/jobs/claim", headers=self.headers, json={"workerId": "pc"})
        self.assertNotIn("_resultSha256", claim.text)
        self.assertEqual(claim.json()["id"], job)
        await self.stop_scheduler()
        self.assertEqual(await self.upload(job), 200)
        saved = self.store.get_worker_job(job)
        self.assertEqual(saved["resultDigest"], digest)
        self.assertNotIn(digest, str(worker_routes._job_for_worker(saved)))
        self.assertNotIn(digest, (await self.client.get(f"/agent/runs/{run_id}")).text)
        # A pre-upgrade upload has no server fingerprint.
        with self.store.transaction() as db:
            db.execute("UPDATE worker_jobs SET params=json_remove(params,'$._resultSha256') WHERE id=?", (job,))
        await self.restart(online=False)
        self.assert_settlement(run_id, "completed", [-10])

    async def test_offline_restart_retries_a_rolled_back_video_write_without_reclaiming(self):
        run_id, job = await self.pending()
        self.assertEqual(await self.claim(), job)
        await self.stop_scheduler()
        self.assertEqual(await self.upload(job), 200)
        persist = self.store.upsert_shot
        interrupted = []

        def fail_once(payload, **kwargs):
            if payload.get("videoUrl") and not interrupted:
                interrupted.append(payload["externalTaskId"])
                raise sqlite3.OperationalError("first write on restart failed")
            return persist(payload, **kwargs)

        with patch.object(self.store, "upsert_shot", fail_once):
            await self.restart(online=False)
        self.assertEqual(interrupted, [job])
        self.assertEqual(await self.upload(job), 409)
        self.assertEqual(len(self.store.list_worker_jobs(provider="comfyui")), 1)
        self.assert_settlement(run_id, "completed", [-10])

    async def test_committed_worker_video_stays_ready_across_an_outage_at_expiry(self):
        run_id, job = await self.pending()
        self.assertEqual(await self.claim(), job)
        await self.stop_scheduler()
        self.assertEqual(await self.upload(job), 200)
        run = main.agent_runs[run_id]
        with patch.object(self.store, "upsert_shot", side_effect=sqlite3.OperationalError("storage busy")):
            self.assertTrue(agent_service.expire_generation_run(run))
            self.assertEqual((run.status, run.stage), ("generating", "result_ready"))
            self.assert_settlement(run_id, "generating", [-10])
        self.assertEqual(await agent_service.reconcile_late_official_results(), 1)
        self.assertEqual(await self.upload(job), 409)
        self.assert_settlement(run_id, "completed", [-10])

    async def interrupted_worker_delivery(self, *, restart):
        run_id, job = await self.pending()
        self.assertEqual(await self.claim(), job)
        await self.stop_scheduler()
        self.assertEqual(await self.upload(job), 200)
        upsert = self.store.upsert_agent_run

        def interrupted(payload, **kwargs):
            if payload["status"] == "completed":
                raise sqlite3.OperationalError("interrupted local delivery")
            return upsert(payload, **kwargs)

        with patch.object(self.store, "upsert_agent_run", interrupted):
            await self.restart(online=False)
        self.assertEqual(self.store.get_agent_run(run_id)["stage"], "result_ready")
        clip = Path(self.store.get_worker_job(job)["resultPath"])
        offline = clip.with_suffix(".offline")
        clip.rename(offline)
        if restart:
            await self.restart(online=False)
        else:
            with patch.object(self.store, "bind_worker_job", side_effect=sqlite3.OperationalError("read interrupted")):
                self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
            self.assertEqual(self.store.get_agent_run(run_id)["stage"], "result_ready")
        self.assertEqual(await agent_service.reconcile_late_official_results(), 0)
        self.assertEqual(self.store.get_agent_run(run_id)["stage"], "result_ready")
        self.assertIn("本地文件缺失", self.store.get_agent_run(run_id)["error"])
        self.assert_settlement(run_id, "generating", [-10])
        self.assertEqual(await self.upload(job), 409)
        offline.rename(clip)
        self.assertEqual(await agent_service.reconcile_late_official_results(), 1)
        self.assert_settlement(run_id, "completed", [-10])
        self.assertEqual(len(self.store.list_worker_jobs(provider="comfyui")), 1)

    async def test_worker_checkpoint_with_unavailable_storage_waits_for_original_video(self):
        await self.interrupted_worker_delivery(restart=False)

    async def test_offline_worker_checkpoint_survives_restart_with_unavailable_storage(self):
        await self.interrupted_worker_delivery(restart=True)

    async def test_success_already_saved_at_expiry_must_not_refund(self):
        run_id, job = await self.pending()
        await self.claim()
        await self.stop_scheduler()
        self.assertEqual(await self.upload(job), 200)
        with patch.object(agent_service, "generation_run_remaining_seconds", return_value=0):
            await self.restart(online=False)
            await agent_service.reconcile_late_official_results()
        self.assert_settlement(run_id, "completed", [-10])

    async def test_expired_unclaimed_job_cannot_be_claimed_after_refund(self):
        run_id, job = await self.pending()
        with patch.object(agent_service, "generation_run_remaining_seconds", return_value=0):
            await self.restart(online=False)
        self.assertIsNone(await self.claim())
        self.assertEqual(await self.upload(job), 409)
        self.assert_settlement(run_id, "failed", [-10, 10])

    async def test_legacy_manual_stop_retires_pending_worker_job(self):
        run_id, job = await self.pending()
        await self.stop_scheduler()
        run = main.agent_runs[run_id]
        shot = main.shots_db[run.scenes[0].id]
        # Prior versions kept the local job active while refunding on timeout.
        run.status = run.stage = "failed"
        agent_service.persist_runtime_state(run)
        agent_service.maybe_refund_failed_run(run)
        run.status = shot.status = "reconciling"
        run.stage = "late_reconciliation"
        shot.externalReconciliationState = "pending"
        agent_service.persist_runtime_state(run)
        response = await self.client.post(f"/admin/agent/runs/{run_id}/stop-reconciliation")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIsNone(await self.claim())
        self.assertEqual(await self.upload(job), 409)
        self.assert_settlement(run_id, "failed", [-10, 10])

    async def test_file_publish_failure_leaves_a_retryable_claim_and_cleans_temp(self):
        run_id, job = await self.pending()
        await self.claim()
        with patch.object(worker_routes.os, "replace", side_effect=OSError("simulated file move failure")):
            with self.assertRaises(OSError):
                await self.upload(job)
        self.assertEqual(self.store.get_worker_job(job)["status"], "claimed")
        self.assertFalse(list(app_config.OUTPUTS_DIR.rglob("*.part")))
        self.assertEqual(await self.upload(job), 200)
        await self.scheduler.wait_idle(timeout=3)
        self.assert_settlement(run_id, "completed", [-10])

    async def test_restart_claim_keeps_local_lane_before_newer_queued_order(self):
        first, job = await self.pending()
        self.assertEqual(await self.claim(), job)
        for _ in range(100):
            if self.store.list_shots(run_id=first)[0].get("externalStatus") == "claimed":
                break
            await asyncio.sleep(0.01)
        second = await self.order("newer-pending")
        await self.restart()
        extra = await self.claim("second-pc")
        self.assertIsNone(extra)
        self.assertEqual(len(self.store.list_worker_jobs(provider="comfyui")), 1)
        self.assertEqual(await self.upload(job), 200)
        with patch.object(worker_routes, "CLAIM_LONG_POLL_SECONDS", 3):
            next_job = await self.claim()
        self.assertEqual(self.store.get_worker_job(next_job)["runId"], second)
        self.assertEqual(await self.upload(next_job), 200)
        await self.scheduler.wait_idle(timeout=3)
        self.assertEqual(self.store.get_user(user_id=self.user.id)["creditBalance"], 480)

    async def test_failed_worker_restart_offline_refunds_once_and_rejects_late_result(self):
        run_id, job = await self.pending()
        await self.claim()
        await self.stop_scheduler()
        failure = await self.client.post(
            f"/worker/jobs/{job}/fail", headers=self.headers, json={"workerId": "pc", "reason": "out of memory"},
        )
        self.assertEqual(failure.status_code, 200)
        await self.restart(online=False)
        self.assertEqual(await self.upload(job), 409)
        await self.restart(online=False)
        self.assert_settlement(run_id, "failed", [-10, 10])

    async def test_legacy_refunded_job_cannot_be_delivered_or_recharged(self):
        run_id, job = await self.pending()
        await self.claim()
        await self.stop_scheduler()
        self.assertEqual(await self.upload(job), 200)
        run = main.agent_runs[run_id]
        shot = main.shots_db[run.scenes[0].id]
        run.status = run.stage = "failed"
        agent_service.persist_runtime_state(run)
        agent_service.maybe_refund_failed_run(run)
        run.status = shot.status = "reconciling"
        run.stage = "late_reconciliation"
        shot.externalReconciliationState = "pending"
        agent_service.persist_runtime_state(run)
        await self.restart(online=False)
        await agent_service.reconcile_late_official_results()
        self.assertTrue(Path(self.store.get_worker_job(job)["resultPath"]).is_file())
        self.assert_settlement(run_id, "failed", [-10, 10])

    async def test_mismatched_worker_owner_cannot_supply_another_order_or_trigger_a_replacement(self):
        run_id, job = await self.pending()
        await self.claim()
        await self.stop_scheduler()
        with self.store.transaction() as connection:
            connection.execute("UPDATE worker_jobs SET user_id = ? WHERE id = ?", ("unrelated", job))
        denied = await self.client.get(f"/worker/jobs/{job}/inputs/0?worker_id=pc", headers=self.headers)
        self.assertEqual(denied.status_code, 409)
        self.assertEqual(await self.upload(job), 409)
        await self.restart()
        self.assertIsNone(await self.claim())
        self.assertEqual(len(self.store.list_worker_jobs(provider="comfyui")), 1)
        self.assert_settlement(run_id, "failed", [-10, 10])

    async def test_stale_claim_expires_on_restart_without_another_heartbeat(self):
        run_id, job = await self.pending()
        self.assertEqual(await self.claim(), job)
        await self.stop_scheduler()
        self.store.update_worker_job(job, progressAt=time.time() - app_config.COMFY_JOB_STALL_SECONDS - 1)
        await self.restart(online=False)
        await self.scheduler.wait_idle(timeout=1)
        self.assertEqual(await self.upload(job), 409)
        self.assert_settlement(run_id, "failed", [-10, 10])

    async def test_committed_upload_survives_rolled_back_shot_write_and_offline_restart(self):
        run_id, job = await self.pending()
        await self.claim()
        persist = self.store.upsert_shot
        interrupted = []

        def fail_once(payload, **kwargs):
            if payload.get("videoUrl") and payload["status"] == "completed" and not interrupted:
                interrupted.append(payload["externalTaskId"])
                raise sqlite3.OperationalError("simulated lost disk write")
            return persist(payload, **kwargs)

        with patch.object(self.store, "upsert_shot", fail_once):
            self.assertEqual(await self.upload(job), 200)
            await self.scheduler.wait_idle(timeout=3)
        self.assertEqual(interrupted, [job])
        self.assert_settlement(run_id, "completed", [-10])
        await self.restart(online=False)
        self.assert_settlement(run_id, "completed", [-10])

    async def test_result_db_failure_before_commit_allows_same_worker_to_retry(self):
        run_id, job = await self.pending()
        self.assertEqual(await self.claim(), job)
        update = self.store.update_worker_job

        def lose_write(*args, **kwargs):
            update(*args, **kwargs)
            raise sqlite3.OperationalError("simulated failed result write")

        with patch.object(self.store, "update_worker_job", lose_write):
            with self.assertRaises(sqlite3.OperationalError):
                await self.upload(job)
        self.assertEqual(self.store.get_worker_job(job)["status"], "claimed")
        self.assertFalse(list(app_config.OUTPUTS_DIR.rglob("*.part")))
        self.assertEqual(await self.upload(job), 200)
        await self.scheduler.wait_idle(timeout=3)
        self.assert_settlement(run_id, "completed", [-10])
