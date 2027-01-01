"""End-to-end tests for AI 导演 full-autonomy mode and user-scoped studio tools."""

import base64
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend import (
    account_service,
    agent_service,
    app_config,
    billing_service,
    follow_up_service,
    history_service,
    main,
    novel_provider,
    studio_actions,
    studio_agent,
    studio_inspiration,
    video_service,
)
from backend.schemas import AgentRun, AgentRunScene, Shot, UploadedReference
from backend.test_studio_actions import StudioActionTestBase
from backend.test_studio_agent import IsolatedDataMixin, ScriptedModel, chat_body, user_message

# Distinct decodable 1x1 RGBA fixtures for disk-backed image tests.
TINY_PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVR4nGP4DwQACfsD/fteaysAAAAASUVORK5CYII=")
BLUE_PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGNgYPj/HwADAgH/5ncLrgAAAABJRU5ErkJggg==")


class DirectorExecutionModeHttpTest(IsolatedDataMixin, unittest.TestCase):
    def setUp(self):
        self.start_isolated_data()
        self.addCleanup(self.stop_isolated_data)
        self.client = TestClient(main.app)
        self.alice = self.add_user("auto-alice", "auto-alice@example.com", balance=500)
        self.config_patch = patch.object(app_config, "STUDIO_AGENT_ENABLED", True)
        self.config_patch.start()
        self.addCleanup(self.config_patch.stop)

    def auth(self, user):
        return {"Authorization": f"Bearer {main.create_auth_token(user.email, user.tokenVersion)}"}

    def post_chat(self, user, body, model):
        with patch.object(studio_agent, "build_model", return_value=model.model()):
            return self.client.post("/studio-agent/chat", json=body, headers=self.auth(user))

    def test_execution_mode_persists_and_injects_auto_instructions(self):
        model = ScriptedModel(["收到，已开启全托管模式"])
        body = {**chat_body("conv-auto-mode-1", [user_message("帮我拍一支咖啡短片")]), "executionMode": "auto"}
        res = self.post_chat(self.alice, body, model)
        self.assertEqual(res.status_code, 200)
        self.assertIn(studio_agent.AUTO_EXECUTION_INSTRUCTIONS, model.seen_instructions[0])

        conv = self.client.get("/studio-agent/conversations/conv-auto-mode-1", headers=self.auth(self.alice)).json()
        self.assertEqual(conv["executionMode"], "auto")

        paged = self.client.get(
            "/studio-agent/conversations/conv-auto-mode-1?limit=20", headers=self.auth(self.alice),
        ).json()
        self.assertEqual(paged["executionMode"], "auto")

        act = self.client.get(
            "/studio-agent/conversations/conv-auto-mode-1/activity", headers=self.auth(self.alice),
        ).json()
        self.assertEqual(act["executionMode"], "auto")

        # Switching back to confirm persists and removes auto instructions.
        model2 = ScriptedModel(["已切回确认模式"])
        body2 = {**chat_body("conv-auto-mode-1", [user_message("先别生成")]), "executionMode": "confirm"}
        res2 = self.post_chat(self.alice, body2, model2)
        self.assertEqual(res2.status_code, 200)
        self.assertNotIn(studio_agent.AUTO_EXECUTION_INSTRUCTIONS, model2.seen_instructions[0])
        conv2 = self.client.get("/studio-agent/conversations/conv-auto-mode-1", headers=self.auth(self.alice)).json()
        self.assertEqual(conv2["executionMode"], "confirm")

    def test_legacy_chat_without_execution_mode_keeps_confirm_default(self):
        model = ScriptedModel(["好的"])
        res = self.post_chat(self.alice, chat_body("conv-legacy-mode-1", [user_message("你好")]), model)
        self.assertEqual(res.status_code, 200)
        self.assertNotIn(studio_agent.AUTO_EXECUTION_INSTRUCTIONS, model.seen_instructions[0])
        conv = self.client.get("/studio-agent/conversations/conv-legacy-mode-1", headers=self.auth(self.alice)).json()
        self.assertIsNone(conv["executionMode"])


