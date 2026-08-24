import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from pydantic import ValidationError

from backend import agent_service, app_config, main, runtime_state
from backend.generation_scheduler import (
    GenerationAccount,
    GenerationScheduler,
    QueueCapacityError,
)


class SingleClipFlowTest(unittest.IsolatedAsyncioTestCase):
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
        runtime_state.task_queue = asyncio.Queue()
        self.scheduler = GenerationScheduler(
            accounts=[GenerationAccount(id="test-account", max_concurrency=1)],
            executor=main.execute_generation_task,
            failure_handler=main.handle_generation_failure,
            retry_predicate=main.is_retryable_generation_error,
            max_pending=100,
            max_attempts=2,
            retry_base_seconds=0.01,
        )
        self.scheduler_patch = patch.object(agent_service, "generation_scheduler", self.scheduler)
        self.scheduler_patch.start()
        self.user = main.UserRecord(
            id="single-user",
            name="单片用户",
            email="single@example.com",
            passwordHash="not-used",
            creditBalance=200,
            createdAt=main.time.time(),
        )
        main.save_users({self.user.email: self.user})

    async def asyncTearDown(self):
        await self.scheduler.stop()
        self.scheduler_patch.stop()
        for item in reversed(self.patches):
            item.stop()
        app_config._state_store_cache = None
        app_config._migrated_store_paths.clear()
        self.temp_dir.cleanup()

    def payload(self, **updates):
        values = {
            "creationMode": "single",
            "idea": "参考图人物向前走，镜头缓慢跟随。",
            "duration": 5,
            "style": "电影感",
            "ratio": "16:9",
            "jimengModel": "seedance2.0mini",
        }
        values.update(updates)
        return main.AgentCreatePayload(**values)

    def test_request_contract_only_accepts_single_clip_fields(self):
        self.assertEqual(self.payload().creationMode, "single")
        with self.assertRaises(ValidationError):
            main.AgentCreatePayload(creationMode="multi", idea="不支持的多段任务", duration=30)
        with self.assertRaises(ValidationError):
            main.AgentCreatePayload(idea="旧分段字段", duration=5, segmentDuration=5)
        with self.assertRaises(ValidationError):
            main.AgentCreatePayload(idea="时长越界", duration=31)
        with self.assertRaises(ValidationError):
            main.AgentCreatePayload(idea="非法任务类型", taskType="not-a-task")

    async def test_mini_reference_submission_charges_once_and_is_idempotent(self):
        reference = main.UploadedReference(
            id="ref-1",
            userId=self.user.id,
            name="person.jpg",
            path=str(self.data_dir / "person.jpg"),
        )
        Path(reference.path).write_bytes(b"reference")
        main.uploaded_references[reference.id] = reference
        payload = self.payload(
            idea="让 @人物 向前走，镜头缓慢跟随。",
            imageIds=[reference.id],
            imageNames=[reference.name],
            imageRoles=["人物"],
        )
        queued = []

        async def accept(tasks, before_enqueue=None):
            if before_enqueue:
                before_enqueue()
            queued.extend(tasks)
            return len(queued)

        with patch.object(self.scheduler, "submit_many", AsyncMock(side_effect=accept)):
            created = await main.create_agent_run(payload, self.user, "mini-reference-1")
            duplicate = await main.create_agent_run(payload, self.user, "mini-reference-1")

        self.assertEqual(created.id, duplicate.id)
        self.assertEqual(created.creationMode, "single")
        self.assertEqual(created.jimengModel, "seedance2.0mini")
        self.assertEqual(created.creditCost, 30)
        self.assertEqual(len(created.scenes), 1)
        self.assertIn("人物@image_file_1", created.scenes[0].prompt)
        self.assertEqual(len(queued), 1)
        self.assertEqual(main.get_state_store().get_user(user_id=self.user.id)["creditBalance"], 170)
        self.assertEqual(len(main.get_state_store().list_credit_transactions(run_id=created.id)), 1)

    async def test_full_queue_rejects_before_charging(self):
        with patch.object(
            self.scheduler,
            "submit_many",
            AsyncMock(side_effect=QueueCapacityError("full")),
        ):
            with self.assertRaises(HTTPException) as caught:
                await main.create_agent_run(self.payload(jimengModel="seedance2.0fast"), self.user, "full-1")

        self.assertEqual(caught.exception.status_code, 503)
        self.assertEqual(main.get_state_store().get_user(user_id=self.user.id)["creditBalance"], 200)
        self.assertEqual(main.get_state_store().list_agent_runs(user_id=self.user.id), [])

    async def test_single_completed_scene_is_delivered_without_compilation(self):
        scene = main.AgentRunScene(
            id="run-complete-scene-1",
            number="01",
            time="0:00 - 0:05",
            title="单片视频",
            prompt="test",
            duration=5,
            status="completed",
            progress=100,
        )
        run = main.AgentRun(
            id="run-complete",
            userId=self.user.id,
            userEmail=self.user.email,
            idea="test",
            duration=5,
            style="写实",
            ratio="16:9",
            scenes=[scene],
            createdAt=main.time.time(),
            updatedAt=main.time.time(),
        )
        main.agent_runs[run.id] = run
        main.shots_db[scene.id] = main.Shot(
            id=scene.id,
            prompt="test",
            duration=5,
            status="completed",
            progress=100,
            videoUrl="/api/outputs/run-complete/video.mp4",
        )

        await main.finalize_single_run(run)

        self.assertEqual(run.status, "completed")
        self.assertEqual(run.finalVideoUrl, "/api/outputs/run-complete/video.mp4")

    def test_failed_charged_run_is_refunded_once(self):
        run = main.AgentRun(
            id="run-refund",
            userId=self.user.id,
            userEmail=self.user.email,
            status="failed",
            stage="failed",
            idea="test",
            duration=5,
            style="写实",
            ratio="16:9",
            creditCost=30,
            creditChargedAt=main.time.time(),
            createdAt=main.time.time(),
            updatedAt=main.time.time(),
        )
        main.persist_agent_run(run)

        main.maybe_refund_failed_run(run)
        main.maybe_refund_failed_run(run)

        self.assertEqual(run.creditRefund, 30)
        self.assertIsNotNone(run.creditRefundedAt)
        self.assertEqual(main.get_state_store().get_user(user_id=self.user.id)["creditBalance"], 230)
        refunds = main.get_state_store().list_credit_transactions(
            run_id=run.id,
            transaction_type="refund",
        )
        self.assertEqual(len(refunds), 1)

    def test_legacy_non_single_records_are_not_loaded_or_returned(self):
        main.get_state_store().upsert_agent_run({
            "id": "legacy-long",
            "userId": self.user.id,
            "userEmail": self.user.email,
            "creationMode": "long",
            "idea": "旧多段记录",
            "duration": 60,
            "style": "电影感",
            "ratio": "16:9",
            "createdAt": main.time.time(),
            "updatedAt": main.time.time(),
        })

        self.assertIsNone(main.load_agent_run_from_store("legacy-long"))
        self.assertEqual(main.get_my_agent_runs(current_user=self.user), [])


if __name__ == "__main__":
    unittest.main()
