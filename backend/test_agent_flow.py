import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend import jimeng_cli
from backend import main
from backend.generation_scheduler import (
    GenerationAccount,
    GenerationScheduler,
    GenerationTask,
    QueueCapacityError,
    load_generation_accounts,
)


class FakeStoryboardResponse:
    def __init__(self, content):
        self.content = content

    def raise_for_status(self):
        return None

    def json(self):
        return {
            "choices": [
                {
                    "message": {
                        "content": self.content,
                    }
                }
            ]
        }


class FakeStoryboardClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.posts = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def post(self, *args, **kwargs):
        self.posts.append((args, kwargs))
        return FakeStoryboardResponse(self.responses.pop(0))


class AgentFlowTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.test_data_dir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.test_data_dir.name)
        self.data_dir_patches = [
            patch.object(main, "DATA_DIR", self.data_dir),
            patch.object(main, "USERS_FILE", self.data_dir / "users.json"),
            patch.object(main, "TRANSACTIONS_FILE", self.data_dir / "credit_transactions.json"),
            patch.object(main, "UPLOADS_DIR", self.data_dir / "uploads"),
            patch.object(main, "OUTPUTS_DIR", self.data_dir / "outputs"),
        ]
        for data_patch in self.data_dir_patches:
            data_patch.start()
        main.agent_runs.clear()
        main.agent_run_idempotency.clear()
        main.shots_db.clear()
        main.task_queue = asyncio.Queue()
        self.scheduler = GenerationScheduler(
            accounts=[GenerationAccount(id="test-account", max_concurrency=1)],
            executor=main.execute_generation_task,
            failure_handler=main.handle_generation_failure,
            retry_predicate=main.is_retryable_generation_error,
            max_pending=100,
            max_attempts=2,
            retry_base_seconds=0.01,
        )
        self.scheduler_patch = patch.object(main, "generation_scheduler", self.scheduler)
        self.scheduler_patch.start()
        async def no_op_planner(task, account):
            return None

        self.planning_scheduler = GenerationScheduler(
            accounts=[GenerationAccount(id="test-planner")],
            executor=no_op_planner,
            max_pending=100,
        )
        self.planning_scheduler_patch = patch.object(
            main,
            "planning_scheduler",
            self.planning_scheduler,
        )
        self.planning_scheduler_patch.start()

    async def asyncTearDown(self):
        await self.planning_scheduler.stop()
        self.planning_scheduler_patch.stop()
        await self.scheduler.stop()
        self.scheduler_patch.stop()
        for data_patch in reversed(self.data_dir_patches):
            data_patch.stop()
        self.test_data_dir.cleanup()

    async def test_mock_agent_flow_returns_video_result(self):
        run = main.AgentRun(
            id="agent-test",
            userId="user-test",
            userEmail="test@example.com",
            idea="一位设计师在清晨城市中寻找灵感",
            duration=30,
            style="电影感",
            ratio="16:9",
            createdAt=main.time.time(),
            updatedAt=main.time.time(),
        )
        current_user = main.UserRecord(
            id="user-test",
            name="测试用户",
            email="test@example.com",
            passwordHash="not-used",
            creditBalance=100,
            createdAt=main.time.time(),
        )
        main.save_users({current_user.email: current_user})
        main.agent_runs[run.id] = run
        mock_settings = main.AgentSettings(jimengMode="mock")

        with patch.object(main, "load_agent_settings", return_value=mock_settings):
            await main.process_agent_run(run.id)

        planned_run = main.agent_runs[run.id]
        self.assertEqual(planned_run.status, "awaiting_confirmation")
        self.assertEqual(planned_run.stage, "awaiting_confirmation")
        self.assertEqual(planned_run.agentModel, "local-storyboard")
        self.assertEqual(len(planned_run.candidates), 1)
        self.assertEqual(len(planned_run.candidates[0].scenes), 3)

        with (
            patch.object(main, "load_agent_settings", return_value=mock_settings),
            patch.object(main, "MOCK_GENERATION_STEP_SECONDS", 0.001),
            patch.object(main, "MOCK_GENERATION_ERROR_RATE", 0),
        ):
            selected_candidate = planned_run.candidates[0]
            await main.confirm_agent_run(
                run.id,
                main.AgentConfirmPayload(
                    candidateId=selected_candidate.id,
                    scenes=[
                        main.AgentSceneEdit(
                            title=scene.title,
                            prompt=f"{scene.prompt} 追加一处可编辑后的细节。",
                            duration=scene.duration,
                        )
                        for scene in selected_candidate.scenes
                    ],
                ),
                current_user,
            )
            await self.scheduler.wait_idle(timeout=5)

        completed_run = main.sync_run_from_shots(main.agent_runs[run.id])
        self.assertEqual(completed_run.status, "failed")
        self.assertEqual(completed_run.stage, "failed")
        self.assertEqual(completed_run.progress, 95)
        self.assertEqual(completed_run.creditCost, 60)
        self.assertFalse(completed_run.finalVideoUrl)
        self.assertTrue(all(scene.videoUrl for scene in completed_run.scenes))
        self.assertTrue(all(scene.status == "completed" for scene in completed_run.scenes))
        self.assertEqual(completed_run.creditRefund, 60)

    async def test_storyboard_malformed_json_is_repaired(self):
        payload = main.AgentCreatePayload(
            idea="角色说你好，然后走向窗边。",
            duration=15,
            segmentDuration=5,
            style="电影感",
            ratio="16:9",
        )
        settings = main.AgentSettings(
            deepseekApiKey="test-key",
            deepseekModel="deepseek-v4-flash",
        )
        broken_json = (
            '{"title":"测试候选","summary":"包含未转义对话",'
            '"scenes":[{"title":"第一段","prompt":"角色说："你好"，然后走向窗边。"},'
            '{"title":"第二段","prompt":"角色停在窗边，镜头缓慢推进。"},'
            '{"title":"第三段","prompt":"角色回头望向远处的城市光。"}]}'
        )
        repaired_json = json.dumps(
            {
                "title": "测试候选",
                "summary": "包含修复后的对话",
                "scenes": [
                    {"title": "第一段", "prompt": "角色说「你好」，然后走向窗边。"},
                    {"title": "第二段", "prompt": "角色停在窗边，镜头缓慢推进。"},
                    {"title": "第三段", "prompt": "角色回头望向远处的城市光。"},
                ],
            },
            ensure_ascii=False,
        )
        fake_client = FakeStoryboardClient([broken_json, repaired_json])

        with patch.object(main.httpx, "AsyncClient", return_value=fake_client):
            candidate = await main.plan_storyboard_candidate(payload, "agent-json", settings)

        self.assertEqual(len(fake_client.posts), 2)
        self.assertEqual(candidate.title, "测试候选")
        self.assertEqual(len(candidate.scenes), 3)
        self.assertIn("「你好」", candidate.scenes[0].prompt)

    async def test_confirm_is_idempotent_and_charges_once(self):
        run = main.AgentRun(
            id="agent-idempotent",
            userId="user-test",
            userEmail="test@example.com",
            status="awaiting_confirmation",
            stage="awaiting_confirmation",
            idea="测试幂等确认",
            duration=4,
            segmentDuration=4,
            style="电影感",
            ratio="16:9",
            candidates=[
                main.AgentStoryboardCandidate(
                    id="candidate-1",
                    title="测试方案",
                    summary="测试",
                    scenes=[
                        main.AgentRunScene(
                            id="draft-scene-1",
                            number="01",
                            time="0:00 - 0:04",
                            title="镜头一",
                            prompt="一个足够长的测试视频提示词",
                            duration=4,
                        )
                    ],
                )
            ],
            createdAt=main.time.time(),
            updatedAt=main.time.time(),
        )
        main.agent_runs[run.id] = run
        user = main.UserRecord(
            id=run.userId,
            name="测试用户",
            email=run.userEmail,
            passwordHash="not-used",
            creditBalance=100,
            createdAt=main.time.time(),
        )
        main.save_users({user.email: user})
        payload = main.AgentConfirmPayload(
            candidateId="candidate-1",
            scenes=[
                main.AgentSceneEdit(
                    title="镜头一",
                    prompt="一个足够长的测试视频提示词",
                    duration=4,
                )
            ],
        )
        mock_settings = main.AgentSettings(jimengMode="mock")
        with (
            patch.object(main, "load_agent_settings", return_value=mock_settings),
            patch.object(main, "MOCK_GENERATION_STEP_SECONDS", 0.001),
            patch.object(main, "MOCK_GENERATION_ERROR_RATE", 0),
        ):
            first, second = await asyncio.gather(
                main.confirm_agent_run(run.id, payload, user),
                main.confirm_agent_run(run.id, payload, user),
            )
            await self.scheduler.wait_idle(timeout=5)

        self.assertEqual(first.id, second.id)
        debits = main.get_state_store().list_credit_transactions(
            run_id=run.id,
            transaction_type="debit",
        )
        self.assertEqual(len(debits), 1)
        self.assertEqual(len(main.shots_db), 1)

    async def test_create_run_idempotency_key_returns_existing_run(self):
        user = main.UserRecord(
            id="user-create-idempotent",
            name="测试用户",
            email="create@example.com",
            passwordHash="not-used",
            createdAt=main.time.time(),
        )
        main.save_users({user.email: user})
        payload = main.AgentCreatePayload(
            idea="创建任务幂等测试",
            duration=15,
            segmentDuration=15,
            style="电影感",
        )
        first = await main.create_agent_run(payload, user, "request-123")
        main.agent_runs.clear()
        main.agent_run_idempotency.clear()
        second = await main.create_agent_run(payload, user, "request-123")

        self.assertEqual(first.id, second.id)
        self.assertEqual(len(main.agent_runs), 1)
        self.assertEqual(len(main.get_state_store().list_agent_runs()), 1)
        main.agent_runs.clear()
        restored = main.get_agent_run(first.id, user)
        self.assertEqual(restored.id, first.id)

    async def test_create_run_enforces_persistent_active_and_daily_quotas(self):
        user = main.UserRecord(
            id="user-create-quota",
            name="配额用户",
            email="quota@example.com",
            passwordHash="not-used",
            createdAt=main.time.time(),
        )
        main.save_users({user.email: user})
        payload = main.AgentCreatePayload(
            idea="任务配额测试",
            duration=15,
            segmentDuration=15,
            style="电影感",
        )
        with (
            patch.object(main, "MAX_ACTIVE_RUNS_PER_USER", 1),
            patch.object(main, "MAX_RUNS_PER_USER_PER_DAY", 10),
        ):
            await main.create_agent_run(payload, user, "quota-active-1")
            with self.assertRaises(HTTPException) as active_error:
                await main.create_agent_run(payload, user, "quota-active-2")
        self.assertEqual(active_error.exception.status_code, 429)

        persisted = main.get_state_store().list_agent_runs(user_id=user.id)[0]
        persisted["status"] = "completed"
        persisted["stage"] = "completed"
        main.get_state_store().upsert_agent_run(persisted)
        main.agent_runs.clear()
        main.agent_run_idempotency.clear()
        with (
            patch.object(main, "MAX_ACTIVE_RUNS_PER_USER", 10),
            patch.object(main, "MAX_RUNS_PER_USER_PER_DAY", 1),
        ):
            with self.assertRaises(HTTPException) as daily_error:
                await main.create_agent_run(payload, user, "quota-daily-2")
        self.assertEqual(daily_error.exception.status_code, 429)

    async def test_full_queue_rejects_before_charging(self):
        release = asyncio.Event()

        async def blocked_executor(task, account):
            await release.wait()

        full_scheduler = GenerationScheduler(
            accounts=[GenerationAccount(id="busy-account")],
            executor=blocked_executor,
            max_pending=1,
        )
        await full_scheduler.submit_many([GenerationTask(run_id="busy", scene_id="busy-scene")])
        run = main.AgentRun(
            id="agent-queue-full",
            userId="user-test",
            userEmail="test@example.com",
            status="awaiting_confirmation",
            stage="awaiting_confirmation",
            idea="队列容量测试",
            duration=4,
            segmentDuration=4,
            style="电影感",
            ratio="16:9",
            candidates=[
                main.AgentStoryboardCandidate(
                    id="candidate-full",
                    title="测试",
                    summary="测试",
                    scenes=[
                        main.AgentRunScene(
                            id="draft-full",
                            number="01",
                            time="0:00 - 0:04",
                            title="镜头",
                            prompt="一个足够长的队列容量测试提示词",
                            duration=4,
                        )
                    ],
                )
            ],
            createdAt=main.time.time(),
            updatedAt=main.time.time(),
        )
        current_user = main.UserRecord(
            id=run.userId,
            name="测试用户",
            email=run.userEmail,
            passwordHash="not-used",
            creditBalance=100,
            createdAt=main.time.time(),
        )
        main.save_users({current_user.email: current_user})
        main.agent_runs[run.id] = run
        user = main.UserRecord(
            id=run.userId,
            name="测试用户",
            email=run.userEmail,
            passwordHash="not-used",
            createdAt=main.time.time(),
        )
        payload = main.AgentConfirmPayload(
            candidateId="candidate-full",
            scenes=[
                main.AgentSceneEdit(
                    title="镜头",
                    prompt="一个足够长的队列容量测试提示词",
                    duration=4,
                )
            ],
        )
        try:
            with (
                patch.object(main, "generation_scheduler", full_scheduler),
                patch.object(main, "charge_user_credits") as charge_mock,
            ):
                with self.assertRaises(HTTPException) as raised:
                    await main.confirm_agent_run(run.id, payload, user)
            self.assertEqual(raised.exception.status_code, 503)
            self.assertEqual(charge_mock.call_count, 0)
            self.assertEqual(run.status, "awaiting_confirmation")
        finally:
            release.set()
            await full_scheduler.wait_idle(timeout=5)
            await full_scheduler.stop()

    async def test_terminal_generation_failure_triggers_one_refund(self):
        run = main.AgentRun(
            id="agent-refund",
            userId="user-test",
            userEmail="test@example.com",
            status="awaiting_confirmation",
            stage="awaiting_confirmation",
            idea="失败退款测试",
            duration=4,
            segmentDuration=4,
            style="电影感",
            ratio="16:9",
            candidates=[
                main.AgentStoryboardCandidate(
                    id="candidate-refund",
                    title="测试",
                    summary="测试",
                    scenes=[
                        main.AgentRunScene(
                            id="draft-refund",
                            number="01",
                            time="0:00 - 0:04",
                            title="镜头",
                            prompt="一个足够长的失败退款测试提示词",
                            duration=4,
                        )
                    ],
                )
            ],
            createdAt=main.time.time(),
            updatedAt=main.time.time(),
        )
        main.agent_runs[run.id] = run
        user = main.UserRecord(
            id=run.userId,
            name="测试用户",
            email=run.userEmail,
            passwordHash="not-used",
            creditBalance=100,
            createdAt=main.time.time(),
        )
        main.save_users({user.email: user})
        payload = main.AgentConfirmPayload(
            candidateId="candidate-refund",
            scenes=[
                main.AgentSceneEdit(
                    title="镜头",
                    prompt="一个足够长的失败退款测试提示词",
                    duration=4,
                )
            ],
        )
        with (
            patch.object(main, "load_agent_settings", return_value=main.AgentSettings(jimengMode="cli")),
            patch.object(main, "generate_video", AsyncMock(side_effect=main.JimengCliError("content rejected"))),
            patch.object(main, "settle_run_refund", wraps=main.settle_run_refund) as refund_mock,
        ):
            await main.confirm_agent_run(run.id, payload, user)
            await self.scheduler.wait_idle(timeout=5)

        failed_run = main.agent_runs[run.id]
        self.assertEqual(failed_run.status, "failed")
        self.assertIsNotNone(failed_run.creditRefundedAt)
        self.assertEqual(refund_mock.call_count, 1)

    async def test_pending_external_task_id_survives_restart_and_only_queries(self):
        user = main.UserRecord(
            id="user-external-pending",
            name="外部任务用户",
            email="external-pending@example.com",
            passwordHash="not-used",
            creditBalance=100,
            createdAt=main.time.time(),
        )
        main.save_users({user.email: user})
        scene = main.AgentRunScene(
            id="agent-external-pending-scene-1",
            number="01",
            time="0:00 - 0:04",
            title="等待中的分镜",
            prompt="一个用于验证外部任务恢复的足够长提示词",
            duration=4,
            status="generating",
            progress=5,
        )
        run = main.AgentRun(
            id="agent-external-pending",
            userId=user.id,
            userEmail=user.email,
            status="generating",
            stage="jimeng_generating",
            progress=25,
            idea="外部任务恢复测试",
            duration=4,
            segmentDuration=4,
            style="电影感",
            ratio="16:9",
            creditCost=10,
            creditChargedAt=main.time.time(),
            scenes=[scene],
            createdAt=main.time.time(),
            updatedAt=main.time.time(),
        )
        shot = main.Shot(
            id=scene.id,
            prompt=scene.prompt,
            duration=4,
            status="generating",
            progress=5,
        )
        main.agent_runs[run.id] = run
        main.shots_db[shot.id] = shot

        pending = main.JimengCliTaskPending("external-submit-1", "querying")
        await main.handle_generation_failure(
            main.GenerationTask(run_id=run.id, scene_id=shot.id),
            main.GenerationAccount(id="test-account"),
            pending,
            True,
        )
        self.assertEqual(run.status, "generating")
        self.assertEqual(shot.externalTaskId, "external-submit-1")
        self.assertIsNone(run.creditRefundedAt)

        main.agent_runs.clear()
        main.shots_db.clear()
        main.restore_persistent_state()
        recovered_run = main.agent_runs[run.id]
        recovered_shot = main.shots_db[shot.id]
        self.assertEqual(recovered_shot.externalTaskId, "external-submit-1")

        with (
            patch.object(main, "load_agent_settings", return_value=main.AgentSettings(jimengMode="cli")),
            patch.object(
                main,
                "resume_dreamina_video",
                AsyncMock(side_effect=main.JimengCliTaskPending("external-submit-1", "querying")),
            ) as resume_mock,
            patch.object(main, "generate_video", AsyncMock()) as submit_mock,
        ):
            with self.assertRaises(main.JimengCliTaskPending):
                await main.execute_generation_task(
                    main.GenerationTask(run_id=recovered_run.id, scene_id=recovered_shot.id),
                    main.GenerationAccount(id="test-account"),
                )

        self.assertEqual(resume_mock.await_count, 1)
        self.assertEqual(submit_mock.await_count, 0)

    async def test_startup_resumes_interrupted_assembly_without_resubmitting_scenes(self):
        user = main.UserRecord(
            id="user-assembly-recovery",
            name="合成恢复用户",
            email="assembly-recovery@example.com",
            passwordHash="not-used",
            createdAt=main.time.time(),
        )
        main.save_users({user.email: user})
        scene = main.AgentRunScene(
            id="agent-assembly-recovery-scene-1",
            number="01",
            time="0:00 - 0:04",
            title="已完成分镜",
            prompt="一个用于验证合成恢复的足够长提示词",
            duration=4,
            status="completed",
            progress=100,
            videoUrl="/api/outputs/agent-assembly-recovery/scene-1.mp4",
        )
        run = main.AgentRun(
            id="agent-assembly-recovery",
            userId=user.id,
            userEmail=user.email,
            status="assembling",
            stage="assembling",
            progress=97,
            idea="合成恢复测试",
            duration=4,
            segmentDuration=4,
            style="电影感",
            ratio="16:9",
            scenes=[scene],
            createdAt=main.time.time(),
            updatedAt=main.time.time(),
        )
        shot = main.Shot(
            id=scene.id,
            prompt=scene.prompt,
            duration=4,
            status="completed",
            progress=100,
            videoUrl=scene.videoUrl,
        )
        main.agent_runs[run.id] = run
        main.shots_db[shot.id] = shot
        main.persist_runtime_state(run)
        main.agent_runs.clear()
        main.shots_db.clear()
        main.restore_persistent_state()

        with patch.object(main, "maybe_compile_run", AsyncMock()) as compile_mock:
            await main.resume_persistent_tasks()

        compile_mock.assert_awaited_once()
        self.assertEqual(self.planning_scheduler.snapshot()["pending"], 0)
        self.assertEqual(self.scheduler.snapshot()["pending"], 0)

    async def test_uncertain_external_submission_is_not_refunded_or_retried(self):
        user = main.UserRecord(
            id="user-external-uncertain",
            name="外部任务用户",
            email="external-uncertain@example.com",
            passwordHash="not-used",
            creditBalance=100,
            createdAt=main.time.time(),
        )
        main.save_users({user.email: user})
        scene = main.AgentRunScene(
            id="agent-external-uncertain-scene-1",
            number="01",
            time="0:00 - 0:04",
            title="状态未知分镜",
            prompt="一个用于验证未知提交状态的足够长提示词",
            duration=4,
            status="generating",
        )
        run = main.AgentRun(
            id="agent-external-uncertain",
            userId=user.id,
            userEmail=user.email,
            status="generating",
            stage="jimeng_generating",
            idea="未知提交状态测试",
            duration=4,
            segmentDuration=4,
            style="电影感",
            ratio="16:9",
            creditCost=10,
            creditChargedAt=main.time.time(),
            scenes=[scene],
            createdAt=main.time.time(),
            updatedAt=main.time.time(),
        )
        shot = main.Shot(id=scene.id, prompt=scene.prompt, duration=4, status="generating")
        main.agent_runs[run.id] = run
        main.shots_db[shot.id] = shot

        uncertain = main.JimengCliSubmissionUncertain("submission response was not received")
        self.assertFalse(main.is_retryable_generation_error(uncertain))
        await main.handle_generation_failure(
            main.GenerationTask(run_id=run.id, scene_id=shot.id),
            main.GenerationAccount(id="test-account"),
            uncertain,
            False,
        )

        self.assertEqual(run.status, "failed")
        self.assertEqual(run.stage, "manual_reconciliation")
        self.assertTrue(shot.externalSubmissionUncertain)
        self.assertIsNone(run.creditRefundedAt)
        self.assertEqual(main.get_state_store().list_credit_transactions(run_id=run.id), [])

    def test_startup_reconciles_refund_committed_before_run_marker(self):
        user = main.UserRecord(
            id="user-refund-recovery",
            name="退款恢复用户",
            email="refund-recovery@example.com",
            passwordHash="not-used",
            creditBalance=100,
            createdAt=main.time.time(),
        )
        main.save_users({user.email: user})
        failed_run = main.AgentRun(
            id="agent-refund-recovery",
            userId=user.id,
            userEmail=user.email,
            status="failed",
            stage="failed",
            progress=20,
            idea="退款崩溃恢复",
            duration=5,
            segmentDuration=5,
            style="电影感",
            ratio="16:9",
            creditCost=10,
            creditChargedAt=main.time.time(),
            scenes=[
                main.AgentRunScene(
                    id="agent-refund-recovery-scene-1",
                    number="01",
                    time="0:00 - 0:05",
                    title="失败分镜",
                    prompt="一个用于退款恢复验证的失败分镜提示词",
                    duration=5,
                    status="failed",
                    error="content rejected",
                )
            ],
            error="content rejected",
            createdAt=main.time.time(),
            updatedAt=main.time.time(),
        )
        debit = main.create_credit_transaction(
            user,
            "debit",
            -10,
            90,
            "视频生成扣费",
            run_id=failed_run.id,
        )
        main.get_state_store().apply_credit_change(
            user_id=user.id,
            amount=-10,
            transaction=main.jsonable_encoder(debit),
            run=main.jsonable_encoder(failed_run),
        )

        # Simulate the old crash window: the balance and refund transaction
        # committed, while the failed run still lacks creditRefundedAt.
        main.refund_user_credits(user.email, 10, "失败分镜自动退回", failed_run.id)
        self.assertEqual(main.load_users()[user.email].creditBalance, 100)

        main.agent_runs.clear()
        main.restore_persistent_state()
        recovered = main.agent_runs[failed_run.id]
        main.maybe_refund_failed_run(recovered)

        self.assertEqual(main.load_users()[user.email].creditBalance, 100)
        self.assertIsNotNone(recovered.creditRefundedAt)
        refunds = [
            item
            for item in main.get_state_store().list_credit_transactions(run_id=failed_run.id)
            if item["type"] == "refund"
        ]
        self.assertEqual(len(refunds), 1)

    def test_load_users_accepts_utf8_bom(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            data_dir = Path(temp_dir)
            users_file = data_dir / "users.json"
            user = main.UserRecord(
                id="user-bom",
                name="编码测试",
                email="bom@example.com",
                passwordHash="not-used",
                createdAt=main.time.time(),
            )
            users_file.write_text(
                json.dumps({user.email: user.model_dump()}, ensure_ascii=False),
                encoding="utf-8-sig",
            )

            with (
                patch.object(main, "DATA_DIR", data_dir),
                patch.object(main, "USERS_FILE", users_file),
            ):
                loaded_users = main.load_users()

            self.assertEqual(loaded_users[user.email].name, user.name)

    def test_agent_settings_corrupt_file_is_quarantined(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            data_dir = Path(temp_dir)
            settings_file = data_dir / "agent_settings.json"
            settings_file.write_text("{not-json", encoding="utf-8")

            with (
                patch.object(main, "DATA_DIR", data_dir),
                patch.object(main, "SETTINGS_FILE", settings_file),
            ):
                loaded_settings = main.load_agent_settings()
                main.save_agent_settings(loaded_settings)

            self.assertFalse(settings_file.read_text(encoding="utf-8").startswith("{not-json"))
            self.assertTrue(list(data_dir.glob("agent_settings.json.corrupt-*")))

    def test_agent_create_payload_rejects_unbounded_inputs(self):
        valid_payload = {
            "idea": "短片创意",
            "duration": 30,
            "segmentDuration": 10,
            "style": "电影感",
            "ratio": "16:9",
            "jimengModel": "seedance2.0fast",
        }

        with self.assertRaises(ValidationError):
            main.AgentCreatePayload(**{**valid_payload, "idea": "x" * 5001})

        with self.assertRaises(ValidationError):
            main.AgentCreatePayload(**{**valid_payload, "ratio": "4:3"})

        with self.assertRaises(ValidationError):
            main.AgentCreatePayload(**{**valid_payload, "style": "unsupported"})

        with self.assertRaises(ValidationError):
            main.AgentCreatePayload(**{**valid_payload, "imageNames": [f"ref-{index}.png" for index in range(10)]})

        with self.assertRaises(ValidationError):
            main.AgentCreatePayload(**{**valid_payload, "imageRoles": ["x" * 81]})

    def test_cli_parser_preserves_top_level_arrays(self):
        output = """
Dreamina CLI
[
  {"submit_id": "first", "gen_status": "success"},
  {"submit_id": "second", "gen_status": "fail"}
]
"""

        parsed = jimeng_cli.parse_json_value(output)

        self.assertIsInstance(parsed, list)
        self.assertEqual(len(parsed), 2)
        self.assertEqual(parsed[1]["submit_id"], "second")

    def test_recharge_and_generation_charge_update_balance(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            data_dir = Path(temp_dir)
            users_file = data_dir / "users.json"
            transactions_file = data_dir / "credit_transactions.json"
            user = main.UserRecord(
                id="user-credit",
                name="积分用户",
                email="credit@example.com",
                passwordHash="not-used",
                creditBalance=15,
                createdAt=main.time.time(),
            )

            with (
                patch.object(main, "DATA_DIR", data_dir),
                patch.object(main, "USERS_FILE", users_file),
                patch.object(main, "TRANSACTIONS_FILE", transactions_file),
            ):
                main.save_users({user.email: user})

                recharge = main.recharge_user_credits(user.email, "first_trial_50")
                recharged_user = main.load_users()[user.email]
                self.assertEqual(recharge.amount, 50)
                self.assertEqual(recharged_user.creditBalance, 65)
                self.assertTrue(main.user_has_recharged(recharged_user))

                cost = main.calculate_video_credit_cost("seedance2.0fast", [15, 15])
                debit = main.charge_user_credits(user.email, cost, "测试扣费", run_id="agent-credit")
                charged_user = main.load_users()[user.email]

                self.assertEqual(cost, 60)
                self.assertEqual(debit.amount, -60)
                self.assertEqual(charged_user.creditBalance, 5)
                self.assertEqual(len(main.load_credit_transactions()), 2)

                repeated_debit = main.charge_user_credits(
                    user.email,
                    cost,
                    "重复请求不应再次扣费",
                    run_id="agent-credit",
                )
                self.assertEqual(repeated_debit.id, debit.id)
                self.assertEqual(main.load_users()[user.email].creditBalance, 5)

                refund = main.refund_user_credits(
                    user.email,
                    cost,
                    "生成失败退款",
                    run_id="agent-credit",
                )
                repeated_refund = main.refund_user_credits(
                    user.email,
                    cost,
                    "重复退款请求",
                    run_id="agent-credit",
                )
                self.assertEqual(refund.id, repeated_refund.id)
                self.assertEqual(main.load_users()[user.email].creditBalance, 65)
                self.assertEqual(len(main.load_credit_transactions()), 3)

    def test_auth_token_expiry_is_enforced(self):
        with patch.object(main, "AUTH_TOKEN_TTL_SECONDS", 1):
            token = main.create_auth_token("expired@example.com")

        with patch.object(main.time, "time", return_value=main.time.time() + 5):
            with self.assertRaises(HTTPException) as raised:
                main.parse_auth_token(token)

        self.assertEqual(raised.exception.status_code, 401)

    async def test_health_endpoints_separate_liveness_from_readiness(self):
        await self.planning_scheduler.start()
        await self.scheduler.start()
        with patch.object(
            main,
            "load_agent_settings",
            return_value=main.AgentSettings(jimengMode="mock"),
        ):
            readiness = main.readiness_check()

        self.assertIsInstance(readiness, dict)
        self.assertEqual(readiness["status"], "ready")
        self.assertTrue(all(readiness["checks"].values()))
        self.assertEqual(
            main.health_check(),
            {"status": "alive", "service": "dreamina-backend"},
        )
        self.assertNotIn("generation_scheduler", main.health_check())

    async def test_readiness_reports_missing_generation_credentials(self):
        await self.planning_scheduler.start()
        await self.scheduler.start()
        cli_status = {
            "available": True,
            "officialCliAvailable": True,
            "officialCredentialsConfigured": False,
            "legacyCliAvailable": True,
            "tokenPoolConfigured": False,
            "tokenCount": 0,
            "command": "jimeng",
        }
        with (
            patch.object(main, "load_agent_settings", return_value=main.AgentSettings(jimengMode="cli")),
            patch.object(main, "cli_public_status", return_value=cli_status),
            patch.object(main, "ALLOW_DEGRADED_GENERATION_READINESS", False),
        ):
            unavailable = main.readiness_check()
        self.assertEqual(unavailable.status_code, 503)

        with (
            patch.object(main, "load_agent_settings", return_value=main.AgentSettings(jimengMode="cli")),
            patch.object(main, "cli_public_status", return_value=cli_status),
            patch.object(main, "ALLOW_DEGRADED_GENERATION_READINESS", True),
        ):
            degraded = main.readiness_check()
        self.assertEqual(degraded["status"], "degraded")
        self.assertFalse(degraded["capabilities"]["generationCredentials"])

    def test_production_agent_config_rejects_inline_key_and_untrusted_base_url(self):
        admin = main.UserRecord(
            id="admin-config",
            name="管理员",
            email="admin-config@example.com",
            passwordHash="not-used",
            role="admin",
            createdAt=main.time.time(),
        )
        base_payload = {
            "deepseekBaseUrl": "https://api.deepseek.com",
            "deepseekModel": "deepseek-chat",
            "jimengMode": "cli",
            "jimengModel": "seedance2.0fast",
            "jimengRegion": "cn",
        }
        with (
            patch.object(main, "IS_PRODUCTION", True),
            patch.object(main, "DEEPSEEK_ALLOWED_HOSTS", {"api.deepseek.com"}),
        ):
            with self.assertRaises(HTTPException) as key_error:
                main.update_agent_config(
                    main.AgentSettingsUpdate(**base_payload, deepseekApiKey="secret-key"),
                    admin,
                )
            with self.assertRaises(HTTPException) as base_url_error:
                main.update_agent_config(
                    main.AgentSettingsUpdate(
                        **{**base_payload, "deepseekBaseUrl": "https://example.invalid"}
                    ),
                    admin,
                )

        self.assertEqual(key_error.exception.status_code, 400)
        self.assertEqual(base_url_error.exception.status_code, 400)

    def test_login_failure_rate_limit(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            data_dir = Path(temp_dir)
            users_file = data_dir / "users.json"
            transactions_file = data_dir / "credit_transactions.json"
            user = main.UserRecord(
                id="user-login-limit",
                name="限流用户",
                email="limit@example.com",
                passwordHash=main.hash_password("CorrectPassword123"),
                createdAt=main.time.time(),
            )
            client = TestClient(main.app)
            with (
                patch.object(main, "DATA_DIR", data_dir),
                patch.object(main, "USERS_FILE", users_file),
                patch.object(main, "TRANSACTIONS_FILE", transactions_file),
                patch.object(main, "LOGIN_RATE_LIMIT_MAX_ATTEMPTS", 2),
                patch.object(main, "LOGIN_RATE_LIMIT_WINDOW_SECONDS", 900),
            ):
                main.login_failures.clear()
                main.save_users({user.email: user})

                for _ in range(2):
                    response = client.post(
                        "/auth/login",
                        json={"email": user.email, "password": "wrong-password"},
                    )
                    self.assertEqual(response.status_code, 401)

                blocked = client.post(
                    "/auth/login",
                    json={"email": user.email, "password": "CorrectPassword123"},
                )
                self.assertEqual(blocked.status_code, 429)

    def test_legacy_cookie_routes_require_admin_and_redact_values(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            data_dir = Path(temp_dir)
            users_file = data_dir / "users.json"
            admin = main.UserRecord(
                id="admin-legacy",
                name="管理员",
                email="admin@example.com",
                passwordHash="not-used",
                role="admin",
                createdAt=main.time.time(),
            )
            user = main.UserRecord(
                id="user-legacy",
                name="普通用户",
                email="user@example.com",
                passwordHash="not-used",
                createdAt=main.time.time(),
            )
            client = TestClient(main.app)
            with (
                patch.object(main, "DATA_DIR", data_dir),
                patch.object(main, "USERS_FILE", users_file),
            ):
                main.save_users({admin.email: admin, user.email: user})

                anonymous = client.get("/cookies")
                self.assertEqual(anonymous.status_code, 401)

                user_response = client.get(
                    "/cookies",
                    headers={"Authorization": f"Bearer {main.create_auth_token(user.email)}"},
                )
                self.assertEqual(user_response.status_code, 403)

                admin_response = client.get(
                    "/cookies",
                    headers={"Authorization": f"Bearer {main.create_auth_token(admin.email)}"},
                )
                self.assertEqual(admin_response.status_code, 200)
                self.assertNotIn("value", admin_response.json()[0])

                shots_response = client.get(
                    "/shots",
                    headers={"Authorization": f"Bearer {main.create_auth_token(user.email)}"},
                )
                self.assertEqual(shots_response.status_code, 403)

class GenerationSchedulerTest(unittest.IsolatedAsyncioTestCase):
    async def test_single_account_never_exceeds_configured_concurrency(self):
        active = 0
        max_active = 0

        async def executor(task, account):
            nonlocal active, max_active
            active += 1
            max_active = max(max_active, active)
            await asyncio.sleep(0.01)
            active -= 1

        scheduler = GenerationScheduler(
            accounts=[GenerationAccount(id="primary", max_concurrency=1)],
            executor=executor,
            max_pending=20,
        )
        try:
            await scheduler.submit_many(
                GenerationTask(run_id="run", scene_id=f"scene-{index}")
                for index in range(10)
            )
            await scheduler.wait_idle(timeout=5)
            self.assertEqual(max_active, 1)
            self.assertEqual(scheduler.snapshot()["completed"], 10)
        finally:
            await scheduler.stop()

    async def test_account_pool_scales_to_sum_of_account_limits(self):
        active = 0
        max_active = 0
        used_accounts = set()

        async def executor(task, account):
            nonlocal active, max_active
            used_accounts.add(account.id)
            active += 1
            max_active = max(max_active, active)
            await asyncio.sleep(0.02)
            active -= 1

        scheduler = GenerationScheduler(
            accounts=[
                GenerationAccount(id="vip-1", max_concurrency=1),
                GenerationAccount(id="vip-2", max_concurrency=2),
            ],
            executor=executor,
            max_pending=20,
        )
        try:
            await scheduler.submit_many(
                GenerationTask(run_id="run", scene_id=f"scene-{index}")
                for index in range(9)
            )
            await scheduler.wait_idle(timeout=5)
            self.assertEqual(max_active, 3)
            self.assertEqual(used_accounts, {"vip-1", "vip-2"})
        finally:
            await scheduler.stop()

    async def test_queue_capacity_rejects_before_commit_callback(self):
        release = asyncio.Event()
        committed = False

        async def executor(task, account):
            await release.wait()

        scheduler = GenerationScheduler(
            accounts=[GenerationAccount(id="primary")],
            executor=executor,
            max_pending=2,
        )
        try:
            await scheduler.submit_many(
                [
                    GenerationTask(run_id="run", scene_id="one"),
                    GenerationTask(run_id="run", scene_id="two"),
                ]
            )

            def commit():
                nonlocal committed
                committed = True

            with self.assertRaises(QueueCapacityError):
                await scheduler.submit_many(
                    [GenerationTask(run_id="run", scene_id="three")],
                    before_enqueue=commit,
                )
            self.assertFalse(committed)
        finally:
            release.set()
            await scheduler.wait_idle(timeout=5)
            await scheduler.stop()

    async def test_retryable_failure_uses_bounded_retry(self):
        attempts = []
        retry_flags = []

        async def executor(task, account):
            attempts.append(task.attempt)
            if task.attempt == 1:
                raise main.JimengCliError("429 rate limit")

        async def failure_handler(task, account, exc, will_retry):
            retry_flags.append(will_retry)

        scheduler = GenerationScheduler(
            accounts=[GenerationAccount(id="primary")],
            executor=executor,
            failure_handler=failure_handler,
            retry_predicate=lambda exc: True,
            max_pending=2,
            max_attempts=2,
            retry_base_seconds=0.01,
        )
        try:
            await scheduler.submit_many([GenerationTask(run_id="run", scene_id="scene")])
            await scheduler.wait_idle(timeout=5)
            self.assertEqual(attempts, [1, 2])
            self.assertEqual(retry_flags, [True])
            self.assertEqual(scheduler.snapshot()["retried"], 1)
        finally:
            await scheduler.stop()

    async def test_failure_handler_error_does_not_leak_pending_capacity(self):
        async def executor(task, account):
            raise RuntimeError("generation failed")

        async def failure_handler(task, account, exc, will_retry):
            raise RuntimeError("failure handler failed")

        scheduler = GenerationScheduler(
            accounts=[GenerationAccount(id="primary")],
            executor=executor,
            failure_handler=failure_handler,
            max_pending=1,
        )
        try:
            with self.assertLogs("dreamina_scheduler", level="ERROR"):
                await scheduler.submit_many([GenerationTask(run_id="run", scene_id="scene")])
                await scheduler.wait_idle(timeout=1)

            snapshot = scheduler.snapshot()
            self.assertEqual(snapshot["pending"], 0)
            self.assertEqual(snapshot["active"], 0)
            self.assertEqual(snapshot["failed"], 1)
            self.assertEqual(snapshot["availableCapacity"], 1)
        finally:
            await scheduler.stop()

    async def test_stop_settles_active_task_and_restores_idle_state(self):
        started = asyncio.Event()
        never_release = asyncio.Event()

        async def executor(task, account):
            started.set()
            await never_release.wait()

        scheduler = GenerationScheduler(
            accounts=[GenerationAccount(id="primary")],
            executor=executor,
            max_pending=1,
        )
        try:
            await scheduler.submit_many([GenerationTask(run_id="run", scene_id="scene")])
            await asyncio.wait_for(started.wait(), timeout=1)

            await scheduler.stop()
            await scheduler.wait_idle(timeout=1)

            snapshot = scheduler.snapshot()
            self.assertFalse(snapshot["started"])
            self.assertEqual(snapshot["pending"], 0)
            self.assertEqual(snapshot["queued"], 0)
            self.assertEqual(snapshot["active"], 0)
            self.assertEqual(snapshot["failed"], 1)
            self.assertEqual(snapshot["availableCapacity"], 1)
        finally:
            await scheduler.stop()

    async def test_stop_settles_task_waiting_for_retry(self):
        failure_handled = asyncio.Event()

        async def executor(task, account):
            raise RuntimeError("retry later")

        async def failure_handler(task, account, exc, will_retry):
            failure_handled.set()

        scheduler = GenerationScheduler(
            accounts=[GenerationAccount(id="primary")],
            executor=executor,
            failure_handler=failure_handler,
            retry_predicate=lambda exc: True,
            max_pending=1,
            max_attempts=2,
            retry_base_seconds=60,
        )
        try:
            await scheduler.submit_many([GenerationTask(run_id="run", scene_id="scene")])
            await asyncio.wait_for(failure_handled.wait(), timeout=1)
            await asyncio.sleep(0)
            self.assertEqual(scheduler.snapshot()["retrying"], 1)

            await scheduler.stop()
            await scheduler.wait_idle(timeout=1)

            snapshot = scheduler.snapshot()
            self.assertEqual(snapshot["pending"], 0)
            self.assertEqual(snapshot["retrying"], 0)
            self.assertEqual(snapshot["failed"], 1)
            self.assertEqual(snapshot["retried"], 1)
            self.assertEqual(snapshot["availableCapacity"], 1)
        finally:
            await scheduler.stop()

    def test_account_config_defaults_to_one_safe_slot(self):
        accounts = load_generation_accounts({})
        self.assertEqual(len(accounts), 1)
        self.assertEqual(accounts[0].max_concurrency, 1)


if __name__ == "__main__":
    unittest.main()
