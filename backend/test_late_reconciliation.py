"""Regression tests preventing runs from staying stuck in `reconciling`."""
import asyncio
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from backend import agent_service, app_config, main, novel_provider
from backend.provider_errors import ExternalProviderError
from backend.schemas import AgentRun, AgentRunScene, Shot


class LateReconciliationHardeningTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.temp_dir.name)
        self.outputs_dir = self.data_dir / "outputs"
        self.uploads_dir = self.data_dir / "uploads"
        self.outputs_dir.mkdir(parents=True)
        self.uploads_dir.mkdir(parents=True)
        self.patches = [
            patch.object(app_config, "DATA_DIR", self.data_dir),
            patch.object(app_config, "DATABASE_URL", ""),
            patch.object(app_config, "USERS_FILE", self.data_dir / "users.json"),
            patch.object(app_config, "TRANSACTIONS_FILE", self.data_dir / "credit_transactions.json"),
            patch.object(app_config, "SETTINGS_FILE", self.data_dir / "agent_settings.json"),
            patch.object(app_config, "UPLOADS_DIR", self.uploads_dir),
            patch.object(app_config, "OUTPUTS_DIR", self.outputs_dir),
            patch.object(app_config, "NOTIFICATION_SETTINGS_FILE", self.data_dir / "notification_settings.json"),
            patch.object(app_config, "_state_store_cache", None),
            patch.object(app_config, "_migrated_store_paths", set()),
        ]
        for active_patch in self.patches:
            active_patch.start()
        main.agent_runs.clear()
        main.shots_db.clear()
        main.uploaded_references.clear()
        self.client = TestClient(main.app)
        self.super_admin = self.add_user("reconcile-sa", "reconcile-sa@example.com", role="super_admin")
        self.admin = self.add_user("reconcile-admin", "reconcile-admin@example.com", role="admin")
        self.member = self.add_user("wdk", "wdk@example.com", role="user")

    def tearDown(self):
        self.client.close()
        main.agent_runs.clear()
        main.shots_db.clear()
        main.uploaded_references.clear()
        for active_patch in reversed(self.patches):
            active_patch.stop()
        self.temp_dir.cleanup()

    def add_user(self, user_id: str, email: str, role: str = "user") -> main.UserRecord:
        user = main.UserRecord(
            id=user_id,
            name=user_id,
            email=email,
            passwordHash=main.hash_password("CorrectPassword123"),
            role=role,
            creditBalance=100,
            createdAt=time.time(),
        )
        main.save_users({user.email: user})
        return user

    @staticmethod
    def auth_headers(email: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {main.create_auth_token(email)}"}

    def make_reconciling_run(
        self,
        run_id: str,
        *,
        model: str = "seedance2.0fast",
        external_task_id: str = "submit-1",
        account_id: str = "novel:acct-1",
        reconcile_state: str = "pending",
        credit_refunded_at: float | None = None,
        generation_started_at: float | None = None,
        updated_at: float | None = None,
        created_at: float | None = None,
        shot_status: str = "reconciling",
        with_scenes: bool = True,
        video_url: str | None = None,
    ) -> tuple[AgentRun, Shot | None]:
        now = time.time()
        created = created_at if created_at is not None else now
        updated = updated_at if updated_at is not None else now
        scene_id = f"{run_id}-scene-1"
        scenes = (
            [
                AgentRunScene(
                    id=scene_id,
                    number="1",
                    time="00:00",
                    title="镜头 1",
                    prompt="测试分镜",
                    duration=5,
                    status=shot_status,
                    videoUrl=video_url,
                )
            ]
            if with_scenes
            else []
        )
        run = AgentRun(
            id=run_id,
            userId=self.member.id,
            userEmail=self.member.email,
            idea="测试分镜",
            jimengModel=model,
            taskType="text2video",
            duration=5,
            style="",
            ratio="16:9",
            status="reconciling",
            stage="late_reconciliation",
            creditCost=0,
            creditRefundedAt=credit_refunded_at,
            generationStartedAt=generation_started_at,
            scenes=scenes,
            createdAt=created,
            updatedAt=updated,
        )
        main.agent_runs[run.id] = run
        agent_service.persist_agent_run(run)
        shot = None
        if with_scenes:
            shot = Shot(
                id=scene_id,
                prompt="测试分镜",
                duration=5,
                status=shot_status,
                videoUrl=video_url,
                accountId=account_id,
                externalTaskId=external_task_id,
                externalStatus="running",
                externalReconciliationState=reconcile_state,
            )
            main.shots_db[shot.id] = shot
            agent_service.persist_shot(shot, run.id)
        return run, shot

    def test_default_retention_is_24h_and_stale_run_expires(self):
        self.assertEqual(app_config.LATE_RECONCILIATION_RETENTION_SECONDS, 86400)
        five_days_ago = time.time() - 5 * 86400
        run, shot = self.make_reconciling_run(
            "run-wdk-nov25",
            credit_refunded_at=five_days_ago,
            generation_started_at=five_days_ago - 3600,
            created_at=five_days_ago - 3600,
        )

        asyncio.run(agent_service.reconcile_late_official_results())

        self.assertEqual(run.status, "failed")
        self.assertEqual(shot.status, "failed")
        self.assertEqual(shot.externalReconciliationState, "expired")

    def test_zero_credit_run_without_refund_timestamp_does_not_reset_retention_clock(self):
        now = time.time()
        started_long_ago = now - app_config.GENERATION_RUN_TIMEOUT_SECONDS - app_config.LATE_RECONCILIATION_RETENTION_SECONDS - 120
        # Even if updatedAt was just refreshed by a restart or polling cycle, expiration follows generationStartedAt + timeout.
        run, shot = self.make_reconciling_run(
            "run-zero-credit-wdk",
            credit_refunded_at=None,
            generation_started_at=started_long_ago,
            created_at=started_long_ago,
            updated_at=now,
        )

        asyncio.run(agent_service.reconcile_late_official_results())

        self.assertEqual(run.status, "failed")
        self.assertEqual(shot.externalReconciliationState, "expired")

    def test_orphaned_and_already_completed_reconciling_runs_are_settled(self):
        # 1. Missing externalTaskId
        no_ext_run, no_ext_shot = self.make_reconciling_run("run-no-ext", external_task_id="")
        no_ext_shot.externalTaskId = None
        # 2. Already expired reconciliation state
        expired_shot_run, _ = self.make_reconciling_run("run-shot-expired", reconcile_state="expired")
        # 3. Empty scenes
        empty_run, _ = self.make_reconciling_run("run-empty-scenes", with_scenes=False)
        # 4. All shots already completed with output URL
        done_run, done_shot = self.make_reconciling_run(
            "run-already-done",
            shot_status="completed",
            video_url="/api/outputs/done.mp4",
        )
        done_shot.mediaUrls = ["/api/outputs/done.mp4"]

        asyncio.run(agent_service.reconcile_late_official_results())

        self.assertEqual(no_ext_run.status, "failed")
        self.assertEqual(expired_shot_run.status, "failed")
        self.assertEqual(empty_run.status, "failed")
        self.assertEqual(done_run.status, "completed")
        self.assertEqual(done_run.finalVideoUrl, "/api/outputs/done.mp4")

    def test_novel_not_submitted_and_target_not_found_fail_immediately_in_reconciliation(self):
        with self.assertRaises(ExternalProviderError) as caught:
            novel_provider.raise_for_error(
                novel_provider.NovelEnvelope(
                    returncode=1,
                    payload={"status": "error", "error": {"code": "TARGET_NOT_FOUND", "message": "节点不存在"}},
                    stdout="",
                    stderr="",
                ),
                account_id="acct-1",
                task_ref="novel:p1:ds/r1",
                submitted=True,
            )
        self.assertFalse(caught.exception.retryable)

        run, shot = self.make_reconciling_run(
            "run-novel-unsubmitted",
            model="novel_seedance2.5",
            external_task_id="novel:p1:ds/r1",
            account_id="novel:acct-1",
        )

        store = app_config.get_state_store()
        store.create_jimeng_account({
            "id": "acct-1", "displayName": "test",
            "tokenPoolFile": str(self.data_dir / "test-pool.json"),
            "homeDir": str(self.data_dir / "test-home"),
        })
        store.update_jimeng_account("acct-1", {"novelLoginState": "logged_in"})

        async def idle_node(*args, **kwargs):
            return novel_provider.NovelEnvelope(
                returncode=0,
                payload={"status": "success", "data": {"items": [{"key": "ds/r1", "status": "idle"}]}},
                stdout="",
                stderr="",
            )

        with patch.object(novel_provider, "novel_cli_available", return_value=True), \
                patch.object(novel_provider, "account_context", return_value=novel_provider.NovelAccountContext("acct-1", {}, self.data_dir)), \
                patch.object(novel_provider, "_query_node", AsyncMock(side_effect=idle_node)):
            asyncio.run(agent_service.reconcile_late_official_results())

        self.assertEqual(run.status, "failed")
        self.assertEqual(shot.externalReconciliationState, "failed")

    def test_deleted_jimeng_account_fails_reconciliation_instead_of_waiting_forever(self):
        run, shot = self.make_reconciling_run(
            "run-deleted-acct",
            model="jimeng-4.0",
            external_task_id="submit-missing-acct",
            account_id="deleted-acct",
        )
        run.taskType = "text2image"

        with patch.object(agent_service, "run_provider", return_value=agent_service.JIMENG_PROVIDER):
            asyncio.run(agent_service.reconcile_late_official_results())

        self.assertEqual(run.status, "failed")
        self.assertEqual(shot.externalReconciliationState, "failed")

    def test_stop_reconciliation_rechecks_super_admin_after_a_session_change(self):
        run, shot = self.make_reconciling_run("run-stop-revoked")
        store = app_config.get_state_store()
        original = agent_service.stop_reconciling_run

        def revoke(*args, **kwargs):
            store.update_user_metadata(self.super_admin.id, increments=["tokenVersion"])
            return original(*args, **kwargs)

        with patch.object(agent_service, "stop_reconciling_run", revoke):
            response = self.client.post(
                f"/admin/agent/runs/{run.id}/stop-reconciliation",
                headers=self.auth_headers(self.super_admin.email),
            )
        self.assertEqual(response.status_code, 401, response.text)
        self.assertEqual((run.status, shot.status), ("reconciling", "reconciling"))
        self.assertEqual(store.get_agent_run(run.id)["status"], "reconciling")

    def test_stop_reconciliation_cannot_replace_committed_late_delivery(self):
        run, shot = self.make_reconciling_run("run-stop-delivered")
        store = app_config.get_state_store()
        result = "/api/outputs/run-stop-delivered/delivered.mp4"
        store.upsert_agent_run({
            **store.get_agent_run(run.id), "status": "completed", "stage": "completed", "finalVideoUrl": result,
        })
        store.upsert_shot({**store.get_shot(shot.id), "status": "completed", "videoUrl": result})
        response = self.client.post(
            f"/admin/agent/runs/{run.id}/stop-reconciliation", headers=self.auth_headers(self.super_admin.email),
        )
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(store.get_agent_run(run.id)["finalVideoUrl"], result)
        self.assertEqual(store.get_shot(shot.id)["videoUrl"], result)

    def test_failed_stop_rolls_back_polling_state_and_does_not_publish(self):
        run, shot = self.make_reconciling_run("run-stop-fault")
        store = app_config.get_state_store()
        path = f"/admin/agent/runs/{run.id}/stop-reconciliation"
        headers = self.auth_headers(self.super_admin.email)
        with (
            patch.object(store, "upsert_shot", side_effect=sqlite3.OperationalError("synthetic rollback")),
            patch.object(agent_service, "publish_run_event") as published,
        ):
            client = TestClient(main.app, raise_server_exceptions=False)
            self.addCleanup(client.close)
            response = client.post(path, headers=headers)
        self.assertEqual((run.status, shot.status), ("reconciling", "reconciling"))
        self.assertEqual(store.get_agent_run(run.id)["status"], "reconciling")
        self.assertEqual(store.get_shot(shot.id)["externalReconciliationState"], "pending")
        published.assert_not_called()
        self.assertEqual(response.status_code, 503, response.text)
        self.assertEqual(self.client.post(path, headers=headers).status_code, 200)

    def test_stop_reconciliation_endpoint_requires_super_admin_and_stops_run(self):
        run, shot = self.make_reconciling_run("run-manual-stop")

        unauth = self.client.post(f"/admin/agent/runs/{run.id}/stop-reconciliation")
        self.assertEqual(unauth.status_code, 401)
        forbidden_admin = self.client.post(
            f"/admin/agent/runs/{run.id}/stop-reconciliation",
            headers=self.auth_headers(self.admin.email),
        )
        self.assertEqual(forbidden_admin.status_code, 403)
        missing = self.client.post(
            "/admin/agent/runs/nonexistent/stop-reconciliation",
            headers=self.auth_headers(self.super_admin.email),
        )
        self.assertEqual(missing.status_code, 404)

        stopped = self.client.post(
            f"/admin/agent/runs/{run.id}/stop-reconciliation",
            headers=self.auth_headers(self.super_admin.email),
        )
        self.assertEqual(stopped.status_code, 200, stopped.text)
        self.assertEqual(stopped.json()["status"], "failed")
        self.assertEqual(shot.status, "failed")
        self.assertEqual(shot.externalReconciliationState, "expired")

        conflict = self.client.post(
            f"/admin/agent/runs/{run.id}/stop-reconciliation",
            headers=self.auth_headers(self.super_admin.email),
        )
        self.assertEqual(conflict.status_code, 409)


if __name__ == "__main__":
    unittest.main()
