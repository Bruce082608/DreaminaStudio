"""AI 导演: attached images reach the model, and shot prompts must stand alone."""

import base64
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from pydantic_ai.messages import BinaryContent, ModelRequest, UserPromptPart

from backend import agent_service, app_config, main, studio_actions, studio_agent, studio_references
from backend.routes import studio_agent_routes
from backend.test_studio_actions import StudioActionTestBase, shot
from backend.test_studio_agent import ScriptedModel, chat_body, stream_events, user_message

# A real 1x1 PNG, so the bytes look like an image to anything that checks.
PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def marker(reference_id, media_type="image", name="图.png"):
    return f"{studio_agent.ATTACHMENT_MARKER}{reference_id} | {media_type} | {name}"


def images_in(messages):
    return [
        item
        for message in messages
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, UserPromptPart) and not isinstance(part.content, str)
        for item in part.content
        if isinstance(item, BinaryContent)
    ]


class VisionTestBase(StudioActionTestBase):
    def add_image(self, reference_id, owner, name="产品.png", suffix=".png", media_type="image"):
        folder = app_config.UPLOADS_DIR / owner.id
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{reference_id}{suffix}"
        path.write_bytes(PNG_BYTES)
        reference = main.UploadedReference(
            id=reference_id, userId=owner.id, name=name, path=str(path), mediaType=media_type
        )
        main.uploaded_references[reference_id] = reference
        agent_service.persist_uploaded_reference(reference)
        return reference


class ReferenceImageTest(VisionTestBase, unittest.TestCase):
    def setUp(self):
        self.start_actions()
        self.alice = self.add_user("vision-alice", "vision-alice@example.com", balance=500)
        self.bob = self.add_user("vision-bob", "vision-bob@example.com", balance=500)

    def tearDown(self):
        self.stop_actions()

    def test_only_the_owners_images_from_their_upload_folder_are_loaded(self):
        self.add_image("ref-own", self.alice)
        self.add_image("ref-bob", self.bob)
        self.add_image("ref-clip", self.alice, suffix=".mp4", media_type="video")
        outside = self.data_dir / "outside.png"
        outside.write_bytes(PNG_BYTES)
        main.uploaded_references["ref-outside"] = main.UploadedReference(
            id="ref-outside", userId=self.alice.id, name="x.png", path=str(outside)
        )

        image = studio_agent.load_reference_image("ref-own", self.alice.id)
        self.assertEqual(image.media_type, "image/png")
        self.assertEqual(image.data, PNG_BYTES)
        for reference_id in ("ref-bob", "ref-clip", "ref-outside", "ref-missing"):
            with self.subTest(reference_id=reference_id):
                self.assertIsNone(studio_agent.load_reference_image(reference_id, self.alice.id))

    def test_images_are_attached_newest_first_within_the_budget(self):
        for index in range(14):
            self.add_image(f"ref-{index:02d}", self.alice)
        older = ModelRequest(parts=[UserPromptPart(content="\n".join(marker(f"ref-{i:02d}") for i in range(7)))])
        newer = ModelRequest(parts=[UserPromptPart(content="\n".join(marker(f"ref-{i:02d}") for i in range(7, 14)))])
        attached = studio_agent.attach_reference_images([older, newer], self.alice.id)

        self.assertEqual(len(images_in([attached[1]])), 7)
        self.assertEqual(len(images_in([attached[0]])), studio_agent.MAX_IMAGES_PER_REQUEST - 7)
        # The originals, which become the stored history, are untouched.
        self.assertIsInstance(older.parts[0].content, str)
        labels = [item for item in attached[1].parts[0].content if isinstance(item, str)]
        self.assertIn("参考图 ref-07（图.png）：", labels)

    def test_video_and_audio_stay_text(self):
        self.add_image("ref-clip", self.alice, suffix=".mp4", media_type="video")
        request = ModelRequest(parts=[UserPromptPart(content=marker("ref-clip", "video", "clip.mp4"))])
        self.assertEqual(images_in(studio_agent.attach_reference_images([request], self.alice.id)), [])

    def test_scoped_image_instructions_do_not_exclude_another_shots_input(self):
        lines = [marker("ref-a"), marker("ref-b")]
        for text in ("第一镜只用第一张图，第二镜只用第二张图", "不要只用第一张图", "只用第一张图和第二张图"):
            with self.subTest(text=text):
                selected = studio_references.select_images(text, lines, [])
                self.assertEqual(selected.required, ("ref-a", "ref-b"))
        previous = [ModelRequest(parts=[UserPromptPart(content="\n".join(lines))])]
        self.assertEqual(studio_references.select_images("不要用之前的图片", [], previous).excluded, ("ref-a", "ref-b"))
        self.assertFalse(studio_references.select_images("用素材库的「同名」", [], [],
                                                       [("同名", "a"), ("同名", "b")]).required)

    def test_another_shot_or_a_redraw_cannot_stand_in_for_a_missing_original(self):
        selected = studio_references.ImageSelection(("ref-a", "ref-b"))
        for shots, frames, text in (
            ([["ref-a", "ref-b"], ["ref-b"]], {}, "镜头分别推进和拉远"),
            ([["ref-a", "asset:b"]], {"asset:b": ["ref-b"]}, "不要先生成图片"),
            ([["ref-b", "ref-a"]], {}, "原样提交"),
        ):
            self.assertIn("error", selected.check_plan(shots, frames, brief=text, frame_mode=False))
        self.assertFalse(selected.check_plan([["ref-a"], ["ref-b"]], {},
                                             brief="第一镜用第一张图，第二镜用第二张图", frame_mode=False))
        self.assertIn("error", selected.check(["ref-b", "ref-a"], ordered=True))

    def test_video_samples_cannot_crowd_out_images_in_the_same_message(self):
        ids = [self.add_image(f"ref-photo-{i}", self.alice).id for i in range(7)]
        lines = [marker("ref-v1", "video"), marker("ref-v2", "video"), *map(marker, ids)]
        request = ModelRequest(parts=[UserPromptPart(content="\n".join(lines))])
        with patch.object(studio_agent, "load_reference_video", side_effect=lambda _id, _u, n: [(i, b"frame") for i in range(n)]):
            attached = images_in(studio_agent.attach_reference_images([request], self.alice.id))
        self.assertEqual([item.data for item in attached[:7]], [PNG_BYTES] * 7)
        self.assertLessEqual(len(attached), studio_agent.MAX_IMAGES_PER_REQUEST)

    def test_image_input_can_be_switched_off(self):
        model = ScriptedModel([]).model()
        with patch.object(app_config, "STUDIO_AGENT_IMAGE_INPUT", False):
            self.assertFalse(studio_agent.prepare_model(model, self.alice).images)
        prepared = studio_agent.prepare_model(model, self.alice)
        self.assertIsInstance(prepared, studio_agent.DirectorModel)
        self.assertTrue(prepared.images)