class DirectorAutonomyWorkflowTest(StudioActionTestBase, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.start_actions()
        self.alice = self.add_user("work-alice", "work-alice@example.com", balance=500)
        self.bob = self.add_user("work-bob", "work-bob@example.com", balance=500)
        self.conv_id = "conv-autonomy-01"
        main.get_state_store().create_studio_conversation(
            conversation_id=self.conv_id, user_id=self.alice.id, title="新对话",
        )
        self.auto_ctx = SimpleNamespace(
            deps=studio_agent.StudioAgentDeps(user=self.alice, conversation_id=self.conv_id, execution_mode="auto"),
            messages=[],
        )
        self.confirm_ctx = SimpleNamespace(
            deps=studio_agent.StudioAgentDeps(user=self.alice, conversation_id=self.conv_id, execution_mode="confirm"),
            messages=[],
        )
        self.bob_auto_ctx = SimpleNamespace(
            deps=studio_agent.StudioAgentDeps(user=self.bob, conversation_id="conv-bob-01", execution_mode="auto"),
            messages=[],
        )

    async def asyncTearDown(self):
        self.stop_actions()

    def _request_removal(self, text):
        main.get_state_store().set_studio_conversation_options(
            conversation_id=self.conv_id, user_id=self.alice.id,
            reasoning_effort="high", execution_mode="auto",
        )
        self.auto_ctx.deps.current_brief = text
        return self.auto_ctx

    def _make_shot(self, title="开场镜头", prompt="清晨阳光洒在木质咖啡馆吧台上，蒸汽缓缓升起，固定中景镜头"):
        return studio_actions.PlanShotInput(
            title=title,
            task_type="text2video",
            prompt=prompt,
            model="seedance2.0fast",
            ratio="16:9",
            resolution="720p",
            duration=5,
        )

    def _create_stored_image_run(self, run_id: str, owner, *, status="completed") -> AgentRun:
        output_dir = app_config.OUTPUTS_DIR / run_id
        output_dir.mkdir(parents=True, exist_ok=True)
        image_file = output_dir / "out.png"
        image_file.write_bytes(TINY_PNG)
        url = f"/outputs/{run_id}/out.png"
        now = time.time()
        run = AgentRun(
            id=run_id,
            userId=owner.id,
            userEmail=owner.email,
            status=status,
            stage="completed" if status == "completed" else "failed",
            progress=100 if status == "completed" else 0,
            creationMode="single",
            taskType="text2image",
            idea="银发少女角色定妆照",
            duration=0,
            style="电影感",
            ratio="16:9",
            jimengModel="5.0",
            resolution="2k",
            mediaType="image",
            finalVideoUrl=url,
            creditCost=4,
            scenes=[
                AgentRunScene(
                    id=f"{run_id}-scene-1",
                    number="01",
                    time="00:00 - 00:00",
                    title="文生图",
                    prompt="银发少女角色定妆照",
                    duration=0,
                    status=status,
                    progress=100 if status == "completed" else 0,
                    mediaType="image",
                    videoUrl=url,
                    mediaUrls=[url],
                )
            ],
            createdAt=now,
            updatedAt=now,
        )
        main.get_state_store().upsert_agent_run(agent_service.agent_run_storage_payload(run))
        main.agent_runs[run.id] = run
        return run

    def _create_stored_video_run(
        self, run_id: str, owner, *, status="completed", resolution="720p", model="seedance2.0fast",
    ) -> AgentRun:
        output_dir = app_config.OUTPUTS_DIR / run_id
        output_dir.mkdir(parents=True, exist_ok=True)
        video_file = output_dir / "clip.mp4"
        video_file.write_bytes(b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom")
        url = f"/outputs/{run_id}/clip.mp4"
        now = time.time()
        scene_id = f"{run_id}-scene-1"
        run = AgentRun(
            id=run_id,
            userId=owner.id,
            userEmail=owner.email,
            status=status,
            stage="completed" if status == "completed" else status,
            progress=100 if status == "completed" else 20,
            creationMode="single",
            taskType="text2video",
            idea="雨夜霓虹街道慢镜头",
            style="电影感",
            duration=5,
            ratio="16:9",
            jimengModel=model,
            resolution=resolution,
            mediaType="video",
            finalVideoUrl=url if status == "completed" else None,
            creditCost=10,
            scenes=[
                AgentRunScene(
                    id=scene_id,
                    number="01",
                    time="00:00 - 00:05",
                    title="文生视频",
                    prompt="雨夜霓虹街道慢镜头",
                    duration=5,
                    status=status,
                    progress=100 if status == "completed" else 20,
                    mediaType="video",
                    videoUrl=url if status == "completed" else None,
                )
            ],
            createdAt=now,
            updatedAt=now,
        )
        shot = Shot(
            id=scene_id,
            prompt="雨夜霓虹街道慢镜头",
            duration=5,
            engine="jimeng",
            status=status,
            progress=100 if status == "completed" else 20,
            mediaType="video",
            videoUrl=url if status == "completed" else None,
        )
        main.get_state_store().upsert_agent_run(agent_service.agent_run_storage_payload(run))
        main.get_state_store().upsert_shot(shot.model_dump(), default_run_id=run.id)
        main.agent_runs[run.id] = run
        main.shots_db[shot.id] = shot
        return run

    def _create_uploaded_image(self, ref_id: str, owner, *, name="德蕾琪娜.png", in_library=False) -> UploadedReference:
        user_dir = app_config.UPLOADS_DIR / owner.id
        user_dir.mkdir(parents=True, exist_ok=True)
        path = user_dir / f"{ref_id}.png"
        path.write_bytes(TINY_PNG)
        ref = UploadedReference(
            id=ref_id,
            userId=owner.id,
            name=name,
            path=str(path),
            mediaType="image",
            inLibrary=in_library,
            libraryCategory="character" if in_library else None,
            sizeBytes=len(TINY_PNG),
        )
        main.uploaded_references[ref.id] = ref
        agent_service.persist_uploaded_reference(ref)
        return ref

    async def test_propose_production_plan_auto_executes_and_handles_low_balance(self):
        # Auto mode approves and dispatches immediately.
        result = await studio_agent.propose_production_plan(
            self.auto_ctx, "咖啡广告", "单镜测试", [self._make_shot()],
        )
        self.assertTrue(result["autoExecuted"])
        self.assertTrue(result["autoExecute"])
        self.assertEqual(result["status"], studio_actions.STATUS_RUNNING)
        self.assertIsNotNone(result["shots"][0]["run"])

        # Confirm mode still stops at pending without spending credits.
        confirm_res = await studio_agent.propose_production_plan(
            self.confirm_ctx, "待确认方案", "单镜测试", [self._make_shot()],
        )
        self.assertNotIn("autoExecuted", confirm_res)
        self.assertEqual(confirm_res["status"], studio_actions.STATUS_PENDING)
        self.assertIsNone(confirm_res["shots"][0]["run"])

        # Insufficient balance in auto mode keeps the pending card and explains the error.
        poor = self.add_user("poor-user", "poor@example.com", balance=0)
        poor_ctx = SimpleNamespace(
            deps=studio_agent.StudioAgentDeps(user=poor, conversation_id="conv-poor-1", execution_mode="auto"),
            messages=[],
        )
        poor_res = await studio_agent.propose_production_plan(
            poor_ctx, "余额不足方案", "测试", [self._make_shot()],
        )
        self.assertFalse(poor_res["autoExecuted"])
        self.assertIn("积分不足", poor_res["autoExecuteError"])
        self.assertEqual(poor_res["status"], studio_actions.STATUS_PENDING)

    async def test_same_price_edit_during_automatic_plan_approval_keeps_the_new_draft_unpaid(self):
        approve = studio_actions.approve

        async def change_then_approve(action_id, user, **options):
            await studio_actions.edit_plan_shot(
                action_id, 0, user, studio_actions.ShotEdit(title="另一端的新草稿", prompt="月光下的海岸，海浪轻轻拍打岸边"),
            )
            return await approve(action_id, user, **options)

        with patch.object(studio_actions, "approve", side_effect=change_then_approve):
            plan = await studio_agent.propose_production_plan(
                self.auto_ctx, "咖啡广告", "单镜测试", [self._make_shot()],
            )
        self.assertFalse(plan["autoExecuted"])
        self.assertEqual((plan["status"], plan["shots"][0]["title"]), ("pending", "另一端的新草稿"))
        self.assertIn("更新", plan["autoExecuteError"])
        self.assertEqual((len(self.scheduler.tasks), self.balance(self.alice)), (0, 500))

    async def test_same_price_edit_after_director_rewrite_is_not_automatically_approved(self):
        plan = await studio_agent.propose_production_plan(
            self.confirm_ctx, "咖啡广告", "单镜测试", [self._make_shot()],
        )
        dispatch = studio_actions.auto_dispatch_edited_shot

        async def change_then_dispatch(action_id, index, user, **options):
            await studio_actions.edit_plan_shot(
                action_id, index, user, studio_actions.ShotEdit(title="另一端的新草稿", prompt="月光下的海岸，海浪轻轻拍打岸边"),
            )
            return await dispatch(action_id, index, user, **options)

        with patch.object(studio_actions, "auto_dispatch_edited_shot", side_effect=change_then_dispatch):
            revised = await studio_agent.revise_plan_shot(
                self.auto_ctx, plan["actionId"], 1, studio_actions.DirectorShotEdit(prompt="咖啡师端上刚做好的拉花咖啡"), submit=True,
            )
        self.assertFalse(revised["autoExecuted"])
        self.assertEqual((revised["status"], revised["shots"][0]["title"]), ("pending", "另一端的新草稿"))
        self.assertIn("更新", revised["autoExecuteError"])
        self.assertEqual((len(self.scheduler.tasks), self.balance(self.alice)), (0, 500))

    async def test_switching_to_confirm_after_quote_prevents_automatic_plan_approval(self):
        approve = studio_actions.approve

        async def switch_then_approve(action_id, user, **options):
            main.get_state_store().set_studio_conversation_options(
                conversation_id=self.conv_id, user_id=user.id, execution_mode="confirm", reasoning_effort="high",
            )
            return await approve(action_id, user, **options)

        with patch.object(studio_actions, "approve", side_effect=switch_then_approve):
            plan = await studio_agent.propose_production_plan(
                self.auto_ctx, "咖啡广告", "单镜测试", [self._make_shot()],
            )
        self.assertFalse(plan["autoExecuted"])
        self.assertIn("全托管", plan["autoExecuteError"])
        self.assertEqual((len(self.scheduler.tasks), self.balance(self.alice)), (0, 500))
        await studio_actions.approve(plan["actionId"], self.alice, expected_credits=plan["totalCredits"])
        self.assertEqual(len(self.scheduler.tasks), 1)

    async def test_running_shot_rewrite_does_not_auto_approve_a_price_increase(self):
        plan = await studio_agent.propose_production_plan(
            self.auto_ctx, "咖啡广告", "单镜测试", [self._make_shot()],
        )
        run = main.agent_runs[plan["shots"][0]["run"]["id"]]
        run.status = run.scenes[0].status = "completed"
        main.get_state_store().upsert_agent_run(agent_service.agent_run_storage_payload(run))
        dispatch = studio_actions.auto_dispatch_edited_shot
        before = self.balance(self.alice)

        async def increase_then_dispatch(*args, **options):
            pricing = billing_service.load_generation_pricing()
            pricing.videoModels["seedance2.0fast"] += 7
            billing_service.save_generation_pricing(pricing)
            return await dispatch(*args, **options)

        with patch.object(studio_actions, "auto_dispatch_edited_shot", side_effect=increase_then_dispatch):
            revised = await studio_agent.revise_plan_shot(
                self.auto_ctx, plan["actionId"], 1, studio_actions.DirectorShotEdit(prompt="咖啡师端上刚做好的拉花咖啡"), submit=True,
            )
        self.assertFalse(revised["autoExecuted"])
        self.assertIn("积分", revised["autoExecuteError"])
        self.assertEqual(revised["remainingCredits"], plan["totalCredits"] + 7)
        await studio_actions.dispatch_running_plans()
        self.assertEqual((len(self.scheduler.tasks), self.balance(self.alice)), (1, before))

    async def test_legacy_approval_without_price_still_pauses_before_charging_an_increase(self):
        plan = await studio_agent.propose_production_plan(
            self.confirm_ctx, "咖啡广告", "单镜测试", [self._make_shot()],
        )
        pricing = billing_service.load_generation_pricing()
        pricing.videoModels["seedance2.0fast"] += 7
        billing_service.save_generation_pricing(pricing)
        with self.assertRaises(HTTPException) as raised:
            await studio_actions.approve(plan["actionId"], self.alice)
        self.assertEqual(raised.exception.status_code, 409)
        self.assertEqual((len(self.scheduler.tasks), self.balance(self.alice)), (0, 500))
        current = studio_actions.action_view(studio_actions.get_owned_action(plan["actionId"], self.alice), self.alice)
        self.assertEqual(current["remainingCredits"], plan["totalCredits"] + 7)
        await studio_actions.approve(plan["actionId"], self.alice)
        self.assertEqual((len(self.scheduler.tasks), self.balance(self.alice)), (1, 500 - current["remainingCredits"]))

    async def test_two_phase_plan_auto_advances_references_to_video(self):
        ref_input = studio_actions.ReferenceImageInput(
            key="hero",
            title="银发女主角",
            prompt="银发短发少女身穿白色礼服站在阳光花园中，清晰正面半身像",
            ratio="16:9",
            model="5.0",
        )
        video_shot = studio_actions.PlanShotInput(
            title="花园回眸",
            task_type="image2video",
            prompt="银发短发少女身穿白色礼服站在阳光花园中缓缓回头微笑，微风吹动发丝，推近中景",
            model="seedance2.0fast",
            ratio="16:9",
            resolution="720p",
            duration=5,
            image_ids=["asset:hero"],
        )
        result = await studio_agent.propose_production_plan(
            self.auto_ctx, "两阶段全托管", "先出图再自动转视频", [video_shot], reference_images=[ref_input],
        )
        self.assertTrue(result["autoExecuted"])
        self.assertEqual(result["phase"], studio_actions.PHASE_REFERENCES)
        self.assertEqual(result["status"], studio_actions.STATUS_RUNNING)
        ref_run_id = result["shots"][0]["run"]["id"]

        # Simulate Phase 1 image finishing on disk.
        output_dir = app_config.OUTPUTS_DIR / ref_run_id
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "hero.png").write_bytes(TINY_PNG)
        url = f"/outputs/{ref_run_id}/hero.png"
        run = main.agent_runs[ref_run_id]
        run.status = "completed"
        run.finalVideoUrl = url
        run.scenes[0].status = "completed"
        run.scenes[0].videoUrl = url
        run.scenes[0].mediaUrls = [url]
        main.get_state_store().upsert_agent_run(agent_service.agent_run_storage_payload(run))

        # Dispatching now seamlessly registers the image AND immediately launches Phase 2 video!
        await studio_actions.dispatch_plan(result["actionId"])
        after = studio_actions.action_view(
            studio_actions.get_owned_action(result["actionId"], self.alice), self.alice,
        )
        self.assertEqual(after["phase"], studio_actions.PHASE_VIDEO)
        self.assertEqual(after["status"], studio_actions.STATUS_RUNNING)
        self.assertIsNotNone(after["shots"][0]["run"])
        self.assertEqual(after["shots"][0]["run"]["mediaType"], "video")

    async def _start_reference_plan(self, *extra_shots):
        result = await studio_agent.propose_production_plan(
            self.auto_ctx, "咖啡馆", "先补图，再生成视频", [
                studio_actions.PlanShotInput(
                    title="咖啡杯", task_type="image2video", prompt="清晨的咖啡杯在桌上缓缓转动",
                    model="seedance2.0fast", ratio="16:9", resolution="720p", duration=5, image_ids=["asset:cup"],
                ),
                *extra_shots,
            ],
            reference_images=[studio_actions.ReferenceImageInput(
                key="cup", title="咖啡杯", prompt="瓷白色咖啡杯，杯口朝右", ratio="16:9", model="5.0",
            )],
        )
        self.assertTrue(result["autoExecuted"], result)
        self.assertEqual(result["phase"], "references")
        return result

    def _finish_reference(self, result):
        run_id = result["shots"][0]["run"]["id"]
        path = app_config.OUTPUTS_DIR / run_id / "cup.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(TINY_PNG)
        main.agent_runs[run_id].finalVideoUrl = agent_service.local_path_to_output_url(path)
        self.finish_run(run_id)

    async def test_edit_after_partial_reference_import_uses_the_regenerated_file_in_the_same_slot(self):
        plan = await studio_agent.propose_production_plan(
            self.auto_ctx, "咖啡馆", "两张素材先补图再合拍", [
                studio_actions.PlanShotInput(
                    title="咖啡杯", task_type="multimodal2video", prompt="@咖啡杯 放在 @咖啡馆 的木桌上",
                    model="seedance2.0fast", ratio="16:9", resolution="720p", duration=5,
                    image_ids=["asset:room", "asset:cup"], image_roles=["咖啡馆", "咖啡杯"],
                ),
            ],
            reference_images=[
                studio_actions.ReferenceImageInput(key="cup", title="咖啡杯", prompt="白瓷咖啡杯", model="5.0"),
                studio_actions.ReferenceImageInput(key="room", title="咖啡馆", prompt="木质咖啡馆", model="5.0"),
            ],
        )
        action_id = plan["actionId"]
        cup, room = plan["shots"]
        first_id = cup["generatedReferenceId"]
        self._finish_reference(plan)
        self.finish_run(room["run"]["id"])  # second output has not reached disk yet
        await studio_actions.dispatch_plan(action_id)
        paused = studio_actions.get_owned_action(action_id, self.alice)
        self.assertEqual(paused["status"], "partial")
        self.assertIn(first_id, main.uploaded_references)
        revised = await studio_actions.edit_plan_shot(
            action_id, 0, self.alice,
            studio_actions.ShotEdit(prompt="蓝色玻璃咖啡杯", expectedUpdatedAt=paused["updatedAt"]),
        )
        resumed = await studio_actions.approve(
            action_id, self.alice, phase="references", expected_credits=revised["remainingCredits"],
            expected_updated_at=revised["updatedAt"],
        )
        self.assertEqual(resumed["shots"][1]["run"]["id"], room["run"]["id"])
        self._finish_reference({"shots": [room]})
        self._finish_reference(resumed)
        new_run = main.agent_runs[resumed["shots"][0]["run"]["id"]]
        (app_config.OUTPUTS_DIR / new_run.id / "cup.png").write_bytes(BLUE_PNG)
        await studio_actions.dispatch_running_plans()
        result = studio_actions.action_view(studio_actions.get_owned_action(action_id, self.alice), self.alice)
        self.assertEqual(result["phase"], "video")
        video = main.agent_runs[result["shots"][0]["run"]["id"]]
        self.assertEqual(video.imageRoles, ["咖啡馆", "咖啡杯"])
        self.assertEqual(video.imageIds[0], room["generatedReferenceId"])
        self.assertEqual(Path(main.uploaded_references[video.imageIds[1]].path).read_bytes(), BLUE_PNG)
        self.assertNotEqual(video.imageIds[1], first_id)
        self.assertEqual(len(self.scheduler.tasks), 4)

    async def test_video_handoff_keeps_the_selected_take_without_charging_it_twice(self):
        plan = await self._start_reference_plan(self._make_shot())
        action_id = plan["actionId"]
        video, independent = plan["videoShots"]
        index = independent["index"]
        quote = studio_actions.quote_take(action_id, index, "video", self.alice)
        taken = await studio_actions.generate_take(action_id, index, "video", quote["credits"], "cup-take", self.alice)
        take_id = taken["videoShots"][1]["takes"][0]["id"]
        self.finish_run(take_id)
        await studio_actions.select_take(action_id, index, take_id, self.alice)
        before = self.balance(self.alice)
        self._finish_reference(plan)
        await studio_actions.dispatch_running_plans()
        action = studio_actions.get_owned_action(action_id, self.alice)
        opening, closing = action["payload"]["shots"][1:]
        self.assertEqual(len(self.scheduler.tasks), 3)
        self.assertEqual(self.balance(self.alice), before - video["credits"])
        self.assertEqual(main.agent_runs[opening["runId"]].imageIds, [video["references"][0]["id"]])
        self.assertEqual((closing["runId"], closing["preferredRunId"], closing["outcome"]),
                         (take_id, take_id, "succeeded"))

    async def test_switching_to_confirm_during_reference_generation_prevents_automatic_video_charge(self):
        plan = await self._start_reference_plan()
        before = self.balance(self.alice)
        main.get_state_store().set_studio_conversation_options(
            conversation_id=self.conv_id, user_id=self.alice.id, execution_mode="confirm", reasoning_effort="high",
        )
        self._finish_reference(plan)
        await studio_actions.dispatch_running_plans()
        await studio_actions.dispatch_running_plans()
        paused = studio_actions.action_view(studio_actions.get_owned_action(plan["actionId"], self.alice), self.alice)
        self.assertEqual((paused["phase"], paused["status"]), ("video", "pending"))
        self.assertEqual((len(self.scheduler.tasks), self.balance(self.alice)), (1, before))
        await studio_actions.approve(
            plan["actionId"], self.alice, phase="video", expected_credits=paused["remainingCredits"],
            expected_updated_at=paused["updatedAt"],
        )
        self.assertEqual((len(self.scheduler.tasks), self.balance(self.alice)), (2, before - paused["remainingCredits"]))

    async def test_video_handoff_requires_confirmation_if_price_went_up_during_image_generation(self):
        plan = await self._start_reference_plan()
        action_id = plan["actionId"]
        pricing = billing_service.load_generation_pricing()
        pricing.videoModels["seedance2.0fast"] += 7
        billing_service.save_generation_pricing(pricing)
        before = self.balance(self.alice)
        self._finish_reference(plan)
        await studio_actions.dispatch_running_plans()
        await studio_actions.dispatch_running_plans()
        paused = studio_actions.action_view(studio_actions.get_owned_action(action_id, self.alice), self.alice)
        self.assertEqual((paused["phase"], paused["status"]), ("video", "partial"))
        self.assertIn("积分", paused["pauseReason"])
        self.assertEqual(paused["remainingCredits"], plan["videoCredits"] + 7)
        self.assertEqual(self.balance(self.alice), before)
        self.assertEqual(len(self.scheduler.tasks), 1)
        await studio_actions.approve(
            action_id, self.alice, phase="video", expected_credits=paused["remainingCredits"],
            expected_updated_at=paused["updatedAt"],
        )
        self.assertEqual(len(self.scheduler.tasks), 2)
        self.assertEqual(self.balance(self.alice), before - paused["remainingCredits"])

    async def test_two_phase_auto_handoff_pauses_cleanly_when_video_credits_short(self):
        # Enough for Phase 1 image, not enough for Phase 2 video.
        tight = self.add_user("tight-user", "tight@example.com", balance=5)
        tight_ctx = SimpleNamespace(
            deps=studio_agent.StudioAgentDeps(user=tight, conversation_id="conv-tight-1", execution_mode="auto"),
            messages=[],
        )
        ref_input = studio_actions.ReferenceImageInput(
            key="hero", title="角色", prompt="红衣剑客站在山巅，清晰正面肖像", ratio="16:9", model="5.0",
        )
        video_shot = studio_actions.PlanShotInput(
            title="出剑", task_type="image2video",
            prompt="红衣剑客站在山巅拔剑指向天空，狂风吹起衣袂，环绕镜头",
            model="seedance2.0fast", ratio="16:9", resolution="720p", duration=5, image_ids=["asset:hero"],
        )
        result = await studio_agent.propose_production_plan(
            tight_ctx, "余额紧张两阶段", "测试", [video_shot], reference_images=[ref_input],
        )
        self.assertTrue(result["autoExecuted"])
        ref_run_id = result["shots"][0]["run"]["id"]
        output_dir = app_config.OUTPUTS_DIR / ref_run_id
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "hero.png").write_bytes(TINY_PNG)
        url = f"/outputs/{ref_run_id}/hero.png"
        run = main.agent_runs[ref_run_id]
        run.status = "completed"
        run.finalVideoUrl = url
        run.scenes[0].status = "completed"
        run.scenes[0].videoUrl = url
        run.scenes[0].mediaUrls = [url]
        main.get_state_store().upsert_agent_run(agent_service.agent_run_storage_payload(run))

        await studio_actions.dispatch_plan(result["actionId"])
        after = studio_actions.action_view(
            studio_actions.get_owned_action(result["actionId"], tight), tight,
        )
        self.assertEqual(after["phase"], studio_actions.PHASE_VIDEO)
        self.assertEqual(after["status"], studio_actions.STATUS_PARTIAL)
        self.assertIn("积分不足", after["pauseReason"])

    async def test_revise_shot_and_cancel_delete_auto_execute(self):
        plan = await studio_agent.propose_production_plan(
            self.auto_ctx, "修改测试", "单镜", [self._make_shot()],
        )
        run_id = plan["shots"][0]["run"]["id"]
        # Mark first run completed so we can revise the shot.
        run = main.agent_runs[run_id]
        run.status = "completed"
        run.scenes[0].status = "completed"
        main.get_state_store().upsert_agent_run(agent_service.agent_run_storage_payload(run))

        revised = await studio_agent.revise_plan_shot(
            self.auto_ctx,
            plan["actionId"],
            1,
            studio_actions.ShotEdit(prompt="夜晚温馨的木质咖啡馆吧台，暖黄吊灯亮起，咖啡师倒出拿铁拉花"), submit=True,
        )
        self.assertTrue(revised["autoExecuted"])
        self.assertEqual(revised["status"], studio_actions.STATUS_RUNNING)
        self.assertNotEqual(revised["shots"][0]["run"]["id"], run_id)

        # Auto cancel a queued run.
        queued_run = self._create_stored_video_run("agent-queued-auto", self.alice, status="queued")
        with patch.object(agent_service, "cancel_queued_generation_run", return_value=True):
            cancelled = await studio_agent.propose_cancel_runs(
                self._request_removal(f"取消任务 {queued_run.id}"), [queued_run.id],
            )
        self.assertTrue(cancelled["autoExecuted"])
        self.assertEqual(cancelled["status"], studio_actions.STATUS_COMPLETED)

        # Auto delete a finished run.
        done_run = self._create_stored_video_run("agent-done-auto", self.alice, status="completed")
        deleted = await studio_agent.propose_delete_runs(
            self._request_removal(f"删除任务 {done_run.id}"), [done_run.id],
        )
        self.assertTrue(deleted["autoExecuted"])
        self.assertEqual(deleted["status"], studio_actions.STATUS_COMPLETED)

    async def test_single_run_folders_and_history_tools(self):
        folder_res = await studio_agent.create_output_folder(self.auto_ctx, "宣传片素材")
        folder_key = folder_res["folder"]["key"]
        self.assertTrue(folder_key.startswith("folder:"))

        # Confirm mode blocks create_single_run.
        blocked = await studio_agent.create_single_run(
            self.confirm_ctx, "text2image", "赛博朋克城市夜景海报",
        )
        self.assertIn("error", blocked)

        # Auto mode creates run directly inside the chosen output folder.
        created = await studio_agent.create_single_run(
            self.auto_ctx, "text2image", "赛博朋克城市夜景海报", folder_key=folder_key,
        )
        self.assertTrue(created["autoExecuted"])
        self.assertEqual(created["folderKey"], folder_key)

        folders = await studio_agent.list_output_folders(self.auto_ctx)
        self.assertTrue(any(f["key"] == folder_key for f in folders["folders"]))

        renamed = await studio_agent.rename_history_group(self.auto_ctx, folder_key, "赛博朋克专集")
        self.assertEqual(renamed["name"], "赛博朋克专集")

        browsed = await studio_agent.browse_history(self.auto_ctx, query="赛博朋克")
        self.assertTrue(any(g["id"] == folder_key for g in browsed["groups"]))

        group = await studio_agent.browse_history(self.auto_ctx, group_key=folder_key)
        self.assertEqual(group["total"], 1)
        self.assertEqual(group["runs"][0]["id"], created["id"])

        # Move to unfiled & delete folder (blocked in confirm, allowed in auto).
        moved = await studio_agent.move_runs_to_folder(self.auto_ctx, [created["id"]], "folder:unfiled")
        self.assertEqual(moved["moved"], 1)
        self.assertTrue((await studio_agent.delete_output_folder(self.confirm_ctx, folder_key)).get("requiresConfirmation"))
        deleted_folder = await studio_agent.delete_output_folder(
            self._request_removal("删除文件夹「赛博朋克专集」"), folder_key,
        )
        self.assertIn("moved", deleted_folder)

        # Cross-user isolation: Bob cannot rename Alice's folder.
        f2 = (await studio_agent.create_output_folder(self.auto_ctx, "Alice 私有"))["folder"]["key"]
        self.assertIn("error", await studio_agent.rename_history_group(self.bob_auto_ctx, f2, "篡改"))

    async def test_asset_library_tools_and_ownership(self):
        img_run = self._create_stored_image_run("agent-img-lib-1", self.alice)
        ref_upload = self._create_uploaded_image("ref-upload-1", self.alice, name="德蕾琪娜.png", in_library=False)

        # Save generated image to character library.
        saved1 = await studio_agent.save_image_to_library(
            self.auto_ctx, run_id=img_run.id, name="女主角定妆", category="character",
        )
        asset1 = saved1["asset"]
        self.assertEqual(asset1["category"], "character")
        self.assertIn("女主角定妆", asset1["name"])

        # Promote chat-uploaded reference to scene library.
        saved2 = await studio_agent.save_image_to_library(
            self.auto_ctx, reference_id=ref_upload.id, name="德蕾琪娜场景", category="scene",
        )
        asset2 = saved2["asset"]
        self.assertEqual(asset2["id"], ref_upload.id)
        self.assertEqual(asset2["category"], "scene")

        listed = await studio_agent.list_library_assets(self.auto_ctx, category="character")
        self.assertEqual([a["id"] for a in listed["assets"]], [asset1["id"]])

        updated = await studio_agent.update_library_asset(
            self.auto_ctx, asset1["id"], name="银发女主终版", category="scene",
        )
        self.assertEqual(updated["asset"]["name"], "银发女主终版")
        self.assertEqual(updated["asset"]["category"], "scene")

        # Bob cannot touch Alice's library assets.
        self.assertIn("error", await studio_agent.update_library_asset(self.bob_auto_ctx, asset1["id"], name="hack"))
        self.assertIn("error", await studio_agent.delete_library_asset(self.bob_auto_ctx, asset1["id"]))

        # Confirm mode refuses delete; auto mode deletes cleanly.
        self.assertTrue((await studio_agent.delete_library_asset(self.confirm_ctx, asset1["id"])).get("requiresConfirmation"))
        deleted = await studio_agent.delete_library_asset(
            self._request_removal(f"删除素材 ID {asset1['id']}"), asset1["id"],
        )
        self.assertTrue(deleted["deleted"])

    async def test_follow_up_upscale_and_plan_retry_controls(self):
        vid_run = self._create_stored_video_run("agent-vid-up-1", self.alice, resolution="720p")
        quote = await studio_agent.quote_run_follow_up(
            self.auto_ctx, vid_run.id, "upscale", resolution="1080p", mode="fast",
        )
        self.assertGreater(quote["credits"], 0)
        self.assertTrue(quote["affordable"])

        # Confirm mode does not execute paid follow-up.
        confirm_fu = await studio_agent.create_run_follow_up(
            self.confirm_ctx, vid_run.id, "upscale", resolution="1080p", mode="fast",
        )
        self.assertTrue(confirm_fu["requiresConfirmation"])

        # Auto mode executes upscale when model & provider are enabled.
        with patch.object(follow_up_service, "assert_model_available", return_value=None), \
                patch.object(follow_up_service, "assert_provider_ready", return_value=None):
            fu = await studio_agent.create_run_follow_up(
                self.auto_ctx, vid_run.id, "upscale", resolution="1080p", mode="fast",
            )
        self.assertTrue(fu["autoExecuted"])
        self.assertEqual(fu["sourceRunId"], vid_run.id)

        # Bob cannot quote or upscale Alice's video.
        self.assertIn("error", await studio_agent.quote_run_follow_up(
            self.bob_auto_ctx, vid_run.id, "upscale", resolution="1080p", mode="fast",
        ))

        # Plan autopilot stop_all_in_conversation.
        plan = await studio_agent.propose_production_plan(
            self.auto_ctx, "重试控制方案", "单镜", [self._make_shot()],
        )
        stopped = await studio_agent.set_plan_autopilot(self.auto_ctx, enabled=False, stop_all_in_conversation=True)
        self.assertGreaterEqual(stopped["stoppedPlans"], 1)
        re_enabled = await studio_agent.set_plan_autopilot(self.auto_ctx, enabled=True, action_id=plan["actionId"])
        self.assertTrue(re_enabled["autoFollow"])

    async def test_director_preferences_merge_the_latest_fields_at_commit(self):
        original = studio_agent.run_blocking

        async def interleave(name, function, *args, **kwargs):
            if name == "director_prefs_save":
                other = studio_agent.AccountSettingsUpdate(
                    directorDefaults={"style": "newer", "ratio": "16:9", "duration": 12},
                    notifications={"lowBalance": False},
                )
                account_service.save_settings(self.alice, other)
            return await original(name, function, *args, **kwargs)

        with patch.object(studio_agent, "run_blocking", interleave):
            saved = await studio_agent.update_my_preferences(
                self.auto_ctx, director_defaults={"style": "chosen", "ratio": None},
                notifications={"taskCompleted": False},
            )
        defaults = saved["settings"]["directorDefaults"]
        self.assertEqual((defaults["style"], defaults["duration"], defaults["ratio"]), ("chosen", 12, None))
        self.assertFalse(saved["settings"]["notifications"]["lowBalance"])
        self.assertFalse(saved["settings"]["notifications"]["taskCompleted"])
        self.assertEqual(self.auto_ctx.deps.director_defaults["duration"], 12)

    async def test_revoked_director_cannot_mark_notifications_or_save_preferences(self):
        store = main.get_state_store()
        store.create_notification({
            "id": "still-unread", "eventKey": "test:session", "recipientUserId": self.alice.id,
            "type": "announcement", "severity": "info", "title": "公告", "message": "更新",
            "createdAt": time.time(),
        })
        store.update_user_metadata(self.alice.id, increments=["tokenVersion"])
        for request in ({"mark_read_id": "still-unread"}, {"mark_all_read": True}):
            with self.subTest(request=request):
                result = await studio_agent.manage_my_notifications(self.auto_ctx, **request)
                self.assertIn("登录", result.get("error", ""))
        unread = store.list_notifications(recipient_user_id=self.alice.id, unread_only=True, limit=5)
        self.assertEqual([item["id"] for item in unread], ["still-unread"])
        preferences = await studio_agent.update_my_preferences(self.auto_ctx, low_balance_threshold=42)
        self.assertIn("登录", preferences.get("error", ""))
        self.assertNotEqual(account_service.load_settings(store.get_user(user_id=self.alice.id)).lowBalanceThreshold, 42)

    async def test_preferences_notifications_inspiration_and_conversation_tools(self):
        # Partial update of preferences merges rather than wiping existing fields.
        r1 = await studio_agent.update_my_preferences(
            self.auto_ctx, director_defaults={"style": "日系赛璐璐", "duration": 10}, low_balance_threshold=200,
        )
        self.assertEqual(r1["settings"]["directorDefaults"]["style"], "日系赛璐璐")
        self.assertEqual(r1["settings"]["directorDefaults"]["duration"], 10)
        self.assertEqual(r1["settings"]["lowBalanceThreshold"], 200)
        self.assertEqual(self.auto_ctx.deps.director_defaults["style"], "日系赛璐璐")

        r2 = await studio_agent.update_my_preferences(self.auto_ctx, director_defaults={"ratio": "9:16"})
        self.assertEqual(r2["settings"]["directorDefaults"]["style"], "日系赛璐璐")
        self.assertEqual(r2["settings"]["directorDefaults"]["ratio"], "9:16")

        prefs = await studio_agent.get_my_preferences(self.auto_ctx)
        self.assertIn("storage", prefs["usage"])

        # Notifications read / mark read.
        main.get_state_store().create_notification({
            "id": "notif-test-1",
            "eventKey": "test:1",
            "recipientUserId": self.alice.id,
            "type": "announcement",
            "severity": "info",
            "title": "欢迎使用全托管导演",
            "message": "系统已就绪",
            "createdAt": time.time(),
        })
        listed_n = await studio_agent.manage_my_notifications(self.auto_ctx, unread_only=True)
        self.assertEqual(listed_n["count"], 1)
        marked = await studio_agent.manage_my_notifications(self.auto_ctx, mark_read_id="notif-test-1")
        self.assertIsNotNone(marked["notification"]["readAt"])
        self.assertEqual((await studio_agent.manage_my_notifications(self.auto_ctx, unread_only=True))["count"], 0)

        # Inspiration search & transcript breakdown report.
        with patch.object(
            studio_inspiration, "search_candidates", new=AsyncMock(return_value=[{"url": "https://www.bilibili.com/video/BV1test/", "title": "示例"}]),
        ):
            found = await studio_agent.search_inspiration(self.auto_ctx, "咖啡广告")
        self.assertEqual(found["count"], 1)

        with patch.object(studio_inspiration, "available_providers", return_value=("deepseek", "deepseek")):
            created_report = await studio_agent.create_inspiration_report(
                self.auto_ctx, transcript="00:00 开场咖啡特写，00:05 主角喝下第一口露出微笑", characters="咖啡师",
            )
        report_id = created_report["report"]["id"]
        reports_list = await studio_agent.get_inspiration_reports(self.auto_ctx)
        self.assertEqual(reports_list["count"], 1)
        report_detail = await studio_agent.get_inspiration_reports(self.auto_ctx, report_id=report_id)
        self.assertEqual(report_detail["report"]["id"], report_id)
        self.assertIn("error", await studio_agent.get_inspiration_reports(self.bob_auto_ctx, report_id=report_id))

        # Conversation rename + pin.
        conv_upd = await studio_agent.update_current_conversation(self.auto_ctx, title="咖啡品牌宣传片", pinned=True)
        self.assertEqual(conv_upd["title"], "咖啡品牌宣传片")
        self.assertIsNotNone(conv_upd["pinnedAt"])

    async def test_stale_reference_error_is_clear_and_not_misleading_permission_error(self):
        with self.assertRaises(HTTPException) as raised:
            video_service.assert_owned_references(["ref-stale-xyz"], "image", self.alice.id)
        self.assertEqual(raised.exception.status_code, 400)
        self.assertIn("ref-stale-xyz", raised.exception.detail)
        self.assertNotIn("无权", raised.exception.detail)


if __name__ == "__main__":
    unittest.main()
