import io
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException, UploadFile

from backend import agent_service, app_config, main
from backend.routes import agent_routes
from backend.routes.agent_routes import delete_agent_run_record, upload_agent_reference

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"orphan-cleanup-test"
TEN_DAYS = 10 * 24 * 3600


class ReferenceCleanupTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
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
            id="cleanup-user",
            name="清理用户",
            email="cleanup@example.com",
            passwordHash="not-used",
            creditBalance=100,
            createdAt=time.time(),
        )
        main.save_users({self.user.email: self.user})
        self.store = main.get_state_store()

    async def asyncTearDown(self):
        for item in reversed(self.patches):
            item.stop()
        app_config._state_store_cache = None
        app_config._migrated_store_paths.clear()
        self.temp_dir.cleanup()

    def add_reference(self, reference_id, *, user_id=None, age_seconds=0.0):
        owner_id = user_id or self.user.id
        material_dir = app_config.UPLOADS_DIR / owner_id
        material_dir.mkdir(parents=True, exist_ok=True)
        material_path = material_dir / f"{reference_id}.png"
        material_path.write_bytes(PNG_BYTES)
        self.store.upsert_uploaded_reference({
            "id": reference_id,
            "userId": owner_id,
            "name": f"{reference_id}.png",
            "path": str(material_path),
            "mediaType": "image",
            "createdAt": time.time() - age_seconds,
        })
        main.uploaded_references[reference_id] = main.UploadedReference(
            id=reference_id,
            userId=owner_id,
            name=f"{reference_id}.png",
            path=str(material_path),
            mediaType="image",
        )
        return material_path

    def add_run_referencing(self, run_id, image_ids):
        self.store.upsert_agent_run({
            "id": run_id,
            "userId": self.user.id,
            "userEmail": self.user.email,
            "creationMode": "single",
            "idea": "引用素材的任务",
            "duration": 5,
            "style": "写实",
            "ratio": "16:9",
            "imageIds": list(image_ids),
            "status": "completed",
            "stage": "completed",
            "createdAt": time.time(),
            "updatedAt": time.time(),
        })

    def upload_png(self, filename="fresh.png"):
        return upload_agent_reference(
            image=UploadFile(filename=filename, file=io.BytesIO(PNG_BYTES)),
            current_user=self.user,
        )

    def test_referenced_id_query_collects_all_media_slots(self):
        self.store.upsert_agent_run({
            "id": "run-multi",
            "userId": self.user.id,
            "userEmail": self.user.email,
            "creationMode": "single",
            "imageIds": ["ref-img"],
            "videoIds": ["ref-vid"],
            "audioIds": ["ref-aud"],
            "createdAt": time.time(),
            "updatedAt": time.time(),
        })
        self.store.upsert_agent_run({
            "id": "legacy-run",
            "userId": self.user.id,
            "userEmail": self.user.email,
            "creationMode": "long",
            "createdAt": time.time(),
            "updatedAt": time.time(),
        })

        self.assertEqual(
            self.store.list_referenced_upload_ids(),
            {"ref-img", "ref-vid", "ref-aud"},
        )

    def test_cleanup_removes_only_old_orphans(self):
        orphan_path = self.add_reference("ref-old-orphan", age_seconds=TEN_DAYS)
        kept_path = self.add_reference("ref-referenced", age_seconds=TEN_DAYS)
        fresh_path = self.add_reference("ref-fresh-orphan", age_seconds=0)
        self.add_run_referencing("run-keeper", ["ref-referenced"])

        removed = agent_service.cleanup_orphaned_references()

        self.assertEqual(removed, 1)
        self.assertFalse(orphan_path.exists())
        self.assertTrue(kept_path.exists())
        self.assertTrue(fresh_path.exists())
        remaining = {record["id"] for record in self.store.list_uploaded_references()}
        self.assertEqual(remaining, {"ref-referenced", "ref-fresh-orphan"})
        self.assertNotIn("ref-old-orphan", main.uploaded_references)
        self.assertIn("ref-referenced", main.uploaded_references)

    def test_cleanup_scoped_to_one_user(self):
        other_user = main.UserRecord(
            id="other-user",
            name="另一个用户",
            email="other@example.com",
            passwordHash="not-used",
            creditBalance=0,
            createdAt=time.time(),
        )
        main.save_users({self.user.email: self.user, other_user.email: other_user})
        self.add_reference("ref-mine", age_seconds=TEN_DAYS)
        self.add_reference("ref-theirs", user_id="other-user", age_seconds=TEN_DAYS)

        removed = agent_service.cleanup_orphaned_references(user_id=self.user.id)

        self.assertEqual(removed, 1)
        remaining = {record["id"] for record in self.store.list_uploaded_references()}
        self.assertEqual(remaining, {"ref-theirs"})

    async def test_upload_auto_cleans_orphans_when_count_cap_reached(self):
        self.add_reference("ref-orphan-a", age_seconds=TEN_DAYS)
        self.add_reference("ref-orphan-b", age_seconds=TEN_DAYS)

        with patch.object(agent_routes, "MAX_UPLOADS_PER_USER", 2):
            response = await self.upload_png()

        self.assertEqual(response.mediaType, "image")
        remaining = {record["id"] for record in self.store.list_uploaded_references()}
        self.assertEqual(remaining, {response.id})
        self.assertEqual(len(main.uploaded_references), 1)

    async def test_upload_guides_user_to_delete_history_when_cap_exhausted(self):
        self.add_reference("ref-used-a", age_seconds=TEN_DAYS)
        self.add_reference("ref-used-b", age_seconds=TEN_DAYS)
        self.add_run_referencing("run-keeps-refs", ["ref-used-a", "ref-used-b"])

        with patch.object(agent_routes, "MAX_UPLOADS_PER_USER", 2):
            with self.assertRaises(HTTPException) as caught:
                await self.upload_png()

        self.assertEqual(caught.exception.status_code, 429)
        self.assertIn("已达账号上限", str(caught.exception.detail))
        self.assertIn("手动删除不再需要的历史记录", str(caught.exception.detail))
        # Both referenced materials survive the auto-cleanup attempt.
        self.assertEqual(len(self.store.list_uploaded_references()), 2)

    async def test_run_deletion_immediately_frees_orphaned_materials(self):
        material_path = self.add_reference("ref-only-used-by-run", age_seconds=TEN_DAYS)
        self.add_run_referencing("run-to-delete", ["ref-only-used-by-run"])
        main.agent_runs["run-to-delete"] = main.AgentRun(
            id="run-to-delete",
            userId=self.user.id,
            userEmail=self.user.email,
            idea="待删除",
            duration=5,
            style="写实",
            ratio="16:9",
            status="completed",
            stage="completed",
            imageIds=["ref-only-used-by-run"],
            createdAt=time.time(),
            updatedAt=time.time(),
        )

        result = delete_agent_run_record("run-to-delete", current_user=self.user)

        self.assertIsNone(result)
        self.assertFalse(material_path.exists())
        self.assertEqual(self.store.list_uploaded_references(), [])


if __name__ == "__main__":
    unittest.main()