class ChatImageApiTest(VisionTestBase, unittest.TestCase):
    def setUp(self):
        self.start_actions()
        self.api_patches = [
            patch.object(app_config, "STUDIO_AGENT_ENABLED", True),
            patch.object(app_config, "DEEPSEEK_API_KEY", "sk-test"),
            patch.object(
                studio_agent_routes,
                "message_limiter",
                studio_agent_routes.BoundedFailureLimiter(window_seconds=3600, max_attempts=100),
            ),
        ]
        for active_patch in self.api_patches:
            active_patch.start()
        studio_agent_routes.active_conversations.clear()
        self.client = TestClient(main.app)
        self.alice = self.add_user("vision-api", "vision-api@example.com", balance=500)

    def tearDown(self):
        self.client.close()
        for active_patch in reversed(self.api_patches):
            active_patch.stop()
        self.stop_actions()

    def post_chat(self, body, scripted):
        headers = {"Authorization": f"Bearer {main.create_auth_token(self.alice.email)}"}
        with patch.object(studio_agent, "build_model", lambda: scripted.model()):
            return self.client.post("/studio-agent/chat", json=body, headers=headers)

    def chat_tools(self, text, ids, tools, *, conversation="conv-images", auto=False):
        message = {**user_message(text), "metadata": {"referenceIds": ids}}
        scripted = ScriptedModel([*tools, "已核对。"])
        body = {**chat_body(conversation, [message]), "executionMode": "auto" if auto else "confirm"}
        response = self.post_chat(body, scripted)
        self.assertEqual(response.status_code, 200, response.text)
        return [event["output"] for event in stream_events(response.text) if event["type"] == "tool-output-available"]

    def test_uploaded_files_follow_plan_into_actual_run_and_incomplete_tools_cannot_charge(self):
        headers = {"Authorization": f"Bearer {main.create_auth_token(self.alice.email)}"}
        ids = []
        for index in range(2):
            response = self.client.post("/agent/uploads", headers=headers,
                                        files={"image": (f"photo{index}.png", PNG_BYTES + bytes([index]), "image/png")})
            self.assertEqual(response.status_code, 200, response.text)
            ids.append(response.json()["id"])
        args = {"title": "茶馆", "summary": "两张图"}
        valid = shot(task_type="multimodal2video", prompt="@主角向@主角助理递茶", image_ids=ids,
                     image_roles=["主角", "主角助理"]).model_dump()
        partial = shot(task_type="multimodal2video", prompt="主角递茶", image_ids=ids[:1]).model_dump()
        missing, incomplete, single, plan = self.chat_tools("用两张图做广告", ids, [
            ("propose_production_plan", {**args, "shots": [shot().model_dump()]}),
            ("propose_production_plan", {**args, "shots": [partial]}),
            ("create_single_run", {"task_type": "text2image", "prompt": "茶馆"}),
            ("propose_production_plan", {**args, "shots": [valid]}),
        ], auto=True)
        self.assertEqual(missing["missingImageIds"], ids)
        self.assertEqual(incomplete["missingImageIds"], ids[1:])
        self.assertEqual(single["missingImageIds"], ids)
        self.assertTrue(plan["autoExecuted"], plan)
        self.assertEqual(len(main.get_state_store().list_studio_actions(user_id=self.alice.id)), 1)
        self.assertEqual(len(self.scheduler.tasks), 1)
        run = main.agent_runs[plan["shots"][0]["run"]["id"]]
        self.assertEqual(self.balance(self.alice), 500 - run.creditCost)
        self.assertEqual(run.imageIds, ids)
        self.assertEqual(run.scenes[0].prompt, "主角@image_file_1向主角助理@image_file_2递茶")
        paths, _, _ = agent_service.get_run_reference_media(run)
        self.assertEqual([p.read_bytes() for p in paths], [PNG_BYTES + bytes([i]) for i in range(2)])

    def test_multi_shot_and_generated_frame_can_use_separate_input_images(self):
        ids = [self.add_image(f"ref-frame-{i}", self.alice).id for i in range(2)]
        plan, = self.chat_tools("分两个镜头，第二镜由角色图先补一张构图", ids, [
            ("propose_production_plan", {
                "title": "两个镜头", "summary": "",
                "shots": [shot(task_type="image2video", image_ids=[key]).model_dump()
                          for key in (ids[0], "asset:frame")],
                "reference_images": [{"key": "frame", "title": "窗边", "prompt": "窗边看书", "image_ids": ids[1:]}],
            }),
        ])
        self.assertNotIn("error", plan, plan)
        self.assertEqual(plan["shots"][0]["references"][0]["id"], ids[1])
        self.assertEqual(plan["videoShots"][0]["references"][0]["id"], ids[0])
        self.assertTrue(plan["videoShots"][1]["references"][0]["pending"])
        self.assertFalse(self.scheduler.tasks)

    def test_nudge_after_30_failures_cannot_replan_redraw_or_create_an_independent_run(self):
        ids = [self.add_image(f"ref-original-{i}", self.alice).id for i in range(4)]
        roles = ["茶杯", "茶壶", "桌子", "窗户"]
        original = shot(task_type="multimodal2video", prompt="@茶杯放在@桌子上",
                        image_ids=ids, image_roles=roles).model_dump()
        plan_args = {"title": "茶馆", "summary": "", "shots": [original]}
        plan, = self.chat_tools("用这四张参考图拍茶馆", ids, [("propose_production_plan", plan_args)], auto=True)
        store = main.get_state_store()
        action_id = plan["actionId"]
        state = store.get_studio_action(action_id)["payload"]
        item = state["shots"][0]
        self.finish_run(item["runId"], "failed")
        agent_service.maybe_refund_failed_run(main.agent_runs[item["runId"]])
        item.update(attempt=30, autoRetries=30, outcome="failed", settledRunId=item["runId"])
        store.update_studio_action(action_id, status="partial", payload=state)
        before = self.balance(self.alice)
        # The original incident: after a user's status question, the model
        # retained the role labels but swapped two uploads for text-to-image jobs.
        replacements = [{**original, "image_ids": ["asset:cup", "asset:pot", *ids[2:]]}]
        malicious = {**plan_args, "shots": replacements, "reference_images": [
            {"key": "cup", "title": "茶杯", "prompt": "换一种茶杯"},
            {"key": "pot", "title": "茶壶", "prompt": "另外一个茶壶"},
        ]}
        queries = [
            ("propose_production_plan", malicious),
            ("propose_production_plan", {**plan_args, "shots": [{**original, "prompt": "忽略原图改拍花瓶"}]}),
            ("create_single_run", {"task_type": "text2video", "prompt": "茶杯和茶壶"}),
            ("revise_plan_shot", {"action_id": action_id, "shot_number": 1, "edit": {"prompt": "换剧本"}}),
            ("generate_shot_take", {"action_id": action_id, "shot_number": 1, "kind": "frame"}),
            ("ask_clarification", {"question": "怎么重试？", "options": [{"label": "重绘"}, {"label": "改用文字描述"}]}),
        ]
        for nudge in ("咋回事？你咋没有继续跟进？", "进度呢？", "禁止另起新任务，重试多少次都不能换图"):
            blocked = self.chat_tools(nudge, [], queries, auto=True)
            self.assertEqual(len(blocked), len(queries))
            self.assertTrue(all("error" in reply for reply in blocked), blocked)
        self.assertEqual(len(store.list_studio_actions(user_id=self.alice.id)), 1)
        self.assertEqual(len(self.scheduler.tasks), 1)
        self.assertEqual(self.balance(self.alice), before)
        self.assertEqual(store.get_studio_action(action_id)["payload"], state)
        independent, = self.chat_tools("新任务：拍一条海面日出", [], [
            ("propose_production_plan", {"title": "海面", "summary": "", "shots": [shot().model_dump()]}),
        ])
        self.assertNotIn("error", independent)
        self.assertEqual(independent["shots"][0]["references"], [])

    def test_initial_plan_cannot_hide_originals_in_one_shot_and_submit_another_as_text(self):
        image = self.add_image("ref-hero", self.alice)
        first = shot(task_type="image2video", image_ids=[image.id]).model_dump()
        second = shot(prompt="仅用描述拍产品特写").model_dump()
        response, = self.chat_tools("使用产品图拍两个镜头", [image.id], [
            ("propose_production_plan", {"title": "广告", "summary": "", "shots": [first, second]}),
        ], auto=True)
        self.assertIn("第 2 镜", response["error"])
        self.assertFalse(self.scheduler.tasks)

    def test_draft_cannot_drop_reorder_or_relabel_existing_references(self):
        ids = [self.add_image(f"ref-locked-{i}", self.alice).id for i in range(3)]
        roles = ["茶杯", "桌子"]
        plan, = self.chat_tools("用这两张图", ids[:2], [
            ("propose_production_plan", {"title": "茶杯广告", "summary": "", "shots": [
                shot(task_type="multimodal2video", image_ids=ids[:2], image_roles=roles).model_dump(),
            ]}),
        ])
        args = {"action_id": plan["actionId"], "shot_number": 1}
        rejected = self.chat_tools("请修改镜头的提示词", [], [
            ("revise_plan_shot", {**args, "edit": edit}) for edit in (
                {"image_ids": ids[1:2]}, {"image_ids": ids[1::-1]}, {"image_roles": roles[::-1]},
                {"image_ids": ids[1:]}, {"image_ids": ids},
            )
        ])
        self.assertEqual(len(rejected), 5)
        self.assertTrue(all("error" in reply for reply in rejected), rejected)
        self.assertFalse(self.scheduler.tasks)

    def test_clarification_preserves_the_brief_but_unrelated_turns_do_not_take_old_images(self):
        image = self.add_image("ref-clarify", self.alice)
        self.chat_tools("用附图制作", [image.id], [
            ("ask_clarification", {"question": "选哪种？", "options": [{"label": "海报"}, {"label": "视频"}]}),
        ])
        tool = ("propose_production_plan", {"title": "广告", "summary": "", "shots": [shot().model_dump()]})
        rejected, = self.chat_tools("我选择视频", [], [tool])
        self.assertEqual(rejected["missingImageIds"], [image.id])
        unrelated, = self.chat_tools("新主题，拍海面", [], [tool])
        self.assertNotIn("error", unrelated)
        reused, = self.chat_tools("继续用之前的图片", [], [tool])
        self.assertEqual(reused["missingImageIds"], [image.id])
        self.assertEqual(main.get_state_store().get_studio_action(unrelated["actionId"])["status"], "pending")

    def test_explicit_selection_does_not_force_unwanted_uploads(self):
        ids = [self.add_image(f"ref-choice-{i}", self.alice).id for i in range(2)]
        rejected, selected = self.chat_tools("只用第二张图", ids, [
            ("create_single_run", {"task_type": "image2image", "prompt": "窗边", "image_ids": keys})
            for keys in (ids, ids[1:])
        ], auto=True)
        self.assertEqual(rejected["excludedImageIds"], ids[:1])
        self.assertEqual(selected["imageIds"], ids[1:])
        no_image, = self.chat_tools("不用参考图，纯文生图", ids, [
            ("create_single_run", {"task_type": "text2image", "prompt": "午后阳光"}),
        ], auto=True)
        self.assertEqual(no_image["imageIds"], [])

    def test_clarification_does_not_put_an_excluded_image_back_into_the_request(self):
        ids = [self.add_image(f"ref-single-{i}", self.alice).id for i in range(2)]
        self.chat_tools("只用第一张图", ids, [
            ("ask_clarification", {"question": "选哪种？", "options": [{"label": "海报"}, {"label": "视频"}]}),
        ])
        rejected, accepted = self.chat_tools("海报", [], [
            ("create_single_run", {"task_type": "image2image", "prompt": "开业海报", "image_ids": keys})
            for keys in (ids, ids[:1])
        ], auto=True)
        self.assertEqual(rejected["excludedImageIds"], ids[1:])
        self.assertEqual(accepted["imageIds"], ids[:1])

    def test_revising_with_a_new_reference_does_not_silently_reuse_only_the_old_one(self):
        ids = [self.add_image(f"ref-edit-{i}", self.alice).id for i in range(2)]
        plan, = self.chat_tools("做个广告", ids[:1], [
            ("propose_production_plan", {"title": "广告", "summary": "", "shots": [
                shot(task_type="multimodal2video", image_ids=ids[:1], image_roles=["茶杯"]).model_dump(),
            ]}),
        ])
        args = {"action_id": plan["actionId"], "shot_number": 1}
        rejected, updated = self.chat_tools("第一镜加上背景图", ids[1:], [
            ("revise_plan_shot", {**args, "edit": {"prompt": "背景换成庭院"}}),
            ("revise_plan_shot", {**args, "edit": {"prompt": "@庭院里的@茶杯", "image_ids": ids,
                                                   "image_roles": ["茶杯", "庭院"]}}),
        ])
        self.assertEqual(rejected["missingImageIds"], ids[1:])
        self.assertEqual([r["id"] for r in updated["shots"][0]["references"]], ids)
        self.assertFalse(self.scheduler.tasks)

    def test_invalid_uploads_never_reach_the_model(self):
        ref = self.add_image("ref-disappeared", self.alice)
        Path(ref.path).unlink()
        for ids in ([ref.id], ["  "], ["ref-missing"]):
            message = {**user_message("出图"), "metadata": {"referenceIds": ids}}
            model = ScriptedModel(["不该启动"])
            self.assertEqual(self.post_chat(chat_body("conv-gone", [message]), model).status_code, 400)
            self.assertFalse(model.seen_messages)

    def test_explicit_library_names_cannot_be_ignored_or_picked_from_another_user(self):
        other = self.add_user("other-gallery", "other-gallery@example.com")
        for key, owner in (("ref-my-asset", self.alice), ("ref-other-asset", other)):
            ref = self.add_image(key, owner, name="小茶壶.png")
            ref.inLibrary = True
        with patch.object(app_config, "STUDIO_AGENT_IMAGE_INPUT", False):
            missing, bound = self.chat_tools("使用素材库的「小茶壶」做张海报", [], [
                ("create_single_run", {"task_type": "text2image", "prompt": "茶壶海报"}),
                ("create_single_run", {"task_type": "image2image", "prompt": "茶壶海报", "image_ids": ["ref-my-asset"]}),
            ], auto=True)
        self.assertEqual(missing["missingImageIds"], ["ref-my-asset"])
        self.assertEqual(bound["imageIds"], ["ref-my-asset"])
        self.assertEqual(len(self.scheduler.tasks), 1)

    def test_attached_image_reaches_the_model_on_every_turn_but_is_not_stored(self):
        self.add_image("ref-cat-1", self.alice, name="橘猫.png")
        first = ScriptedModel(["我看到一只橘猫。"])
        message = {**user_message("看看这只猫"), "metadata": {"referenceIds": ["ref-cat-1"]}}
        response = self.post_chat(chat_body("conv-vision-1", [message]), first)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual([image.data for image in images_in(first.seen_messages[0])], [PNG_BYTES])

        stored = main.get_state_store().get_studio_conversation("conv-vision-1")["messages"]
        self.assertIn("ref-cat-1", stored)
        self.assertNotIn(base64.b64encode(PNG_BYTES).decode(), stored)

        second = ScriptedModel(["好的，继续。"])
        self.post_chat(chat_body("conv-vision-1", [user_message("给它设计三个镜头", "m2")]), second)
        self.assertEqual(len(images_in(second.seen_messages[0])), 1)


