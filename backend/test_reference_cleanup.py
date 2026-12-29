import io
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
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

    def test_cleanup_waits_for_the_generation_commit_before_deciding_ownership(self):
        # A run can be admitted while the sweeper is waiting for a write
        # lock. A previously computed list of orphans is already stale.
        path = self.add_reference("ref-in-flight", age_seconds=TEN_DAYS)
        write_attempt = threading.Event()
        connect = self.store._connect

        def traced_connect():
            connection = connect()
            connection.set_trace_callback(
                lambda sql: write_attempt.set() if sql.startswith("BEGIN IMMEDIATE") else None
            )
            return connection

        with ThreadPoolExecutor(1) as pool, self.store.transaction() as connection:
            self.store.upsert_agent_run({
                "id": "run-arriving", "userId": self.user.id, "userEmail": self.user.email,
                "status": "queued", "imageIds": ["ref-in-flight"],
            }, connection=connection)
            with patch.object(self.store, "_connect", side_effect=traced_connect):
                sweep = pool.submit(agent_service.cleanup_orphaned_references, user_id=self.user.id)
                self.assertTrue(write_attempt.wait(3))
        self.assertEqual(sweep.result(), 0)
        self.assertTrue(path.is_file())
        self.assertEqual(self.store.get_uploaded_reference("ref-in-flight")["userId"], self.user.id)

    def test_cleanup_never_unlinks_another_owners_file_from_a_stale_record(self):
        other = app_config.UPLOADS_DIR / "other-owner" / "other.png"
        other.parent.mkdir(parents=True)
        other.write_bytes(PNG_BYTES)
        self.store.upsert_uploaded_reference({
            "id": "ref-wrong-path", "userId": self.user.id, "name": other.name, "path": str(other),
            "createdAt": time.time() - TEN_DAYS,
        })
        agent_service.cleanup_orphaned_references(user_id=self.user.id)
        self.assertEqual(other.read_bytes(), PNG_BYTES)

    def test_cleanup_batches_metadata_deletes_and_preserves_recent_drafts(self):
        old = [self.add_reference(f"ref-batch-{n}", age_seconds=TEN_DAYS) for n in range(24)]
        draft = self.add_reference("ref-new")
        with patch.object(self.store, "_connect", wraps=self.store._connect) as connect:
            self.assertEqual(agent_service.cleanup_orphaned_references(user_id=self.user.id), 24)
        self.assertLessEqual(connect.call_count, 2)
        self.assertTrue(draft.exists())
        self.assertFalse(any(path.exists() for path in old))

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

    def add_plan(self, action_id, status, shots):
        self.store.create_studio_action(
            action_id=action_id, user_id=self.user.id, conversation_id="conv-plan",
            kind="generation_plan", status=status, payload={"shots": shots},
        )

    async def test_materials_used_by_tasks_or_unfinished_plans_do_not_count(self):
        self.add_reference("ref-used-a", age_seconds=TEN_DAYS)
        self.add_reference("ref-used-b", age_seconds=TEN_DAYS)
        self.add_reference("ref-planned", age_seconds=0)
        self.add_run_referencing("run-keeps-refs", ["ref-used-a", "ref-used-b"])
        self.add_plan("act-waiting", "pending", [{"request": {"imageIds": ["ref-planned"]}}])

        with patch.object(agent_routes, "MAX_UPLOADS_PER_USER", 1):
            response = await self.upload_png()

        self.assertEqual(
            {record["id"] for record in self.store.list_uploaded_references()},
            {"ref-used-a", "ref-used-b", "ref-planned", response.id},
        )

    async def test_unused_drafts_fill_the_count_cap(self):
        self.add_reference("ref-draft-a", age_seconds=0)
        self.add_reference("ref-draft-b", age_seconds=0)
        # A plan that ended no longer keeps its uploads in use.
        self.add_plan("act-ended", "dismissed", [{"request": {"imageIds": ["ref-draft-b"]}}])

        with patch.object(agent_routes, "MAX_UPLOADS_PER_USER", 2):
            with self.assertRaises(HTTPException) as caught:
                await self.upload_png()

        self.assertEqual(caught.exception.status_code, 429)
        detail = str(caught.exception.detail)
        self.assertIn("还没用到任务里的参考素材已达上限（最多 2 个）", detail)
        self.assertIn("已用在任务里的素材不占这个名额", detail)
        self.assertIn("24 小时", detail)
        # Fresh drafts survive the auto-cleanup attempt.
        self.assertEqual(len(self.store.list_uploaded_references()), 2)

    async def test_same_file_reuses_the_earlier_upload(self):
        first = await self.upload_png("first.png")
        with self.store.transaction() as connection:
            connection.execute(
                "UPDATE uploaded_references SET created_at = ? WHERE id = ?", (time.time() - TEN_DAYS, first.id),
            )

        with patch.object(agent_routes, "MAX_UPLOADS_PER_USER", 1):
            second = await self.upload_png("again.png")

        self.assertEqual(second.id, first.id)
        records = self.store.list_uploaded_references()
        self.assertEqual([record["id"] for record in records], [first.id])
        # Reusing refreshes the upload time, so the sweep treats it as a fresh draft.
        self.assertGreater(records[0]["createdAt"], time.time() - 60)
        self.assertEqual(agent_service.cleanup_orphaned_references(), 0)
        self.assertEqual(len(list((app_config.UPLOADS_DIR / self.user.id).iterdir())), 1)

        different = await self.upload_png_bytes(PNG_BYTES + b"-other")
        self.assertNotEqual(different.id, first.id)

    async def upload_png_bytes(self, data):
        return await upload_agent_reference(
            image=UploadFile(filename="other.png", file=io.BytesIO(data)), current_user=self.user,
        )

    def test_generated_references_skip_the_grace_only_on_request(self):
        self.add_reference("ref-generated-old-plan")
        self.add_reference("ref-generated-live-plan")
        self.add_reference("ref-fresh-draft")
        with self.store.transaction() as connection:
            connection.execute(
                "UPDATE uploaded_references SET upload_scope = 'studio-generated' WHERE id LIKE 'ref-generated-%'"
            )
        self.add_plan("act-replaced", "superseded", [{"generatedReferenceId": "ref-generated-old-plan"}])
        self.add_plan("act-live", "partial", [{"generatedReferenceId": "ref-generated-live-plan"}])

        self.assertEqual(agent_service.cleanup_orphaned_references(user_id=self.user.id), 0)
        removed = agent_service.cleanup_orphaned_references(user_id=self.user.id, generated_without_grace=True)

        self.assertEqual(removed, 1)
        self.assertEqual(
            {record["id"] for record in self.store.list_uploaded_references()},
            {"ref-generated-live-plan", "ref-fresh-draft"},
        )

    def test_generated_references_are_not_capped_by_count(self):
        for index in range(3):
            self.add_reference(f"ref-draft-{index}")
        staged = self.data_dir / "staged.png"
        staged.write_bytes(PNG_BYTES)
        payload = {
            "id": "ref-generated", "userId": self.user.id, "name": "设定图.png",
            "path": str(app_config.UPLOADS_DIR / self.user.id / "ref-generated.png"),
            "mediaType": "image", "sizeBytes": len(PNG_BYTES), "contentSha256": "generated",
            "uploadKey": "ref-generated", "uploadScope": "studio-generated",
        }

        record = self.store.accept_uploaded_reference(payload, staged_path=staged, count_limit=None, total_limit=10_000)

        self.assertEqual(record["id"], "ref-generated")
        self.assertEqual(len(self.store.list_uploaded_references()), 4)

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
