"""AI 导演: attached images reach the model, and shot prompts must stand alone."""

import base64
import json
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from pydantic_ai.messages import BinaryContent, ModelRequest, UserPromptPart

from backend import app_config, main, studio_actions, studio_agent
from backend.routes import studio_agent_routes
from backend.test_studio_actions import StudioActionTestBase, shot
from backend.test_studio_agent import ScriptedModel, chat_body, user_message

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
