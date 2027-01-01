import inspect
import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from backend import agent_service, app_config, main, provider_health, run_retries, runtime_state
from backend.jimeng_cli import JimengCliComplianceConfirmationRequired, JimengCliGenerationFailed, JimengCliResult
from backend.schemas import AgentSettings
from backend.generation_scheduler import (
    GenerationAccount,
    GenerationScheduler,
    GenerationTask,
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
        # These tests exercise billing/idempotency, not CLI pool readiness;
        # the submission gate is covered by dedicated tests.
        self.pool_gate_patch = patch.object(
            agent_service,
            "assert_account_pool_supports_task_type",
            lambda task_type: None,
        )
        self.pool_gate_patch.start()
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
        self.pool_gate_patch.stop()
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
            main.AgentCreatePayload(idea="时长越界", duration=61)
        with self.assertRaises(ValidationError):
            main.AgentCreatePayload(idea="非法任务类型", taskType="not-a-task")
        for invalid in (-1, 1.5, True):
            with self.assertRaises(ValidationError):
                self.payload(maxCreditCost=invalid)

    async def test_cleanup_winning_after_file_validation_prevents_the_debit(self):
        store = main.get_state_store()
        directory = app_config.UPLOADS_DIR / self.user.id
        directory.mkdir(parents=True, exist_ok=True)
        reference = self.add_reference("swept", str(directory / "swept.png"))
        payload = self.payload(imageIds=[reference.id], imageNames=["swept.png"], imageRoles=["人物"])
        queue = []

        async def sweep_before_admission(tasks, before_enqueue):
            self.assertTrue(reference.contentSha256, "the image was checked outside the transaction")
            detached = store.detach_unused_uploads(user_id=self.user.id, cutoff=float("inf"))
            self.assertEqual([item["id"] for item in detached], [reference.id])
            # The cleanup transaction has won. The stale cache and the file
            # both still exist until the post-commit unlink finishes.
            self.assertIn(reference.id, main.uploaded_references)
            self.assertTrue(Path(reference.path).is_file())
            await before_enqueue()
            queue.extend(tasks)

        with patch.object(self.scheduler, "submit_many", side_effect=sweep_before_admission):
            with self.assertRaises(HTTPException) as stale:
                await main.create_agent_run(payload, self.user, "sweep-at-charge")
        self.assertEqual(stale.exception.status_code, 409)
        self.assertIn("素材", stale.exception.detail)
        self.assertEqual(store.get_user(user_id=self.user.id)["creditBalance"], 200)
        self.assertEqual(store.list_credit_transactions(user_id=self.user.id), [])
        self.assertEqual(store.list_agent_runs(user_id=self.user.id), [])
        self.assertEqual(queue, [])

    async def test_mini_reference_submission_charges_once_and_is_idempotent(self):
        reference = self.add_reference("ref-1", "person.jpg")
        payload = self.payload(
            idea="让 @人物 向前走，镜头缓慢跟随。",
            imageIds=[reference.id],
            imageNames=[reference.name],
            imageRoles=["人物"],
        )
        queued = []

        async def accept(tasks, before_enqueue=None):
            if before_enqueue:
                result = before_enqueue()
                if inspect.isawaitable(result):
                    await result
            queued.extend(tasks)
            return len(queued)

        with patch.object(self.scheduler, "submit_many", AsyncMock(side_effect=accept)):
            for maximum in (0, 29):
                with self.assertRaises(HTTPException) as raised:
                    await main.create_agent_run(payload.model_copy(update={"maxCreditCost": maximum}), self.user, "mini-reference-1")
                self.assertEqual(raised.exception.status_code, 409)
                self.assertEqual(raised.exception.headers["X-Required-Credits"], "30")
                self.assertEqual(main.get_state_store().get_user(user_id=self.user.id)["creditBalance"], 200)
                self.assertEqual(queued, [])
            created = await main.create_agent_run(payload.model_copy(update={"maxCreditCost": 30}), self.user, "mini-reference-1")
            # A replay must recover the charged run even if the quote differs.
            duplicate = await main.create_agent_run(payload.model_copy(update={"maxCreditCost": 0}), self.user, "mini-reference-1")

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

    async def test_more_than_twenty_generations_in_one_day_have_no_site_daily_cap(self):
        self.user.creditBalance = 1000
        main.save_users({self.user.email: self.user})

        async def accept(tasks, before_enqueue=None):
            if before_enqueue:
                result = before_enqueue()
                if inspect.isawaitable(result):
                    await result
            return 1

        with patch.object(self.scheduler, "submit_many", AsyncMock(side_effect=accept)):
            for index in range(25):
                await main.create_agent_run(self.payload(), self.user, f"no-daily-cap-{index}")
        self.assertEqual(len(main.get_state_store().list_agent_runs(user_id=self.user.id)), 25)
        self.assertEqual(main.get_state_store().get_user(user_id=self.user.id)["creditBalance"], 250)

    async def test_parallel_models_do_not_share_the_ordinary_user_active_limit(self):
        queued = []

        async def accept(tasks, before_enqueue=None):
            if before_enqueue:
                result = before_enqueue()
                if inspect.isawaitable(result):
                    await result
            queued.extend(tasks)
            return len(queued)

        # Enough credits for every model, with the ordinary quota deliberately full.
        self.user.creditBalance = 1000
        main.save_users({self.user.email: self.user})
        with patch.object(app_config, "MAX_ACTIVE_RUNS_PER_USER", 1), patch.object(
            self.scheduler, "submit_many", AsyncMock(side_effect=accept)
        ):
            for index, model in enumerate((
                "seedance2.0mini", "seedance2.0_vip",
                "jimeng-video-seedance-2.0-fast-vip", "seedance2.5",
            )):
                await main.create_agent_run(self.payload(jimengModel=model), self.user, f"parallel-{index}")
            # Four active parallel tasks cannot prevent ordinary work from entering.
            await main.create_agent_run(self.payload(jimengModel="seedance2.0fast"), self.user, "ordinary")
            # Nor can the active ordinary task prevent image/parallel work.
            await main.create_agent_run(self.payload(
                taskType="text2image", jimengModel="5.0Pro", resolution="2k",
            ), self.user, "image")
            await main.create_agent_run(self.payload(), self.user, "mini-after-ordinary")
            balance = main.get_state_store().get_user(user_id=self.user.id)["creditBalance"]
            with self.assertRaises(HTTPException) as caught:
                await main.create_agent_run(self.payload(jimengModel="seedance2.0"), self.user, "ordinary-full")
            self.assertEqual(caught.exception.status_code, 429)
            self.assertEqual(main.get_state_store().get_user(user_id=self.user.id)["creditBalance"], balance)

        self.assertEqual([task.bypass_queue for task in queued], [True] * 4 + [False, True, True])
        # Recovery should be inspected without dispatching actual CLI commands.
        with patch.object(self.scheduler, "availability_predicate", lambda account: False):
            await agent_service.resume_persistent_tasks()
            resumed = [scheduled.task for scheduled in self.scheduler._scheduled_tasks.values()]
            self.assertEqual({task.run_id: task.bypass_queue for task in resumed}, {
                task.run_id: task.bypass_queue for task in queued
            })
            await self.scheduler.stop()

    async def test_admins_bypass_per_user_active_limit_and_provider_concurrency_queues(self):
        queued = []

        async def accept(tasks, before_enqueue=None):
            if before_enqueue:
                result = before_enqueue()
                if inspect.isawaitable(result):
                    await result
            queued.extend(tasks)
            return len(queued)

        for idx, role in enumerate(("admin", "super_admin"), start=1):
            admin_user = main.UserRecord(
                id=f"admin-unlimited-{idx}",
                name=f"Admin {idx}",
                email=f"admin-unlimited-{idx}@example.com",
                passwordHash=main.hash_password("CorrectPassword123"),
                role=role,
                creditBalance=5000,
                createdAt=main.time.time(),
            )
            main.save_users({admin_user.email: admin_user})
            queued.clear()
            with (
                patch.object(app_config, "MAX_ACTIVE_RUNS_PER_USER", 1),
                patch.object(self.scheduler, "submit_many", AsyncMock(side_effect=accept)),
                patch("backend.video_service.assert_model_available"),
                patch("backend.video_service.assert_provider_ready"),
            ):
                # 4 ordinary serial tasks on MAX_ACTIVE_RUNS_PER_USER=1 must all succeed for admins.
                for n in range(4):
                    await main.create_agent_run(
                        self.payload(jimengModel="seedance2.0"),
                        admin_user,
                        f"{role}-ordinary-{n}",
                    )
                # Novel and MiniMax tasks also get bypass_concurrency=True for admins.
                await main.create_agent_run(
                    self.payload(taskType="text2video", jimengModel="novel_seedance2.0fast_vip", resolution="720p"),
                    admin_user,
                    f"{role}-novel",
                )
                await main.create_agent_run(
                    self.payload(taskType="text2video", jimengModel="minimax_h3_lite", resolution="480p"),
                    admin_user,
                    f"{role}-minimax",
                )

            self.assertEqual(len(queued), 6)
            self.assertTrue(all(task.bypass_queue for task in queued))
            self.assertEqual(
                [task.bypass_concurrency for task in queued],
                [True, True, True, True, True, True],
            )

    async def test_full_submission_path_runs_vip_and_images_beside_serial_account_lease(self):
        self.user.creditBalance = 1000
        main.save_users({self.user.email: self.user})
        store = main.get_state_store()
        store.create_jimeng_account({
            "id": "test-account", "displayName": "Test account",
            "tokenPoolFile": str(self.data_dir / "tokens.json"),
            "homeDir": str(self.data_dir),
        })
        started = []
        ready = asyncio.Event()
        release = asyncio.Event()

        async def generate(task, account):
            started.append(task.run_id)
            if len(started) == 6:
                ready.set()
            await release.wait()

        with patch.object(agent_service, "_execute_generation_task", side_effect=generate):
            normal_first = await main.create_agent_run(self.payload(jimengModel="seedance2.0"), self.user, "normal-first")
            normal_second = await main.create_agent_run(self.payload(jimengModel="seedance2.0fast"), self.user, "normal-second")
            parallel_runs = []
            for model in ("seedance2.0_vip", "seedance2.0fast_vip", "seedance2.0mini", "seedance2.5"):
                parallel_runs.append(await main.create_agent_run(
                    self.payload(jimengModel=model), self.user, model,
                ))
            parallel_runs.append(await main.create_agent_run(self.payload(
                taskType="text2image", jimengModel="5.0", resolution="2k",
            ), self.user, "image"))
            await asyncio.wait_for(ready.wait(), timeout=3)
            self.assertCountEqual(started, [normal_first.id, *(run.id for run in parallel_runs)])
            self.assertNotIn(normal_second.id, started)
            leases = store.list_jimeng_account_leases()
            self.assertEqual(len(leases), 6)
            self.assertEqual(sum(lease.get("bypassQueue", False) for lease in leases), 5)
            for run in parallel_runs:
                info = agent_service.agent_run_with_queue_info(main.agent_runs[run.id])
                self.assertEqual(info.queue.phase, "direct_submission")
                self.assertIsNone(info.queue.position)
                self.assertIsNone(info.upstreamOfficialQueue)
            release.set()
            await self.scheduler.wait_idle(timeout=3)
            self.assertEqual(len(started), 7)
            self.assertEqual(store.list_jimeng_account_leases(), [])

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
        # The original legacy-shaped fixture had no debit. A run snapshot
        # alone must not create credit when an old ledger is incomplete.
        store = main.get_state_store()
        main.persist_agent_run(run)
        with self.assertLogs("dreamina_backend", level="ERROR") as messages:
            main.maybe_refund_failed_run(run)
        self.assertIn("missing debit", str(messages.output))
        self.assertEqual(store.get_user(user_id=self.user.id)["creditBalance"], 200)
        self.assertIsNone(run.creditRefundedAt)
        store.apply_credit_change(
            user_id=self.user.id, amount=-30, transaction={"id": "original-debit", "type": "debit", "runId": run.id},
        )
        self.assertEqual(store.get_user(user_id=self.user.id)["creditBalance"], 170)
        main.maybe_refund_failed_run(run)
        main.maybe_refund_failed_run(run)

        self.assertEqual(run.creditRefund, 30)
        self.assertIsNotNone(run.creditRefundedAt)
        self.assertEqual(main.get_state_store().get_user(user_id=self.user.id)["creditBalance"], 200)
        refunds = main.get_state_store().list_credit_transactions(
            run_id=run.id,
            transaction_type="refund",
        )
        self.assertEqual(len(refunds), 1)

    async def test_compliance_failures_stop_retrying_and_refund_the_charge_once(self):
        reason = "api error: ret=4010, message=AigcComplianceConfirmationRequired, logid=503123"
        failures = [
            JimengCliComplianceConfirmationRequired(reason),
            JimengCliGenerationFailed(submit_id="compliance-submit", reason=reason, result={}),
        ]
        for index, failure in enumerate(failures):
            with self.subTest(error_type=type(failure).__name__):
                queued = []

                async def accept(tasks, before_enqueue=None):
                    if before_enqueue:
                        result = before_enqueue()
                        if inspect.isawaitable(result):
                            await result
                    queued.extend(tasks)
                    return len(queued)

                with patch.object(self.scheduler, "submit_many", AsyncMock(side_effect=accept)):
                    created = await main.create_agent_run(self.payload(), self.user, f"compliance-{index}")
                run = main.agent_runs[created.id]
                self.assertEqual(run.creditCost, 30)
                self.assertEqual(main.get_state_store().get_user(user_id=self.user.id)["creditBalance"], 170)
                self.assertFalse(agent_service.is_retryable_generation_error(failure))
                task = GenerationTask(run_id=run.id, scene_id=run.scenes[0].id)
                account = GenerationAccount(id="test-account", max_concurrency=1)
                await main.handle_generation_failure(task, account, failure, will_retry=False)
                main.maybe_refund_failed_run(run)

                self.assertEqual(run.status, "failed")
                self.assertEqual(run.creditRefund, 30)
                self.assertIsNotNone(run.creditRefundedAt)
                self.assertIn("合规确认", run.error)
                self.assertIn(reason, run.error)
                self.assertIn(reason, main.get_state_store().get_agent_run(run.id)["error"])
                self.assertEqual(main.get_state_store().get_user(user_id=self.user.id)["creditBalance"], 200)
                refunds = main.get_state_store().list_credit_transactions(run_id=run.id, transaction_type="refund")
                self.assertEqual(len(refunds), 1)
                # Nobody else runs into it until an administrator confirmed the model.
                self.assertTrue(provider_health.unlock(f"model:{run.jimengModel}"))

    def test_admin_error_detail_preserves_original_result_and_logid(self):
        reason = "post-TNS check did not pass, logid=full-log"
        result = {"fail_reason": reason, "ret": 4010, "diagnostic": "upstream response"}
        error = JimengCliGenerationFailed(submit_id="failed-submit", reason=reason, result=result)
        detail = agent_service.generation_error_detail(error)
        self.assertIn(reason, detail)
        self.assertIn('"diagnostic": "upstream response"', detail)

    async def test_workspace_auto_retry_reuses_original_inputs_until_a_video_is_delivered(self):
        image = self.add_reference("retry-image", "person.png")
        audio = self.add_reference("retry-audio", "sound.wav", "audio")
        payload = self.payload(
            taskType="multimodal2video", idea="让 @人物 向左转身", resolution="720p",
            imageIds=[image.id], imageNames=[image.name], imageRoles=["人物"],
            audioIds=[audio.id], audioNames=[audio.name],
        )
        video_url = "https://example.test/delivered.mp4"
        outcomes = [
            JimengCliGenerationFailed(submit_id="first", reason="测试生成失败", result={}),
            JimengCliGenerationFailed(submit_id="second", reason="测试生成失败", result={}),
            JimengCliResult(video_url=video_url, files=[], submit_id="third"),
        ]
        with (
            patch.object(agent_service, "load_agent_settings", return_value=AgentSettings(jimengMode="cli")),
            patch.object(agent_service, "generate_media", new=AsyncMock(side_effect=outcomes)) as generate,
        ):
            original = await main.create_agent_run(payload, self.user, "workspace-video")
            await self.scheduler.wait_idle(timeout=5)
            await run_retries.dispatch_ready_retries()
            self.assertEqual(generate.await_count, 1)

            async with AsyncClient(
                transport=ASGITransport(app=main.app), base_url="http://testserver",
                headers={"Authorization": f"Bearer {main.create_auth_token(self.user.email)}"},
            ) as client:
                detail_path = f"/agent/runs/{original.id}"
                for _ in range(2):
                    response = await client.patch(f"{detail_path}/auto-retry", json={"enabled": True})
                    self.assertEqual(response.status_code, 200)
                    self.assertTrue(response.json()["autoRetry"]["enabled"])
                # The scheduler is idle. Restoring the persisted state should preserve the retry.
                await asyncio.to_thread(agent_service.restore_persistent_state)
                for _ in range(2):
                    await run_retries.dispatch_ready_retries()
                    await self.scheduler.wait_idle(timeout=5)
                await run_retries.dispatch_ready_retries()
                response = await client.get(detail_path, params={"follow_retry": "true"})
                self.assertEqual(response.status_code, 200)
                latest = response.json()
                self.assertNotEqual(latest["id"], original.id)
                self.assertEqual(latest["status"], "completed")
                self.assertEqual(latest["finalVideoUrl"], video_url)
                self.assertEqual(latest["autoRetry"], {
                    "enabled": False, "canStart": False, "attempts": 2, "error": None,
                })
                self.assertEqual((await client.get(detail_path)).json()["status"], "failed")

        self.assertEqual(generate.await_count, 3)
        original_args = generate.await_args_list[0].kwargs
        for call in generate.await_args_list[1:]:
            for field in ("prompt", "image_paths", "audio_paths", "model", "ratio", "resolution", "duration"):
                self.assertEqual(call.kwargs[field], original_args[field])
        store = main.get_state_store()
        self.assertEqual(store.get_user(user_id=self.user.id)["creditBalance"], 170)
        self.assertEqual(len(store.list_credit_transactions(user_id=self.user.id, transaction_type="refund")), 2)

    async def test_workspace_retry_checks_a_late_scene_error_inside_the_charge(self):
        run = await self.create_run(self.payload(), "late-error-workspace-retry")
        task = GenerationTask(run_id=run.id, scene_id=run.scenes[0].id)
        account = GenerationAccount(id="test-account", max_concurrency=1)
        failure = JimengCliGenerationFailed(submit_id="failed", reason="测试生成失败", result={})
        await main.handle_generation_failure(task, account, failure, will_retry=False)
        run_retries.set_enabled(run.id, self.user, True)
        store = main.get_state_store()
        submit = self.scheduler.submit_many

        async def corrected_reason(tasks, before_enqueue):
            prior = store.get_agent_run(run.id)
            prior["scenes"][0]["error"] = "missing duration metadata"
            store.upsert_agent_run(prior)
            return await submit(tasks, before_enqueue)

        with (
            patch.object(self.scheduler, "submit_many", side_effect=corrected_reason),
            patch.object(agent_service, "generate_media", AsyncMock(return_value=JimengCliResult(
                video_url="https://example.test/unwanted.mp4", files=[], submit_id="unwanted",
            ))) as generate,
        ):
            await run_retries.dispatch_ready_retries()
            await self.scheduler.wait_idle(timeout=3)
            await run_retries.dispatch_ready_retries()
            await self.scheduler.wait_idle(timeout=3)
            generate.assert_not_awaited()
        self.assertEqual([row["id"] for row in store.list_agent_runs(user_id=self.user.id)], [run.id])
        self.assertEqual(len(store.list_credit_transactions(user_id=self.user.id)), 2)
        state = store.get_agent_run_retry(run.id)
        self.assertFalse(state["enabled"])
        self.assertIn("修改", state["error"])

    async def test_stopping_workspace_retry_during_admission_discards_the_queued_attempt(self):
        run = await self.create_run(self.payload(), "stop-workspace-retry")
        task = GenerationTask(run_id=run.id, scene_id=run.scenes[0].id)
        account = GenerationAccount(id="test-account", max_concurrency=1)
        failure = JimengCliGenerationFailed(submit_id="failed", reason="测试生成失败", result={})
        await main.handle_generation_failure(task, account, failure, will_retry=False)
        run_retries.set_enabled(run.id, self.user, True)

        admission_started = asyncio.Event()
        release_admission = asyncio.Event()
        submit = self.scheduler.submit_many

        async def hold_admission(tasks, before_enqueue):
            admission_started.set()
            await release_admission.wait()
            return await submit(tasks, before_enqueue)

        with patch.object(self.scheduler, "submit_many", side_effect=hold_admission):
            dispatch = asyncio.create_task(run_retries.dispatch_ready_retries())
            try:
                await asyncio.wait_for(admission_started.wait(), timeout=5)
                stopped = run_retries.set_enabled(run.id, self.user, False)
                self.assertFalse(stopped.autoRetry.enabled)
            finally:
                release_admission.set()
                await dispatch

        await run_retries.dispatch_ready_retries()
        store = main.get_state_store()
        self.assertEqual([row["id"] for row in store.list_agent_runs(user_id=self.user.id)], [run.id])
        self.assertEqual(store.get_user(user_id=self.user.id)["creditBalance"], 200)

    def add_reference(self, reference_id, name, media_type="image", *, in_library=False):
        reference = main.UploadedReference(
            id=reference_id,
            userId=self.user.id,
            name=name,
            path=str(self.data_dir / name),
            mediaType=media_type,
            inLibrary=in_library,
        )
        Path(reference.path).write_bytes(b"reference")
        main.uploaded_references[reference.id] = reference
        agent_service.persist_uploaded_reference(reference)
        return reference

    async def create_run(self, payload, key):
        async def accept(tasks, before_enqueue=None):
            if before_enqueue:
                result = before_enqueue()
                if inspect.isawaitable(result):
                    await result
            return len(tasks)

        with patch.object(self.scheduler, "submit_many", AsyncMock(side_effect=accept)):
            return await main.create_agent_run(payload, self.user, key)

    async def assert_creation_rejected(self, payload, message_fragment):
        with self.assertRaises(HTTPException) as caught:
            await self.create_run(payload, f"reject-{message_fragment[:8]}")
        self.assertEqual(caught.exception.status_code, 400)
        self.assertIn(message_fragment, str(caught.exception.detail))

    async def test_image2image_without_input_images_is_rejected(self):
        await self.assert_creation_rejected(
            self.payload(
                taskType="image2image",
                idea="把照片变成油画",
                jimengModel="5.0",
                ratio="1:1",
                resolution="2k",
            ),
            "缺少必需的输入图片",
        )

    async def test_width_without_height_is_rejected(self):
        await self.assert_creation_rejected(
            self.payload(
                taskType="text2image",
                idea="星空",
                jimengModel="5.0",
                ratio="",
                resolution="2k",
                width=1024,
            ),
            "必须同时提供",
        )

    async def test_ratio_with_custom_size_is_rejected(self):
        await self.assert_creation_rejected(
            self.payload(
                taskType="text2image",
                idea="星空",
                jimengModel="5.0",
                ratio="1:1",
                resolution="2k",
                width=1024,
                height=1024,
            ),
            "不能同时使用",
        )

    async def test_post_upload_edits_keep_client_labels_bound_to_the_dispatched_files(self):
        # These payloads correspond to the phone browser and Android draft
        # tests after failed uploads, explicit reordering and mixed media.
        rows = (
            ("@图2 走进画面", ["b", "c"], ["图2", "图3"], [], [], "图2@image_file_1 走进画面"),
            ("@图2 走向 @同伴，运镜参考 @视频1", ["b", "a"], ["图2", "同伴"], ["v"], [],
             "图2@image_file_1 走向 同伴@image_file_2"),
            ("@图2走向 @同伴", ["up_b", "up_a"], ["图2", "同伴"], [], [],
             "图2@image_file_1走向 同伴@image_file_2"),
            ("@图20 跟随 @主角，运镜参考 @视频1", ["up_a", "up_c"], ["主角", "图20"], ["up_v"], ["up_s"],
             "图20@image_file_2 跟随 主角@image_file_1"),
        )
        for kind, suffix, ids in (
            ("image", ".png", ("a", "b", "c", "up_a", "up_b", "up_c")),
            ("video", ".mp4", ("v", "up_v")), ("audio", ".wav", ("up_s",)),
        ):
            for rid in ids:
                reference = self.add_reference(rid, rid + suffix, media_type=kind)
                Path(reference.path).write_bytes(rid.encode())

        calls = []

        async def generate(**kwargs):
            receipt = f"paid-{len(calls)}"
            await kwargs["before_submit"]()
            await kwargs["on_submit"](receipt)
            calls.append(kwargs)
            return JimengCliResult(f"https://media.example/{receipt}.mp4", [], receipt)

        with (
            patch.object(agent_service, "load_agent_settings", return_value=AgentSettings(jimengMode="cli")),
            patch.object(agent_service, "generate_media", side_effect=generate),
        ):
            async with AsyncClient(
                transport=ASGITransport(app=main.app), base_url="http://testserver",
                headers={"Authorization": f"Bearer {main.create_auth_token(self.user.email)}"},
            ) as client:
                for index, (text, images, roles, videos, audio, expected_prompt) in enumerate(rows):
                    with self.subTest(text=text):
                        params = self.payload(
                            taskType="multimodal2video", idea=text, resolution="720p",
                            imageIds=images, imageRoles=roles, imageNames=[i + ".png" for i in images],
                            videoIds=videos, videoNames=[i + ".mp4" for i in videos],
                            audioIds=audio, audioNames=[i + ".wav" for i in audio],
                        ).model_dump()
                        key = {"Idempotency-Key": f"post-edit-{index}"}
                        response = await client.post("/agent/runs", headers=key, json=params)
                        self.assertEqual(response.status_code, 200, response.text)
                        await self.scheduler.wait_idle(timeout=5)
                        replay = await client.post("/agent/runs", headers=key, json=params)
                        self.assertEqual(replay.json()["id"], response.json()["id"])
                        self.assertEqual(replay.json()["status"], "completed")
                        self.assertEqual(len(calls), index + 1)
                        call = calls[-1]
                        self.assertIn(expected_prompt, call["prompt"])
                        for kind, expected in (("image", images), ("video", videos), ("audio", audio)):
                            self.assertEqual([Path(p).read_bytes().decode() for p in call[kind + "_paths"]], expected)
                        ledger = main.get_state_store().list_credit_transactions(run_id=response.json()["id"])
                        self.assertEqual([tx["type"] for tx in ledger], ["debit"])

    async def test_multimodal_reference_roles_default_to_library_name_or_index(self):
        local_ref = self.add_reference("ref-local-1", "IMG_001.png")
        library_ref = self.add_reference("ref-lib-1", "小照.png", in_library=True)
        library_dup = self.add_reference("ref-lib-2", "小照.jpg", in_library=True)

        # Omitting imageRoles completely uses asset library names first, then 图N.
        created = await self.create_run(
            self.payload(
                taskType="multimodal2video",
                idea="让 @图1 和 @小照 在街边对话",
                jimengModel="seedance2.0fast",
                ratio="16:9",
                resolution="720p",
                imageIds=[local_ref.id, library_ref.id, library_dup.id],
                imageNames=[local_ref.name, library_ref.name, library_dup.name],
            ),
            "multimodal-default-roles-1",
        )
        self.assertEqual(created.imageRoles, ["图1", "小照", "小照 2"])
        self.assertIn("图1@image_file_1", created.scenes[0].prompt)
        self.assertIn("小照@image_file_2", created.scenes[0].prompt)

        # Partial / blank imageRoles keep explicit entries and avoid collisions with them.
        partial = await self.create_run(
            self.payload(
                taskType="multimodal2video",
                idea="让 @小照 走向 @图3",
                jimengModel="seedance2.0fast",
                ratio="16:9",
                resolution="720p",
                imageIds=[local_ref.id, library_ref.id, library_dup.id],
                imageNames=[local_ref.name, library_ref.name, library_dup.name],
                imageRoles=["小照", "", ""],
            ),
            "multimodal-default-roles-2",
        )
        self.assertEqual(partial.imageRoles, ["小照", "小照 2", "小照 3"])

        # Explicit duplicate names are still rejected.
        await self.assert_creation_rejected(
            self.payload(
                taskType="multimodal2video",
                idea="重复名称",
                jimengModel="seedance2.0fast",
                ratio="16:9",
                resolution="720p",
                imageIds=[local_ref.id, library_ref.id],
                imageNames=[local_ref.name, library_ref.name],
                imageRoles=["主角", "主角"],
            ),
            "参考图名称不可重复",
        )

    async def test_multimodal_reference_count_over_limit_is_rejected(self):
        references = [
            self.add_reference(f"ref-multi-{index}", f"multi-{index}.png")
            for index in range(10)
        ]
        await self.assert_creation_rejected(
            self.payload(
                taskType="multimodal2video",
                idea="多素材",
                jimengModel="seedance2.0fast",
                ratio="16:9",
                resolution="720p",
                imageIds=[reference.id for reference in references],
                imageNames=[reference.name for reference in references],
                imageRoles=[f"角色{index}" for index in range(10)],
            ),
            "最多上传 9 张图片",
        )

    async def test_video_reference_cannot_be_used_as_image(self):
        reference = self.add_reference("ref-video-1", "clip.mp4", media_type="video")
        await self.assert_creation_rejected(
            self.payload(
                taskType="image2video",
                idea="让画面动起来",
                jimengModel="seedance2.0fast",
                resolution="720p",
                imageIds=[reference.id],
                imageNames=[reference.name],
            ),
            "不是图片文件",
        )

    async def test_text2image_run_charges_per_image_price(self):
        created = await self.create_run(
            self.payload(
                taskType="text2image",
                idea="星空下的城市",
                jimengModel="5.0",
                ratio="1:1",
                resolution="2k",
                generateNum=2,
            ),
            "image-run-1",
        )

        self.assertEqual(created.taskType, "text2image")
        self.assertEqual(created.mediaType, "image")
        self.assertEqual(created.resolution, "2k")
        self.assertEqual(created.generateNum, 2)
        # 5.0 at 2k costs 4 credits per image.
        self.assertEqual(created.creditCost, 8)
        self.assertEqual(
            main.get_state_store().get_user(user_id=self.user.id)["creditBalance"],
            192,
        )

    async def test_image_submission_on_an_existing_session_updates_admin_activity(self):
        store = main.get_state_store()
        previous_login = main.time.time() - 3 * 86400
        store.update_user_metadata(self.user.id, changes={"lastLoginAt": previous_login}, increments=("loginCount",))
        admin = self.user.model_copy(update={"id": "admin", "email": "admin@example.com", "role": "admin"})
        main.save_users({admin.email: admin})

        async def accept(tasks, before_enqueue=None):
            await before_enqueue()
            return len(tasks)

        async with AsyncClient(transport=ASGITransport(app=main.app), base_url="http://testserver") as client:
            with patch.object(self.scheduler, "submit_many", AsyncMock(side_effect=accept)):
                response = await client.post(
                    "/agent/runs",
                    headers={"Authorization": f"Bearer {main.create_auth_token(self.user.email)}"},
                    json=self.payload(taskType="text2image", jimengModel="5.0", resolution="2k").model_dump(),
                )
            self.assertEqual(response.status_code, 200, response.text)
            users = await client.get("/admin/users", headers={"Authorization": f"Bearer {main.create_auth_token(admin.email)}"})
            self.assertEqual(users.status_code, 200, users.text)

        entry = next(item for item in users.json() if item["id"] == self.user.id)
        self.assertEqual((entry["lastLoginAt"], entry["loginCount"]), (previous_login, 1))
        self.assertGreater(entry["lastActiveAt"], previous_login)
        self.assertEqual(entry["lastActiveAt"], store.get_user(user_id=self.user.id)["lastActiveAt"])

    async def test_run_is_filed_in_the_chosen_output_folder(self):
        store = main.get_state_store()
        with store.transaction() as connection:
            connection.execute(
                "INSERT INTO history_folders(user_id,group_key,name,created_at,updated_at) VALUES(?,?,?,?,?)",
                (self.user.id, "folder:abc123", "广告", 1, 1),
            )
        image = dict(taskType="text2image", idea="星空下的城市", jimengModel="5.0", ratio="1:1", resolution="2k")

        filed = await self.create_run(self.payload(**image, folderKey="folder:abc123"), "folder-run-1")
        unfiled = await self.create_run(self.payload(**image, folderKey="folder:unfiled"), "folder-run-2")

        self.assertEqual(filed.folderKey, "folder:abc123")
        self.assertIsNone(unfiled.folderKey)
        with store.connection() as connection:
            groups = dict(connection.execute(
                "SELECT run_id, group_key FROM agent_run_history WHERE run_id IN (?, ?)", (filed.id, unfiled.id),
            ).fetchall())
        self.assertEqual(groups, {filed.id: "folder:abc123", unfiled.id: "folder:unfiled"})
        # A folder that does not exist (or belongs to someone else) is refused before any charge.
        balance = store.get_user(user_id=self.user.id)["creditBalance"]
        await self.assert_creation_rejected(self.payload(**image, folderKey="folder:missing"), "输出文件夹不存在")
        self.assertEqual(store.get_user(user_id=self.user.id)["creditBalance"], balance)

    async def test_image_upscale_run_needs_no_prompt_and_charges(self):
        reference = self.add_reference("ref-upscale-1", "photo.png")
        created = await self.create_run(
            self.payload(
                taskType="image_upscale",
                idea="",
                jimengModel="",
                ratio="",
                resolution="4k",
                imageIds=[reference.id],
                imageNames=[reference.name],
            ),
            "upscale-run-1",
        )

        self.assertEqual(created.taskType, "image_upscale")
        self.assertEqual(created.creditCost, 6)
        self.assertEqual(created.jimengModel, "")

    async def test_seedance25_video_supports_30_seconds_and_resolution_multiplier(self):
        created = await self.create_run(
            self.payload(
                taskType="text2video",
                idea="城市夜景延时",
                jimengModel="seedance2.5",
                ratio="16:9",
                resolution="480p",
                duration=4,
            ),
            "video25-run-1",
        )
        self.assertEqual(created.creditCost, 130)
        self.assertEqual(created.duration, 4)

        await self.assert_creation_rejected(
            self.payload(
                taskType="text2video",
                idea="超长时长",
                jimengModel="seedance2.0fast",
                ratio="16:9",
                resolution="720p",
                duration=30,
            ),
            "4-15 秒",
        )

    async def test_multiframe_run_normalizes_transitions_and_charges_total_duration(self):
        references = [
            self.add_reference(f"ref-frame-{index}", f"frame-{index}.png")
            for index in range(3)
        ]
        created = await self.create_run(
            self.payload(
                taskType="multiframe2video",
                idea="",
                jimengModel="",
                ratio="",
                resolution="720p",
                imageIds=[reference.id for reference in references],
                imageNames=[reference.name for reference in references],
                transitionPrompts=["推近镜头", "拉远镜头"],
                transitionDurations=[2.0, 4.0],
            ),
            "multiframe-run-1",
        )

        self.assertEqual(created.taskType, "multiframe2video")
        self.assertEqual(created.transitionDurations, [2.0, 4.0])
        self.assertEqual(created.duration, 6)
        # 6 seconds => two 5-second blocks at the multiframe base price.
        self.assertEqual(created.creditCost, 30)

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

    def test_history_listing_orders_newest_first_and_caps_limit(self):
        now = main.time.time()
        for index in range(3):
            main.get_state_store().upsert_agent_run({
                "id": f"run-order-{index}",
                "userId": self.user.id,
                "userEmail": self.user.email,
                "creationMode": "single",
                "idea": f"排序测试 {index}",
                "duration": 5,
                "style": "写实",
                "ratio": "16:9",
                "createdAt": now + index,
                # Update timestamps run in the opposite order to prove the
                # listing sorts by creation time, not by last update.
                "updatedAt": now + (2 - index),
            })

        results = main.get_my_agent_runs(limit=500, current_user=self.user)
        self.assertEqual(
            [run.id for run in results],
            ["run-order-2", "run-order-1", "run-order-0"],
        )

        limited = main.get_my_agent_runs(limit=2, current_user=self.user)
        self.assertEqual([run.id for run in limited], ["run-order-2", "run-order-1"])

        over_limit = main.get_my_agent_runs(limit=100000, current_user=self.user)
        self.assertEqual(len(over_limit), 3)


if __name__ == "__main__":
    unittest.main()