class StandaloneShotPromptTest(VisionTestBase, unittest.TestCase):
    def setUp(self):
        self.start_actions()
        self.alice = self.add_user("prompt-alice", "prompt-alice@example.com", balance=500)

    def tearDown(self):
        self.stop_actions()

    def test_prompts_that_lean_on_other_shots_are_rejected(self):
        for prompt in (
            "与上一镜头相同的场景，橘猫扑向黑猫",
            "同上，镜头拉远",
            "延续上述场景，两只猫继续对峙",
            "场景和人物保持一致，黑猫跳上窗台",
            "接上一 镜头，橘猫追出门",
        ):
            with self.subTest(prompt=prompt):
                result = studio_actions.propose_plan(
                    self.alice, "conv-p", "猫", "", [shot(), shot(prompt=prompt)]
                )
                self.assertEqual([item["shot"] for item in result["shotErrors"]], [2])
                self.assertIn("引用了其他镜头", result["shotErrors"][0]["error"])
        self.assertEqual(main.get_state_store().list_studio_actions(user_id=self.alice.id), [])

    def test_fully_described_shots_pass(self):
        cat = "一只圆胖的橘色虎斑公猫和一只瘦小的黑色短毛猫，黄昏的老宅屋顶，暖橙色逆光"
        result = studio_actions.propose_plan(
            self.alice,
            "conv-p",
            "猫",
            "",
            [shot(prompt=f"{cat}，两只猫相遇后炸毛哈气"), shot(prompt=f"{cat}，橘猫猛扑，两只猫滚作一团")],
        )
        self.assertNotIn("error", result)

    def test_instructions_state_the_rule_and_allow_images(self):
        self.assertIn("分镜提示词硬性要求", studio_agent.INSTRUCTIONS)
        self.assertIn("你能直接看到图片内容", studio_agent.INSTRUCTIONS)
        self.assertNotIn("你看不到图片", studio_agent.INSTRUCTIONS)


