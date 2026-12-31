import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

from backend import agent_service, app_config, main
from backend.routes.agent_routes import delete_agent_run_record


class AgentRunDeletionTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.temp_dir.name)
        self.patches = [
            patch.object(app_config, "DATA_DIR", self.data_dir),
            patch.object(app_config, "USERS_FILE", self.data_dir / "users.json"),
            patch.object(app_config, "SETTINGS_FILE", self.data_dir / "agent_settings.json"),
            patch.object(app_config, "TRANSACTIONS_FILE", self.data_dir / "credit_transactions.json"),
            patch.object(app_config, "UPLOADS_DIR", self.data_dir / "uploads"),
            patch.object(app_config, "OUTPUTS_DIR", self.data_dir / "outputs"),
        ]
        for item in self.patches:
            item.start()
        app_config._state_store_cache = None
        app_config._migrated_store_paths.clear()
        main.agent_runs.clear()
        main.agent_run_idempotency.clear()
        main.shots_db.clear()
        main.uploaded_references.clear()
        self.user = main.UserRecord(
            id="delete-user",
            name="删除用户",
            email="delete@example.com",
            passwordHash="not-used",
            creditBalance=100,
            createdAt=time.time(),
        )
        self.other = self.user.model_copy(update={"id": "someone-else", "email": "other@example.test"})
        main.save_users({self.user.email: self.user, self.other.email: self.other})
        self.store = main.get_state_store()

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        app_config._state_store_cache = None
        app_config._migrated_store_paths.clear()
        self.temp_dir.cleanup()

    def make_run(self, run_id, *, status="completed", user_id=None):
        run = main.AgentRun(
            id=run_id,
            userId=user_id or self.user.id,
            userEmail=self.other.email if user_id == self.other.id else self.user.email,
            idea="待删除记录",
            duration=5,
            style="写实",
            ratio="9:16",
            status=status,
            stage=status,
            creditCost=30,
            creditChargedAt=time.time(),
            createdAt=time.time(),
            updatedAt=time.time(),
        )
        main.agent_runs[run.id] = run
        self.assertTrue(main.persist_agent_run(run))
        return run

    def attach_shot(self, run):
        scene = main.AgentRunScene(
            id=f"{run.id}-scene",
            number="01",
            time="0:00 - 0:05",
            title="单片视频",
            prompt="test",
            duration=5,
            status="completed",
            progress=100,
        )
        run.scenes = [scene]
        main.persist_agent_run(run)
        shot = main.Shot(
            id=scene.id,
            prompt="test",
            duration=5,
            status="completed",
            progress=100,
            videoUrl=f"/api/outputs/{run.id}/video.mp4",
        )
        main.shots_db[shot.id] = shot
        agent_service.persist_shot(shot, run.id)
        return scene, shot

    def write_output_file(self, run_id):
        output_dir = app_config.OUTPUTS_DIR / run_id
        output_dir.mkdir(parents=True, exist_ok=True)
        media = output_dir / "video.mp4"
        media.write_bytes(b"payload")
        return media

    def test_delete_own_terminal_run_removes_record_shots_and_files(self):
        run = self.make_run("run-delete-own")
        scene, shot = self.attach_shot(run)
        media = self.write_output_file(run.id)
        self.store.append_credit_transaction({
            "id": "txn-delete-charge",
            "userId": self.user.id,
            "userEmail": self.user.email,
            "type": "charge",
            "amount": -30,
            "balanceAfter": 70,
            "runId": run.id,
            "createdAt": time.time(),
        })

        result = delete_agent_run_record(run.id, current_user=self.user)

        self.assertIsNone(result)
        self.assertNotIn(run.id, main.agent_runs)
        self.assertNotIn(shot.id, main.shots_db)
        with self.assertRaises(Exception):
            self.store.get_agent_run(run.id)
        self.assertEqual(self.store.list_shots(run_id=run.id), [])
        self.assertFalse(media.exists())
        self.assertFalse((app_config.OUTPUTS_DIR / run.id).exists())
        # Billing audit trail must survive record deletion.
        self.assertEqual(len(self.store.list_credit_transactions(run_id=run.id)), 1)

    def test_delete_missing_run_returns_404(self):
        with self.assertRaises(HTTPException) as caught:
            delete_agent_run_record("run-ghost", current_user=self.user)
        self.assertEqual(caught.exception.status_code, 404)

    def test_delete_foreign_run_is_forbidden_for_members(self):
        self.make_run("run-foreign", user_id="someone-else")
        with self.assertRaises(HTTPException) as caught:
            delete_agent_run_record("run-foreign", current_user=self.user)
        self.assertEqual(caught.exception.status_code, 403)

    def test_ordinary_admin_cannot_delete_foreign_run(self):
        self.make_run("run-ordinary-admin-target", user_id="someone-else")
        admin = main.UserRecord(
            id="admin-user",
            name="管理员",
            email="admin@example.com",
            passwordHash="not-used",
            role="admin",
            creditBalance=0,
            createdAt=time.time(),
        )
        main.save_users({admin.email: admin})
        with self.assertRaises(HTTPException) as caught:
            delete_agent_run_record("run-ordinary-admin-target", current_user=admin)
        self.assertEqual(caught.exception.status_code, 403)

    def test_admin_can_delete_foreign_run(self):
        run = self.make_run("run-admin-target", user_id="someone-else")
        super_admin = main.UserRecord(
            id="super-admin-user",
            name="超级管理员",
            email="super-admin@example.com",
            passwordHash="not-used",
            role="super_admin",
            creditBalance=0,
            createdAt=time.time(),
        )
        main.save_users({super_admin.email: super_admin})
        self.assertEqual(self.store.get_agent_run(run.id)["userId"], self.other.id)
        result = delete_agent_run_record(run.id, current_user=super_admin)

        self.assertIsNone(result)
        with self.assertRaises(Exception):
            self.store.get_agent_run(run.id)

    def test_delete_active_run_is_rejected(self):
        for status in ("queued", "generating", "reconciling"):
            run_id = f"run-active-{status}"
            self.make_run(run_id, status=status)
            with self.assertRaises(HTTPException) as caught:
                delete_agent_run_record(run_id, current_user=self.user)
            self.assertEqual(caught.exception.status_code, 409)
            self.assertIsNotNone(self.store.get_agent_run(run_id))


if __name__ == "__main__":
    unittest.main()
