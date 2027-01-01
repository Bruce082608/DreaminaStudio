import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend import agent_service, app_config, main, runtime_state, video_service
from backend.schemas import AgentRun, AgentRunScene, Shot, UserRecord


class AdminAndCachePerformanceTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.data_dir = Path(self.temp_dir.name)
        self.patches = [
            patch.object(app_config, "DATA_DIR", self.data_dir),
            patch.object(app_config, "DATABASE_URL", ""),
            patch.object(app_config, "USERS_FILE", self.data_dir / "users.json"),
            patch.object(app_config, "SETTINGS_FILE", self.data_dir / "agent_settings.json"),
            patch.object(app_config, "TRANSACTIONS_FILE", self.data_dir / "credit_transactions.json"),
            patch.object(app_config, "UPLOADS_DIR", self.data_dir / "uploads"),
            patch.object(app_config, "OUTPUTS_DIR", self.data_dir / "outputs"),
            patch.object(app_config, "_state_store_cache", None),
            patch.object(app_config, "_migrated_store_paths", set()),
        ]
        for active_patch in self.patches:
            active_patch.start()
            self.addCleanup(active_patch.stop)

        runtime_state.agent_runs.clear()
        runtime_state.shots_db.clear()
        runtime_state.agent_run_idempotency.clear()
        runtime_state.uploaded_references.clear()
        self.addCleanup(runtime_state.agent_runs.clear)
        self.addCleanup(runtime_state.shots_db.clear)
        self.addCleanup(runtime_state.agent_run_idempotency.clear)

        self.store = app_config.get_state_store()
        self.client = TestClient(main.app)
        self.addCleanup(self.client.close)

        now = time.time()
        self.super_admin = UserRecord(
            id="sa-1",
            name="Super Admin",
            email="sa@example.com",
            passwordHash="unused",
            role="super_admin",
            creditBalance=500,
            createdAt=now - 86400 * 10,
            lastLoginAt=now - 60,
            lastActiveAt=now - 30,
        )
        self.admin = UserRecord(
            id="admin-1",
            name="Admin",
            email="admin@example.com",
            passwordHash="unused",
            role="admin",
            creditBalance=200,
            createdAt=now - 86400 * 5,
            lastLoginAt=now - 86400 * 20,
            lastActiveAt=now - 120,
        )
        self.member = UserRecord(
            id="member-1",
            name="Member",
            email="member@example.com",
            passwordHash="unused",
            role="user",
            status="disabled",
            creditBalance=50,
            createdAt=now - 86400 * 30,
            lastLoginAt=now - 86400 * 40,
            lastActiveAt=now - 86400 * 40,
        )
        for user in (self.super_admin, self.admin, self.member):
            self.store.upsert_user(user.model_dump())

    def headers(self, email: str) -> dict:
        return {"Authorization": f"Bearer {main.create_auth_token(email)}"}

    def _seed_run(self, index: int, *, status: str = "completed", user: UserRecord | None = None, connection=None) -> AgentRun:
        owner = user or self.member
        run_id = f"run-{index}"
        scene = AgentRunScene(
            id=f"{run_id}-scene-1",
            number="01",
            time="00:00",
            title=f"Shot {index}",
            prompt=f"prompt {index}",
            duration=5,
            status=status,
            mediaType="video",
            videoUrl=f"/api/outputs/{run_id}.mp4" if status == "completed" else None,
        )
        now = 1_760_000_000 + index
        run = AgentRun(
            id=run_id,
            userId=owner.id,
            userEmail=owner.email,
            status=status,
            stage=status,
            creationMode="single",
            taskType="text2video",
            idea=f"idea {index}",
            duration=5,
            style="电影感",
            ratio="16:9",
            createdAt=now,
            updatedAt=now,
            idempotencyKey=f"key-{index}",
            scenes=[scene],
            finalVideoUrl=scene.videoUrl,
        )
        self.store.upsert_agent_run(agent_service.agent_run_storage_payload(run), connection=connection)
        self.store.upsert_shot(
            {"id": scene.id, "runId": run_id, "prompt": scene.prompt, "status": status, "videoUrl": scene.videoUrl},
            connection=connection,
        )
        return run

    def test_admin_agent_runs_avoids_n_plus_1_and_cache_pollution(self):
        with self.store.transaction() as connection:
            for index in range(30):
                self._seed_run(index, connection=connection)

        runtime_state.agent_runs.clear()
        runtime_state.shots_db.clear()
        runtime_state.agent_run_idempotency.clear()

        connections = []
        original_connect = self.store._connect

        def traced_connect():
            conn = original_connect()
            connections.append(conn)
            return conn

        with patch.object(self.store, "_connect", side_effect=traced_connect):
            response = self.client.get(
                "/admin/agent/runs?limit=30",
                headers=self.headers(self.super_admin.email),
            )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(len(body), 30)
        # Auth lookup + list_agent_runs + batch list_shots_for_runs (far below N+1=60+)
        self.assertLessEqual(len(connections), 5)
        self.assertEqual(runtime_state.agent_runs, {})
        self.assertEqual(runtime_state.shots_db, {})

    def test_admin_filters_search_and_paging_cover_old_runs_and_tied_timestamps(self):
        with self.store.transaction() as connection:
            image = self._seed_run(0, connection=connection)
            image.mediaType, image.taskType, image.generateNum = "image", "text2image", 4
            image.imageRoles = ["老街_%"]
            self.store.upsert_agent_run(agent_service.agent_run_storage_payload(image), connection=connection)
            self._seed_run(1, status="cancelled", connection=connection)
            self._seed_run(2, status="reconciling", connection=connection)
            self._seed_run(3, status="queued", connection=connection)
            self._seed_run(4, status="generating", connection=connection)
            for number in range(5, 508):
                self._seed_run(number, connection=connection)
            connection.execute("UPDATE agent_runs SET created_at=1800000000 WHERE id IN ('run-506', 'run-507')")
        headers = self.headers(self.super_admin.email)

        def ids(**params):
            response = self.client.get("/admin/agent/runs", params=params, headers=headers)
            self.assertEqual(response.status_code, 200, response.text[:200])
            return [item["id"] for item in response.json()]

        self.assertEqual(ids(limit=1), ["run-507"])
        self.assertEqual(ids(limit=2, before="run-507"), ["run-506", "run-505"])
        self.assertEqual(ids(status="cancelled"), ["run-1"])
        self.assertEqual(ids(status="active"), ["run-4", "run-3", "run-2"])
        self.assertEqual(ids(q="老街_%"), ["run-0"])
        self.assertEqual(ids(q="IDEA 0"), ["run-0"])
        self.assertEqual(ids(q="idea 0", user_id=self.admin.id), [])
        self.assertEqual(ids(q="Member", status="queued"), ["run-3"])
        stats = self.client.get("/admin/stats", headers=headers).json()
        self.assertEqual(stats["imageAgentRuns"], 1)
        self.assertEqual(stats["videoAgentRuns"], 507)
        self.assertEqual(stats["agentRuns"], 508)
        self.assertEqual(self.client.get("/admin/agent/runs?q=Member", headers=self.headers(self.admin.email)).status_code, 403)

    def test_admin_stats_and_agent_status_aggregate_from_sqlite_accurately(self):
        now = time.time()
        with self.store.transaction() as connection:
            self.store.append_credit_transaction(
                {
                    "id": "tx-recharge-1",
                    "userId": self.member.id,
                    "userEmail": self.member.email,
                    "type": "recharge",
                    "amount": 100,
                    "balanceAfter": 150,
                    "priceCny": 12.5,
                    "createdAt": now - 10,
                },
                connection=connection,
            )
            self.store.append_credit_transaction(
                {
                    "id": "tx-consume-1",
                    "userId": self.member.id,
                    "userEmail": self.member.email,
                    "type": "consume",
                    "amount": -20,
                    "balanceAfter": 130,
                    "priceCny": 99.0,
                    "createdAt": now - 5,
                },
                connection=connection,
            )
            for idx in range(10):
                status = "failed" if idx < 2 else ("generating" if idx == 2 else "completed")
                self._seed_run(idx, status=status, connection=connection)

        # Empty in-memory caches simulate a cold restart / evicted terminal cache.
        runtime_state.agent_runs.clear()
        runtime_state.shots_db.clear()

        stats_resp = self.client.get("/admin/stats", headers=self.headers(self.super_admin.email))
        self.assertEqual(stats_resp.status_code, 200, stats_resp.text)
        stats = stats_resp.json()
        self.assertEqual(stats["totalUsers"], 3)
        self.assertEqual(stats["activeUsers"], 2)
        self.assertEqual(stats["adminUsers"], 2)
        self.assertEqual(stats["recentLogins"], 1)
        self.assertEqual(stats["recentActiveUsers"], 2)
        self.assertEqual(stats["userCreditBalance"], 750)
        self.assertEqual(stats["rechargeRevenueCny"], 12.5)
        self.assertEqual(stats["agentRuns"], 10)
        self.assertEqual(stats["activeAgentRuns"], 1)
        self.assertEqual(stats["failedAgentRuns"], 2)
        self.assertEqual(stats["generatedShots"], 10)

        sa_status = self.client.get("/admin/agent/status", headers=self.headers(self.super_admin.email))
        self.assertEqual(sa_status.status_code, 200, sa_status.text)
        sa_body = sa_status.json()
        self.assertEqual(sa_body["runningRuns"], 1)
        self.assertEqual(sa_body["failedRuns"], 2)
        self.assertEqual(len(sa_body["recentRuns"]), 8)

        admin_status = self.client.get("/admin/agent/status", headers=self.headers(self.admin.email))
        self.assertEqual(admin_status.status_code, 200, admin_status.text)
        self.assertEqual(admin_status.json()["recentRuns"], [])

    def test_evict_terminal_run_cache_bounds_memory_and_preserves_active_runs(self):
        with self.store.transaction() as connection:
            active_run = self._seed_run(100, status="generating", connection=connection)
            protected_run = self._seed_run(101, status="completed", connection=connection)
            terminal_runs = [
                self._seed_run(idx, status="completed", connection=connection)
                for idx in range(8)
            ]

        for run in [active_run, protected_run, *terminal_runs]:
            runtime_state.agent_runs[run.id] = run
            runtime_state.shots_db[run.scenes[0].id] = Shot(id=run.scenes[0].id, prompt="p", status=run.status)
            runtime_state.agent_run_idempotency[run.userId, run.idempotencyKey] = run.id

        with (
            patch.object(runtime_state, "MAX_CACHED_TERMINAL_RUNS", 3),
            patch.object(runtime_state, "MAX_CACHED_IDEMPOTENCY_KEYS", 5),
        ):
            evicted = runtime_state.evict_terminal_run_cache(protected_run_ids={protected_run.id})

        self.assertEqual(evicted, 5)
        self.assertIn(active_run.id, runtime_state.agent_runs)
        self.assertIn(protected_run.id, runtime_state.agent_runs)
        for evicted_run in terminal_runs[:5]:
            self.assertNotIn(evicted_run.id, runtime_state.agent_runs)
            self.assertNotIn(evicted_run.scenes[0].id, runtime_state.shots_db)
            self.assertNotIn((evicted_run.userId, evicted_run.idempotencyKey), runtime_state.agent_run_idempotency)
        for kept_run in terminal_runs[5:]:
            self.assertIn(kept_run.id, runtime_state.agent_runs)

        # Deleting a cached terminal run must also remove its idempotency entry.
        target = terminal_runs[-1]
        with self.assertRaises(HTTPException) as denied:
            video_service.delete_run(target.id, self.member)
        self.assertEqual(denied.exception.status_code, 401)  # This user is disabled.
        self.assertIn(target.id, runtime_state.agent_runs)
        video_service.delete_run(target.id, self.super_admin)
        self.assertNotIn((target.userId, target.idempotencyKey), runtime_state.agent_run_idempotency)


if __name__ == "__main__":
    unittest.main()
