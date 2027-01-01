"""Channels without money are locked for users; only administrators read why."""
import unittest
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend import (
    agent_service, app_config, ark_provider, main, minimax_provider, novel_provider, provider_health, studio_agent,
    zexi_provider, zexi_settings,
)
from backend.generation_errors import MAINTENANCE_MESSAGE, hide_account_fault
from backend.generation_scheduler import GenerationAccount, GenerationTask
from backend.model_availability import (
    assert_model_available, generation_is_available, load_model_availability, set_model_availability,
)
from backend.provider_errors import ExternalProviderError
from backend.test_studio_agent import IsolatedDataMixin

SECRETS = ("余额", "欠费", "积分不足", "AccountOverdue", "overdue", "1008", "insufficient", "账号", "账户", "授权")


class ProviderHealthTest(IsolatedDataMixin, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.start_isolated_data()
        main.shots_db.clear()
        self.user = self.add_user("lock-user", "lock@example.com", balance=5000)
        self.admin = self.add_user("lock-admin", "lock-admin@example.com", role="admin")
        self.client = TestClient(main.app)
        self.lane_patches = [
            patch.object(app_config, "ARK_API_KEY", "ark-test-key-1234567890"),
            patch.object(app_config, "MINIMAX_API_KEY", "minimax-test-key-1234567890"),
            patch.dict(ark_provider._lane_state, {"pausedUntil": 0.0}),
            patch.dict(minimax_provider._lane_state, {"pausedUntil": 0.0}),
            patch.dict(novel_provider._account_pauses, {}, clear=True),
            patch.dict(zexi_settings._paused, {}, clear=True),
        ]
        for active in self.lane_patches:
            active.start()

    async def asyncTearDown(self):
        for active in reversed(self.lane_patches):
            active.stop()
        self.client.close()
        main.shots_db.clear()
        novel_provider.reset_ready_cache()
        self.stop_isolated_data()

    def auth(self, user):
        return {"Authorization": f"Bearer {main.create_auth_token(user.email)}"}

    def settings_for(self, user=None):
        return self.client.get("/models/availability", headers=self.auth(user) if user else {}).json()

    def alerts(self, user):
        return main.get_state_store().list_notifications(recipient_user_id=user.id, limit=50)

    def assert_no_secret(self, text):
        for secret in SECRETS:
            self.assertNotIn(secret, str(text))

    def add_novel_account(self, account_id, **updates):
        store = main.get_state_store()
        home = self.data_dir / account_id
        home.mkdir()
        store.create_jimeng_account({
            "id": account_id, "displayName": account_id, "homeDir": str(home), "tokenPoolFile": str(home / "pool.json"), "enabled": True,
        })
        store.update_jimeng_account(account_id, {"novelLoginState": "logged_in", **updates})
        novel_provider.reset_ready_cache()

    def test_an_overdue_ark_account_locks_its_models_for_everyone(self):
        error = ark_provider.classify_ark_error(403, "AccountOverdueError", "your account is overdue by 12 yuan")
        self.assertIsInstance(error, ExternalProviderError)

        for viewer in (None, self.user):
            public = self.settings_for(viewer)
            self.assertEqual(public["locked"]["ark_seedance2.0"], MAINTENANCE_MESSAGE)
            self.assertFalse(public["enabled"]["ark_seedance2.0"])
            self.assertTrue(public["enabled"]["minimax_h3"])
            self.assertNotIn("minimax_h3", public["locked"])
            self.assert_no_secret(public)
        shown = self.settings_for(self.admin)
        self.assertIn("overdue by 12 yuan", shown["locked"]["ark_seedance2.0"])
        self.assertFalse(shown["enabled"]["ark_seedance2.0"])
        # The listing switch itself is untouched.
        listed = self.client.get("/admin/models/availability", headers=self.auth(self.admin)).json()
        self.assertTrue(listed["enabled"]["ark_seedance2.0"])
        self.assertIn("overdue", listed["locked"]["ark_seedance2.0"])

        # Only administrators are notified, once per lock.
        ark_provider.classify_ark_error(403, "AccountOverdueError", "your account is overdue by 12 yuan")
        self.assertEqual(self.alerts(self.user), [])
        self.assertEqual(len(self.alerts(self.admin)), 1)
        self.assertIn("overdue", self.alerts(self.admin)[0]["message"])

    def test_a_zexi_key_group_without_money_locks_only_its_own_models(self):
        cheap, wan = "zexi_seedance-select-mini", "zexi_wan3.0-video"
        for group, model in (("select", cheap), ("wan", wan)):
            zexi_settings.save_group(group, f"zexi-test-key-{group}")
            set_model_availability(model, True)
        for _ in range(2):
            error = zexi_provider._error(cheap, 402, {"error": {"message": "https://private.example/secret 余额不足"}})
        self.assertEqual(error.code, "AccountError")

        public = self.settings_for(self.user)
        self.assertEqual(public["locked"][cheap], MAINTENANCE_MESSAGE)
        self.assertNotIn(wan, public["locked"])
        self.assertTrue(public["enabled"][wan])
        self.assert_no_secret(public)
        self.assertEqual(self.settings_for(self.admin)["locked"][cheap], "泽西返回 HTTP 402：余额或额度不足，请充值")
        self.assertEqual(self.alerts(self.user), [])
        self.assertEqual(len(self.alerts(self.admin)), 1)
        self.assertNotIn("private.example", str(self.alerts(self.admin)))
        for text in (str(error), "泽西分组暂时暂停，请稍后再试", "泽西分组未配置或未授权该模型"):
            self.assertIn(MAINTENANCE_MESSAGE, hide_account_fault(text))

        listed = self.client.get("/admin/provider-locks", headers=self.auth(self.admin)).json()["locks"]
        self.assertEqual([(item["key"], item["label"], item["blocking"]) for item in listed],
                         [("zexi:select", "泽西 · 分组 Seedance 特价", True)])

        # A paid task of another group proves nothing about this one.
        provider_health.submission_accepted("zexi", "zexi", wan)
        self.assertFalse(generation_is_available("text2video", cheap))
        cleared = self.client.post("/admin/provider-locks/clear", headers=self.auth(self.admin), json={"key": "zexi:select"})
        self.assertEqual(cleared.json(), {"locks": []})
        self.assertTrue(generation_is_available("text2video", cheap))
        self.assertFalse(zexi_settings.is_paused(cheap))

        # So do an accepted task and a new key.
        zexi_provider._error(cheap, 401, {})
        self.assertIn("密钥无效", self.settings_for(self.admin)["locked"][cheap])
        provider_health.submission_accepted("zexi", "zexi", cheap)
        self.assertTrue(generation_is_available("text2video", cheap))
        zexi_provider._error(cheap, 403, {})
        zexi_settings.save_group("select", "zexi-test-key-new")
        self.assertTrue(generation_is_available("text2video", cheap))

    def test_the_lock_outlives_the_pause_and_a_restart(self):
        minimax_provider.classify_minimax_error(200, "1008", "insufficient balance")
        minimax_provider._lane_state["pausedUntil"] = 0.0
        with patch.object(app_config, "_state_store_cache", None):
            self.assertFalse(generation_is_available("text2video", "minimax_h3"))

    def test_submission_is_refused_with_the_reason_for_administrators_only(self):
        provider_health.lock("ark", "AccountOverdue")
        with self.assertRaises(HTTPException) as refused:
            assert_model_available("text2video", "ark_seedance2.0", self.user)
        self.assertEqual((refused.exception.status_code, refused.exception.detail), (503, MAINTENANCE_MESSAGE))
        with self.assertRaises(HTTPException) as refused:
            assert_model_available("text2video", "ark_seedance2.0", self.admin)
        self.assertIn("AccountOverdue", refused.exception.detail)
        payload = {"taskType": "text2video", "idea": "海边日落", "duration": 5, "ratio": "16:9",
                   "jimengModel": "ark_seedance2.0", "resolution": "720p"}
        response = self.client.post("/agent/runs", json=payload, headers=self.auth(self.user))
        self.assertEqual((response.status_code, response.json()["detail"]), (503, MAINTENANCE_MESSAGE))
        self.assertEqual(main.get_state_store().get_user(user_id=self.user.id)["creditBalance"], 5000)

    def test_administrator_reopens_a_channel(self):
        ark_provider.pause_ark_lane("AccountOverdueError", "overdue")
        listing = self.client.get("/admin/provider-locks", headers=self.auth(self.admin)).json()["locks"]
        self.assertEqual([(item["key"], item["reason"], item["clearable"]) for item in listing], [("ark", "overdue", True)])
        for path, method in (("/admin/provider-locks", "get"), ("/admin/provider-locks/clear", "post")):
            body = {"json": {"key": "ark"}} if method == "post" else {}
            self.assertEqual(getattr(self.client, method)(path, headers=self.auth(self.user), **body).status_code, 403)
        cleared = self.client.post("/admin/provider-locks/clear", json={"key": "ark"}, headers=self.auth(self.admin))
        self.assertEqual(cleared.json(), {"locks": []})
        self.assertTrue(self.settings_for()["enabled"]["ark_seedance2.0"])
        self.assertTrue(ark_provider.is_ark_lane_available())
        again = self.client.post("/admin/provider-locks/clear", json={"key": "ark"}, headers=self.auth(self.admin))
        self.assertEqual(again.status_code, 404)
        novel_provider.pause_account("novel:n1", "SUBMIT_REJECTED", "积分不足")
        cleared = self.client.post("/admin/provider-locks/clear", json={"key": "novel:n1"}, headers=self.auth(self.admin))
        self.assertEqual((cleared.status_code, cleared.json()), (200, {"locks": []}))
        self.assertNotIn("n1", novel_provider._account_pauses)

    def test_a_new_key_or_an_accepted_task_reopens_the_channel(self):
        ark_provider.pause_ark_lane("AccountOverdueError", "overdue")
        ark_provider.save_ark_settings("ark-replacement-key-123456")
        self.assertTrue(generation_is_available("text2video", "ark_seedance2.0"))
        minimax_provider.pause_minimax_lane("1008", "insufficient balance")
        provider_health.submission_accepted("ark", "ark", "ark_seedance2.0")
        self.assertFalse(generation_is_available("text2video", "minimax_h3"))
        provider_health.submission_accepted("minimax", "minimax", "minimax_h3")
        self.assertTrue(generation_is_available("text2video", "minimax_h3"))

    def test_a_model_that_is_not_activated_locks_alone(self):
        error = ark_provider.classify_ark_error(404, "ModelNotOpen", "activate the model first")
        detail = agent_service.generation_error_detail(error)
        provider_health.record_failure("ark", "ark", "ark_seedance2.0_mini", detail, error.code)
        self.assertFalse(generation_is_available("text2video", "ark_seedance2.0_mini"))
        self.assertTrue(generation_is_available("text2video", "ark_seedance2.0"))
        self.assertTrue(ark_provider.is_ark_lane_available())
        self.assertEqual(len(self.alerts(self.admin)), 1)
        self.assertEqual(provider_health.describe_locks()[0]["reason"], "ModelNotOpen: activate the model first")

    def test_ordinary_failures_never_lock(self):
        for detail in ("内容未通过即梦平台审核", "timeout", "即梦服务繁忙", "检测到异常行为", "invalid duration"):
            provider_health.record_failure("jimeng", "a1", "seedance2.5", detail)
            provider_health.record_failure("novel", "novel:a1", "novel_wan3.0", detail)
        self.assertEqual(provider_health.describe_locks(), [])

    @patch.object(app_config, "NOVEL_NATIVE_WINDOWS", False)  # independent per-HOME credentials
    def test_novel_lane_locks_only_when_every_account_is_out_of_credits(self):
        self.add_novel_account("n1", novelCredit=20)
        self.add_novel_account("n2", novelCredit=20)
        set_model_availability("novel_wan3.0", True)
        with patch.object(novel_provider, "novel_cli_available", return_value=True):
            novel_provider.classify_rejection("SUBMIT_REJECTED", "积分不足，请充值后重试", account_id="novel:n1")
            self.assertTrue(self.settings_for()["enabled"]["novel_wan3.0"])
            self.assertFalse(provider_health.describe_locks()[0]["blocking"])
            novel_provider.classify_rejection("SUBMIT_REJECTED", "积分不足，请充值后重试", account_id="novel:n2")
            public = self.settings_for(self.user)
            self.assertEqual(public["locked"]["novel_wan3.0"], MAINTENANCE_MESSAGE)
            # Models that are not listed get no maintenance notice.
            self.assertNotIn("novel_seedance2.5", public["locked"])
            # The first reading after the lock is the baseline, a rise reopens.
            provider_health.observe_balance("novel", "n1", 20)
            provider_health.observe_balance("novel", "n1", 15)
            self.assertFalse(self.settings_for()["enabled"]["novel_wan3.0"])
            provider_health.observe_balance("novel", "n1", 515)
            self.assertTrue(self.settings_for()["enabled"]["novel_wan3.0"])

    async def test_locked_accounts_are_read_again_until_recharged(self):
        self.add_novel_account("n1")
        provider_health.lock("novel:n1", "积分不足")
        balances = iter([20, 900])

        async def refresh(account_id, **_):
            provider_health.observe_balance("novel", account_id, next(balances))

        with patch.object(agent_service.jimeng_account_pool, "refresh_account", AsyncMock(side_effect=refresh)) as calls:
            await agent_service.recheck_locked_accounts()
            self.assertEqual(provider_health.accounts_to_recheck(), ["n1"])
            await agent_service.recheck_locked_accounts()
            await agent_service.recheck_locked_accounts()
        self.assertEqual(calls.await_count, 2)
        self.assertEqual(provider_health.accounts_to_recheck(), [])

    def test_an_empty_or_signed_out_account_locks_before_anyone_fails(self):
        self.add_novel_account("n1")
        provider_health.observe_balance("novel", "n1", 0)
        self.assertIn("余额为 0", load_model_availability().locked["novel_wan3.0"])
        provider_health.observe_balance("novel", "n1", 300)
        self.assertEqual(load_model_availability().locked, {})
        main.get_state_store().update_jimeng_account("n1", {"novelLoginState": "expired"})
        self.assertIn("登录已失效", load_model_availability().locked["novel_wan3.0"])
        self.assertFalse(provider_health.describe_locks()[0]["clearable"])

    def test_the_director_offers_no_locked_model_and_no_reason(self):
        provider_health.lock("ark", "账户余额不足")
        option = studio_agent.task_option("text2video", user=self.user)
        self.assertNotIn("ark_seedance2.0", [item["model"] for item in option["models"]])
        self.assertIn("ark_seedance2.0", option["maintenance"]["models"])
        self.assertEqual(option["maintenance"]["message"], MAINTENANCE_MESSAGE)
        self.assert_no_secret(option["maintenance"])

    async def test_a_failed_run_tells_its_owner_nothing_about_the_account(self):
        run_id, shot_id = "lock-run", "lock-shot"
        shot = main.Shot(id=shot_id, title="镜头", description="海边", prompt="海边", duration=5, status="generating", userId=self.user.id)
        run = main.AgentRun(
            id=run_id, userId=self.user.id, userEmail=self.user.email, idea="海边", style="", duration=5, ratio="16:9", jimengModel="ark_seedance2.0",
            taskType="text2video", resolution="720p", status="generating", stage="ark_generating", creationMode="single",
            scenes=[main.AgentRunScene(id=shot_id, number="1", time="0-5", title="镜头", prompt="海边", duration=5)],
            createdAt=1.0, updatedAt=1.0,
        )
        main.agent_runs[run_id] = run
        main.shots_db[shot_id] = shot
        published = []
        with patch.object(agent_service.event_bus, "publish", side_effect=lambda _topic, event: published.append(event)):
            error = ark_provider.classify_ark_error(403, "AccountOverdueError", "your account is overdue")
            await agent_service.handle_generation_failure(
                GenerationTask(run_id=run_id, scene_id=shot_id, provider="ark"),
                GenerationAccount(id="ark", max_concurrency=1), error, will_retry=False,
            )
        self.assertIn("overdue", main.agent_runs[run_id].error)
        response = self.client.get(f"/agent/runs/{run_id}", headers=self.auth(self.user)).json()
        self.assertIn(MAINTENANCE_MESSAGE, response["error"])
        for text in [response["error"], *[scene.get("error") for scene in response["scenes"]]]:
            self.assert_no_secret(text)
        listing = self.client.get("/agent/runs", headers=self.auth(self.user)).json()
        self.assert_no_secret([item["error"] for item in listing])
        events = [event["run"].get("error") for event in published if event.get("type") == "agent_run"]
        self.assertTrue(events)
        self.assert_no_secret(events)
        owner = self.add_user("lock-owner", "lock-owner@example.com", role="super_admin")
        admin_view = self.client.get("/admin/agent/runs", headers=self.auth(owner)).json()
        self.assertIn("overdue", admin_view[0]["error"])


if __name__ == "__main__":
    unittest.main()
