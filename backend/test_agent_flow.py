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


class FakeQQResponse:
    def __init__(self, payload, status_code=200):
        self.payload = payload
        self.status_code = status_code
        self.text = json.dumps(payload, ensure_ascii=False)

    def json(self):
        return self.payload


class FakeQQClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.posts = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def post(self, *args, **kwargs):
        self.posts.append((args, kwargs))
        return self.responses.pop(0)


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
        sent_request = fake_client.posts[0][1]["json"]
        self.assertEqual(sent_request["temperature"], 0.7)
        self.assertIn("用户在创作台选择的“电影感”", sent_request["messages"][1]["content"])

    def test_storyboard_prompt_uses_dynamic_workspace_parameters_and_injects_cast(self):
        payload = main.AgentCreatePayload(
            idea="哲劝诺姆尝试桌上的食物，维琳娜随后加入对话。",
            duration=60,
            segmentDuration=15,
            style="写实",
            ratio="16:9",
            imageIds=["upload-1", "upload-2", "upload-3"],
            imageNames=["one.png", "two.png", "three.png"],
            imageRoles=["哲", "诺姆", "维琳娜"],
        )

        prompt = main.build_storyboard_prompt(payload)

        self.assertIn("总长 60 秒", prompt)
        self.assertIn("视频模型：seedance2.0fast", prompt)
        self.assertIn("总时长：60 秒", prompt)
        self.assertIn("目标分镜段长：15 秒", prompt)
        self.assertIn("实际分镜数量：4 段", prompt)
        self.assertIn("视觉风格：写实", prompt)
        self.assertIn("画幅：16:9", prompt)
        self.assertIn("参考角色数量：3", prompt)
        self.assertIn("用户在创作台选择的“写实”", prompt)
        self.assertIn("每一段分镜目标时长为 15 秒", prompt)
        self.assertIn("不要对人物进行任何衣物、服装", prompt)
        self.assertIn("不要出现任何字幕", prompt)
        self.assertIn("不要生成背景音乐", prompt)
        self.assertIn("只允许出现现场音效和人物说话声音", prompt)
        self.assertIn("1（哲，对应 @image_file_1）", prompt)
        self.assertIn("2（诺姆，对应 @image_file_2）", prompt)
        self.assertIn("3（维琳娜，对应 @image_file_3）", prompt)
        self.assertIn(payload.idea, prompt)
        self.assertIn("分镜 1：整片绝对时间 00:00-00:15；段内相对时间 00:00-00:15", prompt)
        self.assertIn("分镜 4：整片绝对时间 00:45-01:00；段内相对时间 00:00-00:15", prompt)
        self.assertIn("【独立生成基础设定】", prompt)
        self.assertIn("前情上下文", prompt)
        self.assertIn("【本段实际秒数 秒画面与音频同步内容】", prompt)
        self.assertIn("scenes 必须严格输出 4 段", prompt)

        fallback = main.fallback_candidates(payload, "agent-template")[0]
        self.assertEqual(len(fallback.scenes), 4)
        self.assertIn("分镜 1 时长：00:00-00:15", fallback.scenes[0].prompt)
        self.assertIn("【独立生成基础设定】", fallback.scenes[0].prompt)
        self.assertIn("【15 秒画面与音频同步内容】", fallback.scenes[0].prompt)
        self.assertIn("不要生成背景音乐", fallback.scenes[0].prompt)

        alternate_payload = main.AgentCreatePayload(
            idea="两名舞者完成一段节奏明快的双人表演。",
            duration=30,
            segmentDuration=10,
            style="MV",
            ratio="9:16",
            jimengModel="seedance2.0_vip",
            imageIds=["dancer-a", "dancer-b"],
            imageNames=["a.png", "b.png"],
            imageRoles=["甲", "乙"],
        )
        alternate_prompt = main.build_storyboard_prompt(alternate_payload)
        self.assertIn("视频模型：seedance2.0_vip", alternate_prompt)
        self.assertIn("总时长：30 秒", alternate_prompt)
        self.assertIn("目标分镜段长：10 秒", alternate_prompt)
        self.assertIn("实际分镜数量：3 段", alternate_prompt)
        self.assertIn("视觉风格：MV", alternate_prompt)
        self.assertIn("画幅：9:16", alternate_prompt)
        self.assertIn("参考角色数量：2", alternate_prompt)
        self.assertIn("1（甲，对应 @image_file_1）", alternate_prompt)
        self.assertIn("2（乙，对应 @image_file_2）", alternate_prompt)
        self.assertNotIn("3（", alternate_prompt)
        self.assertIn("分镜 3：整片绝对时间 00:20-00:30", alternate_prompt)

    def test_reference_mentions_resolve_to_expected_image_slots(self):
        slots = main.build_reference_slots(
            ["upload-1", "upload-2"],
            ["hero.png", "prop.png"],
            ["男主", "光盘盒"],
        )

        resolved = main.resolve_reference_mentions("让 @男主 拿起 @光盘盒。", slots)
        self.assertEqual(resolved, "让 男主@image_file_1 拿起 光盘盒@image_file_2。")
        self.assertEqual(main.attach_reference_slots_to_known_labels(resolved, slots), resolved)
        self.assertEqual(
            main.resolve_reference_mentions("镜头转向@男主。", slots),
            "镜头转向男主@image_file_1。",
        )

        payload = main.AgentCreatePayload(
            idea="@男主 走到桌边，拿起 @光盘盒。",
            duration=30,
            segmentDuration=10,
            style="电影感",
            ratio="16:9",
            imageIds=["upload-1", "upload-2"],
            imageNames=["hero.png", "prop.png"],
            imageRoles=["男主", "光盘盒"],
        )
        prompt = main.build_storyboard_prompt(payload)
        fallback = main.fallback_candidates(payload, "agent-mentions")[0]

        self.assertIn("男主@image_file_1 走到桌边", prompt)
        self.assertIn("拿起 光盘盒@image_file_2", prompt)
        self.assertIn("男主@image_file_1 走到桌边", fallback.scenes[0].prompt)
        self.assertNotIn("@男主", prompt)
        self.assertNotIn("@光盘盒", prompt)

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

    async def test_single_clip_submission_skips_storyboard_and_enters_generation_queue(self):
        user = main.UserRecord(
            id="user-single-clip",
            name="单片用户",
            email="single-clip@example.com",
            passwordHash="not-used",
            creditBalance=100,
            createdAt=main.time.time(),
        )
        main.save_users({user.email: user})
        payload = main.AgentCreatePayload(
            creationMode="single",
            idea="夜色中，一辆列车穿过霓虹城市。",
            duration=7,
            segmentDuration=7,
            style="电影感",
            ratio="16:9",
            jimengModel="seedance2.0fast",
        )
        queued_tasks = []

        async def accept_tasks(tasks, before_enqueue=None):
            if before_enqueue:
                before_enqueue()
            queued_tasks.extend(tasks)
            return len(queued_tasks)

        with patch.object(
            self.scheduler,
            "submit_many",
            new=AsyncMock(side_effect=accept_tasks),
        ):
            created = await main.create_agent_run(payload, user, "single-clip-1")
            duplicate = await main.create_agent_run(payload, user, "single-clip-1")

        self.assertEqual(created.creationMode, "single")
        self.assertEqual(duplicate.id, created.id)
        self.assertEqual(created.status, "queued")
        self.assertEqual(created.stage, "jimeng_queued")
        self.assertEqual(created.creditCost, 20)
        self.assertEqual(len(created.scenes), 1)
        self.assertEqual(created.scenes[0].duration, 7)
        self.assertEqual(created.scenes[0].prompt, payload.idea)
        self.assertNotIn("电影感风格", created.scenes[0].prompt)
        self.assertEqual(len(queued_tasks), 1)
        self.assertEqual(queued_tasks[0].scene_id, created.scenes[0].id)
        self.assertEqual(self.planning_scheduler.snapshot()["pending"], 0)
        stored_user = main.get_state_store().get_user(user_id=user.id)
        self.assertEqual(stored_user["creditBalance"], 80)
        debits = main.get_state_store().list_credit_transactions(
            run_id=created.id,
            transaction_type="debit",
        )
        self.assertEqual(len(debits), 1)

    async def test_single_clip_full_queue_rejects_before_charging(self):
        user = main.UserRecord(
            id="user-single-full-queue",
            name="队列测试用户",
            email="single-full-queue@example.com",
            passwordHash="not-used",
            creditBalance=100,
            createdAt=main.time.time(),
        )
        main.save_users({user.email: user})
        payload = main.AgentCreatePayload(
            creationMode="single",
            idea="一束光穿过清晨的玻璃窗。",
            duration=5,
            segmentDuration=5,
            style="写实",
            ratio="9:16",
            jimengModel="seedance2.0fast",
        )

        with patch.object(
            self.scheduler,
            "submit_many",
            new=AsyncMock(side_effect=QueueCapacityError("full")),
        ):
            with self.assertRaises(HTTPException) as queue_error:
                await main.create_agent_run(payload, user, "single-full-queue-1")

        self.assertEqual(queue_error.exception.status_code, 503)
        stored_user = main.get_state_store().get_user(user_id=user.id)
        self.assertEqual(stored_user["creditBalance"], 100)
        self.assertEqual(main.get_state_store().list_agent_runs(user_id=user.id), [])
        self.assertEqual(
            main.get_state_store().list_credit_transactions(
                run_id=None,
                transaction_type="debit",
            ),
            [],
        )

    async def test_my_runs_survive_memory_reset_and_are_user_scoped(self):
        first_user = main.UserRecord(
            id="history-user-1",
            name="历史用户一",
            email="history-one@example.com",
            passwordHash="not-used",
            createdAt=main.time.time(),
        )
        second_user = main.UserRecord(
            id="history-user-2",
            name="历史用户二",
            email="history-two@example.com",
            passwordHash="not-used",
            createdAt=main.time.time(),
        )
        main.save_users({first_user.email: first_user, second_user.email: second_user})
        first_run = main.AgentRun(
            id="persistent-history-1",
            userId=first_user.id,
            userEmail=first_user.email,
            idea="重新打开网站后仍应显示的任务",
            duration=15,
            style="电影感",
            ratio="16:9",
            status="generating",
            stage="jimeng_waiting_external",
            createdAt=main.time.time() - 10,
            updatedAt=main.time.time() - 5,
        )
        second_run = main.AgentRun(
            id="private-history-2",
            userId=second_user.id,
            userEmail=second_user.email,
            idea="另一个用户的私有任务",
            duration=15,
            style="电影感",
            ratio="16:9",
            status="completed",
            stage="completed",
            createdAt=main.time.time() - 8,
            updatedAt=main.time.time() - 4,
        )
        self.assertTrue(main.persist_agent_run(first_run))
        self.assertTrue(main.persist_agent_run(second_run))
        persisted_updated_at = main.get_state_store().get_agent_run(first_run.id)["updatedAt"]

        main.agent_runs.clear()
        restored = main.get_my_agent_runs(limit=50, current_user=first_user)

        self.assertEqual([run.id for run in restored], [first_run.id])
        self.assertEqual(restored[0].idea, first_run.idea)
        self.assertEqual(
            main.get_state_store().get_agent_run(first_run.id)["updatedAt"],
            persisted_updated_at,
        )

    async def test_run_response_prefers_jimeng_official_queue_details(self):
        user = main.UserRecord(
            id="official-queue-user",
            name="官方队列用户",
            email="official-queue@example.com",
            passwordHash="not-used",
            createdAt=main.time.time(),
        )
        main.save_users({user.email: user})
        run = main.AgentRun(
            id="official-queue-run",
            userId=user.id,
            userEmail=user.email,
            idea="显示即梦官方排队详情",
            duration=5,
            segmentDuration=5,
            style="电影感",
            ratio="16:9",
            status="generating",
            stage="jimeng_waiting_external",
            scenes=[
                main.AgentRunScene(
                    id="official-queue-scene",
                    number="01",
                    time="0:00 - 0:05",
                    title="官方队列镜头",
                    prompt="等待即梦官方视频任务生成",
                    duration=5,
                    status="processing",
                )
            ],
            createdAt=main.time.time(),
            updatedAt=main.time.time(),
        )
        shot = main.Shot(
            id="official-queue-scene",
            number="01",
            time="0:00 - 0:05",
            title="官方队列镜头",
            prompt="等待即梦官方视频任务生成",
            duration=5,
            status="processing",
            externalTaskId="jimeng-submit-1",
            externalStatus="queued",
            externalQueueAhead=2341,
            externalQueuePosition=2342,
            externalQueueTotal=12309,
            externalEstimatedWaitSeconds=600,
            externalQueueUpdatedAt=main.time.time(),
        )
        main.agent_runs[run.id] = run
        main.shots_db[shot.id] = shot

        response = main.agent_run_with_queue_info(run)

        self.assertIsNotNone(response.queue)
        self.assertEqual(response.queue.phase, "jimeng_official")
        self.assertEqual(response.queue.source, "jimeng_cli")
        self.assertEqual(response.queue.tasksAhead, 2341)
        self.assertEqual(response.queue.position, 2342)
        self.assertEqual(response.queue.total, 12309)
        self.assertEqual(response.queue.estimatedWaitSeconds, 600)
        self.assertIsNotNone(response.officialQueue)
        self.assertEqual(response.officialQueue.source, "jimeng_cli")
        self.assertEqual(response.scenes[0].officialQueue.submitId, "jimeng-submit-1")

        studio_details = {
            "position": 2,
            "total": 4,
            "tasksAhead": 1,
            "usersAhead": 2,
            "usersTotal": 3,
            "runQueued": 1,
            "runActive": 0,
            "runRetrying": 0,
            "concurrency": 1,
            "estimatedWaitSeconds": 300,
            "estimatedTaskSeconds": 300,
            "updatedAt": main.time.time(),
        }
        with (
            patch.object(main.planning_scheduler, "queue_details", return_value=None),
            patch.object(main.generation_scheduler, "queue_details", return_value=studio_details),
        ):
            dual_queue_response = main.agent_run_with_queue_info(run)

        self.assertEqual(dual_queue_response.queue.source, "studio")
        self.assertEqual(dual_queue_response.queue.usersAhead, 2)
        self.assertEqual(dual_queue_response.officialQueue.source, "jimeng_cli")

    async def test_waiting_run_receives_active_upstream_official_queue_details(self):
        user = main.UserRecord(
            id="upstream-queue-user",
            name="站内等待用户",
            email="upstream-queue@example.com",
            passwordHash="not-used",
            createdAt=main.time.time(),
        )
        blocker_user = main.UserRecord(
            id="upstream-blocker-user",
            name="前序任务用户",
            email="upstream-blocker@example.com",
            passwordHash="not-used",
            createdAt=main.time.time(),
        )
        main.save_users({
            user.email: user,
            blocker_user.email: blocker_user,
        })

        blocker_run = main.AgentRun(
            id="upstream-blocker-run",
            userId=blocker_user.id,
            userEmail=blocker_user.email,
            idea="已提交即梦官方的前序任务",
            duration=15,
            segmentDuration=15,
            style="电影感",
            ratio="16:9",
            status="generating",
            stage="jimeng_waiting_external",
            scenes=[
                main.AgentRunScene(
                    id="upstream-blocker-scene",
                    number="01",
                    time="0:00 - 0:15",
                    title="前序任务",
                    prompt="前序任务正在即梦官方队列中等待",
                    duration=15,
                    status="generating",
                )
            ],
            createdAt=main.time.time(),
            updatedAt=main.time.time(),
        )
        blocker_shot = main.Shot(
            id="upstream-blocker-scene",
            prompt="前序任务正在即梦官方队列中等待",
            duration=15,
            status="generating",
            externalTaskId="upstream-submit-1",
            externalStatus="querying",
            externalQueueAhead=9723,
            externalQueuePosition=9724,
            externalQueueTotal=512426,
            externalEstimatedWaitSeconds=10800,
            externalQueueUpdatedAt=main.time.time(),
        )
        waiting_run = main.AgentRun(
            id="upstream-waiting-run",
            userId=user.id,
            userEmail=user.email,
            idea="等待前序任务释放账号",
            duration=15,
            segmentDuration=15,
            style="电影感",
            ratio="16:9",
            status="queued",
            stage="jimeng_queued",
            scenes=[
                main.AgentRunScene(
                    id="upstream-waiting-scene",
                    number="01",
                    time="0:00 - 0:15",
                    title="站内等待任务",
                    prompt="等待站内视频调度",
                    duration=15,
                )
            ],
            createdAt=main.time.time(),
            updatedAt=main.time.time(),
        )
        waiting_shot = main.Shot(
            id="upstream-waiting-scene",
            prompt="等待站内视频调度",
            duration=15,
            status="waiting",
        )
        main.agent_runs[blocker_run.id] = blocker_run
        main.agent_runs[waiting_run.id] = waiting_run
        main.shots_db[blocker_shot.id] = blocker_shot
        main.shots_db[waiting_shot.id] = waiting_shot

        studio_details = {
            "position": 1,
            "total": 1,
            "tasksAhead": 0,
            "usersAhead": 1,
            "usersTotal": 2,
            "runQueued": 1,
            "runActive": 0,
            "runRetrying": 0,
            "concurrency": 1,
            "estimatedWaitSeconds": 300,
            "estimatedTaskSeconds": 300,
            "updatedAt": main.time.time(),
        }
        with (
            patch.object(main.planning_scheduler, "queue_details", return_value=None),
            patch.object(
                main.generation_scheduler,
                "queue_details",
                return_value=studio_details,
            ),
            patch.object(
                main.generation_scheduler,
                "active_run_ids",
                return_value=[blocker_run.id],
            ),
        ):
            response = main.agent_run_with_queue_info(waiting_run)

        self.assertEqual(response.queue.source, "studio")
        self.assertEqual(response.queue.usersAhead, 1)
        self.assertIsNone(response.officialQueue)
        self.assertIsNotNone(response.upstreamOfficialQueue)
        self.assertEqual(
            response.upstreamOfficialQueue.phase,
            "jimeng_official_upstream",
        )
        self.assertEqual(
            response.upstreamOfficialQueue.source,
            "jimeng_cli_upstream",
        )
        self.assertEqual(response.upstreamOfficialQueue.position, 9724)
        self.assertEqual(response.upstreamOfficialQueue.total, 512426)
        self.assertEqual(response.upstreamOfficialQueue.tasksAhead, 9723)
        self.assertEqual(response.upstreamOfficialQueue.estimatedWaitSeconds, 10800)

    async def test_official_queue_eta_uses_observed_queue_progress(self):
        estimate = main.estimate_official_queue_wait_seconds(
            previous_position=1000,
            previous_updated_at=100,
            current_position=900,
            current_updated_at=110,
        )
        self.assertEqual(estimate, 90)
        self.assertIsNone(
            main.estimate_official_queue_wait_seconds(
                previous_position=900,
                previous_updated_at=100,
                current_position=900,
                current_updated_at=110,
            )
        )

    async def test_create_run_returns_live_storyboard_queue_details(self):
        release = asyncio.Event()
        started = asyncio.Event()

        async def blocked_planner(task, account):
            started.set()
            await release.wait()

        self.planning_scheduler.executor = blocked_planner
        user = main.UserRecord(
            id="user-live-queue",
            name="排队用户",
            email="queue@example.com",
            passwordHash="not-used",
            createdAt=main.time.time(),
        )
        main.save_users({user.email: user})
        payload = main.AgentCreatePayload(
            idea="实时查看分镜任务排队位置",
            duration=15,
            segmentDuration=15,
            style="电影感",
        )

        try:
            created = await main.create_agent_run(payload, user, "live-queue-1")
            self.assertIsNotNone(created.queue)
            self.assertEqual(created.queue.phase, "storyboard_planning")
            self.assertEqual(created.queue.status, "queued")
            self.assertEqual(created.queue.position, 1)
            self.assertEqual(created.queue.total, 1)
            self.assertNotIn("queue", main.get_state_store().get_agent_run(created.id))

            await asyncio.wait_for(started.wait(), timeout=1)
            polled = main.get_agent_run(created.id, user)
            self.assertIsNotNone(polled.queue)
            self.assertEqual(polled.queue.status, "processing")
            self.assertIsNone(polled.queue.position)
            self.assertEqual(polled.queue.runActive, 1)
        finally:
            release.set()
            await self.planning_scheduler.wait_idle(timeout=5)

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

    def test_partial_scene_failure_refunds_full_run_cost_when_final_video_is_missing(self):
        now = main.time.time()
        user = main.UserRecord(
            id="user-full-refund",
            name="Full refund user",
            email="full-refund@example.com",
            passwordHash="not-used",
            creditBalance=100,
            createdAt=now,
        )
        main.save_users({user.email: user})
        run = main.AgentRun(
            id="agent-full-refund",
            userId=user.id,
            userEmail=user.email,
            status="failed",
            stage="failed",
            idea="A run with one completed scene but no deliverable final video",
            duration=10,
            segmentDuration=5,
            style="cinematic",
            ratio="16:9",
            creditCost=40,
            creditChargedAt=now,
            scenes=[
                main.AgentRunScene(
                    id="agent-full-refund-scene-1",
                    number="01",
                    time="0:00 - 0:05",
                    title="Completed scene",
                    prompt="A sufficiently detailed completed scene prompt",
                    duration=5,
                    status="completed",
                    videoUrl="/api/outputs/scene-1.mp4",
                ),
                main.AgentRunScene(
                    id="agent-full-refund-scene-2",
                    number="02",
                    time="0:05 - 0:10",
                    title="Failed scene",
                    prompt="A sufficiently detailed failed scene prompt",
                    duration=5,
                    status="failed",
                    error="upstream failure",
                ),
            ],
            createdAt=now,
            updatedAt=now,
        )
        main.charge_user_credits(user.email, 40, "test debit", run_id=run.id)
        main.agent_runs[run.id] = run

        main.maybe_refund_failed_run(run)

        self.assertEqual(run.creditRefund, 40)
        self.assertIsNotNone(run.creditRefundedAt)
        self.assertEqual(main.load_users()[user.email].creditBalance, 100)
        refunds = [
            item
            for item in main.get_state_store().list_credit_transactions(run_id=run.id)
            if item["type"] == "refund"
        ]
        self.assertEqual(len(refunds), 1)
        self.assertEqual(refunds[0]["amount"], 40)

    async def test_generation_run_timeout_fails_all_open_scenes_and_refunds_once(self):
        now = main.time.time()
        user = main.UserRecord(
            id="user-run-timeout",
            name="Timeout user",
            email="run-timeout@example.com",
            passwordHash="not-used",
            creditBalance=100,
            createdAt=now,
        )
        main.save_users({user.email: user})
        scenes = [
            main.AgentRunScene(
                id=f"agent-run-timeout-scene-{index}",
                number=f"{index:02d}",
                time="0:00 - 0:05",
                title=f"Scene {index}",
                prompt=f"A sufficiently detailed timeout scene prompt number {index}",
                duration=5,
                status="generating" if index == 1 else "queued",
            )
            for index in (1, 2)
        ]
        run = main.AgentRun(
            id="agent-run-timeout",
            userId=user.id,
            userEmail=user.email,
            status="generating",
            stage="jimeng_waiting_external",
            idea="A generation run that exceeded its delivery deadline",
            duration=10,
            segmentDuration=5,
            style="cinematic",
            ratio="16:9",
            creditCost=40,
            creditChargedAt=now - 61,
            scenes=scenes,
            createdAt=now - 61,
            updatedAt=now - 61,
        )
        shots = [
            main.Shot(
                id=scene.id,
                prompt=scene.prompt,
                duration=scene.duration,
                status=scene.status,
                externalTaskId="pending-upstream" if index == 0 else None,
            )
            for index, scene in enumerate(scenes)
        ]
        main.charge_user_credits(user.email, 40, "test debit", run_id=run.id)
        main.agent_runs[run.id] = run
        for shot in shots:
            main.shots_db[shot.id] = shot

        with (
            patch.object(main, "GENERATION_RUN_TIMEOUT_SECONDS", 60),
            patch.object(main, "resume_dreamina_video", AsyncMock()) as resume_mock,
        ):
            await main.execute_generation_task(
                main.GenerationTask(run_id=run.id, scene_id=scenes[0].id),
                main.GenerationAccount(id="test-account"),
            )
            self.assertFalse(main.expire_generation_run(run))

        self.assertEqual(run.status, "failed")
        self.assertEqual(run.stage, "failed")
        self.assertEqual(run.creditRefund, 40)
        self.assertTrue(all(shot.status == "failed" for shot in shots))
        self.assertEqual(main.load_users()[user.email].creditBalance, 100)
        self.assertEqual(resume_mock.await_count, 0)
        refunds = [
            item
            for item in main.get_state_store().list_credit_transactions(run_id=run.id)
            if item["type"] == "refund"
        ]
        self.assertEqual(len(refunds), 1)

    async def test_generation_timeout_is_enforced_before_account_lease_acquisition(self):
        now = main.time.time()
        user = main.UserRecord(
            id="user-timeout-before-lease",
            name="Timeout before lease",
            email="timeout-before-lease@example.com",
            passwordHash="not-used",
            creditBalance=100,
            createdAt=now,
        )
        main.save_users({user.email: user})
        scene = main.AgentRunScene(
            id="agent-timeout-before-lease-scene-1",
            number="01",
            time="0:00 - 0:15",
            title="Expired queued scene",
            prompt="A sufficiently detailed queued scene that already exceeded its deadline",
            duration=15,
            status="queued",
        )
        run = main.AgentRun(
            id="agent-timeout-before-lease",
            userId=user.id,
            userEmail=user.email,
            status="queued",
            stage="jimeng_queued",
            idea="Expire before touching the occupied account",
            duration=15,
            segmentDuration=15,
            style="cinematic",
            ratio="16:9",
            creditCost=30,
            creditChargedAt=now - 61,
            scenes=[scene],
            createdAt=now - 61,
            updatedAt=now - 61,
        )
        shot = main.Shot(
            id=scene.id,
            prompt=scene.prompt,
            duration=scene.duration,
            status="waiting",
        )
        main.charge_user_credits(user.email, 30, "test debit", run_id=run.id)
        main.agent_runs[run.id] = run
        main.shots_db[shot.id] = shot
        account = main.get_state_store().create_jimeng_account(
            {
                "id": "occupied-account",
                "displayName": "Occupied account",
                "region": "cn",
                "backend": "official",
                "maxConcurrency": 1,
                "tokenPoolFile": str(self.data_dir / "account/token-pool.json"),
                "homeDir": str(self.data_dir / "account"),
            }
        )
        self.assertIsNotNone(account)

        with (
            patch.object(main, "GENERATION_RUN_TIMEOUT_SECONDS", 60),
            patch.object(
                main.get_state_store(),
                "acquire_jimeng_account_lease",
                wraps=main.get_state_store().acquire_jimeng_account_lease,
            ) as acquire_lease,
            patch.object(main, "_execute_generation_task", AsyncMock()) as execute_mock,
        ):
            await main.execute_generation_task(
                main.GenerationTask(run_id=run.id, scene_id=scene.id),
                main.GenerationAccount(id="occupied-account"),
            )

        self.assertEqual(acquire_lease.call_count, 0)
        self.assertEqual(execute_mock.await_count, 0)
        self.assertEqual(run.status, "failed")
        self.assertEqual(shot.status, "failed")
        self.assertEqual(run.creditRefund, 30)
        self.assertEqual(main.load_users()[user.email].creditBalance, 100)

    async def test_two_hour_old_official_task_keeps_account_until_six_hour_deadline(self):
        now = main.time.time()
        user = main.UserRecord(
            id="user-six-hour-deadline",
            name="Six hour deadline user",
            email="six-hour-deadline@example.com",
            passwordHash="not-used",
            creditBalance=100,
            createdAt=now,
        )
        main.save_users({user.email: user})
        scene = main.AgentRunScene(
            id="agent-six-hour-deadline-scene-1",
            number="01",
            time="0:00 - 0:15",
            title="Long official queue",
            prompt="A sufficiently detailed scene waiting in a very long official queue",
            duration=15,
            status="generating",
        )
        run = main.AgentRun(
            id="agent-six-hour-deadline",
            userId=user.id,
            userEmail=user.email,
            status="generating",
            stage="jimeng_waiting_external",
            idea="Keep the account reserved during a six hour official queue",
            duration=15,
            segmentDuration=15,
            style="cinematic",
            ratio="16:9",
            creditCost=30,
            creditChargedAt=now - 7201,
            scenes=[scene],
            createdAt=now - 7201,
            updatedAt=now - 7201,
        )
        shot = main.Shot(
            id=scene.id,
            prompt=scene.prompt,
            duration=scene.duration,
            status="generating",
            accountId="test-account",
            externalTaskId="six-hour-official-submit",
            externalStatus="querying",
        )
        main.agent_runs[run.id] = run
        main.shots_db[shot.id] = shot

        with (
            patch.object(main, "GENERATION_RUN_TIMEOUT_SECONDS", 21600),
            patch.object(main, "load_agent_settings", return_value=main.AgentSettings(jimengMode="cli")),
            patch.object(
                main,
                "resume_dreamina_video",
                AsyncMock(
                    side_effect=main.JimengCliTaskPending(
                        "six-hour-official-submit",
                        "querying",
                    )
                ),
            ) as resume_mock,
        ):
            with self.assertRaises(main.JimengCliTaskPending):
                await main.execute_generation_task(
                    main.GenerationTask(run_id=run.id, scene_id=scene.id),
                    main.GenerationAccount(id="test-account"),
                )

        self.assertGreater(resume_mock.await_args.kwargs["timeout_seconds"], 14000)
        self.assertEqual(run.status, "generating")
        self.assertIsNone(run.creditRefundedAt)

    async def test_submitted_single_scene_timeout_refunds_and_enters_reconciliation(self):
        now = main.time.time()
        user = main.UserRecord(
            id="user-late-reconciliation",
            name="Late reconciliation user",
            email="late-reconciliation@example.com",
            passwordHash="not-used",
            creditBalance=100,
            createdAt=now,
        )
        main.save_users({user.email: user})
        scene = main.AgentRunScene(
            id="agent-late-reconciliation-scene-1",
            number="01",
            time="0:00 - 0:15",
            title="Queued upstream scene",
            prompt="A sufficiently detailed scene that remains queued at the official provider",
            duration=15,
            status="generating",
        )
        run = main.AgentRun(
            id="agent-late-reconciliation",
            userId=user.id,
            userEmail=user.email,
            status="generating",
            stage="jimeng_waiting_external",
            idea="Recover an official result after the delivery deadline",
            duration=15,
            segmentDuration=15,
            style="cinematic",
            ratio="16:9",
            creditCost=30,
            creditChargedAt=now - 61,
            scenes=[scene],
            createdAt=now - 61,
            updatedAt=now - 61,
        )
        shot = main.Shot(
            id=scene.id,
            prompt=scene.prompt,
            duration=scene.duration,
            status="generating",
            accountId="test-account",
            externalTaskId="official-submit-1",
            externalStatus="querying",
        )
        main.charge_user_credits(user.email, 30, "test debit", run_id=run.id)
        main.agent_runs[run.id] = run
        main.shots_db[shot.id] = shot

        with patch.object(main, "GENERATION_RUN_TIMEOUT_SECONDS", 60):
            self.assertTrue(main.expire_generation_run(run, now=now))
            self.assertFalse(main.expire_generation_run(run, now=now + 1))

        self.assertEqual(run.status, "reconciling")
        self.assertEqual(run.stage, "late_reconciliation")
        self.assertEqual(run.creditRefund, 30)
        self.assertEqual(shot.status, "reconciling")
        self.assertEqual(shot.externalReconciliationState, "pending")
        self.assertEqual(main.load_users()[user.email].creditBalance, 100)
        refunds = [
            item
            for item in main.get_state_store().list_credit_transactions(run_id=run.id)
            if item["type"] == "refund"
        ]
        self.assertEqual(len(refunds), 1)

    async def test_legacy_timeout_is_reconciled_to_completed_without_reversing_refund(self):
        now = main.time.time()
        user = main.UserRecord(
            id="user-legacy-late-result",
            name="Legacy late result user",
            email="legacy-late-result@example.com",
            passwordHash="not-used",
            creditBalance=100,
            createdAt=now,
        )
        main.save_users({user.email: user})
        scene = main.AgentRunScene(
            id="agent-legacy-late-result-scene-1",
            number="01",
            time="0:00 - 0:15",
            title="Legacy timed out scene",
            prompt="A sufficiently detailed legacy scene whose official result arrived late",
            duration=15,
            status="failed",
            error="视频生成超过 120 分钟，任务已自动终止",
        )
        run = main.AgentRun(
            id="agent-legacy-late-result",
            userId=user.id,
            userEmail=user.email,
            status="failed",
            stage="failed",
            idea="Recover a legacy timed out task",
            duration=15,
            segmentDuration=15,
            style="cinematic",
            ratio="16:9",
            creditCost=30,
            creditChargedAt=now - 7200,
            creditRefund=30,
            creditRefundedAt=now,
            scenes=[scene],
            error="视频生成超过 120 分钟，任务已自动终止",
            createdAt=now - 7200,
            updatedAt=now,
        )
        shot = main.Shot(
            id=scene.id,
            prompt=scene.prompt,
            duration=scene.duration,
            status="failed",
            error=scene.error,
            accountId="test-account",
            externalTaskId="legacy-official-submit",
            externalStatus="failed",
        )
        main.agent_runs[run.id] = run
        main.shots_db[shot.id] = shot

        async def successful_resume(**kwargs):
            output_file = kwargs["output_dir"] / "legacy-official-submit.mp4"
            output_file.parent.mkdir(parents=True, exist_ok=True)
            output_file.write_bytes(b"video")
            return main.JimengCliResult(
                video_url="",
                files=[str(output_file)],
                submit_id="legacy-official-submit",
            )

        with (
            patch.object(
                main.jimeng_account_pool,
                "runtime_accounts",
                return_value=[main.GenerationAccount(id="test-account")],
            ),
            patch.object(main, "resume_dreamina_video", AsyncMock(side_effect=successful_resume)) as resume_mock,
        ):
            recovered = await main.reconcile_late_official_results()

        self.assertEqual(recovered, 1)
        self.assertEqual(resume_mock.await_count, 1)
        self.assertEqual(run.status, "completed")
        self.assertEqual(run.stage, "completed")
        self.assertEqual(run.creditRefund, 30)
        self.assertEqual(shot.status, "completed")
        self.assertEqual(shot.externalReconciliationState, "completed")
        self.assertIn("legacy-official-submit.mp4", run.finalVideoUrl)

    async def test_late_downloaded_output_recovers_refunded_failed_run(self):
        user = main.UserRecord(
            id="user-late-output",
            name="迟到结果用户",
            email="late-output@example.com",
            passwordHash="not-used",
            creditBalance=100,
            createdAt=main.time.time(),
        )
        main.save_users({user.email: user})
        scene = main.AgentRunScene(
            id="agent-late-output-scene-1",
            number="01",
            time="0:00 - 0:04",
            title="迟到结果分镜",
            prompt="一个用于验证迟到结果恢复的足够长提示词",
            duration=4,
            status="failed",
            error="即梦 CLI 命令失败：未知错误",
        )
        run = main.AgentRun(
            id="agent-late-output",
            userId=user.id,
            userEmail=user.email,
            status="failed",
            stage="failed",
            idea="迟到结果恢复测试",
            duration=4,
            segmentDuration=4,
            style="写实",
            ratio="16:9",
            creditCost=10,
            creditChargedAt=main.time.time() - 10,
            creditRefund=10,
            creditRefundedAt=main.time.time(),
            scenes=[scene],
            createdAt=main.time.time(),
            updatedAt=main.time.time(),
        )
        shot = main.Shot(
            id=scene.id,
            prompt=scene.prompt,
            duration=4,
            status="failed",
            error=scene.error,
            externalTaskId="late-submit",
            externalStatus="querying",
        )
        main.agent_runs[run.id] = run
        main.shots_db[shot.id] = shot
        video_file = main.OUTPUTS_DIR / run.id / scene.id / "late-submit.mp4"
        video_file.parent.mkdir(parents=True)
        video_file.write_bytes(b"video")

        recovered = main.recover_late_downloaded_runs()

        self.assertEqual(recovered, 1)
        self.assertEqual(run.status, "assembling")
        self.assertEqual(run.stage, "assembling")
        self.assertEqual(shot.status, "completed")
        self.assertEqual(shot.externalStatus, "success")
        self.assertIsNone(shot.error)
        self.assertIn("late-submit.mp4", shot.videoUrl)
        self.assertEqual(run.creditRefund, 10)

        # Simulate a restart after the scene was persisted but before the
        # single-scene run was finalized.
        run.status = "failed"
        run.stage = "failed"
        run.error = "stale terminal marker"
        main.persist_runtime_state(run)
        self.assertEqual(main.recover_late_downloaded_runs(), 1)
        self.assertEqual(run.status, "assembling")

        with patch.object(main, "GENERATION_RUN_TIMEOUT_SECONDS", 5):
            await main.resume_persistent_tasks()

        self.assertEqual(run.status, "completed")
        self.assertEqual(run.stage, "completed")
        self.assertIn("late-submit.mp4", run.finalVideoUrl)

    async def test_post_tns_failure_retries_with_a_new_official_submission(self):
        user = main.UserRecord(
            id="user-post-tns",
            name="安全重试用户",
            email="post-tns@example.com",
            passwordHash="not-used",
            creditBalance=100,
            createdAt=main.time.time(),
        )
        main.save_users({user.email: user})
        scene = main.AgentRunScene(
            id="agent-post-tns-scene-1",
            number="01",
            time="0:00 - 0:04",
            title="安全重试分镜",
            prompt="一个用于验证内容安全后检重试的足够长提示词",
            duration=4,
            status="generating",
        )
        run = main.AgentRun(
            id="agent-post-tns",
            userId=user.id,
            userEmail=user.email,
            status="generating",
            stage="jimeng_generating",
            idea="安全重试测试",
            duration=4,
            segmentDuration=4,
            style="写实",
            ratio="9:16",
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
            externalTaskId="failed-submit",
            externalStatus="fail",
            externalQueueAhead=0,
            externalQueuePosition=1,
            externalQueueTotal=1,
        )
        main.agent_runs[run.id] = run
        main.shots_db[shot.id] = shot
        failure = main.JimengCliGenerationFailed(
            submit_id="failed-submit",
            reason="generation failed: post-TNS check did not pass",
            result={"gen_status": "fail"},
        )

        self.assertTrue(main.is_retryable_generation_error(failure))
        await main.handle_generation_failure(
            main.GenerationTask(run_id=run.id, scene_id=shot.id),
            main.GenerationAccount(id="test-account"),
            failure,
            True,
        )

        self.assertEqual(run.status, "generating")
        self.assertEqual(run.stage, "jimeng_retrying")
        self.assertEqual(shot.status, "waiting")
        self.assertIsNone(shot.externalTaskId)
        self.assertEqual(shot.externalStatus, "retrying")
        self.assertIsNone(shot.externalQueueAhead)
        self.assertIsNone(run.creditRefundedAt)

    async def test_resource_store_failure_checks_existing_task_then_replaces_it(self):
        user = main.UserRecord(
            id="user-resource-store",
            name="Resource Store User",
            email="resource-store@example.com",
            passwordHash="not-used",
            creditBalance=100,
            createdAt=main.time.time(),
        )
        main.save_users({user.email: user})
        scene = main.AgentRunScene(
            id="agent-resource-store-scene-1",
            number="01",
            time="0:00 - 0:04",
            title="Resource store retry",
            prompt="A sufficiently long prompt for resource store retry testing.",
            duration=4,
            status="generating",
        )
        run = main.AgentRun(
            id="agent-resource-store",
            userId=user.id,
            userEmail=user.email,
            status="generating",
            stage="jimeng_generating",
            idea="Resource store retry test",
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
            externalTaskId="resource-store-submit",
            externalStatus="fail",
        )
        main.agent_runs[run.id] = run
        main.shots_db[shot.id] = shot
        failure = main.JimengCliGenerationFailed(
            submit_id="resource-store-submit",
            reason="resource store failed: ret=10017 msg=saveResourceRef fail",
            result={"gen_status": "fail"},
        )

        self.assertTrue(main.is_retryable_generation_error(failure))
        await main.handle_generation_failure(
            main.GenerationTask(run_id=run.id, scene_id=shot.id, attempt=1),
            main.GenerationAccount(id="test-account"),
            failure,
            True,
        )
        self.assertEqual(shot.externalTaskId, "resource-store-submit")
        self.assertEqual(shot.externalStatus, "verifying_failure")
        self.assertEqual(shot.status, "waiting")

        shot.status = "generating"
        await main.handle_generation_failure(
            main.GenerationTask(run_id=run.id, scene_id=shot.id, attempt=2),
            main.GenerationAccount(id="test-account"),
            failure,
            True,
        )
        self.assertIsNone(shot.externalTaskId)
        self.assertEqual(shot.externalStatus, "retrying")
        self.assertEqual(shot.status, "waiting")

    async def test_concurrency_limit_returns_scene_to_studio_queue_without_error(self):
        user = main.UserRecord(
            id="user-concurrency-queue",
            name="并发排队用户",
            email="concurrency-queue@example.com",
            passwordHash="not-used",
            creditBalance=90,
            createdAt=main.time.time(),
        )
        main.save_users({user.email: user})
        scene = main.AgentRunScene(
            id="concurrency-scene",
            number="01",
            time="0:00 - 0:04",
            title="并发排队分镜",
            prompt="一个用于验证即梦并发超限回到站内队列的测试提示词",
            duration=4,
            status="generating",
        )
        run = main.AgentRun(
            id="concurrency-run",
            userId=user.id,
            userEmail=user.email,
            status="generating",
            stage="jimeng_generating",
            idea="并发超限排队测试",
            duration=4,
            segmentDuration=4,
            style="写实",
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
        failure = main.JimengCliConcurrencyLimited(
            "api error: ret=1310, message=ExceedConcurrencyLimit"
        )

        self.assertTrue(main.is_retryable_generation_error(failure))
        await main.handle_generation_failure(
            main.GenerationTask(run_id=run.id, scene_id=shot.id, owner_id=user.id),
            main.GenerationAccount(id="test-account"),
            failure,
            True,
        )

        self.assertEqual(run.status, "queued")
        self.assertEqual(run.stage, "jimeng_queued")
        self.assertIsNone(run.error)
        self.assertEqual(shot.status, "waiting")
        self.assertIsNone(shot.error)
        self.assertIsNone(shot.externalTaskId)
        self.assertIsNone(run.creditRefundedAt)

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

        with self.assertRaises(ValidationError):
            main.AgentCreatePayload(**{**valid_payload, "duration": 10})

        for valid_duration in range(5, 16):
            payload = main.AgentCreatePayload(
                **{
                    **valid_payload,
                    "creationMode": "single",
                    "duration": valid_duration,
                    "segmentDuration": valid_duration,
                }
            )
            self.assertEqual(payload.duration, valid_duration)

        with self.assertRaises(ValidationError):
            main.AgentCreatePayload(**{**valid_payload, "creationMode": "single", "duration": 16})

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

    def test_production_agent_config_accepts_valid_inline_key_and_rejects_untrusted_base_url(self):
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
        with tempfile.TemporaryDirectory() as temp_dir:
            settings_file = Path(temp_dir) / "agent_settings.json"
            with (
                patch.object(main, "IS_PRODUCTION", True),
                patch.object(main, "SETTINGS_FILE", settings_file),
                patch.object(main, "DEEPSEEK_ALLOWED_HOSTS", {"api.deepseek.com"}),
                patch.object(
                    main,
                    "validate_deepseek_credentials",
                    return_value=["deepseek-v4-flash", "deepseek-v4-pro"],
                ) as validate_mock,
                patch.dict(main.os.environ, {"DEEPSEEK_API_KEY": ""}, clear=False),
            ):
                saved = main.update_agent_config(
                    main.AgentSettingsUpdate(**base_payload, deepseekApiKey="secret-key"),
                    admin,
                )
                self.assertTrue(saved.deepseekApiKeySet)
                validate_mock.assert_called_once_with(
                    "https://api.deepseek.com",
                    "secret-key",
                    "deepseek-chat",
                )
                persisted = json.loads(settings_file.read_text(encoding="utf-8"))
                self.assertEqual(persisted["deepseekApiKey"], "secret-key")
                self.assertEqual(main.load_agent_settings().deepseekApiKey, "secret-key")

                with self.assertRaises(HTTPException) as base_url_error:
                    main.update_agent_config(
                        main.AgentSettingsUpdate(
                            **{**base_payload, "deepseekBaseUrl": "https://example.invalid"}
                        ),
                        admin,
                    )

                with patch.dict(main.os.environ, {"DEEPSEEK_API_KEY": "environment-key"}):
                    self.assertEqual(main.load_agent_settings().deepseekApiKey, "environment-key")

        self.assertEqual(base_url_error.exception.status_code, 400)

    def test_agent_config_does_not_persist_invalid_deepseek_key(self):
        admin = main.UserRecord(
            id="admin-invalid-key",
            name="管理员",
            email="admin-invalid-key@example.com",
            passwordHash="not-used",
            role="admin",
            createdAt=main.time.time(),
        )
        payload = main.AgentSettingsUpdate(
            deepseekBaseUrl="https://api.deepseek.com",
            deepseekModel="deepseek-v4-flash",
            deepseekApiKey="invalid-key",
            jimengMode="cli",
            jimengModel="seedance2.0fast",
            jimengRegion="cn",
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            settings_file = Path(temp_dir) / "agent_settings.json"
            with (
                patch.object(main, "SETTINGS_FILE", settings_file),
                patch.object(
                    main,
                    "validate_deepseek_credentials",
                    side_effect=ValueError("DeepSeek API Key 验证失败，请检查密钥是否正确"),
                ),
            ):
                with self.assertRaises(HTTPException) as key_error:
                    main.update_agent_config(payload, admin)

            self.assertEqual(key_error.exception.status_code, 400)
            self.assertFalse(settings_file.exists())

    def test_deepseek_credential_validation_checks_models_without_exposing_key(self):
        model_response = main.httpx.Response(
            200,
            json={
                "object": "list",
                "data": [
                    {"id": "deepseek-v4-flash"},
                    {"id": "deepseek-v4-pro"},
                ],
            },
        )
        with patch.object(main.httpx, "get", return_value=model_response) as get_mock:
            models = main.validate_deepseek_credentials(
                "https://api.deepseek.com",
                "private-key",
                "deepseek-v4-flash",
            )

        self.assertEqual(models, ["deepseek-v4-flash", "deepseek-v4-pro"])
        self.assertEqual(get_mock.call_args.args[0], "https://api.deepseek.com/models")
        self.assertNotIn("private-key", str(models))

        with patch.object(main.httpx, "get", return_value=main.httpx.Response(401)):
            with self.assertRaisesRegex(ValueError, "API Key 验证失败"):
                main.validate_deepseek_credentials(
                    "https://api.deepseek.com",
                    "invalid-key",
                    "deepseek-v4-flash",
                )

    async def test_qq_group_notification_uses_official_token_and_message_endpoints(self):
        settings = main.NotificationSettings(
            qqBotEnabled=True,
            qqBotAppId="123456",
            qqBotClientSecret="client-secret",
            qqBotGroupOpenId="group/open-id",
        )
        token_client = FakeQQClient([
            FakeQQResponse({"access_token": "qq-access-token", "expires_in": "7200"}),
        ])
        main._qq_access_token_cache.update(
            {"credentialKey": None, "accessToken": None, "expiresAt": 0.0}
        )
        with patch.object(main.httpx, "AsyncClient", return_value=token_client):
            token = await main.get_qq_bot_access_token(settings, force_refresh=True)

        self.assertEqual(token, "qq-access-token")
        self.assertEqual(token_client.posts[0][0][0], main.QQ_BOT_TOKEN_URL)
        self.assertEqual(
            token_client.posts[0][1]["json"],
            {"appId": "123456", "clientSecret": "client-secret"},
        )

        message_client = FakeQQClient([FakeQQResponse({"id": "message-1"})])
        with patch.object(main.httpx, "AsyncClient", return_value=message_client):
            result = await main.send_qq_group_message("新的充值申请", settings=settings)

        self.assertEqual(result["id"], "message-1")
        request_args, request_kwargs = message_client.posts[0]
        self.assertEqual(
            request_args[0],
            f"{main.QQ_BOT_API_BASE}/v2/groups/group%2Fopen-id/messages",
        )
        self.assertEqual(request_kwargs["headers"]["Authorization"], "QQBot qq-access-token")
        self.assertEqual(request_kwargs["json"], {"content": "新的充值申请", "msg_type": 0})

    async def test_qq_group_notification_stops_after_configured_attempt_limit(self):
        store = main.get_state_store()
        store.enqueue_notification_delivery(
            {
                "id": "delivery-retry-limit",
                "eventKey": "recharge:req-retry-limit:pending:qq_group",
                "channel": "qq_group",
                "payload": {"content": "测试失败重试"},
                "nextAttemptAt": 0,
            }
        )
        settings = main.NotificationSettings(
            qqBotEnabled=True,
            qqBotAppId="123456",
            qqBotClientSecret="client-secret",
            qqBotGroupOpenId="group-open-id",
        )

        with (
            patch.object(main, "load_notification_settings", return_value=settings),
            patch.object(main, "QQ_NOTIFICATION_MAX_ATTEMPTS", 1),
            patch.object(
                main,
                "send_qq_group_message",
                new=AsyncMock(side_effect=RuntimeError("upstream unavailable")),
            ) as send_mock,
        ):
            processed = await main.process_qq_notification_deliveries()

        self.assertEqual(processed, 1)
        send_mock.assert_awaited_once()
        self.assertEqual(
            store.list_due_notification_deliveries(
                channel="qq_group",
                now=main.time.time() + 7200,
            ),
            [],
        )

    async def test_admin_can_validate_and_persist_qq_notification_config(self):
        admin = main.UserRecord(
            id="admin-qq-config",
            name="管理员",
            email="admin-qq-config@example.com",
            passwordHash="not-used",
            role="admin",
            createdAt=main.time.time(),
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            settings_file = Path(temp_dir) / "notification_settings.json"
            with (
                patch.object(main, "NOTIFICATION_SETTINGS_FILE", settings_file),
                patch.object(
                    main,
                    "get_qq_bot_access_token",
                    new=AsyncMock(return_value="validated-token"),
                ) as token_mock,
                patch.dict(
                    main.os.environ,
                    {
                        "DREAMINA_QQ_BOT_ENABLED": "",
                        "DREAMINA_QQ_BOT_APP_ID": "",
                        "DREAMINA_QQ_BOT_CLIENT_SECRET": "",
                        "DREAMINA_QQ_BOT_GROUP_OPEN_ID": "",
                    },
                    clear=False,
                ),
            ):
                saved = await main.update_notification_config(
                    main.NotificationSettingsUpdate(
                        qqBotEnabled=True,
                        qqBotAppId="123456",
                        qqBotClientSecret="private-secret",
                        qqBotGroupOpenId="group-open-id",
                    ),
                    admin,
                )

            self.assertTrue(saved.qqBotEnabled)
            self.assertTrue(saved.qqBotClientSecretSet)
            self.assertFalse(hasattr(saved, "qqBotClientSecret"))
            token_mock.assert_awaited_once()
            persisted = json.loads(settings_file.read_text(encoding="utf-8"))
            self.assertEqual(persisted["qqBotClientSecret"], "private-secret")

    async def test_long_mode_control_blocks_long_runs_but_keeps_single_mode_open(self):
        admin = main.UserRecord(
            id="admin-long-mode-control",
            name="管理员",
            email="admin-long-mode-control@example.com",
            passwordHash="not-used",
            role="admin",
            creditBalance=100,
            createdAt=main.time.time(),
        )
        user = main.UserRecord(
            id="user-long-mode-control",
            name="普通用户",
            email="user-long-mode-control@example.com",
            passwordHash="not-used",
            creditBalance=100,
            createdAt=main.time.time(),
        )
        main.save_users({admin.email: admin, user.email: user})
        main.get_state_store().set_metadata(
            main.LONG_MODE_CONTROL_METADATA_KEY,
            {
                "enabled": False,
                "message": main.LONG_MODE_CLOSED_MESSAGE,
                "updatedAt": main.time.time(),
            },
        )

        control = main.load_submission_control()
        self.assertFalse(control.longModeEnabled)
        self.assertEqual(control.longModeMessage, main.LONG_MODE_CLOSED_MESSAGE)

        long_payload = main.AgentCreatePayload(
            creationMode="long",
            idea="应被关闭开关拦截的长片任务",
            duration=60,
            segmentDuration=15,
            style="电影感",
            ratio="16:9",
        )
        for current_user in (user, admin):
            with self.assertRaises(HTTPException) as closed_error:
                await main.create_agent_run(
                    long_payload,
                    current_user,
                    f"closed-long-{current_user.id}",
                )
            self.assertEqual(closed_error.exception.status_code, 503)
            self.assertEqual(closed_error.exception.detail, main.LONG_MODE_CLOSED_MESSAGE)

        single_payload = main.AgentCreatePayload(
            creationMode="single",
            idea="关闭长片后仍可提交的单片任务",
            duration=5,
            segmentDuration=5,
            style="电影感",
            ratio="16:9",
        )

        async def accept_tasks(_tasks, before_enqueue=None):
            if before_enqueue:
                before_enqueue()
            return 1

        with patch.object(
            self.scheduler,
            "submit_many",
            new=AsyncMock(side_effect=accept_tasks),
        ):
            single_run = await main.create_agent_run(
                single_payload,
                user,
                "open-single-mode-request",
            )
        self.assertEqual(single_run.creationMode, "single")
        self.assertEqual(single_run.status, "queued")

    async def test_submission_pause_notifies_users_and_blocks_only_new_user_work(self):
        admin = main.UserRecord(
            id="admin-submission-control",
            name="管理员",
            email="admin-submission-control@example.com",
            passwordHash="not-used",
            role="admin",
            createdAt=main.time.time(),
        )
        user = main.UserRecord(
            id="user-submission-control",
            name="普通用户",
            email="user-submission-control@example.com",
            passwordHash="not-used",
            creditBalance=100,
            createdAt=main.time.time(),
        )
        disabled_user = main.UserRecord(
            id="user-disabled-submission-control",
            name="停用用户",
            email="disabled-submission-control@example.com",
            passwordHash="not-used",
            status="disabled",
            createdAt=main.time.time(),
        )
        main.save_users(
            {
                admin.email: admin,
                user.email: user,
                disabled_user.email: disabled_user,
            }
        )
        payload = main.AgentCreatePayload(
            idea="验证维护开关下的任务提交",
            duration=15,
            segmentDuration=15,
            style="电影感",
            ratio="16:9",
        )

        async def accept_tasks(_tasks, before_enqueue=None):
            if before_enqueue:
                before_enqueue()
            return 1

        with patch.object(
            self.planning_scheduler,
            "submit_many",
            new=AsyncMock(side_effect=accept_tasks),
        ):
            existing = await main.create_agent_run(payload, user, "pause-existing-request")

            paused = await main.update_submission_control(
                main.SubmissionControlUpdate(paused=True),
                admin,
            )
            repeated_pause = await main.update_submission_control(
                main.SubmissionControlUpdate(paused=True),
                admin,
            )

            self.assertTrue(paused.paused)
            self.assertEqual(paused.notifiedUsers, 1)
            self.assertEqual(repeated_pause.notifiedUsers, 0)
            notifications = main.get_state_store().list_notifications(
                recipient_user_id=user.id,
            )
            self.assertEqual(len(notifications), 1)
            self.assertEqual(notifications[0]["type"], "submission_paused")
            self.assertEqual(notifications[0]["message"], main.SUBMISSION_PAUSED_MESSAGE)
            self.assertEqual(
                main.get_state_store().list_notifications(
                    recipient_user_id=disabled_user.id,
                ),
                [],
            )

            idempotent_retry = await main.create_agent_run(
                payload,
                user,
                "pause-existing-request",
            )
            self.assertEqual(idempotent_retry.id, existing.id)

            with self.assertRaises(HTTPException) as paused_error:
                await main.create_agent_run(payload, user, "pause-blocked-request")
            self.assertEqual(paused_error.exception.status_code, 503)
            self.assertEqual(paused_error.exception.detail, main.SUBMISSION_PAUSED_MESSAGE)

            admin_run = await main.create_agent_run(payload, admin, "pause-admin-request")
            self.assertEqual(admin_run.userId, admin.id)

            resumed = await main.update_submission_control(
                main.SubmissionControlUpdate(paused=False),
                admin,
            )
            self.assertFalse(resumed.paused)
            user_run = await main.create_agent_run(payload, user, "pause-resumed-request")
            self.assertEqual(user_run.userId, user.id)

    async def test_submission_pause_blocks_first_storyboard_confirmation(self):
        admin = main.UserRecord(
            id="admin-confirm-pause",
            name="管理员",
            email="admin-confirm-pause@example.com",
            passwordHash="not-used",
            role="admin",
            createdAt=main.time.time(),
        )
        user = main.UserRecord(
            id="user-confirm-pause",
            name="普通用户",
            email="user-confirm-pause@example.com",
            passwordHash="not-used",
            creditBalance=100,
            createdAt=main.time.time(),
        )
        main.save_users({admin.email: admin, user.email: user})
        scene = main.AgentRunScene(
            id="agent-confirm-pause-scene-1",
            number="01",
            time="0:00 - 0:15",
            title="镜头一",
            prompt="一段足够长的待确认分镜视频提示词",
            duration=15,
        )
        candidate = main.AgentStoryboardCandidate(
            id="candidate-confirm-pause",
            title="维护确认测试",
            summary="验证维护状态会拦截首次确认",
            scenes=[scene],
        )
        run = main.AgentRun(
            id="agent-confirm-pause",
            userId=user.id,
            userEmail=user.email,
            status="awaiting_confirmation",
            stage="awaiting_confirmation",
            idea="等待确认的任务",
            duration=15,
            segmentDuration=15,
            style="电影感",
            ratio="16:9",
            candidates=[candidate],
            createdAt=main.time.time(),
            updatedAt=main.time.time(),
        )
        main.agent_runs[run.id] = run
        main.persist_runtime_state(run)
        await main.update_submission_control(
            main.SubmissionControlUpdate(paused=True),
            admin,
        )

        with self.assertRaises(HTTPException) as paused_error:
            await main.confirm_agent_run(
                run.id,
                main.AgentConfirmPayload(
                    candidateId=candidate.id,
                    scenes=[
                        main.AgentSceneEdit(
                            title=scene.title,
                            prompt=scene.prompt,
                            duration=scene.duration,
                        )
                    ],
                ),
                user,
            )

        self.assertEqual(paused_error.exception.status_code, 503)
        self.assertEqual(paused_error.exception.detail, main.SUBMISSION_PAUSED_MESSAGE)
        self.assertIsNone(main.agent_runs[run.id].creditChargedAt)

    def test_admin_task_history_is_persistent_scoped_and_newest_first(self):
        admin = main.UserRecord(
            id="admin-task-history",
            name="管理员",
            email="admin-task-history@example.com",
            passwordHash="not-used",
            role="admin",
            createdAt=main.time.time(),
        )
        user = main.UserRecord(
            id="user-task-history",
            name="任务用户",
            email="user-task-history@example.com",
            passwordHash="not-used",
            createdAt=main.time.time(),
        )
        main.save_users({admin.email: admin, user.email: user})
        store = main.get_state_store()
        for run_id, owner, created_at, idea in (
            ("agent-history-old", user, 1000.0, "较早提交的完整创意内容"),
            ("agent-history-new", admin, 2000.0, "较晚提交的完整创意内容"),
        ):
            store.upsert_agent_run(
                {
                    "id": run_id,
                    "userId": owner.id,
                    "userEmail": owner.email,
                    "status": "completed",
                    "stage": "completed",
                    "idea": idea,
                    "duration": 15,
                    "segmentDuration": 15,
                    "style": "电影感",
                    "ratio": "16:9",
                    "createdAt": created_at,
                    "updatedAt": 3000.0 - created_at,
                }
            )

        client = TestClient(main.app)
        user_response = client.get(
            "/admin/agent/runs",
            headers={"Authorization": f"Bearer {main.create_auth_token(user.email)}"},
        )
        self.assertEqual(user_response.status_code, 403)

        admin_response = client.get(
            "/admin/agent/runs?limit=10",
            headers={"Authorization": f"Bearer {main.create_auth_token(admin.email)}"},
        )
        self.assertEqual(admin_response.status_code, 200)
        tasks = admin_response.json()
        self.assertEqual([item["id"] for item in tasks], ["agent-history-new", "agent-history-old"])
        self.assertEqual(tasks[0]["idea"], "较晚提交的完整创意内容")
        self.assertEqual(tasks[0]["createdAt"], 2000.0)

        control_response = client.get("/submission-control")
        self.assertEqual(control_response.status_code, 200)
        self.assertFalse(control_response.json()["paused"])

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
    async def test_persistent_external_poll_does_not_consume_attempt_limit(self):
        attempts = []

        class ExternalPending(RuntimeError):
            retry_without_attempt_limit = True

        async def executor(task, _account):
            attempts.append(task.attempt)
            if len(attempts) < 3:
                raise ExternalPending("still pending")

        scheduler = GenerationScheduler(
            accounts=[GenerationAccount(id="primary")],
            executor=executor,
            retry_predicate=lambda exc: isinstance(exc, ExternalPending),
            max_attempts=1,
            retry_base_seconds=0.01,
            max_pending=10,
        )
        try:
            await scheduler.submit_many([GenerationTask(run_id="run", scene_id="scene")])
            await scheduler.wait_idle(timeout=5)
        finally:
            await scheduler.stop()

        self.assertEqual(attempts, [1, 1, 1])
        self.assertEqual(scheduler.snapshot()["completed"], 1)

    async def test_upstream_concurrency_limit_requeues_immediately_without_attempt_limit(self):
        attempts = []
        failure_handled = asyncio.Event()
        release_success = asyncio.Event()

        async def executor(task, _account):
            attempts.append(task.attempt)
            if len(attempts) == 1:
                raise main.JimengCliConcurrencyLimited(
                    "ret=1310, message=ExceedConcurrencyLimit",
                    retry_delay_seconds=0.1,
                )
            await release_success.wait()

        async def failure_handler(_task, _account, _exc, will_retry):
            self.assertTrue(will_retry)
            failure_handled.set()

        scheduler = GenerationScheduler(
            accounts=[GenerationAccount(id="primary")],
            executor=executor,
            failure_handler=failure_handler,
            retry_predicate=lambda exc: isinstance(exc, main.JimengCliConcurrencyLimited),
            max_attempts=1,
            retry_base_seconds=60,
            max_pending=10,
        )
        try:
            await scheduler.submit_many(
                [GenerationTask(run_id="run", scene_id="scene", owner_id="user")]
            )
            await asyncio.wait_for(failure_handled.wait(), timeout=1)
            details = None
            for _ in range(20):
                details = scheduler.queue_details("run")
                if details and details["position"] == 1:
                    break
                await asyncio.sleep(0.01)

            self.assertIsNotNone(details)
            self.assertEqual(details["position"], 1)
            self.assertEqual(details["usersAhead"], 0)
            self.assertEqual(scheduler.snapshot()["retrying"], 0)
            release_success.set()
            await scheduler.wait_idle(timeout=5)
        finally:
            release_success.set()
            await scheduler.stop()

        self.assertEqual(attempts, [1, 1])
        self.assertEqual(scheduler.snapshot()["completed"], 1)

    async def test_queue_details_reports_fifo_position_and_eta_for_run(self):
        release = asyncio.Event()
        started = asyncio.Event()

        async def executor(task, account):
            started.set()
            await release.wait()

        scheduler = GenerationScheduler(
            accounts=[GenerationAccount(id="primary", max_concurrency=1)],
            executor=executor,
            max_pending=10,
            estimated_task_seconds=90,
        )
        try:
            await scheduler.submit_many(
                [
                    GenerationTask(run_id="active-run", scene_id="active"),
                    GenerationTask(run_id="other-run", scene_id="other"),
                    GenerationTask(run_id="target-run", scene_id="target-1"),
                    GenerationTask(run_id="target-run", scene_id="target-2"),
                ]
            )
            await asyncio.wait_for(started.wait(), timeout=1)

            details = scheduler.queue_details("target-run")
            self.assertIsNotNone(details)
            self.assertEqual(scheduler.active_run_ids(), ["active-run"])
            self.assertEqual(details["position"], 2)
            self.assertEqual(details["total"], 3)
            self.assertEqual(details["tasksAhead"], 1)
            self.assertEqual(details["usersAhead"], 2)
            self.assertEqual(details["runQueued"], 2)
            self.assertEqual(details["runActive"], 0)
            self.assertEqual(details["concurrency"], 1)
            self.assertEqual(details["estimatedWaitSeconds"], 180)
        finally:
            release.set()
            await scheduler.wait_idle(timeout=5)
            await scheduler.stop()

    async def test_queue_details_tracks_active_task_and_disappears_when_settled(self):
        release = asyncio.Event()
        started = asyncio.Event()

        async def executor(task, account):
            started.set()
            await release.wait()

        scheduler = GenerationScheduler(
            accounts=[GenerationAccount(id="primary")],
            executor=executor,
            max_pending=2,
        )
        try:
            await scheduler.submit_many([GenerationTask(run_id="target-run", scene_id="scene")])
            await asyncio.wait_for(started.wait(), timeout=1)

            details = scheduler.queue_details("target-run")
            self.assertIsNotNone(details)
            self.assertIsNone(details["position"])
            self.assertEqual(details["total"], 0)
            self.assertEqual(details["runActive"], 1)
            self.assertEqual(details["estimatedWaitSeconds"], 0)

            release.set()
            await scheduler.wait_idle(timeout=5)
            self.assertIsNone(scheduler.queue_details("target-run"))
        finally:
            release.set()
            await scheduler.stop()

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
