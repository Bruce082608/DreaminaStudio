"""Listing controls protect every submission path without touching live work."""
import concurrent.futures
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend import agent_service, app_config, billing_service, main, novel_provider, studio_actions, studio_agent, video_service
from backend.dreamina_capabilities import TEXT2IMAGE_RESOLUTIONS, TEXT2VIDEO_MODELS, task_resolutions
from backend.model_availability import (
    default_unlisted_models, load_model_availability, model_ids, set_model_availability,
)
from backend.test_studio_agent import IsolatedDataMixin
from backend.test_studio_actions import AcceptingScheduler, shot


class ModelAvailabilityTest(IsolatedDataMixin, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.start_isolated_data()
        main.agent_run_idempotency.clear()
        main.shots_db.clear()
        self.scheduler = AcceptingScheduler()
        self.scheduler_patch = patch.object(agent_service, "generation_scheduler", self.scheduler)
        self.pool_patch = patch.object(agent_service, "assert_account_pool_supports_task_type", lambda _: None)
        self.scheduler_patch.start()
        self.pool_patch.start()
        self.user = self.add_user("listing-user", "listing@example.com", balance=5000)
        self.admin = self.add_user("listing-admin", "admin-listing@example.com", role="admin")
        self.client = TestClient(main.app)

    async def asyncTearDown(self):
        self.client.close()
        self.pool_patch.stop()
        self.scheduler_patch.stop()
        main.agent_run_idempotency.clear()
        main.shots_db.clear()
        self.stop_isolated_data()

    def auth(self, user):
        return {"Authorization": f"Bearer {main.create_auth_token(user.email)}"}

    def payload(self, model="seedance2.0fast", task_type="text2video", **updates):
        video_resolutions = task_resolutions(task_type, model) if "image" not in task_type else ()
        # Aliases have no capability entry of their own; they map to a 720p-capable model.
        resolution = "2k" if "image" in task_type else (
            "720p" if "720p" in video_resolutions or not video_resolutions else video_resolutions[0]
        )
        values = dict(taskType=task_type, idea="海边的日落镜头", duration=5, ratio="16:9",
                      jimengModel=model, resolution=resolution)
        values.update(updates)
        return main.AgentCreatePayload(**values)

    def add_reference(self, identifier):
        reference = main.UploadedReference(
            id=identifier, userId=self.user.id, name=f"{identifier}.jpg", path=str(self.data_dir / identifier),
        )
        main.uploaded_references[identifier] = reference

    def test_defaults_persistence_and_independence_from_pricing(self):
        self.assertEqual(
            load_model_availability().enabled,
            {model: model not in default_unlisted_models() for model in model_ids()},
        )
        prices = billing_service.load_generation_pricing()
        prices.videoModels["seedance2.0fast"] = 99
        billing_service.save_generation_pricing(prices)
        saved = set_model_availability("seedance2.0fast", False)
        self.assertGreater(saved.updatedAt, 0)
        self.assertFalse(load_model_availability().enabled["seedance2.0fast"])
        set_model_availability("5.0", False)
        self.assertFalse(load_model_availability().enabled["seedance2.0fast"])
        self.assertTrue(load_model_availability().enabled["seedance2.5"])
        self.assertEqual(billing_service.load_generation_pricing().videoModels["seedance2.0fast"], 99)
        billing_service.save_generation_pricing(prices)
        self.assertFalse(load_model_availability().enabled["5.0"])

    async def test_seedream_55_starts_unlisted_and_can_be_listed(self):
        # Settings saved before the model existed must not list it implicitly.
        set_model_availability("5.0", True)
        self.assertFalse(load_model_availability().enabled["5.5"])
        self.assertFalse(self.client.get("/models/availability").json()["enabled"]["5.5"])
        payload = self.payload("5.5", "text2image", resolution="1.5k")
        with self.assertRaises(HTTPException) as raised:
            await video_service.create_run(payload, self.user)
        self.assertEqual(raised.exception.status_code, 409)
        self.assertEqual(self.scheduler.tasks, [])

        set_model_availability("5.5", True)
        # Seedream 5.5 runs on the jimeng-novel lane: listing is not enough,
        # an account signed in to jimeng-novel must exist as well.
        with self.assertRaises(HTTPException) as raised:
            await video_service.create_run(payload, self.user)
        self.assertEqual(raised.exception.status_code, 503)
        self.assertEqual(self.scheduler.tasks, [])

        ready = {"cliAvailable": True, "configured": True, "paused": False, "pausedUntil": 0.0}
        with patch.object(novel_provider, "novel_lane_status", return_value=ready):
            run = await video_service.create_run(payload, self.user)
        self.assertEqual(run.jimengModel, "5.5")
        self.assertEqual(run.creditCost, 4)
        self.assertEqual(run.stage, "jimeng_queued")
        self.assertEqual(len(self.scheduler.tasks), 1)
        self.assertEqual(self.scheduler.tasks[0].provider, "novel")

    def test_listing_routes_require_admin_and_validate_bool_and_model(self):
        path = "/admin/models/availability/seedance2.0fast"
        self.assertEqual(self.client.patch(path, json={"enabled": False}).status_code, 401)
        self.assertEqual(self.client.patch(path, json={"enabled": False}, headers=self.auth(self.user)).status_code, 403)
        self.assertEqual(self.client.get("/admin/models/availability", headers=self.auth(self.user)).status_code, 403)
        response = self.client.patch(path, json={"enabled": False}, headers=self.auth(self.admin))
        self.assertEqual(response.status_code, 200, response.text)
        public = self.client.get("/models/availability")
        self.assertFalse(public.json()["enabled"]["seedance2.0fast"])
        self.assertEqual(self.client.patch(path, json={"enabled": "false"}, headers=self.auth(self.admin)).status_code, 422)
        self.assertEqual(self.client.patch("/admin/models/availability/unknown", json={"enabled": False}, headers=self.auth(self.admin)).status_code, 404)
        relisted = self.client.patch(path, json={"enabled": True}, headers=self.auth(self.admin))
        self.assertTrue(relisted.json()["enabled"]["seedance2.0fast"])

    def test_simultaneous_switches_do_not_lose_updates(self):
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as executor:
            list(executor.map(lambda model: set_model_availability(model, False), model_ids()))
        self.assertEqual(load_model_availability().enabled, dict.fromkeys(model_ids(), False))

    async def test_all_video_and_image_models_are_blocked_before_charge_or_enqueue(self):
        # The admin-only local model is refused earlier for regular users (403).
        payloads = [self.payload(model) for model in TEXT2VIDEO_MODELS if model != "local_wan2.2"]
        payloads += [self.payload(model, "text2image") for model in TEXT2IMAGE_RESOLUTIONS]
        for payload in payloads:
            with self.subTest(model=payload.jimengModel):
                set_model_availability(payload.jimengModel, False)
                with self.assertRaises(HTTPException) as raised:
                    await video_service.create_run(payload, self.user)
                self.assertEqual(raised.exception.status_code, 409)
        store = main.get_state_store()
        self.assertEqual(store.get_user(user_id=self.user.id)["creditBalance"], 5000)
        self.assertEqual(store.list_agent_runs(user_id=self.user.id), [])
        self.assertEqual(store.list_credit_transactions(user_id=self.user.id), [])
        self.assertEqual(self.scheduler.tasks, [])

    async def test_model_alias_cannot_bypass_unlisting(self):
        alias, canonical = next(iter(app_config.JIMENG_MODEL_ALIASES.items()))
        set_model_availability(canonical, False)
        with self.assertRaises(HTTPException) as raised:
            await video_service.create_run(self.payload(alias), self.user)
        self.assertEqual(raised.exception.status_code, 409)
        self.assertEqual(self.scheduler.tasks, [])

    async def test_model_less_services_have_independent_switches(self):
        for identifier in ("frame-a", "frame-b"):
            self.add_reference(identifier)
        requests = [
            self.payload("", "image_upscale", ratio="", imageIds=["frame-a"]),
            self.payload("", "multiframe2video", ratio="", imageIds=["frame-a", "frame-b"]),
        ]
        for payload in requests:
            set_model_availability(payload.taskType, False)
            with self.assertRaises(HTTPException) as raised:
                await video_service.create_run(payload, self.user)
            self.assertEqual(raised.exception.status_code, 409)
        self.assertEqual(self.scheduler.tasks, [])

    async def test_existing_work_and_idempotency_survive_unlisting_then_relisting(self):
        payload = self.payload()
        first = await video_service.create_run(payload, self.user, "already-accepted")
        balance = main.get_state_store().get_user(user_id=self.user.id)["creditBalance"]
        set_model_availability(payload.jimengModel, False)
        repeated = await video_service.create_run(payload, self.user, "already-accepted")
        self.assertEqual(repeated.id, first.id)
        self.assertEqual(main.get_state_store().get_agent_run(first.id)["status"], "queued")
        self.assertEqual(len(self.scheduler.tasks), 1)
        with self.assertRaises(HTTPException):
            await video_service.create_run(payload, self.user, "new-request")
        self.assertEqual(main.get_state_store().get_user(user_id=self.user.id)["creditBalance"], balance)
        set_model_availability(payload.jimengModel, True)
        second = await video_service.create_run(payload, self.user, "new-request")
        self.assertNotEqual(second.id, first.id)
        self.assertEqual(len(self.scheduler.tasks), 2)

    def test_ai_options_and_estimates_exclude_unlisted_models(self):
        set_model_availability("seedance2.0fast", False)
        option = studio_agent.task_option("text2video")
        self.assertNotIn("seedance2.0fast", [entry["model"] for entry in option["models"]])
        self.assertNotEqual(option["defaultModel"], "seedance2.0fast")
        with self.assertRaises(HTTPException):
            video_service.estimate_credit_cost(video_service.build_generation_request(self.payload()))
        for model in TEXT2IMAGE_RESOLUTIONS:
            set_model_availability(model, False)
        option = studio_agent.task_option("text2image")
        self.assertFalse(option["available"])
        self.assertEqual(option["models"], [])
        self.assertNotIn("defaultModel", option)

    def test_ai_plan_cannot_propose_an_unlisted_model(self):
        set_model_availability("seedance2.0fast", False)
        result = studio_actions.propose_plan(self.user, "listing-plan", "广告", "日落", [shot(model="seedance2.0fast")], autopilot=False)
        self.assertIn("已下架", result["shotErrors"][0]["error"])
        self.assertEqual(main.get_state_store().list_studio_actions(user_id=self.user.id), [])

    async def test_pending_ai_plan_rechecks_listing_at_approval(self):
        plan = studio_actions.propose_plan(self.user, "listing-plan", "广告", "日落", [shot(model="seedance2.0fast")], autopilot=False)
        set_model_availability("seedance2.0fast", False)
        await studio_actions.approve(plan["actionId"], self.user)
        self.assertEqual(self.scheduler.tasks, [])
        self.assertEqual(main.get_state_store().get_user(user_id=self.user.id)["creditBalance"], 5000)
        action = main.get_state_store().get_studio_action(plan["actionId"])
        self.assertIn("已下架", action["payload"]["shots"][0]["error"])