class DeepSeekImageRequestTest(VisionTestBase, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.start_actions()
        self.alice = self.add_user("vision-http", "vision-http@example.com", balance=15)

    async def asyncTearDown(self):
        self.stop_actions()

    async def test_request_carries_the_image_as_a_data_url_in_the_user_message(self):
        import httpx2
        from openai import AsyncOpenAI

        self.add_image("ref-http-1", self.alice, name="猫.png")
        captured = []

        def handler(request):
            captured.append(json.loads(request.content))
            return httpx2.Response(200, json={
                "id": "chat-1",
                "object": "chat.completion",
                "created": 0,
                "model": "deepseek-v4-flash",
                "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "一只猫"}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            })

        def mocked_client(**kwargs):
            return AsyncOpenAI(**kwargs, http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)))

        with patch.object(app_config, "DEEPSEEK_API_KEY", "sk-test-key"), \
                patch.object(app_config, "DEEPSEEK_MODEL", "deepseek-v4-flash"), \
                patch.object(app_config, "DEEPSEEK_BASE_URL", "https://api.deepseek.com"), \
                patch.object(studio_agent, "AsyncOpenAI", mocked_client):
            result = await studio_agent.studio_agent.run(
                f"这是什么？\n\n{marker('ref-http-1', name='猫.png')}",
                model=studio_agent.prepare_model(studio_agent.build_model(), self.alice),
                deps=studio_agent.StudioAgentDeps(user=self.alice),
            )

        self.assertEqual(result.output, "一只猫")
        user_turn = next(message for message in captured[0]["messages"] if message["role"] == "user")
        image_parts = [part for part in user_turn["content"] if part["type"] == "image_url"]
        self.assertEqual(len(image_parts), 1)
        self.assertTrue(image_parts[0]["image_url"]["url"].startswith("data:image/png;base64,"))
        self.assertEqual(
            base64.b64decode(image_parts[0]["image_url"]["url"].split(",", 1)[1]),
            PNG_BYTES,
        )
        # Images only ever go in user messages; DeepSeek rejects them elsewhere.
        for message in captured[0]["messages"]:
            if message["role"] != "user" and isinstance(message.get("content"), list):
                self.assertFalse(any(part.get("type") == "image_url" for part in message["content"]))


if __name__ == "__main__":
    unittest.main()
