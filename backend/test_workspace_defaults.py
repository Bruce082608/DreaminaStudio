"""The admin preference must reach the workspace and omitted-model requests."""
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from fastapi import HTTPException

from backend import app_config, main, settings_service, studio_actions, studio_agent, video_service
from backend.dreamina_capabilities import TEXT2VIDEO_MODELS
from backend.model_availability import set_model_availability
from backend.schemas import AgentCreatePayload, AgentSettings
from backend.test_studio_agent import IsolatedDataMixin
from backend.test_studio_actions import shot


class WorkspaceDefaultsTest(IsolatedDataMixin, unittest.TestCase):
    def setUp(self):
        self.start_isolated_data()
        self.settings_patch = patch.object(app_config, "SETTINGS_FILE", self.data_dir / "agent_settings.json")
        self.settings_patch.start()
        self.client = TestClient(main.app)
        self.admin = self.add_user("defaults-admin", "defaults@example.com", role="admin")

    def tearDown(self):
        self.client.close()
        self.settings_patch.stop()
        self.stop_isolated_data()

    def save_default(self, model):
        settings_service.save_agent_settings(AgentSettings(jimengModel=model))

    def request(self, **updates):
        values = dict(taskType="text2video", idea="海边日落", duration=5, ratio="16:9", resolution="720p")
        values.update(updates)
        return video_service.build_generation_request(AgentCreatePayload(**values))

    def test_admin_save_is_immediately_visible_in_safe_public_settings(self):
        headers = {"Authorization": f"Bearer {main.create_auth_token(self.admin.email)}"}
        refused = self.client.put("/admin/agent/config", headers=headers, json={
            "jimengMode": "mock", "jimengModel": "local_wan2.2", "jimengRegion": "cn",
        })
        self.assertEqual(refused.status_code, 400, refused.text)
        for model in [model for model in TEXT2VIDEO_MODELS if model != "local_wan2.2"]:
            saved = self.client.put("/admin/agent/config", headers=headers, json={
                "jimengMode": "mock", "jimengApiUrl": "https://private.example/internal",
                "jimengModel": model, "jimengRegion": "cn",
            })
            self.assertEqual(saved.status_code, 200, saved.text)
            response = self.client.get("/models/availability")
            self.assertEqual(response.status_code, 200, response.text)
            public = response.json()
            self.assertEqual(public["defaultVideoModel"], model)
            self.assertEqual(set(public), {"defaultVideoModel", "enabled", "updatedAt", "locked", "catalogUpdatedAt"})
            self.assertNotIn("private.example", response.text)

    def test_omitted_video_model_and_ai_options_follow_admin_preference(self):
        self.save_default("seedance2.5")
        for task_type, image_ids in (("text2video", []), ("image2video", ["a"]),
                                     ("frames2video", ["a", "b"]), ("multimodal2video", ["a"])):
            request = self.request(taskType=task_type, imageIds=image_ids)
            self.assertEqual(request.model, "seedance2.5")
            self.assertEqual(studio_agent.task_option(task_type)["defaultModel"], "seedance2.5")
        ai_payload = studio_actions.build_shot_payload(shot(model=""))
        self.assertEqual(video_service.build_generation_request(ai_payload).model, "seedance2.5")

    def test_explicit_models_images_and_model_less_services_remain_independent(self):
        self.save_default("seedance2.5")
        self.assertEqual(self.request(jimengModel="seedance2.0mini").model, "seedance2.0mini")
        self.assertEqual(self.request(taskType="text2image", resolution="2k").model, "5.0")
        self.assertEqual(settings_service.default_generation_model("multiframe2video"), "")
        self.assertEqual(settings_service.default_generation_model("image_upscale"), "")

    def test_unlisted_default_falls_back_and_all_unlisted_stays_blocked(self):
        self.save_default("seedance2.5")
        set_model_availability("seedance2.5", False)
        self.assertEqual(self.request().model, "seedance2.0fast")
        self.assertEqual(studio_agent.task_option("text2video")["defaultModel"], "seedance2.0fast")
        self.assertEqual(self.client.get("/models/availability").json()["defaultVideoModel"], "seedance2.5")
        for model in TEXT2VIDEO_MODELS:
            set_model_availability(model, False)
        with self.assertRaises(HTTPException) as error:
            video_service.estimate_credit_cost(self.request())
        self.assertEqual(error.exception.status_code, 409)

    def test_legacy_alias_and_invalid_saved_preference_are_normalized(self):
        alias, canonical = next(iter(app_config.JIMENG_MODEL_ALIASES.items()))
        self.save_default(alias)
        self.assertEqual(settings_service.configured_default_video_model(), canonical)
        self.save_default("removed-model")
        self.assertEqual(settings_service.configured_default_video_model(), "seedance2.0fast")
